#!/usr/bin/env python3
"""Seed demo data into RAGFlow via the v0.27.2 REST API (/api/v1).

Creates a clearly-marked, nonce-scoped demo dataset, uploads the demo
documents, triggers parsing, waits until every document reports run=DONE with
real chunks, creates a chat assistant bound to the dataset, and then — unless
``--keep`` is passed — deletes the assistant and the dataset again so the run
leaves zero residue in RAGFlow.

This replaces the pre-v0.27.2 in-page fetch() version: the Flask-Login web shim
and the ``/v1/*`` page API it drove are gone (2026-09-26 sync), so seeding now
goes through the plain Bearer-token REST surface, same as the live gates under
``scripts/ci/``.

Run it (from the repo root; credentials come from the environment only):

    source scripts/secrets.sh
    export RAGFLOW_API_KEY=$(PGPASSWORD="$RAGFLOW_PG_PASSWORD" psql \\
      -h "$RAGFLOW_PG_HOST" -p "$RAGFLOW_PG_PORT" -U "$RAGFLOW_PG_USER" \\
      -d "$RAGFLOW_PG_DATABASE" -tA \\
      -c "SELECT token FROM api_token ORDER BY create_time DESC LIMIT 1")
    .venv/bin/python scripts/seed_demo_data.py            # seed, verify, clean up
    .venv/bin/python scripts/seed_demo_data.py --keep     # leave dataset + assistant

Environment:
    RAGFLOW_API_KEY   — required (see the psql recipe above, documented in
                        docs/usage/ragflow-live-tests.md).
    RAGFLOW_BASE_URL  — default http://127.0.0.1:9380.

Exit status: 0 on success (prints a ``SEED_OK`` evidence line), 1 on any
failure (prints ``SEED_FAIL`` with the reason; the cleanup sweep still runs).
"""

from __future__ import annotations

import argparse
import os
import sys
import time
import uuid

import httpx

DOCS = {
    "what_is_agents_memory.md": """# What is agents_memory?

agents_memory is a self-hosted RAG and agent-memory platform. It wraps a vendored
RAGFlow engine with a stateful orchestrator that owns memory: checkpoints, long-term
facts, and a full audit trail, persisted in Postgres.

## Why memory matters
A plain RAG engine reads and forgets. agents_memory records every investigation:
findings, ruled-out directions, and the provenance behind each conclusion, so an
analyst can close a session and pick the thread up weeks later.

## Core primitives
- start_investigation: open a scoped investigation (tenant, user, investigation_id)
- record_finding / record_ruled_out: capture what you learned and what you excluded
- record_claim_provenance: attach a citation chain to any conclusion
- recall_investigation: return a compression (what matters now / decided / open / why)
""",
    "retrieval_guide.md": """# Retrieval guide

## Chunk templates
agents_memory ships 15 parser templates: General, Q&A, Resume, Manual, Table,
Paper, Book, Laws, Presentation, Picture, One, Audio, Email, Tag and Knowledge Graph.
Pick the template that matches the document layout; quality in, quality out.

## Testing retrieval
Use the Retrieval Testing page after parsing. Tune similarity threshold, keyword
weight and top-N, then compare the returned chunks side by side.

## Citations
Every chat answer carries citation blocks. Click one to jump to the source chunk
in the original document.
""",
    "faq.md": """# FAQ

**How do I invite teammates?** Open Profile > Team and send an invitation.

**Which models are supported?** Any OpenAI-compatible endpoint plus the built-in
factory list: chat, embedding, rerank, speech2text and TTS models are managed under
Profile > Model.

**Where does my data live?** Entirely on your own infrastructure: documents in
MinIO, vectors in Infinity (or Elasticsearch), memory and audit in your Postgres.

**Can I embed the chat on my site?** Yes — every assistant has an Embed page with
iframe and widget snippets.
""",
}

PARSE_DEADLINE_S = 240.0
PARSE_POLL_S = 3.0


class SeedError(RuntimeError):
    """Any step of the demo seed failed."""


