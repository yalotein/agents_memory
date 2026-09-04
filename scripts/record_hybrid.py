#!/usr/bin/env python3
"""One-take UI demo: Playwright drives a headed Chrome on the recording display
(all input via CDP - reliable) while xdotool animates the real system cursor to
each target element for visual effect. ffmpeg captures the display continuously.
"""
import subprocess
import sys
import time
sys.path.insert(0, "/home/xiaozhou/Projects/agents_memory/scripts")
from playwright.sync_api import sync_playwright

BASE = "http://localhost:9222"
DIA = "b1f29430a63411f18d9a92000768556b"
KB = "50efbc4ca63111f1afb292000768556b"
EMAIL, PASSWORD = "demo@agents-memory.dev", "Demo123456"
DISP = ":77"
ENV = {"DISPLAY": DISP, "PATH": "/usr/bin:/bin"}

def glide(x, y, steps=20):
    subprocess.run(["xdotool", "mousemove", "--sync", str(int(x)), str(int(y))],
                   env=ENV, check=False)
    time.sleep(0.3)

def glide_click(x, y):
    """Slide the visible cursor to the element, click via CDP, small pulse."""
    glide(x, y)
    subprocess.run(["xdotool", "click", "1"], env=ENV, check=False)  # visual click
    time.sleep(0.15)

def center(box):
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2

with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=False,
                          args=["--no-sandbox", "--test-type", "--disable-infobars",
                                "--window-size=1600,900", "--window-position=0,0",
                                "--disable-features=ChromeWhatsNewUI",
                                "--disable-session-crashed-bubble", "--no-first-run",
                                "--no-default-browser-check"])
    ctx = b.new_context(viewport={"width": 1600, "height": 900}, device_scale_factor=1)
    pg = ctx.new_page()

    # ---- login ----
    pg.goto(f"{BASE}/login", wait_until="domcontentloaded")
    pg.wait_for_timeout(2500)

    email = pg.locator('input[name="email"]').first
    x, y = center(email.bounding_box())
    glide_click(x, y)
    email.click()
    pg.keyboard.type(EMAIL, delay=35)
    pg.wait_for_timeout(400)

    pwd = pg.locator('input[name="password"]').first
    x, y = center(pwd.bounding_box())
    glide_click(x, y)
    pwd.click()
    pg.keyboard.type(PASSWORD, delay=35)
    pg.wait_for_timeout(600)

    signin = pg.locator('button[type="submit"]').first
    x, y = center(signin.bounding_box())
    glide_click(x, y)
    pg.wait_for_timeout(6000)

    # ---- datasets, open KB ----
    pg.goto(f"{BASE}/datasets", wait_until="domcontentloaded")
    pg.wait_for_timeout(2500)
    card = pg.get_by_text("Product Handbook", exact=False).first
    x, y = center(card.bounding_box())
    glide_click(x, y)
    card.click()
    pg.wait_for_timeout(4500)

    # ---- chat assistant ----
    pg.goto(f"{BASE}/next-chat/{DIA}", wait_until="domcontentloaded")
    pg.wait_for_timeout(4000)

    # ---- ask a question (real, streamed) ----
    el = pg.locator("textarea, [contenteditable=true]").first
    el.wait_for(state="visible", timeout=15000)
    x, y = center(el.bounding_box())
    glide_click(x, y)
    el.click()
    pg.keyboard.type("How do I pick a chunk template for my documents?", delay=38)
    pg.wait_for_timeout(700)
    pg.keyboard.press("Enter")
    pg.wait_for_timeout(34000)

    # ---- agent templates closer ----
    pg.goto(f"{BASE}/agent-templates", wait_until="domcontentloaded")
    pg.wait_for_timeout(3500)

    ctx.close()
    b.close()
print("done")
