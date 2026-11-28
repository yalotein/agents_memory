"""Docs must describe the deny-by-default RAGFlow gateway and the frozen private A2A relay."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN = {
    "docs/usage/platform-deployment.md": [
        "forwarding only the caller's",
        "does not inject operator keys",
        "`RAGFLOW_API_KEY` is optional",
        # R3 fixes:AMFIX-4: no document tool answer carries that reason any more, and no log
        # line writes it; the tools answer a RAGFLOW_UNCONFIGURED warning.
        "report `ragflow_not_configured`",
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


# Row 9.3 (ruling B24): the private relay and demo fleet are frozen, not the product's A2A layer.
A2A_FORBIDDEN = {
    "CLAUDE.md": ["an A2A agent-to-agent protocol", "A2A is served by"],
    "AGENTS.md": ["an A2A agent-to-agent protocol", "A2A is served by"],
    "pyproject.toml": ["A2A agent-to-agent protocol"],
    "docs/architecture/overview.md": ["The agent-to-agent HTTP protocol"],
}
A2A_REQUIRED = {
    "CLAUDE.md": ["2026-11-22-frozen-a2a-relay.md"],
    "AGENTS.md": ["2026-11-22-frozen-a2a-relay.md"],
    "docs/architecture/multi-agent-a2a.md": ["**Status: frozen.**", "not the product's A2A layer"],
    "docs/architecture/component-status.md": ["2026-11-22-frozen-a2a-relay.md"],
    "docs/usage/platform-deployment.md": ["2026-11-22-frozen-a2a-relay.md"],
    "docs/issues/README.md": ["2026-11-22-frozen-a2a-relay.md"],
    "docs/issues/2026-11-22-frozen-a2a-relay.md": ["EXCH-11"],
}


def test_a2a_docs_call_the_relay_frozen_not_the_product_layer():
    problems = []
    for rel in sorted(set(A2A_FORBIDDEN) | set(A2A_REQUIRED)):
        text = (ROOT / rel).read_text()
        problems += [f"{rel}: forbidden {p!r}" for p in A2A_FORBIDDEN.get(rel, []) if p in text]
        problems += [f"{rel}: missing {p!r}" for p in A2A_REQUIRED.get(rel, []) if p not in text]
    assert not problems, problems


MCP_DOCS = [
    "README.md",
    "docs/README_zh.md",
    "docs/usage/platform-deployment.md",
    "agents_memory/claude-code-skills/agents-memory/SKILL.md",
]


def test_claude_mcp_add_lines_read_the_key_from_the_environment():  # review F4
    # A double-quoted or literal key is saved in plaintext in Claude Code's config.
    safe = "--header 'Authorization: Bearer ${AGENTS_MEMORY_API_KEY}'"
    for rel in MCP_DOCS:
        text = (ROOT / rel).read_text()
        headers = [line for line in text.splitlines() if "--header" in line]
        assert headers and all(safe in line for line in headers), (rel, headers)


# Rescue wave K review K:TRUTH-12: keymint.mark_used writes last_used_at and nothing else, so a
# key minted before migration 0025 never shows a shape. One sentence, copied into five places,
# promised that all three were filled when the key is used.
OLDER_KEY_DOCS = [
    "docs/architecture/orchestrator.md",
    "docs/architecture/component-status.md",
    "agents_memory/platform/app_routes_keys.py",  # the OpenAPI description of GET /am/v1/keys
    "agents_memory/memory/migrations/0025_key_shape.sql",
    "agents_memory/memory/migrations/README.md",
]
OLDER_KEY_FORBIDDEN = [
    "before migration 0025 until it is used",
    "before 0025 keeps NULL",
    "null for a key minted before 0025",
]
OLDER_KEY_REQUIRED = "never shows a shape"


def test_older_key_docs_promise_only_its_last_use():
    problems = []
    for rel in OLDER_KEY_DOCS:
        text = (ROOT / rel).read_text()
        problems += [f"{rel}: forbidden {p!r}" for p in OLDER_KEY_FORBIDDEN if p in text]
        if OLDER_KEY_REQUIRED not in text:
            problems.append(f"{rel}: missing {OLDER_KEY_REQUIRED!r}")
    assert not problems, problems


# The document tools stopped answering ``degraded: true`` with a ``reason`` on 2026-11-20: the
# guard turns that into ``warnings[]`` (server_auth._degraded_warning).
DOCUMENT_TOOL_PAGES = (
    "docs/usage/corpus-file-ingest.md",
    "docs/usage/workspaces-and-annotations.md",
)
WARNING_CODES = (
    "RAGFLOW_UNCONFIGURED",
    "RAGFLOW_UNAVAILABLE",
    "DATASET_UNAVAILABLE",
    "WORKSPACE_PREPARING",
)


def test_document_tool_pages_teach_warnings_not_the_removed_degraded_flag():
    """A page that teaches the old check makes an unconfigured or failed RAGFlow read as a
    healthy empty answer: the flag it names is never in the answer."""
    corpus, annotations = ((ROOT / rel).read_text() for rel in DOCUMENT_TOOL_PAGES)
    for rel, text in zip(DOCUMENT_TOOL_PAGES, (corpus, annotations), strict=True):
        assert "degraded" not in text.lower(), rel
    for code in WARNING_CODES:  # the table names each code the tools answer with
        assert f"| `{code}` |" in corpus, code
    for code in ("RAGFLOW_UNCONFIGURED", "RAGFLOW_UNAVAILABLE"):  # what create_annotation answers
        assert code in annotations, code


# Final review, after round 3 (R3 fixes:AMFIX-3): the two 16 MiB doors do not answer a malformed
# body alike. The tools RPC answers ``400 VALIDATION_ERROR`` naming the body. The mount hands the
# body on, and the ``mcp`` package answers its own ``400``, a JSON-RPC parse error (``-32700``)
# that is not the platform's envelope (``agents_memory/platform/test_mcp_http.py``,
# ``test_every_other_body_is_handed_on_as_it_came``). The page said both doors answered
# ``VALIDATION_ERROR`` to any body "the JSON parser cannot take", so a client written against it
# read a catalog code and a request id that are not there.
BODY_RULE_OVERBROAD = (
    "or that the JSON parser cannot take, is `400 VALIDATION_ERROR` naming the body"
)
BODY_RULE_PAGE = "docs/usage/platform-deployment.md"


def test_the_body_rule_tells_the_two_doors_apart_on_a_malformed_body():
    text = (ROOT / BODY_RULE_PAGE).read_text()
    assert BODY_RULE_OVERBROAD not in text
    assert "`-32700`" in text  # the package's own answer, which the page must name
