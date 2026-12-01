"""Tests for the API against the real database built by run_all.sql (the small seed data).

    cd api && source .venv/bin/activate
    python -m unittest -v test_api

Needs MySQL running and api/.env filled in. Every test leaves the data as it found it:
the one test that marks something finished unmarks it again, even if it fails halfway.
"""
import unittest

from app import app

SEED_MEDIA = 7


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = app.test_client()
        health = cls.c.get("/api/health")
        if health.status_code != 200:
            raise unittest.SkipTest(f"API can't reach the database: {health.get_json()}")

    def get(self, path, status=200):
        r = self.c.get(path)
        self.assertEqual(r.status_code, status, r.get_json())
        return r.get_json()

    # ---------- contract endpoints ----------
    def test_health(self):
        self.assertEqual(self.get("/api/health"), {"ok": True, "media_count": SEED_MEDIA})

    def test_vibes_counts(self):
        counts = {v["name"]: v["item_count"] for v in self.get("/api/vibes")}
        self.assertEqual(counts, {"melancholy": 5, "mystery": 4, "dark academia": 3, "cozy": 2})

    def test_multi_vibe_ranks_best_match_first(self):
        rows = self.get("/api/media?vibe=cozy&vibe=mystery")
        self.assertEqual(rows[0]["title"], "Knives Out")
        self.assertEqual(rows[0]["matched"], 2)
        self.assertTrue(all(r["matched"] >= 1 for r in rows))
        self.assertEqual([r["matched"] for r in rows], sorted((r["matched"] for r in rows), reverse=True))

    def test_media_filters(self):
        self.assertEqual({r["media_type"] for r in self.get("/api/media?type=movie")}, {"movie"})
        self.assertEqual([r["title"] for r in self.get("/api/media?q=knives")], ["Knives Out"])
        self.assertEqual(len(self.get("/api/media?limit=2")), 2)

    def test_item_details_by_type(self):
        book = self.get("/api/media/1")
        self.assertEqual(book["media_type"], "book")
        self.assertEqual(book["details"]["author"], "Donna Tartt")
        self.assertNotIn("episodes", book)
        show = self.get("/api/media/2")
        self.assertEqual(show["media_type"], "tv_show")
        self.assertTrue(show["episodes"])
        self.assertIn("season_number", show["episodes"][0])

    def test_similar_is_cross_type(self):
        rows = self.get("/api/media/1/similar")      # a book
        self.assertTrue(rows)
        self.assertNotIn("book", {r["media_type"] for r in rows})
        self.assertEqual(rows[0]["title"], "Dead Poets Society")

    def test_users_have_no_private_columns(self):
        users = self.get("/api/users")
        self.assertEqual({u["username"] for u in users}, {"muskan", "divina", "grace"})
        for u in users:
            self.assertEqual(set(u), {"user_id", "username"})

    def test_friends_picks_and_groups(self):
        picks = self.get("/api/users/3/friends-picks")
        self.assertIn({"media_id": 1, "title": "The Secret History", "media_type": "book",
                       "recommended_by": "muskan"}, picks)
        groups = self.get("/api/groups")
        self.assertEqual({g["group_name"] for g in groups}, {"Spooky Season Club"})

    # ---------- the one write ----------
    def test_mark_then_unmark_changes_recommendations(self):
        uid, mid = 1, 3                                       # muskan, Knives Out (untracked in seed)
        before = {r["media_id"] for r in self.get(f"/api/users/{uid}/recommendations")}
        self.assertIn(mid, before)
        r = self.c.post(f"/api/users/{uid}/finished", json={"media_id": mid})
        try:
            self.assertEqual(r.status_code, 201, r.get_json())
            tracked = {t["media_id"]: t["media_status"] for t in self.get(f"/api/users/{uid}/tracked")}
            self.assertEqual(tracked[mid], "finished")
            after = {r["media_id"] for r in self.get(f"/api/users/{uid}/recommendations")}
            self.assertNotIn(mid, after)                      # no longer recommended once tracked
            dup = self.c.post(f"/api/users/{uid}/finished", json={"media_id": mid})
            self.assertEqual(dup.status_code, 400)
            self.assertEqual(dup.get_json()["mysql_code"], 1062)
        finally:
            d = self.c.delete(f"/api/users/{uid}/finished/{mid}")
        self.assertEqual(d.get_json(), {"ok": True, "removed": 1})

    def test_cannot_overwrite_other_status(self):
        # divina tracks Knives Out as in_progress: can't be marked, and DELETE can't touch it
        self.assertEqual(self.c.post("/api/users/2/finished", json={"media_id": 3}).status_code, 400)
        self.assertEqual(self.c.delete("/api/users/2/finished/3").get_json()["removed"], 0)

    def test_bad_writes_are_400(self):
        for body in ({"media_id": 999}, {"media_id": "3"}, {"media_id": True}, {}):
            r = self.c.post("/api/users/1/finished", json=body)
            self.assertEqual(r.status_code, 400, body)
            self.assertIn("error", r.get_json())
        self.assertEqual(self.c.post("/api/users/99/finished", json={"media_id": 2}).status_code, 400)

    # ---------- bad input never crashes and is always JSON ----------
    def test_bad_query_params(self):
        for path in ("/api/media?limit=abc", "/api/media?type=comic", "/api/media?sort=random"):
            self.assertIn("error", self.get(path, 400))
        self.assertEqual(len(self.get("/api/media?limit=-5")), 1)      # clamped to 1
        self.assertEqual(self.get("/api/media?q=%25"), [])            # % is literal, not a wildcard
        self.assertEqual(self.get("/api/media?vibe=nonexistent"), [])

    def test_unknown_route_is_json(self):
        self.assertIn("error", self.get("/api/nope", 404))
        self.assertIn("error", self.get("/api/media/999", 404))

    # ---------- extensions ----------
    def test_reviews(self):
        rows = self.get("/api/media/1/reviews")
        self.assertEqual(rows[0]["username"], "muskan")
        self.assertEqual(rows[0]["vibes"], ["dark academia", "melancholy"])
        self.assertEqual(self.get("/api/media/2/reviews"), [])
        self.get("/api/media/999/reviews", 404)

    def test_user_groups(self):
        rows = self.get("/api/users/1/groups")
        self.assertEqual(rows, [{"group_id": 1, "group_name": "Spooky Season Club",
                                 "created_by": "grace", "member_count": 3}])

    def test_stats(self):
        s = self.get("/api/stats")
        self.assertEqual(sum(t["items"] for t in s["by_type"]), SEED_MEDIA)
        self.assertEqual(sum(t["tracked"] for t in s["by_status"]), 3)
        self.assertTrue(all(v["types"] >= 2 for v in s["cross_type_vibes"]))

    def test_sort_by_year(self):
        years = [r["release_year"] for r in self.get("/api/media?sort=year")]
        known = [y for y in years if y is not None]
        self.assertEqual(known, sorted(known, reverse=True))


if __name__ == "__main__":
    unittest.main()
