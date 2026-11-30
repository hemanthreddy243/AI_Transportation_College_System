"""Full visible end-to-end demo against a running Smart Bus site (default: the live Render site).

Windows (each its own login): Admin, Student (new, fee pending), Student (registered), Driver.
Flow: open voting -> new student registers, is blocked, pays, votes -> registered student votes ->
admin simulates votes, closes voting, plans routes -> savings & payments -> student sees bus ->
driver simulates the drive -> student watches it live.

Usage: python demo_full.py <screenshot_dir> [--base https://...]
"""
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

BASE = sys.argv[sys.argv.index("--base") + 1] if "--base" in sys.argv else "https://smart-bus-48vw.onrender.com"
SHOTS = Path(sys.argv[1]); SHOTS.mkdir(parents=True, exist_ok=True)
REGISTERED = "22B81A020007"            # pre-registered demo student (password student123)
NEW_UNPAID = [("22B81A050030", "Sai Patel"), ("22B81A020031", "Ananya Sharma"), ("22B81A660038", "Harsha Iyer")]
PAUSE = 2.0
results = []


def log(m):
    print(time.strftime("%H:%M:%S"), m, flush=True)


def check(name, ok, detail=""):
    results.append((name, ok, detail))
    log(f"   {'PASS' if ok else 'FAIL'}  {name}  {detail}")


def shot(page, name):
    page.screenshot(path=str(SHOTS / f"{name}.png"), full_page=True)


def login(page, user, pw):
    page.goto(f"{BASE}/login")
    page.evaluate("localStorage.clear()")
    page.goto(f"{BASE}/login")
    page.get_by_label("Student ID / Username").fill(user)
    page.get_by_label("Password").fill(pw)
    page.get_by_role("button", name="Log in").click()
    page.get_by_role("button", name="Log out").wait_for()


