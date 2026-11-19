#!/usr/bin/env python3
"""Verify two real model-backed Workbench turns survive a browser refresh.

Reads the existing OpenRouter-compatible credential from the ignored
``secrets.env`` file, writes it only to a mode-0600 temporary Compose env file,
and uses a disposable PostgreSQL project. This makes two billable model calls.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import httpx
from playwright.sync_api import sync_playwright

from scripts.ci.run_workbench_browser_e2e import ROOT, _free_port, _run

MODEL = "openai/gpt-5.4-mini"
KEY_PLACEHOLDERS = ("your-", "changeme", "placeholder", "<your", "xxxx")


def _provider_config() -> tuple[str, str]:
    values: dict[str, str] = {}
    for line in (ROOT / "secrets.env").read_text().splitlines():
        if not line.strip() or line.lstrip().startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        values[name.strip()] = value.strip().strip('"').strip("'")

    openai_key = values.get("OPENAI_API_KEY", "").strip()
    ragflow_key = values.get("RAGFLOW_LLM_API_KEY", "").strip()
    if openai_key and not any(mark in openai_key.lower() for mark in KEY_PLACEHOLDERS):
        key = openai_key
        base = values.get("OPENAI_BASE_URL") or values.get("RAGFLOW_LLM_BASE_URL") or ""
    else:
        key = ragflow_key
        base = values.get("RAGFLOW_LLM_BASE_URL") or values.get("OPENAI_BASE_URL") or ""

    base = base.rstrip("/")
    if not key or not base or urlparse(base).hostname != "openrouter.ai":
        raise RuntimeError("a usable OpenRouter credential and base URL are required")
    response = httpx.get(
        f"{base}/models",
        headers={"Authorization": f"Bearer {key}"},
        timeout=15.0,
    )
    response.raise_for_status()
    data = response.json().get("data", [])
    if not any(isinstance(row, dict) and row.get("id") == MODEL for row in data):
        raise RuntimeError(f"configured OpenRouter account does not list {MODEL}")
    return key, base


def _ask(page, message: str) -> dict:
    page.get_by_role("button", name="Ask the assistant", exact=True).click()
    page.locator('#operation-form [name="message"]').fill(message)
    form = page.locator("#operation-form")
    with page.expect_response(
        lambda response: response.url.endswith("/agent") and response.request.method == "POST",
        timeout=60000,
    ) as response_info:
        form.locator('button[type="submit"]').click()
    response = response_info.value
    payload = response.json()
    if response.status != 200:
        detail = payload.get("detail", "") if isinstance(payload, dict) else ""
        raise RuntimeError(f"model-backed /agent request returned HTTP {response.status}: {detail}")
    return payload


def _wait_for_memory_projection(page, api_key: str) -> dict:
    """Wait until the first turn's authoritative memory reaches RAGFlow."""
    deadline = time.monotonic() + 60
    latest: dict[str, object] = {}
    while time.monotonic() < deadline:
        result = page.evaluate(
            "async apiKey => {"
            "const response = await fetch('/memory/tools/index_projection_stats', {"
            "method: 'POST', headers: {Authorization: `Bearer ${apiKey}`, 'Content-Type': 'application/json'}, body: '{}' });"
            "return {status: response.status, body: await response.json()}; }",
            api_key,
        )
        if result.get("status") != 200:
            raise RuntimeError("could not read Workbench index projection status")
        latest = result.get("body", {})
        if latest.get("failed", 0) or latest.get("dropped", 0):
            raise RuntimeError("first-turn memory index projection failed")
        if latest.get("pending") == 0 and latest.get("succeeded", 0) >= 1:
            return latest
        time.sleep(2)
    raise RuntimeError("first-turn memory did not finish RAGFlow projection within 60 seconds")


