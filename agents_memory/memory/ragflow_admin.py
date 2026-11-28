"""RAGFlow admin client on the dedicated provisioner superuser (owner decision 12).

Talks to the vendored admin server (``/api/v1/admin``, loopback ``:9381``) to create the
per-workspace RAGFlow users, mint and delete their API keys, and retire them. It never
falls back to the bootstrap admin: without ``RAGFLOW_PROVISIONER_EMAIL`` and
``RAGFLOW_PROVISIONER_PASSWORD`` :meth:`RagflowAdmin.from_env` returns None.

Every admin login rotates the provisioner's own ``access_token``, so the login JWT is
cached per instance and a 401 triggers exactly one re-login. Error messages carry the
method, the status and a path with any key redacted; passwords, tokens and the ``beta``
value are never logged.
"""

from __future__ import annotations

import base64
import os

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import padding

DEFAULT_ADMIN_URL = "http://127.0.0.1:9381"
DEFAULT_API_URL = "http://127.0.0.1:9380"


class RagflowAdminError(RuntimeError):
    """An admin call failed; ``status`` is the HTTP (or RAGFlow body) status, 0 for transport."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def encrypt_password(public_key_pem: str, password: str) -> str:
    """``base64(RSA_PKCS1v15(base64(password)))``, the payload RAGFlow's ``decrypt`` expects."""
    key = serialization.load_pem_public_key(public_key_pem.encode())
    return base64.b64encode(
        key.encrypt(base64.b64encode(password.encode()), padding.PKCS1v15())
    ).decode()


def _status(resp: httpx.Response) -> int:
    """0 on success; else RAGFlow's body code when it is an HTTP status (its errors are
    HTTP 400 with ``code`` 404/409/...), otherwise the HTTP status."""
    try:
        code = resp.json().get("code")
    except ValueError:
        code = None
    if code == 0 and resp.is_success:
        return 0
    if isinstance(code, int) and 100 <= code < 600:
        return code
    return resp.status_code if not resp.is_success else 500


class RagflowAdmin:
    def __init__(
        self,
        admin_url: str,
        api_url: str,
        email: str,
        password: str,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._admin = admin_url.rstrip("/") + "/api/v1/admin"
        self._api = api_url.rstrip("/") + "/api/v1"
        self._email, self._password = email, password
        self._http = httpx.Client(timeout=15, transport=transport)
        self._pem: str | None = None
        self._jwt: str | None = None

    @classmethod
    def from_env(cls) -> RagflowAdmin | None:
        email = os.environ.get("RAGFLOW_PROVISIONER_EMAIL", "").strip()
        password = os.environ.get("RAGFLOW_PROVISIONER_PASSWORD", "")
        if not (email and password):
            return None
        return cls(
            os.environ.get("RAGFLOW_ADMIN_URL") or DEFAULT_ADMIN_URL,
            os.environ.get("RAGFLOW_BASE_URL") or DEFAULT_API_URL,
            email,
            password,
        )

    def _send(self, method: str, url: str, shown: str, **kw) -> httpx.Response:
        try:
            return self._http.request(method, url, **kw)
        except httpx.HTTPError as exc:
            raise RagflowAdminError(
                0, f"RAGFlow admin {method} {shown}: {type(exc).__name__}"
            ) from None

    def _encrypt(self, password: str) -> str:
        if self._pem is None:
            resp = self._send("GET", f"{self._api}/auth/public-key", "/auth/public-key")
            if status := _status(resp):
                raise RagflowAdminError(status, f"RAGFlow GET /auth/public-key: {status}")
            self._pem = resp.json()["data"]["public_key"]
        return encrypt_password(self._pem, password)

    def _login(self) -> None:
        body = {"email": self._email, "password": self._encrypt(self._password)}
        resp = self._send("POST", f"{self._admin}/login", "/login", json=body)
        if status := _status(resp):
            raise RagflowAdminError(status, f"RAGFlow admin POST /login: {status}")
        self._jwt = resp.headers["Authorization"]

    def _request(self, method: str, path: str, *, shown: str | None = None, **kw):
        shown = shown or path
        for attempt in (0, 1):
            if self._jwt is None:
                self._login()
            resp = self._send(
                method, self._admin + path, shown, headers={"Authorization": self._jwt}, **kw
            )
            status = _status(resp)
            if status == 401 and attempt == 0:
                self._jwt = None
                continue
            if status:
                raise RagflowAdminError(status, f"RAGFlow admin {method} {shown}: {status}")
            return resp.json().get("data")

    def user_id(self, email: str) -> str:
        users = self._request("GET", f"/users/{email}") or []
        if not users:
            raise RagflowAdminError(404, f"RAGFlow admin GET /users/{email}: 404")
        return users[0]["id"]

    def ensure_user(self, email: str, password: str) -> str:
        body = {"username": email, "password": self._encrypt(password), "role": "user"}
        try:
            return self._request("POST", "/users", json=body)["id"]
        except RagflowAdminError as exc:
            if exc.status != 409:
                raise
        return self.user_id(email)

    def list_keys(self, email: str) -> list[str]:
        return [k["token"] for k in self._request("GET", f"/users/{email}/keys") or []]

    def mint_key(self, email: str) -> str:
        return self._request("POST", f"/users/{email}/keys")["token"]  # beta is discarded

    def delete_key(self, email: str, token: str) -> None:
        self._request(
            "DELETE", f"/users/{email}/keys/{token}", shown=f"/users/{email}/keys/<token>"
        )

    def deactivate(self, email: str) -> None:
        self._request("PUT", f"/users/{email}/activate", json={"activate_status": "off"})

    def delete_user(self, email: str) -> None:
        self.deactivate(email)
        self._request("DELETE", f"/users/{email}")
