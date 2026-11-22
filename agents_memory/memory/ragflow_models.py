"""Per-tenant model profile (P10-4): the operator's models, applied to each RAGFlow tenant.

Every workspace tenant gets the embedding default (and, when set, the chat default) from
the operator's env vocabulary, through RAGFlow's own REST with the tenant's token client
(``ragflow/UPSTREAM.md`` "Tenant bootstrap" steps 4-6). :func:`profile_sha` lets the
reconciler spot drift without storing any key. Errors carry and log the reason only.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from collections.abc import Mapping
from dataclasses import asdict, dataclass

import httpx

from .errors import REQUEST_ID, MemoryError, MemoryErrorCode

log = logging.getLogger(__name__)

OPENROUTER_URL = "https://openrouter.ai/api/v1"
# RAGFlow's provider check (verify_api_key) puts a timeout or dropped connection in the message;
# a key rejection carries none of these.
_TRANSIENT = ("timeout", "timed out", "connection", "ssl", "aborted")
_RETRYABLE = ("ragflow_unavailable", "provider_unavailable")


@dataclass(frozen=True)
class ModelProfile:
    """Each dict holds ``provider, instance, base_url, api_key, model``."""

    embedding: dict[str, str]
    chat: dict[str, str] | None


def model_profile_from_env(env: Mapping[str, str] = os.environ) -> ModelProfile | None:
    """The profile from the P6-1 model variables; None when no embedding model is configured."""
    or_key = env.get("RAGFLOW_LLM_API_KEY", "")
    or_url = env.get("RAGFLOW_LLM_BASE_URL") or OPENROUTER_URL
    or_provider = env.get("RAGFLOW_LLM_FACTORY") or "OpenRouter"
    if env.get("RAGFLOW_EMBED_PROVIDER", "").strip().lower() == "openrouter":
        embedding = {
            "provider": or_provider,
            "instance": "openrouter-embedding",
            "base_url": or_url,
            "api_key": or_key,
            "model": env.get("OPENROUTER_EMBED_MODEL", ""),
        }
    else:
        embedding = {
            "provider": "Tongyi-Qianwen",
            "instance": "dashscope",
            "base_url": env.get("DASHSCOPE_BASE_URL", ""),
            "api_key": env.get("DASHSCOPE_API_KEY", ""),
            "model": env.get("DASHSCOPE_EMBED_MODEL", ""),
        }
    if not all(embedding.values()):
        return None
    chat = None
    if or_key and env.get("OPENROUTER_CHAT_MODEL"):
        chat = {
            "provider": or_provider,
            "instance": "openrouter",
            "base_url": or_url,
            "api_key": or_key,
            "model": env["OPENROUTER_CHAT_MODEL"],
        }
    return ModelProfile(embedding=embedding, chat=chat)


def profile_sha(profile: ModelProfile) -> str:
    """sha256 hex over the profile with every ``api_key`` replaced by its own sha256."""

    def hide(entry: dict[str, str] | None) -> dict[str, str] | None:
        if entry is None:
            return None
        return {**entry, "api_key": hashlib.sha256(entry["api_key"].encode()).hexdigest()}

    hidden = {key: hide(value) for key, value in asdict(profile).items()}
    return hashlib.sha256(json.dumps(hidden, sort_keys=True).encode()).hexdigest()


def _fail(reason: str) -> MemoryError:
    log.warning("model profile not applied: %s", reason)
    return MemoryError(code=MemoryErrorCode.MODEL_UNAVAILABLE, details={"reason": reason})


def _call(client: httpx.Client, method: str, path: str, *, tolerate: str = "", **kw) -> dict:
    """RAGFlow's body on ``code == 0`` (or when the message contains ``tolerate``)."""
    try:
        resp = client.request(method, path, **kw)
        body = resp.json() if resp.status_code < 500 else None
    except (httpx.HTTPError, ValueError):
        body = None
    if not isinstance(body, dict):
        raise _fail("ragflow_unavailable") from None
    message = str(body.get("message") or "")
    if body.get("code") == 0 or (tolerate and tolerate in message):
        return body
    raise _fail(
        "provider_unavailable"
        if any(m in message.lower() for m in _TRANSIENT)
        else "provider_rejected"
    )


def _apply(client: httpx.Client, entry: dict[str, str], model_type: str) -> None:
    provider, instance = entry["provider"], entry["instance"]
    added = _call(
        client, "PUT", "/providers", json={"provider_name": provider}, tolerate="already exists"
    )
    body = {
        "instance_name": instance,
        "api_key": entry["api_key"],
        "base_url": entry["base_url"],
        "model_info": [{"model_name": entry["model"], "model_type": [model_type]}],
    }
    existing = set()
    if added.get("code") != 0:  # the provider was already there, so the instance may be too
        listed = _call(client, "GET", f"/providers/{provider}/instances").get("data") or []
        existing = {row.get("instance_name") for row in listed}
    if instance in existing:  # RAGFlow would add a suffixed duplicate; update it in place instead
        _call(client, "PUT", f"/providers/{provider}/instances/{instance}", json=body)
    else:
        _call(client, "POST", f"/providers/{provider}/instances", json=body)
    _call(
        client,
        "PATCH",
        "/models/default",
        json={
            "model_provider": provider,
            "model_instance": instance,
            "model_name": entry["model"],
            "model_type": model_type,
        },
    )


def _apply_once_more(
    client: httpx.Client, entry: dict[str, str], model_type: str, scope: str
) -> None:
    """``_apply``, repeated once on a transient failure; never on a key rejection."""
    try:
        _apply(client, entry, model_type)
    except MemoryError as exc:
        if exc.detail.details.get("reason") not in _RETRYABLE:
            raise
        try:
            _apply(
                client, entry, model_type
            )  # safe to repeat: an existing instance is updated in place
        except MemoryError as again:
            # The acceptance release rule (scripts/acceptance/release.py) reads only this line and
            # attributes it by scope and request id (REQUEST_ID is "-" outside a platform request).
            log.warning(
                "model profile failed after retry: %s scope=%s request_id=%s",
                again.detail.details.get("reason"),
                scope,
                REQUEST_ID.get(),
            )
            raise


def apply_model_profile(
    client: httpx.Client, profile: ModelProfile | None, scope: str = "-"
) -> str:
    """Apply the embedding (and chat) default with ``scope``'s own token client; returns the sha."""
    if profile is None:
        raise _fail("not_configured")
    _apply_once_more(client, profile.embedding, "embedding", scope)
    if profile.chat:
        _apply_once_more(client, profile.chat, "chat", scope)
    return profile_sha(profile)