class DemoSeed:
    """Small stateful runner: every step records what it created for cleanup."""

    def __init__(self, base_url: str, api_key: str) -> None:
        self._client = httpx.Client(
            base_url=f"{base_url}/api/v1",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=30.0,
        )
        self.dataset_id: str | None = None
        self.dataset_name: str = ""
        self.chat_id: str | None = None

    def _check(self, resp: httpx.Response, what: str) -> dict:
        try:
            body = resp.json()
        except ValueError as exc:
            raise SeedError(f"{what}: HTTP {resp.status_code}, not JSON") from exc
        if resp.status_code >= 400 or body.get("code") != 0:
            raise SeedError(f"{what}: HTTP {resp.status_code} {str(body)[:300]}")
        return body

    def create_dataset(self, name: str) -> str:
        resp = self._client.post(
            "/datasets",
            json={"name": name, "permission": "me"},  # embedding model: tenant default
        )
        body = self._check(resp, "create dataset")
        self.dataset_id = body["data"]["id"]
        self.dataset_name = name
        return self.dataset_id

    def upload_documents(self) -> list[str]:
        assert self.dataset_id is not None
        ids: list[str] = []
        for filename, content in DOCS.items():
            resp = self._client.post(
                f"/datasets/{self.dataset_id}/documents",
                files={"file": (filename, content.encode("utf-8"), "text/markdown")},
            )
            body = self._check(resp, f"upload {filename}")
            docs = body.get("data") or []
            if not docs:
                raise SeedError(f"upload {filename}: empty response data")
            ids.append(docs[0]["id"])
            print(f"uploaded {filename} -> {docs[0]['id']}")
        return ids

    def parse_and_wait(self, document_ids: list[str]) -> list[dict]:
        assert self.dataset_id is not None
        resp = self._client.post(
            f"/datasets/{self.dataset_id}/documents/parse",
            json={"document_ids": document_ids},
        )
        body = self._check(resp, "parse trigger")
        if (body.get("data") or {}).get("success_count", 0) < 1:
            raise SeedError(f"parse trigger: no document accepted ({str(body)[:200]})")
        print(f"parse triggered for {len(document_ids)} documents")

        deadline = time.monotonic() + PARSE_DEADLINE_S
        while True:
            states = self._document_states()
            terminal = all(d["run"] in ("DONE", "FAIL", "CANCEL") for d in states)
            if terminal or time.monotonic() >= deadline:
                return states
            time.sleep(PARSE_POLL_S)

    def _document_states(self) -> list[dict]:
        assert self.dataset_id is not None
        resp = self._client.get(
            f"/datasets/{self.dataset_id}/documents",
            params={"page": 1, "page_size": 30},
        )
        body = self._check(resp, "list documents")
        docs = (body.get("data") or {}).get("docs") or []
        return [
            {
                "name": d.get("name", ""),
                "run": d.get("run", "UNSTART"),
                "chunk_count": int(d.get("chunk_count") or 0),
            }
            for d in docs
        ]

    def create_assistant(self, name: str) -> str:
        assert self.dataset_id is not None
        resp = self._client.post(
            "/chats",
            json={
                "name": name,
                "dataset_ids": [self.dataset_id],
                "top_n": 6,
                "similarity_threshold": 0.2,
                "vector_similarity_weight": 0.3,
                "prompt_config": {
                    "system": (
                        "You are a helpful assistant. Answer based on the knowledge "
                        "base and cite sources."
                    ),
                    "quote": True,
                },
            },
        )
        body = self._check(resp, "create chat assistant")
        self.chat_id = body["data"]["id"]
        return self.chat_id

    def cleanup(self) -> None:
        """Delete the assistant and dataset this run created; verify the dataset is gone."""
        if self.chat_id:
            try:
                self._client.request("DELETE", "/chats", json={"ids": [self.chat_id]})
                print(f"deleted chat assistant {self.chat_id}")
            except Exception as exc:  # cleanup reports, never masks the seed result
                print(f"WARN chat assistant cleanup failed: {exc}")
            self.chat_id = None
        if self.dataset_id:
            ds_id = self.dataset_id
            try:
                resp = self._client.request("DELETE", "/datasets", json={"ids": [ds_id]})
                if resp.status_code >= 400:
                    raise SeedError(f"HTTP {resp.status_code}")
                check = self._client.get("/datasets", params={"name": self.dataset_name})
                leftover = (check.json().get("data") or []) if check.status_code == 200 else [ds_id]
                if leftover:
                    raise SeedError(f"dataset {ds_id} still listed after delete")
                print(f"deleted demo dataset {ds_id}")
            except Exception as exc:  # cleanup reports, never masks the seed result
                print(f"WARN dataset cleanup failed: {exc}")
            self.dataset_id = None

    def close(self) -> None:
        self._client.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--keep",
        action="store_true",
        help="leave the demo dataset and chat assistant in RAGFlow (no cleanup)",
    )
    args = parser.parse_args()

    api_key = os.environ.get("RAGFLOW_API_KEY", "")
    if not api_key:
        print(
            "SEED_FAIL: RAGFLOW_API_KEY is not set — source scripts/secrets.sh and "
            "export it per the recipe in the module docstring"
        )
        return 1
    base_url = os.environ.get("RAGFLOW_BASE_URL", "http://127.0.0.1:9380").rstrip("/")

    nonce = uuid.uuid4().hex[:8]
    dataset_name = f"demo-seed-{nonce}"
    assistant_name = f"demo-assistant-{nonce}"
    print(f"seed run nonce={nonce} base={base_url}")

    seed = DemoSeed(base_url, api_key)
    try:
        ds_id = seed.create_dataset(dataset_name)
        print(f"dataset created: {ds_id} ({dataset_name})")

        doc_ids = seed.upload_documents()
        states = seed.parse_and_wait(doc_ids)
        for state in states:
            print(f"parse state: {state['name']} run={state['run']} chunks={state['chunk_count']}")
        failed = [s for s in states if s["run"] != "DONE" or s["chunk_count"] < 1]
        if failed:
            raise SeedError(f"documents not DONE with chunks: {failed}")
        if sorted(s["name"] for s in states) != sorted(DOCS):
            raise SeedError(f"unexpected document set: {sorted(s['name'] for s in states)}")

        chat_id = seed.create_assistant(assistant_name)
        print(f"chat assistant created: {chat_id} ({assistant_name})")

        print(
            f"SEED_OK nonce={nonce} dataset={ds_id} documents={len(states)} "
            f"chunks={sum(s['chunk_count'] for s in states)} chat={chat_id} "
            f"cleanup={'skipped (--keep)' if args.keep else 'pending'}"
        )
    except SeedError as exc:
        print(f"SEED_FAIL: {exc}")
        return 1
    finally:
        if not args.keep:
            seed.cleanup()
        seed.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
