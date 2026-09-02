#!/usr/bin/env python3
"""Seed demo data (KB + docs + parse + chat assistant) via the RAGFlow web API.

Auth is Flask-Login session-cookie based, so we log in through the browser with
Playwright and drive the fetch() API from inside the page — cookies ride along.
"""
import json
from playwright.sync_api import sync_playwright

BASE = "http://localhost:9222"
EMAIL, PASSWORD = "demo@agents-memory.dev", "Demo123456"

DOCS = {
"what_is_agents_memory.md": """# What is agents_memory?

agents_memory is a self-hosted RAG and agent-memory platform. It wraps a vendored
RAGFlow engine with a stateful orchestrator that owns memory: checkpoints, long-term
facts, and a full audit trail, persisted in Postgres/Supabase.

## Why memory matters
A plain RAG engine reads and forgets. agents_memory records every investigation:
findings, ruled-out directions, and the provenance behind each conclusion, so an
analyst can close a session and pick the thread up weeks later.

## Core primitives
- start_investigation: open a scoped investigation (tenant, user, investigation_id)
- record_finding / record_ruled_out: capture what you learned and what you excluded
- record_claim_provenance: attach a citation chain to any conclusion
- recall_investigation: return a compression (what matters now / decided / open / why)
""",
"retrieval_guide.md": """# Retrieval guide

## Chunk templates
agents_memory ships 15 parser templates: General, Q&A, Resume, Manual, Table,
Paper, Book, Laws, Presentation, Picture, One, Audio, Email, Tag and Knowledge Graph.
Pick the template that matches the document layout; quality in, quality out.

## Testing retrieval
Use the Retrieval Testing page after parsing. Tune similarity threshold, keyword
weight and top-N, then compare the returned chunks side by side.

## Citations
Every chat answer carries citation blocks. Click one to jump to the source chunk
in the original document.
""",
"faq.md": """# FAQ

**How do I invite teammates?** Open Profile > Team and send an invitation.

**Which models are supported?** Any OpenAI-compatible endpoint plus the built-in
factory list: chat, embedding, rerank, speech2text and TTS models are managed under
Profile > Model.

**Where does my data live?** Entirely on your own infrastructure: documents in
MinIO, vectors in Infinity (or Elasticsearch), memory and audit in your Postgres.

**Can I embed the chat on my site?** Yes — every assistant has an Embed page with
iframe and widget snippets.
""",
}

def api(page, method, path, body=None):
    """Call the RAGFlow API from inside the page with the Authorization header
    the frontend itself uses (itsdangerous-signed access token from localStorage)."""
    return page.evaluate(
        """async ({method, path, body}) => {
            const opt = {method, headers: {Authorization: localStorage.getItem('Authorization') || ''}};
            if (body instanceof FormData) opt.body = body;
            else if (body !== undefined && method !== 'GET' && method !== 'HEAD') {
                opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body);
            }
            const r = await fetch(path, opt);
            let j; try { j = await r.json(); } catch { j = {status: r.status}; }
            return j;
        }""",
        {"method": method, "path": path, "body": body},
    )

def form_data(page, pairs, files):
    fd = page.evaluate_handle(
        """({pairs, files}) => {
            const fd = new FormData();
            for (const [k, v] of Object.entries(pairs)) fd.append(k, v);
            for (const f of files) fd.append('file', new File([f.content], f.name, {type:'text/markdown'}));
            return fd;
        }""",
        {"pairs": pairs, "files": [{"name": n, "content": c} for n, c in files.items()]},
    )
    return fd

with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True, args=["--no-sandbox"])
    ctx = b.new_context(viewport={"width": 1600, "height": 900})
    page = ctx.new_page()

    page.goto(f"{BASE}/login", wait_until="networkidle")
    page.fill('input[name="email"]', EMAIL)
    page.fill('input[name="password"]', PASSWORD)
    page.click('button[type="submit"]')
    page.wait_for_timeout(5000)
    assert "login" not in page.url, "login failed: " + page.url
    print("logged in via UI")

    # default embedding model from tenant info (required for kb create)
    ti = api(page, "GET", "/v1/user/tenant_info")
    EMBD = ((ti.get("data") or {}).get("tenant") or ti.get("data") or {}).get("embd_id")
    assert EMBD, f"tenant has no embd_id: {str(ti)[:200]}"
    print("embedding:", EMBD)

    r = api(page, "POST", "/v1/kb/create", {"name": "Product Handbook", "description": "Demo knowledge base for agents_memory", "language": "English", "permission": "team", "embd_id": EMBD})
    assert r.get("code") == 0, r
    KB = r["data"]["kb_id"]
    print("kb created:", KB)

    fd = form_data(page, {"kb_id": KB}, DOCS)
    r = page.evaluate(
        """async (fd) => {
            const r = await fetch('/v1/document/upload', {method:'POST', body: fd,
                headers: {Authorization: localStorage.getItem('Authorization') || ''}});
            return await r.json();
        }""",
        fd,
    )
    assert r.get("code") == 0, r
    doc_ids = [d["id"] for d in r["data"]]
    print("docs uploaded:", doc_ids)

    r = api(page, "POST", "/v1/document/run", {"doc_ids": doc_ids, "run": 1})
    print("parse trigger:", r.get("code"), r.get("message", ""))

    import time
    for _ in range(60):
        r = api(page, "GET", f"/v1/document/list?kb_id={KB}&page_size=30")
        docs = (r.get("data") or {}).get("docs") or []
        if docs and all((d.get("progress") or 0) >= 1 for d in docs):
            print("parsed:", [(d["name"], d.get("chunk_num")) for d in docs])
            break
        time.sleep(3)
    else:
        print("WARN parse unfinished:", [(d["name"], d.get("progress")) for d in docs])

    r = api(page, "POST", "/v1/dialog/set_dialog", {
        "name": "Product Assistant", "kb_ids": [KB],
        "description": "Answers from the Product Handbook", "language": "English",
        "top_n": 6, "similarity_threshold": 0.2, "vector_similarity_weight": 0.3,
        "prompt_config": {"system": "You are a helpful assistant. Answer based on the knowledge base and cite sources.", "parameters": []},
    })
    print("dialog create:", r.get("code"), str(r)[:150])
    DIA = r["data"]["id"] if isinstance(r.get("data"), dict) else (r["data"][0]["id"] if r.get("data") else None)
    print("SEED_OK kb=%s dialog=%s" % (KB, DIA))
    b.close()
