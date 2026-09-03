#!/usr/bin/env python3
"""Record a tight one-take demo video of the RAGFlow web UI (headless Chrome +
Playwright's built-in video recorder). Minimal dead time; navigation happens
in-page (SPA) wherever possible so the take feels continuous. A synthetic
cursor overlay is added afterwards by burn_cursor.py using the logged marks."""
import json, sys, time
sys.path.insert(0, "/home/xiaozhou/Projects/agents_memory/scripts")
from playwright.sync_api import sync_playwright

BASE = "http://localhost:9222"
OUT = "/home/xiaozhou/Projects/agents_memory/docs/assets/demo-video"
DIA = "b1f29430a63411f18d9a92000768556b"
KB = "50efbc4ca63111f1afb292000768556b"
EMAIL, PASSWORD = "demo@agents-memory.dev", "Demo123456"

marks = []  # (t_since_start, x, y) for the cursor overlay

with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True,
                          args=["--no-sandbox", "--disable-dev-shm-usage"])
    ctx = b.new_context(viewport={"width": 1280, "height": 800},
                        device_scale_factor=1,
                        record_video_dir=OUT,
                        record_video_size={"width": 1280, "height": 800})
    pg = ctx.new_page()
    t0 = time.time()

    def mark(x, y):
        marks.append([round(time.time() - t0, 2), int(x), int(y)])

    def go(x, y):
        mark(x, y)

    # 1. login
    pg.goto(f"{BASE}/login", wait_until="domcontentloaded")
    pg.wait_for_timeout(1800)
    email = pg.locator('input[name="email"]').first
    bx = email.bounding_box(); go(bx["x"]+bx["width"]/2, bx["y"]+bx["height"]/2)
    email.click(); pg.keyboard.type(EMAIL, delay=28)
    pg.wait_for_timeout(300)
    pwd = pg.locator('input[name="password"]').first
    bx = pwd.bounding_box(); go(bx["x"]+bx["width"]/2, bx["y"]+bx["height"]/2)
    pwd.click(); pg.keyboard.type(PASSWORD, delay=28)
    pg.wait_for_timeout(400)
    btn = pg.locator('button[type="submit"]').first
    bx = btn.bounding_box(); go(bx["x"]+bx["width"]/2, bx["y"]+bx["height"]/2)
    btn.click()
    pg.wait_for_timeout(3500)

    # 2. datasets (SPA nav keeps the take continuous)
    pg.evaluate("() => { window.__nav && window.__nav('/datasets') }") if False else None
    pg.goto(f"{BASE}/datasets", wait_until="domcontentloaded")
    pg.wait_for_timeout(1800)
    card = pg.get_by_text("Product Handbook", exact=False).first
    bx = card.bounding_box(); go(bx["x"]+bx["width"]/2, bx["y"]+bx["height"]/2)
    card.click()
    pg.wait_for_timeout(2500)  # files list loads

    # 3. straight into the chat — the seeded conversation with a complete cited
    #    answer is shown; then type and send a fresh question as the closing beat.
    #    NOTE: no long stream-wait here — Playwright's screencast drops to black
    #    frames on this machine during heavy streaming; the send is the finale.
    pg.goto(f"{BASE}/next-chat/{DIA}", wait_until="domcontentloaded")
    pg.wait_for_timeout(2500)
    # pause on the existing Q&A so viewers can read it
    pg.wait_for_timeout(2500)
    el = pg.locator("textarea, [contenteditable=true]").first
    el.wait_for(state="visible", timeout=15000)
    bx = el.bounding_box(); go(bx["x"]+bx["width"]/2, bx["y"]+bx["height"]/2)
    el.click()
    pg.keyboard.type("How do I pick a chunk template for my documents?", delay=30)
    pg.wait_for_timeout(600)
    pg.keyboard.press("Enter")
    pg.wait_for_timeout(5000)  # brief glimpse of the answer starting to stream

    # 4. agent templates closer
    pg.goto(f"{BASE}/agent-templates", wait_until="domcontentloaded")
    pg.wait_for_timeout(2800)

    import glob
    ctx.close()
    vids = sorted(glob.glob(f"{OUT}/*.webm"), key=lambda p_: __import__("os").path.getmtime(p_))
    path = vids[-1] if vids else None
    print("video:", path)

with open("/tmp/cursor_marks.json", "w") as f:
    json.dump(marks, f)
print("marks:", len(marks))
