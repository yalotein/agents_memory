"""T5 team scenario — sam.lead.<nonce> and alex.dev.<nonce> share one team.

End-to-end, live against the real stack:
  * HTTP (:8009, raw urllib): sam creates a team, invites alex, alex accepts,
    both mint ``sk_am_`` team keys via ``POST /provision-key`` — including the
    closed 404 when alex tries to mint BEFORE accepting. The team is
    registered for cleanup the moment it exists.
  * MCP corpus (live stdio sessions): sam uploads a real team runbook (.md,
    utf-8 prose with on-call / deploy / rollback sections) under HER team key;
    alex finds a runbook phrase with ``search_corpus`` under HIS team key —
    the corpus is shared across members because both keys resolve to the
    same team tenant.
  * MCP memory: alex ``remember`` a team decision (kind=decision,
    namespace=team:platform); sam ``recall`` it under her team key
    (cross-member memory share via the shared-scope read relaxation).
  * CLI surface: sam recalls the same decision with
    ``am recall --team <team> --cross-scope --json`` — client-side keyring
    selection ($AGENTS_MEMORY_TEAM_KEYRING points at a temp keyring file for
    the leg, cleaned up afterwards).
  * Skill surface: alex's team discovery runs through the skill client's
    ``list-my-teams`` verb with his team key; alex also recalls the team fact
    through the skill client itself (recall-memories) — both legs prove the
    skill surface works under a team key.
  * HTTP admin: sam removes alex from the team; alex's NEXT team-key MCP
    call collapses to the closed NOT_FOUND envelope (removed-member
    enforcement in the KeyResolver membership exchange).
  * Audit (SQL read, assertion only): membership_events for the team carries
    the grant rows (sam->sam, alex-as-performer->alex) and the revoke row
    (sam->alex) with the right actor subs.

Assertion trap: recall/search responses echo request parameters — every
content assertion matches a substring that exists ONLY in stored content.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import shutil
import tempfile
import time
from pathlib import Path

import sqlalchemy as sa

from scripts.ci.realuser import harness as H

SCENARIO = "team"

TEAM_ID_RE = re.compile(r"^team_[0-9a-f]{32}$")
TEAM_NOT_FOUND_DETAIL = "team not found"

# Stored-content-only substrings (never sent as query/namespace parameters).
RUNBOOK_PHRASE = "pinning the deploy train to the last green build"
TEAM_DECISION_PHRASE = (
    "freezes all production deploys whenever the weekly error budget burns past fifty percent"
)

# Parse polling: corpus_parse's own poll is bounded ~30s; a .md this small is
# normally DONE well inside that, but a loaded RAGFlow can lag — keep polling
# corpus_documents to a terminal run for up to 4 minutes before failing.
_PARSE_DEADLINE_S = 240.0
_PARSE_POLL_INTERVAL_S = 3.0


def _runbook(nonce: str) -> str:
    """A real platform runbook — on-call, deploy, and rollback sections."""
    return (
        "# Platform Crew Runbook\n"
        "\n"
        "This runbook is the single source of truth for the platform crew's\n"
        "operational duties. When in doubt, follow it literally and page the\n"
        "on-call lead.\n"
        "\n"
        "## Rollback (read this first)\n"
        "\n"
        # One physical line: the corpus chunk preserves source line breaks, so
        # a phrase split across wrapped lines never matches verbatim.
        "Every rollback begins by pinning the deploy train to the last green build "
        "before any traffic shift. Never reorder these steps.\n"
        "\n"
        "## On-call\n"
        "\n"
        "The primary on-call engineer acknowledges every page within ten\n"
        "minutes, around the clock. The secondary on-call shadows the primary\n"
        "during business hours and takes over if the primary goes dark; the\n"
        "handoff is a spoken call, never a chat message. Every page gets a\n"
        "follow-up entry in the incident log the same day, even when it turns\n"
        "out to be a false alarm, so the weekly review has complete data.\n"
        "\n"
        "## Deploy\n"
        "\n"
        "Deploys ride the train every Tuesday and Thursday at 10:00 UTC.\n"
        "Each change ships behind a flag, and the canary stage gets fifteen\n"
        "minutes of traffic before the full rollout continues. A deploy that\n"
        "fails the canary health checks twice in a row is pulled from the\n"
        "train and parked for the release owner to inspect — no third attempt\n"
        "in the same window.\n"
        "\n"
        "## Rollback detail\n"
        "\n"
        "1. Pin the deploy train to the last green build.\n"
        "2. Drain the canary and confirm error rates return to baseline.\n"
        "3. Announce the rollback in the deploy channel and open an incident\n"
        "   follow-up before closing the loop.\n"
        f"\n"
        f"Runbook revision {nonce}-r1, owned by the platform crew.\n"
    )


def _http_team_lifecycle(
    ctx: H.Ctx, sam_sub: str, sam_key: str, alex_sub: str, alex_key: str
) -> tuple[str, str, str]:
    """The self-serve HTTP flow: team -> invite -> accept -> team keys."""
    status, body = H.http(
        "POST",
        "/teams",
        {"display_name": f"Platform Crew {ctx.nonce}"},
        token=sam_key,
    )
    team = str((body or {}).get("team", ""))
    H.check(
        ctx,
        "HTTP POST /teams (sam) -> 200 minted team id owned by sam",
        status == 200
        and bool(TEAM_ID_RE.match(team))
        and (body or {}).get("created_by") == sam_sub,
        f"{status} {json.dumps(body)[:180]}",
    )
    H.register_team(ctx, team)  # registered before anything can FAIL below

    status, body = H.http(
        "POST",
        f"/teams/{team}/invites",
        {"invitee_sub": alex_sub, "role": "member"},
        token=sam_key,
    )
    invite_id = str((body or {}).get("invite_id", ""))
    H.check(
        ctx,
        "HTTP POST /teams/{team}/invites (sam) -> 200 invite for alex as member",
        status == 200
        and bool(invite_id)
        and (body or {}).get("invitee_sub") == alex_sub
        and (body or {}).get("invited_by") == sam_sub,
        f"{status} {json.dumps(body)[:180]}",
    )

    status, body = H.http(
        "POST",
        "/provision-key",
        {"team": team, "label": "alex-laptop-pre-accept"},
        token=alex_key,
    )
    H.check(
        ctx,
        "HTTP POST /provision-key BEFORE accept (alex) -> closed 404 team not found",
        status == 404 and (body or {}).get("detail") == TEAM_NOT_FOUND_DETAIL,
        f"{status} {json.dumps(body)[:180]}",
    )

    status, body = H.http("POST", f"/invites/{invite_id}/accept", token=alex_key)
    H.check(
        ctx,
        "HTTP POST /invites/{id}/accept (alex) -> 200 accepted into the team",
        status == 200
        and (body or {}).get("status") == "accepted"
        and (body or {}).get("team") == team,
        f"{status} {json.dumps(body)[:180]}",
    )

    status, body = H.http(
        "POST", "/provision-key", {"team": team, "label": "alex-team-key"}, token=alex_key
    )
    alex_team_key = str((body or {}).get("api_key", ""))
    H.check(
        ctx,
        "HTTP POST /provision-key (alex) -> real sk_am_ team key, tenant==team",
        status == 200
        and alex_team_key.startswith("sk_am_")
        and (body or {}).get("tenant_id") == team
        and (body or {}).get("user_id") == alex_sub,
        f"{status} {json.dumps({k: v for k, v in (body or {}).items() if k != 'api_key'})[:180]}",
    )

    status, body = H.http(
        "POST", "/provision-key", {"team": team, "label": "sam-team-key"}, token=sam_key
    )
    sam_team_key = str((body or {}).get("api_key", ""))
    H.check(
        ctx,
        "HTTP POST /provision-key (sam) -> real sk_am_ team key, tenant==team",
        status == 200
        and sam_team_key.startswith("sk_am_")
        and (body or {}).get("tenant_id") == team
        and (body or {}).get("user_id") == sam_sub,
        f"{status} {json.dumps({k: v for k, v in (body or {}).items() if k != 'api_key'})[:180]}",
    )
    return team, sam_team_key, alex_team_key


async def _mcp_corpus_legs(ctx: H.Ctx, sam_team_key: str, alex_team_key: str) -> None:
    """Sam uploads the team runbook under her team key; alex searches under his."""
    filename = f"platform-runbook-{ctx.nonce}.md"
    async with H.mcp_session(sam_team_key) as mcp:
        upload = await mcp.call(
            "corpus_upload",
            {
                "filename": filename,
                "content_base64": base64.b64encode(
                    _runbook(ctx.nonce).encode("utf-8")
                ).decode("ascii"),
            },
        )
        document = upload.get("document") or {}
        document_id = str(document.get("document_id", ""))
        dataset_id = str(upload.get("dataset_id", ""))
        H.check(
            ctx,
            "MCP corpus_upload (sam, HER team key) -> runbook landed UNPARSED",
            not upload.get("degraded")
            and bool(document_id)
            and document.get("run") == "UNSTART"
            and bool(dataset_id),
            json.dumps(upload)[:200],
        )

        parsed = await mcp.call("corpus_parse", {"document_id": document_id})
        run = parsed.get("run")
        chunk_count = int(parsed.get("chunk_count") or 0)
        deadline = time.monotonic() + _PARSE_DEADLINE_S
        while run not in ("DONE", "FAIL", "CANCEL") and time.monotonic() < deadline:
            await asyncio.sleep(_PARSE_POLL_INTERVAL_S)
            listing = await mcp.call(
                "corpus_documents", {"dataset_id": dataset_id, "page_size": 10}
            )
            row = next(
                (
                    d
                    for d in (listing.get("documents") or [])
                    if str(d.get("document_id")) == document_id
                ),
                None,
            )
            run = str((row or {}).get("run", "RUNNING"))
            chunk_count = int((row or {}).get("chunk_count") or chunk_count)
        H.check(
            ctx,
            "MCP corpus_parse (sam, team dataset) -> run=DONE with real chunks",
            run == "DONE" and chunk_count >= 1,
            f"run={run} chunk_count={chunk_count}",
        )

    async with H.mcp_session(alex_team_key) as mcp:
        found = await mcp.call(
            "search_corpus",
            {"query": "what are the steps when a deploy goes bad and we must revert", "top_k": 5},
        )
        results = found.get("results") or []
        # Fold whitespace before matching: the corpus chunk preserves the
        # source line breaks, and the snippet is the chunk's first 400 chars.
        snippets = [" ".join(str(r.get("snippet") or "").split()) for r in results]
        sources = [str(r.get("source_ref") or "") for r in results]
        H.check(
            ctx,
            "MCP search_corpus (alex, HIS team key) -> sam's runbook phrase + filename",
            not found.get("degraded")
            and any(RUNBOOK_PHRASE in s for s in snippets)
            and any(filename in s for s in sources),
            f"{len(results)} hit(s) degraded={bool(found.get('degraded'))}",
        )


async def _mcp_memory_legs(ctx: H.Ctx, sam_team_key: str, alex_team_key: str) -> None:
    """Alex records a team decision; sam recalls it under her own team key."""
    decision = (
        "Team decision: the platform crew "
        + TEAM_DECISION_PHRASE
        + ", and the on-call lead announces the freeze in the deploy channel."
    )
    async with H.mcp_session(alex_team_key) as mcp:
        remembered = await mcp.call(
            "remember",
            {
                "text": decision,
                "kind": "decision",
                "namespace": "team:platform",
                "thread_id": "default",
            },
        )
        H.check(
            ctx,
            "MCP remember (alex, HIS team key) -> decision in team:platform",
            bool(remembered.get("memory_id"))
            and remembered.get("namespace") == "team:platform"
            and remembered.get("kind") == "decision",
            json.dumps(remembered)[:200],
        )

    async with H.mcp_session(sam_team_key) as mcp:
        recalled = await mcp.call(
            "recall", {"namespace": "team:platform", "thread_id": "default"}
        )
        contents = [str(m.get("content") or "") for m in recalled.get("memories") or []]
        H.check(
            ctx,
            "MCP recall (sam, HER team key) -> alex's decision visible (cross-member)",
            any(TEAM_DECISION_PHRASE in c for c in contents),
            f"{len(contents)} memory(ies) in team:platform",
        )


def _cli_team_recall(ctx: H.Ctx, team: str, sam_team_key: str) -> None:
    """CLI surface: --team keyring selection surfaces the teammate's memory."""
    keyring_dir = Path(tempfile.mkdtemp(prefix=f"realuser-team-kr-{ctx.nonce}-"))
    keyring = keyring_dir / "team_keys.json"
    previous = os.environ.get("AGENTS_MEMORY_TEAM_KEYRING")
    try:
        keyring.write_text(json.dumps({team: sam_team_key}))
        os.environ["AGENTS_MEMORY_TEAM_KEYRING"] = str(keyring)
        rc, out, err = H.cli("recall", "--team", team, "--cross-scope", "--json")
        contents = [str(m.get("content") or "") for m in (out or [])] if isinstance(out, list) else []
        H.check(
            ctx,
            "CLI am recall --team <team> --cross-scope (sam keyring) -> alex's decision",
            rc == 0 and any(TEAM_DECISION_PHRASE in c for c in contents),
            f"rc={rc} {len(contents)} memory(ies) {err[:160]}",
        )
    finally:
        if previous is None:
            os.environ.pop("AGENTS_MEMORY_TEAM_KEYRING", None)
        else:
            os.environ["AGENTS_MEMORY_TEAM_KEYRING"] = previous
        shutil.rmtree(keyring_dir, ignore_errors=True)


