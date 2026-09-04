#!/usr/bin/env python3
"""Record a one-take demo video of the RAGFlow web UI.

No hard page loads after login: everything after Sign in happens through
in-app clicks (the app is an SPA), so there are no white reload frames.
Pace is deliberately slow. A synthetic cursor is burned in afterwards by
burn_cursor.py, which also strips any residual white frames.
"""
import json
import sys
import time
sys.path.insert(0, "/home/xiaozhou/Projects/agents_memory/scripts")
from playwright.sync_api import sync_playwright

BASE = "http://localhost:9222"
OUT = "/home/xiaozhou/Projects/agents_memory/docs/assets/demo-video"
DIA = "b1f29430a63411f18d9a92000768556b"
EMAIL, PASSWORD = "demo@agents-memory.dev", "Demo123456"

marks = []  # [t_since_start, x, y] for the cursor overlay

with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True,
                          args=["--no-sandbox", "--disable-dev-shm-usage"])
    ctx = b.new_context(viewport={"width": 1280, "height": 800},
                        device_scale_factor=2,          # crisper capture
                        record_video_dir=OUT,
                        record_video_size={"width": 1280, "height": 800})
    pg = ctx.new_page()
    t0 = time.time()

    def glide_mark(x, y):
        """Two marks so the burned cursor visibly travels, then rests."""
        marks.append([round(time.time() - t0, 2), int(x) + 60, int(y) + 40])
        marks.append([round(time.time() - t0, 2) + 0.45, int(x), int(y)])

    def pause(sec):
        pg.wait_for_timeout(sec * 1000)

    # ---- warm up: load the login page BEFORE the recording matters.
    # record_video_dir films from context creation, so the first ~2s show the
    # initial white load; burn_cursor.py trims it.
    pg.goto(f"{BASE}/login", wait_until="domcontentloaded")
    pause(2.5)

    # ---- 1. sign in (slow, visible typing) ----
    email = pg.locator('input[name="email"]').first
    bx = email.bounding_box()
    glide_mark(bx["x"]+bx["width"]/2, bx["y"]+bx["height"]/2)
    email.click()
    pg.keyboard.type(EMAIL, delay=70)
    pause(0.8)
    pwd = pg.locator('input[name="password"]').first
    bx = pwd.bounding_box()
    glide_mark(bx["x"]+bx["width"]/2, bx["y"]+bx["height"]/2)
    pwd.click()
    pg.keyboard.type(PASSWORD, delay=70)
    pause(1.2)
    btn = pg.locator('button[type="submit"]').first
    bx = btn.bounding_box()
    glide_mark(bx["x"]+bx["width"]/2, bx["y"]+bx["height"]/2)
    btn.click()
    pause(5)

    # ---- 2. hover the home page: dataset + assistant cards are visible here.
    # pause so the viewer sees the landing page (Product Handbook card, etc.)
    pause(3)

    # ---- 3. header nav: Chat (in-app nav; the nav bar exists on this page) ----
    chat = pg.get_by_text("Chat", exact=True).first
    bx = chat.bounding_box()
    glide_mark(bx["x"]+bx["width"]/2, bx["y"]+bx["height"]/2)
    chat.click()
    pause(3)
    assistant = pg.get_by_text("Product Assistant", exact=False).first
    bx = assistant.bounding_box()
    glide_mark(bx["x"]+bx["width"]/2, bx["y"]+bx["height"]/2)
    assistant.click()
    pause(4)  # existing cited answer on show

    # ---- 4. ask a fresh question; the UI pins to the streaming answer ----
    el = pg.locator("textarea, [contenteditable=true]").first
    el.wait_for(state="visible", timeout=15000)
    bx = el.bounding_box()
    glide_mark(bx["x"]+bx["width"]/2, bx["y"]+bx["height"]/2)
    el.click()
    pg.keyboard.type("How do I pick a chunk template for my documents?", delay=55)
    pause(1.0)
    pg.keyboard.press("Enter")
    pause(9)  # answer streams in, UI follows

    import glob
    ctx.close()
    vids = sorted(glob.glob(f"{OUT}/*.webm"), key=lambda p_: __import__("os").path.getmtime(p_))
    print("video:", vids[-1] if vids else None)

with open("/tmp/cursor_marks.json", "w") as f:
    json.dump(marks, f)
print("marks:", len(marks))
