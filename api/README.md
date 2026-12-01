# API (Flask)

Person B's part of the vibe-based media recommender. A JSON API over the `media_tracker` database
that `media-tracker/sql/run_all.sql` builds. It changes no SQL and logs in only as the restricted
accounts from `security.sql`, never as root.

## Run

```bash
cd api
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # Windows: copy .env.example .env
python app.py                      # http://127.0.0.1:5001/api/health
```

MySQL must be running and `run_all.sql` must have been run once. Port 5001 because macOS uses 5000 for
AirPlay Receiver.

## Test

```bash
python -m unittest -v test_api
```

17 tests against the seed data. They leave the data as they found it (the mark-finished test unmarks
again even if it fails). If MySQL isn't reachable they are skipped, not failed. If you have loaded
`load_csv.sql` or `load_10k.sql`, re-run `SOURCE run_all.sql;` first, because the tests expect the 7 seed items.

## Endpoints

All responses are JSON. Errors are `{ "error": "message" }`, plus `mysql_code` when MySQL refused something.

| Method | Path | Returns |
|---|---|---|
| GET | `/api/health` | `{ "ok": true, "media_count": 7 }` |
| GET | `/api/vibes` | every vibe with how many items use it |
| GET | `/api/media?vibe=cozy&vibe=mystery&type=movie&q=knives&limit=50&sort=match` | items, best vibe-match first. All optional; `vibe` repeats (matches ANY); `sort` is `match` (default), `year` or `title` |
| GET | `/api/media/<id>` | one item with type-specific `details`, `vibes`, and `episodes` for TV shows and podcasts |
| GET | `/api/media/<id>/similar` | items of a different type that share vibes, most shared first |
| GET | `/api/media/<id>/reviews` | **new** `[{username, user_review, vibes}]` |
| GET | `/api/users` | `[{user_id, username}]` for the "who are you?" picker |
| GET | `/api/users/<id>/tracked` | what that user tracks, with status |
| GET | `/api/users/<id>/recommendations` | untracked items matching the vibes of what they finished |
| GET | `/api/users/<id>/friends-picks` | what people they follow finished that they haven't tracked |
| GET | `/api/users/<id>/groups` | **new** `[{group_id, group_name, created_by, member_count}]` |
| GET | `/api/groups` | what each group recommends and who created it |
| GET | `/api/stats` | **new** `{by_type, by_status, cross_type_vibes}` (GROUP BY / HAVING) |
| POST | `/api/users/<id>/finished` body `{"media_id": 3}` | 201 `{ "ok": true }`; 400 if already tracked or the user/item doesn't exist |
| DELETE | `/api/users/<id>/finished/<media_id>` | `{ "ok": true, "removed": 1 }` (0 if there was no *finished* row) |

Status codes: 400 bad input or a constraint said no; 403 the database account isn't allowed; 404 no such
item or URL; 503 MySQL isn't reachable or `.env` is wrong; 500 a bug (traceback in the terminal).

## How it works (what the TA may ask)

**Two accounts, least privilege.** `db.py` opens one connection per request. `read_all` / `read_one`
log in as `media_reader` (SELECT only). `write_tracking` logs in as `tracking_app`, which holds
SELECT/INSERT/DELETE on the `finished_tracks` view and nothing else.

**`users` stays closed.** `media_reader` has no grant on `users` (try it: error 1142). Every username comes
from the `users_public` view, which has no email or password_hash. The recommendation queries are the ones
in `queries_stretch.sql` with `users` swapped for `users_public` and usernames swapped for ids.

**The one write goes through a view.** `finished_tracks` is `tracks WHERE media_status = 'finished' WITH
CHECK OPTION`, so the API can only ever add or remove *finished* rows. Marking an item the user already tracks
with another status fails with 1062 because the primary key is `(user_id, media_id)`: the schema doing its
job. DELETE through the view can't touch an in-progress row, so it reports `removed: 0`.

**No SQL injection.** Every value is passed separately with `%s` placeholders. `/api/media` builds one `%s` per
vibe, so only the *number* of placeholders comes from the request, never the vibe names. `ORDER BY` can't use a
placeholder, so `sort` must be one of three fixed strings from a dictionary. Search text has `%` and `_` escaped,
so a search for `%` looks for a literal percent sign instead of matching everything.

**Database errors become readable responses.** `@app.errorhandler(pymysql.MySQLError)` turns duplicates
(1062), missing parents (1452), CHECK failures and trigger SIGNALs into a 400 with a readable message,
permission errors (1142) into 403, and "can't connect / access denied" into 503, instead of a crash.

## Changes from the starter

- `?limit=abc` was a 500 with the Werkzeug debugger page, and `?limit=-5` was a SQL syntax error. Now: 400, and clamped to 1–200.
- `{"media_id": true}` was accepted as media 1 (Python's `bool` is an `int`). Now a 400.
- `?q=%` matched every title. Now `%` and `_` are escaped.
- Unknown URLs returned HTML. Now every error is JSON.
- "MySQL is down" and "wrong password" were reported as 400. Now 503 with a hint.
- Friendly messages for the common MySQL errors; `mysql_code` is still included.
- Extensions: `/reviews`, `/users/<id>/groups`, `/stats`, `?sort=`.
