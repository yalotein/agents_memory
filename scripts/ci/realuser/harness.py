"""Shared kit for the real-user, real-scenario acceptance gate (wave 1).

Every surface the product exposes is driven the way a real user drives it:
  * identities are minted ONLY via the documented bootstrap
    (``am keys mint --local --identity``, sub = tenant = user);
  * the Claude-Code skill client (``memory_client.py``) runs as a subprocess,
    exactly as its SKILL.md documents;
  * the MCP server is driven over real stdio sessions (the skill client's own
    ``MemorySession``), with ``RAGFLOW_API_KEY`` inherited so the semantic
    index is LIVE;
  * the HTTP API on :8009 is driven with raw urllib (m2-gate style);
  * office artifacts are real-format binaries built with the stdlib only.

The runner owns process/service lifecycle; this module owns personas, checks,
file builders, and the committed cleanup + residue assertion.

Run context (see gate_real_user_scenarios.py):
  source scripts/secrets.sh
  export RAGFLOW_API_KEY=$(psql ... api_token ...)
  .venv/bin/python scripts/ci/gate_real_user_scenarios.py
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
import zipfile
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from xml.sax.saxutils import escape as xml_escape

import sqlalchemy as sa

REPO = Path(__file__).resolve().parents[3]
PY = REPO / ".venv" / "bin" / "python"
SKILL_CLIENT = REPO / "extensions" / "claude-code-skills" / "memory" / "memory_client.py"

if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from extensions.memory._dsn import APP_DSN_ENV, to_sqlalchemy_url

BASE = os.environ.get("AM_ORCHESTRATOR_URL", "http://127.0.0.1:8009")
RF_BASE = os.environ.get("RAGFLOW_BASE_URL", "http://127.0.0.1:9380").rstrip("/")

# Projection tables swept per registered tenant, FK-safe order (the 0006
# membership audit trigger writes membership_events on memberships DELETE, so
# events must be swept AFTER memberships — same idiom as gate_team_corpus).
_PROJECTION_TABLES = (
    "claim_provenance",
    "sources",
    "findings",
    "ruled_out",
    "memories",
    "investigation_events",
)
_TEAM_TABLES = ("team_invites", "memberships", "membership_events", "team_policies", "teams")


@dataclass
class Ctx:
    """One gate run: nonce, DB engine, check registry, persona/cleanup state."""

    nonce: str
    engine: sa.Engine
    checks: list[dict[str, Any]] = field(default_factory=list)
    subs: list[str] = field(default_factory=list)  # personal identity subs (tenant==user==sub)
    team_ids: list[str] = field(default_factory=list)  # registered team tenants
    personas: dict[str, str] = field(default_factory=dict)  # label -> plaintext key


# --------------------------------------------------------------------------- #
# Checks                                                                      #
# --------------------------------------------------------------------------- #


def check(ctx: Ctx, name: str, ok: bool, detail: str = "") -> None:
    """Record one PASS/FAIL; abort the run into the runner's finally on FAIL."""
    ctx.checks.append({"check": name, "ok": ok, "detail": detail})
    print(f"{'PASS' if ok else 'FAIL'}  {name}{' — ' + detail if detail else ''}")
    if not ok:
        raise SystemExit(1)


# --------------------------------------------------------------------------- #
# SKIP guard (gate_team_corpus idiom)                                          #
# --------------------------------------------------------------------------- #


def skip_reason() -> str | None:
    """Why the gate must skip today, or None when the live stack is usable."""
    import httpx

    raw = os.environ.get(APP_DSN_ENV, "")
    if not raw:
        return f"{APP_DSN_ENV} is not set (source scripts/secrets.sh first)"
    engine = None
    try:
        engine = sa.create_engine(to_sqlalchemy_url(raw), connect_args={"connect_timeout": 5})
        with engine.connect() as conn:
            conn.execute(sa.text("SELECT 1 FROM agents_memory.teams WHERE false"))
    except Exception as exc:  # store down, or schema not migrated
        return f"store unreachable or teams schema missing: {type(exc).__name__}: {exc}"
    finally:
        if engine is not None:
            engine.dispose()
    key = os.environ.get("RAGFLOW_API_KEY", "")
    if not key:
        return "RAGFLOW_API_KEY is not exported; the corpus legs cannot run live"
    try:
        httpx.get(
            f"{RF_BASE}/api/v1/datasets",
            headers={"Authorization": f"Bearer {key}"},
            params={"page": 1, "page_size": 1},
            timeout=10,
        )
    except Exception as exc:
        return f"RAGFlow unreachable at {RF_BASE}: {type(exc).__name__}: {exc}"
    return None


