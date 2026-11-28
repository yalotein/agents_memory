"""Live acceptance suite runner: ``bash scripts/acceptance/run.sh [flags]``.

A scenario module ``scripts.acceptance.scenarios.<name>`` exposes
``run(ctx, env, urls) -> dict``: it records checks with ``kit.check`` and returns
counts/ids for the evidence. It passes when it raises nothing and records at least
one check, all ok. A missing module is reported ``not_built``.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

from scripts.acceptance import cleanup, kit, release, stack

SCENARIOS = (
    "personas",
    "repros",
    "documents",
    "investigations",
    "assistant",
    "a2a",
    "retention",
    "login",
    "tenancy",
    "datasets",
)
# An entry "A|B" is satisfied by either name.
REQUIRES: dict[str, tuple[str, ...]] = {
    "personas": ("AGENTS_MEMORY_DSN", "AGENTS_MEMORY_MIGRATE_DSN"),
    "repros": ("RAGFLOW_API_KEY", "RAGFLOW_BASE_URL"),
    "documents": ("RAGFLOW_API_KEY", "RAGFLOW_BASE_URL"),
    "investigations": ("AGENTS_MEMORY_DSN",),
    "assistant": ("AM_ACCEPT_LLM_MODEL", "OPENAI_API_KEY|RAGFLOW_LLM_API_KEY"),
    "a2a": ("A2A_ALPHA_KEY", "A2A_BETA_KEY", "A2A_GAMMA_KEY", "A2A_WEB_KEY"),
    "retention": ("RAGFLOW_API_KEY", "RAGFLOW_BASE_URL"),
    "login": ("AGENTS_MEMORY_DSN",),
    "tenancy": (
        "RAGFLOW_PROVISIONER_EMAIL",
        "RAGFLOW_PROVISIONER_PASSWORD",
        "AM_RAGFLOW_TOKEN_KEYS",
        "AM_RAGFLOW_TENANT_SALT",
        "RAGFLOW_API_KEY",
    ),
    "datasets": (
        "RAGFLOW_PROVISIONER_EMAIL",
        "RAGFLOW_PROVISIONER_PASSWORD",
        "AM_RAGFLOW_TOKEN_KEYS",
        "AM_RAGFLOW_TENANT_SALT",
        "RAGFLOW_API_KEY",
    ),
}
_TOKENS_PER_CALL = 5_000  # worst-case tokens charged for a call that reports no usage
WORST_CASE: dict[str, dict[str, int]] = {
    name: {
        "model_calls": calls,
        "tokens": calls * _TOKENS_PER_CALL,
        "documents": docs,
        "emails": mails,
    }
    for name, calls, docs, mails in (
        ("personas", 0, 0, 0),
        ("repros", 0, 0, 0),
        ("documents", 0, 2, 0),
        ("investigations", 2, 0, 0),
        ("assistant", 13, 0, 0),
        ("a2a", 0, 0, 0),
        ("retention", 0, 1, 0),
        ("login", 0, 0, 1),
        ("tenancy", 0, 1, 0),
        ("datasets", 0, 2, 0),
    )
}
FLEET_SCENARIOS = frozenset({"a2a"})  # need --fleet up or --fleet existing


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="scripts/acceptance/run.sh", description="Live acceptance suite."
    )
    p.add_argument(
        "--only", default="", help="comma-separated scenarios (personas always runs first)"
    )
    p.add_argument(
        "--dry-run", action="store_true", help="print the read-only plan; no network, no writes"
    )
    p.add_argument("--preflight", action="store_true", help="run the read-only preflight and exit")
    p.add_argument("--require", choices=["all"], help="exit 2 when any scenario is not configured")
    p.add_argument("--fleet", choices=["up", "existing", "off"], default="off")
    p.add_argument("--max-model-calls", type=int, default=20)
    p.add_argument("--max-tokens", type=int, default=80_000)
    p.add_argument("--max-documents", type=int, default=6)
    p.add_argument("--max-emails", type=int, default=1)
    p.add_argument("--evidence-dir", type=Path, default=kit.ROOT / ".acceptance")
    return p


def _selected(args: argparse.Namespace) -> list[str]:
    wanted = {s.strip() for s in args.only.split(",") if s.strip()} or set(SCENARIOS)
    unknown = wanted - set(SCENARIOS)
    if unknown:
        raise SystemExit(f"unknown scenario(s): {', '.join(sorted(unknown))}")
    return [s for s in SCENARIOS if s in wanted or s == "personas"]


def _missing(name: str, env: Mapping[str, str], fleet: str) -> list[str]:
    missing = [r for r in REQUIRES[name] if not any(env.get(n) for n in r.split("|"))]
    if name in FLEET_SCENARIOS and fleet == "off":
        missing.append("--fleet")
    return missing


def plan(argv: list[str], env: Mapping[str, str]) -> dict:
    """The read-only plan: scenarios, which required names are set, and the worst-case spend."""
    args = _parser().parse_args(argv)
    names = _selected(args)
    totals = {
        k: sum(WORST_CASE[n][k] for n in names)
        for k in ("model_calls", "tokens", "documents", "emails")
    }
    return {
        "scenarios": [
            {
                "name": n,
                "requires": list(REQUIRES[n]),
                "missing": _missing(n, env, args.fleet),
                "worst_case": WORST_CASE[n],
            }
            for n in names
        ],
        "requirements": {
            r: any(env.get(n) for n in r.split("|")) for n in names for r in REQUIRES[n]
        },
        "worst_case": totals,
        "limits": {
            "model_calls": args.max_model_calls,
            "tokens": args.max_tokens,
            "documents": args.max_documents,
            "emails": args.max_emails,
        },
        "writes": False,
    }


def exit_code(
    results: dict[str, dict],
    *,
    require_all: bool,
    residue: dict[str, int],
    redaction: list[dict],
    budget_exhausted: bool,
) -> int:
    """0 pass; 1 a failed scenario, residue, a redaction hit or an exhausted budget; 2 missing config."""
    statuses = [r.get("status") for r in results.values()]
    if (
        any(s not in ("pass", "not_configured") for s in statuses)
        or any(residue.values())
        or redaction
        or budget_exhausted
    ):
        return 1
    return 2 if require_all and "not_configured" in statuses else 0


def _load_env() -> dict[str, str]:
    # The shell overrides secrets.env, so a QA DSN exported for this run wins.
    return stack.derive({**stack.read_secrets(kit.ROOT / "secrets.env"), **os.environ})


def _run_scenario(
    ctx: kit.Ctx, name: str, env: Mapping[str, str], urls: Callable[[], dict]
) -> dict:
    try:
        module = importlib.import_module(f"scripts.acceptance.scenarios.{name}")
    except ModuleNotFoundError as exc:
        if exc.name and exc.name.startswith("scripts.acceptance.scenarios"):
            return {"status": "not_built"}
        raise
    start = len(ctx.checks)
    try:
        facts = module.run(ctx, env, urls()) or {}
    except Exception as exc:  # a scenario failure is recorded by type, never message
        return {"status": "fail", "error": type(exc).__name__, "checks": len(ctx.checks) - start}
    mine = ctx.checks[start:]
    ok = bool(mine) and all(c["ok"] for c in mine)
    return {
        **facts,
        "status": "pass" if ok else "fail",
        "checks": len(mine),
        "failed": [c["id"] for c in mine if not c["ok"]],
    }


def _cleanup(ctx: kit.Ctx, env: Mapping[str, str]) -> dict[str, int]:
    """Retire the run's tenants and sweep its registry through the owner DSN, then measure residue; never raises."""
    try:
        engine = cleanup.owner_engine(env)
        try:
            index = cleanup.index_from_env(env)
            try:
                cleanup.retire_tenants(engine, ctx.registry, env)
            except Exception as exc:  # the sweep still runs; a live tenant row stays in residue
                kit.check(ctx, "cleanup.retire_tenants", False, error=type(exc).__name__)
            cleanup.sweep(engine, ctx.registry, index)
            return cleanup.residue(engine, ctx.registry, index, env.get("AM_ACCEPT_ES_URL") or "")
        finally:
            engine.dispose()
    except Exception as exc:  # recorded by type only; residue stays nonzero so the run fails
        kit.check(ctx, "cleanup.sweep", False, error=type(exc).__name__)
        return {"cleanup_failed": 1}


