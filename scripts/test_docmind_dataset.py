#!/usr/bin/env python3
"""Dataset-level Docmind check through the running RAGFlow API.

Creates a dataset with NO parser config, expects layout_recognize to default to
Docmind, parses a public 15-page PDF, and counts finished Docmind jobs in the task
executor log (one per document, not one per page-range task). A random PDF comment
makes each run a new document, so the layout cache cannot hide a second job. Prints
DOCMIND_DATASET_OK or DOCMIND_DATASET_FAIL; never prints tokens or URLs.

    ragflow-python scripts/test_docmind_dataset.py [--pdf PATH] [--expect-chunks 20]
"""

from __future__ import annotations

import argparse
import re
import sys
import tempfile
import time
import urllib.request
import uuid
from pathlib import Path

import httpx
import psycopg2

ROOT = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:9380/api/v1"
PAPER = "https://arxiv.org/pdf/1706.03762"


def env() -> dict:
    out = {}
    for line in (ROOT / "secrets.env").read_text().splitlines():
        m = re.match(r"\s*([A-Za-z_]\w*)=(.*?)\s*$", line)
        if m:
            out[m[1]] = m[2].strip("'\"")
    return out


def api_token(e: dict) -> str:
    c = psycopg2.connect(
        host=e.get("RAGFLOW_PG_HOST", "127.0.0.1"),
        port=e.get("RAGFLOW_PG_PORT", 5432),
        user=e.get("RAGFLOW_PG_USER", "ragflow"),
        dbname=e.get("RAGFLOW_PG_DATABASE", "postgres"),
        password=e["RAGFLOW_PG_PASSWORD"],
    )
    cur = c.cursor()
    cur.execute(
        "select a.token from api_token a join tenant t on t.id=a.tenant_id where t.tenant_embd_id "
        "is not null and t.embd_id is not null limit 1"
    )
    row = cur.fetchone()
    if not row:
        raise SystemExit("no tenant with a default embedding model and an API token")
    return row[0]


def log_since(since_bytes: int) -> str:
    log = ROOT / "ragflow" / "logs" / "task_executor_common_0.log"
    with log.open("rb") as fh:
        fh.seek(since_bytes)
        return fh.read().decode("utf-8", "ignore")


def docmind_jobs(doc_id: str) -> int:
    """Docmind service jobs for THIS document, counted from its task rows.

    The owning page-range task logs `[Docmind] success` while polling the
    service; cache hits and in-flight waits do not. Counted by document id in
    the database, so a second executor process or a log rotation cannot hide
    or double-count what this document actually spent.
    """
    e = env()
    c = psycopg2.connect(
        host=e.get("RAGFLOW_PG_HOST", "127.0.0.1"),
        port=e.get("RAGFLOW_PG_PORT", "5432"),
        user=e.get("RAGFLOW_PG_USER", "ragflow"),
        dbname=e.get("RAGFLOW_PG_DATABASE", "postgres"),
        password=e["RAGFLOW_PG_PASSWORD"],
    )
    try:
        with c.cursor() as cur:
            cur.execute(
                "select count(*) from task where doc_id=%s and progress_msg like %s",
                (doc_id, "%[Docmind] success%"),
            )
            return int(cur.fetchone()[0])
    finally:
        c.close()


def failed_tasks(doc_id: str) -> int:
    """Page-range tasks of this document that ended failed (progress -1).

    A partial document (one range failed, another succeeded) must fail the
    check, not pass with fewer chunks.
    """
    e = env()
    c = psycopg2.connect(
        host=e.get("RAGFLOW_PG_HOST", "127.0.0.1"),
        port=e.get("RAGFLOW_PG_PORT", "5432"),
        user=e.get("RAGFLOW_PG_USER", "ragflow"),
        dbname=e.get("RAGFLOW_PG_DATABASE", "postgres"),
        password=e["RAGFLOW_PG_PASSWORD"],
    )
    try:
        with c.cursor() as cur:
            cur.execute("select count(*) from task where doc_id=%s and progress=-1", (doc_id,))
            return int(cur.fetchone()[0])
    finally:
        c.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdf", default="/tmp/attn.pdf")
    ap.add_argument("--expect-chunks", type=int, default=20)
    ap.add_argument(
        "--expect-fallback",
        action="store_true",
        help="executor started with a low DOCMIND_MAX_PAGES: expect 0 jobs, a logged DeepDOC fallback, and chunks",
    )
    args = ap.parse_args()
    pdf = Path(args.pdf)
    if not pdf.is_file():
        urllib.request.urlretrieve(PAPER, pdf)
    unique = Path(tempfile.mkdtemp()) / pdf.name
    unique.write_bytes(
        pdf.read_bytes() + b"\n%" + uuid.uuid4().hex.encode() + b"\n"
    )  # still a valid PDF
    pdf = unique
    http = httpx.Client(headers={"Authorization": "Bearer " + api_token(env())}, timeout=120)
    log = ROOT / "ragflow" / "logs" / "task_executor_common_0.log"
    start = log.stat().st_size if log.exists() else 0
    ds = http.post(f"{BASE}/datasets", json={"name": f"docmind-ds-{int(time.time())}"}).json()
    if ds.get("code") != 0:
        print("DOCMIND_DATASET_FAIL create:", str(ds.get("message"))[:120])
        return 1
    ds = ds["data"]
    try:
        layout = ds["parser_config"].get("layout_recognize")
        doc = http.post(
            f"{BASE}/datasets/{ds['id']}/documents",
            files={"file": (pdf.name, pdf.open("rb"), "application/pdf")},
        ).json()["data"][0]
        http.post(f"{BASE}/datasets/{ds['id']}/chunks", json={"document_ids": [doc["id"]]})
        d = {}
        for _ in range(90):
            time.sleep(10)
            d = http.get(f"{BASE}/datasets/{ds['id']}/documents", params={"id": doc["id"]}).json()[
                "data"
            ]["docs"][0]
            if d["run"] in ("DONE", "FAIL"):
                break
        jobs = docmind_jobs(doc["id"])
        failed = failed_tasks(doc["id"])
        if args.expect_fallback:
            fell_back = "falling back to DeepDOC" in log_since(start)
            ok = (
                layout == "Docmind"
                and d.get("run") == "DONE"
                and (d.get("chunk_count") or 0) > 0
                and jobs == 0
                and fell_back
                and failed == 0
            )
            print(
                f"layout={layout} run={d.get('run')} chunks={d.get('chunk_count')} "
                f"docmind_jobs={jobs} failed_tasks={failed} fallback_logged={fell_back}"
            )
            print("DOCMIND_FALLBACK_OK" if ok else "DOCMIND_FALLBACK_FAIL")
            return 0 if ok else 1
        ok = (
            layout == "Docmind"
            and d.get("run") == "DONE"
            and d.get("chunk_count") == args.expect_chunks
            and jobs == 1
            and failed == 0
        )
        print(
            f"layout={layout} run={d.get('run')} chunks={d.get('chunk_count')} docmind_jobs={jobs} "
            f"failed_tasks={failed}"
        )
        print("DOCMIND_DATASET_OK" if ok else "DOCMIND_DATASET_FAIL")
        return 0 if ok else 1
    finally:
        http.request(
            "DELETE", f"{BASE}/datasets", json={"ids": [ds["id"]]}
        )  # httpx.delete takes no body
        http.close()


if __name__ == "__main__":
    sys.exit(main())
