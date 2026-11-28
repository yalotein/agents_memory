"""OTP-free bootstrap of the RAGFlow service tenant the acceptance suite uses.

    python -m scripts.acceptance.ragflow_bootstrap --check          # reads only
    python -m scripts.acceptance.ragflow_bootstrap --write-secrets  # mint once, repair embedding

A set ``RAGFLOW_API_KEY`` is the only credential used and is never replaced. Only when it is
unset does the script set the Redis mailbox proof, register (or reuse) the service user, log
in, mint one token and write it into the empty ``RAGFLOW_API_KEY=`` line of ``secrets.env``.
Output is booleans and reason codes only: never the token, the password or the JWT.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import sys
from collections.abc import Mapping
from pathlib import Path

import httpx
import redis
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import padding

from scripts.acceptance.kit import ROOT

SECRETS = ROOT / "secrets.env"
PROVIDER, INSTANCE, TOKEN_NAME, NICKNAME = (
    "Tongyi-Qianwen",
    "dashscope",
    "agents-memory",
    "agents-memory",
)
EMBED_INPUTS = ("DASHSCOPE_API_KEY", "DASHSCOPE_BASE_URL", "DASHSCOPE_EMBED_MODEL")


class _Fail(Exception):
    """A step failed; ``args[0]`` is the reason code."""


def password_payload(password: str, public_key_pem: str) -> str:
    """b64(RSA_PKCS1v15(b64(password))), the transport RAGFlow's ``decrypt`` expects."""
    key = serialization.load_pem_public_key(public_key_pem.encode())
    return base64.b64encode(
        key.encrypt(base64.b64encode(password.encode()), padding.PKCS1v15())
    ).decode()


def otp_verified_key(email: str) -> str:
    return "otp:register:verified:" + hashlib.sha256(email.strip().lower().encode()).hexdigest()


def _slot(path: Path, name: str) -> tuple[list[str], int]:
    """Lines of ``path`` and the index of its empty ``NAME=`` line; ValueError otherwise."""
    if path.is_symlink():
        raise ValueError(f"{path.name} is a symlink")
    lines = path.read_text().splitlines(keepends=True)
    for i, line in enumerate(lines):
        if line.startswith(f"{name}="):
            if line.rstrip("\r\n") != f"{name}=":
                raise ValueError(f"{name} already has a value in {path.name}")
            return lines, i
    raise ValueError(f"no {name}= line in {path.name}")


def write_secret(path: Path, name: str, value: str) -> None:
    """Fill the empty ``NAME=`` line atomically, keeping the file mode."""
    lines, i = _slot(path, name)
    lines[i] = f"{name}={value}\n"
    mode = path.stat().st_mode & 0o777
    tmp = path.with_name(f".{path.name}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w") as out:
            out.write("".join(lines))
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _code(resp: httpx.Response) -> object:
    try:
        return resp.json().get("code")
    except (ValueError, AttributeError):
        return None


def _key_works(http: httpx.Client, auth: dict) -> bool:
    try:
        return _code(http.get("/datasets", params={"page_size": 1}, headers=auth)) == 0
    except httpx.HTTPError:
        return False


def _embedding_set(http: httpx.Client, auth: dict) -> bool:
    body = http.get("/models/default", headers=auth).json()
    rows = ((body.get("data") or {}).get("models") or []) if body.get("code") == 0 else []
    return any(m.get("model_type") == "embedding" and m.get("model_name") for m in rows)


def _redis(env: Mapping[str, str]) -> redis.Redis:
    return redis.Redis(
        host=env.get("RAGFLOW_REDIS_HOST") or "127.0.0.1",
        port=int(env.get("RAGFLOW_REDIS_PORT") or 6379),
        db=int(env.get("RAGFLOW_REDIS_DB") or 1),
        password=env.get("RAGFLOW_REDIS_PASSWORD") or env.get("REDIS_PASSWORD") or None,
    )


def _mint(http: httpx.Client, env: Mapping[str, str]) -> str:
    """Register (or reuse) the service user, log in and mint one API token."""
    email = env["AM_RAGFLOW_SERVICE_EMAIL"].strip().lower()
    password = env["AM_RAGFLOW_SERVICE_PASSWORD"]
    pem = http.get("/auth/public-key").json()["data"]["public_key"]
    store, proof = _redis(env), otp_verified_key(email)
    try:
        store.set(proof, "1", ex=600)
    except redis.RedisError as exc:
        raise _Fail("redis_unavailable") from exc
    try:
        reg = http.post(
            "/users",
            json={
                "nickname": NICKNAME,
                "email": email,
                "password": password_payload(password, pem),
            },
        ).json()
        message = str(reg.get("message") or "")
        if reg.get("code") != 0 and "registration is disabled" in message:
            raise _Fail("registration_disabled")
        if reg.get("code") != 0 and "Unable to create account" not in message:
            raise _Fail("register_failed")
        login = http.post(
            "/auth/login", json={"email": email, "password": password_payload(password, pem)}
        )
        jwt = login.headers.get("Authorization", "")
        if _code(login) != 0 or not jwt:
            raise _Fail("login_failed")
        token = http.post(
            "/system/tokens", params={"name": TOKEN_NAME}, headers={"Authorization": jwt}
        ).json()
        value = (token.get("data") or {}).get("token") if token.get("code") == 0 else None
        if not value:
            raise _Fail("token_failed")
        return value
    finally:
        store.delete(proof)  # register consumes it on success; a no-op then


