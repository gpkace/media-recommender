from flask import Flask, jsonify, request
from werkzeug.exceptions import HTTPException
import pymysql

from db import read_all, read_one, write_tracking

app = Flask(__name__)

TYPES = {"book", "tv_show", "movie", "podcast", "song"}


# ---------- Errors: every error is JSON { "error": "..." } ----------

# MySQL error codes we expect from normal use, turned into messages a person can read.
# The raw code is still sent as "mysql_code" so the front end can tell them apart.
FRIENDLY = {
    1062: "Already on this user's list.",                        # duplicate primary key (user_id, media_id)
    1452: "That user or media item doesn't exist.",               # foreign key to users / media fails
    1369: "Only 'finished' rows can be written through finished_tracks.",  # WITH CHECK OPTION
    3819: "A CHECK constraint rejected that value.",              # MySQL 8 CHECK failure
    1644: None,                                                   # SIGNAL from a trigger: keep its own text
}
# Codes that mean the server can't reach or log in to the database: not the caller's fault.
UNAVAILABLE = {1045, 1049, 2003, 2005, 2006, 2013}
# Codes that mean the restricted account isn't allowed to do something (e.g. 1142 on users).
FORBIDDEN = {1142, 1143, 1227}


@app.errorhandler(pymysql.MySQLError)
def db_error(err):
    code = err.args[0] if err.args and isinstance(err.args[0], int) else 0
    raw = str(err.args[-1]) if err.args else str(err)
    if code in UNAVAILABLE:
        app.logger.error("database unavailable: %s", raw)
        return jsonify(error="The database isn't reachable. Is MySQL running, and is api/.env right?",
                       mysql_code=code), 503
    if code in FORBIDDEN:
        return jsonify(error="The API's database account isn't allowed to do that.", mysql_code=code), 403
    # Constraint / trigger errors from MySQL become a readable 400 instead of a crash.
    return jsonify(error=FRIENDLY.get(code) or raw, mysql_code=code), 400


@app.errorhandler(HTTPException)
def http_error(err):
    # Unknown URL (404), wrong method (405), etc. Flask's default is an HTML page.
    return jsonify(error=err.description), err.code


@app.errorhandler(Exception)
def unexpected(err):
    app.logger.exception("unexpected error")   # full traceback in the terminal running app.py
    return jsonify(error="Something went wrong on the server."), 500


class BadRequest(Exception):
    pass


@app.errorhandler(BadRequest)
def bad_request(err):
    return jsonify(error=str(err)), 400


def int_arg(name, default, lo, hi):
    """A whole-number query parameter, clamped to [lo, hi]. 'abc' is a 400, not a crash."""
    raw = request.args.get(name)
    if raw is None or raw == "":
        return default
    try:
        value = int(raw)
    except ValueError:
        raise BadRequest(f"{name} must be a whole number")
    return max(lo, min(value, hi))


def like_pattern(text):
    """User text for LIKE '%...%'. Escapes % and _ so they match literally instead of as wildcards."""
    text = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{text}%"


@app.get("/api/health")
def health():
    return jsonify(ok=True, media_count=read_one("SELECT COUNT(*) AS n FROM media")["n"])


# ---------- Vibes ----------
@app.get("/api/vibes")
def vibes():
    return jsonify(read_all("""
        SELECT t.tag_id, t.name, COUNT(ht.media_id) AS item_count
        FROM tag t LEFT JOIN has_tag ht ON ht.tag_id = t.tag_id
        GROUP BY t.tag_id, t.name
        ORDER BY item_count DESC, t.name
    """))


# ---------- Browse / search ----------
# ORDER BY can't take a %s placeholder, so the only values allowed are these fixed strings.
SORTS = {
    "match": "matched DESC, m.title",
    "year":  "m.release_year IS NULL, m.release_year DESC, m.title",   # newest first, unknown years last
    "title": "m.title",
}


@app.get("/api/media")
def list_media():
    """?vibe=cozy&vibe=mystery  (match ANY, ranked by how many match)
       &type=book  &q=secret  &limit=50  &sort=match|year|title"""
    vibes = request.args.getlist("vibe")
    media_type = request.args.get("type")
    q = request.args.get("q", "").strip()
    limit = int_arg("limit", 50, 1, 200)
    sort = request.args.get("sort", "match")
    if sort not in SORTS:
        raise BadRequest("sort must be one of: " + ", ".join(SORTS))

    where, params = [], []
    if media_type:
        if media_type not in TYPES:
            raise BadRequest("unknown type")
        where.append("m.media_type = %s")
        params.append(media_type)
    if q:
        where.append("m.title LIKE %s")
        params.append(like_pattern(q))

    # One %s per vibe. Only the NUMBER of placeholders comes from the request; the vibe names
    # themselves are passed as parameters, never pasted into the SQL.
    if vibes:
        matched_expr = "t.name IN (" + ", ".join(["%s"] * len(vibes)) + ")"
    else:
        matched_expr = "1 = 0"

    sql = f"""
        SELECT m.media_id, m.title, m.release_year, m.media_type,
               GROUP_CONCAT(DISTINCT t.name ORDER BY t.name SEPARATOR ',') AS vibes,
               COUNT(DISTINCT CASE WHEN {matched_expr} THEN t.tag_id END) AS matched
        FROM media_with_type m
        LEFT JOIN has_tag ht ON ht.media_id = m.media_id
        LEFT JOIN tag t      ON t.tag_id = ht.tag_id
        {'WHERE ' + ' AND '.join(where) if where else ''}
        GROUP BY m.media_id, m.title, m.release_year, m.media_type
        {'HAVING matched > 0' if vibes else ''}
        ORDER BY {SORTS[sort]}
        LIMIT %s
    """
    # parameter order: CASE-expression vibes, then WHERE params, then LIMIT
    rows = read_all(sql, tuple(vibes) + tuple(params) + (limit,))
    for r in rows:
        r["vibes"] = r["vibes"].split(",") if r["vibes"] else []
    return jsonify(rows)