# --------------------------------------------------------------------------- #
# Surfaces                                                                     #
# --------------------------------------------------------------------------- #


def http(method: str, path: str, body: dict | None = None, token: str | None = None):
    """Raw urllib against the :8009 HTTP service (m2-gate style)."""
    req = urllib.request.Request(
        BASE + path,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json"},
    )
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            return exc.code, json.loads(raw or b"{}")
        except json.JSONDecodeError:
            return exc.code, {"_raw": raw.decode(errors="replace")[:200]}


def cli(*argv: str):
    """The ``am`` CLI surface: ``.venv/bin/python -m extensions.memory.cli``."""
    p = subprocess.run(
        [str(PY), "-m", "extensions.memory.cli", *argv],
        capture_output=True,
        text=True,
        cwd=REPO,
        env=os.environ,
        check=False,
    )
    parsed = None
    for stream in (p.stdout, p.stderr):
        try:
            parsed = json.loads(stream)
            break
        except (json.JSONDecodeError, ValueError):
            continue
    return p.returncode, parsed, (p.stdout + p.stderr).strip()


def skill_cli(*argv: str, api_key: str):
    """The skill surface: drive ``memory_client.py`` as a subprocess with a key."""
    p = subprocess.run(
        [str(PY), str(SKILL_CLIENT), *argv, "--api-key", api_key],
        capture_output=True,
        text=True,
        cwd=REPO,
        env=os.environ,
        check=False,
    )
    parsed = None
    try:
        parsed = json.loads(p.stdout)
    except json.JSONDecodeError:
        pass
    return p.returncode, parsed, p.stderr.strip()


def _load_skill_client():
    """Import ``memory_client.py`` by file path (its parent dir has a hyphen)."""
    spec = importlib.util.spec_from_file_location("am_memory_skill_client", SKILL_CLIENT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@asynccontextmanager
async def mcp_session(api_key: str):
    """One live stdio MCP session via the skill client's ``MemorySession``.

    The environment is inherited — including ``RAGFLOW_API_KEY`` and
    ``AGENTS_MEMORY_DSN`` — so the index is LIVE and every session is a fresh
    server subprocess backed by real Postgres.
    """
    client = _load_skill_client()
    env = dict(os.environ)
    env["AGENTS_MEMORY_API_KEY"] = api_key
    session = client.MemorySession(env=env)
    await session.__aenter__()

    async def call(tool: str, args: dict[str, Any]) -> dict[str, Any]:
        return await session.call(tool, {**args, "api_key": api_key})

    try:
        yield SimpleNamespace(call=call)
    finally:
        await session.__aexit__(None, None, None)


def run_async(coro):
    """Run one async MCP block (a fresh event loop per block)."""
    return asyncio.run(coro)


# --------------------------------------------------------------------------- #
# Personas (documented bootstrap ONLY)                                         #
# --------------------------------------------------------------------------- #


def mint_personal(ctx: Ctx, label: str) -> tuple[str, str]:
    """Mint ``<label>.<nonce>`` via ``am keys mint --local --identity`` ONLY.

    Returns ``(sub, plaintext_key)``; registers the sub for cleanup. The
    identity contract is sub = tenant = user (the 0005 shared-scope trigger
    enforces it); the plaintext key is never printed.
    """
    sub = f"{label}.{ctx.nonce}"
    rc, out, err = cli("keys", "mint", "--local", "--identity", sub, "--json")
    ok = rc == 0 and isinstance(out, dict) and str(out.get("api_key", "")).startswith("sk_am_")
    check(ctx, f"mint persona {sub} via documented bootstrap", ok, "" if ok else f"rc={rc} {err[:200]}")
    ctx.subs.append(sub)
    ctx.personas[label] = out["api_key"]
    return sub, out["api_key"]


def register_team(ctx: Ctx, team_id: str) -> None:
    ctx.team_ids.append(team_id)


# --------------------------------------------------------------------------- #
# Real-file builders (stdlib only; real prose, no markers)                     #
# --------------------------------------------------------------------------- #


def build_docx(path: Path, paragraphs: list[str]) -> None:
    """A minimal but VALID .docx (OOXML zip) carrying real prose."""
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        "</Relationships>"
    )
    body = "".join(
        f"<w:p><w:r><w:t xml:space=\"preserve\">{xml_escape(p)}</w:t></w:r></w:p>" for p in paragraphs
    )
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body}</w:body>"
        "</w:document>"
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("word/document.xml", document)


def _pptx_text_body(lines: list[str]) -> str:
    paras = "".join(f"<a:p><a:r><a:t>{xml_escape(t)}</a:t></a:r></a:p>" for t in lines)
    return f"<p:txBody><a:bodyPr/><a:lstStyle/>{paras}</p:txBody>"


