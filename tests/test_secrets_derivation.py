"""secrets.sh derives OPENAI_API_KEY from RAGFLOW_LLM_API_KEY when needed.

G5: a host without its own OpenAI key must not carry a duplicate line in
secrets.env — sourcing the script fills the variable from the OpenRouter key.
A real OPENAI_API_KEY always wins. The test sources a scratch copy of the
script in a sandbox directory (SECRETS_ENV override, no ragflow/ tree so the
render step is a no-op) and compares fingerprints, never values.
"""

from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "secrets.sh"


def _fp(value: str) -> str:
    return hashlib.sha1(value.encode()).hexdigest()[:8]


def _source_with(env_file: Path) -> dict[str, str]:
    sandbox = env_file.parent
    (sandbox / "scripts").mkdir(exist_ok=True)
    (sandbox / "scripts" / "secrets.sh").write_text(SCRIPT.read_text())
    out = subprocess.run(
        [
            "sh",
            "-c",
            (
                'cd "$0" && SECRETS_ENV="$0/secrets.env" . ./scripts/secrets.sh >/dev/null 2>&1; '
                'printf "%s\\n%s\\n" "${RAGFLOW_LLM_API_KEY:-}" "${OPENAI_API_KEY:-}"'
            ),
            str(sandbox),
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    lines = out.stdout.splitlines()
    assert len(lines) == 2, out.stderr[-300:]
    return {"ragflow": lines[0], "openai": lines[1]}


def _scratch(tmp_path: Path, body: str) -> Path:
    env = tmp_path / "secrets.env"
    env.write_text(body)
    return env


def test_openai_key_derived_when_missing(tmp_path):
    env = _scratch(
        tmp_path,
        "RAGFLOW_LLM_API_KEY=sk-or-real-abc123\nRAGFLOW_LLM_BASE_URL=https://openrouter.ai/api/v1\n",
    )
    got = _source_with(env)
    assert got["openai"] == "sk-or-real-abc123", "unset OPENAI_API_KEY must fall back to RAGFLOW_LLM_API_KEY"
    assert _fp(got["openai"]) == _fp(got["ragflow"])


def test_openai_key_derived_when_placeholder(tmp_path):
    env = _scratch(
        tmp_path,
        "RAGFLOW_LLM_API_KEY=sk-or-real-abc123\nOPENAI_API_KEY=your-openai-api-key-here\n",
    )
    got = _source_with(env)
    assert got["openai"] == "sk-or-real-abc123"


def test_real_openai_key_wins(tmp_path):
    env = _scratch(
        tmp_path,
        "RAGFLOW_LLM_API_KEY=sk-or-real-abc123\nOPENAI_API_KEY=sk-openai-real-xyz789\n",
    )
    got = _source_with(env)
    assert got["openai"] == "sk-openai-real-xyz789"
    assert _fp(got["openai"]) != _fp(got["ragflow"])


def test_no_derivation_without_llm_key(tmp_path):
    env = _scratch(tmp_path, "RAGFLOW_LLM_API_KEY=\n")
    got = _source_with(env)
    assert got["openai"] == ""


def _source_moderator(env_file: Path) -> dict[str, str]:
    sandbox = env_file.parent
    (sandbox / "scripts").mkdir(exist_ok=True)
    (sandbox / "scripts" / "secrets.sh").write_text(SCRIPT.read_text())
    out = subprocess.run(
        [
            "sh",
            "-c",
            (
                'cd "$0" && SECRETS_ENV="$0/secrets.env" . ./scripts/secrets.sh >/dev/null 2>&1; '
                'printf "%s\n%s\n%s\n" "${MODERATOR_LLM_PROVIDER:-}" "${MODERATOR_LLM_MODEL:-}" "${MODERATOR_LLM_API_KEY:-}"'
            ),
            str(sandbox),
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    lines = out.stdout.splitlines()
    assert len(lines) == 3, out.stderr[-300:]
    return dict(zip(("provider", "model", "key"), lines))


def test_moderator_knobs_default_to_the_openrouter_choice(tmp_path):
    env = _scratch(
        tmp_path,
        "RAGFLOW_LLM_API_KEY=sk-or-real-abc123\nOPENROUTER_CHAT_MODEL=openai/gpt-6-luna\n",
    )
    got = _source_moderator(env)
    assert got == {
        "provider": "openrouter",
        "model": "openai/gpt-6-luna",
        "key": "sk-or-real-abc123",
    }


def test_explicit_moderator_knobs_win(tmp_path):
    env = _scratch(
        tmp_path,
        "RAGFLOW_LLM_API_KEY=sk-or-real-abc123\nOPENROUTER_CHAT_MODEL=openai/gpt-6-luna\n"
        "MODERATOR_LLM_PROVIDER=anthropic\nMODERATOR_LLM_MODEL=claude-3-5-haiku\nMODERATOR_LLM_API_KEY=sk-ant-real\n",
    )
    got = _source_moderator(env)
    assert got == {"provider": "anthropic", "model": "claude-3-5-haiku", "key": "sk-ant-real"}
