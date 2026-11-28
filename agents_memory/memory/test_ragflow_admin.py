"""RagflowAdmin against a recording httpx.MockTransport and a test RSA key pair (P10-3)."""

from __future__ import annotations

import base64
import json
import logging

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from agents_memory.memory.ragflow_admin import RagflowAdmin, RagflowAdminError

E = "am-" + "a" * 32 + "@agents-memory.invalid"
PUBLIC_KEY = "/api/v1/auth/public-key"
LOGIN = "/api/v1/admin/login"


class Recorder:
    """Answers the public key and logins itself; other routes pop queued (status, body) replies."""

    def __init__(self) -> None:
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.pem = (
            self.key.public_key()
            .public_bytes(
                serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
            )
            .decode()
        )
        self.calls: list[httpx.Request] = []
        self.queue: dict[tuple[str, str], list[tuple[int, dict | None]]] = {}
        self.logins = 0
        self.login_jwt = ""

    def on(self, method: str, path: str, *replies: tuple[int, dict | None]) -> None:
        self.queue.setdefault((method, path), []).extend(replies)

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        key = (request.method, request.url.path)
        if key == ("GET", PUBLIC_KEY):
            return httpx.Response(200, json={"code": 0, "data": {"public_key": self.pem}})
        if key == ("POST", LOGIN):
            self.logins += 1
            self.login_jwt = f"jwt-{self.logins}"
            return httpx.Response(
                200, json={"code": 0, "data": {}}, headers={"Authorization": self.login_jwt}
            )
        queued = self.queue.get(key)
        status, body = queued.pop(0) if queued else (200, {"code": 0, "data": None})
        return (
            httpx.Response(status, json=body)
            if body is not None
            else httpx.Response(status, text="Unauthorized")
        )

    def admin(self) -> RagflowAdmin:
        return RagflowAdmin(
            "http://admin.test",
            "http://api.test",
            "prov@agents-memory.invalid",
            "prov-pw",
            transport=httpx.MockTransport(self.handler),
        )

    def count(self, method: str, path: str) -> int:
        return sum(1 for r in self.calls if (r.method, r.url.path) == (method, path))

    def last(self, method: str, path: str) -> httpx.Request:
        return [r for r in self.calls if (r.method, r.url.path) == (method, path)][-1]

    def body(self, method: str, path: str) -> dict:
        return json.loads(self.last(method, path).content)

    def methods_paths(self) -> list[tuple[str, str]]:
        return [(r.method, r.url.path) for r in self.calls]

    def private_decrypt(self, blob: str) -> bytes:
        return self.key.decrypt(base64.b64decode(blob), padding.PKCS1v15())


@pytest.fixture
def rec() -> Recorder:
    return Recorder()


def _created(user_id: str = "rf-new") -> tuple[int, dict]:
    return 200, {"code": 0, "data": {"id": user_id, "email": E}}


def test_from_env_requires_provisioner(monkeypatch):
    monkeypatch.setenv("RAGFLOW_ADMIN_URL", "http://admin.test")
    monkeypatch.delenv("RAGFLOW_PROVISIONER_EMAIL", raising=False)
    monkeypatch.setenv("RAGFLOW_PROVISIONER_PASSWORD", "pw")
    assert RagflowAdmin.from_env() is None  # never falls back to the bootstrap admin
    monkeypatch.setenv("RAGFLOW_PROVISIONER_EMAIL", "prov@agents-memory.invalid")
    monkeypatch.setenv("RAGFLOW_PROVISIONER_PASSWORD", "")
    assert RagflowAdmin.from_env() is None
    monkeypatch.setenv("RAGFLOW_PROVISIONER_PASSWORD", "pw")
    assert isinstance(RagflowAdmin.from_env(), RagflowAdmin)


