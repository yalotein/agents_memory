#!/usr/bin/env python3
"""Check (and optionally repair) RAGFlow tenant model bindings.

For every tenant that owns an api_token it verifies:

  1. tenant.embd_id resolves to a provider model of that tenant, the same way
     RAGFlow resolves ids (api/db/joint_services/tenant_model_service.py):
     ``<model>@<instance>@<provider>``, ``<model>@<provider>`` (instance
     "default", sole active instance wins) or a legacy tenant_llm row.
  2. tenant.tenant_embd_id, when set, names a tenant_model row of the tenant.
  3. Tongyi-Qianwen instance api keys equal DASHSCOPE_API_KEY (compared by a
     SHA1 prefix fingerprint; key values are never printed).
  4. Docmind provider-instance rows match the canonical env-derived config
     (credential keys only — no DOCMIND_MAX_MB/MAX_PAGES copies). ``--fix``
     removes stale rows (old shapes, duplicates, limit copies) with their
     model rows; one canonical row stays per tenant.

Default is report only. ``--fix`` sets embd_id/tenant_embd_id from
DASHSCOPE_EMBED_MODEL, rewrites stale keys and removes stale Docmind rows.
Exit 1 when problems remain.

Usage (conda env ``ragflow``; reads RAGFLOW_PG_* from secrets.env by code):
    python scripts/check_tenant_models.py [--fix] [--secrets PATH]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import uuid

PROVIDER = "Tongyi-Qianwen"
EMBEDDING = 2  # tenant_model.model_type bit flag
DEFAULT_SECRETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "secrets.env")


def load_env(path: str) -> dict:
    env = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.removeprefix("export ").split("=", 1)
            env[key.strip()] = value.strip().strip("'\"")
    return env


def connect(env: dict):
    try:
        import psycopg2 as pg  # the RAGFlow env
    except ImportError:
        import psycopg as pg  # the agents-memory env (psycopg v3)

    return pg.connect(
        host=env.get("RAGFLOW_PG_HOST", "127.0.0.1"),
        port=env.get("RAGFLOW_PG_PORT", "5432"),
        user=env.get("RAGFLOW_PG_USER", "ragflow"),
        password=env["RAGFLOW_PG_PASSWORD"],
        dbname=env.get("RAGFLOW_PG_DATABASE", "postgres"),
    )


def fingerprint(key: str) -> str:
    return hashlib.sha1(key.encode()).hexdigest()[:8]


def split_model_name(ref: str) -> tuple[str, str, str]:
    """Same right-anchored split as RAGFlow's tenant_model_service."""
    parts = ref.rsplit("@", 2)
    if len(parts) == 3:
        return parts[0], parts[1], parts[2]
    if len(parts) == 2:
        return parts[0], "default", parts[1]
    return parts[0], "", ""


def _q(cur, sql: str, args: tuple = ()) -> list:
    cur.execute(sql, args)
    return cur.fetchall()


def resolve_embd(cur, tenant_id: str, embd_id: str) -> str | None:
    """Return None when embd_id resolves for the tenant, else the reason."""
    if not embd_id:
        return "embd_id is empty"
    model, instance, provider = split_model_name(embd_id)
    if not provider:  # legacy bare name
        if _q(
            cur,
            "SELECT 1 FROM tenant_llm WHERE tenant_id=%s AND llm_name=%s AND status='1'",
            (tenant_id, model),
        ):
            return None
        return f"{embd_id}: no provider in the id and no legacy tenant_llm row"
    prov = _q(
        cur,
        "SELECT id FROM tenant_model_provider WHERE tenant_id=%s AND provider_name=%s",
        (tenant_id, provider),
    )
    if not prov:
        return f"{embd_id}: tenant has no {provider} provider"
    rows = _q(
        cur,
        "SELECT id, instance_name, status FROM tenant_model_instance WHERE provider_id=%s",
        (prov[0][0],),
    )
    hit = [r for r in rows if r[1] == instance]
    if not hit and instance == "default":  # legacy fallback: one active instance
        hit = [r for r in rows if r[2] == "active"]
        hit = hit if len(hit) == 1 else []
    if not hit:
        return f"{embd_id}: no instance '{instance}' under {provider}"
    mod = _q(
        cur,
        "SELECT status FROM tenant_model WHERE provider_id=%s AND instance_id=%s AND model_name=%s "
        "AND model_type & %s > 0",
        (prov[0][0], hit[0][0], model, EMBEDDING),
    )
    if not mod:
        return f"{embd_id}: instance '{instance}' has no embedding model '{model}'"
    if mod[0][0] != "active":
        return f"{embd_id}: model is {mod[0][0]}"
    return None


def decode_key(raw: str) -> str:
    try:
        parsed = json.loads(raw)
    except ValueError:
        return raw
    return parsed.get("api_key", raw) if isinstance(parsed, dict) else raw


def encode_key(old_raw: str, new_key: str) -> str:
    try:
        parsed = json.loads(old_raw)
    except ValueError:
        return new_key
    if isinstance(parsed, dict) and "api_key" in parsed:
        parsed["api_key"] = new_key
        return json.dumps(parsed)
    return new_key


