"""Route-policy table: classification, canonical-path denial, vendored inventory."""

import re
from pathlib import Path

import pytest

from agents_memory.platform.gateway import policy

APPS = Path(__file__).resolve().parents[1] / "ragflow/api/apps"
DECORATOR = re.compile(
    r'@(manager|legacy_v1_manager)\.route\(\s*"([^"]+)"\s*,\s*methods=\[([^\]]*)\]'
)

# Reviewed by hand against the RULES table in phase-0-isolation.md (P0-2).
EXPECTED_ALLOWED = {
    tuple(line.split(" ", 1))
    for line in """
POST /auth/logout
POST /chat/audio/speech
POST /chat/audio/transcription
POST /chat/completions
POST /chat/mindmap
POST /chat/recommendation
GET /chats
POST /chats
DELETE /chats/x1
GET /chats/x1
PATCH /chats/x1
PUT /chats/x1
DELETE /chats/x1/sessions
GET /chats/x1/sessions
POST /chats/x1/sessions
GET /chats/x1/sessions/x1
PATCH /chats/x1/sessions/x1
PUT /chats/x1/sessions/x1
DELETE /chats/x1/sessions/x1/messages/x1
PUT /chats/x1/sessions/x1/messages/x1/feedback
GET /datasets
GET /datasets/metadata/flattened
POST /datasets/search
GET /datasets/tags/aggregation
GET /datasets/x1
PUT /datasets/x1
DELETE /datasets/x1/artifacts
GET /datasets/x1/artifacts
HEAD /datasets/x1/artifacts
GET /datasets/x1/artifacts/alteration
GET /datasets/x1/artifacts/graph
DELETE /datasets/x1/artifacts/structure
GET /datasets/x1/artifacts/structure
GET /datasets/x1/artifacts/topics
GET /datasets/x1/artifacts/x1/x1
PUT /datasets/x1/artifacts/x1/x1
DELETE /datasets/x1/chunks
POST /datasets/x1/chunks
DELETE /datasets/x1/documents
GET /datasets/x1/documents
POST /datasets/x1/documents
POST /datasets/x1/documents/batch-update-status
PATCH /datasets/x1/documents/metadatas
POST /datasets/x1/documents/parse
POST /datasets/x1/documents/stop
GET /datasets/x1/documents/x1
PATCH /datasets/x1/documents/x1
PUT /datasets/x1/documents/x1
DELETE /datasets/x1/documents/x1/chunks
GET /datasets/x1/documents/x1/chunks
PATCH /datasets/x1/documents/x1/chunks
POST /datasets/x1/documents/x1/chunks
GET /datasets/x1/documents/x1/chunks/x1
PATCH /datasets/x1/documents/x1/chunks/x1
PUT /datasets/x1/documents/x1/chunks/x1
PUT /datasets/x1/documents/x1/metadata/config
DELETE /datasets/x1/documents/x1/structure/graph
GET /datasets/x1/documents/x1/structure/graph
POST /datasets/x1/embedding/check
GET /datasets/x1/graph
DELETE /datasets/x1/index
GET /datasets/x1/index
POST /datasets/x1/index
GET /datasets/x1/ingestions
GET /datasets/x1/ingestions/summary
GET /datasets/x1/ingestions/x1
DELETE /datasets/x1/knowledge_graph
GET /datasets/x1/knowledge_graph
GET /datasets/x1/metadata/config
PUT /datasets/x1/metadata/config
GET /datasets/x1/metadata/summary
POST /datasets/x1/metadata/update
DELETE /datasets/x1/navigation
GET /datasets/x1/navigation
POST /datasets/x1/navigation
GET /datasets/x1/navigation/search
DELETE /datasets/x1/navigation/x1
GET /datasets/x1/navigation/x1/children
POST /datasets/x1/run_graphrag
POST /datasets/x1/run_raptor
POST /datasets/x1/search
DELETE /datasets/x1/skills
GET /datasets/x1/skills
HEAD /datasets/x1/skills
DELETE /datasets/x1/skills/x1
GET /datasets/x1/skills/x1
DELETE /datasets/x1/tags
GET /datasets/x1/tags
PUT /datasets/x1/tags
GET /datasets/x1/trace_graphrag
GET /datasets/x1/trace_raptor
DELETE /datasets/x1/x1
GET /documents/images/x1
POST /documents/ingest
POST /documents/upload
GET /documents/x1
GET /documents/x1/preview
GET /language
GET /models
GET /models/default
POST /openai/x1/chat/completions
POST /retrieval
GET /searches
POST /searches
DELETE /searches/x1
GET /searches/x1
PUT /searches/x1
POST /searches/x1/completion
POST /searches/x1/completions
GET /system/config
GET /system/version
GET /thumbnails
GET /users/me
PATCH /users/me
GET /users/me/models
""".strip().splitlines()
}


