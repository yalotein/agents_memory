"""A freshly registered user resolves an embedding without the fix script.

G4: ``user_default_llm`` in the rendered ``local.service_conf.yaml`` points
the process-default embedding at DashScope (Tongyi-Qianwen). Registration must
seed the new tenant from it, so ``check_tenant_models.py`` (report mode) is
OK for the tenant without ``--fix``.

The test registers a throwaway user through the real API (the server must be
running), gives the tenant an api_token row so the check script lists it,
runs the script, and deletes every row it created. Skips when the local
server or secrets.env is absent.
"""

from __future__ import annotations

import importlib.util
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SECRETS = ROOT / "secrets.env"
RAGFLOW = ROOT / "ragflow"
BASE = "http://127.0.0.1:9380/api/v1"


def _secrets() -> dict[str, str]:
    out: dict[str, str] = {}
    for line in SECRETS.read_text().splitlines():
        m = re.match(r"\s*([A-Za-z_]\w*)=(.*?)\s*$", line)
        if m:
            out[m.group(1)] = m.group(2).strip("'\"")
    return out


@pytest.fixture(scope="module")
def conn():
    if not SECRETS.is_file():
        pytest.skip("secrets.env not present")
    pytest.importorskip("psycopg2", reason="needs the ragflow env python")
    import urllib.request

    try:
        urllib.request.urlopen("http://127.0.0.1:9380/v1/system/healthz", timeout=5)
    except Exception:
        pytest.skip("local RAGFlow API not running")
    import psycopg2

    e = _secrets()
    c = psycopg2.connect(
        host=e.get("RAGFLOW_PG_HOST", "127.0.0.1"),
        port=e.get("RAGFLOW_PG_PORT", "5432"),
        user=e.get("RAGFLOW_PG_USER", "ragflow"),
        dbname=e.get("RAGFLOW_PG_DATABASE", "postgres"),
        password=e["RAGFLOW_PG_PASSWORD"],
    )
    yield c
    c.close()


def _crypt():
    sys.path.insert(0, str(RAGFLOW))
    try:
        from api.utils.crypt import crypt
    finally:
        sys.path.remove(str(RAGFLOW))
    return crypt


def test_fresh_registration_resolves_embedding_without_fix(conn):
    import requests

    email = f"fresh-tenant-{uuid.uuid4().hex[:10]}@example.test"
    r = requests.post(
        f"{BASE}/users",
        json={"email": email, "nickname": "fresh-tenant", "password": _crypt()("Throwaway-Pass-1")},
        timeout=30,
    ).json()
    assert r.get("code") == 0, f"registration failed: {str(r.get('message'))[:120]}"
    user_id = r["data"]["id"]

    cur = conn.cursor()
    now_ms, stamp = int(time.time() * 1000), time.strftime("%Y-%m-%d %H:%M:%S")
    cur.execute(
        "insert into api_token (create_time, create_date, update_time, update_date, tenant_id, token)"
        " values (%s, %s, %s, %s, %s, %s)",
        (now_ms, stamp, now_ms, stamp, user_id, "tk-fresh-" + uuid.uuid4().hex),
    )
    conn.commit()
    try:
        cur.execute("select embd_id, tenant_embd_id from tenant where id=%s", (user_id,))
        embd_id, tenant_embd_id = cur.fetchone()
        assert embd_id, "fresh tenant has an empty embd_id; registration must seed user_default_llm"
        assert tenant_embd_id, "fresh tenant has an empty tenant_embd_id"

        spec = importlib.util.spec_from_file_location("check_tenant_models", ROOT / "scripts" / "check_tenant_models.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        reason = mod.resolve_embd(cur, user_id, embd_id)
        assert reason is None, f"embd_id does not resolve: {reason}"

        out = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "check_tenant_models.py")],
            capture_output=True, text=True, timeout=120, check=False,
        ).stdout
        line = next((l for l in out.splitlines() if l.startswith(f"tenant {user_id}:")), None)
        assert line and line.endswith("OK"), f"check_tenant_models.py says: {line}"
        assert "RESULT OK" in out, out[-400:]
    finally:
        cur.execute("delete from tenant_model where provider_id in (select id from tenant_model_provider where tenant_id=%s)", (user_id,))
        cur.execute("delete from tenant_model_instance where provider_id in (select id from tenant_model_provider where tenant_id=%s)", (user_id,))
        cur.execute("delete from tenant_model_provider where tenant_id=%s", (user_id,))
        cur.execute("delete from api_token where tenant_id=%s", (user_id,))
        cur.execute("delete from file where tenant_id=%s or created_by=%s", (user_id, user_id))
        cur.execute("delete from tenant_llm where tenant_id=%s", (user_id,))
        cur.execute("delete from tenant where id=%s", (user_id,))
        cur.execute("delete from user_tenant where tenant_id=%s", (user_id,))
        cur.execute('delete from "user" where id=%s', (user_id,))
        conn.commit()
