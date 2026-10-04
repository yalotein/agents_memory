#!/usr/bin/env python3
"""Interactive multi-agent test client.

Manually exercise the multi-agent dialogue: simulates a real "proposal
discussion" scenario where you chat with several agents and they consult each
other over A2A.

Prerequisites — start the test fleet first:
    docker compose -f docker-compose.test.yml up -d --build

And load the A2A fleet keys (fail-fast exit 2 without them):
    ./scripts/gen_secrets.sh
    source scripts/secrets.sh

Run:
    python scripts/interactive_test.py

Commands:
    /help           - show help
    /agents         - list all agents
    /skills         - list all available skills
    /log            - show/hide logs
    /trace          - show/hide trace IDs
    /save           - save the current session
    /load <file>    - load a session
    /exit           - quit

Example interaction:
    > Hello, I want to test the multi-agent system
    [Agent Alpha] Hi! I'm Alpha, I can help you...
    [Trace: trace-abc123]

    > What does Beta think?
    [Agent Alpha] Let me ask Beta...
    [Trace: trace-abc123] [A2A Call] Alpha -> Beta: ask_opinion
    [Agent Beta] I think this question needs consideration...
"""

import asyncio
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

# ============== Config ==============

AGENTS = {
    "agent_alpha": {"name": "Alpha", "url": "http://localhost:8010"},
    "agent_beta": {"name": "Beta", "url": "http://localhost:8011"},
    "agent_gamma": {"name": "Gamma", "url": "http://localhost:8012"},
}

A2A_KEY_ENV_VARS = {
    "agent_alpha": "A2A_ALPHA_KEY",
    "agent_beta": "A2A_BETA_KEY",
    "agent_gamma": "A2A_GAMMA_KEY",
}

API_KEYS = {
    agent_id: os.environ.get(env_var, "")
    for agent_id, env_var in A2A_KEY_ENV_VARS.items()
}

COLORS = {
    "user": "\033[94m",  # blue
    "alpha": "\033[92m",  # green
    "beta": "\033[93m",  # yellow
    "gamma": "\033[95m",  # magenta
    "system": "\033[96m",  # cyan
    "error": "\033[91m",  # red
    "reset": "\033[0m",
}


def missing_fleet_keys() -> list[str]:
    """Env vars that are unset or still CHANGEME placeholders."""
    return [
        env_var
        for env_var in A2A_KEY_ENV_VARS.values()
        if not os.environ.get(env_var) or "CHANGEME" in os.environ[env_var]
    ]


# ============== State management ==============


class TestSession:
    """Test session state."""

    def __init__(self):
        self.current_agent = "agent_alpha"
        self.session_id = f"session-{int(datetime.now(UTC).timestamp())}"
        self.trace_id = None
        self.show_log = True
        self.show_trace = True
        self.history: list[dict[str, Any]] = []
        self.save_path = Path(__file__).parent.parent / "test_sessions"

    def add_message(self, role: str, content: str, agent_id: str | None = None):
        """Append a message to the history."""
        self.history.append(
            {
                "role": role,
                "content": content,
                "agent_id": agent_id,
                "timestamp": datetime.now(UTC).isoformat(),
            }
        )

    def save(self, filename: str | None = None):
        """Save the session to disk."""
        if filename is None:
            filename = f"session_{datetime.now(UTC).strftime('%Y%m%d_%H%M%S')}.json"

        self.save_path.mkdir(parents=True, exist_ok=True)
        filepath = self.save_path / filename

        with open(filepath, "w") as f:
            json.dump(
                {
                    "session_id": self.session_id,
                    "current_agent": self.current_agent,
                    "history": self.history,
                    "created_at": datetime.now(UTC).isoformat(),
                },
                f,
                indent=2,
                ensure_ascii=False,
            )

        return filepath

    def load(self, filename: str):
        """Load a session from disk."""
        filepath = self.save_path / filename
        if not filepath.exists():
            print(f"{COLORS['error']}File not found: {filepath}{COLORS['reset']}")
            return False

        with open(filepath) as f:
            data = json.load(f)
            self.session_id = data.get("session_id", self.session_id)
            self.current_agent = data.get("current_agent", self.current_agent)
            self.history = data.get("history", [])

        return True


