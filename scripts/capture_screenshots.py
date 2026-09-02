#!/usr/bin/env python3
"""Capture RAGFlow web UI screenshots for the README (headless Chrome via Playwright).

Logs in once via the UI, harvests the auth token from localStorage, then reuses it
to screenshot every major feature page.
"""
import os
from playwright.sync_api import sync_playwright

BASE = "http://localhost:9222"
OUT = "/home/xiaozhou/Projects/agents_memory/docs/assets/screenshots"
EMAIL, PASSWORD = "demo@agents-memory.dev", "Demo123456"
os.makedirs(OUT, exist_ok=True)

PAGES = [
    ("datasets",        "/datasets"),
    ("chats",           "/next-chats"),
    ("agents",          "/agents"),
    ("agent-templates", "/agent-templates"),
    ("search-apps",     "/next-searches"),
    ("files",           "/files"),
    ("profile-model",   "/profile-setting/model"),
    ("profile-mcp",     "/profile-setting/mcp"),
    ("profile-team",    "/profile-setting/team"),
]

def shot(page, name, wait=1800, full=False):
    page.wait_for_timeout(wait)
    page.screenshot(path=f"{OUT}/{name}.png", full_page=full)
    print("saved", name)

with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True, args=["--no-sandbox"])
    ctx = b.new_context(viewport={"width": 1600, "height": 900}, device_scale_factor=2)
    page = ctx.new_page()

    # login page shot first (logged out)
    page.goto(f"{BASE}/login", wait_until="networkidle")
    shot(page, "login")

    # sign in
    page.fill('input[name="email"]', EMAIL)
    page.fill('input[name="password"]', PASSWORD)
    page.click('button[type="submit"]')
    page.wait_for_timeout(6000)

    auth = page.evaluate(
        "() => ({token: localStorage.getItem('Token'), user: localStorage.getItem('userInfo'), authz: localStorage.getItem('Authorization')})"
    )
    assert auth["token"], "login failed, no Token in localStorage"

    # feature pages under the logged-in shell
    for name, path in PAGES:
        page.goto(f"{BASE}{path}", wait_until="networkidle")
        shot(page, name)

    b.close()
print("done")
