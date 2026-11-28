"""check_tenant_models.py against an explicitly provisioned local QA database.

Every row is inserted inside one transaction that is always rolled back, so
the database is never changed. Skipped unless an isolated QA DSN and explicit
opt-in are supplied; ``secrets.env`` is not a writable test target.
"""

from __future__ import annotations

import importlib.util
import os
import re
import uuid

import pytest

_SCRIPT = os.path.join(os.path.dirname(__file__), "..", "scripts", "check_tenant_models.py")
_spec = importlib.util.spec_from_file_location("check_tenant_models", _SCRIPT)
ctm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ctm)

OLD_KEY = "sk-" + "0" * 32  # throwaway, not a real key
NEW_KEY = "sk-" + "1" * 32
MODEL = "test-embed-model"
STALE_EMBD = "qwen/qwen3-embedding-4b@OpenRouter"  # the remote's dangling id


@pytest.fixture()
def cur():
    dsn = os.environ.get("AGENTS_MEMORY_TEST_RAGFLOW_DSN", "").strip()
    if os.environ.get("AGENTS_MEMORY_ALLOW_MUTATING_RAGFLOW_TESTS") != "1" or not dsn:
        pytest.skip("requires explicit disposable RAGFlow QA DSN and opt-in")
    import psycopg2

    parsed = psycopg2.extensions.parse_dsn(dsn)
    if parsed.get("host", "127.0.0.1") not in {"localhost", "127.0.0.1"} or not re.search(
        r"(?:^|[_-])(qa|test)(?:$|[_-])", parsed.get("dbname", ""), re.IGNORECASE
    ):
        pytest.fail("mutating RAGFlow tests require loopback and a database named with qa/test")
    conn = psycopg2.connect(dsn)
    with conn.cursor() as c:
        yield c
    conn.rollback()
    conn.close()


def _hex() -> str:
    return uuid.uuid4().hex


def _seed(cur, embd_id: str, key: str = OLD_KEY) -> str:
    tid, pid, iid = _hex(), _hex(), _hex()
    cur.execute(
        "INSERT INTO tenant (id, llm_id, embd_id, asr_id, img2txt_id, rerank_id, parser_ids, credit)"
        " VALUES (%s,'',%s,'','','','naive:General',0)",
        (tid, embd_id),
    )
    cur.execute("INSERT INTO api_token (tenant_id, token) VALUES (%s,%s)", (tid, _hex()))
    cur.execute(
        "INSERT INTO tenant_model_provider (id, provider_name, tenant_id) VALUES (%s,%s,%s)",
        (pid, ctm.PROVIDER, tid),
    )
    cur.execute(
        "INSERT INTO tenant_model_instance (id, instance_name, provider_id, api_key, status, extra)"
        " VALUES (%s,'dashscope',%s,%s,'active','{}')",
        (iid, pid, key),
    )
    cur.execute(
        "INSERT INTO tenant_model (id, model_name, provider_id, instance_id, model_type, status, extra)"
        " VALUES (%s,%s,%s,%s,2,'active','{}')",
        (_hex(), MODEL, pid, iid),
    )
    return tid


ENV = {"DASHSCOPE_API_KEY": NEW_KEY, "DASHSCOPE_EMBED_MODEL": MODEL}


def test_split_model_name_matches_ragflow():
    assert ctm.split_model_name("m@i@P") == ("m", "i", "P")
    assert ctm.split_model_name("a@b@i@P") == ("a@b", "i", "P")
    assert ctm.split_model_name("m@P") == ("m", "default", "P")
    assert ctm.split_model_name("m") == ("m", "", "")


@pytest.mark.ragflow
def test_detects_dangling_embd_and_stale_key_then_fixes(cur):
    tid = _seed(cur, STALE_EMBD)
    problems = ctm.check_tenant(cur, tid, ENV)
    assert any("no OpenRouter provider" in p for p in problems)
    assert any(p.startswith("api_key:") and ctm.fingerprint(OLD_KEY) in p for p in problems)
    assert NEW_KEY not in " ".join(problems) and OLD_KEY not in " ".join(problems)

    assert ctm.check_tenant(cur, tid, ENV, fix=True) == []
    assert ctm.check_tenant(cur, tid, ENV) == []
    cur.execute("SELECT embd_id FROM tenant WHERE id=%s", (tid,))
    assert cur.fetchone()[0] == f"{MODEL}@dashscope@{ctm.PROVIDER}"
    cur.execute(
        "SELECT api_key FROM tenant_model_instance WHERE provider_id IN"
        " (SELECT id FROM tenant_model_provider WHERE tenant_id=%s)",
        (tid,),
    )
    assert cur.fetchone()[0] == NEW_KEY


@pytest.mark.ragflow
def test_empty_embd_and_json_wrapped_key(cur):
    tid = _seed(cur, "", key=f'{{"api_key": "{OLD_KEY}", "is_tools": false}}')
    assert any("empty" in p for p in ctm.check_tenant(cur, tid, ENV))
    assert ctm.check_tenant(cur, tid, ENV, fix=True) == []
    cur.execute(
        "SELECT api_key FROM tenant_model_instance WHERE provider_id IN"
        " (SELECT id FROM tenant_model_provider WHERE tenant_id=%s)",
        (tid,),
    )
    assert ctm.decode_key(cur.fetchone()[0]) == NEW_KEY


@pytest.mark.ragflow
def test_good_tenant_has_no_problems(cur):
    tid = _seed(cur, f"{MODEL}@dashscope@{ctm.PROVIDER}", key=NEW_KEY)
    assert ctm.check_tenant(cur, tid, ENV) == []


@pytest.mark.ragflow
def test_provision_adds_a_tongyi_provider_for_a_tenant_without_one(cur):
    tid = _hex()
    cur.execute(
        "INSERT INTO tenant (id, llm_id, embd_id, asr_id, img2txt_id, rerank_id, parser_ids, credit)"
        " VALUES (%s,'',%s,'','','','naive:General',0)",
        (tid, STALE_EMBD),
    )
    cur.execute("INSERT INTO api_token (tenant_id, token) VALUES (%s,%s)", (tid, _hex()))
    env = {**ENV, "DASHSCOPE_BASE_URL": "https://example.invalid/compatible-mode/v1"}

    assert ctm.check_tenant(cur, tid, env, fix=True)  # fix alone cannot help: no provider yet
    assert ctm.check_tenant(cur, tid, env, fix=True, provision=True) == []
    cur.execute("SELECT embd_id FROM tenant WHERE id=%s", (tid,))
    assert cur.fetchone()[0] == f"{MODEL}@dashscope@{ctm.PROVIDER}"
    assert ctm.check_tenant(cur, tid, env) == []  # report mode agrees
    # provisioning twice does not duplicate rows
    ctm.check_tenant(cur, tid, env, fix=True, provision=True)
    cur.execute(
        "SELECT count(*) FROM tenant_model_provider WHERE tenant_id=%s AND provider_name=%s",
        (tid, ctm.PROVIDER),
    )
    assert cur.fetchone()[0] == 1
