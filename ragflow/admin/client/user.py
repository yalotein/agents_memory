#
#  Copyright 2025 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
#  Unless required by applicable law or agreed to in writing, software
#  distributed under the License is distributed on an "AS IS" BASIS,
#  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#  See the License for the specific language governing permissions and
#  limitations under the License.
#

from http_client import HttpClient


class AuthException(Exception):
    def __init__(self, message, code=401):
        super().__init__(message)
        self.code = code
        self.message = message


def encrypt_password(password_plain: str, client: HttpClient, server_type: str) -> str:
    try:
        import base64
        from Cryptodome.PublicKey import RSA
        from Cryptodome.Cipher import PKCS1_v1_5 as Cipher_pkcs1_v1_5
        if server_type not in {"admin", "user"}:
            raise AuthException("Password encryption unavailable; unknown server type.")

        # The admin API and RAGFlow API use adjacent ports by default. The
        # deployment public key is served by the RAGFlow API in either mode.
        public_key_port = client.port - 1 if server_type == "admin" else client.port
        key_client = HttpClient(
            host=client.host,
            port=public_key_port,
            api_version=client.api_version,
            connect_timeout=client.connect_timeout,
            read_timeout=client.read_timeout,
            verify_ssl=client.verify_ssl,
        )
        response = key_client.request("GET", "/auth/public-key", use_api_base=True, auth_kind=None)
        if response.status_code != 200:
            raise AuthException("Password encryption unavailable; could not load server public key.")
        body = response.json()
        public_key = (body.get("data") or {}).get("public_key")
        if body.get("code") != 0 or not public_key:
            raise AuthException("Password encryption unavailable; server public key was not returned.")

        rsa_key = RSA.importKey(public_key)
        cipher = Cipher_pkcs1_v1_5.new(rsa_key)
        password_base64 = base64.b64encode(password_plain.encode("utf-8"))
        encrypted_password = cipher.encrypt(password_base64)
        return base64.b64encode(encrypted_password).decode("utf-8")
    except Exception as exc:
        if isinstance(exc, AuthException):
            raise
        raise AuthException("Password encryption unavailable; could not load the deployment public key.") from exc


def register_user(client: HttpClient, email: str, nickname: str, password: str) -> None:
    password_enc = encrypt_password(password, client, "user")
    payload = {"email": email, "nickname": nickname, "password": password_enc}
    res = client.request_json("POST", "/users", use_api_base=True, auth_kind=None, json_body=payload)
    if res.get("code") == 0:
        return
    msg = res.get("message", "")
    if "has already registered" in msg:
        return
    raise AuthException(f"Register failed: {msg}")


def login_user(client: HttpClient, server_type: str, email: str, password: str) -> str:
    password_enc = encrypt_password(password, client, server_type)
    payload = {"email": email, "password": password_enc}
    if server_type == "admin":
        response = client.request("POST", "/admin/login", use_api_base=True, auth_kind=None, json_body=payload)
    else:
        response = client.request("POST", "/auth/login", use_api_base=True, auth_kind=None, json_body=payload)
    try:
        res = response.json()
    except Exception as exc:
        raise AuthException(f"Login failed: invalid JSON response ({exc})") from exc
    if res.get("code") != 0:
        raise AuthException(f"Login failed: {res.get('message')}")
    token = response.headers.get("Authorization")
    if not token:
        raise AuthException("Login failed: missing Authorization header")
    return token
