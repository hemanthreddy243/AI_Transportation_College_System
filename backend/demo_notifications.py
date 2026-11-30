"""Visible demo of notifications: fee reminder, admin announcement, and "bus ~20 min away".

Windows: Admin · Student with fee pending · Student rider · Driver.
Usage: python demo_notifications.py <screenshot_dir> [--base http://localhost:8040]
"""
import sqlite3
import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

BASE = sys.argv[sys.argv.index("--base") + 1] if "--base" in sys.argv else "http://localhost:8040"
SHOTS = Path(sys.argv[1]); SHOTS.mkdir(parents=True, exist_ok=True)
DATA = Path(sys.argv[sys.argv.index("--data") + 1]) if "--data" in sys.argv else None
results = []


def log(m):
    print(time.strftime("%H:%M:%S"), m, flush=True)


def check(name, ok, detail=""):
    results.append((name, ok, detail)); log(f"   {'PASS' if ok else 'FAIL'}  {name}  {detail}")


def login(page, user, pw):
    page.goto(f"{BASE}/login"); page.evaluate("localStorage.clear()"); page.goto(f"{BASE}/login")
    page.get_by_label("Student ID / Username").fill(user); page.get_by_label("Password").fill(pw)
    page.get_by_role("button", name="Log in").click(); page.get_by_role("button", name="Log out").wait_for()
    page.add_style_tag(content=".topbar{position:static !important}")


def wait_toast(page, contains, timeout=90):
    t0 = time.time()
    while time.time() - t0 < timeout:
        t = page.locator(".toast")
        if t.count() and contains.lower() in t.inner_text().lower():
            return t.inner_text().replace("\n", " · ")
        time.sleep(0.5)
    return None


