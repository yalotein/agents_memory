"""Seal per-workspace RAGFlow API tokens at rest (AES-GCM, scope id as AAD).

``AM_RAGFLOW_TOKEN_KEYS="k1:<b64 32 bytes>[,k0:<b64 32 bytes>]"``: the first key seals,
the others only open, so a key rotation is "prepend a new key, rekey, drop the old one".
Sealed form: ``"<kid>:<b64(nonce||ciphertext)>"``. Tokens and keys are never logged.
"""

from __future__ import annotations

import base64
import binascii
import os
import re
from collections.abc import Mapping

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

KEYS_ENV = "AM_RAGFLOW_TOKEN_KEYS"
_KID_RE = re.compile(r"^[a-z0-9]{1,8}$")
_NONCE_BYTES = 12


def parse_key_ring(value: str) -> tuple[dict[str, bytes], str]:
    """Return ``(keys, active_kid)``; ``ValueError`` on any malformed entry."""
    keys: dict[str, bytes] = {}
    active = ""
    for entry in value.split(","):
        kid, sep, encoded = entry.strip().partition(":")
        if not sep or not _KID_RE.match(kid):
            raise ValueError(
                f"{KEYS_ENV}: each entry must be '<kid>:<base64>' with kid [a-z0-9]{{1,8}}"
            )
        if kid in keys:
            raise ValueError(f"{KEYS_ENV}: duplicate key id {kid!r}")
        try:
            raw = base64.b64decode(encoded, validate=True)
        except binascii.Error:
            raise ValueError(f"{KEYS_ENV}: key {kid!r} is not valid base64") from None
        if len(raw) != 32:
            raise ValueError(f"{KEYS_ENV}: key {kid!r} must decode to 32 bytes")
        keys[kid] = raw
        active = active or kid
    return keys, active


class TokenVault:
    def __init__(self, keys: Mapping[str, bytes], active: str) -> None:
        if active not in keys:
            raise ValueError("active key id is not in the key ring")
        self._aead = {kid: AESGCM(key) for kid, key in keys.items()}
        self._active = active

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> TokenVault | None:
        value = env.get(KEYS_ENV, "").strip()
        if not value:
            return None
        keys, active = parse_key_ring(value)
        return cls(keys, active)

    def seal(self, scope_id: str, token: str) -> str:
        nonce = os.urandom(_NONCE_BYTES)
        ciphertext = self._aead[self._active].encrypt(nonce, token.encode(), scope_id.encode())
        return f"{self._active}:{base64.b64encode(nonce + ciphertext).decode()}"

    def open(self, scope_id: str, sealed: str) -> str:
        kid, sep, encoded = sealed.partition(":")
        aead = self._aead.get(kid)
        if not sep or aead is None:
            raise ValueError("sealed token has an unknown key id")
        try:
            blob = base64.b64decode(encoded, validate=True)
            return aead.decrypt(
                blob[:_NONCE_BYTES], blob[_NONCE_BYTES:], scope_id.encode()
            ).decode()
        except (binascii.Error, InvalidTag, ValueError):
            raise ValueError("sealed token does not open for this scope") from None

    def needs_rekey(self, sealed: str) -> bool:
        return sealed.partition(":")[0] != self._active
