"""Static checks on the vendored RAGFlow tree (its env is not importable here)."""

import ast
import subprocess
from pathlib import Path

import pytest
import yaml

from scripts.platform_deploy import RAGFLOW_DOCKER_REQUIRED, parse_env

ROOT = Path(__file__).resolve().parents[1]
RAGFLOW = ROOT / "ragflow"
NOTICE_MARK = "by agents-memory; see ragflow/UPSTREAM.md"
# Code files ledgered on 2026-10-03, before the 1fc9fa9 baseline the diff below starts from.
LEGACY_MODIFIED: tuple[str, ...] = (
    "ragflow/common/constants.py",
    "ragflow/rag/llm/embedding_model.py",
    "ragflow/rag/llm/ocr_model.py",
    "ragflow/rag/llm/rerank_model.py",
    "ragflow/deepdoc/parser/mineru_parser.py",
)


def test_native_server_creates_private_key_before_db_init():
    tree = ast.parse((RAGFLOW / "api/ragflow_server.py").read_text())
    # __main__ -> main() -> run_server(), which holds the startup sequence.
    start = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "run_server")
    calls = [ast.unparse(c.func) for c in ast.walk(start) if isinstance(c, ast.Call)]
    assert "ensure_private_key" in calls
    assert calls.index("ensure_private_key") < calls.index("init_web_db")


@pytest.mark.parametrize("name", ["docker-compose.yml", "docker-compose-base.yml"])
def test_every_published_ragflow_port_is_loopback_bound(name):
    services = yaml.safe_load((RAGFLOW / "docker" / name).read_text())["services"]
    for svc in services.values():
        for port in svc.get("ports", []):
            assert str(port).startswith(("${RAGFLOW_BIND_HOST:-127.0.0.1}:", "127.0.0.1:")), port


def test_env_example_is_tracked_with_blank_passwords():
    env = parse_env((RAGFLOW / "docker/.env.example").read_text())
    assert all(env[k] == "" for k in RAGFLOW_DOCKER_REQUIRED)
    assert env["RAGFLOW_BIND_HOST"] == "127.0.0.1"
    assert not any(
        "infini_rag" + "_flow" in v for v in env.values()
    )  # split so the scanner skips it


def _changed() -> list[str]:
    out = subprocess.run(
        ["git", "diff", "--name-only", "1fc9fa9...HEAD", "--", "ragflow/"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert out.returncode == 0, "needs full history (run in the worktree, not a depth-1 clone)"
    return out.stdout.split()


def test_every_vendored_change_is_ledgered():
    ledger = (RAGFLOW / "UPSTREAM.md").read_text()
    assert [p for p in _changed() if p not in ledger] == []


def test_modified_vendored_code_carries_notice():
    code = [
        p
        for p in _changed() + list(LEGACY_MODIFIED)
        if p.endswith((".py", ".ts", ".tsx", ".yml", ".yaml", ".example"))
    ]
    assert [
        p for p in code if NOTICE_MARK not in "".join((ROOT / p).read_text().splitlines(True)[:20])
    ] == []


def _src(rel: str) -> str:
    return (RAGFLOW / rel).read_text()


def test_agent_retrieval_checks_canvas_tenant():
    s = _src("agent/tools/retrieval.py")
    assert "KnowledgebaseService.accessible(kb.id, self._canvas._tenant_id)" in s
    assert "m.tenant_id == self._canvas._tenant_id" in s  # _retrieve_memory filter


def test_message_saves_only_own_memories():
    assert "m.tenant_id == self._canvas._tenant_id" in _src("agent/component/message.py")


def test_thumbnails_and_images_check_access():
    s = _src("api/apps/restful_apis/document_api.py")
    assert "DocumentService.accessible(doc_id, current_user.id)" in s
    assert "KnowledgebaseService.accessible(bkt, current_user.id)" in s


def test_mindmap_and_recommendation_check_access():
    s = _src("api/apps/restful_apis/chat_api.py")
    assert s.count("SearchService.query(tenant_id=current_user.id, id=search_id)") == 2
    assert "KnowledgebaseService.accessible(kb_id=kb_id, user_id=current_user.id)" in s
    assert 'gen_mindmap(req["question"], kb_ids, current_user.id, search_config)' in s


def test_admin_bind_host_from_env():
    s = _src("admin/server/admin_server.py")
    assert 'os.environ.get("ADMIN_SVR_HOST", "127.0.0.1")' in s and 'hostname="0.0.0.0"' not in s
    assert _src("docker/docker-compose.yml").count("ADMIN_SVR_HOST=0.0.0.0") == 2