def inventory() -> set[tuple[str, str]]:
    """Text-parse vendored RAGFlow route decorators without importing RAGFlow.

    shortcut: f-string routes in file_commit_api.py are skipped (they are all denied anyway).
    """
    pairs = set()
    for source in [*sorted((APPS / "restful_apis").glob("*.py")), APPS / "backward_compat.py"]:
        for blueprint, path, methods in DECORATOR.findall(source.read_text()):
            path = re.sub(r"<[^>]+>", "x1", path)
            if blueprint == "legacy_v1_manager":
                path = "/v1" + path
            pairs.update((method, path) for method in re.findall(r'"(\w+)"', methods))
    return pairs


@pytest.mark.parametrize(
    "method,path,scope",
    [
        ("POST", "/retrieval", "tenant"),
        ("GET", "/datasets", "tenant"),
        ("GET", "/documents/d1", "tenant"),
        ("GET", "/files", "tenant"),
        ("GET", "/system/tokens", "deny"),
        ("POST", "/chats_openai/c1/chat/completions", "deny"),
        ("POST", "/chats/c1/completions", "deny"),
        ("GET", "/agents", "tenant"),
        ("DELETE", "/datasets/ds1", "deny"),
        ("POST", "/agents/a1/webhook", "deny"),
        ("POST", "/agents/test_db_connection", "deny"),
        ("PATCH", "/files/f1", "deny"),
        ("OPTIONS", "/datasets", "deny"),
        ("GET", "/datasets/ds1/../../system/tokens", "deny"),
        ("GET", "/datasets//x", "deny"),
        ("GET", "/datasets/ds1%2Fx", "deny"),
        ("GET", "/language", "public"),
        ("PATCH", "/users/me", "session"),
        ("POST", "/datasets/ds1/search", "tenant"),
        ("PUT", "/datasets/ds1", "dataset"),
        ("GET", "/thumbnails", "tenant"),
        ("PUT", "/chats/c1/sessions/s1", "owned_chat"),
        ("POST", "/searches/s1/completion", "owned_search"),
    ],
)
def test_classify(method, path, scope):
    assert policy.classify(method, path).scope == scope


def test_classify_denies_other_non_canonical_paths():
    for path in ("datasets", "/datasets/ds1/./x", "/datasets/ds1\\x", "/datasets/ds1\x00"):
        assert policy.classify("GET", path) is policy.DENY_RULE


def test_api_path_for_strips_only_rest_prefix():
    assert policy.api_path_for("/api/v1/datasets") == "/datasets"
    assert policy.classify("GET", policy.api_path_for("/v1/system/healthz")).scope == "deny"


def test_allowlist_matches_vendored_route_inventory():
    from test_gateway_native_inventory import EXPECTED_TENANT  # P10-8: native-only `tenant` rows

    pairs = inventory()
    assert len(pairs) == 309  # unique (method, path) pairs
    assert len(EXPECTED_ALLOWED) == 115 and len(EXPECTED_TENANT) == 48
    assert {
        (m, p) for m, p in pairs if policy.classify(m, p).scope != "deny"
    } == EXPECTED_ALLOWED | EXPECTED_TENANT
    assert all(
        r.scope == "deny" or any(m in r.methods and r.path_regex.fullmatch(p) for m, p in pairs)
        for r in policy.RULES
    )
