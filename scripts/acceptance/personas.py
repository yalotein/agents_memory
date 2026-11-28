"""The four personas of a run and their team.

Every user id is ``acc.<nonce>.<label>`` and is on disk in the registry before anything
is created for it; the team id is derived from the owner and an ``Idempotency-Key``, so
it is registered before the ``POST`` too. Keys and cookies go only into ``ctx.secrets``.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from scripts.acceptance import kit, surfaces

LABELS = ("owner", "member", "removed", "outsider")


class SetupFailed(RuntimeError):
    """A setup step answered something other than success (message holds codes only)."""


@dataclass(frozen=True)
class Persona:
    label: Literal["owner", "member", "removed", "outsider"]
    user_id: str
    key: str
    pinned_key: str | None


@dataclass(frozen=True)
class Cast:
    owner: Persona
    member: Persona
    removed: Persona
    outsider: Persona
    team_id: str
    cookie_removed: str


def _ok(step: str, answer: Mapping, status: int | None = None) -> Mapping:
    good = answer["code"] is None and (
        answer["status"] == status if status else answer["exit"] == 0
    )
    if not good:
        raise SetupFailed(
            f"{step}: status={answer['status']} exit={answer['exit']} code={answer['code']}"
        )
    return answer["body"]


def _secret(ctx: kit.Ctx, value: str) -> str:
    ctx.secrets.add(value)
    return value


def add_member(
    ctx: kit.Ctx,
    platform_url: str,
    team_id: str,
    owner_key: str,
    user_id: str,
    member_key: str,
    step: str = "add member",
) -> None:
    """The owner adds an existing account (202: an invite) and the account accepts it (MSEC-08)."""
    resp = kit.http(
        ctx,
        "POST",
        f"{platform_url}/am/v1/teams/{team_id}/members",
        bearer=owner_key,
        json={"user_id": user_id},
    )
    invite = _ok(step, surfaces.from_response(resp), 202)["invite_id"]
    resp = kit.http(ctx, "POST", f"{platform_url}/am/v1/invites/{invite}/accept", bearer=member_key)
    _ok(f"{step} accept", surfaces.from_response(resp), 200)


def pinned_key(ctx: kit.Ctx, env: Mapping[str, str], user_id: str, team_id: str, label: str) -> str:
    """A key pinned to ``team_id``, minted by the operator CLI (a key cannot mint keys, MSEC-07)."""
    body = _ok(
        f"pinned key {label}",
        surfaces.cli(
            ctx,
            env,
            None,
            None,
            "--profile",
            "local",
            "--as",
            user_id,
            "--workspace",
            team_id,
            "keys",
            "create",
            "--label",
            label,
        ),
    )
    return _secret(ctx, body["api_key"])


def setup(ctx: kit.Ctx, env: Mapping[str, str], platform_url: str, gateway_url: str) -> Cast:
    """Register and key the four users, create the team, add ``member`` and ``removed``,
    mint their pinned keys and open a gateway session for ``removed`` in the team."""
    users = {label: f"acc.{ctx.nonce}.{label}" for label in LABELS}
    for user in users.values():
        ctx.registry.add_user(user)
    keys = {}
    for label, user in users.items():
        body = _ok(
            f"keys create {label}",
            surfaces.cli(
                ctx,
                env,
                None,
                None,
                "--profile",
                "local",
                "--as",
                user,
                "keys",
                "create",
                "--label",
                "acc",
            ),
        )
        keys[label] = _secret(ctx, body["api_key"])

    idem, owner = f"acc-{ctx.nonce}", users["owner"]
    team_id = f"team_{uuid.uuid5(uuid.NAMESPACE_URL, f'{owner}:{idem}').hex}"
    ctx.registry.add_team(team_id)
    resp = kit.http(
        ctx,
        "POST",
        f"{platform_url}/am/v1/teams",
        bearer=keys["owner"],
        json={"name": f"acc {ctx.nonce}"},
        headers={"Idempotency-Key": idem},
    )
    if _ok("create team", surfaces.from_response(resp), 201).get("team_id") != team_id:
        raise SetupFailed("create team: unexpected team id")
    for label in ("member", "removed"):
        add_member(
            ctx, platform_url, team_id, keys["owner"], users[label], keys[label], f"add {label}"
        )
    pinned = {
        label: pinned_key(ctx, env, users[label], team_id, "acc-pinned")
        for label in ("member", "removed")
    }
    opened = surfaces.gateway(
        ctx,
        gateway_url,
        "PUT",
        "/workbench/session",
        bearer=keys["removed"],
        json={"workspace_id": team_id},
    )
    _ok("gateway session removed", opened, 200)
    if not opened["cookie"]:
        raise SetupFailed("gateway session removed: no cookie")
    people = {
        label: Persona(label, users[label], keys[label], pinned.get(label)) for label in LABELS
    }
    return Cast(**people, team_id=team_id, cookie_removed=_secret(ctx, opened["cookie"]))


def remove_member(ctx: kit.Ctx, platform_url: str, cast: Cast) -> None:
    """The owner removes ``removed`` from the team (P0-9 revokes its pinned key in the same transaction)."""
    resp = kit.http(
        ctx,
        "DELETE",
        f"{platform_url}/am/v1/teams/{cast.team_id}/members/{cast.removed.user_id}",
        bearer=cast.owner.key,
    )
    if resp.status_code != 204:
        raise SetupFailed(f"remove member: status={resp.status_code}")