def _skill_leg(ctx: H.Ctx, team: str, alex_team_key: str) -> None:
    """Skill surface: team discovery + cross-member recall under a team key.

    Both halves run the skill client (memory_client.py) as a subprocess:
    ``list-my-teams`` for discovery under alex's team key, then
    ``recall-memories`` for the cross-member team fact.
    """
    rc, obj, err = H.skill_cli(
        "recall-memories",
        "--namespace",
        "team:platform",
        api_key=alex_team_key,
    )
    memories = (obj or {}).get("memories") or []
    if not memories and isinstance(obj, list):
        memories = obj
    contents = [str(m.get("content") or "") for m in memories]
    H.check(
        ctx,
        "skill recall-memories (alex, HIS team key) -> team fact via skill client",
        rc == 0 and any(TEAM_DECISION_PHRASE in c for c in contents),
        f"rc={rc} {len(contents)} memory(ies) {err[:160]}",
    )

    rc, obj, err = H.skill_cli("list-my-teams", api_key=alex_team_key)
    teams = (obj or {}).get("teams") or []
    mine = next((t for t in teams if t.get("team_id") == team), None)
    H.check(
        ctx,
        "skill list-my-teams (alex, team key) -> the team listed with his member role",
        rc == 0
        and mine is not None
        and mine.get("role") == "member"
        and bool(mine.get("display_name")),
        f"rc={rc} {json.dumps(teams)[:200]} {err[:160]}",
    )


