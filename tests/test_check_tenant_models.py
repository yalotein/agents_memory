"""check_tenant_models.py against the real local RAGFlow Postgres.

Every row is inserted inside one transaction that is always rolled back, so
the database is never changed. Skipped when secrets.env or the DB is absent.
"""

from __future__ import annotations

import importlib.util
import os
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
    secrets = os.path.join(os.path.dirname(__file__), "..", "secrets.env")
    if not os.path.exists(secrets):
        pytest.skip("secrets.env not present")
    try:
        conn = ctm.connect(ctm.load_env(secrets))
    except Exception as exc:  # no psycopg2 / DB down
        pytest.skip(f"RAGFlow Postgres unavailable: {type(exc).__name__}")
    with conn.cursor() as c:
        yield c
    conn.rollback()
    conn.close()


def _hex() -> str:
    return uuid.uuid4().hex


def _seed(cur, embd_id: str, key: str = OLD_KEY) -> str:
    tid, pid, iid = _hex(), _hex(), _hex()
    cur.execute("INSERT INTO tenant (id, llm_id, embd_id, asr_id, img2txt_id, rerank_id, parser_ids, credit)"
                " VALUES (%s,'',%s,'','','','naive:General',0)", (tid, embd_id))
    cur.execute("INSERT INTO api_token (tenant_id, token) VALUES (%s,%s)", (tid, _hex()))
    cur.execute("INSERT INTO tenant_model_provider (id, provider_name, tenant_id) VALUES (%s,%s,%s)",
                (pid, ctm.PROVIDER, tid))
    cur.execute("INSERT INTO tenant_model_instance (id, instance_name, provider_id, api_key, status, extra)"
                " VALUES (%s,'dashscope',%s,%s,'active','{}')", (iid, pid, key))
    cur.execute("INSERT INTO tenant_model (id, model_name, provider_id, instance_id, model_type, status, extra)"
                " VALUES (%s,%s,%s,%s,2,'active','{}')", (_hex(), MODEL, pid, iid))
    return tid


ENV = {"DASHSCOPE_API_KEY": NEW_KEY, "DASHSCOPE_EMBED_MODEL": MODEL}


def test_split_model_name_matches_ragflow():
    assert ctm.split_model_name("m@i@P") == ("m", "i", "P")
    assert ctm.split_model_name("a@b@i@P") == ("a@b", "i", "P")
    assert ctm.split_model_name("m@P") == ("m", "default", "P")
    assert ctm.split_model_name("m") == ("m", "", "")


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
    cur.execute("SELECT api_key FROM tenant_model_instance WHERE provider_id IN"
                " (SELECT id FROM tenant_model_provider WHERE tenant_id=%s)", (tid,))
    assert cur.fetchone()[0] == NEW_KEY


def test_empty_embd_and_json_wrapped_key(cur):
    tid = _seed(cur, "", key='{"api_key": "%s", "is_tools": false}' % OLD_KEY)
    assert any("empty" in p for p in ctm.check_tenant(cur, tid, ENV))
    assert ctm.check_tenant(cur, tid, ENV, fix=True) == []
    cur.execute("SELECT api_key FROM tenant_model_instance WHERE provider_id IN"
                " (SELECT id FROM tenant_model_provider WHERE tenant_id=%s)", (tid,))
    assert ctm.decode_key(cur.fetchone()[0]) == NEW_KEY


def test_good_tenant_has_no_problems(cur):
    tid = _seed(cur, f"{MODEL}@dashscope@{ctm.PROVIDER}", key=NEW_KEY)
    assert ctm.check_tenant(cur, tid, ENV) == []


def test_provision_adds_a_tongyi_provider_for_a_tenant_without_one(cur):
    tid = _hex()
    cur.execute("INSERT INTO tenant (id, llm_id, embd_id, asr_id, img2txt_id, rerank_id, parser_ids, credit)"
                " VALUES (%s,'',%s,'','','','naive:General',0)", (tid, STALE_EMBD))
    cur.execute("INSERT INTO api_token (tenant_id, token) VALUES (%s,%s)", (tid, _hex()))
    env = {**ENV, "DASHSCOPE_BASE_URL": "https://example.invalid/compatible-mode/v1"}

    assert ctm.check_tenant(cur, tid, env, fix=True)  # fix alone cannot help: no provider yet
    assert ctm.check_tenant(cur, tid, env, fix=True, provision=True) == []
    cur.execute("SELECT embd_id FROM tenant WHERE id=%s", (tid,))
    assert cur.fetchone()[0] == f"{MODEL}@dashscope@{ctm.PROVIDER}"
    assert ctm.check_tenant(cur, tid, env) == []  # report mode agrees
    # provisioning twice does not duplicate rows
    ctm.check_tenant(cur, tid, env, fix=True, provision=True)
    cur.execute("SELECT count(*) FROM tenant_model_provider WHERE tenant_id=%s AND provider_name=%s", (tid, ctm.PROVIDER))
    assert cur.fetchone()[0] == 1