session = TestSession()

# ============== Helpers ==============


def print_colored(text: str, color: str = "reset"):
    """Print text in the given color."""
    color_code = COLORS.get(color, COLORS["reset"])
    print(f"{color_code}{text}{COLORS['reset']}")


def log(message: str, level: str = "INFO"):
    """Print a log line when logging is enabled."""
    if session.show_log:
        timestamp = datetime.now(UTC).strftime("%H:%M:%S")
        print_colored(f"  [{timestamp}] [{level}] {message}", "system")


def get_agent_color(agent_id: str) -> str:
    """Map an agent id to its color name."""
    return agent_id.replace("agent_", "")


# ============== Agent communication ==============


async def chat_with_agent(agent_id: str, message: str) -> str | None:
    """Chat with a single agent."""
    url = f"{AGENTS[agent_id]['url']}/chat"
    body = {"message": message, "session_id": session.session_id}

    log(f"POST {url}")
    log(f"Body: {message[:50]}...")

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                url,
                json=body,
                headers={"X-Agent-API-Key": API_KEYS[agent_id]},
            )

            if response.status_code == 200:
                data = response.json()
                reply = data.get("reply", "")
                trace = data.get("trace_id")

                if trace and not session.trace_id:
                    session.trace_id = trace

                return reply
            else:
                log(f"Error: HTTP {response.status_code}", "ERROR")
                log(f"Response: {response.text}", "ERROR")
                return None
    except Exception as e:
        log(f"Exception: {e}", "ERROR")
        return None


async def a2a_call(caller: str, callee: str, action: str, params: dict[str, Any]) -> dict | None:
    """Make an A2A call between agents."""
    url = f"{AGENTS[callee]['url']}/a2a/call"

    headers = {
        "X-Agent-API-Key": API_KEYS[caller],
        "X-Request-ID": f"req-{int(datetime.now(UTC).timestamp() * 1000)}",
        "X-Caller-Agent": caller,
        "Content-Type": "application/json",
    }
    if session.trace_id:
        headers["X-Trace-ID"] = session.trace_id
    else:
        session.trace_id = f"trace-{int(datetime.now(UTC).timestamp() * 1000)}"

    body = {
        "agent_type": callee,
        "action": action,
        "params": params,
        "context": {"session_id": session.session_id},
    }

    log(f"[A2A] {caller} -> {callee}: {action}")

    if session.show_trace:
        print_colored(
            f"  [Trace: {session.trace_id}] [A2A Call] {caller} -> {callee}: {action}", "system"
        )

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(url, json=body, headers=headers)

            if response.status_code == 200:
                return response.json()
            else:
                log(f"A2A Error: HTTP {response.status_code}", "ERROR")
                return None
    except Exception as e:
        log(f"A2A Exception: {e}", "ERROR")
        return None


async def get_agent_info(agent_id: str) -> dict | None:
    """Fetch an agent's health/info payload."""
    url = f"{AGENTS[agent_id]['url']}/health"

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(url)
            if response.status_code == 200:
                return response.json()
    except Exception as e:
        log(f"Health probe failed for {agent_id}: {e}", "WARNING")
    return None


