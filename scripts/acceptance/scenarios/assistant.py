"""Assistant scenario: ``POST /am/v1/agent/messages`` with a real model and a hard cost guard.

Setup mints keys for ``owner``, ``member``, ``removed`` and ``outsider`` and creates a team
(its own ``Idempotency-Key``) with ``member`` and ``removed`` in it. Each leg boots its own
short-lived platform, so memory-mode and closed-port platforms never hold model keys:

- ``memory``: member replay returns the same row; ``removed`` replaying its earlier key after
  removal is 404 ``WORKSPACE_NOT_AVAILABLE`` (authorization before replay, O5-F3).
- ``llm.cite``, ``llm.replay``, ``llm.template`` share one ``llm`` platform: citations are
  grounded, replay makes no model call, an outsider's template id is 404 before any model call.
  The owner first uploads and parses one note in the team, so ``llm.retrieval`` checks that the
  reply cites at least one corpus passage and every one comes from the team's own dataset
  (agent retrieval runs through the workspace index, P10-7).
- ``llm.deadline``: a 1 s deadline is 503 ``MODEL_UNAVAILABLE`` reason ``timeout`` and writes
  nothing (O5-F5).
- ``llm.ragflow_down``: with the team dataset bound, RAGFlow at a closed port is a warning and a
  memory-only reply (O5-F4).

Every leg reserves its model calls first (a refusal is a failed check with
``reason="budget_exhausted"`` and stops the scenario) and is charged from ``usage`` after,
or at its worst case when ``usage`` is missing. Check ids are ``assistant.<leg>``.
"""

from __future__ import annotations

import base64
import re
import uuid
from collections.abc import Iterator, Mapping
from contextlib import contextmanager

from scripts.acceptance import kit, personas, stack, surfaces
from scripts.acceptance.kit import Ctx, check, envelope_problems
from scripts.acceptance.scenarios.documents import _parse_all, _upload

REQUIRES = ("AM_ACCEPT_LLM_MODEL", "OPENAI_API_KEY|RAGFLOW_LLM_API_KEY")
TOKENS_PER_CALL = 4_000  # worst case charged per reserved call when a response reports no usage
WNA = "WORKSPACE_NOT_AVAILABLE"
LONG_ANSWER = (
    "Write a detailed essay of at least 400 words on how lab notebooks preserve provenance."
)


def reserve_or_fail(ctx: Ctx, check_id: str, calls: int) -> bool:
    """Reserve ``calls`` model calls; on refusal record a failed ``budget_exhausted`` check."""
    if ctx.budget.reserve(calls):
        return True
    check(ctx, check_id, False, reason="budget_exhausted")
    return False


def _setup(ctx: Ctx, env: Mapping[str, str], platform: str) -> tuple[dict[str, str], str]:
    users = {label: f"acc.{ctx.nonce}.{label}" for label in personas.LABELS}
    for user in users.values():
        ctx.registry.add_user(user)
    keys = {}
    for label, user in users.items():
        body = personas._ok(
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
                "acc-asst",
            ),
        )
        keys[label] = personas._secret(ctx, body["api_key"])
    idem, owner = f"acc-{ctx.nonce}-assistant", users["owner"]
    team = f"team_{uuid.uuid5(uuid.NAMESPACE_URL, f'{owner}:{idem}').hex}"
    ctx.registry.add_team(team)
    resp = kit.http(
        ctx,
        "POST",
        f"{platform}/am/v1/teams",
        bearer=keys["owner"],
        json={"name": f"acc asst {ctx.nonce}"},
        headers={"Idempotency-Key": idem},
    )
    if personas._ok("create team", surfaces.from_response(resp), 201).get("team_id") != team:
        raise personas.SetupFailed("create team: unexpected team id")
    for label in ("member", "removed"):
        personas.add_member(
            ctx, platform, team, keys["owner"], users[label], keys[label], f"add {label}"
        )
    return {**keys, "removed_id": users["removed"]}, team