def main():
    api = httpx.Client(base_url=f"{BASE}/api", timeout=120)
    # pick an unpaid college student who isn't registered yet, and register them (fee stays pending)
    col = sqlite3.connect(DATA / "college.db"); app = sqlite3.connect(DATA / "app.db")
    taken = {r[0] for r in app.execute("SELECT username FROM users")}
    unpaid_sid, unpaid_name = next(r for r in col.execute("SELECT student_id, name FROM students WHERE fee_paid=0") if r[0] not in taken)
    api.post("/auth/register", json={"student_id": unpaid_sid, "name": unpaid_name, "password": "student123"})

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=False, slow_mo=200, args=["--window-size=1000,900"])
        mk = lambda w=430, h=820: browser.new_context(viewport={"width": w, "height": h}, permissions=["notifications"]).new_page()
        admin, unpaid, rider, driver = mk(1000, 820), mk(), mk(), mk(1000, 820)
        for p in (admin, unpaid, rider, driver):
            p.set_default_timeout(90000)

        log("1. Admin plans today's trip (votes -> close -> plan)")
        login(admin, "admin", "admin123")
        admin.get_by_role("heading", name="Trip planning").wait_for()
        admin.get_by_role("button", name="Simulate student votes (demo)").click(); time.sleep(2)
        admin.get_by_role("button", name="Close voting now").click(); time.sleep(2)
        admin.get_by_role("button", name="Plan routes & assign buses").click()
        admin.get_by_role("heading", name="Bus plan").wait_for(timeout=180000)
        # a rider of a route with 2+ stops, sitting at the 2nd stop (so the bus approaches them)
        tok = api.post("/auth/login", json={"username": "admin", "password": "admin123"}).json()["token"]
        poll = api.get("/admin/polls", headers={"Authorization": f"Bearer {tok}"}).json()[0]
        plan = api.get(f"/admin/polls/{poll['id']}/plan", headers={"Authorization": f"Bearer {tok}"}).json()["plan"]
        route = next(r for r in plan["routes"] if len(r["stops"]) >= 2)
        rider_sid = app.execute("""SELECT a.username FROM assignments a JOIN votes v ON v.poll_id=a.poll_id AND v.username=a.username
            WHERE a.poll_id=? AND a.bus_id=? AND v.stop_id=? LIMIT 1""", (poll["id"], route["bus_id"], route["stops"][1]["id"])).fetchone()[0]
        log(f"   rider {rider_sid} waits at {route['stops'][1]['name']} for {route['bus_number']}")

        log("2. Both students open the app")
        login(unpaid, unpaid_sid, "student123")
        login(rider, rider_sid, "student123")
        rider.locator(".bell").click()
        btn = rider.get_by_role("button", name="🔔 Get notifications on this phone")
        if btn.count():
            btn.click(); time.sleep(4)
            note = rider.locator(".notif-panel .small.muted").first.inner_text() if rider.locator(".notif-panel .small.muted").count() else ""
            check("rider turned on phone notifications (Web Push)", "Done" in note, note[:90])
        rider.screenshot(path=str(SHOTS / "n1_rider_bell.png"))
        rider.get_by_role("button", name="Close").click()

        log("3. Admin sends the fee reminder")
        admin.bring_to_front()
        admin.get_by_role("button", name="📣 Notify").click()
        admin.get_by_role("button", name="Send fee reminder").click()
        admin.get_by_text("Fee reminder sent to").wait_for()
        unpaid.bring_to_front()
        t = wait_toast(unpaid, "fee pending", 20)
        check("unpaid student got the fee reminder instantly", bool(t), t or "")
        unpaid.screenshot(path=str(SHOTS / "n2_fee_reminder_toast.png"))
        rider_box = api.get("/me/notifications", headers={"Authorization": "Bearer " + api.post("/auth/login", json={"username": rider_sid, "password": "student123"}).json()["token"]}).json()
        check("paid rider did NOT get a fee reminder", all(i["kind"] != "fee_reminder" for i in rider_box["items"]))

        log("4. Admin posts an announcement to all students")
        admin.bring_to_front()
        admin.get_by_label("Title").fill("Exam week timings")
        admin.get_by_label("Message").fill("From Monday, buses leave campus at 4:30 pm instead of 5:00 pm.")
        admin.get_by_role("button", name="Send announcement").click()
        admin.get_by_text("Sent to").wait_for()
        t1 = wait_toast(unpaid, "Exam week", 20); t2 = wait_toast(rider, "Exam week", 20)
        check("announcement reached both students", bool(t1 and t2), t2 or "")
        rider.bring_to_front(); rider.screenshot(path=str(SHOTS / "n3_announcement_toast.png"))
        admin.screenshot(path=str(SHOTS / "n4_admin_notify.png"), full_page=True)

        log(f"5. driver{route['bus_id']} drives; rider should be alerted ~20 min before")
        login(driver, f"driver{route['bus_id']}", "driver123")
        driver.get_by_role("button", name="Simulate drive (demo)").click()
        rider.bring_to_front()
        t = wait_toast(rider, "min away", 180)
        check("rider got 'bus ~N min away' alert", bool(t), t or "")
        rider.screenshot(path=str(SHOTS / "n5_bus_alert_toast.png"))
        time.sleep(15)
        box = api.get("/me/notifications", headers={"Authorization": "Bearer " + api.post("/auth/login", json={"username": rider_sid, "password": "student123"}).json()["token"]}).json()
        check("bus alert sent only once", [i["kind"] for i in box["items"]].count("bus_arrival") == 1)
        rider.locator(".bell").click(); time.sleep(1)
        rider.screenshot(path=str(SHOTS / "n6_rider_inbox.png"))
        subs = sqlite3.connect(DATA / "app.db").execute("SELECT COUNT(*) FROM push_subscriptions").fetchone()[0]
        check("phone notification subscription stored on server", subs >= 1, f"{subs} subscription(s)")
        log("done - windows stay open 40 s"); time.sleep(40)
        browser.close()

    print("\nRESULTS")
    for n, ok, d in results:
        print(f"  {'PASS' if ok else 'FAIL'}  {n}" + (f"  ({d})" if d else ""))
    print(f"{sum(ok for _, ok, _ in results)}/{len(results)} passed")


if __name__ == "__main__":
    main()
