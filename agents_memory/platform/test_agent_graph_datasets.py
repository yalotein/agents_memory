"""P11-5: the agent's recall searches every visible dataset of the workspace.

Real QA Postgres (rolled back) holds the team and its ``scope_datasets`` rows; only the
RAGFlow search is recorded instead of sent.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import _repo_test_support as _support
import pytest
import sqlalchemy as sa
from _repo_test_support import _seed_team, owner_seed, requires_db

from agents_memory.memory import scope_datasets as sd
from agents_memory.memory.repo import MemoryRepo
from agents_memory.platform.agent_graph import run_graph_step

pytestmark = requires_db


@pytest.fixture
def conn():
    # The owner opens the rolled-back transaction so seeds can bypass RLS; the code under test runs as am_app.
    engine = sa.create_engine(
        _support._OWNER_URL, connect_args={"options": "-csearch_path=agents_memory"}
    )
    connection = engine.connect()
    trans = connection.begin()
    try:
        connection.execute(sa.text("SET LOCAL ROLE am_app"))
        yield connection
    finally:
        trans.rollback()
        connection.close()
        engine.dispose()


@pytest.fixture
def principal(conn):
    team = _seed_team(conn, {"u-agent-ds": "owner"})
    owner_seed(sd.bind_dataset)(conn, team, "ds-def")
    owner_seed(sd.insert_workspace_dataset)(
        conn,
        workspace_id=team,
        key=uuid.uuid4().hex[:12],
        dataset_id="ds-n",
        name="Named",
        created_by="u-agent-ds",
    )
    return SimpleNamespace(tenant_id=team, user_id="u-agent-ds")


@pytest.fixture
def recording_repo(conn):
    repo = MemoryRepo.bound(conn)
    repo.search_calls = []

    def search_corpus(tenant, question, *, top_k=5, dataset_ids=None, document_ids=None, user=None):
        repo.search_calls.append({"tenant": tenant, "dataset_ids": dataset_ids, "user": user})
        return {
            "degraded": False,
            "results": [
                {
                    "source_ref": "o2.txt",
                    "document_id": "d1",
                    "dataset_id": "ds-n",
                    "content": "named",
                    "score": 0.9,
                }
            ],
        }

    repo.search_corpus = search_corpus
    return repo


def test_agent_recall_searches_visible_set(recording_repo, principal):
    out = run_graph_step(
        principal, "t-ds", "question", recording_repo, reply=lambda m, mem, corpus: "answer [C1]"
    )
    assert recording_repo.search_calls[0]["dataset_ids"] == ["ds-def", "ds-n"]
    assert (
        recording_repo.search_calls[0]["user"] == "u-agent-ds"
    )  # a team's rows need the member's RLS context
    assert out["citations"][0]["dataset_id"] == "ds-n"