def _run(args: argparse.Namespace, env: dict[str, str]) -> int:
    names = _selected(args)
    selected = "all" if set(names) == set(SCENARIOS) else "partial"
    if args.require == "all":  # before any spend, so a missing name never uses up a release run
        missing = {n: m for n in names if (m := _missing(n, env, args.fleet))}
        if missing:
            print(json.dumps({"not_configured": missing}))
            print(f"ACCEPTANCE FAIL not_configured={len(missing)} selected={selected}")
            return 2
    sha = release.commit() if selected == "all" and args.require == "all" else None
    pre = stack.preflight(env)
    if not pre["ok"]:
        print(json.dumps(pre))
        print(f"ACCEPTANCE FAIL preflight problems={len(pre['problems'])}")
        return 1
    ctx = kit.Ctx.new(
        evidence_dir=args.evidence_dir, budget=kit.Budget(args.max_model_calls, args.max_tokens)
    )
    if sha:  # counted in the QA database before the first scenario, so a killed run still counts
        ledger = release.ledger_engine(env)
        row, past = release.claim(ledger, sha, ctx.run_id)
        if row is None:
            ledger.dispose()
            shutil.rmtree(ctx.run_dir)  # nothing ran; leave no run directory behind
            print(
                f"ACCEPTANCE REFUSED commit={sha[:12]} release={release.verdict(past)}"
                f" attempt={len(past)}/{release.MAX_RUNS}"
            )
            return 1
    ctx.secrets |= kit.secret_values_from(env)
    procs: list[subprocess.Popen] = []
    booted: dict[str, str] = {}
    fleet_started = False
    results: dict[str, dict] = {}
    residue: dict[str, int] = {}

    def urls() -> dict:
        if not booted:
            proc, booted["platform"] = stack.boot_platform(ctx, env)
            procs.append(proc)
            proc, booted["gateway"] = stack.boot_gateway(ctx, booted["platform"], env)
            procs.append(proc)
        return booted

    try:
        env["AM_ACCEPT_FLEET"] = (
            args.fleet
        )  # scenarios read the fleet mode (not a secret, not passed to children)
        if args.fleet == "up" and any(n in FLEET_SCENARIOS for n in names):
            preexisting = stack.fleet_preexisting(env)
            fleet_started = not preexisting and stack.fleet("up", env)
            for name in FLEET_SCENARIOS & set(names):
                if preexisting:  # refused before any change; the running fleet is untouched
                    kit.check(ctx, f"{name}.fleet_preexisting", False)
        for name in names:
            missing = _missing(name, env, args.fleet)
            if missing:
                results[name] = {"status": "not_configured", "missing": missing}
            elif name in FLEET_SCENARIOS and args.fleet == "up" and not fleet_started:
                results[name] = {"status": "fail", "error": "fleet_not_started"}
            else:
                seen = len(ctx.request_ids)
                results[name] = _run_scenario(ctx, name, env, urls)
                if results[name]["status"] != "pass":  # only faults on this scenario's own requests
                    results[name]["faults"] = release.faults(
                        ctx.run_dir,
                        set(ctx.request_ids[seen:]),
                        {*ctx.registry.tenants(), *ctx.registry.teams()},
                    )
    finally:
        for proc in procs:
            stack.stop(proc)
        if fleet_started:
            stack.fleet("down", env)
        # A failed release run keeps its tenants and indexes to inspect; any other run cleans up.
        kept = bool(sha) and any(
            r.get("status") not in ("pass", "not_configured") for r in results.values()
        )
        residue = {} if kept else _cleanup(ctx, env)
        path = kit.write_evidence(ctx, residue=residue, scenarios=results, kept=kept)
        hits = kit.redaction_hits(ctx.run_dir, ctx.secrets)
    code = exit_code(
        results,
        require_all=args.require == "all",
        residue=residue,
        redaction=hits,
        budget_exhausted=ctx.budget.exhausted,
    )
    if hits:
        print("redaction hits: " + ", ".join(sorted({h["kind"] for h in hits})), file=sys.stderr)
    if kept:
        where = (
            ""
            if args.evidence_dir == _parser().get_default("evidence_dir")
            else f" --evidence-dir {args.evidence_dir}"
        )
        print(
            f"kept the run's data; clean up with: .venv/bin/python -m scripts.acceptance.cleanup"
            f" --resume {ctx.run_id}{where}",
            file=sys.stderr,
        )
    rule = "release=none"
    if sha:
        try:
            release.record(
                ledger,
                row,
                release.outcome(
                    results,
                    other_failure=bool(any(residue.values()) or hits or ctx.budget.exhausted),
                ),
            )
            past = release.history(ledger, sha)
        finally:
            ledger.dispose()
        rule = f"release={release.verdict(past)} attempt={len(past)}/{release.MAX_RUNS}"
    used = ctx.budget.used
    shown = (
        os.path.relpath(path.parent, kit.ROOT)
        if path.is_relative_to(kit.ROOT)
        else str(path.parent)
    )
    print(
        f"ACCEPTANCE {'PASS' if code == 0 else 'FAIL'} run={ctx.run_id}"
        f" scenarios={sum(r['status'] == 'pass' for r in results.values())}/{len(names)} selected={selected}"
        f" not_configured={sum(r['status'] == 'not_configured' for r in results.values())}"
        f" checks={len(ctx.checks)} model_calls={used['model_calls']}/{args.max_model_calls}"
        f" tokens={used['tokens']}/{args.max_tokens} residue={'kept' if kept else sum(residue.values())} {rule}"
        f" evidence={shown}"
    )
    return code


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    args = _parser().parse_args(argv)
    env = _load_env()
    if args.dry_run:
        print(json.dumps(plan(argv, env), indent=2))
        return 0
    if args.preflight:
        result = stack.preflight(env)
        print(json.dumps(result))
        return 0 if result["ok"] else 1
    return _run(args, env)


if __name__ == "__main__":
    sys.exit(main())
