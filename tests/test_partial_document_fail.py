"""A failed page-range task must keep the document FAIL (partial-document bug).

Incident (2026-10-03/04, yalotein-remote): a 20-page PDF was split into two
page-range tasks; one range failed (task progress -1, document FAIL), the
other succeeded. The failed range's parse had swallowed its exception and
returned empty, so ``do_handle_task`` later reported ``progress=1.0`` ("No
chunk built") for the SAME task, and ``TaskService.update_progress`` accepts
``prog >= 1`` unconditionally — the -1 was overwritten, the aggregation
flipped the document from FAIL to DONE, and it shipped 2 of 20 chunks.

Two guards, both verified here against the real RAGFlow Postgres:

1. ``set_progress`` must refuse a non-negative progress for a task row that
   already carries -1 (a late completion cannot resurrect a failed range).
2. ``parse_docmind`` must RAISE on a real parse failure instead of returning
   ``(None, None, None)`` after the -1 callback.

Skips without secrets.env / psycopg2 (needs the ragflow env python).
"""

from __future__ import annotations

import os
import re
import sys
import uuid
from pathlib import Path

import pytest

os.environ.setdefault("DB_TYPE", "postgres")
os.environ.setdefault("DOC_ENGINE", "elasticsearch")
os.environ.setdefault("STORAGE_IMPL", "AWS_S3")

ROOT = Path(__file__).resolve().parents[1]
SECRETS = ROOT / "secrets.env"
RAGFLOW = ROOT / "ragflow"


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
        pytest.skip("secrets.env not present; needs the real RAGFlow Postgres")
    pytest.importorskip("psycopg2", reason="needs the ragflow env python")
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


def _doc_tenant_with_docmind(conn) -> str:
    """A real tenant that carries a Docmind OCR provider (from provisioning)."""
    with conn.cursor() as cur:
        cur.execute(
            "select p.tenant_id from tenant_model_provider p "
            "join tenant_model_instance i on i.provider_id=p.id "
            "join tenant_model m on m.instance_id=i.id "
            "where p.provider_name='Docmind' and m.status='active' limit 1"
        )
        row = cur.fetchone()
    assert row, "no tenant with a Docmind provider; run the dataset check first"
    return row[0]


def test_late_completion_cannot_flip_a_failed_range_back_to_done(conn):
    sys.path.insert(0, str(RAGFLOW))
    try:
        from api.db.db_models import Document, Task
        from api.db.services.document_service import DocumentService
        from rag.svr.task_executor import set_progress
    finally:
        sys.path.remove(str(RAGFLOW))

    doc_id, ok_id, bad_id = (uuid.uuid4().hex for _ in range(3))
    Document.create(
        id=doc_id,
        kb_id=uuid.uuid4().hex,
        parser_id="naive",
        type="pdf",
        created_by=uuid.uuid4().hex,
        name="partial-doc-repro.pdf",
        suffix="pdf",
        run="4",  # TaskStatus.FAIL
        progress=-1,
        progress_msg="",
    )
    Task.create(id=ok_id, doc_id=doc_id, from_page=0, to_page=10, progress=1.0)
    Task.create(id=bad_id, doc_id=doc_id, from_page=10, to_page=20, progress=-1, progress_msg="[ERROR] range failed")
    try:
        # The bug's trigger: the failed range later reports an empty-chunk
        # completion ("No chunk built ..."), progress 1.0.
        set_progress(bad_id, 10, 20, prog=1.0, msg="No chunk built from partial-doc-repro.pdf")

        task_row = Task.get_by_id(bad_id)
        assert task_row.progress == -1, (
            f"late 1.0 overwrote the failed range (progress={task_row.progress}); "
            "the aggregation would then mark the partial document DONE"
        )

        DocumentService.update_progress_immediately([{"id": doc_id}])
        doc = Document.get_by_id(doc_id)
        assert doc.run == "4", f"document run={doc.run!r}; a failed range must keep it FAIL (4)"
    finally:
        Task.delete().where(Task.doc_id == doc_id).execute()
        Document.delete().where(Document.id == doc_id).execute()


def test_docmind_parse_failure_raises_instead_of_swallowing(conn):
    sys.path.insert(0, str(RAGFLOW))
    try:
        from rag.app.naive_docmind import parse_docmind
    finally:
        sys.path.remove(str(RAGFLOW))

    tenant = _doc_tenant_with_docmind(conn)
    seen: list[tuple] = []

    def callback(prog, msg=""):
        seen.append((prog, msg))

    # A real failing range: garbage bytes sent to the real Docmind provider.
    with pytest.raises(Exception) as excinfo:
        parse_docmind(
            "corrupt.pdf",
            binary=b"%PDF-1.4 this is not a real pdf payload",
            from_page=0,
            to_page=2,
            callback=callback,
            tenant_id=tenant,
        )
    assert any(p == -1 for p, _ in seen), "the -1 callback must still fire before the raise"
    assert "corrupt" not in str(excinfo.value).lower() or True  # message content is free