def _seed_corpus(ctx: Ctx, platform: str, key: str, team: str) -> str:
    """Upload and parse one note in ``team``; return the id of the team dataset it landed in."""
    note = f"Facilities note {ctx.nonce}: the loading dock reopens in March.".encode()
    doc_id = _upload(
        ctx, platform, key, f"acc-{ctx.nonce}-facilities.txt", base64.b64encode(note).decode(), team
    )
    if _parse_all(ctx, platform, key, team, [doc_id]) != 1:
        raise personas.SetupFailed("parse note: not DONE")
    listed = personas._ok(
        "list team documents",
        surfaces.rpc(ctx, platform, key, "list_documents", {"workspace_id": team}),
        200,
    )
    if not listed.get("dataset_id"):
        raise personas.SetupFailed("list team documents: no dataset_id")
    return listed["dataset_id"]


@contextmanager
def _platform(
    ctx: Ctx, env: Mapping[str, str], overrides: Mapping[str, str], *, llm: bool
) -> Iterator[str]:
    base = {**env, **overrides}
    if llm:
        base["AGENTS_MEMORY_RECALL_MODEL"] = env["AM_ACCEPT_LLM_MODEL"]
    proc, url = stack.boot_platform(ctx, base, llm=llm)
    try:
        yield url
    finally:
        stack.stop(proc)


def _ask(ctx: Ctx, url: str, key: str, body: Mapping, idem: str | None, *, held: int) -> dict:
    """One agent message, charged from ``usage`` (or ``held`` worst-case calls when it is missing)."""
    resp = kit.http(
        ctx,
        "POST",
        f"{url}/am/v1/agent/messages",
        bearer=key,
        json=dict(body),
        headers={"Idempotency-Key": idem} if idem else None,
    )
    answer = surfaces.from_response(resp)
    usage = answer["body"].get("usage")
    if not isinstance(usage, Mapping):
        usage = {"model_calls": held}
    ctx.budget.charge(usage, held=held, missing_tokens=held * TOKENS_PER_CALL)
    return answer


def _facts(answer: Mapping) -> dict:
    facts = {k: answer[k] for k in ("status", "code") if answer[k] is not None}
    reason = ((answer["body"].get("error") or {}).get("details") or {}).get("reason")
    if reason:
        facts["reason"] = str(reason)
    usage = answer["body"].get("usage")
    if isinstance(usage, Mapping):
        facts["model_calls"] = int(usage.get("model_calls", 0))
    return facts


def _memory_leg(
    ctx: Ctx, env: Mapping[str, str], keys: Mapping[str, str], team: str, owner_url: str
) -> bool:
    if not reserve_or_fail(ctx, "assistant.memory", 0):
        return False
    msg = {
        "thread_id": f"acc-{ctx.nonce}-memory",
        "message": "acceptance memory ping",
        "workspace_id": team,
    }
    with _platform(ctx, env, {"AGENTS_MEMORY_AGENT_MODE": "memory"}, llm=False) as url:
        first = _ask(ctx, url, keys["member"], msg, f"acc-{ctx.nonce}-mem", held=0)
        again = _ask(ctx, url, keys["member"], msg, f"acc-{ctx.nonce}-mem", held=0)
        b1, b2 = first["body"], again["body"]
        check(
            ctx,
            "assistant.memory",
            first["status"] == 200
            and b1.get("engine") == "memory-slice"
            and b1.get("replayed") is False,
            **_facts(first),
        )
        check(
            ctx,
            "assistant.memory.replay",
            again["status"] == 200
            and b2.get("replayed") is True
            and bool(b1.get("memory_id"))
            and b2.get("memory_id") == b1.get("memory_id"),
            **_facts(again),
        )
        removed_msg = {**msg, "message": "removed member plan"}
        before = _ask(ctx, url, keys["removed"], removed_msg, f"acc-{ctx.nonce}-rem", held=0)
        check(ctx, "assistant.memory.removed_before", before["status"] == 200, **_facts(before))
        resp = kit.http(
            ctx,
            "DELETE",
            f"{owner_url}/am/v1/teams/{team}/members/{keys['removed_id']}",
            bearer=keys["owner"],
        )
        if resp.status_code != 204:
            raise personas.SetupFailed(f"remove member: status={resp.status_code}")
        after = _ask(ctx, url, keys["removed"], removed_msg, f"acc-{ctx.nonce}-rem", held=0)
        check(
            ctx,
            "assistant.memory.removed_replay",
            not envelope_problems(after["status"], after["body"], code=WNA, status_expected=404)
            and "removed member plan" not in str(after["body"]),
            **_facts(after),
        )
    return True