async def list_agents(agent_id: str | None = None) -> list[dict]:
    """List agents: from one agent's registry, or locally with health checks."""
    results = []

    if agent_id:
        url = f"{AGENTS[agent_id]['url']}/a2a/agents"
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.get(url)
                if response.status_code == 200:
                    data = response.json()
                    for aid, info in data.get("agents", {}).items():
                        results.append(
                            {
                                "id": aid,
                                "name": info.get("name", aid),
                                "capabilities": info.get("capabilities", []),
                            }
                        )
        except Exception as e:
            log(f"Agent list failed for {aid}: {e}", "WARNING")
    else:
        # From local config
        for aid, info in AGENTS.items():
            health = await get_agent_info(aid)
            results.append(
                {
                    "id": aid,
                    "name": info["name"],
                    "url": info["url"],
                    "health": health is not None,
                    "capabilities": health.get("capabilities", []) if health else [],
                }
            )

    return results


async def list_skills(agent_id: str) -> list[dict]:
    """List an agent's skills."""
    url = f"{AGENTS[agent_id]['url']}/a2a/skills"

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(url)
            if response.status_code == 200:
                data = response.json()
                return data.get("skills", [])
    except Exception as e:
        log(f"Skill list failed for {agent_id}: {e}", "WARNING")
    return []


# ============== Command handling ==============


async def process_command(cmd: str) -> bool:
    """Process a slash command; return False to exit the REPL."""
    parts = cmd.strip().split()
    command = parts[0].lower()

    if command == "/help":
        print_colored(
            """
Available commands:
  /help           - show help
  /agents         - list all agents
  /skills [agent] - list skills (optionally for a specific agent)
  /switch <agent> - switch the current agent
  /log            - show/hide logs
  /trace          - show/hide trace IDs
  /save [file]    - save the current session
  /load <file>    - load a session
  /history        - show the conversation history
  /clear          - clear the screen
  /exit           - quit

Usage:
  Type a message to chat with the current agent
  Mentioning another agent's name triggers an A2A consultation
        """,
            "system",
        )
        return True

    elif command == "/agents":
        agents = await list_agents()
        print_colored("\nAvailable agents:", "system")
        for agent in agents:
            health = "✓" if agent.get("health", True) else "✗"
            print_colored(
                f"  {health} {agent['id']}: {agent['name']}", get_agent_color(agent["id"])
            )
            if agent.get("capabilities"):
                print_colored(f"      Skills: {', '.join(agent['capabilities'])}", "system")
        print()
        return True

    elif command == "/skills":
        target = parts[1] if len(parts) > 1 else session.current_agent
        skills = await list_skills(target)
        print_colored(f"\nSkills of {AGENTS[target]['name']}:", "system")
        for skill in skills:
            print_colored(f"  • {skill['name']}: {skill['description']}", get_agent_color(target))
            params = skill.get("parameters", {})
            if params:
                print_colored(f"      Parameters: {params}", "system")
        print()
        return True

    elif command == "/switch":
        if len(parts) < 2:
            print_colored("Usage: /switch <agent_id>", "error")
            return True
        target = parts[1]
        if target not in AGENTS:
            print_colored(f"Unknown agent: {target}", "error")
            return True
        session.current_agent = target
        print_colored(f"Switched to {AGENTS[target]['name']} ({target})", get_agent_color(target))
        return True

    elif command == "/log":
        session.show_log = not session.show_log
        print_colored(f"Logging: {'enabled' if session.show_log else 'disabled'}", "system")
        return True

    elif command == "/trace":
        session.show_trace = not session.show_trace
        print_colored(f"Trace ID display: {'enabled' if session.show_trace else 'disabled'}", "system")
        return True

    elif command == "/save":
        filename = parts[1] if len(parts) > 1 else None
        filepath = session.save(filename)
        print_colored(f"Session saved to: {filepath}", "system")
        return True

    elif command == "/load":
        if len(parts) < 2:
            print_colored("Usage: /load <filename>", "error")
            return True
        if session.load(parts[1]):
            print_colored(f"Session loaded: {parts[1]}", "system")
            # Show the history
            for msg in session.history:
                role = msg.get("role", "unknown")
                content = msg.get("content", "")
                agent_id = msg.get("agent_id", "")
                if role == "user":
                    print_colored(f"[You] {content}", "user")
                else:
                    print_colored(
                        f"[{AGENTS[agent_id]['name']}] {content}", get_agent_color(agent_id)
                    )
        return True

    elif command == "/history":
        print_colored("\nConversation history:", "system")
        for i, msg in enumerate(session.history):
            role = msg.get("role", "unknown")
            content = msg.get("content", "")
            print(f"{i + 1}. [{role}] {content[:100]}...")
        print()
        return True

    elif command == "/clear":
        print("\033c", end="")
        return True

    elif command == "/exit":
        return False

    return False


