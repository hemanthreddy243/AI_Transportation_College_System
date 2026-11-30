from dbq import AppDB  # noqa: E402
import time

from test_api import admin, client, login, register  # noqa: F401


def headers_for(client, username, password="student123"):
    return login(client, username, password)


def inbox(client, h):
    return client.get("/api/me/notifications", headers=h).json()


def plan_trip(client, admin):
    poll = client.get("/api/admin/polls", headers=admin).json()[0]
    client.post(f"/api/admin/polls/{poll['id']}/simulate-votes", json={"turnout": 0.7}, headers=admin)
    client.post(f"/api/admin/polls/{poll['id']}/close", headers=admin)
    return poll, client.post(f"/api/admin/polls/{poll['id']}/plan", headers=admin).json()


def test_announcement_reaches_all_students_and_inbox_marks_read(client, admin):
    r = client.post("/api/admin/notifications", headers=admin,
                    json={"title": "Holiday", "body": "No buses on Friday.", "audience": "all"})
    assert r.status_code == 200, r.text
    sent = r.json()["sent"]
    stats = client.get("/api/admin/notifications", headers=admin).json()
    assert sent == stats["students"] > 0 and stats["history"][0]["title"] == "Holiday"
    import sqlite3, os
    sid = AppDB().execute("SELECT username FROM users WHERE role='student' LIMIT 1").fetchone()[0]
    h = headers_for(client, sid)
    box = inbox(client, h)
    assert box["unread"] == 1 and box["items"][0]["body"] == "No buses on Friday."
    client.post("/api/me/notifications/read", headers=h, json={})
    assert inbox(client, h)["unread"] == 0
    assert client.post("/api/admin/notifications", headers=h, json={"title": "x", "body": "y", "audience": "all"}).status_code == 403


def test_fee_reminder_only_goes_to_unpaid_students(client, admin):
    from app.college_db import get_directory
    import sqlite3, os
    taken = {r[0] for r in AppDB().execute("SELECT username FROM users")}
    unpaid = [s for s in get_directory().all_students() if not s.fee_paid and s.student_id not in taken][:2]
    for s in unpaid:
        register(client, s.student_id, s.name, "student123")
    r = client.post("/api/admin/notifications/fee-reminder", headers=admin).json()
    assert r["sent"] == 2
    assert inbox(client, headers_for(client, unpaid[0].student_id))["items"][0]["kind"] == "fee_reminder"
    paid = AppDB().execute(
        "SELECT username FROM users WHERE role='student' AND username NOT IN (?,?) LIMIT 1", (unpaid[0].student_id, unpaid[1].student_id)).fetchone()[0]
    assert inbox(client, headers_for(client, paid))["unread"] == 0
    # after paying, no more reminders
    client.post("/api/me/fee/pay", json={"method": "upi"}, headers=headers_for(client, unpaid[0].student_id))
    assert client.post("/api/admin/notifications/fee-reminder", headers=admin).json()["sent"] == 1


def test_bus_audience_gets_only_that_buses_riders(client, admin):
    _, plan = plan_trip(client, admin)
    route = plan["routes"][0]
    r = client.post("/api/admin/notifications", headers=admin,
                    json={"title": "Running late", "body": "10 min late", "audience": "bus", "bus_id": route["bus_id"]}).json()
    assert r["sent"] == route["load"]


def test_bus_arrival_alert_once_per_rider(client, admin, monkeypatch):
    from app import config
    import sqlite3, os
    poll, plan = plan_trip(client, admin)
    route = next(r for r in plan["routes"] if len(r["stops"]) >= 2)
    db = AppDB()
    rider_first = db.execute("""SELECT a.username FROM assignments a JOIN votes v ON v.poll_id=a.poll_id AND v.username=a.username
        WHERE a.poll_id=? AND a.bus_id=? AND v.stop_id=? LIMIT 1""", (poll["id"], route["bus_id"], route["stops"][0]["id"])).fetchone()[0]
    rider_second = db.execute("""SELECT a.username FROM assignments a JOIN votes v ON v.poll_id=a.poll_id AND v.username=a.username
        WHERE a.poll_id=? AND a.bus_id=? AND v.stop_id=? LIMIT 1""", (poll["id"], route["bus_id"], route["stops"][1]["id"])).fetchone()[0]
    h2 = headers_for(client, rider_second)
    drv = login(client, f"driver{route['bus_id']}", "driver123")
    client.post("/api/driver/trip/start", headers=drv)
    first = route["stops"][0]

    monkeypatch.setattr(config, "ARRIVAL_ALERT_MIN", 0.01)    # bus far away: nobody alerted yet
    client.post("/api/driver/location", headers=drv, json={"lat": first["lat"], "lng": first["lng"]})
    assert inbox(client, h2)["unread"] == 0

    monkeypatch.setattr(config, "ARRIVAL_ALERT_MIN", 10_000)  # now every upcoming stop is "within" the window
    token = h2["Authorization"].split()[1]
    with client.websocket_connect(f"/api/ws/me?token={token}") as ws:
        client.post("/api/driver/location", headers=drv, json={"lat": first["lat"], "lng": first["lng"]})
        msg = ws.receive_json()
    assert msg["type"] == "notification" and msg["data"]["kind"] == "bus_arrival"
    assert route["stops"][1]["name"] in msg["data"]["body"] and route["bus_number"] in msg["data"]["title"]
    client.post("/api/driver/location", headers=drv, json={"lat": first["lat"], "lng": first["lng"]})  # again
    box = inbox(client, h2)
    assert [i["kind"] for i in box["items"]].count("bus_arrival") == 1          # only once
    # the rider whose stop the bus is already at isn't told "~N min away"
    assert all(i["kind"] != "bus_arrival" for i in inbox(client, headers_for(client, rider_first))["items"])