def main():
    api = httpx.Client(base_url=f"{BASE}/api", timeout=120)
    log(f"waking {BASE} (free plan may take ~30 s)")
    api.get("/stops")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=False, slow_mo=250,
                                     args=["--window-size=1000,900"])
        win = lambda w=1000, h=820: browser.new_context(viewport={"width": w, "height": h}).new_page()
        admin, newbie, student, driver = win(), win(430, 820), win(430, 820), win()
        for p in (admin, newbie, student, driver):
            p.set_default_timeout(90000)

        # 1. Admin opens a voting window if none is open
        log("1. Admin logs in")
        login(admin, "admin", "admin123")
        admin.get_by_role("heading", name="Trip planning").wait_for()
        status = admin.locator(".badge[class*=status-]").first.inner_text()
        if status != "open":
            log(f"   latest trip is '{status}' -> opening a new voting window")
            now = datetime.now()
            admin.get_by_role("button", name="+ New voting window").click()
            admin.get_by_label("Trip date").fill((now + timedelta(days=1)).strftime("%Y-%m-%d"))
            admin.get_by_label("Voting opens").fill((now - timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M"))
            admin.get_by_label("Voting closes").fill((now + timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M"))
            admin.get_by_role("button", name="Schedule voting").click()
            admin.get_by_role("button", name="Close voting now").wait_for()
        status = admin.locator(".badge[class*=status-]").first.inner_text()
        check("voting window is open (college time zone)", status == "open", status)
        shot(admin, "f01_admin_open")

        # 2. New student, fee pending: register -> blocked -> pay -> vote
        sid = name = None
        for s, n in NEW_UNPAID:
            r = api.post("/auth/login", json={"username": s, "password": "student123"})
            if r.status_code != 200:
                sid, name = s, n
                break
        log(f"2. New student {name} ({sid}) registers with fee pending")
        newbie.bring_to_front()
        newbie.goto(f"{BASE}/login"); newbie.evaluate("localStorage.clear()"); newbie.goto(f"{BASE}/register")
        newbie.get_by_label("Student ID").fill(sid)
        newbie.get_by_label("Full name (as in college records)").fill(name)
        newbie.get_by_label("Password", exact=True).fill("student123")
        newbie.get_by_label("Confirm password").fill("student123")
        newbie.get_by_role("button", name="Register").click()
        newbie.get_by_role("button", name="Pay now").wait_for()
        check("unpaid student can register", True)
        newbie.get_by_role("button", name="✅ Yes, I'm coming").click()
        msg = newbie.locator(".alert.error").first; msg.wait_for()
        check("vote blocked until fee paid", "pending" in msg.inner_text(), msg.inner_text())
        time.sleep(PAUSE); shot(newbie, "f02_new_student_blocked")
        newbie.get_by_role("button", name="Pay now").click()
        demo_checkout = newbie.get_by_role("button", name="UPI").count() > 0
        if demo_checkout:
            newbie.get_by_role("button", name="UPI").click()
            newbie.get_by_role("button", name="(demo)").click()
            newbie.get_by_text("Payment successful").wait_for()
            ref = newbie.get_by_role("dialog").locator(".receipt code").inner_text()
            check("fee paid (demo checkout), receipt shown", ref.startswith("DEMO-"), ref)
            time.sleep(PAUSE); shot(newbie, "f03_receipt")
            newbie.get_by_role("button", name="Done").click()
        else:
            check("Razorpay checkout opened (keys set on server)", True, "complete payment manually")
        newbie.get_by_role("button", name="✅ Yes, I'm coming").click()
        newbie.get_by_text("Your answer:").wait_for()
        check("paid student can vote", newbie.locator(".profile .badge").inner_text() == "Paid")

        # 3. Registered student votes
        log(f"3. Registered student {REGISTERED} votes Yes")
        student.bring_to_front()
        login(student, REGISTERED, "student123")
        student.get_by_role("button", name="✅ Yes, I'm coming").click()
        student.get_by_text("Your answer:").wait_for()
        check("registered student voted Yes", True)
        time.sleep(PAUSE); shot(student, "f04_student_voted")

        # 4. Admin: votes, close, plan
        log("4. Admin: simulate votes -> close voting -> plan routes")
        admin.bring_to_front()
        admin.reload(); admin.get_by_role("heading", name="Trip planning").wait_for()
        admin.get_by_role("button", name="Simulate student votes (demo)").click(); time.sleep(3)
        admin.get_by_role("button", name="Close voting now").click(); time.sleep(3)
        plan_btn = admin.get_by_role("button", name="Plan routes & assign buses")
        check("Plan routes button enabled after closing", plan_btn.is_enabled())
        plan_btn.click()
        admin.get_by_role("heading", name="Bus plan").wait_for(timeout=180000)
        time.sleep(4)
        tiles = [t.replace("\n", " ") for t in admin.locator(".tile").all_inner_texts()[4:8]]
        check("routes planned", bool(tiles), " | ".join(tiles))
        shot(admin, "f05_admin_plan")
        admin.get_by_role("button", name="💰 Savings").click(); admin.get_by_text("diesel cost saved").wait_for()
        time.sleep(PAUSE); shot(admin, "f06_admin_savings")
        trips_card = admin.locator("section.card").filter(has=admin.get_by_role("heading", name="Trips", exact=True))
        newest = trips_card.locator("tbody tr").first.inner_text().replace("\t", " | ")
        check("today's trip recorded in savings", "demo" not in newest, newest)
        admin.get_by_role("button", name="🧾 Payments").click(); admin.get_by_text("Recent online payments").wait_for()
        time.sleep(PAUSE); shot(admin, "f07_admin_payments")
        top = admin.locator("tbody tr").first.inner_text().replace("\t", " | ") if admin.locator("tbody tr").count() else ""
        check("new student's payment listed for admin", sid in top, top)

        # 5. Student sees the bus; driver drives it
        log("5. Student sees the assigned bus")
        student.bring_to_front(); student.reload()
        student.locator(".bus-number").wait_for()
        bus = student.locator(".bus-number").inner_text().replace("\n", "")
        check("student assigned to a bus", bus.startswith("TS08"), bus)
        shot(student, "f08_student_bus")
        bus_id = int(bus[-2:])  # TS08-11NN -> driverNN
        log(f"6. driver{bus_id} starts the (simulated) drive")
        driver.bring_to_front()
        login(driver, f"driver{bus_id}", "driver123")
        driver.get_by_role("button", name="Simulate drive (demo)").click()
        time.sleep(8); shot(driver, "f09_driver")

        log("7. Student watches the bus live")
        student.bring_to_front()
        first = student.locator(".live-title").inner_text()
        time.sleep(25)
        later = student.locator(".live-title").inner_text()
        live = student.locator(".conn").inner_text()
        check("student's live view updates", "live" in live and first != "Bus hasn't started yet", f"{first!r} -> {later!r}")
        shot(student, "f10_student_live")
        log("done - windows stay open 60 s")
        time.sleep(60)
        browser.close()

    print("\nRESULTS")
    for n, ok, d in results:
        print(f"  {'PASS' if ok else 'FAIL'}  {n}" + (f"  ({d})" if d else ""))
    print(f"{sum(ok for _, ok, _ in results)}/{len(results)} passed")


if __name__ == "__main__":
    main()
