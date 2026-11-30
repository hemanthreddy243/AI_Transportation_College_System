"""Tiny test helper: run a query on whichever database the app is using (SQLite or Postgres)."""


class _Result(list):
    def fetchone(self):
        return self[0] if self else None

    def fetchall(self):
        return list(self)


class AppDB:
    def execute(self, sql, params=()):
        from app.db import connect
        c = connect()
        try:
            return _Result(c.execute(sql, params).fetchall())
        finally:
            c.close()

    def close(self):
        pass
