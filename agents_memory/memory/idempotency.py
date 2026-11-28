"""Idempotency-Key reuse check: a replay must repeat the same verb and request.

There is no stored fingerprint: both the stored projection and the new request
are hashed at compare time. A projection whose content was redacted or forgotten
has no fingerprint, and the replay returns the existing id. A purged one has no
fingerprint either, and there is nothing left to return: ``record_memory`` answers
CONFLICT for the key, so the memory is not written again.
"""

from __future__ import annotations

import hashlib
import json
import unicodedata
from collections.abc import Mapping
from typing import Any

import sqlalchemy as sa
from sqlalchemy import text

from .errors import MemoryError, MemoryErrorCode
from .repo_models import SCHEMA, VERB_FINDING, VERB_PROVENANCE, VERB_RULED_OUT, VERB_START, Scope

VERB_MEMORY = "memory_recorded"

# verb -> (projection table, compared fields)
PROJECTED: dict[str, tuple[str, tuple[str, ...]]] = {
    VERB_START: ("investigation_events", ("title",)),
    VERB_FINDING: ("findings", ("summary", "status", "detail")),
    VERB_RULED_OUT: ("ruled_out", ("direction", "reason")),
    VERB_PROVENANCE: ("claim_provenance", ("claim", "stance", "source_ref", "quote")),
    VERB_MEMORY: ("memories", ("content", "kind")),
}

# Each query returns the compared fields for one event, or ``gone`` = true
# when the redactable content no longer exists.
_STORED_SQL: dict[str, str] = {
    VERB_START: (
        f"SELECT payload->>'title' AS title, false AS gone FROM {SCHEMA}.investigation_events"
        " WHERE id = :event_id"
    ),
    VERB_FINDING: f"SELECT summary, status, detail, false AS gone FROM {SCHEMA}.findings WHERE event_id = :event_id",
    VERB_RULED_OUT: f"SELECT direction, reason, false AS gone FROM {SCHEMA}.ruled_out WHERE event_id = :event_id",
    VERB_PROVENANCE: f"""
        SELECT p.claim, p.stance, s.source_ref, c.content AS quote,
               coalesce(c.redacted, false) AS gone
        FROM {SCHEMA}.claim_provenance p
        LEFT JOIN {SCHEMA}.sources s ON s.id = p.source_id
        LEFT JOIN {SCHEMA}.claim_content c ON c.id = p.content_id
        WHERE p.event_id = :event_id""",
    VERB_MEMORY: f"""
        SELECT m.content, m.kind,
               (m.status = 'forgotten' OR m.content IS NULL OR coalesce(c.redacted, false)) AS gone
        FROM {SCHEMA}.memories m
        LEFT JOIN {SCHEMA}.claim_content c ON c.id = m.content_id
        WHERE m.event_id = :event_id""",
}


def _norm(value: Any) -> Any:
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value).strip()
    if isinstance(value, Mapping):
        return {str(k): _norm(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_norm(v) for v in value]
    return value


def fingerprint(fields: Mapping[str, Any]) -> str:
    """sha256 over canonical JSON: sorted keys, NFC, stripped strings."""
    canon = json.dumps(
        _norm(fields), sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str
    )
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def stored_fingerprint(conn: sa.Connection, verb: str, event_id: str) -> str | None:
    """Fingerprint of the stored request; ``None`` when content is redacted or forgotten."""
    if verb not in PROJECTED:
        return None
    row = conn.execute(text(_STORED_SQL[verb]), {"event_id": event_id}).mappings().first()
    if row is None or row["gone"]:
        return None
    return fingerprint({f: row[f] for f in PROJECTED[verb][1]})


def find_event(conn: sa.Connection, scope: Scope, key: str) -> tuple[str, str] | None:
    """The ``(event_id, verb)`` holding ``key`` in ``scope``, or ``None``."""
    row = conn.execute(
        text(
            f"""
            SELECT id, verb FROM {SCHEMA}.investigation_events
            WHERE tenant = :tenant AND user_id = :user_id
              AND investigation_id = :investigation_id
              AND idempotency_key = :idempotency_key
            """
        ),
        {**scope.as_params(), "idempotency_key": key},
    ).first()
    return (str(row[0]), str(row[1])) if row is not None else None


def ensure_same_request(
    conn: sa.Connection,
    *,
    event_id: str,
    stored_verb: str,
    verb: str,
    request: Mapping[str, Any] | None,
) -> None:
    """Raise CONFLICT when the key was used by another verb or another request."""
    if stored_verb == verb:
        if request is None:
            return
        stored = stored_fingerprint(conn, verb, event_id)
        if stored is None or stored == fingerprint(request):
            return
    raise MemoryError(
        "idempotency key reused with a different request",
        code=MemoryErrorCode.CONFLICT,
        details={"object": "idempotency_key"},
    )
