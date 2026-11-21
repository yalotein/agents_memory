"""Config, session state and print helpers for ``scripts/interactive_client.py``."""

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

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


