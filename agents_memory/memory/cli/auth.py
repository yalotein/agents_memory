"""Profiles, the credential chain, ``am auth login|logout`` and ``am workspaces use`` (P4-9).

Profiles live in ``~/.config/agents_memory/config.toml`` as ``[profiles.<name>]``
tables of strings (``mode``, ``url``, ``workspace``, ``identity``) and never hold
a secret. Built-ins: ``default`` (api) and ``local`` (in process); any other name
is a new api profile until it is saved. Keys and sessions live in
``credentials.json`` next to it (mode 0600, keyed by profile;
``AGENTS_MEMORY_CREDENTIALS`` overrides the path).

Credential precedence (api mode): ``--api-key-stdin``, ``AGENTS_MEMORY_API_KEY``,
the keyring entry named by ``AGENTS_MEMORY_KEY_ALIAS``, the profile key, then the
profile session (8 h, no refresh: an expired one is no credential, so
the platform's 401 asks for ``am auth login`` again).
"""

from __future__ import annotations

import argparse
import json
import os
import stat
import sys
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from ..error_catalog import error_body
from ..errors import MemoryError, MemoryErrorCode
from ..keyring import KEY_ALIAS_ENV, KEYRING_PATH_ENV, Keyring
from ..server import API_KEY_ENV
from . import remote
from .admin_users import _read_password
from .messages import t
from .printers import CliError, Ctx, print_result

BUILTIN_MODES = {"default": "api", "local": "local"}
_FIELDS = ("mode", "url", "workspace", "identity")
_CLI_KEY_LABEL = "am-cli"


@dataclass(frozen=True)
class Profile:
    name: str
    mode: Literal["api", "local"]
    url: str  # api mode; default $AGENTS_MEMORY_ORCHESTRATOR_URL or http://127.0.0.1:8009
    workspace: str | None
    identity: str | None  # local mode default for --as


@dataclass(frozen=True)
class Credential:
    kind: Literal["key", "session"]
    secret: str
    source: Literal["stdin", "argv", "env", "keyring", "profile_key", "profile_session"]


def _config_dir() -> Path:
    return Path.home() / ".config" / "agents_memory"


def _config_path() -> Path:
    return _config_dir() / "config.toml"


def _credentials_path() -> Path:
    return Path(os.environ.get(remote.CREDENTIALS_PATH_ENV) or _config_dir() / "credentials.json")


def _read_profiles() -> dict:
    path = _config_path()
    if not path.is_file():
        return {}
    try:
        profiles = tomllib.loads(path.read_text(encoding="utf-8")).get("profiles", {})
    except tomllib.TOMLDecodeError as exc:
        raise MemoryError(
            f"{path} is not valid TOML",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"path": str(path)},
        ) from exc
    return profiles if isinstance(profiles, dict) else {}


def load_profile(name: str) -> Profile:
    """The built-in profile ``name`` (or a new api one) with the config file's fields on top."""
    saved = _read_profiles().get(name)
    saved = saved if isinstance(saved, dict) else {}
    mode = saved.get("mode") or BUILTIN_MODES.get(name, "api")
    if mode not in ("api", "local"):
        raise MemoryError(
            f"profile {name!r} has mode {mode!r}; use 'api' or 'local'",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": "mode", "profile": name},
        )
    return Profile(
        name=name,
        mode=mode,
        url=str(saved.get("url") or remote._orchestrator_url()).rstrip("/"),
        workspace=saved.get("workspace") or None,
        identity=saved.get("identity") or None,
    )


def save_profile(profile: Profile) -> Path:
    """Write ``profile`` as ``[profiles.<name>]``, keeping the other profiles' string fields."""
    profiles = _read_profiles()
    profiles[profile.name] = {f: getattr(profile, f) for f in _FIELDS if getattr(profile, f)}
    lines: list[str] = []
    for name, table in profiles.items():
        # JSON strings are valid TOML basic strings, so json.dumps quotes names and values.
        lines += ["", f"[profiles.{json.dumps(name)}]"]
        lines += [f"{k} = {json.dumps(v)}" for k, v in table.items() if isinstance(v, str)]
    path = _config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines).lstrip() + "\n", encoding="utf-8")
    return path