def test_login_once_encrypted_and_reused(rec):
    rec.on("POST", "/api/v1/admin/users", _created())
    a = rec.admin()
    assert a.ensure_user(E, "pw") == "rf-new"
    assert a.list_keys(E) == []  # second call reuses the JWT
    assert rec.count("GET", PUBLIC_KEY) == 1 and rec.count("POST", LOGIN) == 1
    assert rec.private_decrypt(rec.body("POST", LOGIN)["password"]) == base64.b64encode(b"prov-pw")
    assert rec.body("POST", LOGIN)["email"] == "prov@agents-memory.invalid"
    created = rec.body("POST", "/api/v1/admin/users")
    assert created["username"] == E and rec.private_decrypt(
        created["password"]
    ) == base64.b64encode(b"pw")
    assert rec.last("POST", "/api/v1/admin/users").headers["authorization"] == rec.login_jwt


def test_relogin_once_on_401(rec):
    rec.on("POST", "/api/v1/admin/users", (401, None), _created())
    assert rec.admin().ensure_user(E, "pw") == "rf-new"
    assert rec.count("POST", LOGIN) == 2 and rec.count("GET", PUBLIC_KEY) == 1
    assert rec.last("POST", "/api/v1/admin/users").headers["authorization"] == "jwt-2"

    again = Recorder()
    again.on("POST", "/api/v1/admin/users", (401, None), (401, None))
    with pytest.raises(RagflowAdminError) as err:
        again.admin().ensure_user(E, "pw")
    assert err.value.status == 401 and again.count("POST", LOGIN) == 2


def test_ensure_user_existing_returns_id(rec):
    # RAGFlow answers HTTP 400 with body code 409 for "already exists".
    rec.on(
        "POST",
        "/api/v1/admin/users",
        (400, {"code": 409, "message": f"User '{E}' already exists", "data": None}),
    )
    rec.on(
        "GET", f"/api/v1/admin/users/{E}", (200, {"code": 0, "data": [{"id": "rf-1", "email": E}]})
    )
    assert rec.admin().ensure_user(E, "pw") == "rf-1"


def test_user_id_missing_user_is_404(rec):
    rec.on("GET", f"/api/v1/admin/users/{E}", (200, {"code": 0, "data": []}))
    with pytest.raises(RagflowAdminError) as err:
        rec.admin().user_id(E)
    assert err.value.status == 404


def test_mint_key_returns_token_only(rec, caplog):
    caplog.set_level(logging.DEBUG)
    rec.on(
        "POST",
        f"/api/v1/admin/users/{E}/keys",
        (
            200,
            {
                "code": 0,
                "data": {"tenant_id": "rf-1", "token": "ragflow-tok", "beta": "beta-secret"},
            },
        ),
    )
    rec.on(
        "GET",
        f"/api/v1/admin/users/{E}/keys",
        (200, {"code": 0, "data": [{"token": "ragflow-tok", "beta": "beta-secret"}]}),
    )
    a = rec.admin()
    assert a.mint_key(E) == "ragflow-tok"
    assert a.list_keys(E) == ["ragflow-tok"]
    assert "beta-secret" not in caplog.text


def test_delete_key_error_hides_token(rec):
    rec.on(
        "DELETE",
        f"/api/v1/admin/users/{E}/keys/ragflow-tok",
        (400, {"code": 404, "message": "not found", "data": None}),
    )
    with pytest.raises(RagflowAdminError) as err:
        rec.admin().delete_key(E, "ragflow-tok")
    assert err.value.status == 404 and "ragflow-tok" not in str(err.value)


def test_delete_user_deactivates_first(rec):
    rec.admin().delete_user(E)
    assert rec.methods_paths()[-2:] == [
        ("PUT", f"/api/v1/admin/users/{E}/activate"),
        ("DELETE", f"/api/v1/admin/users/{E}"),
    ]
    assert json.loads(rec.calls[-2].content) == {"activate_status": "off"}


def test_server_error_raises_with_status(rec):
    rec.on(
        "GET",
        f"/api/v1/admin/users/{E}/keys",
        (503, {"code": 503, "message": "down", "data": None}),
    )
    with pytest.raises(RagflowAdminError) as err:
        rec.admin().list_keys(E)
    assert err.value.status == 503

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    offline = RagflowAdmin(
        "http://admin.test",
        "http://api.test",
        "p@x.test",
        "pw",
        transport=httpx.MockTransport(refuse),
    )
    with pytest.raises(RagflowAdminError) as err:
        offline.mint_key(E)
    assert err.value.status == 0