# ---------- One item ----------
def media_exists(media_id):
    return read_one("SELECT 1 AS x FROM media WHERE media_id = %s", (media_id,)) is not None


@app.get("/api/media/<int:media_id>")
def media_detail(media_id):
    base = read_one("SELECT * FROM media_with_type WHERE media_id = %s", (media_id,))
    if not base:
        return jsonify(error="not found"), 404

    extra_sql = {
        "book":    "SELECT author, isbn, page_count FROM books WHERE media_id = %s",
        "tv_show": "SELECT director FROM tv_shows WHERE media_id = %s",
        "movie":   "SELECT director, duration_minutes FROM movies WHERE media_id = %s",
        "podcast": "SELECT host FROM podcasts WHERE media_id = %s",
        "song":    "SELECT artist, duration_minutes FROM songs WHERE media_id = %s",
    }.get(base["media_type"])
    # media_type is NULL for a media row with no child row (integrity_audit.sql reports those).
    base["details"] = (read_one(extra_sql, (media_id,)) if extra_sql else None) or {}

    base["vibes"] = [r["name"] for r in read_all("""
        SELECT t.name FROM has_tag ht JOIN tag t ON t.tag_id = ht.tag_id
        WHERE ht.media_id = %s ORDER BY t.name""", (media_id,))]

    if base["media_type"] == "tv_show":
        base["episodes"] = read_all("""
            SELECT season_number, episode_number, title, duration_minutes
            FROM tv_episodes WHERE media_id = %s
            ORDER BY season_number, episode_number""", (media_id,))
    elif base["media_type"] == "podcast":
        base["episodes"] = read_all("""
            SELECT episode_number, title, duration_minutes
            FROM podcast_episodes WHERE media_id = %s
            ORDER BY episode_number""", (media_id,))
    return jsonify(base)


@app.get("/api/media/<int:media_id>/similar")
def similar(media_id):
    """Other TYPES that share this item's vibes (queries_stretch.sql, query 1)."""
    return jsonify(read_all("""
        SELECT m2.media_id, m2.title, m2.release_year, m2.media_type, COUNT(*) AS shared_tags
        FROM media_with_type picked
        JOIN has_tag a          ON a.media_id = picked.media_id
        JOIN has_tag b          ON b.tag_id = a.tag_id AND b.media_id <> a.media_id
        JOIN media_with_type m2 ON m2.media_id = b.media_id AND m2.media_type <> picked.media_type
        WHERE picked.media_id = %s
        GROUP BY m2.media_id, m2.title, m2.release_year, m2.media_type
        ORDER BY shared_tags DESC, m2.title
    """, (media_id,)))


@app.get("/api/media/<int:media_id>/reviews")
def reviews(media_id):
    """Extension 1. Reviews with the author's name (users_public, never users) and the vibes
       the reviewer tagged. LEFT JOIN so a review with no tags still appears."""
    if not media_exists(media_id):
        return jsonify(error="not found"), 404
    rows = read_all("""
        SELECT u.username, r.user_review,
               GROUP_CONCAT(t.name ORDER BY t.name SEPARATOR ',') AS vibes
        FROM reviews r
        JOIN users_public u     ON u.user_id = r.user_id
        LEFT JOIN review_tags rt ON rt.user_id = r.user_id AND rt.media_id = r.media_id
        LEFT JOIN tag t          ON t.tag_id = rt.tag_id
        WHERE r.media_id = %s
        GROUP BY r.user_id, u.username, r.user_review
        ORDER BY u.username""", (media_id,))
    for r in rows:
        r["vibes"] = r["vibes"].split(",") if r["vibes"] else []
    return jsonify(rows)


# ---------- Users (no real login: the UI has a "who are you?" picker) ----------
@app.get("/api/users")
def users():
    return jsonify(read_all("SELECT user_id, username FROM users_public ORDER BY username"))


@app.get("/api/users/<int:user_id>/tracked")
def tracked(user_id):
    return jsonify(read_all("""
        SELECT m.media_id, m.title, m.media_type, t.media_status
        FROM tracks t JOIN media_with_type m ON m.media_id = t.media_id
        WHERE t.user_id = %s ORDER BY t.media_status, m.title""", (user_id,)))