def desired_embd(cur, tenant_id: str, model: str) -> tuple[str, str] | None:
    """Pick (embd_id, tenant_model.id) for the model from a Tongyi instance."""
    rows = _q(
        cur,
        "SELECT i.instance_name, m.id FROM tenant_model_provider p"
        " JOIN tenant_model_instance i ON i.provider_id=p.id AND i.status='active'"
        " JOIN tenant_model m ON m.instance_id=i.id AND m.model_name=%s AND m.model_type & %s > 0 AND m.status='active'"
        " WHERE p.tenant_id=%s AND p.provider_name=%s ORDER BY (i.instance_name='dashscope') DESC, i.instance_name",
        (model, EMBEDDING, tenant_id, PROVIDER),
    )
    return (f"{model}@{rows[0][0]}@{PROVIDER}", rows[0][1]) if rows else None


def provision_tongyi(cur, tenant_id: str, env: dict) -> bool:
    """Give a tenant a DashScope provider, instance and embedding model from secrets.env."""
    model, key, base = (
        env.get("DASHSCOPE_EMBED_MODEL", ""),
        env.get("DASHSCOPE_API_KEY", ""),
        env.get("DASHSCOPE_BASE_URL", ""),
    )
    if not (model and key and base) or _q(
        cur,
        "SELECT 1 FROM tenant_model_provider WHERE tenant_id=%s AND provider_name=%s",
        (tenant_id, PROVIDER),
    ):
        return False
    now, stamp = int(time.time() * 1000), time.strftime("%Y-%m-%d %H:%M:%S")
    pid, iid, mid = (uuid.uuid1().hex for _ in range(3))
    cur.execute(
        "INSERT INTO tenant_model_provider (id, create_time, create_date, update_time, "
        "update_date, provider_name, tenant_id)"
        " VALUES (%s,%s,%s,%s,%s,%s,%s)",
        (pid, now, stamp, now, stamp, PROVIDER, tenant_id),
    )
    cur.execute(
        "INSERT INTO tenant_model_instance (id, create_time, create_date, update_time, "
        "update_date, instance_name, provider_id, api_key, status, extra)"
        " VALUES (%s,%s,%s,%s,%s,'dashscope',%s,%s,'active',%s)",
        (iid, now, stamp, now, stamp, pid, key, json.dumps({"base_url": base})),
    )
    cur.execute(
        "INSERT INTO tenant_model (id, create_time, create_date, update_time, update_date, "
        "model_name, provider_id, instance_id, model_type, status, extra)"
        " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'active',%s)",
        (
            mid,
            now,
            stamp,
            now,
            stamp,
            model,
            pid,
            iid,
            EMBEDDING,
            json.dumps({"max_tokens": 8192, "verify": "success"}),
        ),
    )
    print(f"  provisioned {PROVIDER} provider with {model}")
    return True


DOCMIND_PROVIDER = "Docmind"
DOCMIND_ENV_KEYS = [
    "DOCMIND_ACCESS_KEY_ID",
    "DOCMIND_ACCESS_KEY_SECRET",
    "DOCMIND_ENDPOINT",
    "DOCMIND_LLM_ENHANCEMENT",
]
DOCMIND_DEFAULTS = {
    "DOCMIND_ACCESS_KEY_ID": "",
    "DOCMIND_ACCESS_KEY_SECRET": "",
    "DOCMIND_ENDPOINT": "",
    "DOCMIND_LLM_ENHANCEMENT": 0,
}


def docmind_canonical_config(env: dict) -> dict:
    """The one Docmind instance shape we keep: credential/config keys from env.

    No DOCMIND_MAX_MB/DOCMIND_MAX_PAGES copies (env-only knobs since
    2026-10-04); rows carrying them — or any other shape/values — are stale.
    """
    cfg = dict(DOCMIND_DEFAULTS)
    for key in DOCMIND_ENV_KEYS:
        value = env.get(key)
        if value not in (None, ""):
            cfg[key] = value
    return cfg


def cleanup_docmind_instances(
    cur, env: dict, fix: bool = False, *, tenant: str | None = None
) -> list[str]:
    """Report (and with fix=True delete) stale Docmind provider-instance rows.

    A row is stale unless its stored api_key config equals the canonical
    env-derived shape exactly (old 3/4-key shapes with stale values, rows with
    limit copies, and the docmind-layout(N) duplicates they minted). The model
    rows of a removed instance go with it; one canonical row per tenant stays
    (if none exists, the next parse re-provisions from env). Never prints key
    values; instance names only.
    """
    canonical = docmind_canonical_config(env)
    removed: list[str] = []
    query = "SELECT p.tenant_id, p.id FROM tenant_model_provider p WHERE p.provider_name=%s"
    params = (DOCMIND_PROVIDER,)
    if tenant is not None:
        query += " AND p.tenant_id=%s"
        params += (tenant,)
    cur.execute(query + " ORDER BY p.tenant_id", params)
    for tenant_id, pid in cur.fetchall():
        cur.execute(
            "SELECT i.id, i.instance_name, i.api_key FROM tenant_model_instance i WHERE "
            "i.provider_id=%s ORDER BY i.create_date",
            (pid,),
        )
        for iid, name, raw in cur.fetchall():
            try:
                stored = json.loads(raw) if raw else {}
            except ValueError:
                stored = None
            if isinstance(stored, dict) and stored == canonical:
                continue
            removed.append(f"tenant {tenant_id} instance '{name}'")
            if fix:
                cur.execute("DELETE FROM tenant_model WHERE instance_id=%s", (iid,))
                cur.execute("DELETE FROM tenant_model_instance WHERE id=%s", (iid,))
    if removed:
        print(
            f"docmind instances: {len(removed)} stale row(s){' removed' if fix else ' (rerun with --fix)'}"
        )
        for r in removed:
            print(f"  - {r}")
    return removed


