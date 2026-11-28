"""Acceptance-suite primitives: run context, budget, write-ahead registry, checks and evidence.

Evidence holds codes, counts and ids only. ``python -m scripts.acceptance.kit --scan <run_dir>``
re-runs the redaction scan over a finished run.
"""

from __future__ import annotations

import argparse
import json as _json
import os
import re
import secrets as _secrets
import subprocess
import sys
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[2]
PERSONA_RE = re.compile(r"^acc\.[0-9a-f]{12}\.(owner|member|removed|outsider)$")
TEAM_RE = re.compile(
    r"^team_[0-9a-f]{32}$"
)  # never a personal tenant, so a missing team row sweeps nothing foreign
DATASET_ROW_RE = re.compile(
    r"^(team_[0-9a-f]{32})::ds::[0-9a-f]{12}$"
)  # a named scope_datasets key (0017)
SECRET_NAME_RE = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|DSN")
REDACTION_PATTERNS = {
    "am_key": re.compile(r"sk_am_[A-Za-z0-9_-]{16,}"),
    "ragflow_token": re.compile(r"ragflow-[A-Za-z0-9_-]{32,}"),
    "bearer": re.compile(r"Bearer\s+[A-Za-z0-9._~+/=-]{8,}"),
    "jwt": re.compile(r"eyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+"),
    "am_session": re.compile(r"ams_[A-Za-z0-9_-]{20,}"),
    "am_link_token": re.compile(r"amt_[A-Za-z0-9_-]{20,}"),
}
MIN_SECRET_LEN = 8  # shorter values would match ordinary evidence text


class ForeignTenant(Exception):
    """A registry entry or sweep target that this run did not create."""


class Budget:
    """Hard cap on model calls (reserved before a call), soft cap on tokens (charged after)."""

    def __init__(self, max_model_calls: int, max_tokens: int) -> None:
        self.max_model_calls = max_model_calls
        self.max_tokens = max_tokens
        self._calls = 0
        self._tokens = 0
        self._held = 0

    def reserve(self, calls: int) -> bool:
        if self._calls + self._held + calls > self.max_model_calls:
            return False
        self._held += calls
        return True

    def charge(self, usage: Mapping[str, int], *, held: int, missing_tokens: int) -> None:
        self._held = max(0, self._held - held)
        self._calls += int(usage.get("model_calls", 0))
        if "prompt_tokens" in usage or "completion_tokens" in usage:
            self._tokens += int(usage.get("prompt_tokens", 0)) + int(
                usage.get("completion_tokens", 0)
            )
        else:
            self._tokens += missing_tokens

    @property
    def exhausted(self) -> bool:
        return self._calls > self.max_model_calls or self._tokens > self.max_tokens

    @property
    def used(self) -> dict[str, int]:
        return {"model_calls": self._calls, "tokens": self._tokens}