@app.get("/api/users/<int:user_id>/recommendations")
def recommendations(user_id):
    """From viewing history (queries_stretch.sql, query 2)."""
    return jsonify(read_all("""
        SELECT m.media_id, m.title, m.media_type, COUNT(*) AS matching_tags
        FROM tracks t
        JOIN has_tag seen ON seen.media_id = t.media_id
        JOIN has_tag cand ON cand.tag_id = seen.tag_id
        JOIN media_with_type m ON m.media_id = cand.media_id
        WHERE t.user_id = %s AND t.media_status = 'finished'
          AND NOT EXISTS (SELECT 1 FROM tracks x
                          WHERE x.user_id = t.user_id AND x.media_id = m.media_id)
        GROUP BY m.media_id, m.title, m.media_type
        ORDER BY matching_tags DESC, m.title
        LIMIT 10""", (user_id,)))


@app.get("/api/users/<int:user_id>/friends-picks")
def friends_picks(user_id):
    """What people this user follows finished (queries_stretch.sql, query 3).
       Uses users_public because media_reader may not read the users table."""
    return jsonify(read_all("""
        SELECT m.media_id, m.title, m.media_type,
               GROUP_CONCAT(DISTINCT fu.username ORDER BY fu.username) AS recommended_by
        FROM friends f
        JOIN users_public fu ON fu.user_id = f.followed_id
        JOIN tracks t  ON t.user_id = f.followed_id AND t.media_status = 'finished'
        JOIN media_with_type m ON m.media_id = t.media_id
        WHERE f.follower_id = %s
          AND NOT EXISTS (SELECT 1 FROM tracks mine
                          WHERE mine.user_id = f.follower_id AND mine.media_id = m.media_id)
        GROUP BY m.media_id, m.title, m.media_type
        ORDER BY m.title""", (user_id,)))


@app.get("/api/users/<int:user_id>/groups")
def user_groups(user_id):
    """Extension 2. Groups this user belongs to, with the creator's name and member count.
       The scalar subquery counts every member of the group, not just this user."""
    return jsonify(read_all("""
        SELECT g.group_id, g.group_name, c.username AS created_by,
               (SELECT COUNT(*) FROM member_of all_m WHERE all_m.group_id = g.group_id) AS member_count
        FROM member_of me
        JOIN user_groups g   ON g.group_id = me.group_id
        JOIN users_public c  ON c.user_id = g.creator_id
        WHERE me.user_id = %s
        ORDER BY g.group_name""", (user_id,)))


# ---------- Groups ----------
@app.get("/api/groups")
def groups():
    """The group_feed view: what each group recommends."""
    return jsonify(read_all("SELECT * FROM group_feed ORDER BY group_name, title"))


# ---------- Stats (extension 3: GROUP BY, as in grouping_queries.sql) ----------
@app.get("/api/stats")
def stats():
    by_type = read_all("""
        SELECT media_type, COUNT(*) AS items,
               MIN(release_year) AS earliest_year, MAX(release_year) AS latest_year
        FROM media_with_type
        GROUP BY media_type
        ORDER BY items DESC, media_type""")
    by_status = read_all("""
        SELECT media_status, COUNT(*) AS tracked
        FROM tracks
        GROUP BY media_status
        ORDER BY tracked DESC, media_status""")
    # HAVING filters groups after they are formed: only vibes used by 2+ media types.
    cross_type_vibes = read_all("""
        SELECT t.name, COUNT(DISTINCT m.media_type) AS types
        FROM tag t
        JOIN has_tag ht        ON ht.tag_id = t.tag_id
        JOIN media_with_type m ON m.media_id = ht.media_id
        GROUP BY t.tag_id, t.name
        HAVING COUNT(DISTINCT m.media_type) >= 2
        ORDER BY types DESC, t.name""")
    return jsonify(by_type=by_type, by_status=by_status, cross_type_vibes=cross_type_vibes)


# ---------- The one write: mark finished / undo (through the finished_tracks view) ----------
@app.post("/api/users/<int:user_id>/finished")
def mark_finished(user_id):
    media_id = (request.get_json(silent=True) or {}).get("media_id")
    # bool is a subclass of int in Python, so {"media_id": true} would otherwise mean media 1.
    if isinstance(media_id, bool) or not isinstance(media_id, int):
        raise BadRequest("media_id (integer) required")
    write_tracking(
        "INSERT INTO finished_tracks (user_id, media_id, media_status) VALUES (%s, %s, 'finished')",
        (user_id, media_id))
    return jsonify(ok=True), 201


@app.delete("/api/users/<int:user_id>/finished/<int:media_id>")
def unmark_finished(user_id, media_id):
    # Through the view, so only a 'finished' row can be deleted; other statuses give removed: 0.
    n = write_tracking(
        "DELETE FROM finished_tracks WHERE user_id = %s AND media_id = %s", (user_id, media_id))
    return jsonify(ok=True, removed=n)


if __name__ == "__main__":
    app.run(debug=True, port=5001)
