"""Firebase Cloud Messaging (HTTP v1) sender for the Android app.

Enabled when a Firebase service-account key is available: backend/firebase-service-account.json
(git-ignored) locally, or the FIREBASE_CREDENTIALS_JSON setting on Render. Without it, nothing is sent
and the rest of the app works as before.
"""
from __future__ import annotations

import json
import logging
import os
import threading

from . import config
from .db import session

log = logging.getLogger(__name__)
SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
_lock = threading.Lock()
_creds = None
_project = None


def _load():
    """Returns (credentials, project_id) or (None, None)."""
    global _creds, _project
    with _lock:
        if _creds is not None:
            return _creds, _project
        info = None
        if config.FIREBASE_CREDENTIALS_B64:
            import base64
            info = json.loads(base64.b64decode(config.FIREBASE_CREDENTIALS_B64).decode("utf-8"))
        elif config.FIREBASE_CREDENTIALS_JSON:
            info = json.loads(config.FIREBASE_CREDENTIALS_JSON)
        elif config.FIREBASE_CREDENTIALS_FILE and os.path.exists(config.FIREBASE_CREDENTIALS_FILE):
            with open(config.FIREBASE_CREDENTIALS_FILE, encoding="utf-8") as f:
                info = json.load(f)
        if not info:
            return None, None
        from google.oauth2 import service_account
        _creds = service_account.Credentials.from_service_account_info(info, scopes=[SCOPE])
        _project = info["project_id"]
        return _creds, _project


def enabled() -> bool:
    try:
        return _load()[0] is not None
    except Exception as e:  # malformed key: log once, keep the app running
        log.warning("Firebase key unusable: %s", e)
        return False


def _access_token(creds) -> str:
    import google.auth.transport.requests
    with _lock:
        if not creds.valid:
            creds.refresh(google.auth.transport.requests.Request())
        return creds.token


def send(items: list[dict]):
    """Send each notification to every Android device of its user. Runs in a worker thread."""
    import requests
    creds, project = _load()
    if creds is None:
        return
    url = f"https://fcm.googleapis.com/v1/projects/{project}/messages:send"
    try:
        token = _access_token(creds)
    except Exception as e:
        log.warning("Firebase auth failed: %s", e)
        return
    with session() as db:
        for it in items:
            for row in db.execute("SELECT id, token FROM fcm_tokens WHERE username = ?", (it["username"],)).fetchall():
                message = {"message": {
                    "token": row["token"],
                    "notification": {"title": it["title"], "body": it["body"]},
                    "data": {"kind": it["kind"], "url": it.get("url") or "/"},
                    "android": {"priority": "high", "notification": {"channel_id": "smartbus", "tag": it["kind"]}},
                }}
                try:
                    r = requests.post(url, json=message, timeout=10, headers={"Authorization": f"Bearer {token}"})
                except requests.RequestException as e:
                    log.warning("FCM network error: %s", e)
                    continue
                if r.status_code == 200:
                    continue
                status = ""
                try:
                    status = r.json().get("error", {}).get("status", "")
                except ValueError:
                    pass
                if r.status_code == 404 or status in ("NOT_FOUND", "UNREGISTERED", "INVALID_ARGUMENT"):
                    db.execute("DELETE FROM fcm_tokens WHERE id = ?", (row["id"],))  # app uninstalled / token rotated
                else:
                    log.warning("FCM send failed %s: %s", r.status_code, r.text[:200])
