"""Notifications: fee reminders, admin announcements and "your bus is ~20 min away" alerts.

Every notification is stored per user (the in-app inbox) and delivered on every channel the user has:
  * live in-app pop-up over the user's WebSocket (/api/ws/me), when the app/site is open
  * Web Push (VAPID) to subscribed browsers / installed PWA, even when closed
  * (later) Firebase Cloud Messaging for the Android app, once a Firebase project is configured
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import clock, config, tracking
from .auth import current_user, require_role
from .college_db import get_directory
from .db import get_db, session
from .hub import hub
from . import fcm

log = logging.getLogger(__name__)
router = APIRouter()
admin = require_role("admin")


# ---------------------------------------------------------------- create + deliver

def create(db, usernames: list[str], kind: str, title: str, body: str, url: str | None = None,
           broadcast_id: int | None = None) -> list[dict]:
    now = clock.now_iso()
    items = []
    for u in dict.fromkeys(usernames):  # de-duplicate, keep order
        cur = db.execute(
            """INSERT INTO notifications (username, kind, title, body, url, broadcast_id, created_at)
               VALUES (?,?,?,?,?,?,?)""", (u, kind, title, body, url, broadcast_id, now))
        items.append({"id": cur.lastrowid, "username": u, "kind": kind, "title": title, "body": body,
                      "url": url, "created_at": now, "read_at": None})
    return items


async def deliver(items: list[dict]):
    """Push to open apps now; send Web Push in a worker thread (network calls)."""
    for it in items:
        await hub.notify_user(it["username"], {"type": "notification", "data": it})
    if items and config.VAPID_PRIVATE_KEY:
        asyncio.get_running_loop().run_in_executor(None, send_web_push, items)
    if items and fcm.enabled():
        asyncio.get_running_loop().run_in_executor(None, fcm.send, items)


def send_web_push(items: list[dict]):
    try:
        from pywebpush import WebPushException, webpush
    except ImportError:
        log.warning("pywebpush not installed; skipping phone notifications")
        return
    with session() as db:
        for it in items:
            subs = db.execute("SELECT * FROM push_subscriptions WHERE username = ?", (it["username"],)).fetchall()
            payload = json.dumps({"title": it["title"], "body": it["body"], "url": it["url"] or "/", "tag": it["kind"]})
            for s in subs:
                try:
                    webpush(subscription_info={"endpoint": s["endpoint"], "keys": {"p256dh": s["p256dh"], "auth": s["auth"]}},
                            data=payload, vapid_private_key=config.VAPID_PRIVATE_KEY,
                            vapid_claims={"sub": config.VAPID_SUBJECT}, ttl=3600, timeout=10)
                except WebPushException as e:
                    status = getattr(e.response, "status_code", None)
                    if status in (404, 410):  # subscription expired or revoked
                        db.execute("DELETE FROM push_subscriptions WHERE id = ?", (s["id"],))
                    else:
                        log.warning("web push failed (%s): %s", status, e)
                except Exception as e:  # network trouble must never break the app
                    log.warning("web push error: %s", e)


# ---------------------------------------------------------------- audiences

def students_all(db) -> list[str]:
    return [r[0] for r in db.execute("SELECT username FROM users WHERE role = 'student' ORDER BY username")]


def students_unpaid(db) -> list[str]:
    d = get_directory()
    out = []
    for u in students_all(db):
        rec = d.lookup(u)
        if rec is not None and not rec.fee_paid:
            out.append(u)
    return out


def riders_of_bus(db, bus_id: int) -> list[str]:
    return [r[0] for r in db.execute(
        """SELECT username FROM assignments WHERE bus_id = ?
           AND poll_id = (SELECT poll_id FROM plans ORDER BY id DESC LIMIT 1)""", (bus_id,))]


# ---------------------------------------------------------------- "bus is ~20 min away"

def arrival_alerts(db, bus_id: int, live: dict) -> list[dict]:
    """Called on every GPS fix. Alerts each rider once per trip when their stop is <= ARRIVAL_ALERT_MIN away."""
    if live.get("state") != "live":
        return []
    route = tracking.current_route(db, bus_id)
    if route is None:
        return []
    bus = db.execute("SELECT number FROM buses WHERE id = ?", (bus_id,)).fetchone()
    items = []
    for stop in live.get("stops", []):
        eta = stop.get("eta_min")
        if stop.get("status") != "upcoming" or eta is None or eta > config.ARRIVAL_ALERT_MIN:
            continue
        riders = [r[0] for r in db.execute(
            """SELECT a.username FROM assignments a
               JOIN votes v ON v.poll_id = a.poll_id AND v.username = a.username
               WHERE a.poll_id = ? AND a.bus_id = ? AND v.stop_id = ?
                 AND NOT EXISTS (SELECT 1 FROM arrival_alerts x WHERE x.poll_id = a.poll_id AND x.username = a.username)""",
            (route["poll_id"], bus_id, stop["id"]))]
        if not riders:
            continue
        db.executemany("INSERT OR IGNORE INTO arrival_alerts (poll_id, username, sent_at) VALUES (?,?,?)",
                       [(route["poll_id"], u, clock.now_iso()) for u in riders])
        mins = max(1, round(eta))
        at = (clock.now() + timedelta(minutes=eta)).strftime("%I:%M %p").lstrip("0")
        items += create(db, riders, "bus_arrival", f"Bus {bus['number']} is ~{mins} min away",
                        f"Head to {stop['name']} now. Expected around {at}.", url="/")
    return items


# ---------------------------------------------------------------- inbox API (every role)

@router.get("/api/me/notifications")
def my_notifications(user=Depends(current_user), db=Depends(get_db)):
    rows = [dict(r) for r in db.execute(
        "SELECT * FROM notifications WHERE username = ? ORDER BY id DESC LIMIT 50", (user["username"],))]
    unread = db.execute("SELECT COUNT(*) FROM notifications WHERE username = ? AND read_at IS NULL",
                        (user["username"],)).fetchone()[0]
    return {"unread": unread, "items": rows}


class ReadIn(BaseModel):
    ids: list[int] | None = None  # None = mark everything read


@router.post("/api/me/notifications/read")
def mark_read(body: ReadIn, user=Depends(current_user), db=Depends(get_db)):
    now = clock.now_iso()
    if body.ids:
        q = ",".join("?" * len(body.ids))
        db.execute(f"UPDATE notifications SET read_at = ? WHERE username = ? AND read_at IS NULL AND id IN ({q})",
                   (now, user["username"], *body.ids))
    else:
        db.execute("UPDATE notifications SET read_at = ? WHERE username = ? AND read_at IS NULL", (now, user["username"]))
    return {"ok": True}


# ---------------------------------------------------------------- Web Push subscription

@router.get("/api/push/key")
def push_key():
    return {"public_key": config.VAPID_PUBLIC_KEY or None, "fcm": fcm.enabled()}


class FcmTokenIn(BaseModel):
    token: str = Field(min_length=20, max_length=4096)


@router.post("/api/me/push/fcm-token")
def save_fcm_token(body: FcmTokenIn, user=Depends(current_user), db=Depends(get_db)):
    """The Android app registers its Firebase token after the user allows notifications."""
    db.execute("""INSERT INTO fcm_tokens (username, token, created_at) VALUES (?,?,?)
                  ON CONFLICT(token) DO UPDATE SET username = excluded.username""",
               (user["username"], body.token, clock.now_iso()))
    return {"ok": True}


class SubKeys(BaseModel):
    p256dh: str = Field(min_length=10, max_length=200)
    auth: str = Field(min_length=10, max_length=100)


class SubscribeIn(BaseModel):
    endpoint: str = Field(min_length=10, max_length=1000, pattern=r"^https://")
    keys: SubKeys


@router.post("/api/me/push/subscribe")
def subscribe(body: SubscribeIn, user=Depends(current_user), db=Depends(get_db)):
    db.execute(
        """INSERT INTO push_subscriptions (username, endpoint, p256dh, auth, created_at) VALUES (?,?,?,?,?)
           ON CONFLICT(endpoint) DO UPDATE SET username = excluded.username, p256dh = excluded.p256dh, auth = excluded.auth""",
        (user["username"], body.endpoint, body.keys.p256dh, body.keys.auth, clock.now_iso()))
    return {"ok": True}


class UnsubscribeIn(BaseModel):
    endpoint: str


@router.post("/api/me/push/unsubscribe")
def unsubscribe(body: UnsubscribeIn, user=Depends(current_user), db=Depends(get_db)):
    db.execute("DELETE FROM push_subscriptions WHERE endpoint = ? AND username = ?", (body.endpoint, user["username"]))
    return {"ok": True}


# ---------------------------------------------------------------- admin: announcements + fee reminders

class AnnounceIn(BaseModel):
    title: str = Field(min_length=1, max_length=80)
    body: str = Field(min_length=1, max_length=500)
    audience: str = Field(pattern="^(all|unpaid|bus)$")
    bus_id: int | None = None


async def _broadcast(db, user, kind, title, body, audience, usernames, url="/"):
    cur = db.execute(
        "INSERT INTO broadcasts (kind, title, body, audience, sent_count, created_at, created_by) VALUES (?,?,?,?,?,?,?)",
        (kind, title, body, audience, len(set(usernames)), clock.now_iso(), user["username"]))
    items = create(db, usernames, kind, title, body, url=url, broadcast_id=cur.lastrowid)
    db.commit()
    await deliver(items)
    return {"sent": len(items), "broadcast_id": cur.lastrowid}


@router.post("/api/admin/notifications")
async def announce(body: AnnounceIn, user=Depends(admin), db=Depends(get_db)):
    if body.audience == "bus":
        if not body.bus_id:
            raise HTTPException(400, "Choose a bus")
        bus = db.execute("SELECT number FROM buses WHERE id = ?", (body.bus_id,)).fetchone()
        if bus is None:
            raise HTTPException(404, "Bus not found")
        users, label = riders_of_bus(db, body.bus_id), f"riders of bus {bus['number']}"
    elif body.audience == "unpaid":
        users, label = students_unpaid(db), "students with fee pending"
    else:
        users, label = students_all(db), "all students"
    if not users:
        raise HTTPException(400, f"No one to notify ({label})")
    return await _broadcast(db, user, "announcement", body.title, body.body, label, users)


@router.post("/api/admin/notifications/fee-reminder")
async def fee_reminder(user=Depends(admin), db=Depends(get_db)):
    from .billing import get_settings
    s = get_settings(db)
    users = students_unpaid(db)
    if not users:
        raise HTTPException(400, "Every registered student has paid. Nothing to send.")
    title = "Transport fee pending"
    body = (f"Your transport fee of ₹{int(s['transport_fee']):,} for {s['academic_year']} is pending. "
            "Pay it in the Smart Bus app to keep booking your bus seat.")
    return await _broadcast(db, user, "fee_reminder", title, body, "students with fee pending", users)


@router.get("/api/admin/notifications")
def broadcasts(_=Depends(admin), db=Depends(get_db)):
    history = [dict(r) | {"read": db.execute(
        "SELECT COUNT(*) FROM notifications WHERE broadcast_id = ? AND read_at IS NOT NULL", (r["id"],)).fetchone()[0]}
        for r in db.execute("SELECT * FROM broadcasts ORDER BY id DESC LIMIT 30")]
    unregistered_unpaid = sum(1 for s in get_directory().all_students() if not s.fee_paid) - len(students_unpaid(db))
    return {
        "history": history,
        "students": len(students_all(db)),
        "unpaid_registered": len(students_unpaid(db)),
        "unpaid_unregistered": max(0, unregistered_unpaid),
        "push_subscribers": db.execute(
            """SELECT COUNT(DISTINCT username) FROM (SELECT username FROM push_subscriptions
               UNION SELECT username FROM fcm_tokens) u""").fetchone()[0],
        "app_devices": db.execute("SELECT COUNT(*) FROM fcm_tokens").fetchone()[0],
        "fcm_enabled": fcm.enabled(),
        "arrival_alert_min": config.ARRIVAL_ALERT_MIN,
    }