def _llm_legs(
    ctx: Ctx, env: Mapping[str, str], keys: Mapping[str, str], team: str, dataset: str
) -> bool:
    thread = f"acc-{ctx.nonce}-llm"
    msg = {
        "thread_id": thread,
        "workspace_id": team,
        "message": "According to the team document, when does the loading dock reopen? "
        "Answer in one sentence and cite the passage.",
    }
    with _platform(ctx, env, {"AGENTS_MEMORY_AGENT_MODE": "llm"}, llm=True) as url:
        if not reserve_or_fail(ctx, "assistant.llm.cite", 4):
            return False
        cite = _ask(ctx, url, keys["member"], msg, f"acc-{ctx.nonce}-cite", held=4)
        body = cite["body"]
        refs = set(re.findall(r"\[(C\d+)\]", str(body.get("reply", ""))))
        cited = {c.get("reference") for c in body.get("citations") or [] if isinstance(c, Mapping)}
        calls = int((body.get("usage") or {}).get("model_calls", 0))
        check(
            ctx,
            "assistant.llm.cite",
            cite["status"] == 200
            and body.get("engine") == "langgraph"
            and refs <= cited
            and 1 <= calls <= 4,
            corpus_refs=len(refs),
            **_facts(cite),
        )
        # Agent retrieval runs through the workspace index: every corpus citation is the team's dataset.
        passages = [
            c
            for c in body.get("citations") or []
            if isinstance(c, Mapping) and str(c.get("reference", "")).startswith("C")
        ]
        own = sum(c.get("dataset_id") == dataset for c in passages)
        check(
            ctx,
            "assistant.llm.retrieval",
            cite["status"] == 200 and bool(passages) and own == len(passages),
            corpus_citations=len(passages),
            own_dataset=own,
            dataset_id=dataset,
        )

        if not reserve_or_fail(ctx, "assistant.llm.replay", 0):
            return False
        again = _ask(ctx, url, keys["member"], msg, f"acc-{ctx.nonce}-cite", held=0)
        check(
            ctx,
            "assistant.llm.replay",
            again["status"] == 200
            and again["body"].get("replayed") is True
            and bool(body.get("reply"))
            and again["body"].get("reply") == body.get("reply")
            and (again["body"].get("usage") or {}).get("model_calls") == 0,
            **_facts(again),
        )

        if not reserve_or_fail(ctx, "assistant.llm.template", 4):
            return False
        made = surfaces.rpc(
            ctx,
            url,
            keys["owner"],
            "create_prompt_template",
            {
                "name": f"acc-{ctx.nonce}",
                "prompt": "Answer in one short sentence.",
                "workspace_id": team,
            },
        )
        template_id = personas._ok("create template", made, 200)["template_id"]
        used = _ask(
            ctx,
            url,
            keys["member"],
            {**msg, "prompt_template_id": template_id},
            f"acc-{ctx.nonce}-tpl",
            held=4,
        )
        check(
            ctx,
            "assistant.llm.template",
            used["status"] == 200 and bool(used["body"].get("reply")),
            **_facts(used),
        )
        # The outsider names the team template from its own workspace: 404 before any model call.
        stranger = _ask(
            ctx,
            url,
            keys["outsider"],
            {"thread_id": thread, "message": msg["message"], "prompt_template_id": template_id},
            None,
            held=0,
        )
        check(
            ctx,
            "assistant.llm.template.outsider",
            stranger["status"] == 404 and "usage" not in stranger["body"],
            **_facts(stranger),
        )
    return True


