import base64
import sys
from pathlib import Path

from Cryptodome.Cipher import PKCS1_v1_5
from Cryptodome.PublicKey import RSA

CLIENT_DIR = Path(__file__).resolve().parents[3] / "admin" / "client"
sys.path.insert(0, str(CLIENT_DIR))

from http_client import HttpClient  # noqa: E402
import user as cli_user  # noqa: E402


class _KeyResponse:
    status_code = 200

    def __init__(self, public_key: str):
        self.public_key = public_key

    def json(self):
        return {"code": 0, "data": {"public_key": self.public_key}}


def _assert_round_trip(monkeypatch, *, server_type: str, client_port: int, key_port: int):
    private_key = RSA.generate(2048)
    calls = []

    def request(client, method, path, **kwargs):
        calls.append((client.host, client.port, method, path, kwargs.get("auth_kind")))
        return _KeyResponse(private_key.publickey().export_key().decode("ascii"))

    monkeypatch.setattr(HttpClient, "request", request)
    client = HttpClient(host="qa.example.test", port=client_port, api_version="v1")
    encrypted = cli_user.encrypt_password("synthetic-password", client, server_type)
    plaintext = PKCS1_v1_5.new(private_key).decrypt(base64.b64decode(encrypted), None)

    assert base64.b64decode(plaintext) == b"synthetic-password"
    assert calls == [("qa.example.test", key_port, "GET", "/auth/public-key", None)]


def test_admin_cli_uses_paired_ragflow_api_public_key(monkeypatch):
    _assert_round_trip(monkeypatch, server_type="admin", client_port=19381, key_port=19380)


def test_user_cli_uses_its_ragflow_api_public_key(monkeypatch):
    _assert_round_trip(monkeypatch, server_type="user", client_port=19380, key_port=19380)
