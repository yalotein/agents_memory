"""Live: RagflowAdmin on the provisioner superuser against the loopback admin server (P10-3).

Needs ``AGENTS_MEMORY_ALLOW_MUTATING_RAGFLOW_TESTS=1``, a loopback
``AGENTS_MEMORY_TEST_RAGFLOW_BASE_URL`` (default ``RAGFLOW_BASE_URL``), ``RAGFLOW_ADMIN_URL``
(default ``http://127.0.0.1:9381``) and ``RAGFLOW_PROVISIONER_EMAIL``/``RAGFLOW_PROVISIONER_PASSWORD``.
The session test also signs in as the bootstrap admin (``DEFAULT_SUPERUSER_EMAIL``, default
``admin@ragflow.io``) with ``ADMIN_DEFAULT_PASSWORD`` or ``ragflow/logs/admin_bootstrap_password.txt``.
HTTP only; it never imports RAGFlow settings, so it does not need ``disposable_ragflow_qa_target``.
"""

from __future__ import annotations

import os
import secrets
import uuid
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlparse

import httpx
import pytest

from agents_memory.memory.ragflow_admin import RagflowAdmin, RagflowAdminError, encrypt_password

pytestmark = [pytest.mark.e2e, pytest.mark.ragflow]
BOOTSTRAP_FILE = Path(__file__).resolve().parents[2] / "ragflow/logs/admin_bootstrap_password.txt"


@pytest.fixture
def live_admin(monkeypatch):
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
    monkeypatch.setenv("RAGFLOW_BASE_URL", base)
    monkeypatch.setenv("RAGFLOW_ADMIN_URL", admin_url)
    admin = RagflowAdmin.from_env()
    if admin is None:
        pytest.skip("requires RAGFLOW_PROVISIONER_EMAIL and RAGFLOW_PROVISIONER_PASSWORD")
    with httpx.Client(base_url=f"{base}/api/v1", timeout=30) as api:
        yield SimpleNamespace(
            admin=admin,
            api=api,
            admin_url=admin_url,
            email=f"am-adm-{uuid.uuid4().hex[:8]}@agents-memory.invalid",
        )


def test_provision_mint_and_delete(live_admin):
    t, admin = live_admin, live_admin.admin
    try:
        user_id = admin.ensure_user(t.email, secrets.token_urlsafe(24))
        assert (
            user_id and admin.ensure_user(t.email, secrets.token_urlsafe(24)) == user_id
        )  # 409 path
        token = admin.mint_key(t.email)
        assert token in admin.list_keys(t.email)
        bearer = {"Authorization": f"Bearer {token}"}
        assert t.api.get("/datasets", headers=bearer).json()["code"] == 0
        admin.delete_key(t.email, token)
        assert token not in admin.list_keys(t.email)
        revoked = t.api.get("/datasets", headers=bearer)
        assert 401 in (revoked.status_code, revoked.json().get("code"))
        admin.delete_user(t.email)
        with pytest.raises(RagflowAdminError) as err:
            admin.user_id(t.email)
        assert err.value.status == 404
    finally:
        try:
            admin.delete_user(t.email)
        except RagflowAdminError:
            pass  # already deleted


def test_operator_admin_session_survives(live_admin):
    t = live_admin
    password = os.environ.get("ADMIN_DEFAULT_PASSWORD") or (
        BOOTSTRAP_FILE.read_text().strip() if BOOTSTRAP_FILE.exists() else ""
    )
    if not password:
        pytest.skip("requires ADMIN_DEFAULT_PASSWORD or ragflow/logs/admin_bootstrap_password.txt")
    pem = t.api.get("/auth/public-key").json()["data"]["public_key"]
    with httpx.Client(base_url=f"{t.admin_url}/api/v1/admin", timeout=30) as ui:
        login = ui.post(
            "/login",
            json={
                "email": os.environ.get("DEFAULT_SUPERUSER_EMAIL") or "admin@ragflow.io",
                "password": encrypt_password(pem, password),
            },
        )
        assert login.json()["code"] == 0
        ui.headers["Authorization"] = login.headers["Authorization"]
        provisioner = os.environ["RAGFLOW_PROVISIONER_EMAIL"]
        for _ in range(3):  # each fresh client logs the provisioner in once
            assert RagflowAdmin.from_env().user_id(provisioner)
        resp = ui.get("/users")
        assert resp.status_code == 200 and resp.json()["code"] == 0
