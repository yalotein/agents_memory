"""A freshly registered user resolves an embedding without the fix script.

G4: ``user_default_llm`` in the rendered ``local.service_conf.yaml`` points
the process-default embedding at DashScope (Tongyi-Qianwen). Registration must
seed the new tenant from it, so ``check_tenant_models.py`` (report mode) is
OK for the tenant without ``--fix``.

The test registers a throwaway user through the real API (the server must be
running), gives the tenant an api_token row so the check script lists it,
runs the script, and deletes every row it created. Requires an explicit
loopback QA API and disposable QA database; never reads DB credentials from
``secrets.env``.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest
from ragflow_qa_support import disposable_ragflow_qa_target

pytestmark = pytest.mark.ragflow

ROOT = Path(__file__).resolve().parents[1]
RAGFLOW = ROOT / "ragflow"


@pytest.fixture
def ragflow_qa_target(monkeypatch):
    return disposable_ragflow_qa_target(monkeypatch=monkeypatch, require_api=True)


@pytest.fixture
def conn(ragflow_qa_target):
    pytest.importorskip("psycopg2", reason="requires psycopg2")
    import urllib.request

    import psycopg2

    try:
        urllib.request.urlopen(ragflow_qa_target["base_url"] + "/v1/system/healthz", timeout=5)
    except Exception:
        pytest.fail("explicit RAGFlow QA API is not healthy")
    c = psycopg2.connect(ragflow_qa_target["dsn"])
    yield c
    c.close()


def _crypt():
    sys.path.insert(0, str(RAGFLOW))
    try:
        from api.utils.crypt import crypt
    finally:
        sys.path.remove(str(RAGFLOW))
    return crypt


def test_fresh_registration_resolves_embedding_without_fix(conn, tmp_path, ragflow_qa_target):
    import httpx

    email = f"fresh-tenant-{uuid.uuid4().hex[:10]}@example.test"
    r = httpx.post(
        f"{ragflow_qa_target['base_url']}/api/v1/users",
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

        spec = importlib.util.spec_from_file_location(
            "check_tenant_models", ROOT / "scripts" / "check_tenant_models.py"
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        reason = mod.resolve_embd(cur, user_id, embd_id)
        assert reason is None, f"embd_id does not resolve: {reason}"

        import psycopg2

        dsn = psycopg2.extensions.parse_dsn(os.environ["AGENTS_MEMORY_TEST_RAGFLOW_DSN"])
        test_secrets = tmp_path / "ragflow-qa.env"
        test_secrets.write_text(
            "\n".join(
                f"RAGFLOW_PG_{key}={dsn[value]}"
                for key, value in (
                    ("HOST", "host"),
                    ("PORT", "port"),
                    ("USER", "user"),
                    ("PASSWORD", "password"),
                    ("DATABASE", "dbname"),
                )
                if value in dsn
            )
            + "\n",
            encoding="utf-8",
        )
        out = subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts" / "check_tenant_models.py"),
                "--tenant",
                user_id,
                "--secrets",
                str(test_secrets),
            ],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        ).stdout
        line = next((l for l in out.splitlines() if l.startswith(f"tenant {user_id}:")), None)
        assert line and line.endswith("OK"), f"check_tenant_models.py says: {line}"
        assert "RESULT OK" in out, out[-400:]
    finally:
        cur.execute(
            "delete from tenant_model where provider_id in (select id from tenant_model_provider where tenant_id=%s)",
            (user_id,),
        )
        cur.execute(
            "delete from tenant_model_instance where provider_id in (select id from "
            "tenant_model_provider where tenant_id=%s)",
            (user_id,),
        )
        cur.execute("delete from tenant_model_provider where tenant_id=%s", (user_id,))
        cur.execute("delete from api_token where tenant_id=%s", (user_id,))
        cur.execute("delete from file where tenant_id=%s or created_by=%s", (user_id, user_id))
        cur.execute("delete from tenant_llm where tenant_id=%s", (user_id,))
        cur.execute("delete from tenant where id=%s", (user_id,))
        cur.execute("delete from user_tenant where tenant_id=%s", (user_id,))
        cur.execute('delete from "user" where id=%s', (user_id,))
        conn.commit()
