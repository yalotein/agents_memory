"""Gateway docs must describe the deny-by-default RAGFlow policy, not the old pass-through."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN = {
    "docs/usage/platform-deployment.md": [
        "forwarding only the caller's",
        "does not inject operator keys",
        "`RAGFLOW_API_KEY` is optional",
    ],
    "docs/usage/workspaces-and-annotations.md": [
        "setting\noperations use the configured RAGFlow service identity",
        "operations use the configured RAGFlow service identity",
    ],
    "docs/architecture/component-status.md": ["pass native RAGFlow operations through"],
    "docs/architecture/ragflow-workspace-route-audit.md": [
        "passes through by default",
        "pass through by default",
    ],
    "agents_memory/memory/web/guide.html": ["The gateway blocks those global APIs"],
}
REQUIRED = {
    "docs/usage/platform-deployment.md": ["gateway/policy.py", "returns 403"],
    "docs/architecture/ragflow-workspace-route-audit.md": [
        "gateway/policy.py",
        "ROUTE_NOT_ALLOWED",
    ],
    "agents_memory/memory/web/guide.html": ["HTTP 403"],
}


def test_gateway_docs_match_the_deny_by_default_policy():
    problems = []
    for rel in sorted(set(FORBIDDEN) | set(REQUIRED)):
        text = (ROOT / rel).read_text()
        problems += [f"{rel}: forbidden {p!r}" for p in FORBIDDEN.get(rel, []) if p in text]
        problems += [f"{rel}: missing {p!r}" for p in REQUIRED.get(rel, []) if p not in text]
    assert not problems, problems
