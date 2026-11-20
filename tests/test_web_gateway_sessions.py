"""Gateway sessions in Postgres: restart survival, fail-closed without a store, bounded caches."""

from extensions.custom_services.langchain_agent.gateway.datasets import (
    DOCUMENT_CACHE_LIMIT,
    dataset_document_ids,
)
from extensions.memory._repo_test_support import requires_db


@requires_db
def test_session_survives_gateway_restart(make_gateway):
    with make_gateway() as g1:
        cookie = g1.enter("team_a").cookies["am_workspace_session"]
    with make_gateway() as g2:
        g2.client.cookies.set("am_workspace_session", cookie)
        assert g2.client.get("/workbench/session").status_code == 200


def test_without_a_dsn_session_routes_fail_closed(gateway_without_store):
    r = gateway_without_store.get("/workbench/session")
    assert r.status_code == 503 and r.json()["error"]["code"] == "STORE_UNAVAILABLE"
    gateway_without_store.cookies.set("am_workspace_session", "x" * 43)
    r = gateway_without_store.get("/api/v1/datasets/ds-a/documents")
    assert r.status_code == 503 and r.json()["error"]["code"] == "STORE_UNAVAILABLE"
    assert gateway_without_store.delete("/workbench/session").status_code == 503


@requires_db
def test_document_cache_is_bounded(entered):  # 300 distinct dataset ids
    for i in range(300):
        entered.run(dataset_document_ids(entered.state, f"ds-{i}"))
    assert len(entered.state.dataset_document_cache) <= DOCUMENT_CACHE_LIMIT == 256