def _load_store() -> dict:
    """``{profile: {api_key, key_id, session, session_expires_at, email, user_id}}``."""
    path = _credentials_path()
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(
        data.get("key_id"), str
    ):  # the 0.1 single-login file: its key now belongs to "default"
        return {
            "default": {
                k: data[k] for k in ("api_key", "key_id", "email", "user_id") if data.get(k)
            }
        }
    return data


def saved_key_id(profile: str) -> str | None:
    """The key id saved for ``profile`` (for the logout confirmation), or ``None``."""
    return (_load_store().get(profile) or {}).get("key_id")


def _save_store(store: dict) -> None:
    """Atomic 0600 write (stage, fsync, ``os.replace``); an empty store removes the file."""
    path = _credentials_path()
    if not store:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, stat.S_IRUSR | stat.S_IWUSR)
    with os.fdopen(fd, "w") as fh:
        fh.write(json.dumps(store, indent=2, sort_keys=True))
        fh.flush()
        try:
            os.fsync(fh.fileno())
        except OSError:
            pass  # best-effort on filesystems without fsync; the rename is still atomic
    os.replace(tmp, path)
    os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)


def _expired(expires_at: str | None) -> bool:
    try:
        return datetime.fromisoformat(str(expires_at)) <= datetime.now(UTC)
    except (TypeError, ValueError):  # missing, malformed or naive: treat as expired
        return True


def resolve_credential(
    args: argparse.Namespace, env: Mapping[str, str], profile: Profile
) -> Credential | None:
    """The first credential in the precedence chain (module docstring), or ``None``."""
    if getattr(args, "api_key_stdin", False):
        secret = sys.stdin.readline().strip()
        if not secret:
            raise MemoryError(
                "--api-key-stdin read an empty line",
                code=MemoryErrorCode.VALIDATION_ERROR,
                details={"field": "api_key_stdin"},
            )
        return Credential("key", secret, "stdin")
    if env.get(API_KEY_ENV):
        return Credential("key", env[API_KEY_ENV], "env")
    alias = env.get(KEY_ALIAS_ENV)
    if alias:
        path = env.get(KEYRING_PATH_ENV)
        if path:
            return Credential("key", Keyring.from_file(path).resolve(alias), "keyring")
        raise MemoryError(
            f"{KEY_ALIAS_ENV} needs AGENTS_MEMORY_KEYRING",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"fields": [{"field": KEY_ALIAS_ENV, "reason": "keyring_unset"}]},
        )
    saved = _load_store().get(profile.name) or {}
    if saved.get("api_key"):
        return Credential("key", saved["api_key"], "profile_key")
    if saved.get("session") and not _expired(saved.get("session_expires_at")):
        return Credential("session", saved["session"], "profile_session")
    return None


def active_profile(args: argparse.Namespace, env: Mapping[str, str]) -> Profile:
    """``--profile``, then ``$AM_PROFILE``, then ``default``."""
    return load_profile(getattr(args, "profile", None) or env.get("AM_PROFILE") or "default")


_WORKSPACE_ENVS_DIFFER = {
    "en": "warning: AGENTS_MEMORY_WORKSPACE_ID ({used}) and AM_WORKSPACE ({other}) differ; using {used}.",
    "zh": "警告：AGENTS_MEMORY_WORKSPACE_ID（{used}）与 AM_WORKSPACE（{other}）不同；使用 {used}。",
}