def build_pptx(path: Path, slides: list[list[str]]) -> None:
    """A minimal but VALID .pptx (python-pptx openable): master + layout + slides."""
    n = len(slides)
    overrides = (
        '<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>'
        '<Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>'
        '<Override PartName="/ppt/slideLayouts/slideLayout1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>'
        + "".join(
            f'<Override PartName="/ppt/slides/slide{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
            for i in range(1, n + 1)
        )
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        f"{overrides}</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="ppt/presentation.xml"/>'
        "</Relationships>"
    )
    sld_ids = "".join(f'<p:sldId id="{255 + i}" r:id="rId{2 + i}"/>' for i in range(1, n + 1))
    presentation = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<p:presentation xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
        '<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
        f"<p:sldIdLst>{sld_ids}</p:sldIdLst>"
        "</p:presentation>"
    )
    pres_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" '
        'Target="slideMasters/slideMaster1.xml"/>'
        + "".join(
            f'<Relationship Id="rId{2 + i}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" '
            f'Target="slides/slide{i}.xml"/>'
            for i in range(1, n + 1)
        )
        + "</Relationships>"
    )
    master = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<p:sldMaster xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
        "<p:cSld><p:spTree>"
        "<p:nvGrpSpPr><p:cNvPr id=\"1\" name=\"\"/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>"
        "<p:grpSpPr/></p:spTree></p:cSld>"
        "</p:sldMaster>"
    )
    master_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" '
        'Target="../slideLayouts/slideLayout1.xml"/>'
        "</Relationships>"
    )
    layout = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<p:sldLayout xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
        '<p:cSld name="Blank"><p:spTree>'
        "<p:nvGrpSpPr><p:cNvPr id=\"1\" name=\"\"/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>"
        "<p:grpSpPr/></p:spTree></p:cSld>"
        "</p:sldLayout>"
    )
    layout_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" '
        'Target="../slideMasters/slideMaster1.xml"/>'
        "</Relationships>"
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("ppt/presentation.xml", presentation)
        zf.writestr("ppt/_rels/presentation.xml.rels", pres_rels)
        zf.writestr("ppt/slideMasters/slideMaster1.xml", master)
        zf.writestr("ppt/slideMasters/_rels/slideMaster1.xml.rels", master_rels)
        zf.writestr("ppt/slideLayouts/slideLayout1.xml", layout)
        zf.writestr("ppt/slideLayouts/_rels/slideLayout1.xml.rels", layout_rels)
        for i, lines in enumerate(slides, start=1):
            slide = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                '<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
                'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
                "<p:cSld><p:spTree>"
                "<p:nvGrpSpPr><p:cNvPr id=\"1\" name=\"\"/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>"
                "<p:grpSpPr/>"
                "<p:sp><p:nvSpPr><p:cNvPr id=\"2\" name=\"Text\"/><p:cNvSpPr txBox=\"1\"/><p:nvPr/></p:nvSpPr>"
                "<p:spPr/>"
                f"{_pptx_text_body(lines)}"
                "</p:sp></p:spTree></p:cSld>"
                "</p:sld>"
            )
            slide_rels = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" '
                'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" '
                'Target="../slideLayouts/slideLayout1.xml"/>'
                "</Relationships>"
            )
            zf.writestr(f"ppt/slides/slide{i}.xml", slide)
            zf.writestr(f"ppt/slides/_rels/slide{i}.xml.rels", slide_rels)


def _pdf_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build_pdf(path: Path, lines: list[str]) -> None:
    """A minimal but VALID single-page PDF with a real text stream."""
    stream_lines = ["BT", "/F1 11 Tf", "72 740 Td", "16 TL"]
    for line in lines:
        stream_lines.append(f"({_pdf_escape(line)}) Tj")
        stream_lines.append("T*")
    stream_lines.append("ET")
    stream = "\n".join(stream_lines).encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>"
        ),
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref_at = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_at}\n%%EOF\n"
    ).encode()
    path.write_bytes(bytes(out))


# --------------------------------------------------------------------------- #
# Cleanup + residue (committed order; RAGFlow datasets via HTTP API)           #
# --------------------------------------------------------------------------- #


def _tenants(ctx: Ctx) -> list[str]:
    return [*ctx.subs, *ctx.team_ids]


