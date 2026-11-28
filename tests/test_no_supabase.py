"""P5-2 (owner decision 7): identity is native; GoTrue and Supabase are gone."""

import importlib.util
import re
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[1]
AUTH = "agents_memory.platform.auth"


@pytest.fixture
def app_client():
    from agents_memory.platform.app import create_app

    with TestClient(create_app()) as client:
        yield client


@pytest.mark.parametrize("mod", ["gotrue", "jwt_verify", "provisioning"])
def test_gotrue_modules_are_gone(mod):
    assert importlib.util.find_spec(f"{AUTH}.{mod}") is None


def test_root_refresh_is_gone(app_client):
    assert app_client.post("/refresh", json={}).status_code == 404


def test_other_bearers_are_401_without_a_network_call(app_client):
    r = app_client.get(
        "/am/v1/me", headers={"Authorization": "Bearer eyJhbGciOiJIUzI1NiJ9.e30.sig"}
    )
    assert r.status_code == 401 and r.json()["error"]["code"] == "UNAUTHORIZED"


def test_no_supabase_reference_outside_history():
    out = subprocess.run(
        [
            "git",
            "grep",
            "-n",
            "-i",
            "-E",
            "gotrue|supabase|jwt_verify",
            "--",
            ".",
            ":!ragflow",
            ":!docs/changelogs",
            ":!docs/review",
            ":!docs/plans",
            ":!docs/issues",
            ":!docs/learning",
            ":!docs/usage/20*",
            ":!tests/security",
            ":!scripts/security",
            ":!tests/test_no_supabase.py",
        ],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        check=False,
    )
    # An index that names this test file is not a Supabase reference.
    hits = [
        line
        for line in out.stdout.splitlines()
        if re.search(
            "gotrue|supabase|jwt_verify", line.replace("test_no_supabase.py", ""), re.IGNORECASE
        )
    ]
    assert hits == []
