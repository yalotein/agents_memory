"""Exit codes, JSON/table printers and the error envelope emitter for ``am``."""

from __future__ import annotations

import json
import sys
from typing import Any

from ..errors import MemoryErrorCode

_EXIT_UNEXPECTED = 1
_EXIT_AUTH = 2
_EXIT_BAD_REQUEST = 3
_EXIT_STORE_UNAVAILABLE = 4


def _print_keys_table(keys: list[dict[str, Any]]) -> None:
    if not keys:
        print("No provisioned keys.")
        return
    headers = ("key_id", "host", "label", "status", "created_at")
    rows = [
        (
            k.get("key_id", ""),
            k.get("host") or "-",
            k.get("label") or "-",
            k.get("status", ""),
            k.get("created_at") or "-",
        )
        for k in keys
    ]
    widths = [max(len(headers[i]), *(len(r[i]) for r in rows)) for i in range(len(headers))]
    print("  ".join(headers[i].ljust(widths[i]) for i in range(len(headers))))
    print("  ".join("-" * w for w in widths))
    for r in rows:
        print("  ".join(r[i].ljust(widths[i]) for i in range(len(headers))))


def _print_teams_table(rows: list[dict[str, Any]]) -> None:
    if not rows:
        print("No teams.")
        return
    headers = ("tenant", "display_name", "members", "created_by", "created_at")
    table = [
        (
            row["tenant"],
            row["display_name"] or "-",
            str(row["member_count"]),
            row["created_by"],
            row["created_at"] or "-",
        )
        for row in rows
    ]
    widths = [max(len(headers[i]), *(len(r[i]) for r in table)) for i in range(len(headers))]
    print("  ".join(headers[i].ljust(widths[i]) for i in range(len(headers))))
    print("  ".join("-" * w for w in widths))
    for r in table:
        print("  ".join(r[i].ljust(widths[i]) for i in range(len(headers))))


def _print_my_teams_table(rows: list[dict[str, Any]]) -> None:
    if not rows:
        print("No teams.")
        return
    headers = ("team_id", "display_name", "role")
    table = [(row["team_id"], row["display_name"] or "-", row["role"]) for row in rows]
    widths = [max(len(headers[i]), *(len(r[i]) for r in table)) for i in range(len(headers))]
    print("  ".join(headers[i].ljust(widths[i]) for i in range(len(headers))))
    print("  ".join("-" * width for width in widths))
    for row in table:
        print("  ".join(row[i].ljust(widths[i]) for i in range(len(headers))))


def _print_members_table(rows: list[dict[str, Any]]) -> None:
    if not rows:
        print("No members.")
        return
    headers = ("user_id", "role", "created_by", "created_at")
    table = [
        (
            row["user_id"],
            row["role"],
            row["created_by"],
            row["created_at"] or "-",
        )
        for row in rows
    ]
    widths = [max(len(headers[i]), *(len(r[i]) for r in table)) for i in range(len(headers))]
    print("  ".join(headers[i].ljust(widths[i]) for i in range(len(headers))))
    print("  ".join("-" * w for w in widths))
    for r in table:
        print("  ".join(r[i].ljust(widths[i]) for i in range(len(headers))))


# --------------------------------------------------------------------------- #
# Error / print helpers (shared)                                              #
# --------------------------------------------------------------------------- #
# (The UNAUTHORIZED envelope mapping is single-sourced in envelope.py, CQ-01,
# and imported above as ``_auth_envelope`` so every call site is unchanged.)


def _emit_error(envelope: dict[str, Any]) -> int:
    print(json.dumps(envelope, sort_keys=True), file=sys.stderr)
    code = envelope.get("error", {}).get("code")
    if code == MemoryErrorCode.UNAUTHORIZED.value:
        return _EXIT_AUTH
    if code in {
        MemoryErrorCode.NOT_FOUND.value,
        MemoryErrorCode.WORKSPACE_NOT_AVAILABLE.value,  # was NOT_FOUND in 0.1.x; P4-8 moves exits to the catalog
        MemoryErrorCode.VALIDATION_ERROR.value,
        MemoryErrorCode.CONFLICT.value,
    }:
        return _EXIT_BAD_REQUEST
    if code == MemoryErrorCode.STORE_UNAVAILABLE.value:
        return _EXIT_STORE_UNAVAILABLE
    return _EXIT_UNEXPECTED


def _print_json(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, sort_keys=True))


def _print_investigations(rows: list[dict[str, Any]]) -> None:
    headers = ["id", "title", "findings", "ruled_out", "provenance", "last_activity"]
    table = [
        [
            row["id"],
            row["title"] or "-",
            str(row["finding_count"]),
            str(row["ruled_out_count"]),
            str(row["provenance_count"]),
            row["last_activity"],
        ]
        for row in rows
    ]
    if not table:
        print("No investigations.")
        return

    widths = [max(len(headers[i]), *(len(row[i]) for row in table)) for i in range(len(headers))]
    print("  ".join(headers[i].ljust(widths[i]) for i in range(len(headers))))
    print("  ".join("-" * width for width in widths))
    for row in table:
        print("  ".join(row[i].ljust(widths[i]) for i in range(len(headers))))


def _print_recall(recall: dict[str, Any]) -> None:
    print(f"Investigation: {recall['investigation_id']}")
    _print_list("What matters now", recall["what_matters_now"])
    _print_list("Decided", recall["decided"])
    _print_list("Still open", recall["still_open"])
    print("Why:")
    print(recall["why"] or "-")


def _print_memories(memories: list[dict[str, Any]]) -> None:
    if not memories:
        print("No memories.")
        return
    for m in memories:
        print(f"[{m['namespace']}/{m['thread_id']}] ({m['kind']}) {m['content']}")


def _print_ruled_out(rows: list[dict[str, Any]]) -> None:
    if not rows:
        print("No ruled-out directions.")
        return
    for row in rows:
        reason = row.get("reason") or "-"
        print(f"- {row['direction']} — {reason} ({row['created_at']})")


def _print_list(title: str, values: list[str]) -> None:
    print(f"{title}:")
    if not values:
        print("-")
        return
    for value in values:
        print(f"- {value}")