def check_tenant(
    cur, tenant_id: str, env: dict, fix: bool = False, provision: bool = False
) -> list[str]:
    """Return the problems left for the tenant (after repair when fix=True)."""
    problems = []
    model = env.get("DASHSCOPE_EMBED_MODEL", "")
    key = env.get("DASHSCOPE_API_KEY", "")
    embd_id, tenant_embd_id = _q(
        cur, "SELECT embd_id, tenant_embd_id FROM tenant WHERE id=%s", (tenant_id,)
    )[0]

    reason = resolve_embd(cur, tenant_id, embd_id)
    if (
        not reason
        and tenant_embd_id
        and not _q(
            cur,
            "SELECT 1 FROM tenant_model m JOIN tenant_model_provider p ON p.id=m.provider_id WHERE "
            "m.id=%s AND p.tenant_id=%s",
            (tenant_embd_id, tenant_id),
        )
    ):
        reason = f"tenant_embd_id {tenant_embd_id} is not a tenant_model of this tenant"
    if reason:
        want = desired_embd(cur, tenant_id, model) if fix and model else None
        if not want and fix and provision and provision_tongyi(cur, tenant_id, env):
            want = desired_embd(cur, tenant_id, model)
        if want:
            cur.execute(
                "UPDATE tenant SET embd_id=%s, tenant_embd_id=%s WHERE id=%s", (*want, tenant_id)
            )
            print(f"  fixed embd_id: {reason} -> {want[0]}")
        else:
            problems.append(f"embd_id: {reason}")

    if key:
        for iid, name, raw in _q(
            cur,
            "SELECT i.id, i.instance_name, i.api_key FROM tenant_model_instance i"
            " JOIN tenant_model_provider p ON p.id=i.provider_id WHERE p.tenant_id=%s AND p.provider_name=%s",
            (tenant_id, PROVIDER),
        ):
            have = decode_key(raw)
            if have == key:
                continue
            msg = f"instance '{name}' key fp {fingerprint(have)} != DASHSCOPE_API_KEY fp {fingerprint(key)}"
            if fix:
                cur.execute(
                    "UPDATE tenant_model_instance SET api_key=%s WHERE id=%s",
                    (encode_key(raw, key), iid),
                )
                print(f"  fixed key: {msg}")
            else:
                problems.append(f"api_key: {msg}")
    return problems


def run(conn, env: dict, fix: bool, provision: bool = False, *, tenant: str | None = None) -> int:
    bad = 0
    with conn.cursor() as cur:
        query = "SELECT DISTINCT tenant_id FROM api_token"
        params = ()
        if tenant is not None:
            query += " WHERE tenant_id=%s"
            params = (tenant,)
        tenant_rows = _q(cur, query + " ORDER BY tenant_id", params)
        if tenant is not None and not tenant_rows:
            print("RESULT FAIL (requested tenant has no API token)")
            return 1
        for (tid,) in tenant_rows:
            problems = check_tenant(cur, tid, env, fix, provision)
            print(f"tenant {tid}: {'OK' if not problems else 'PROBLEMS'}")
            for p in problems:
                print(f"  - {p}")
            bad += len(problems)
        stale = cleanup_docmind_instances(cur, env, fix, tenant=tenant)
        if not fix:
            bad += len(stale)
    if fix:
        conn.commit()
    print("RESULT OK" if not bad else f"RESULT FAIL ({bad} problem(s); rerun with --fix)")
    return 1 if bad else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--fix", action="store_true", help="repair embd_id and stale keys")
    ap.add_argument(
        "--provision",
        action="store_true",
        help="with --fix, add a DashScope provider to tenants that have none (dev databases)",
    )
    ap.add_argument("--secrets", default=DEFAULT_SECRETS, help="path to secrets.env")
    ap.add_argument(
        "--tenant", help="check/repair only this tenant; do not inspect unrelated tenants"
    )
    args = ap.parse_args()
    env = load_env(args.secrets)
    with connect(env) as conn:
        return run(conn, env, args.fix, args.provision, tenant=args.tenant)


if __name__ == "__main__":
    sys.exit(main())
