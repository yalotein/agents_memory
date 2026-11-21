#!/usr/bin/env python3
"""Interactive terminal client for chatting with the agent.

Usage:
    export SUPABASE_USER_JWT="your_jwt_token"
    python scripts/chat_with_agent.py [--session-id ID | --new-session]

Session continuity: the client sends a ``session_id`` with every message to the
backend ``/agent`` endpoint, and the orchestrator scopes memory per thread. The
``session_id`` sent here IS the backend ``thread_id`` (alias contract per M4) —
reusing the same id resumes the same memory thread. The last session id is
persisted at ``~/.config/agents_memory/session.json`` (mode 0600, beside
``credentials.json``), so consecutive runs in the same shell share one session.
``--session-id`` adopts a given id; ``--new-session`` rotates to a fresh one.

Importing this module is side-effect free: everything runs inside ``main()``.
"""

from __future__ import annotations

import argparse
import json
import os
import stat
import sys
import uuid
from pathlib import Path

import requests

# Config
BASE_URL = os.getenv("AGENT_URL", "http://127.0.0.1:8009").rstrip("/")

# Session store convention mirrors extensions/memory/cli/remote.py (credentials.json):
# ~/.config/agents_memory/, mode 0600, env override for tests/tools. Resolved
# per call (not at import) so HOME changes are honored.
SESSION_PATH_ENV = "AGENTS_MEMORY_SESSION"

# Colors
GREEN = "\033[92m"
BLUE = "\033[94m"
YELLOW = "\033[93m"
RED = "\033[91m"
RESET = "\033[0m"


def _session_store_path() -> Path:
    override = os.environ.get(SESSION_PATH_ENV)
    if override:
        return Path(override)
    return Path.home() / ".config" / "agents_memory" / "session.json"


def load_session_id(path: Path | None = None) -> str | None:
    """Return the persisted session id, or None if no store exists yet."""
    path = path or _session_store_path()
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    session_id = data.get("session_id")
    return session_id if isinstance(session_id, str) and session_id else None


def save_session_id(session_id: str, path: Path | None = None) -> Path:
    """Persist the session id at mode 0600 (atomic-ish write, cli.py style)."""
    path = path or _session_store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, stat.S_IRUSR | stat.S_IWUSR)
    with os.fdopen(fd, "w") as fh:
        fh.write(json.dumps({"session_id": session_id}, indent=2) + "\n")
        fh.flush()
        try:
            os.fsync(fh.fileno())
        except OSError:
            # fsync is best-effort — the rename below is still atomic.
            pass
    os.replace(tmp, path)
    os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    return path


def resolve_session_id(args: argparse.Namespace) -> str:
    """Pick the active session id: --new-session > --session-id > resume > mint."""
    if args.new_session:
        session_id = str(uuid.uuid4())
        save_session_id(session_id)
        return session_id
    if args.session_id:
        save_session_id(args.session_id)
        return args.session_id
    session_id = load_session_id()
    if not session_id:
        session_id = str(uuid.uuid4())
        save_session_id(session_id)
    return session_id


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Interactive client for the memory agent.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--session-id",
        help="Resume (and persist) this session id; aliases the backend thread_id.",
    )
    group.add_argument(
        "--new-session",
        action="store_true",
        help="Rotate to a fresh session id and persist it.",
    )
    return parser


def resolve_jwt() -> str:
    """Resolve the short-lived user access token (never stored in secrets.env).

    Resolution order: SUPABASE_USER_JWT env -> legacy JWT env ->
    ~/.supabase_jwt file -> interactive prompt.
    """
    jwt = os.getenv("SUPABASE_USER_JWT") or os.getenv("JWT") or ""
    if not jwt:
        jwt_file = os.path.expanduser("~/.supabase_jwt")
        if os.path.exists(jwt_file):
            with open(jwt_file) as fh:
                jwt = fh.read().strip()

    if not jwt:
        print("No Supabase user access token found. Choose one:")
        print("  python scripts/supabase_login.py   # writes ~/.supabase_jwt")
        print('  export SUPABASE_USER_JWT="<token>"')
        print("\nor paste it here:")
        jwt = input("SUPABASE_USER_JWT: ").strip()

    if not jwt:
        print("SUPABASE_USER_JWT must not be empty")
        sys.exit(1)
    return jwt


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    jwt = resolve_jwt()

    # session_id == thread_id: the orchestrator scopes memory per thread, so
    # reusing this id across runs is what makes memory persist for the user.
    session_id = resolve_session_id(args)

    print(f"{GREEN}╔══════════════════════════════════════╗{RESET}")
    print(f"{GREEN}║     RAGFlow Agent Chat Client       ║{RESET}")
    print(f"{GREEN}╚══════════════════════════════════════╝{RESET}")
    print(f"\nSession ID: {session_id[:12]}... (== backend thread_id)")
    print(f"Agent URL: {BASE_URL}")
    print("\nType 'quit' or 'exit' to leave\n")

    while True:
        try:
            user_input = input(f"{BLUE}You:{RESET} ").strip()

            if not user_input:
                continue

            if user_input.lower() in ["quit", "exit", "q"]:
                print(f"{YELLOW}Bye!{RESET}")
                break

            # Send the request
            try:
                response = requests.post(
                    f"{BASE_URL}/agent",
                    headers={"Authorization": f"Bearer {jwt}"},
                    json={"message": user_input, "session_id": session_id},
                    timeout=120,
                )

                if response.status_code == 200:
                    result = response.json()

                    # Current backend: the /agent endpoint returns, after auth +
                    # tenant resolution, the orchestrator slice body {response,
                    # recalled[], thread_id, ...}; the old placeholder returned
                    # {status, note, echo}. Handle all shapes.
                    if "answer" in result:
                        answer = result.get("answer") or "No answer"
                        print(f"{GREEN}Agent:{RESET} {answer}")
                        trace = result.get("trace", "")
                        if trace:
                            print(f"{YELLOW}[Trace]{RESET} {trace[:100]}...")
                    elif "response" in result:
                        print(f"{GREEN}Agent:{RESET} {result.get('response')}")
                        recalled = result.get("recalled") or []
                        if recalled:
                            print(f"{YELLOW}[Recalled {len(recalled)}]{RESET}")
                    else:
                        status = result.get("status", "ok")
                        note = result.get("note", "")
                        echo = result.get("echo", "")
                        print(f"{GREEN}Agent[{status}]:{RESET} {echo}")
                        if note:
                            print(f"{YELLOW}[Note]{RESET} {note}")
                elif response.status_code == 401:
                    print(f"{RED}Unauthorized (401): token missing, invalid, or expired.{RESET}")
                    print("Log in again: python scripts/supabase_login.py")
                else:
                    print(f"{RED}Error: HTTP {response.status_code}{RESET}")
                    print(response.text)

            except requests.Timeout:
                print(f"{RED}Request timed out{RESET}")
            except Exception as e:
                print(f"{RED}Request failed: {e}{RESET}")

        except KeyboardInterrupt:
            print(f"\n{YELLOW}Bye!{RESET}")
            break
        except EOFError:
            break

    return 0


if __name__ == "__main__":
    sys.exit(main())