def _delete_ragflow_datasets(tenants: list[str]) -> None:
    """gate_team_corpus idiom: list datasets by name, delete via the HTTP API."""
    import httpx

    key = os.environ.get("RAGFLOW_API_KEY", "")
    if not key:
        return
    for tenant in tenants:
        name = f"agent-memory::{tenant}"
        ds = httpx.get(
            f"{RF_BASE}/api/v1/datasets",
            headers={"Authorization": f"Bearer {key}"},
            params={"name": name},
            timeout=30,
        ).json()
        ids = [d["id"] for d in ds.get("data") or []]
        if ids:
            httpx.request(
                "DELETE",
                f"{RF_BASE}/api/v1/datasets",
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                json={"ids": ids},
                timeout=30,
            )


def final_cleanup(ctx: Ctx) -> None:
    """Committed FK-safe sweep of every registered tenant + its RAGFlow dataset."""
    tenants = _tenants(ctx)
    if not tenants:
        return
    with ctx.engine.begin() as conn:
        for tenant in tenants:
            content_ids = [
                row[0]
                for row in conn.execute(
                    sa.text(
                        "SELECT content_id FROM agents_memory.memories "
                        "WHERE tenant = :t AND content_id IS NOT NULL "
                        "UNION "
                        "SELECT content_id FROM agents_memory.claim_provenance "
                        "WHERE tenant = :t AND content_id IS NOT NULL"
                    ),
                    {"t": tenant},
                )
            ]
            for table in _PROJECTION_TABLES:
                conn.execute(
                    sa.text(f"DELETE FROM agents_memory.{table} WHERE tenant = :t"), {"t": tenant}
                )
            if content_ids:
                conn.execute(
                    sa.text(
                        "DELETE FROM agents_memory.claim_content c "
                        "WHERE c.id = ANY(:ids) "
                        "AND NOT EXISTS (SELECT 1 FROM agents_memory.claim_provenance p "
                        "                WHERE p.content_id = c.id) "
                        "AND NOT EXISTS (SELECT 1 FROM agents_memory.memories m "
                        "                WHERE m.content_id = c.id)"
                    ),
                    {"ids": content_ids},
                )
            conn.execute(
                sa.text(
                    "DELETE FROM agents_memory.api_keys WHERE tenant = :t OR sub = :t OR user_id = :t"
                ),
                {"t": tenant},
            )
        # Team glue: memberships BEFORE membership_events (the 0006 trigger
        # writes new event rows on memberships DELETE); teams last.
        for table in ("team_invites", "memberships"):
            conn.execute(
                sa.text(f"DELETE FROM agents_memory.{table} WHERE tenant = ANY(:t)"), {"t": tenants}
            )
        conn.execute(
            sa.text("DELETE FROM agents_memory.membership_events WHERE tenant = ANY(:t)"),
            {"t": tenants},
        )
        if (
            conn.execute(sa.text("SELECT to_regclass('agents_memory.team_policies')")).scalar()
            is not None
        ):
            conn.execute(
                sa.text("DELETE FROM agents_memory.team_policies WHERE tenant = ANY(:t)"),
                {"t": tenants},
            )
        conn.execute(
            sa.text("DELETE FROM agents_memory.teams WHERE tenant = ANY(:t)"), {"t": tenants}
        )
    _delete_ragflow_datasets(tenants)


def residue_report(ctx: Ctx) -> bool:
    """Zero-residue assertion over every registered tenant (DB + RAGFlow)."""
    tenants = _tenants(ctx)
    residue: dict[str, Any] = {}
    if tenants:
        with ctx.engine.connect() as conn:
            for table in ("memories", "findings", "ruled_out", "sources",
                          "claim_provenance", "investigation_events",
                          "team_invites", "memberships", "membership_events", "teams"):
                residue[table] = conn.execute(
                    sa.text(f"SELECT COUNT(*) FROM agents_memory.{table} WHERE tenant = ANY(:t)"),
                    {"t": tenants},
                ).scalar()
            residue["api_keys"] = conn.execute(
                sa.text(
                    "SELECT COUNT(*) FROM agents_memory.api_keys "
                    "WHERE tenant = ANY(:t) OR sub = ANY(:t) OR user_id = ANY(:t)"
                ),
                {"t": tenants},
            ).scalar()
    import httpx

    key = os.environ.get("RAGFLOW_API_KEY", "")
    ds_left = 0
    if key:
        for tenant in tenants:
            ds = httpx.get(
                f"{RF_BASE}/api/v1/datasets",
                headers={"Authorization": f"Bearer {key}"},
                params={"name": f"agent-memory::{tenant}"},
                timeout=30,
            ).json()
            ds_left += len(ds.get("data") or [])
    residue["ragflow_datasets_left"] = ds_left
    print("RESIDUE: " + json.dumps(residue, sort_keys=True))
    ok = all(v == 0 for v in residue.values())
    if not ok:
        print("RESIDUE NONZERO — manual cleanup required", file=sys.stderr)
    return ok