def test_web_push_sent_and_expired_subscription_removed(client, admin, monkeypatch):
    from app import config
    import pywebpush, sqlite3, os
    monkeypatch.setattr(config, "VAPID_PRIVATE_KEY", "test-key")
    sent = []

    class Gone:
        status_code = 410

    def fake_webpush(subscription_info, data, **kw):
        sent.append((subscription_info["endpoint"], data))
        if "expired" in subscription_info["endpoint"]:
            raise pywebpush.WebPushException("gone", response=Gone())

    monkeypatch.setattr(pywebpush, "webpush", fake_webpush)
    sid = AppDB().execute("SELECT username FROM users WHERE role='student' LIMIT 1").fetchone()[0]
    h = headers_for(client, sid)
    keys = {"p256dh": "B" * 20, "auth": "A" * 16}
    client.post("/api/me/push/subscribe", headers=h, json={"endpoint": "https://push.example/ok", "keys": keys})
    client.post("/api/me/push/subscribe", headers=h, json={"endpoint": "https://push.example/expired", "keys": keys})
    client.post("/api/admin/notifications", headers=admin, json={"title": "Hi", "body": "Test", "audience": "all"})
    for _ in range(50):  # web push runs in a worker thread
        if len([s for s in sent if "push.example" in s[0]]) >= 2:
            break
        time.sleep(0.1)
    endpoints = {s[0] for s in sent}
    assert {"https://push.example/ok", "https://push.example/expired"} <= endpoints
    time.sleep(0.3)
    left = {r[0] for r in AppDB().execute("SELECT endpoint FROM push_subscriptions")}
    assert left == {"https://push.example/ok"}


def test_fcm_sends_to_android_devices_and_drops_dead_tokens(client, admin, monkeypatch):
    import requests
    from app import fcm

    class FakeCreds:
        valid, token = True, "access-token"

    monkeypatch.setattr(fcm, "_load", lambda: (FakeCreds(), "smart-bus-test"))
    calls = []

    class Resp:
        def __init__(self, code, body=None): self.status_code, self._b, self.text = code, body or {}, ""
        def json(self): return self._b

    def fake_post(url, json, timeout, headers):
        calls.append((url, json, headers))
        return Resp(404, {"error": {"status": "NOT_FOUND"}}) if json["message"]["token"].startswith("dead") else Resp(200)

    monkeypatch.setattr(requests, "post", fake_post)
    assert client.get("/api/push/key").json()["fcm"] is True
    sid = AppDB().execute("SELECT username FROM users WHERE role='student' LIMIT 1").fetchone()[0]
    h = headers_for(client, sid)
    client.post("/api/me/push/fcm-token", headers=h, json={"token": "live-token-" + "x" * 30})
    client.post("/api/me/push/fcm-token", headers=h, json={"token": "dead-token-" + "x" * 30})
    client.post("/api/admin/notifications", headers=admin, json={"title": "App push", "body": "Hello phones", "audience": "all"})
    for _ in range(50):
        if len([c for c in calls if c[1]["message"]["notification"]["title"] == "App push"]) >= 2:
            break
        time.sleep(0.1)
    mine = [c for c in calls if c[1]["message"]["notification"]["title"] == "App push"]
    assert len(mine) == 2
    url, msg, hdrs = mine[0]
    assert url.endswith("/projects/smart-bus-test/messages:send") and hdrs["Authorization"] == "Bearer access-token"
    assert msg["message"]["notification"]["body"] == "Hello phones" and msg["message"]["android"]["priority"] == "high"
    time.sleep(0.3)
    left = {r[0] for r in AppDB().execute("SELECT token FROM fcm_tokens")}
    assert left == {"live-token-" + "x" * 30}
