"""Live: a token of tenant B cannot read tenant A's objects through the P10-1 vendored guards.

Registers two throwaway users (OTP-free, P8-2 helpers), lets A create a dataset with an image
document (so it has a thumbnail), a search and a Files upload, then probes every guarded path
with B's token. Teardown deactivates and deletes both users through the admin API with the
provisioner superuser, which also removes A's objects.

Needs ``AGENTS_MEMORY_ALLOW_MUTATING_RAGFLOW_TESTS=1``, a loopback
``AGENTS_MEMORY_TEST_RAGFLOW_BASE_URL`` (default ``RAGFLOW_BASE_URL``), RAGFlow's Redis
(``RAGFLOW_REDIS_*``), ``RAGFLOW_ADMIN_URL`` (default ``http://127.0.0.1:9381``) and
``RAGFLOW_PROVISIONER_EMAIL``/``RAGFLOW_PROVISIONER_PASSWORD``. The test talks HTTP only and
never imports RAGFlow settings, so it does not need the Postgres-only database isolation of
``disposable_ragflow_qa_target``.
"""

from __future__ import annotations

import os
import secrets
import struct
import uuid
import zlib
from types import SimpleNamespace
from urllib.parse import urlparse

import httpx
import pytest

from scripts.acceptance.ragflow_bootstrap import _redis, otp_verified_key, password_payload

pytestmark = [pytest.mark.e2e, pytest.mark.ragflow]