async def process_message(message: str):
    """Process a user message."""
    # Decide whether another agent should be consulted
    message_lower = message.lower()
    target_agent = None

    for agent_id, agent_info in AGENTS.items():
        if agent_info["name"].lower() in message_lower and agent_id != session.current_agent:
            target_agent = agent_id
            break

    if target_agent:
        # Consult another agent over A2A
        print_colored(
            f"[{AGENTS[session.current_agent]['name']}] Let me ask "
            f"{AGENTS[target_agent]['name']}...",
            get_agent_color(session.current_agent),
        )

        result = await a2a_call(
            session.current_agent, target_agent, "ask_opinion", {"question": message}
        )

        if result and result.get("status") == "success":
            reply = result.get("data", {}).get("opinion", "")
            print_colored(
                f"[{AGENTS[target_agent]['name']}] {reply}", get_agent_color(target_agent)
            )
            session.add_message("assistant", reply, target_agent)
        else:
            print_colored(f"Asking {AGENTS[target_agent]['name']} failed", "error")
    else:
        # Direct chat with the current agent
        reply = await chat_with_agent(session.current_agent, message)
        if reply:
            print_colored(
                f"[{AGENTS[session.current_agent]['name']}] {reply}",
                get_agent_color(session.current_agent),
            )
            session.add_message("assistant", reply, session.current_agent)
        else:
            print_colored("No reply received", "error")

    session.add_message("user", message)


# ============== Main program ==============


async def main():
    """Main loop."""
    print_colored("#" * 60, "system")
    print_colored("# Interactive multi-agent test client", "system")
    print_colored("#" * 60, "system")
    print()
    print_colored(
        f"Current agent: {AGENTS[session.current_agent]['name']} ({session.current_agent})",
        get_agent_color(session.current_agent),
    )
    print_colored(f"Session ID: {session.session_id}", "system")
    print_colored("Type /help for help", "system")
    print()

    # Check agent connectivity
    print_colored("Checking agent connectivity...", "system")
    for agent_id, info in AGENTS.items():
        health = await get_agent_info(agent_id)
        status = "✓" if health else "✗"
        color = get_agent_color(agent_id) if health else "error"
        print_colored(f"  {status} {agent_id}: {info['name']}", color)
    print()

    # Main loop
    while True:
        try:
            user_input = input("> ").strip()

            if not user_input:
                continue

            if user_input.startswith("/"):
                should_continue = await process_command(user_input)
                if not should_continue:
                    break
            else:
                await process_message(user_input)

        except KeyboardInterrupt:
            print_colored("\nInterrupted", "error")
            break
        except EOFError:
            break

    # Save on exit
    print_colored("\nSaving session...", "system")
    session.save()
    print_colored("Bye!", "system")


if __name__ == "__main__":
    # Fail fast (exit 2) before any fleet traffic when the A2A keys are unset
    # or still CHANGEME placeholders — otherwise every authenticated call
    # fails with 401 and no hint why.
    missing = missing_fleet_keys()
    if missing:
        print(
            "Missing or placeholder A2A fleet keys: "
            + ", ".join(missing)
            + ".\nBootstrap them with ./scripts/gen_secrets.sh, then load with "
            "`source scripts/secrets.sh`.",
            file=sys.stderr,
        )
        sys.exit(2)
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nBye!")
        sys.exit(0)