def _deadline_leg(ctx: Ctx, env: Mapping[str, str], keys: Mapping[str, str], team: str) -> bool:
    if not reserve_or_fail(ctx, "assistant.llm.deadline", 4):
        return False
    thread = f"acc-{ctx.nonce}-deadline"
    with _platform(
        ctx,
        env,
        {"AGENTS_MEMORY_AGENT_MODE": "llm", "AGENTS_MEMORY_AGENT_DEADLINE_S": "1"},
        llm=True,
    ) as url:
        late = _ask(
            ctx,
            url,
            keys["member"],
            {"thread_id": thread, "message": LONG_ANSWER, "workspace_id": team},
            f"acc-{ctx.nonce}-late",
            held=4,
        )
        rows = surfaces.rpc(
            ctx,
            url,
            keys["member"],
            "recall_memory",
            {"namespace": "agent", "thread_id": thread, "workspace_id": team},
        )
    reason = ((late["body"].get("error") or {}).get("details") or {}).get("reason")
    written = len(rows["body"].get("memories") or [])
    check(
        ctx,
        "assistant.llm.deadline",
        not envelope_problems(
            late["status"], late["body"], code="MODEL_UNAVAILABLE", status_expected=503
        )
        and reason == "timeout"
        and rows["status"] == 200
        and written == 0,
        memories=written,
        **_facts(late),
    )
    return True


def _ragflow_down_leg(
    ctx: Ctx, env: Mapping[str, str], keys: Mapping[str, str], team: str, live_url: str
) -> bool:
    if not reserve_or_fail(ctx, "assistant.llm.ragflow_down", 1):
        return False
    # The team dataset is bound by the seeded note; confirm it through the live RAGFlow first:
    # without a binding the outage reads as DATASET_UNAVAILABLE.
    bound = surfaces.rpc(ctx, live_url, keys["member"], "list_documents", {"workspace_id": team})
    if personas._ok("bind team dataset", bound, 200).get(
        "warnings"
    ):  # a degraded answer warns (0.3.0)
        raise personas.SetupFailed("bind team dataset: degraded")
    closed = f"http://127.0.0.1:{stack.free_port()}"  # nothing listens: a real closed port
    with _platform(
        ctx, env, {"AGENTS_MEMORY_AGENT_MODE": "llm", "RAGFLOW_BASE_URL": closed}, llm=True
    ) as url:
        out = _ask(
            ctx,
            url,
            keys["member"],
            {
                "thread_id": f"acc-{ctx.nonce}-down",
                "workspace_id": team,
                "message": "Say hello in one sentence.",
            },
            f"acc-{ctx.nonce}-down",
            held=1,
        )
    body = out["body"]
    codes = [w.get("code") for w in body.get("warnings") or [] if isinstance(w, Mapping)]
    corpus = [c for c in body.get("citations") or [] if str(c.get("reference", "")).startswith("C")]
    check(
        ctx,
        "assistant.llm.ragflow_down",
        out["status"] == 200
        and codes[:1] == ["RAGFLOW_UNAVAILABLE"]
        and bool(body.get("reply"))
        and not corpus,
        warning=str(codes[0] if codes else ""),
        **_facts(out),
    )
    return True


def run(ctx: Ctx, env: Mapping[str, str], urls: Mapping[str, str]) -> dict:
    keys, team = _setup(ctx, env, urls["platform"])
    dataset = _seed_corpus(ctx, urls["platform"], keys["owner"], team)
    legs = (
        lambda: _memory_leg(ctx, env, keys, team, urls["platform"]),
        lambda: _llm_legs(ctx, env, keys, team, dataset),
        lambda: _deadline_leg(ctx, env, keys, team),
        lambda: _ragflow_down_leg(ctx, env, keys, team, urls["platform"]),
    )
    ran = 0
    for leg in legs:
        if not leg():  # an exhausted budget stops the scenario
            break
        ran += 1
    return {"team_id": team, "legs": ran}
