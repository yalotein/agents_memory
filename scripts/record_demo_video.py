#!/usr/bin/env python3
"""Record a real-operation demo video of the RAGFlow web UI.

Playwright records the whole browser session to a webm while the script drives
genuine interactions: login -> browse datasets -> open KB files -> open chat ->
ask a question -> wait for the streamed cited answer -> finish on the agent page.
"""
import sys, time
sys.path.insert(0, "/home/xiaozhou/Projects/agents_memory/scripts")
from playwright.sync_api import sync_playwright

BASE = "http://localhost:9222"
OUT = "/home/xiaozhou/Projects/agents_memory/docs/assets/demo-video"
DIA = "b1f29430a63411f18d9a92000768556b"  # Product Assistant dialog id
EMAIL, PASSWORD = "demo@agents-memory.dev", "Demo123456"

with sync_playwright() as p:
    b = p.chromium.launch(
        channel="chrome", headless=True,
        args=["--no-sandbox", "--disable-dev-shm-usage", "--js-flags=--max-old-space-size=768"],
    )
    ctx = b.new_context(
        viewport={"width": 1600, "height": 900},
        device_scale_factor=1.5,
        record_video_dir=OUT,
        record_video_size={"width": 1600, "height": 900},
    )
    pg = ctx.new_page()

    def pause(sec=1.2):
        pg.wait_for_timeout(sec * 1000)

    # 1. login page shown, then sign in for real
    pg.goto(f"{BASE}/login", wait_until="domcontentloaded", timeout=60000)
    pause(2)
    pg.fill('input[name="email"]', EMAIL)
    pg.fill('input[name="password"]', PASSWORD)
    pause(0.8)
    pg.click('button[type="submit"]')
    pause(5)

    # 2. datasets page (KB card visible)
    pg.goto(f"{BASE}/datasets", wait_until="domcontentloaded", timeout=60000)
    pause(2.5)

    # 3. open the KB -> file list with parsed docs
    pg.goto(f"{BASE}/dataset/dataset/50efbc4ca63111f1afb292000768556b",
            wait_until="domcontentloaded", timeout=60000)
    pause(3)

    # 4. open the chat assistant
    pg.goto(f"{BASE}/next-chat/{DIA}", wait_until="domcontentloaded", timeout=60000)
    pause(3)

    # 5. type a real question and send it; watch the cited answer stream in
    box = pg.locator("textarea, [contenteditable=true]").first
    box.click(timeout=10000)
    box.type("How do I pick a chunk template for my documents?", delay=45)
    pause(0.6)
    box.press("Enter")
    # wait for the streamed answer to finish (spinner/disabled state clears)
    pg.wait_for_timeout(35000)

    # 6. agent templates page as the closer
    pg.goto(f"{BASE}/agent-templates", wait_until="domcontentloaded", timeout=60000)
    pause(3)

    video = pg.video
    ctx.close()
    path = video.path()
    print("video saved:", path)
    b.close(); p.stop()