def _cleanup_ragflow_dataset(api_key: str, name: str) -> str:
    """Delete and verify the one corpus this isolated run may have created."""
    base = "http://127.0.0.1:9380/api/v1"
    headers = {"Authorization": f"Bearer {api_key}"}
    with httpx.Client(base_url=base, headers=headers, timeout=20.0) as client:
        response = client.get("/datasets", params={"name": name})
        response.raise_for_status()
        payload = response.json()
        if payload.get("code") != 0:
            raise RuntimeError(
                f"could not list the isolated RAGFlow test dataset (HTTP {response.status_code}, code {payload.get('code')})"
            )
        rows = payload.get("data") or []
        ids = [row.get("id") for row in rows if isinstance(row, dict) and row.get("id")]
        if ids:
            deleted = client.request("DELETE", "/datasets", json={"ids": ids, "delete_all": False})
            deleted.raise_for_status()
            if deleted.json().get("code") != 0:
                raise RuntimeError("RAGFlow rejected test dataset cleanup")
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            verify = client.get("/datasets")
            verify.raise_for_status()
            final = verify.json()
            if final.get("code") != 0:
                raise RuntimeError("could not verify RAGFlow test dataset cleanup")
            remaining = [
                row
                for row in final.get("data", [])
                if isinstance(row, dict) and row.get("name") == name
            ]
            if not remaining:
                return "PASS"
            time.sleep(0.5)
        raise RuntimeError("isolated RAGFlow test dataset remains after cleanup")