def _http_remove_and_audit(
    ctx: H.Ctx,
    team: str,
    sam_sub: str,
    alex_sub: str,
    sam_key: str,
    alex_team_key: str,
) -> None:
    """Sam removes alex over HTTP; his team key collapses to NOT_FOUND; audit."""
    status, body = H.http("DELETE", f"/teams/{team}/members/{alex_sub}", token=sam_key)
    H.check(
        ctx,
        "HTTP DELETE /teams/{team}/members/{alex} (sam) -> 200 removed",
        status == 200 and (body or {}).get("removed") is True,
        f"{status} {json.dumps(body)[:160]}",
    )

    # The removed member's team key must now fail the resolver's membership
    # exchange. The skill client raises its documented ToolError carrying the
    # server's closed {"error": {...}} envelope body in ``payload``. The
    # harness loaded the client under its own module object, so we catch
    # broadly and assert the class name + exact envelope code duck-typed.
    async def _recall_after_removal() -> dict:
        async with H.mcp_session(alex_team_key) as mcp:
            return await mcp.call(
                "recall", {"namespace": "team:platform", "thread_id": "default"}
            )

    collapsed: Exception | None = None
    try:
        H.run_async(_recall_after_removal())
    except Exception as exc:
        collapsed = exc
    code = str(getattr(collapsed, "code", ""))
    payload = getattr(collapsed, "payload", {}) or {}
    H.check(
        ctx,
        "MCP recall (alex, removed member, team key) -> closed NOT_FOUND envelope",
        type(collapsed).__name__ == "ToolError"
        and code == "NOT_FOUND"
        and "no memory scope" in str(payload.get("message", "")),
        f"code={code} message={payload.get('message')}",
    )

    # Audit trail (SQL READ is assertion, not identity creation): the 0006
    # trigger is the only writer — grant rows record the performer (sam for
    # her own grant at team creation, alex accepting his invite), the revoke
    # row records sam as the actor against alex's membership.
    with ctx.engine.connect() as conn:
        rows = conn.execute(
            sa.text(
                "SELECT subject_sub, actor_sub, action, role, old_role "
                "FROM agents_memory.membership_events WHERE tenant = :t"
            ),
            {"t": team},
        ).all()
    events = [r._asdict() for r in rows]

    def _has(subject: str, actor: str, action: str) -> bool:
        return any(
            e["subject_sub"] == subject and e["actor_sub"] == actor and e["action"] == action
            for e in events
        )

    H.check(
        ctx,
        "audit membership_events: grant rows carry sam+alex actor subs correctly",
        _has(sam_sub, sam_sub, "grant") and _has(alex_sub, alex_sub, "grant"),
        json.dumps(events)[:240],
    )
    H.check(
        ctx,
        "audit membership_events: revoke row carries actor=sam, subject=alex",
        any(
            e["subject_sub"] == alex_sub
            and e["actor_sub"] == sam_sub
            and e["action"] == "revoke"
            and e["role"] == "member"
            for e in events
        ),
        json.dumps(events)[:240],
    )


def run(ctx: H.Ctx) -> None:
    print(f"\n=== scenario {SCENARIO}: sam.lead.{ctx.nonce} + alex.dev.{ctx.nonce} ===")
    sam_sub, sam_key = H.mint_personal(ctx, "sam.lead")
    # alex.dev.<nonce> already holds a personal key from scenario_developer;
    # minting again is the documented bootstrap for a second device.
    alex_sub, alex_key = H.mint_personal(ctx, "alex.dev")
    team, sam_team_key, alex_team_key = _http_team_lifecycle(
        ctx, sam_sub, sam_key, alex_sub, alex_key
    )
    H.run_async(_mcp_corpus_legs(ctx, sam_team_key, alex_team_key))
    H.run_async(_mcp_memory_legs(ctx, sam_team_key, alex_team_key))
    _cli_team_recall(ctx, team, sam_team_key)
    _skill_leg(ctx, team, alex_team_key)
    _http_remove_and_audit(ctx, team, sam_sub, alex_sub, sam_key, alex_team_key)
