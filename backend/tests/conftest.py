import os

# Keep tests fast and offline: straight-line distances instead of calling the OSRM server.
os.environ.setdefault("ROUTING_PROVIDER", "straight")

# NEVER let tests touch a real database from backend/.env (they wipe their database before each test).
# Postgres tests only run against TEST_DATABASE_URL (see below).
os.environ["DATABASE_URL"] = ""


# Tests must not pick up real Razorpay keys from backend/.env: demo checkout unless a test enables it.
for _k in ("RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET", "RAZORPAY_WEBHOOK_SECRET"):
    os.environ[_k] = ""

# Tests never send real phone notifications unless a test enables it.
os.environ["VAPID_PUBLIC_KEY"] = ""
os.environ["VAPID_PRIVATE_KEY"] = ""

# Tests never use a real Firebase key, even if backend/firebase-service-account.json exists.
os.environ["FIREBASE_CREDENTIALS_FILE"] = ""
os.environ["FIREBASE_CREDENTIALS_JSON"] = ""
os.environ["FIREBASE_CREDENTIALS_B64"] = ""

# Postgres mode: TEST_DATABASE_URL=postgresql://... runs every test against Postgres with a fresh schema.
import pytest  # noqa: E402

_PG_URL = os.environ.get("TEST_DATABASE_URL", "")


@pytest.fixture(autouse=True)
def _fresh_postgres(monkeypatch):
    if not _PG_URL:
        yield
        return
    import psycopg
    with psycopg.connect(_PG_URL, autocommit=True) as c:
        c.execute("DROP SCHEMA IF EXISTS public CASCADE")
        c.execute("CREATE SCHEMA public")
    monkeypatch.setenv("DATABASE_URL", _PG_URL)
    yield
    import sys
    mod = sys.modules.get("app.pgdb")
    if mod is not None:
        mod.close_pool()