def chosen_workspace(
    args: argparse.Namespace, env: Mapping[str, str], profile: Profile, lang: str = "en"
) -> str | None:
    """``--workspace``, ``$AGENTS_MEMORY_WORKSPACE_ID``, ``$AM_WORKSPACE``, then the profile's;
    ``None`` = personal. The Skill driver reads the same two names (MIFC-10); two different
    values warn, since the older ``$AM_WORKSPACE`` used to win."""
    flag, primary, legacy = (
        getattr(args, "workspace", None),
        env.get("AGENTS_MEMORY_WORKSPACE_ID"),
        env.get("AM_WORKSPACE"),
    )
    if not flag and primary and legacy and primary != legacy:
        print(
            _WORKSPACE_ENVS_DIFFER["zh" if lang == "zh" else "en"].format(
                used=primary, other=legacy
            ),
            file=sys.stderr,
        )
    return flag or primary or legacy or profile.workspace


def resolve_profile_and_workspace(
    args: argparse.Namespace, env: Mapping[str, str]
) -> tuple[Profile, str]:
    profile = active_profile(args, env)
    return profile, chosen_workspace(args, env, profile) or "personal"


# --------------------------------------------------------------------------- #
# Commands                                                                     #
# --------------------------------------------------------------------------- #

_SIGNED_IN = {
    "en": "Signed in as {email}. Access key {key_id} saved to profile {profile}.",
    "zh": "已登录为 {email}。访问密钥 {key_id} 已保存到配置 {profile}。",
}
_SIGNED_OUT = {"en": "Signed out of profile {profile}.", "zh": "已退出配置 {profile}。"}
_NOT_REVOKED = {
    "en": "warning: the platform did not revoke key {key_id} [{code}]; run `am keys revoke {key_id}` to retry.",
    "zh": "警告：平台未吊销密钥 {key_id} [{code}]；请运行 `am keys revoke {key_id}` 重试。",
}


def _say(table: dict, ctx: Ctx, **values: str) -> str:
    return table["zh" if ctx.lang == "zh" else "en"].format(**values)


def _reusable(saved: dict, user_id: str, ctx: Ctx) -> bool:
    """The saved key still answers ``GET /me`` as this user."""
    if not saved.get("api_key"):
        return False
    try:
        me = remote.call_api("GET", "/me", ctx, bearer=saved["api_key"])
    except CliError:
        return False
    return me.get("user_id") == user_id


def login(args: argparse.Namespace, ctx: Ctx) -> int:
    """Open a native session, reuse the saved key or mint one, and save both; never print a secret."""
    email = (getattr(args, "email", None) or input("Email: ")).strip()
    if not email:
        raise MemoryError(
            "email is required", code=MemoryErrorCode.VALIDATION_ERROR, details={"field": "email"}
        )
    password = _read_password()  # never a flag: argv leaks through shell history and ps
    if not password:
        raise MemoryError(
            "password is required",
            code=MemoryErrorCode.VALIDATION_ERROR,
            details={"field": "password"},
        )
    session = remote.call_api("POST", "/auth/session", ctx, {"email": email, "password": password})
    store = _load_store()
    saved = store.get(ctx.profile) or {}
    reused = _reusable(saved, session["user_id"], ctx)
    if reused:
        key_id, api_key = saved["key_id"], saved["api_key"]
    else:
        host = getattr(args, "host", None) or remote.platform_url(
            ctx
        )  # the platform this key was minted on
        made = remote.call_api(
            "POST",
            "/keys",
            ctx,
            {"label": _CLI_KEY_LABEL, "host": host, "password": password},
            bearer=session["access_token"],
        )
        key_id, api_key = made["key_id"], made["api_key"]
    store[ctx.profile] = {
        "api_key": api_key,
        "key_id": key_id,
        "session": session["access_token"],
        "session_expires_at": session["expires_at"],
        "email": session["email"],
        "user_id": session["user_id"],
    }
    _save_store(store)
    save_profile(load_profile(ctx.profile))
    result = {
        "email": session["email"],
        "user_id": session["user_id"],
        "key_id": key_id,
        "profile": ctx.profile,
        "reused": reused,
    }
    if ctx.json:
        print_result(result, None, ctx)
    else:
        print(_say(_SIGNED_IN, ctx, email=session["email"], key_id=key_id, profile=ctx.profile))
    return 0


