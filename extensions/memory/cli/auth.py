"""``am auth login`` and ``am auth logout`` over the legacy root routes (P4-9 moves them to ``/am/v1``)."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys

from ..errors import MemoryError, MemoryErrorCode
from . import remote


def _cmd_login(args: argparse.Namespace) -> int:
    email = getattr(args, "email", None) or input("Email: ").strip()
    if not email:
        raise MemoryError(message="email is required", code=MemoryErrorCode.VALIDATION_ERROR)
    # The password is always prompted, never a flag (argv leaks via shell history and ps).
    password = getpass.getpass("Password: ")
    if not password:
        raise MemoryError(message="password is required", code=MemoryErrorCode.VALIDATION_ERROR)

    base = remote._orchestrator_url()
    session = remote._http_post(f"{base}/login", {"email": email, "password": password})
    access_token = session.get("access_token")
    if not access_token:
        raise MemoryError(message="orchestrator returned no access_token", code=MemoryErrorCode.STORE_UNAVAILABLE)

    # Attach host/label to the FIRST and only provision call — the endpoint
    # accepts both (ProvisionKeyRequest), so no re-provision/revoke dance.
    host = getattr(args, "host", None)
    provision_payload = {"host": host, "label": _agent_label()} if host is not None else {}
    provision = remote._http_post(f"{base}/provision-key", provision_payload, bearer=access_token)
    api_key = provision.get("api_key")
    key_id = provision.get("key_id")
    if not api_key or not key_id:
        raise MemoryError(message="provision-key did not return api_key/key_id",
                          code=MemoryErrorCode.STORE_UNAVAILABLE)

    creds = {
        "access_token": access_token,
        "refresh_token": session.get("refresh_token"),
        "key_id": key_id,
        "api_key": api_key,
        "tenant_id": provision.get("tenant_id"),
        "user_id": provision.get("user_id"),
        "email": email,
        "orchestrator_url": base,
    }
    path = remote._save_credentials(creds)

    print(f"Logged in as {email}.")
    print(f"Key id: {key_id}")
    print(f"Credentials saved to {path} (mode 0600).")
    print("MCP config (use api_key as ${AGENTS_MEMORY_API_KEY}):")
    print(json.dumps({"api_key": api_key}, indent=2))
    return 0


def _agent_label() -> str:
    """Best-effort label for the local agent (for key audit)."""
    return os.environ.get("AM_AGENT_LABEL") or "am-cli"


def _cmd_logout(args: argparse.Namespace) -> int:
    creds = remote._load_credentials()
    base = creds.get("orchestrator_url") or remote._orchestrator_url()
    key_id = creds.get("key_id")
    access_token = creds.get("access_token")
    if key_id and access_token and not getattr(args, "keep_key", False):
        try:
            remote._http_delete(f"{base}/keys/{key_id}", bearer=access_token)
        except Exception as exc:
            # Still clear local credentials (the user wants the host cleaned), but say so.
            print(
                f"warning: server did not revoke key {key_id} "
                f"({type(exc).__name__}); the key may still be valid. "
                f"Run `am auth login` then `am keys revoke {key_id}` to retry, "
                f"or revoke it manually from the orchestrator.",
                file=sys.stderr,
            )
    path = remote._credentials_path()
    if path.is_file():
        path.unlink()
    print("Logged out.")
    return 0
