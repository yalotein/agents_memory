"""P10-8/P10-12: the `tenant` rows against the vendored RAGFlow route inventory and the route audit."""

from pathlib import Path

from test_gateway_policy import inventory

from agents_memory.platform.gateway import policy

ROOT = Path(__file__).resolve().parents[1]

# Reviewed by hand: the families reopened in P10-8 (Agents, Memories, Messages, Files); every allowed
# row is forwarded with the workspace's own token since P10-12.
EXPECTED_TENANT = {
    tuple(line.split(" ", 1))
    for line in """
GET /agents
POST /agents
GET /agents/attachments/x1/download
GET /agents/attachments/x1/preview
POST /agents/chat/completions
GET /agents/download
GET /agents/prompts
POST /agents/rerun
GET /agents/tags
GET /agents/templates
DELETE /agents/x1
GET /agents/x1
PUT /agents/x1
POST /agents/x1/completions
POST /agents/x1/components/x1/debug
GET /agents/x1/components/x1/input-form
GET /agents/x1/logs/x1
POST /agents/x1/reset
DELETE /agents/x1/sessions
GET /agents/x1/sessions
POST /agents/x1/sessions
DELETE /agents/x1/sessions/x1
GET /agents/x1/sessions/x1
PUT /agents/x1/tags
POST /agents/x1/upload
GET /agents/x1/versions
GET /agents/x1/versions/x1
GET /memories
POST /memories
DELETE /memories/x1
GET /memories/x1
PUT /memories/x1
GET /memories/x1/config
GET /messages
POST /messages
GET /messages/search
DELETE /messages/x1:x1
PUT /messages/x1:x1
GET /messages/x1:x1/content
DELETE /files
GET /files
POST /files
POST /files/link-to-datasets
POST /files/move
GET /files/x1
GET /files/x1/ancestors
GET /files/x1/parent
GET /workspace-files/x1/versions
""".strip().splitlines()
}


def test_every_vendored_route_classified():
    pairs = inventory()
    rules = {pair: policy.classify(*pair) for pair in pairs}
    assert all(rule in policy.RULES or rule is policy.DENY_RULE for rule in rules.values())
    assert EXPECTED_TENANT <= {pair for pair, rule in rules.items() if rule.scope == "tenant"}
    # Webhooks (anonymous triggers) and the DB-connection probe (server-side connect) stay denied.
    for method, path in pairs:
        if "/webhook" in path or path == "/agents/test_db_connection":
            assert rules[(method, path)].scope == "deny", (method, path)


def test_tenant_rows_have_audit_evidence():
    audit = (ROOT / "docs/architecture/ragflow-workspace-route-audit.md").read_text()
    native = audit.split("## Native mode", 1)[1]
    for rule in policy.RULES:
        if rule.scope == "tenant":
            assert f"`{rule.path_regex.pattern}`" in native, rule.path_regex.pattern


def test_denied_families_denied():
    for method, path in policy.DENIED_FAMILIES:
        assert policy.classify(method, policy.api_path_for(path)).scope == "deny", (method, path)
    for method, path in EXPECTED_TENANT:
        assert policy.classify(method, path).scope == "tenant", (method, path)


def test_decoded_query_fragment_semicolon_and_control_characters_denied():
    for path in (
        "/agents/a1/webhook?",
        "/agents/a1/webhook#",
        "/agents/..;/system/tokens",
        "/agents/a 1",
        "/agents/a\t1",
        "/agents/a\x7f1",
    ):
        assert policy.classify("GET", path).scope == "deny", path