def _png() -> bytes:
    """A valid 8x8 white RGB PNG (stdlib only), so the upload gets a stored thumbnail."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    raw = b"".join(b"\x00" + b"\xff" * 24 for _ in range(8))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 8, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def _ok(resp: httpx.Response) -> dict:
    body = resp.json()
    assert body.get("code") == 0, (resp.request.url.path, body.get("code"), body.get("message"))
    return body.get("data")


def _register(api: httpx.Client, email: str, pem: str) -> dict:
    password = secrets.token_urlsafe(18)
    store, proof = _redis(os.environ), otp_verified_key(email)
    store.set(proof, "1", ex=600)
    try:
        _ok(
            api.post(
                "/users",
                json={
                    "nickname": email.split("@")[0],
                    "email": email,
                    "password": password_payload(password, pem),
                },
            )
        )
    finally:
        store.delete(proof)
    login = api.post(
        "/auth/login", json={"email": email, "password": password_payload(password, pem)}
    )
    _ok(login)
    token = _ok(
        api.post(
            "/system/tokens",
            params={"name": "am-xt"},
            headers={"Authorization": login.headers["Authorization"]},
        )
    )["token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="module")
def two_tenants():
    if os.environ.get("AGENTS_MEMORY_ALLOW_MUTATING_RAGFLOW_TESTS") != "1":
        pytest.skip("requires explicit disposable RAGFlow QA opt-in")
    base = (
        os.environ.get("AGENTS_MEMORY_TEST_RAGFLOW_BASE_URL")
        or os.environ.get("RAGFLOW_BASE_URL")
        or ""
    ).rstrip("/")
    admin_url = (os.environ.get("RAGFLOW_ADMIN_URL") or "http://127.0.0.1:9381").rstrip("/")
    if not base:
        pytest.skip("requires AGENTS_MEMORY_TEST_RAGFLOW_BASE_URL")
    if {urlparse(base).hostname, urlparse(admin_url).hostname} - {"localhost", "127.0.0.1"}:
        pytest.fail("mutating RAGFlow tests require a loopback QA API and admin server")
    prov_email, prov_password = (
        os.environ.get("RAGFLOW_PROVISIONER_EMAIL"),
        os.environ.get("RAGFLOW_PROVISIONER_PASSWORD"),
    )
    if not (prov_email and prov_password):
        pytest.skip(
            "requires RAGFLOW_PROVISIONER_EMAIL and RAGFLOW_PROVISIONER_PASSWORD for teardown"
        )

    nonce = uuid.uuid4().hex[:8]
    emails = {tag: f"am-xt-{tag}-{nonce}@agents-memory.invalid" for tag in ("a", "b")}
    with (
        httpx.Client(base_url=f"{base}/api/v1", timeout=60) as api,
        httpx.Client(base_url=f"{admin_url}/api/v1/admin", timeout=30) as admin,
    ):
        pem = _ok(api.get("/auth/public-key"))["public_key"]
        # Log in first, so a missing provisioner fails before any user exists.
        login = admin.post(
            "/login", json={"email": prov_email, "password": password_payload(prov_password, pem)}
        )
        _ok(login)
        admin.headers["Authorization"] = login.headers["Authorization"]
        try:
            a = _register(api, emails["a"], pem)
            b = _register(api, emails["b"], pem)
            kb = _ok(api.post("/datasets", json={"name": f"am-xt-{nonce}"}, headers=a))["id"]
            doc = _ok(
                api.post(
                    f"/datasets/{kb}/documents",
                    headers=a,
                    files={"file": ("am-xt.png", _png(), "image/png")},
                )
            )[0]["id"]
            search = _ok(api.post("/searches", json={"name": f"am-xt-{nonce}"}, headers=a))[
                "search_id"
            ]
            upload = _ok(
                api.post("/files", headers=a, files={"file": ("am-xt.txt", b"am-xt", "text/plain")})
            )[0]
            yield SimpleNamespace(
                api=api,
                a=a,
                b=b,
                kb=kb,
                doc=doc,
                search=search,
                folder=upload["parent_id"],
                location=upload["location"],
            )
        finally:
            for email in emails.values():
                admin.put(f"/users/{email}/activate", json={"activate_status": "off"})
                admin.delete(f"/users/{email}")


def test_agent_retrieval_foreign_kb(two_tenants):
    t = two_tenants
    dsl = {
        "components": {
            "begin": {
                "obj": {"component_name": "Begin", "params": {}},
                "downstream": ["Retrieval:0"],
                "upstream": [],
            },
            "Retrieval:0": {
                "obj": {"component_name": "Retrieval", "params": {"dataset_ids": [t.kb]}},
                "downstream": [],
                "upstream": ["begin"],
            },
        },
        "history": [],
        "path": [],
        "retrieval": [],
        "globals": {
            "sys.query": "",
            "sys.user_id": "",
            "sys.conversation_turns": 0,
            "sys.files": [],
        },
    }
    agent = _ok(
        t.api.post(
            "/agents", json={"title": f"am-xt-{uuid.uuid4().hex[:6]}", "dsl": dsl}, headers=t.b
        )
    )["id"]
    out = _ok(
        t.api.post(
            f"/agents/{agent}/components/Retrieval:0/debug",
            json={"params": {"query": {"value": "hello"}}},
            headers=t.b,
        )
    )
    assert out.get("_ERROR") == "No dataset is selected."


def test_images_foreign_dataset(two_tenants):
    t = two_tenants
    thumb = _ok(t.api.get("/thumbnails", params={"doc_ids": t.doc}, headers=t.a))[t.doc]
    assert thumb.startswith(f"/api/v1/documents/images/{t.kb}-")  # A's own thumbnail exists
    image_id = thumb.rsplit("/", 1)[1]
    own = t.api.get(f"/documents/images/{image_id}", headers=t.a)
    assert own.headers["content-type"].startswith("image/")
    assert (
        t.api.get(f"/documents/images/{image_id}", headers=t.b).json()["message"]
        == "Image not found."
    )


def test_images_files_bucket(two_tenants):
    t = two_tenants
    resp = t.api.get(f"/documents/images/{t.folder}-{t.location}", headers=t.b)
    assert resp.json()["message"] == "Image not found."


def test_thumbnails_foreign_doc(two_tenants):
    t = two_tenants
    assert _ok(t.api.get("/thumbnails", params={"doc_ids": t.doc}, headers=t.b)) == {}


def test_mindmap_foreign_kb_and_search(two_tenants):
    t = two_tenants
    by_kb = t.api.post(
        "/chat/mindmap", json={"question": "q", "kb_ids": [t.kb]}, headers=t.b
    ).json()
    by_search = t.api.post(
        "/chat/mindmap", json={"question": "q", "kb_ids": [], "search_id": t.search}, headers=t.b
    ).json()
    assert by_kb["code"] != 0 and by_search["code"] != 0
    assert (
        by_kb["message"] == by_search["message"] == "No authorization."
    )  # the guard, not a model error


def test_recommendation_foreign_search(two_tenants):
    t = two_tenants
    body = t.api.post(
        "/chat/recommendation", json={"question": "q", "search_id": t.search}, headers=t.b
    ).json()
    assert body["code"] != 0 and body["message"] == "No authorization."