def started_at(pid: int) -> str:
    """The process start time as ``ps`` prints it; empty when the pid is gone."""
    out = subprocess.run(
        ["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True, check=False
    )
    return out.stdout.strip()


def _write_private(path: Path, text: str) -> None:
    """Write ``text`` with mode 0600, fsync it, then atomically replace ``path``."""
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as out:
        out.write(text)
        out.flush()
        os.fsync(out.fileno())
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


class Registry:
    """Write-ahead list of everything this run creates; an entry is on disk before its create."""

    def __init__(self, path: Path, data: dict) -> None:
        self.path = path
        self._data = data

    @classmethod
    def open(cls, run_dir: Path, nonce: str, *, runner: int | None = None) -> Registry:
        """The run's registry; a new one records ``runner`` (the runner's pid) and its start time."""
        path = Path(run_dir) / "registry.json"
        if path.exists():
            data = _json.loads(path.read_text())
            if data.get("nonce") != nonce:
                raise ForeignTenant("registry.json belongs to another run")
            return cls(path, data)
        reg = cls(
            path,
            {
                "nonce": nonce,
                "users": [],
                "teams": [],
                "documents": [],
                "content_ids": [],
                "processes": [],
                "dataset_rows": [],
            },
        )
        if runner is not None:
            reg._data["runner"] = {"pid": runner, "started": started_at(runner)}
        reg._save()
        return reg

    def running(self) -> bool:
        """True while the process that started this run is still alive (same pid, same start time)."""
        runner = self._data.get("runner") or {}
        return bool(runner.get("started")) and started_at(runner["pid"]) == runner["started"]

    def _save(self) -> None:
        _write_private(self.path, _json.dumps(self._data, sort_keys=True))

    def _add(self, key: str, value: Any) -> None:
        if value not in self._data.setdefault(key, []):
            self._data[key].append(value)
            self._save()

    def add_user(self, user_id: str) -> None:
        if not PERSONA_RE.match(user_id) or user_id.split(".")[1] != self._data["nonce"]:
            raise ForeignTenant("user id is not a persona of this run")
        self._add("users", user_id)

    def add_team(self, team_id: str) -> None:
        if not TEAM_RE.match(team_id):
            raise ForeignTenant("team id is not a team tenant")
        self._add("teams", team_id)

    def add_dataset_row(self, scope_id: str) -> None:
        """A ``scope_datasets`` row seeded through the owner DSN (never RAGFlow) in a registered team."""
        m = DATASET_ROW_RE.match(scope_id)
        if not m or m.group(1) not in self._data["teams"]:
            raise ForeignTenant("dataset row is not a named dataset of a team of this run")
        self._add("dataset_rows", scope_id)

    def dataset_rows(self) -> list[str]:
        return list(self._data.get("dataset_rows", []))

    def add_document(self, dataset_id: str, document_id: str) -> None:
        self._add("documents", [dataset_id, document_id])

    def add_process(self, name: str, pid: int, started: str) -> None:
        """A child this run started; ``started`` (``ps -o lstart``) guards against pid reuse."""
        self._data.setdefault("processes", []).append(
            {"name": name, "pid": pid, "started": started}
        )
        self._save()

    def add_ragflow_user(self, user_id: str) -> None:
        """A retired tenant's RAGFlow user, so residue can look for its ``ragflow_<user id>`` index."""
        self._add("ragflow_users", user_id)

    def ragflow_users(self) -> list[str]:
        return list(self._data.get("ragflow_users", []))

    def processes(self) -> list[dict]:
        return list(self._data.get("processes", []))

    def add_content_ids(self, ids: Iterable[str]) -> None:
        new = [i for i in ids if i not in self._data["content_ids"]]
        if new:
            self._data["content_ids"].extend(new)
            self._save()

    def tenants(self) -> list[str]:
        return list(self._data["users"])

    def teams(self) -> list[str]:
        return list(self._data["teams"])

    def documents(self) -> list[tuple[str, str]]:
        return [(d, doc) for d, doc in self._data["documents"]]

    def content_ids(self) -> list[str]:
        return list(self._data["content_ids"])


@dataclass
class Ctx:
    nonce: str
    run_id: str
    run_dir: Path
    budget: Budget
    registry: Registry
    secrets: set[str] = field(default_factory=set)
    checks: list[dict] = field(default_factory=list)
    request_ids: list[str] = field(
        default_factory=list
    )  # every platform answer's id, in order (release.faults)

    @classmethod
    def new(cls, *, evidence_dir: Path, budget: Budget) -> Ctx:
        nonce = _secrets.token_hex(6)
        run_id = f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{nonce}"
        evidence_dir = Path(evidence_dir)
        evidence_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        run_dir = evidence_dir / run_id
        run_dir.mkdir(mode=0o700)
        os.chmod(run_dir, 0o700)
        return cls(
            nonce, run_id, run_dir, budget, Registry.open(run_dir, nonce, runner=os.getpid())
        )


def check(ctx: Ctx, check_id: str, ok: bool, **facts: int | str | bool) -> bool:
    """Record one check; facts are codes, counts and ids only."""
    ctx.checks.append({"id": check_id, "ok": bool(ok), **facts})
    return bool(ok)


def envelope_problems(status: int, body: Mapping, *, code: str, status_expected: int) -> list[str]:
    """Differences between a response and the catalog error envelope for ``code``."""
    from agents_memory.memory.error_catalog import CATALOG

    problems = []
    if status != status_expected:
        problems.append(f"status {status} != {status_expected}")
    err = body.get("error") if isinstance(body, Mapping) else None
    if not isinstance(err, Mapping):
        return [*problems, "no error object"]
    if err.get("code") != code:
        problems.append(f"code {err.get('code')} != {code}")
    row = CATALOG.get(code)
    if row is None:
        problems.append(f"{code} is not a catalog code")
    elif err.get("message_zh") != row["zh"]:
        problems.append("message_zh differs from the catalog")
    if not isinstance(err.get("message"), str) or not err.get("message"):
        problems.append("message missing")
    if not err.get("request_id"):
        problems.append("request_id missing")
    if not isinstance(err.get("details"), Mapping):
        problems.append("details is not an object")
    return problems


def http(
    ctx: Ctx,
    method: str,
    url: str,
    *,
    bearer: str | None = None,
    cookies: Mapping | None = None,
    json: Any = None,
    headers: Mapping | None = None,
) -> httpx.Response:
    """One request; retries once on a platform-limiter 429 (Retry-After <= 5), never on /am/v1/auth/*."""
    hdrs = dict(headers or {})
    if bearer:
        hdrs["Authorization"] = f"Bearer {bearer}"
    for attempt in (0, 1):
        resp = httpx.request(
            method, url, headers=hdrs, cookies=dict(cookies or {}), json=json, timeout=60
        )
        saw(ctx, resp.headers.get("X-Request-ID"))
        retry_after = resp.headers.get("Retry-After", "")
        if (
            attempt
            or resp.status_code != 429
            or "/am/v1/auth/" in url
            or not retry_after.isdigit()
            or int(retry_after) > 5
        ):
            return resp
        time.sleep(int(retry_after))
    return resp


def saw(ctx: Ctx, request_id: Any) -> None:
    """Note a request id the platform answered with, so a provider fault it logged counts for the scenario."""
    if (
        isinstance(request_id, str) and request_id and request_id != "-"
    ):  # "-": logged outside any request
        ctx.request_ids.append(request_id)


def secret_values_from(env: Mapping[str, str]) -> set[str]:
    """Values of variables whose name says they are secret."""
    return {v for k, v in env.items() if v and SECRET_NAME_RE.search(k)}


def redaction_hits(path: Path, secret_values: Iterable[str]) -> list[dict]:
    """Secret-shaped strings in a file, or in ``evidence.json`` and ``*.log`` of a run dir.

    A hit is ``{kind, file, offset}``; the matched text is never reported.
    """
    path = Path(path)
    files = [path] if path.is_file() else sorted([path / "evidence.json", *path.glob("*.log")])
    values = sorted({v for v in secret_values if len(v) >= MIN_SECRET_LEN})
    hits = []
    for f in files:
        if not f.is_file():
            continue
        text = f.read_text(errors="replace")
        for kind, pattern in REDACTION_PATTERNS.items():
            hits += [
                {"kind": kind, "file": f.name, "offset": m.start()} for m in pattern.finditer(text)
            ]
        for value in values:
            at = text.find(value)
            if at >= 0:
                hits.append({"kind": "secret_value", "file": f.name, "offset": at})
    return hits


def write_evidence(
    ctx: Ctx, *, residue: dict[str, int], scenarios: dict[str, dict], kept: bool = False
) -> Path:
    """Write ``<run_dir>/evidence.json`` (0600) and point ``<evidence_dir>/latest`` at the run."""
    path = ctx.run_dir / "evidence.json"
    budget = ctx.budget
    _write_private(
        path,
        _json.dumps(
            {
                "run_id": ctx.run_id,
                "budget": {
                    "used": budget.used,
                    "max_model_calls": budget.max_model_calls,
                    "max_tokens": budget.max_tokens,
                    "exhausted": budget.exhausted,
                },
                "residue": residue,
                "kept": kept,
                "scenarios": scenarios,
                "checks": ctx.checks,
            },
            indent=2,
            sort_keys=True,
        ),
    )
    latest = ctx.run_dir.parent / "latest"
    tmp = ctx.run_dir.parent / f".latest-{ctx.nonce}"
    if tmp.is_symlink():
        tmp.unlink()
    os.symlink(ctx.run_dir.name, tmp)
    os.replace(tmp, latest)
    return path


def assert_loopback_qa(dsn: str, variable: str) -> None:
    """Raise unless ``dsn`` is loopback and names a qa/test database (test policy plugin rule)."""
    try:
        url = make_url(dsn)
    except Exception as exc:  # any parse failure is the same refusal
        raise RuntimeError(f"{variable} is not a valid SQLAlchemy URL") from exc
    if url.host not in {"localhost", "127.0.0.1", "::1"}:
        raise RuntimeError(f"{variable} must point to loopback")
    if not re.search(r"(?:^|[_-])(qa|test)(?:$|[_-])", url.database or "", re.IGNORECASE):
        raise RuntimeError(f"{variable} must use a database named with qa/test")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m scripts.acceptance.kit")
    parser.add_argument("--scan", type=Path, required=True, metavar="RUN_DIR")
    args = parser.parse_args(argv)
    from scripts.acceptance.stack import read_secrets

    hits = redaction_hits(args.scan, secret_values_from(read_secrets(ROOT / "secrets.env")))
    if not hits:
        print("redaction ok")
        return 0
    print("redaction hits: " + ", ".join(sorted({h["kind"] for h in hits})))
    return 1


if __name__ == "__main__":
    sys.exit(main())
