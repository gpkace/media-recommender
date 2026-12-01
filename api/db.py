"""Database helpers. Two MySQL accounts, both created by media-tracker/sql/security.sql:
   - media_reader : read-only (cannot read the users table, only the users_public view)
   - tracking_app : may only SELECT/INSERT/DELETE on the finished_tracks view
"""
import os
from decimal import Decimal

import pymysql
from dotenv import load_dotenv

load_dotenv()


def _connect(user_env, pass_env):
    return pymysql.connect(
        host=os.getenv("DB_HOST", "127.0.0.1"),
        port=int(os.getenv("DB_PORT", "3306")),
        user=os.getenv(user_env),
        password=os.getenv(pass_env),
        database=os.getenv("DB_NAME", "media_tracker"),
        cursorclass=pymysql.cursors.DictCursor,
        autocommit=True,
    )


def _clean(value):
    # MySQL DECIMAL comes back as Decimal, which JSON can't carry as a number.
    return float(value) if isinstance(value, Decimal) else value


def _clean_rows(rows):
    return [{k: _clean(v) for k, v in row.items()} for row in rows]


def read_all(sql, params=()):
    conn = _connect("DB_READER_USER", "DB_READER_PASSWORD")
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            return _clean_rows(cur.fetchall())
    finally:
        conn.close()


def read_one(sql, params=()):
    rows = read_all(sql, params)
    return rows[0] if rows else None


def write_tracking(sql, params=()):
    """Runs INSERT/DELETE as tracking_app. Returns the number of rows changed."""
    conn = _connect("DB_TRACKER_USER", "DB_TRACKER_PASSWORD")
    try:
        with conn.cursor() as cur:
            return cur.execute(sql, params)
    finally:
        conn.close()