def logout(args: argparse.Namespace, ctx: Ctx) -> int:
    """Revoke the profile's key (unless ``--keep-key``) and session, then delete its saved credentials."""
    store = _load_store()
    saved = store.get(ctx.profile)
    if not saved:
        raise MemoryError(
            f"profile {ctx.profile!r} has no saved credentials", code=MemoryErrorCode.UNAUTHORIZED
        )
    if saved.get("key_id") and saved.get("api_key") and not getattr(args, "keep_key", False):
        try:
            remote.call_api("DELETE", f"/keys/{saved['key_id']}", ctx, bearer=saved["api_key"])
        except CliError as exc:  # still clear the host, but say the key may live on
            print(_say(_NOT_REVOKED, ctx, key_id=saved["key_id"], code=str(exc)), file=sys.stderr)
    if saved.get("session") and not _expired(saved.get("session_expires_at")):
        try:
            remote.call_api("DELETE", "/auth/session", ctx, bearer=saved["session"])
        except CliError:
            pass  # the session expires on its own within 8 hours
    store.pop(ctx.profile)
    _save_store(store)
    if ctx.json:
        print_result({"profile": ctx.profile, "signed_out": True}, None, ctx)
    else:
        print(_say(_SIGNED_OUT, ctx, profile=ctx.profile))
    return 0


def use_workspace(args: argparse.Namespace, ctx: Ctx) -> int:
    """Check the id against ``workspaces list``, then save it as the profile's workspace."""
    result = remote.control("workspaces.use", args, ctx)
    save_profile(replace(load_profile(ctx.profile), workspace=result["workspace_id"]))
    print_result({**result, "profile": ctx.profile}, None, ctx)
    return 0


def mint(verb_id: str, args: argparse.Namespace, ctx: Ctx) -> dict:
    """``keys create`` / ``keys rotate`` over the API: the saved session plus the password, asked every time.

    The platform refuses a key here (a key cannot mint keys), so ``am auth login`` must have run.
    """
    saved = _load_store().get(ctx.profile) or {}
    if not saved.get("session") or _expired(saved.get("session_expires_at")):
        raise CliError(error_body("SESSION_REQUIRED"))
    method, path, body = remote.ROUTES[verb_id](args, ctx)
    return remote.call_api(
        method, path, ctx, {**(body or {}), "password": _read_password()}, bearer=saved["session"]
    )


def require_tty_for_plaintext(ctx: Ctx) -> None:
    """``keys create`` / ``keys rotate`` print a plaintext key only to a terminal (or as ``--json``)."""
    if ctx.json or sys.stdout.isatty():
        return
    body = error_body(
        "VALIDATION_ERROR",
        details={"fields": [{"field": "json", "reason": "plaintext_key_needs_tty"}]},
    )
    body["error"]["message"] = "The new key is shown only on a terminal; use --json in scripts."
    body["error"]["message_zh"] = "新密钥只在终端中显示；脚本中请使用 --json。"
    raise CliError(body)


def with_scope(result: dict, ctx: Ctx) -> dict:
    """Human ``keys list``: a ``scope`` column, ``personal`` or ``pinned · <workspace name>``."""
    keys = result.get("keys") or []
    names: dict = {}
    if ctx.mode == "api" and any(k.get("pinned_workspace_id") for k in keys):
        names = {
            t["team_id"]: t.get("name")
            for t in remote.call_api("GET", "/teams", ctx).get("teams", [])
        }
    rows = []
    for key in keys:
        pin = key.pop("pinned_workspace_id", None)
        pinned = f"{t('value.pinned', ctx.lang)} · {names.get(pin) or pin}"
        rows.append({**key, "scope": pinned if pin else t("value.personal", ctx.lang)})
    return {**result, "keys": rows}


HANDLERS = {"auth.login": login, "auth.logout": logout, "workspaces.use": use_workspace}
