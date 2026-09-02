#!/usr/bin/env python3
"""Reusable helper: log into the RAGFlow web UI via Playwright and expose an
authenticated API caller (the frontend's itsdangerous Authorization token)."""
from playwright.sync_api import sync_playwright

BASE = "http://localhost:9222"
EMAIL, PASSWORD = "demo@agents-memory.dev", "Demo123456"


def open_session():
    """Return (playwright, browser, page, api) where api(method, path, body)
    performs an authenticated fetch against the RAGFlow backend."""
    pw = sync_playwright().start()
    browser = pw.chromium.launch(channel="chrome", headless=True, args=["--no-sandbox"])
    ctx = browser.new_context(viewport={"width": 1600, "height": 900}, device_scale_factor=2)
    page = ctx.new_page()
    page.goto(f"{BASE}/login", wait_until="networkidle")
    page.fill('input[name="email"]', EMAIL)
    page.fill('input[name="password"]', PASSWORD)
    page.click('button[type="submit"]')
    page.wait_for_timeout(5000)
    assert "login" not in page.url, "login failed"

    def api(method, path, body=None):
        return page.evaluate(
            """async ({method, path, body}) => {
                const opt = {method, headers: {Authorization: localStorage.getItem('Authorization') || ''}};
                if (body instanceof Object && method !== 'GET' && method !== 'HEAD') {
                    opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body);
                }
                const r = await fetch(path, opt);
                let j; try { j = await r.json(); } catch { j = {status: r.status}; }
                return j;
            }""",
            {"method": method, "path": path, "body": body},
        )

    return pw, browser, page, api
