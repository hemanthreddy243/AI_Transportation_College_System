"""Postgres backend (used when DATABASE_URL is set), behind the same small API the app uses with sqlite3.

The app's SQL is written for SQLite. This adapter translates the few SQLite-specific bits, so every
module keeps working unchanged:
  ?  -> %s                       INSERT OR IGNORE -> ... ON CONFLICT DO NOTHING
  MIN(a, b) (scalar) -> LEAST    SUM(x = 1) -> SUM(CASE WHEN x = 1 THEN 1 ELSE 0 END)
  cursor.lastrowid -> INSERT ... RETURNING id
  DDL: INTEGER PRIMARY KEY AUTOINCREMENT -> BIGSERIAL PRIMARY KEY, REAL -> DOUBLE PRECISION
Rows support both row["col"] and row[0], like sqlite3.Row.
"""
from __future__ import annotations

import atexit
import re
import threading
from functools import lru_cache

from psycopg_pool import ConnectionPool

# Tables whose primary key is an auto-generated integer "id" (INSERTs into these return it)
ID_TABLES = {"buses", "polls", "plans", "routes", "bus_positions", "payments", "trip_savings", "notifications",
             "broadcasts", "push_subscriptions", "trips", "fcm_tokens"}

_pool: ConnectionPool | None = None
_pool_lock = threading.Lock()


def pool(url: str) -> ConnectionPool:
    global _pool
    with _pool_lock:
        if _pool is None:
            _pool = ConnectionPool(url, min_size=1, max_size=10, open=True, timeout=30,
                                   kwargs={"autocommit": False, "prepare_threshold": None})
        return _pool


def close_pool():
    global _pool
    with _pool_lock:
        if _pool is not None:
            _pool.close()
            _pool = None


class Row(tuple):
    """Tuple that also answers row["column"], keys() and dict(row) - like sqlite3.Row."""
    _cols: tuple = ()

    def __new__(cls, values, cols):
        r = super().__new__(cls, values)
        r._cols = cols
        return r

    def __getitem__(self, key):
        if isinstance(key, str):
            return tuple.__getitem__(self, self._cols.index(key))
        return tuple.__getitem__(self, key)

    def keys(self):
        return list(self._cols)


_INSERT_TABLE = re.compile(r"^\s*INSERT\s+(?:OR\s+IGNORE\s+)?INTO\s+(\w+)", re.I)
_SCALAR_MIN = re.compile(r"\bMIN\(\s*([^(),]+?)\s*,\s*([^(),]+?)\s*\)", re.I)
_SUM_EQ = re.compile(r"\bSUM\(\s*([\w.]+\s*=\s*[\w.']+)\s*\)", re.I)


@lru_cache(maxsize=512)
def translate(sql: str, many: bool = False) -> tuple[str, bool]:
    """Returns (postgres_sql, returns_id)."""
    s = sql
    ignore = bool(re.match(r"^\s*INSERT\s+OR\s+IGNORE\s+INTO", s, re.I))
    if ignore:
        s = re.sub(r"^\s*INSERT\s+OR\s+IGNORE\s+INTO", "INSERT INTO", s, count=1, flags=re.I)
    s = _SCALAR_MIN.sub(r"LEAST(\1, \2)", s)
    s = _SUM_EQ.sub(r"SUM(CASE WHEN \1 THEN 1 ELSE 0 END)", s)
    s = s.replace("?", "%s")
    s = s.rstrip().rstrip(";")
    if ignore:
        s += " ON CONFLICT DO NOTHING"
    returns_id = False
    m = _INSERT_TABLE.match(sql)
    if m and not many and m.group(1).lower() in ID_TABLES and "RETURNING" not in s.upper():
        s += " RETURNING id"
        returns_id = True
    return s, returns_id


def translate_ddl(script: str) -> list[str]:
    s = re.sub(r"INTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT", "BIGSERIAL PRIMARY KEY", script, flags=re.I)
    s = re.sub(r"\bREAL\b", "DOUBLE PRECISION", s)
    s = re.sub(r"--[^\n]*", "", s)  # comments
    return [stmt.strip() for stmt in s.split(";") if stmt.strip()]


class Cursor:
    def __init__(self, cur, returns_id: bool):
        self._cur = cur
        self.lastrowid = None
        self.rowcount = cur.rowcount
        self._cols = tuple(d.name for d in cur.description) if cur.description else ()
        self._buffer = None
        if returns_id:
            r = cur.fetchone()
            self.lastrowid = r[0] if r else None

    def _wrap(self, values):
        return Row(values, self._cols) if values is not None else None

    def fetchone(self):
        return self._wrap(self._cur.fetchone()) if self._cols else None

    def fetchall(self):
        return [self._wrap(v) for v in self._cur.fetchall()] if self._cols else []

    def __iter__(self):
        return iter(self.fetchall())


class Connection:
    """The subset of sqlite3.Connection the app uses, on a pooled Postgres connection."""

    def __init__(self, url: str):
        self._pool = pool(url)
        self._conn = self._pool.getconn()

    def execute(self, sql, params=()):
        pg, returns_id = translate(sql)
        cur = self._conn.cursor()
        cur.execute(pg, tuple(params))
        return Cursor(cur, returns_id)

    def executemany(self, sql, seq):
        pg, _ = translate(sql, many=True)
        cur = self._conn.cursor()
        cur.executemany(pg, [tuple(p) for p in seq])
        return Cursor(cur, False)

    def executescript(self, script):
        cur = self._conn.cursor()
        for stmt in translate_ddl(script):
            cur.execute(stmt)

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        if self._conn is not None:
            try:
                self._conn.rollback()  # discard anything uncommitted before returning to the pool
            finally:
                self._pool.putconn(self._conn)
                self._conn = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, *_):
        if exc_type is None:
            self.commit()
        self.close()
        return False


def columns(conn: Connection, table: str) -> set[str]:
    return {r[0] for r in conn.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = ?", (table,))}


def drop_all(conn: Connection):
    """Used by `python -m app.seed --reset` with Postgres: remove every app table."""
    for (t,) in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = current_schema()").fetchall():
        conn.execute(f'DROP TABLE IF EXISTS "{t}" CASCADE')


atexit.register(close_pool)  # close connections cleanly when the server/script exits
