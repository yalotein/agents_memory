"""Orchestrator HTTP plane for ``am``: credentials, HTTP helpers, prompt verbs."""

from __future__ import annotations

import argparse
import json
import os
import stat
import uuid
from pathlib import Path
from typing import Any

import httpx

from extensions.auth.apikey import AuthError

from ..errors import MemoryError, MemoryErrorCode

ORCHESTRATOR_URL_ENV = "AGENTS_MEMORY_ORCHESTRATOR_URL"
ORCHESTRATOR_URL_DEFAULT = "http://127.0.0.1:8009"
CREDENTIALS_PATH_ENV = "AGENTS_MEMORY_CREDENTIALS"


def _orchestrator_url() -> str:
    return os.environ.get(ORCHESTRATOR_URL_ENV, ORCHESTRATOR_URL_DEFAULT).rstrip("/")


def _credentials_path() -> Path:
    override = os.environ.get(CREDENTIALS_PATH_ENV)
    if override:
        return Path(override)
    return Path.home() / ".config" / "agents_memory" / "credentials.json"


def _http_post(url: str, body: dict, *, bearer: str | None = None) -> dict:
    headers = {"Content-Type": "application/json"}
    if bearer:
        headers["Authorization"] = f"Bearer {bearer}"
    resp = httpx.post(url, json=body, headers=headers, timeout=15.0)
    return _raise_or_json(resp)


def _http_get(url: str, *, bearer: str | None = None) -> dict:
    headers = {}
    if bearer:
        headers["Authorization"] = f"Bearer {bearer}"
    resp = httpx.get(url, headers=headers, timeout=15.0)
    return _raise_or_json(resp)


def _http_delete(url: str, *, bearer: str | None = None) -> dict:
    headers = {}
    if bearer:
        headers["Authorization"] = f"Bearer {bearer}"
    resp = httpx.delete(url, headers=headers, timeout=15.0)
    return _raise_or_json(resp)


def _http_put(url: str, body: dict, *, bearer: str | None = None) -> dict:
    headers = {"Content-Type": "application/json"}
    if bearer:
        headers["Authorization"] = f"Bearer {bearer}"
    resp = httpx.put(url, json=body, headers=headers, timeout=15.0)
    return _raise_or_json(resp)


def _prompt_template_id(value: str) -> str:
    try:
        return str(uuid.UUID(value))
    except (ValueError, TypeError, AttributeError) as exc:
        raise MemoryError(
            message="template_id must be a UUID",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": "template_id"},
        ) from exc


def _print_prompt_result(result: dict, *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    elif "templates" in result:
        for row in result["templates"]:
            print(f"{row['template_id']}\t{row['scope']}\t{row['name']}")
        if not result["templates"]:
            print("No prompt templates.")
    else:
        print(f"{result.get('template_id', '')} {result.get('name', '')}".strip())


def _cmd_prompts_list(args: argparse.Namespace) -> int:
    base, bearer = _remote_team_admin_context(args, "prompts list", actor_fields=())
    _print_prompt_result(_http_get(f"{base}/prompt-templates", bearer=bearer), as_json=args.json)
    return 0


def _cmd_prompts_create(args: argparse.Namespace) -> int:
    base, bearer = _remote_team_admin_context(args, "prompts create", actor_fields=())
    result = _http_post(
        f"{base}/prompt-templates", {"name": args.name, "prompt": args.prompt}, bearer=bearer
    )
    _print_prompt_result(result, as_json=args.json)
    return 0


def _cmd_prompts_update(args: argparse.Namespace) -> int:
    base, bearer = _remote_team_admin_context(args, "prompts update", actor_fields=())
    template_id = _prompt_template_id(args.template_id)
    result = _http_put(
        f"{base}/prompt-templates/{template_id}",
        {"name": args.name, "prompt": args.prompt},
        bearer=bearer,
    )
    _print_prompt_result(result, as_json=args.json)
    return 0


def _cmd_prompts_delete(args: argparse.Namespace) -> int:
    base, bearer = _remote_team_admin_context(args, "prompts delete", actor_fields=())
    template_id = _prompt_template_id(args.template_id)
    result = _http_delete(f"{base}/prompt-templates/{template_id}", bearer=bearer)
    _print_prompt_result(result, as_json=args.json)
    return 0


def _raise_or_json(resp: httpx.Response) -> dict:
    if resp.status_code >= 400:
        detail = _extract_error(resp)
        if resp.status_code in (401, 403):
            raise AuthError(detail, reason="unknown")
        raise MemoryError(
            message=detail,
            code=(
                MemoryErrorCode.MEMORY_STORE_UNAVAILABLE
                if resp.status_code >= 500
                else MemoryErrorCode.VALIDATION_ERROR
            ),
        )
    if not resp.content:
        return {}
    return resp.json()


def _extract_error(resp: httpx.Response) -> str:
    try:
        data: Any = resp.json()
    except Exception:
        return f"http {resp.status_code}"
    if isinstance(data, dict):
        err = data.get("error")
        if isinstance(err, dict):
            msg = err.get("message") or err.get("detail")
            if msg:
                return str(msg)
        detail = data.get("detail")
        if detail:
            return str(detail)
    return f"http {resp.status_code}"


def _save_credentials(creds: dict) -> Path:
    path = _credentials_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    # Atomic write: stage to a sibling .tmp, fsync, then os.replace(). A crash
    # mid-write leaves the previous file (if any) intact, never a half-written
    # credentials blob.
    tmp = path.with_suffix(path.suffix + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, stat.S_IRUSR | stat.S_IWUSR)
    # os.fdopen takes ownership of fd and closes it when the `with` exits.
    with os.fdopen(fd, "w") as fh:
        fh.write(json.dumps(creds, indent=2, sort_keys=True))
        fh.flush()
        try:
            os.fsync(fh.fileno())
        except OSError:
            # fsync is best-effort — some filesystems (tmpfs, some CI runners)
            # don't support it. The rename below is still atomic.
            pass
    os.replace(tmp, path)
    # replace() preserves the source file's mode; belt-and-braces.
    os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    return path


def _load_credentials() -> dict:
    path = _credentials_path()
    if not path.is_file():
        raise MemoryError(
            message="no saved credentials — run `am login` first",
            code=MemoryErrorCode.UNAUTHORIZED,
        )
    return json.loads(path.read_text())


def _remote_team_admin_context(
    args: argparse.Namespace,
    verb: str,
    *,
    actor_fields: tuple[str, ...] = ("by",),
) -> tuple[str, str]:
    """Return the configured API URL and logged-in bearer for remote admin."""
    for field in actor_fields:
        if getattr(args, field, None) is not None:
            flag = "--" + field.replace("_", "-")
            raise MemoryError(
                message=f"{flag} is only accepted with `am {verb} --local`; remote actor comes from login",
                code=MemoryErrorCode.VALIDATION_ERROR,
                details={"field": field},
            )
    credentials = _load_credentials()
    access_token = credentials.get("access_token")
    if not access_token:
        raise MemoryError(
            message="no access_token in credentials — run `am login`",
            code=MemoryErrorCode.UNAUTHORIZED,
        )
    return credentials.get("orchestrator_url") or _orchestrator_url(), access_token