def main() -> None:
    openrouter_key, base_url = _provider_config()
    project = f"amwbmodel{secrets.token_hex(5)}"
    platform_port = _free_port()
    gateway_port = _free_port()
    while gateway_port == platform_port:
        gateway_port = _free_port()

    ragflow_api_key = os.environ.get("AM_QA_RAGFLOW_API_KEY", "").strip()
    if not ragflow_api_key:
        raise RuntimeError("AM_QA_RAGFLOW_API_KEY must be provided by the QA harness")

    values = {
        "AM_POSTGRES_PASSWORD": secrets.token_urlsafe(32),
        "AM_APP_PASSWORD": secrets.token_urlsafe(32),
        "AM_MIGRATE_PASSWORD": secrets.token_urlsafe(32),
        "AM_AGENT_MODE": "llm",
        "AM_AGENT_API_KEY": openrouter_key,
        "AM_AGENT_BASE_URL": base_url,
        "AM_QA_WORKSPACE_ID": project,
        "AGENTS_MEMORY_AGENT_MODEL": MODEL,
        "AGENTS_MEMORY_RECALL_MODEL": MODEL,
        "SUPABASE_ANON_KEY": "",
        "AM_PLATFORM_SUPABASE_URL": "",
        "RAGFLOW_API_KEY": ragflow_api_key,
        "AM_PLATFORM_RAGFLOW_URL": "http://host.docker.internal:9380",
        "AM_PLATFORM_PORT": str(platform_port),
        "AM_GATEWAY_PORT": str(gateway_port),
        "AM_PLATFORM_BIND": "127.0.0.1",
        "AM_GATEWAY_BIND": "127.0.0.1",
    }
    secret_values = [
        openrouter_key,
        ragflow_api_key,
        values["AM_POSTGRES_PASSWORD"],
        values["AM_APP_PASSWORD"],
        values["AM_MIGRATE_PASSWORD"],
    ]
    compose = [
        "docker",
        "compose",
        "--project-name",
        project,
        "--env-file",
        "ENV_FILE_PLACEHOLDER",
        "-f",
        str(ROOT / "docker-compose.platform.yml"),
    ]
    result: dict[str, object] = {"project": project, "model": MODEL}
    with tempfile.TemporaryDirectory(prefix="am-workbench-model-session-") as temp_dir:
        env_file = Path(temp_dir) / "compose.env"
        env_file.write_text("".join(f"{name}={value}\n" for name, value in values.items()))
        env_file.chmod(0o600)
        compose[5] = str(env_file)
        try:
            _run(
                compose + ["up", "-d", "--build", "--wait", "--wait-timeout", "180"],
                timeout=600,
                secret_values=secret_values,
            )
            runtime_config = _run(
                compose
                + [
                    "exec",
                    "-T",
                    "platform",
                    "python",
                    "-c",
                    "import httpx, os, sys; from urllib.parse import urlparse; from extensions.memory.recall_llm import load_llm_config; from extensions.memory.ragflow_index import RagflowIndex; from extensions.memory.repo import MemoryRepo; c=load_llm_config(); r=httpx.get(c.base_url.rstrip('/')+'/models', headers={'Authorization':'Bearer '+c.api_key}, timeout=15); data=r.json() if r.status_code==200 else {}; rfbase=os.environ['RAGFLOW_BASE_URL'].rstrip('/'); rf=httpx.get(rfbase+'/api/v1/datasets',headers={'Authorization':'Bearer '+os.environ['RAGFLOW_API_KEY']},timeout=15); rfd=rf.json() if rf.status_code==200 else {}; index=RagflowIndex.from_env(bindings=MemoryRepo.from_env()); ds=index.ensure_dataset(sys.argv[1]); print('usable',c.usable,'base_host',urlparse(c.base_url or '').hostname,'model',os.environ.get('AGENTS_MEMORY_AGENT_MODEL'),'provider_status',r.status_code,'target_model_listed',any(m.get('id')=='openai/gpt-5.4-mini' for m in data.get('data',[]) if isinstance(m,dict)),'ragflow_status',rf.status_code,'ragflow_code',rfd.get('code'),'dataset_create',bool(ds))",
                    project,
                ],
                timeout=25,
                secret_values=secret_values,
            )
            if (
                "usable True" not in runtime_config.stdout
                or "provider_status 200" not in runtime_config.stdout
                or "target_model_listed True" not in runtime_config.stdout
                or "ragflow_status 200" not in runtime_config.stdout
                or "ragflow_code 0" not in runtime_config.stdout
                or "dataset_create True" not in runtime_config.stdout
            ):
                raise RuntimeError(
                    "isolated platform did not receive a usable OpenRouter model configuration"
                )

            minted = _run(
                compose
                + [
                    "exec",
                    "-T",
                    "platform",
                    "am",
                    "keys",
                    "mint",
                    "--local",
                    "--identity",
                    project,
                ],
                timeout=30,
                secret_values=secret_values,
            )
            match = re.search(r"sk_am_[A-Za-z0-9_-]{16,}", minted.stdout)
            if not match:
                raise RuntimeError("could not extract disposable Workbench key")
            app_key = match.group(0)
            secret_values.append(app_key)
            chrome = (
                os.environ.get("CHROME_EXECUTABLE")
                or shutil.which("google-chrome")
                or shutil.which("chromium")
            )
            if not chrome:
                raise RuntimeError("Chrome/Chromium executable is unavailable")

            marker = "tea-" + secrets.token_hex(4)
            first_prompt = f"Remember this preference: my favorite tea is {marker}. Confirm in one short sentence."
            second_prompt = (
                "What is my favorite tea? Give its exact name and cite the memory as [M1]."
            )
            page_errors: list[str] = []
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(
                    executable_path=chrome, headless=True, args=["--no-sandbox"]
                )
                page = browser.new_page()
                page.on("pageerror", lambda error: page_errors.append(str(error)))
                page.goto(
                    f"http://127.0.0.1:{gateway_port}/workbench",
                    wait_until="networkidle",
                    timeout=30000,
                )
                page.locator("#access-key").fill(app_key)
                page.get_by_role("button", name="Connect").click()
                page.locator("#workspace").wait_for(state="visible", timeout=15000)

                page.locator('[data-group="assistant"]').click()
                first = _ask(page, first_prompt)
                session_id = first.get("session_id")
                thread_id = first.get("thread_id")
                first_memory = first.get("recorded_memory_id")
                if (
                    not session_id
                    or thread_id != session_id
                    or not first_memory
                    or not first.get("response", "").strip()
                ):
                    raise AssertionError(
                        "first model turn did not return session, thread, memory, and a response"
                    )
                page.wait_for_function(
                    "sessionId => sessionStorage.getItem('amWorkbenchConversationId') === sessionId",
                    arg=session_id,
                    timeout=5000,
                )
                if page.locator('#operation-form [name="session_id"]').input_value() != session_id:
                    raise AssertionError(
                        "Workbench did not retain the session after the first model turn"
                    )
                if (
                    page.evaluate("sessionStorage.getItem('amWorkbenchConversationId')")
                    != session_id
                ):
                    raise AssertionError("conversation session was not stored for refresh recovery")

                projection_stats = _wait_for_memory_projection(page, app_key)

                page.reload(wait_until="networkidle")
                if (
                    page.evaluate("sessionStorage.getItem('amWorkbenchConversationId')")
                    != session_id
                ):
                    raise AssertionError("conversation session did not survive page refresh")
                page.locator("#access-key").fill(app_key)
                page.get_by_role("button", name="Connect").click()
                page.locator("#workspace").wait_for(state="visible", timeout=15000)
                page.locator('[data-group="assistant"]').click()
                if page.locator('#operation-form [name="session_id"]').input_value() != session_id:
                    raise AssertionError("Workbench opened a different session after refresh")

                second = _ask(page, second_prompt)
                response = second.get("response", "")
                citations = second.get("citations", [])
                grounded = any(
                    citation.get("reference") == "M1" and marker in str(citation.get("content", ""))
                    for citation in citations
                )
                if (
                    second.get("session_id") != session_id
                    or second.get("thread_id") != thread_id
                    or not second.get("recorded_memory_id")
                    or marker not in response
                    or "[M1]" not in response
                    or not grounded
                ):
                    raise AssertionError(
                        "second turn failed session, persistence, or verifiable citation checks"
                    )
                if page_errors:
                    raise AssertionError(f"browser page errors occurred: {page_errors!r}")
                result.update(
                    {
                        "status": "PASS",
                        "two_model_turns": True,
                        "session_restored_after_reload": True,
                        "same_session_and_thread": True,
                        "first_and_second_memory_ids_distinct": first_memory
                        != second.get("recorded_memory_id"),
                        "answer_contains_unique_prior_fact": True,
                        "citation_resolves_to_persisted_memory": True,
                        "memory_projection": projection_stats,
                        "page_errors": 0,
                    }
                )
                browser.close()
        finally:
            down = _run(
                compose + ["down", "--volumes", "--rmi", "local", "--remove-orphans"],
                timeout=120,
                secret_values=secret_values,
                check=False,
            )
            if down.returncode:
                raise RuntimeError("model-session QA Compose cleanup failed")
            queries = {
                "containers": ["docker", "ps", "-aq"],
                "volumes": ["docker", "volume", "ls", "-q"],
                "networks": ["docker", "network", "ls", "-q"],
                "images": ["docker", "image", "ls", "-q"],
            }
            remaining: dict[str, int] = {}
            for resource, command in queries.items():
                query = _run(
                    command + ["--filter", f"label=com.docker.compose.project={project}"],
                    timeout=30,
                    secret_values=secret_values,
                    check=False,
                )
                remaining[resource] = sum(bool(line.strip()) for line in query.stdout.splitlines())
            result["cleanup_resources_remaining"] = remaining
            result["cleanup"] = "PASS" if not any(remaining.values()) else "FAIL"
            if result["cleanup"] != "PASS":
                raise RuntimeError("model-session QA Compose resources remain after teardown")
            result["ragflow_cleanup"] = _cleanup_ragflow_dataset(
                ragflow_api_key, f"agent-memory::{project}"
            )
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
