"""Docmind provisioning stores no limit copies; stale instance rows are cleanable.

G3: (1) `ensure_docmind_from_env` must store ONLY the credential/config keys
(ID, SECRET, ENDPOINT, LLM_ENHANCEMENT) — never DOCMIND_MAX_MB/DOCMIND_MAX_PAGES
copies, which go stale and mint duplicate instance rows whenever the operator
changes the env knobs. (2) `check_tenant_models.py --fix` removes stale Docmind
instance rows (old shapes, duplicates, limit copies) via a cleanup helper that
takes the caller's cursor, so the test can run it inside a rolled-back
transaction on an explicitly isolated QA database.

Requires an explicitly provisioned disposable RAGFlow QA database. It never
infers a writable test target from ``secrets.env``.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
import uuid
from pathlib import Path

import pytest
from ragflow_qa_support import disposable_ragflow_qa_target

pytestmark = pytest.mark.ragflow

os.environ.setdefault("DB_TYPE", "postgres")
os.environ.setdefault("DOC_ENGINE", "elasticsearch")
os.environ.setdefault("STORAGE_IMPL", "AWS_S3")

ROOT = Path(__file__).resolve().parents[1]
SECRETS = ROOT / "secrets.env"
RAGFLOW = ROOT / "ragflow"

CANONICAL_KEYS = {
    "DOCMIND_ACCESS_KEY_ID",
    "DOCMIND_ACCESS_KEY_SECRET",
    "DOCMIND_ENDPOINT",
    "DOCMIND_LLM_ENHANCEMENT",
}


def _secrets() -> dict[str, str]:
    out: dict[str, str] = {}
    for line in SECRETS.read_text().splitlines():
        m = re.match(r"\s*([A-Za-z_]\w*)=(.*?)\s*$", line)
        if m:
            out[m.group(1)] = m.group(2).strip("'\"")
    return out


@pytest.fixture
def ragflow_qa_target(monkeypatch):
    return disposable_ragflow_qa_target(monkeypatch=monkeypatch)


@pytest.fixture
def db(ragflow_qa_target):
    pytest.importorskip("psycopg2", reason="requires psycopg2")
    import psycopg2

    conn = psycopg2.connect(ragflow_qa_target["dsn"])
    yield conn
    conn.close()


def _tenant_with_docmind(cur) -> str:
    cur.execute(
        "select p.tenant_id from tenant_model_provider p "
        "join tenant_model_instance i on i.provider_id=p.id "
        "where p.provider_name='Docmind' limit 1"
    )
    row = cur.fetchone()
    assert row, "no tenant with a Docmind provider; run the dataset check first"
    return row[0]


def _check_module():
    spec = importlib.util.spec_from_file_location(
        "check_tenant_models", ROOT / "scripts" / "check_tenant_models.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_provisioning_stores_no_limit_copies(db, monkeypatch):
    sys.path.insert(0, str(RAGFLOW))
    try:
        from api.db.joint_services.tenant_model_service import ensure_docmind_from_env
    finally:
        sys.path.remove(str(RAGFLOW))

    for key, value in {
        "DOCMIND_ACCESS_KEY_ID": "dummy-id",
        "DOCMIND_ACCESS_KEY_SECRET": "dummy-secret",
        "DOCMIND_ENDPOINT": "docmind-api.cn-beijing.aliyuncs.com",
        "DOCMIND_LLM_ENHANCEMENT": "0",
        "DOCMIND_MAX_MB": "100",
        "DOCMIND_MAX_PAGES": "1000",
    }.items():
        monkeypatch.setenv(key, value)

    cur = db.cursor()
    tenant = _tenant_with_docmind(cur)
    cur.execute(
        "select i.id from tenant_model_instance i join tenant_model_provider p on i.provider_id=p.id "
        "where p.provider_name='Docmind' and p.tenant_id=%s",
        (tenant,),
    )
    before = {r[0] for r in cur.fetchall()}
    name = ensure_docmind_from_env(tenant)
    assert name, "with DOCMIND_* env set, provisioning must return a model name"
    cur.execute(
        "select i.id, i.api_key from tenant_model_instance i join tenant_model_provider p on i.provider_id=p.id "
        "where p.provider_name='Docmind' and p.tenant_id=%s",
        (tenant,),
    )
    rows = cur.fetchall()
    db.rollback()
    try:
        new = [(i, k) for i, k in rows if i not in before]
        assert new, "provisioning must have created (or matched) an instance row"
        for _iid, raw in new:
            stored = json.loads(raw)
            assert set(stored) == CANONICAL_KEYS, (
                f"provisioned config stores {sorted(stored)}; limit copies "
                "(DOCMIND_MAX_MB/DOCMIND_MAX_PAGES) must not be stored"
            )
    finally:
        # red-phase safety: remove anything the run created beyond the snapshot
        cur.execute(
            "select i.id from tenant_model_instance i join tenant_model_provider p on i.provider_id=p.id "
            "where p.provider_name='Docmind' and p.tenant_id=%s",
            (tenant,),
        )
        for (iid,) in cur.fetchall():
            if iid not in before:
                cur.execute("delete from tenant_model where instance_id=%s", (iid,))
                cur.execute("delete from tenant_model_instance where id=%s", (iid,))
        db.commit()


def test_fix_removes_stale_docmind_rows_in_a_rolled_back_transaction(db):
    mod = _check_module()
    env = dict(_secrets())
    env.update(
        {
            "DOCMIND_ACCESS_KEY_ID": "canonical-id",
            "DOCMIND_ACCESS_KEY_SECRET": "canonical-secret",
            "DOCMIND_ENDPOINT": "docmind-api.cn-beijing.aliyuncs.com",
        }
    )
    env.pop("DOCMIND_LLM_ENHANCEMENT", None)

    canonical = mod.docmind_canonical_config(env)
    assert set(canonical) == CANONICAL_KEYS

    cur = db.cursor()
    cur.execute("BEGIN")
    tenant = "t_g3_" + uuid.uuid4().hex[:20]
    now_ms, stamp = 1791000000000, "2026-10-04 00:00:00"
    cur.execute(
        "insert into tenant_model_provider (id, create_time, create_date, update_time, "
        "update_date, provider_name, tenant_id)"
        " values (%s,%s,%s,%s,%s,'Docmind',%s)",
        ("g3prov" + uuid.uuid4().hex[:20], now_ms, stamp, now_ms, stamp, tenant),
    )
    cur.execute(
        "select id from tenant_model_provider where tenant_id=%s and provider_name='Docmind'",
        (tenant,),
    )
    pid = cur.fetchone()[0]

    def add_instance(name: str, config: dict) -> str:
        iid = "g3i" + uuid.uuid4().hex[:22]
        cur.execute(
            "insert into tenant_model_instance (id, create_time, create_date, update_time, "
            "update_date, instance_name, provider_id, api_key, status, extra)"
            " values (%s,%s,%s,%s,%s,%s,%s,%s,'active','{}')",
            (iid, now_ms, stamp, now_ms, stamp, name, pid, json.dumps(config)),
        )
        cur.execute(
            "insert into tenant_model (id, create_time, create_date, update_time, update_date, "
            "model_name, provider_id, instance_id, model_type, status, extra)"
            " values (%s,%s,%s,%s,%s,'docmind-layout',%s,%s,64,'active','{}')",
            ("g3m" + uuid.uuid4().hex[:22], now_ms, stamp, now_ms, stamp, pid, iid),
        )
        return iid

    keep = add_instance("docmind-layout", canonical)
    old4 = add_instance(
        "docmind-layout(1)",
        {k: ("stale-" if k != "DOCMIND_LLM_ENHANCEMENT" else 0) for k in CANONICAL_KEYS},
    )
    with_limits = add_instance(
        "docmind-layout(2)", {**canonical, "DOCMIND_MAX_MB": 100, "DOCMIND_MAX_PAGES": 1000}
    )
    try:
        removed = mod.cleanup_docmind_instances(cur, env, fix=True)
        mine = [r for r in removed if r.startswith(f"tenant {tenant} ")]
        assert len(mine) == 2, (
            f"expected the old-shape row and the limit-copy row removed, got {mine}"
        )
        # the real tenants' stale rows are also swept inside this transaction;
        # the rollback at the end must put them back
        cur.execute("select id from tenant_model_instance where provider_id=%s", (pid,))
        left = {r[0] for r in cur.fetchall()}
        assert left == {keep}, f"only the canonical row must remain, left={left}"
        cur.execute(
            "select count(*) from tenant_model where instance_id in (%s,%s,%s)",
            (keep, old4, with_limits),
        )
        assert cur.fetchone()[0] == 1, "model rows of removed instances must go with them"
    finally:
        db.rollback()
    cur.execute("select count(*) from tenant_model_provider where tenant_id=%s", (tenant,))
    assert cur.fetchone()[0] == 0, "rollback must leave the real database untouched"