def _repair_embedding(http: httpx.Client, auth: dict, env: Mapping[str, str], out: dict) -> None:
    if [n for n in EMBED_INPUTS if not env.get(n)]:
        raise _Fail("embedding_inputs_missing")
    model = env["DASHSCOPE_EMBED_MODEL"]
    http.put(
        "/providers", json={"provider_name": PROVIDER}, headers=auth
    )  # "already exists" is fine
    listed = http.get(f"/providers/{PROVIDER}/instances", headers=auth).json()
    if INSTANCE not in {i.get("instance_name") for i in (listed.get("data") or [])}:
        added = http.post(
            f"/providers/{PROVIDER}/instances",
            headers=auth,
            json={
                "instance_name": INSTANCE,
                "api_key": env["DASHSCOPE_API_KEY"],
                "base_url": env["DASHSCOPE_BASE_URL"],
                "model_info": [
                    {"model_name": model, "model_type": ["embedding"], "max_tokens": 8192}
                ],
            },
        )
        if _code(added) != 0:
            raise _Fail("provider_failed")
        out["provider_added"] = True
    patched = http.patch(
        "/models/default",
        headers=auth,
        json={
            "model_type": "embedding",
            "model_provider": PROVIDER,
            "model_instance": INSTANCE,
            "model_name": model,
        },
    )
    if _code(patched) != 0:
        raise _Fail("embedding_failed")
    out["embedding_set"] = True


def bootstrap(env: Mapping[str, str], *, secrets_path: Path | None = None) -> dict:
    """Make the service tenant ready. ``secrets_path=None`` is ``--check``: reads only."""
    out = {"ready": False, "token_created": False, "provider_added": False, "embedding_set": False}
    base = (env.get("RAGFLOW_BASE_URL") or "http://127.0.0.1:9380").rstrip("/") + "/api/v1"
    key = env.get("RAGFLOW_API_KEY", "")
    try:
        with httpx.Client(base_url=base, timeout=60) as http:
            if key and not _key_works(http, {"Authorization": f"Bearer {key}"}):
                raise _Fail("existing_key_unusable")
            if not key:
                if secrets_path is None:
                    raise _Fail("no_key")
                _slot(
                    secrets_path, "RAGFLOW_API_KEY"
                )  # refuse before minting a token we cannot store
                key = _mint(http, env)
                out["token_created"] = True
                write_secret(secrets_path, "RAGFLOW_API_KEY", key)
            auth = {"Authorization": f"Bearer {key}"}
            if not _embedding_set(http, auth):
                if secrets_path is None:
                    raise _Fail("embedding_unset")
                _repair_embedding(http, auth, env, out)
    except _Fail as exc:
        return {
            "ready": False,
            "reason": exc.args[0],
            **{k: v for k, v in out.items() if k != "ready"},
        }
    except (httpx.HTTPError, ValueError, KeyError, AttributeError) as exc:
        return {
            "ready": False,
            "reason": f"error:{type(exc).__name__}",
            **{k: v for k, v in out.items() if k != "ready"},
        }
    out["ready"] = True
    return out


def main(argv: list[str] | None = None, env: Mapping[str, str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ragflow_bootstrap", description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="read-only readiness check")
    mode.add_argument(
        "--write-secrets", action="store_true", help="mint once into secrets.env, repair embedding"
    )
    args = parser.parse_args(argv)
    if env is None:
        from scripts.acceptance.stack import read_secrets

        env = {**read_secrets(SECRETS), **{k: v for k, v in os.environ.items() if v}}
    if not env.get("RAGFLOW_API_KEY"):
        missing = [
            n for n in ("AM_RAGFLOW_SERVICE_EMAIL", "AM_RAGFLOW_SERVICE_PASSWORD") if not env.get(n)
        ]
        if missing:
            print(
                f"missing input: {', '.join(missing)} (RAGFLOW_API_KEY is unset)", file=sys.stderr
            )
            return 2
    out = bootstrap(env, secrets_path=None if args.check else SECRETS)
    print(json.dumps(out))
    if out["ready"]:
        return 0
    return 2 if out.get("reason") == "registration_disabled" else 1


if __name__ == "__main__":
    sys.exit(main())
