#!/usr/bin/env python3
"""Run Workbench browser acceptance in a disposable Compose project.

Requires Docker Compose, Playwright for Python, and a local Chrome/Chromium.
Creates an isolated Postgres volume and a one-time key; always tears down only
the uniquely named project and its volume/images. By default no provider
credentials are passed and no external model/corpus call is made. Set
``AM_QA_RAGFLOW_API_KEY`` only to opt into live self-hosted RAGFlow index tests.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from playwright.sync_api import Page, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
MIN_REQUEST_INTERVAL_SECONDS = (
    2.0  # keep the expanded suite comfortably below the 50/minute IP guard
)
IP_RATE_LIMIT_WINDOW_SECONDS = 61  # allow the first browser suite's burst to expire


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _run(
    command: list[str], *, timeout: int, secret_values: list[str], check: bool = True
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        command,
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if check and result.returncode:
        detail = result.stderr or result.stdout
        for value in secret_values:
            if value:
                detail = detail.replace(value, "<redacted>")
        raise RuntimeError(f"command failed ({result.returncode}): {detail[-1600:]}")
    return result


def _ragflow_datasets(api_key: str) -> list[dict[str, Any]]:
    base = "http://127.0.0.1:9380/api/v1"
    headers = {"Authorization": f"Bearer {api_key}"}
    with httpx.Client(base_url=base, headers=headers, timeout=20.0) as client:
        response = client.get("/datasets")
        response.raise_for_status()
        payload = response.json()
        if payload.get("code") != 0:
            raise RuntimeError("could not list the isolated RAGFlow browser tenant")
        rows = payload.get("data") or []
        if not isinstance(rows, list):
            raise TypeError("RAGFlow returned an invalid dataset list")
        return rows


def _assert_ragflow_tenant_empty(api_key: str) -> None:
    if _ragflow_datasets(api_key):
        raise RuntimeError("live-index browser tests require an empty disposable RAGFlow tenant")


def _cleanup_ragflow_workspace(api_key: str) -> str:
    """Remove all datasets from the pre-verified empty disposable QA tenant."""
    rows = _ragflow_datasets(api_key)
    base = "http://127.0.0.1:9380/api/v1"
    headers = {"Authorization": f"Bearer {api_key}"}
    with httpx.Client(base_url=base, headers=headers, timeout=20.0) as client:
        ids = [row.get("id") for row in rows if isinstance(row, dict) and row.get("id")]
        if ids:
            deleted = client.request("DELETE", "/datasets", json={"ids": ids, "delete_all": False})
            deleted.raise_for_status()
            if deleted.json().get("code") != 0:
                raise RuntimeError("RAGFlow rejected browser dataset cleanup")
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            verify = client.get("/datasets")
            verify.raise_for_status()
            current = verify.json()
            if current.get("code") != 0:
                raise RuntimeError("could not verify RAGFlow browser tenant cleanup")
            remaining = current.get("data") or []
            if isinstance(remaining, list) and not remaining:
                return "PASS"
            time.sleep(0.5)
        raise RuntimeError("RAGFlow datasets remain in the disposable browser tenant")


def _text_control(page: Page, name: str, value: Any) -> None:
    control = page.locator(f'#operation-form [name="{name}"]')
    if control.count() != 1:
        raise AssertionError(f"expected one input named {name}")
    tag = control.evaluate("element => element.tagName")
    input_type = control.get_attribute("type")
    if input_type == "checkbox":
        control.set_checked(bool(value))
    elif tag == "SELECT":
        control.select_option(str(value))
    elif isinstance(value, (dict, list)):
        control.fill(json.dumps(value, ensure_ascii=False))
    else:
        control.fill(str(value))


def _operate(
    page: Page,
    operation: str,
    title: str,
    fields: dict[str, Any],
    *,
    allow_degraded: bool = False,
    expected_path: str | None = None,
    expected_method: str = "POST",
    expected_status: int = 200,
) -> dict[str, Any]:
    page.get_by_role("button", name=title, exact=True).click()
    for name, value in fields.items():
        _text_control(page, name, value)
    form = page.locator("#operation-form")
    validity = form.evaluate("element => element.checkValidity()")
    if not validity:
        invalid = form.locator(":invalid").first.get_attribute("name")
        raise AssertionError(f"{operation} form rejected a supplied value ({invalid})")
    endpoint = expected_path or f"/memory/tools/{operation}"
    time.sleep(MIN_REQUEST_INTERVAL_SECONDS)
    with page.expect_response(
        lambda response: endpoint in response.url and response.request.method == expected_method,
        timeout=20000,
    ) as response_info:
        form.locator('button[type="submit"]').click()
    response = response_info.value
    if response.status != expected_status:
        raise AssertionError(
            f"{operation} returned HTTP {response.status}; expected {expected_status}"
        )
    result = response.json()
    if expected_status == 200 and (
        result.get("error") or (result.get("degraded") and not allow_degraded)
    ):
        raise AssertionError(f"{operation} returned an error/degraded result")
    return result


def _authenticated_request(
    page: Page,
    api_key: str,
    path: str,
    method: str = "GET",
    body: dict[str, Any] | None = None,
) -> dict[str, Any]:
    time.sleep(MIN_REQUEST_INTERVAL_SECONDS)
    return page.evaluate(
        "async ({apiKey, path, method, body}) => {"
        "const response = await fetch(path, {method, headers: {"
        "Authorization: `Bearer ${apiKey}`, 'Content-Type': 'application/json'},"
        "body: ['GET', 'DELETE'].includes(method) ? undefined : JSON.stringify(body || {})});"
        "return {status: response.status, body: await response.json()}; }",
        {"apiKey": api_key, "path": path, "method": method, "body": body},
    )


def _assert_safe_xss_render(page: Page, payload: str, field: str) -> None:
    if (
        page.evaluate("window.__qaXssFired") != 0
        or page.locator("#result img, #result svg, #result script").count()
        or payload not in page.locator("#result").inner_text()
    ):
        raise AssertionError(f"{field} was not rendered as inert text")


def _assert_all_text_controls_hold_inert_value(page: Page, payload: str) -> int:
    """Put the payload into every current Workbench operation text control."""
    checked = 0
    group_names = page.locator("[data-group]").evaluate_all(
        "nodes => nodes.map(node => node.dataset.group)"
    )
    for group in group_names:
        page.locator(f'[data-group="{group}"]').click()
        operation_titles = page.locator("#operations button").all_inner_texts()
        for title in operation_titles:
            page.get_by_role("button", name=title, exact=True).click()
            controls = page.locator('#operation-form input[type="text"], #operation-form textarea')
            page.locator('#operation-form button[type="submit"]').wait_for(
                state="visible", timeout=10000
            )
            for index in range(controls.count()):
                control = controls.nth(index)
                control.fill(payload)
                if control.input_value() != payload:
                    raise AssertionError(
                        f"{group}/{title} did not retain the malicious text as a value"
                    )
                checked += 1
            if (
                page.evaluate("window.__qaXssFired") != 0
                or page.locator(
                    "#operation-form img, #operation-form svg, #operation-form script"
                ).count()
            ):
                raise AssertionError(f"{group}/{title} parsed a text-control value as markup")
    if checked == 0:
        raise AssertionError("Workbench exposed no operation text controls to the W30 audit")
    return checked


def _run_acceptance() -> dict[str, Any]:
    project = f"amwbqa{secrets.token_hex(5)}"
    platform_port = _free_port()
    gateway_port = _free_port()
    while gateway_port == platform_port:
        gateway_port = _free_port()
    variables = {
        "AM_POSTGRES_PASSWORD": secrets.token_urlsafe(32),
        "AM_APP_PASSWORD": secrets.token_urlsafe(32),
        "AM_MIGRATE_PASSWORD": secrets.token_urlsafe(32),
        "AM_AGENT_MODE": "memory",
        "AM_AGENT_API_KEY": "",
        "AM_AGENT_BASE_URL": "",
        "AGENTS_MEMORY_AGENT_MODEL": "",
        "AGENTS_MEMORY_RECALL_MODEL": "",
        "SUPABASE_ANON_KEY": "",
        "AM_PLATFORM_SUPABASE_URL": "",
        # Optional, isolated live-index mode. The key is supplied explicitly
        # by the caller (never read from the repository's runtime secrets).
        "RAGFLOW_API_KEY": os.environ.get("AM_QA_RAGFLOW_API_KEY", ""),
        "AM_PLATFORM_RAGFLOW_URL": "http://host.docker.internal:9380",
        "AM_PLATFORM_PORT": str(platform_port),
        "AM_GATEWAY_PORT": str(gateway_port),
        "AM_PLATFORM_BIND": "127.0.0.1",
        "AM_GATEWAY_BIND": "127.0.0.1",
    }
    secret_values = [
        value for key, value in variables.items() if "PASSWORD" in key or key == "RAGFLOW_API_KEY"
    ]
    if variables["RAGFLOW_API_KEY"]:
        _assert_ragflow_tenant_empty(variables["RAGFLOW_API_KEY"])
    result: dict[str, Any] = {"project": project}

    with tempfile.TemporaryDirectory(prefix="am-workbench-browser-") as temp_dir:
        env_file = Path(temp_dir) / "compose.env"
        env_file.write_text("".join(f"{key}={value}\n" for key, value in variables.items()))
        env_file.chmod(0o600)
        compose = [
            "docker",
            "compose",
            "--project-name",
            project,
            "--env-file",
            str(env_file),
            "-f",
            str(ROOT / "docker-compose.platform.yml"),
        ]
        try:
            _run(compose + ["config", "--quiet"], timeout=30, secret_values=secret_values)
            _run(
                compose + ["up", "-d", "--build", "--wait", "--wait-timeout", "180"],
                timeout=240,
                secret_values=secret_values,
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
            key_prefix = "sk" + "_" + "am" + "_"
            match = re.search(re.escape(key_prefix) + r"[A-Za-z0-9_-]{16,}", minted.stdout)
            if not match:
                raise RuntimeError("could not extract the one-time QA key from CLI output")
            api_key = match.group(0)
            secret_values.append(api_key)
            second_minted = _run(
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
                    f"{project}-other",
                ],
                timeout=30,
                secret_values=secret_values,
            )
            second_match = re.search(
                re.escape(key_prefix) + r"[A-Za-z0-9_-]{16,}", second_minted.stdout
            )
            if not second_match:
                raise RuntimeError("could not extract the second one-time QA key")
            second_api_key = second_match.group(0)
            secret_values.append(second_api_key)
            third_minted = _run(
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
                    f"{project}-decliner",
                ],
                timeout=30,
                secret_values=secret_values,
            )
            third_match = re.search(
                re.escape(key_prefix) + r"[A-Za-z0-9_-]{16,}", third_minted.stdout
            )
            if not third_match:
                raise RuntimeError("could not extract the third one-time QA key")
            third_api_key = third_match.group(0)
            secret_values.append(third_api_key)

            chrome = (
                os.environ.get("CHROME_EXECUTABLE")
                or shutil.which("google-chrome")
                or shutil.which("chromium")
            )
            if not chrome:
                raise RuntimeError("set CHROME_EXECUTABLE or install google-chrome/chromium")

            page_errors: list[str] = []
            console_errors: list[str] = []
            evidence: dict[str, Any] = {}
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(
                    executable_path=chrome,
                    headless=True,
                    args=["--no-sandbox"],
                )
                page = browser.new_page()
                page.on("pageerror", lambda error: page_errors.append(str(error)))
                page.on(
                    "console",
                    lambda message: (
                        console_errors.append(message.text) if message.type == "error" else None
                    ),
                )
                page.goto(
                    f"http://127.0.0.1:{gateway_port}/workbench",
                    wait_until="networkidle",
                    timeout=30000,
                )
                auth_requests = []
                page.on(
                    "request",
                    lambda request: (
                        auth_requests.append(request)
                        if request.url.endswith("/memory/tools")
                        else None
                    ),
                )
                page.get_by_role("button", name="Connect").click()
                if (
                    page.locator("#workspace").is_visible()
                    or not page.locator("#connect-panel").is_visible()
                    or auth_requests
                ):
                    raise AssertionError(
                        "blank key opened Workbench or made an authenticated API request"
                    )

                invalid_key = "sk_am_invalid_qa_only"
                page.locator("#access-key").fill(invalid_key)
                with page.expect_response(
                    lambda response: (
                        response.url.endswith("/memory/tools") and response.request.method == "GET"
                    ),
                    timeout=15000,
                ) as invalid_response:
                    page.get_by_role("button", name="Connect").click()
                if (
                    invalid_response.value.status != 401
                    or page.locator("#workspace").is_visible()
                    or not page.locator("#connect-panel").is_visible()
                    or not page.locator("#status").inner_text().strip()
                ):
                    raise AssertionError(
                        "invalid key was not rejected with an explicit status and closed workspace"
                    )
                evidence["W01"] = {
                    "blank_key_blocked_before_request": True,
                    "invalid_key_status": invalid_response.value.status,
                    "invalid_key_rejection_message": True,
                }

                page.locator("#access-key").fill(api_key)
                with page.expect_response(
                    lambda response: (
                        response.url.endswith("/memory/tools") and response.request.method == "GET"
                    ),
                    timeout=15000,
                ) as catalog_response:
                    page.get_by_role("button", name="Connect").click()
                if (
                    catalog_response.value.status != 200
                    or not page.locator("#workspace").is_visible()
                ):
                    raise AssertionError("Workbench authentication/catalog did not complete")

                # W19: queue counters must not make an unconfigured semantic
                # index look healthy merely because there is no queued work.
                page.locator('[data-group="memory"]').click()
                projection_stats = _operate(
                    page,
                    "index_projection_stats",
                    "Index synchronization",
                    {},
                )
                if not variables["RAGFLOW_API_KEY"]:
                    if (
                        projection_stats.get("status") != "disabled"
                        or projection_stats.get("enabled") != 0
                        or "disabled" not in page.locator("#status").inner_text().lower()
                        or "Completed." in page.locator("#status").inner_text()
                    ):
                        raise AssertionError("unconfigured index was not clearly shown as disabled")
                    evidence["W19"] = {
                        "configured": False,
                        "status": projection_stats.get("status"),
                        "enabled": projection_stats.get("enabled"),
                        "pending": projection_stats.get("pending"),
                        "succeeded": projection_stats.get("succeeded"),
                        "failed": projection_stats.get("failed"),
                        "dropped": projection_stats.get("dropped"),
                        "ui_explicitly_reports_disabled": True,
                    }
                elif (
                    projection_stats.get("status") != "unknown"
                    or projection_stats.get("enabled") is not True
                    or "unverified" not in page.locator("#status").inner_text().lower()
                ):
                    raise AssertionError(
                        "enabled index without completed work was not shown as unverified"
                    )

                # R30: the managed prompt-template library is a first-class
                # browser workflow and the Assistant chooser must surface the
                # same persisted template. Do not submit /agent here: the
                # model-backed consumer is covered by isolated graph/API
                # contracts and this browser stack intentionally has no key.
                page.locator('[data-group="prompts"]').click()
                prompt_name = f"PromptQA-{project}"
                prompt_created = _operate(
                    page,
                    "create_prompt_template",
                    "Create a prompt template",
                    {"name": prompt_name, "prompt": "Answer with evidence and citations."},
                )
                prompt_template_id = prompt_created.get("template_id")
                if not prompt_template_id:
                    raise AssertionError("prompt-template creation returned no id")
                prompt_listed = _operate(page, "list_prompt_templates", "Your prompt templates", {})
                if not any(
                    row.get("template_id") == prompt_template_id
                    for row in prompt_listed.get("templates", [])
                ):
                    raise AssertionError("created prompt template was absent from the library")
                prompt_updated = _operate(
                    page,
                    "update_prompt_template",
                    "Update a prompt template",
                    {
                        "template_id": prompt_template_id,
                        "name": prompt_name + " updated",
                        "prompt": "Cite the source of each factual answer.",
                    },
                )
                if prompt_updated.get("name") != prompt_name + " updated":
                    raise AssertionError("prompt-template update did not persist")
                page.locator('[data-group="assistant"]').click()
                page.get_by_role("button", name="Ask the assistant", exact=True).click()
                prompt_choice = page.locator('#operation-form [name="prompt_template_id"]')
                prompt_choice.wait_for(state="visible", timeout=10000)
                if prompt_choice.locator(f'option[value="{prompt_template_id}"]').count() != 1:
                    raise AssertionError(
                        "Assistant selector did not offer the saved prompt template"
                    )
                prompt_choice.select_option(prompt_template_id)
                page.locator('[data-group="prompts"]').click()
                prompt_deleted = _operate(
                    page,
                    "delete_prompt_template",
                    "Delete a prompt template",
                    {"template_id": prompt_template_id},
                )
                if not prompt_deleted.get("deleted"):
                    raise AssertionError("prompt-template deletion did not persist")
                evidence["W34"] = {
                    "create_list_update_delete": True,
                    "assistant_selector_offered_persisted_template": True,
                }

                # Exercise the actual browser memory forms and production HTTP
                # gateway against this run's isolated Postgres. The semantic
                # index is intentionally unconfigured, so search must report a
                # visible degraded result rather than inventing a hit.
                page.locator('[data-group="memory"]').click()
                memory_marker = f"MemoryQA-{project}"
                memory_namespace = f"qa-{project}"
                first_memory = _operate(
                    page,
                    "remember",
                    "Save a memory",
                    {
                        "text": f"{memory_marker} first scoped fact",
                        "kind": "fact",
                        "namespace": memory_namespace,
                        "thread_id": "thread-a",
                        "tags": {"source": "browser-e2e", "ordinal": 1},
                    },
                )
                second_memory = _operate(
                    page,
                    "remember",
                    "Save a memory",
                    {
                        "text": f"{memory_marker} second scoped fact",
                        "kind": "preference",
                        "namespace": memory_namespace,
                        "thread_id": "thread-b",
                    },
                )
                first_memory_id = first_memory.get("memory_id")
                second_memory_id = second_memory.get("memory_id")
                if (
                    not first_memory_id
                    or not second_memory_id
                    or first_memory_id == second_memory_id
                ):
                    raise AssertionError("Workbench did not create two distinct memory records")
                exact_scope = _operate(
                    page,
                    "recall",
                    "Recall memories",
                    {
                        "query": memory_marker,
                        "namespace": memory_namespace,
                        "thread_id": "thread-a",
                    },
                )
                exact_rows = exact_scope.get("memories") or []
                if (
                    len(exact_rows) != 1
                    or exact_rows[0].get("memory_id") != first_memory_id
                    or exact_rows[0].get("tags") != {"source": "browser-e2e", "ordinal": 1}
                    or "second scoped fact" in json.dumps(exact_rows)
                ):
                    raise AssertionError("exact-scope recall lost fields or crossed thread scope")
                cross_scope = _operate(
                    page,
                    "recall",
                    "Recall memories",
                    {
                        "query": memory_marker,
                        "namespace": memory_namespace,
                        "thread_id": "thread-a",
                        "cross_scope": True,
                    },
                )
                cross_rows = cross_scope.get("memories") or []
                if {row.get("memory_id") for row in cross_rows} != {
                    first_memory_id,
                    second_memory_id,
                }:
                    raise AssertionError(
                        "opt-in cross-scope recall did not return both own threads"
                    )
                listed_memories = _operate(page, "list_my_memory", "Your memories", {})
                summaries = listed_memories.get("summaries") or []
                if not any(
                    row.get("namespace") == memory_namespace
                    and row.get("thread_id") == "thread-a"
                    and row.get("memory_count") == 1
                    for row in summaries
                ):
                    raise AssertionError("memory list omitted namespace/thread/count metadata")
                latest_memory = _operate(page, "recall_latest", "Latest memory", {})
                if not any(
                    row.get("memory_id") == second_memory_id
                    for row in latest_memory.get("memories", [])
                ):
                    raise AssertionError(
                        "latest-memory operation did not surface the latest thread"
                    )
                second_identity_recall = page.evaluate(
                    "async ({key, namespace, marker}) => {"
                    "const response = await fetch('/memory/tools/recall', {"
                    "method: 'POST', headers: {'Authorization': `Bearer ${key}`,"
                    "'Content-Type': 'application/json'},"
                    "body: JSON.stringify({query: marker, namespace, thread_id: 'thread-a',"
                    "cross_scope: true})}); return {status: response.status, body: await response.json()}; }",
                    {"key": second_api_key, "namespace": memory_namespace, "marker": memory_marker},
                )
                if (
                    second_identity_recall["status"] != 200
                    or second_identity_recall["body"].get("memories") != []
                ):
                    raise AssertionError("cross-scope memory recall leaked across identities")
                live_index = bool(variables["RAGFLOW_API_KEY"])
                indexed_search = None
                if live_index:
                    indexed_search = _operate(
                        page,
                        "search_memory",
                        "Search memories",
                        {"query": memory_marker, "top_k": 5},
                    )
                    indexed_hits = indexed_search.get("results") or []
                    matching_hit = next(
                        (
                            hit
                            for hit in indexed_hits
                            if memory_marker in hit.get("content", "")
                            and hit.get("metadata", {}).get("wedge_tenant")
                        ),
                        None,
                    )
                    if indexed_search.get("degraded") or matching_hit is None:
                        raise AssertionError(
                            "configured semantic search did not return the real scoped memory"
                        )
                    projection_stats = _operate(
                        page,
                        "index_projection_stats",
                        "Index synchronization",
                        {},
                    )
                    status_text = page.locator("#status").inner_text()
                    if (
                        projection_stats.get("status") != "idle"
                        or projection_stats.get("succeeded", 0) < 1
                        or projection_stats.get("failed", 0) != 0
                        or projection_stats.get("dropped", 0) != 0
                        or "No index projection is running" not in status_text
                        or "Completed." in status_text
                    ):
                        raise AssertionError(
                            "Workbench did not display successful live index projection status"
                        )
                    evidence["W19"] = {
                        "configured": True,
                        "initial_status": "unknown",
                        "final_status": projection_stats.get("status"),
                        "enabled": projection_stats.get("enabled"),
                        "pending": projection_stats.get("pending"),
                        "succeeded": projection_stats.get("succeeded"),
                        "failed": projection_stats.get("failed"),
                        "dropped": projection_stats.get("dropped"),
                        "ui_reports_unverified_before_work": True,
                        "ui_reports_idle_after_real_indexed_memory_search": True,
                    }
                forgotten = _operate(
                    page,
                    "forget",
                    "Forget a memory",
                    {
                        "memory_id": first_memory_id,
                        "namespace": memory_namespace,
                        "thread_id": "thread-a",
                    },
                )
                if not re.fullmatch(
                    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}",
                    first_memory_id,
                ):
                    raise AssertionError("remember returned a malformed memory UUID")
                forget_audit_query = (
                    "SELECT json_build_object("
                    "'status', m.status, 'memory_content_is_null', m.content IS NULL, "
                    "'content_redacted', c.redacted, 'forget_audit_count', "
                    "(SELECT count(*) FROM agents_memory.investigation_events e "
                    "WHERE e.investigation_id = m.investigation_id "
                    "AND e.tenant = m.tenant AND e.user_id = m.user_id "
                    "AND e.verb = 'memory_forgotten' "
                    "AND e.payload ->> 'memory_id' = m.id::text))::text "
                    "FROM agents_memory.memories m "
                    "LEFT JOIN agents_memory.claim_content c ON c.id = m.content_id "
                    f"WHERE m.id = '{first_memory_id}'::uuid"
                )
                forget_audit_result = _run(
                    compose
                    + [
                        "exec",
                        "-T",
                        "postgres",
                        "psql",
                        "-U",
                        "am_admin",
                        "-d",
                        "agents_memory",
                        "-At",
                        "-c",
                        forget_audit_query,
                    ],
                    timeout=20,
                    secret_values=secret_values,
                )
                forget_audit_rows = [
                    line for line in forget_audit_result.stdout.splitlines() if line.strip()
                ]
                if len(forget_audit_rows) != 1:
                    raise AssertionError("forgotten memory audit query returned no unique row")
                forget_audit = json.loads(forget_audit_rows[0])
                if (
                    forget_audit.get("status") != "forgotten"
                    or forget_audit.get("memory_content_is_null") is not True
                    or forget_audit.get("content_redacted") is not True
                    or forget_audit.get("forget_audit_count") != 1
                ):
                    raise AssertionError(
                        "forget did not persist the tombstone, redact content, and append one audit event"
                    )
                after_forget = _operate(
                    page,
                    "recall",
                    "Recall memories",
                    {
                        "query": memory_marker,
                        "namespace": memory_namespace,
                        "thread_id": "thread-a",
                    },
                )
                if live_index:
                    if (
                        forgotten.get("status") != "forgotten"
                        or forgotten.get("index_purged") is not True
                        or forgotten.get("index_warning")
                        or after_forget.get("memories") != []
                    ):
                        raise AssertionError(
                            "forget did not redact primary state and purge the live index"
                        )
                    post_forget_search = _operate(
                        page,
                        "search_memory",
                        "Search memories",
                        {"query": f"{memory_marker} first scoped fact", "top_k": 5},
                    )
                    if post_forget_search.get("degraded") or any(
                        memory_marker in hit.get("content", "")
                        and "first scoped fact" in hit.get("content", "")
                        for hit in post_forget_search.get("results", [])
                    ):
                        raise AssertionError(
                            "forgotten memory remained in the live semantic search results"
                        )
                    corpus_marker = f"WORKBENCH_CORPUS_{secrets.token_hex(12)}"
                    corpus_filename = f"{project}-corpus-qa.txt"
                    corpus_bytes = (
                        f"Temporary corpus acceptance fixture. {corpus_marker} "
                        "This sentence proves file content survives upload, parsing, and retrieval."
                    ).encode()
                    corpus_path = Path(temp_dir) / corpus_filename
                    corpus_path.write_bytes(corpus_bytes)
                    page.locator('[data-group="corpus"]').click()
                    page.get_by_role("button", name="Upload a document", exact=True).click()
                    page.locator("#upload-file").set_input_files(str(corpus_path))
                    with page.expect_response(
                        lambda response: (
                            "/memory/tools/corpus_upload" in response.url
                            and response.request.method == "POST"
                        ),
                        timeout=30000,
                    ) as upload_response:
                        time.sleep(MIN_REQUEST_INTERVAL_SECONDS)
                        page.locator('#operation-form button[type="submit"]').click()
                    if upload_response.value.status != 200:
                        raise AssertionError(
                            f"browser corpus upload returned HTTP {upload_response.value.status}"
                        )
                    uploaded = upload_response.value.json()
                    uploaded_doc = uploaded.get("document") or {}
                    document_id = uploaded_doc.get("document_id")
                    dataset_id = uploaded.get("dataset_id")
                    if (
                        uploaded.get("degraded")
                        or uploaded.get("filename") != corpus_filename
                        or uploaded_doc.get("name") != corpus_filename
                        or uploaded_doc.get("run") != "UNSTART"
                        or not document_id
                        or not dataset_id
                    ):
                        raise AssertionError(
                            "browser file selection did not upload the expected unparsed document"
                        )
                    ragflow = httpx.Client(
                        base_url=variables["AM_PLATFORM_RAGFLOW_URL"].replace(
                            "host.docker.internal", "127.0.0.1"
                        )
                        + "/api/v1",
                        headers={"Authorization": f"Bearer {variables['RAGFLOW_API_KEY']}"},
                        timeout=20.0,
                    )
                    try:
                        raw_docs_response = ragflow.get(
                            f"/datasets/{dataset_id}/documents", params={"id": document_id}
                        )
                        raw_docs_response.raise_for_status()
                        raw_docs_payload = raw_docs_response.json()
                        raw_docs = (raw_docs_payload.get("data") or {}).get("docs") or []
                        raw_doc = next(
                            (doc for doc in raw_docs if doc.get("id") == document_id), None
                        )
                        if (
                            raw_docs_payload.get("code") != 0
                            or raw_doc is None
                            or raw_doc.get("name") != corpus_filename
                            or raw_doc.get("size") != len(corpus_bytes)
                        ):
                            raise AssertionError(
                                "RAGFlow stored document name or byte size differs from selected file"
                            )
                    finally:
                        ragflow.close()
                    other_identity_docs = _authenticated_request(
                        page,
                        second_api_key,
                        "/memory/tools/corpus_documents",
                        method="POST",
                        body={"page": 1, "page_size": 50},
                    )
                    other_identity_body = other_identity_docs.get("body") or {}
                    if (
                        other_identity_docs.get("status") != 200
                        or other_identity_body.get("degraded")
                        or other_identity_body.get("documents") != []
                        or other_identity_body.get("dataset_id") == dataset_id
                    ):
                        raise AssertionError(
                            "a second identity could see the uploaded document or shared dataset"
                        )
                    parsed = _operate(
                        page,
                        "corpus_parse",
                        "Parse a document",
                        {"document_id": document_id},
                    )
                    if parsed.get("degraded") or parsed.get("run") != "DONE":
                        raise AssertionError(
                            "selected corpus file did not finish parsing successfully"
                        )
                    documents = _operate(
                        page,
                        "corpus_documents",
                        "Your documents",
                        {"page": 1, "page_size": 50},
                    )
                    listed_doc = next(
                        (
                            doc
                            for doc in documents.get("documents", [])
                            if doc.get("document_id") == document_id
                        ),
                        None,
                    )
                    if (
                        documents.get("degraded")
                        or listed_doc is None
                        or listed_doc.get("run") != "DONE"
                        or listed_doc.get("chunk_count", 0) < 1
                    ):
                        raise AssertionError(
                            "parsed file status/chunks were not visible in the document listing"
                        )
                    corpus_search = _operate(
                        page,
                        "search_corpus",
                        "Search documents",
                        {"query": corpus_marker, "top_k": 5},
                    )
                    matching_corpus_hit = next(
                        (
                            hit
                            for hit in corpus_search.get("results", [])
                            if corpus_marker in hit.get("snippet", "")
                            and hit.get("document_id") == document_id
                            and hit.get("dataset_id") == dataset_id
                            and hit.get("source_ref") == corpus_filename
                        ),
                        None,
                    )
                    if corpus_search.get("degraded") or matching_corpus_hit is None:
                        raise AssertionError(
                            "corpus search did not return the selected file's unique passage and source"
                        )
                    failed_parse = _operate(
                        page,
                        "corpus_parse",
                        "Parse a document",
                        {"document_id": f"missing-{secrets.token_hex(8)}"},
                        allow_degraded=True,
                    )
                    if (
                        not failed_parse.get("degraded")
                        or not failed_parse.get("reason")
                        or "degraded" not in page.locator("#status").inner_text().lower()
                    ):
                        raise AssertionError(
                            "missing-document parse failure was not visible in the Workbench"
                        )
                    page.locator('[data-group="corpus"]').click()
                    page.get_by_role("button", name="Upload a document", exact=True).click()
                    wrong_fields = _operate(
                        page,
                        "corpus_upload",
                        "Upload a document",
                        {"filename": f"{project}-missing-content.txt"},
                        expected_status=400,
                    )
                    if (
                        wrong_fields.get("error", {}).get("code") != "VALIDATION_ERROR"
                        or "file content is required"
                        not in wrong_fields.get("error", {}).get("message", "")
                        or "file content is required"
                        not in page.locator("#status").inner_text().lower()
                    ):
                        raise AssertionError(
                            "missing corpus-upload content was not explicitly rejected"
                        )
                    page.get_by_role("button", name="Upload a document", exact=True).click()
                    page.locator("#upload-file").set_input_files(
                        {
                            "name": f"{project}-empty.txt",
                            "mimeType": "text/plain",
                            "buffer": b"",
                        }
                    )
                    with page.expect_response(
                        lambda response: (
                            "/memory/tools/corpus_upload" in response.url
                            and response.request.method == "POST"
                        ),
                        timeout=30000,
                    ) as empty_response:
                        time.sleep(MIN_REQUEST_INTERVAL_SECONDS)
                        page.locator('#operation-form button[type="submit"]').click()
                    empty_body = empty_response.value.json()
                    if (
                        empty_response.value.status != 400
                        or empty_body.get("error", {}).get("code") != "VALIDATION_ERROR"
                        or "content_base64 must not be empty"
                        not in empty_body.get("error", {}).get("message", "")
                        or "content_base64 must not be empty"
                        not in page.locator("#status").inner_text().lower()
                    ):
                        raise AssertionError("empty uploaded file was not explicitly rejected")
                    page.get_by_role("button", name="Upload a document", exact=True).click()
                    page.locator("#upload-file").set_input_files(
                        {
                            "name": f"{project}-invalid.unsupported-qa",
                            "mimeType": "application/octet-stream",
                            "buffer": b"not a supported corpus file",
                        }
                    )
                    with page.expect_response(
                        lambda response: (
                            "/memory/tools/corpus_upload" in response.url
                            and response.request.method == "POST"
                        ),
                        timeout=30000,
                    ) as invalid_response:
                        time.sleep(MIN_REQUEST_INTERVAL_SECONDS)
                        page.locator('#operation-form button[type="submit"]').click()
                    invalid_body = invalid_response.value.json()
                    if (
                        invalid_response.value.status != 200
                        or not invalid_body.get("degraded")
                        or not invalid_body.get("reason")
                        or "degraded" not in page.locator("#status").inner_text().lower()
                    ):
                        raise AssertionError(
                            "unsupported file was not rejected with a visible failure"
                        )
                    page.get_by_role("button", name="Upload a document", exact=True).click()
                    oversized_path = Path(temp_dir) / f"{project}-oversized.txt"
                    with oversized_path.open("wb") as oversized_file:
                        oversized_file.truncate(10 * 1024 * 1024 + 1)
                    page.locator("#upload-file").set_input_files(str(oversized_path))
                    upload_request_count = 0

                    def _count_corpus_upload_request(request: Any) -> None:
                        nonlocal upload_request_count
                        if "/memory/tools/corpus_upload" in request.url:
                            upload_request_count += 1

                    page.on("request", _count_corpus_upload_request)
                    page.locator('#operation-form button[type="submit"]').click()
                    page.wait_for_function(
                        "document.querySelector('#status').innerText.includes('smaller than 10 MiB')",
                        timeout=10000,
                    )
                    page.remove_listener("request", _count_corpus_upload_request)
                    if upload_request_count:
                        raise AssertionError(
                            "oversized local file was sent to the corpus API instead of being rejected"
                        )
                    final_docs = _operate(
                        page,
                        "corpus_documents",
                        "Your documents",
                        {"page": 1, "page_size": 50},
                    )
                    final_names = {doc.get("name") for doc in final_docs.get("documents", [])}
                    rejected_names = {
                        f"{project}-missing-content.txt",
                        f"{project}-empty.txt",
                        f"{project}-invalid.unsupported-qa",
                        f"{project}-oversized.txt",
                    }
                    if (
                        final_docs.get("degraded")
                        or corpus_filename not in final_names
                        or rejected_names.intersection(final_names)
                    ):
                        raise AssertionError(
                            "an invalid corpus upload left a file behind or the valid file disappeared"
                        )
                    evidence["W15"] = {
                        "selected_file_uploaded": True,
                        "filename_and_exact_byte_size_verified": True,
                        "other_identity_has_no_document_and_a_distinct_dataset": True,
                    }
                    evidence["W16"] = {
                        "parse_run_done": True,
                        "document_listing_has_chunks": listed_doc.get("chunk_count"),
                        "invalid_document_parse_failure_visible": True,
                    }
                    evidence["W17"] = {
                        "random_marker_retrieved_from_uploaded_document": True,
                        "source_filename_and_document_dataset_ids_match": True,
                    }
                    evidence["W18"] = {
                        "missing_content_rejected_with_http_400_validation_error": True,
                        "empty_file_rejected_with_http_400_validation_error": True,
                        "unsupported_file_rejected_without_document": True,
                        "oversized_file_rejected_client_side_without_upload": True,
                        "no_half_created_documents": True,
                    }
                else:
                    if (
                        forgotten.get("status") != "forgotten"
                        or forgotten.get("index_purged") is not False
                        or not forgotten.get("index_warning")
                        or after_forget.get("memories") != []
                    ):
                        raise AssertionError(
                            "forget did not redact/close recall with an honest index warning"
                        )
                    degraded_search = _operate(
                        page,
                        "search_memory",
                        "Search memories",
                        {"query": memory_marker, "top_k": 3},
                        allow_degraded=True,
                    )
                    if not degraded_search.get("degraded") or not degraded_search.get("reason"):
                        raise AssertionError(
                            "unconfigured semantic search did not report degradation"
                        )
                evidence["W10"] = {
                    "memory_ids_created": 2,
                    "namespace_thread_kind_and_tags_persisted": True,
                }
                evidence["W11"] = {
                    "exact_scope_isolated": True,
                    "own_cross_scope_opt_in_count": len(cross_rows),
                    "other_identity_cross_scope_count": 0,
                }
                evidence["W12"] = {
                    "active_memory_count_in_thread_a": 1,
                    "latest_thread": "thread-b",
                }
                evidence["W13"] = (
                    {
                        "configured_live_index_returned_real_memory_match": True,
                        "tenant_scope_metadata_present": True,
                    }
                    if live_index
                    else {
                        "unconfigured_index_degraded": True,
                        "reason_present": True,
                    }
                )
                evidence["W14"] = {
                    "forgotten_memory_not_recalled": True,
                    "postgres_status_redaction_and_single_audit_event_verified": True,
                    "semantic_index_purged": live_index,
                    "index_purge_warning_reported": not live_index,
                }

                page.locator('[data-group="investigation"]').click()
                investigation = _operate(
                    page,
                    "start_investigation",
                    "Start an investigation",
                    {"title": f"QA {project}"},
                )
                investigation_id = investigation["investigation_id"]
                reopened = _operate(
                    page,
                    "start_investigation",
                    "Start an investigation",
                    {
                        "investigation_id": investigation_id,
                        "title": f"QA {project}",
                    },
                )
                if reopened.get("investigation_id") != investigation_id:
                    raise AssertionError(
                        "reopening an existing investigation created a different id"
                    )
                evidence["W03"] = {"reopen_reused_same_investigation_id": True}
                _operate(
                    page,
                    "record_finding",
                    "Record a finding",
                    {
                        "summary": "Settled: sample claim has one supporting source",
                        "detail": {
                            "why": "the source passage was checked",
                            "current_state": "candidate A",
                            "open_question": "verify the second source",
                        },
                        "status": "decided",
                    },
                )
                _operate(
                    page,
                    "record_finding",
                    "Record a finding",
                    {
                        "summary": "Open: verify the second source",
                        "detail": {"why": "the second source has not been checked"},
                        "status": "open",
                    },
                )
                finding_query = (
                    "SELECT COALESCE(json_agg(json_build_object("
                    "'summary', summary, 'detail', detail, 'status', status) "
                    "ORDER BY summary), '[]'::json)::text "
                    "FROM agents_memory.findings "
                    f"WHERE investigation_id = '{investigation_id}'::uuid"
                )
                stored_findings = _run(
                    compose
                    + [
                        "exec",
                        "-T",
                        "postgres",
                        "psql",
                        "-U",
                        "am_admin",
                        "-d",
                        "agents_memory",
                        "-At",
                        "-c",
                        finding_query,
                    ],
                    timeout=20,
                    secret_values=secret_values,
                )
                rows = json.loads(stored_findings.stdout)
                expected_findings = {
                    "Settled: sample claim has one supporting source": {
                        "why": "the source passage was checked",
                        "current_state": "candidate A",
                        "open_question": "verify the second source",
                    },
                    "Open: verify the second source": {
                        "why": "the second source has not been checked"
                    },
                }
                actual_findings = {row["summary"]: row for row in rows}
                if (
                    set(actual_findings) != set(expected_findings)
                    or actual_findings[next(iter(expected_findings))]["status"] != "decided"
                    or actual_findings["Open: verify the second source"]["status"] != "open"
                    or any(
                        actual_findings[summary]["detail"] != detail
                        for summary, detail in expected_findings.items()
                    )
                ):
                    raise AssertionError(
                        "isolated database did not persist finding details and statuses exactly"
                    )
                evidence["W05"] = {
                    "database_rows": len(rows),
                    "detail_and_status_persisted": True,
                }
                recalled = _operate(
                    page,
                    "recall_investigation",
                    "Recall the investigation",
                    {"investigation_id": investigation_id, "budget_chars": 6000},
                )
                axes = ("what_matters_now", "decided", "still_open", "why")
                if any(not recalled.get(axis) for axis in axes):
                    raise AssertionError("compressed recall omitted a required non-empty axis")
                evidence["W31"] = {"investigation_id": investigation_id, "axes": list(axes)}
                storage_state = page.evaluate(
                    "() => ({local: Object.entries(localStorage), "
                    "session: Object.entries(sessionStorage)})"
                )
                if api_key in json.dumps(storage_state):
                    raise AssertionError("Workbench stored the access key in browser storage")
                page.reload(wait_until="networkidle")
                reloaded_storage = page.evaluate(
                    "() => ({local: Object.entries(localStorage), "
                    "session: Object.entries(sessionStorage)})"
                )
                if (
                    not page.locator("#connect-panel").is_visible()
                    or page.locator("#workspace").is_visible()
                    or page.locator("#access-key").input_value()
                    or api_key in json.dumps(reloaded_storage)
                ):
                    raise AssertionError("Workbench key/session state survived a browser reload")
                page.locator("#access-key").fill(api_key)
                with page.expect_response(
                    lambda response: (
                        response.url.endswith("/memory/tools") and response.request.method == "GET"
                    ),
                    timeout=15000,
                ) as reconnect_response:
                    page.get_by_role("button", name="Connect").click()
                if (
                    reconnect_response.value.status != 200
                    or not page.locator("#workspace").is_visible()
                ):
                    raise AssertionError(
                        "Workbench did not reconnect after an explicit reload login"
                    )
                reloaded_recall = _operate(
                    page,
                    "recall_investigation",
                    "Recall the investigation",
                    {"investigation_id": investigation_id, "budget_chars": 6000},
                )
                reloaded_text = json.dumps(reloaded_recall, ensure_ascii=False)
                if (
                    "Settled: sample claim has one supporting source" not in reloaded_text
                    or "Open: verify the second source" not in reloaded_text
                ):
                    raise AssertionError(
                        "reloaded browser could not recall persisted findings: "
                        + json.dumps(reloaded_recall, ensure_ascii=False)
                    )
                evidence["W02"] = {
                    "key_absent_from_browser_storage_and_after_reload": True,
                    "explicit_reconnect_succeeded": True,
                }

                claim = "Claim QA: connector has a locking tab"
                quote = "The connector includes a locking tab on the upper edge."
                provenance = _operate(
                    page,
                    "record_claim_provenance",
                    "Add evidence to a conclusion",
                    {
                        "claim": claim,
                        "source": "fixture://connector-spec-v1",
                        "source_version": "v1",
                        "source_title": "Connector test fixture",
                        "quote": quote,
                        "stance": "support",
                        "locator": {"page": 4, "paragraph": 2},
                        "confidence": 0.93,
                    },
                )
                traced = _operate(
                    page,
                    "provenance_for",
                    "Trace a conclusion",
                    {"claim": claim},
                )
                chain = traced.get("provenance") or []
                serialized = json.dumps(chain, ensure_ascii=False)
                for expected in (
                    "fixture://connector-spec-v1",
                    quote,
                    '"page": 4',
                    '"paragraph": 2',
                    "0.93",
                ):
                    if expected not in serialized:
                        raise AssertionError(
                            "provenance chain omitted source, quote, locator, or decimal confidence"
                        )
                evidence["W32"] = {
                    "provenance_rows": len(chain),
                    "provenance_id_present": bool(provenance.get("provenance_id")),
                    "decimal_confidence_and_locator": True,
                }

                provenance_id = provenance.get("provenance_id")
                if not provenance_id:
                    raise AssertionError("record_claim_provenance did not return a provenance id")
                redaction = _operate(
                    page,
                    "redact_quote",
                    "Redact a quotation",
                    {"provenance_id": provenance_id},
                )
                redacted_trace = _operate(
                    page,
                    "provenance_for",
                    "Trace a conclusion",
                    {"claim": claim},
                )
                redacted_rows = redacted_trace.get("provenance") or []
                matching_redactions = [
                    row for row in redacted_rows if row.get("provenance_id") == provenance_id
                ]
                if len(matching_redactions) != 1:
                    raise AssertionError("redacted provenance row was not retained exactly once")
                redacted_row = matching_redactions[0]
                if (
                    redaction.get("redacted") is not True
                    or redacted_row.get("quote") is not None
                    or redacted_row.get("redacted") is not True
                    or redacted_row.get("source_ref") != "fixture://connector-spec-v1"
                    or redacted_row.get("stance") != "support"
                    or redacted_row.get("locator") != {"page": 4, "paragraph": 2}
                    or quote in json.dumps(redacted_rows, ensure_ascii=False)
                ):
                    raise AssertionError(
                        "redaction did not remove the quote while preserving its structural citation"
                    )
                evidence["W09"] = {
                    "quote_removed": True,
                    "structural_citation_retained": True,
                    "index_purged": redaction.get("index_purged"),
                    "index_warning": redaction.get("index_warning"),
                }

                excluded_args = {
                    "direction": "replace connector material with aluminum",
                    "reason": "fails the specified vibration-cycle constraint",
                    "idempotency_key": f"{project}-ruled-out-1",
                }
                _operate(page, "record_ruled_out", "Record an excluded direction", excluded_args)
                _operate(page, "record_ruled_out", "Record an excluded direction", excluded_args)
                excluded = _operate(
                    page,
                    "what_have_we_ruled_out",
                    "Review excluded directions",
                    {},
                )
                matching_exclusions = [
                    item
                    for item in excluded.get("ruled_out", [])
                    if item.get("direction") == "replace connector material with aluminum"
                    and "vibration-cycle" in item.get("reason", "")
                ]
                if len(matching_exclusions) != 1:
                    raise AssertionError("repeated ruled-out write was not idempotent/scoped")
                second = _operate(
                    page,
                    "start_investigation",
                    "Start an investigation",
                    {"title": f"QA isolation {project}"},
                )
                isolated = _operate(
                    page,
                    "what_have_we_ruled_out",
                    "Review excluded directions",
                    {},
                )
                if (
                    second["investigation_id"] == investigation_id
                    or isolated.get("ruled_out") != []
                ):
                    raise AssertionError("ruled-out data leaked between investigations")
                evidence["W33"] = {"reason_preserved": True, "other_investigation_empty": True}

                window_start = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
                window_end = (datetime.now(UTC) + timedelta(minutes=5)).isoformat()
                listed = _operate(
                    page,
                    "list_investigations",
                    "Your investigations",
                    {"since": window_start, "until": window_end},
                )
                listed_ids = {row.get("id") for row in listed.get("investigations", [])}
                if listed_ids != {investigation_id, second["investigation_id"]}:
                    raise AssertionError(
                        "time-bounded investigation list omitted or included unexpected rows"
                    )
                future_start = (datetime.now(UTC) + timedelta(minutes=5)).isoformat()
                future_end = (datetime.now(UTC) + timedelta(minutes=10)).isoformat()
                future_list = _operate(
                    page,
                    "list_investigations",
                    "Your investigations",
                    {"since": future_start, "until": future_end},
                )
                if future_list.get("investigations") != []:
                    raise AssertionError("future time window returned past investigation activity")
                boundary_query = (
                    "SELECT created_at::text FROM agents_memory.investigation_events "
                    f"WHERE investigation_id = '{second['investigation_id']}'::uuid "
                    "AND verb = 'investigation_started' ORDER BY created_at LIMIT 1"
                )
                boundary_result = _run(
                    compose
                    + [
                        "exec",
                        "-T",
                        "postgres",
                        "psql",
                        "-U",
                        "am_admin",
                        "-d",
                        "agents_memory",
                        "-At",
                        "-c",
                        boundary_query,
                    ],
                    timeout=20,
                    secret_values=secret_values,
                )
                boundary_text = boundary_result.stdout.strip()
                if not boundary_text:
                    raise AssertionError("could not read isolated investigation event timestamp")
                boundary = datetime.fromisoformat(boundary_text)
                boundary_iso = boundary.isoformat()
                next_microsecond_iso = (boundary + timedelta(microseconds=1)).isoformat()
                inclusive = _operate(
                    page,
                    "list_investigations",
                    "Your investigations",
                    {"since": boundary_iso, "until": next_microsecond_iso},
                )
                inclusive_ids = {row.get("id") for row in inclusive.get("investigations", [])}
                if second["investigation_id"] not in inclusive_ids:
                    raise AssertionError("since boundary was not inclusive at exact event time")
                exclusive = _operate(
                    page,
                    "list_investigations",
                    "Your investigations",
                    {"until": boundary_iso},
                )
                exclusive_ids = {row.get("id") for row in exclusive.get("investigations", [])}
                if second["investigation_id"] in exclusive_ids:
                    raise AssertionError("until boundary was not exclusive at exact event time")
                evidence["W04"] = {
                    "bounded_ids": sorted(listed_ids),
                    "future_window_empty": True,
                    "since_exact_boundary_inclusive": True,
                    "until_exact_boundary_exclusive": True,
                }

                page.get_by_role("button", name="Disconnect").click()
                page.locator("#access-key").fill(second_api_key)
                with page.expect_response(
                    lambda response: (
                        response.url.endswith("/memory/tools") and response.request.method == "GET"
                    ),
                    timeout=15000,
                ) as second_identity_response:
                    page.get_by_role("button", name="Connect").click()
                if (
                    second_identity_response.value.status != 200
                    or not page.locator("#workspace").is_visible()
                ):
                    raise AssertionError("second isolated identity could not authenticate")
                other_list = _operate(
                    page,
                    "list_investigations",
                    "Your investigations",
                    {"since": window_start, "until": window_end},
                )
                other_rows = other_list.get("investigations") or []
                if other_rows:
                    raise AssertionError("investigations leaked into a different identity")
                other_recall = page.evaluate(
                    "async ({key, investigationId}) => {"
                    "const response = await fetch('/memory/tools/recall_investigation', {"
                    "method: 'POST', headers: {'Authorization': `Bearer ${key}`,"
                    "'Content-Type': 'application/json'},"
                    "body: JSON.stringify({investigation_id: investigationId, budget_chars: 6000})"
                    "}); return {status: response.status, body: await response.json()}; }",
                    {"key": second_api_key, "investigationId": investigation_id},
                )
                other_recall_text = json.dumps(other_recall, ensure_ascii=False)
                if other_recall["status"] != 404 or any(
                    summary in other_recall_text for summary in expected_findings
                ):
                    raise AssertionError("finding content leaked through cross-identity recall")
                evidence["W04"]["second_identity_list_empty"] = True
                evidence["W04"]["cross_identity_recall_status"] = other_recall["status"]
                evidence["W04"]["cross_identity_recall_contains_no_findings"] = True

                page.get_by_role("button", name="Disconnect").click()
                page.locator("#access-key").fill(api_key)
                with page.expect_response(
                    lambda response: (
                        response.url.endswith("/memory/tools") and response.request.method == "GET"
                    ),
                    timeout=15000,
                ) as owner_reconnect:
                    page.get_by_role("button", name="Connect").click()
                if (
                    owner_reconnect.value.status != 200
                    or not page.locator("#workspace").is_visible()
                ):
                    raise AssertionError("team owner identity could not reconnect")
                time.sleep(IP_RATE_LIMIT_WINDOW_SECONDS)
                page.locator('[data-group="team"]').click()
                created_team = _operate(
                    page,
                    "create_team",
                    "Create a team",
                    {"display_name": f"QA {project}"},
                    expected_path="/teams",
                )
                team_id = created_team.get("team")
                if not team_id or created_team.get("created_by") != project:
                    raise AssertionError(
                        "team creation owner response mismatch: "
                        + json.dumps(created_team, ensure_ascii=False)
                    )
                invite_b = _operate(
                    page,
                    "invite_member",
                    "Invite a member",
                    {"tenant": team_id, "invitee_sub": f"{project}-other", "role": "member"},
                    expected_path=f"/teams/{team_id}/invites",
                )
                accepted_b = _authenticated_request(
                    page,
                    second_api_key,
                    f"/invites/{invite_b['invite_id']}/accept",
                    "POST",
                    {},
                )
                if accepted_b["status"] != 200:
                    raise AssertionError("invited second identity could not accept membership")
                declined_team = _operate(
                    page,
                    "create_team",
                    "Create a team",
                    {"display_name": f"QA declined invite {project}"},
                    expected_path="/teams",
                )
                declined_team_id = declined_team.get("team")
                if not declined_team_id or declined_team.get("created_by") != project:
                    raise AssertionError("second team creation did not identify its owner")
                invite_decline = _operate(
                    page,
                    "invite_member",
                    "Invite a member",
                    {
                        "tenant": declined_team_id,
                        "invitee_sub": f"{project}-other",
                        "role": "member",
                    },
                    expected_path=f"/teams/{declined_team_id}/invites",
                )
                declined = _authenticated_request(
                    page,
                    second_api_key,
                    f"/invites/{invite_decline['invite_id']}/decline",
                    "POST",
                    {},
                )
                if declined["status"] != 200:
                    raise AssertionError(
                        "invitee could not decline the pending invitation: "
                        + json.dumps(declined, ensure_ascii=False)
                    )
                roster = _operate(
                    page,
                    "team_members",
                    "Team members",
                    {"tenant": team_id},
                    expected_path=f"/teams/{team_id}/members",
                    expected_method="GET",
                )
                members = roster.get("members") or []
                roles = {row.get("user_id"): row.get("role") for row in members}
                if roles != {project: "owner", f"{project}-other": "member"}:
                    raise AssertionError(
                        "team roster did not reflect owner/member and declined invite"
                    )
                listed_a_teams = _operate(page, "list_my_teams", "Your teams", {})
                listed_a_ids = {row.get("team_id") for row in listed_a_teams.get("teams", [])}
                if not {team_id, declined_team_id}.issubset(listed_a_ids):
                    raise AssertionError("team creator cannot discover both owned teams")
                listed_b_teams = _authenticated_request(
                    page,
                    second_api_key,
                    "/memory/tools/list_my_teams",
                    "POST",
                    {},
                )
                listed_b_ids = {
                    row.get("team_id") for row in listed_b_teams["body"].get("teams", [])
                }
                if (
                    listed_b_teams["status"] != 200
                    or team_id not in listed_b_ids
                    or declined_team_id in listed_b_ids
                ):
                    raise AssertionError(
                        "team list included a declined invite or omitted membership"
                    )
                listed_c_teams = _authenticated_request(
                    page,
                    third_api_key,
                    "/memory/tools/list_my_teams",
                    "POST",
                    {},
                )
                if listed_c_teams["status"] != 200 or listed_c_teams["body"].get("teams") != []:
                    raise AssertionError("unrelated identity received a team it does not belong to")

                set_policy = _operate(
                    page,
                    "set_retention",
                    "Set retention policy",
                    {"tenant": team_id, "days": 30},
                    expected_path=f"/teams/{team_id}/retention",
                    expected_method="PUT",
                )
                policy = _operate(
                    page,
                    "retention_policy",
                    "Retention policy",
                    {"tenant": team_id},
                    expected_path=f"/teams/{team_id}/retention",
                    expected_method="GET",
                )
                if policy.get("retention_days") != 30 or set_policy.get("retention_days") != 30:
                    raise AssertionError("team retention policy did not persist across GET")
                invalid_policy = _operate(
                    page,
                    "set_retention",
                    "Set retention policy",
                    {"tenant": team_id, "days": 0},
                    expected_path=f"/teams/{team_id}/retention",
                    expected_method="PUT",
                    expected_status=422,
                )
                member_policy = _authenticated_request(
                    page,
                    second_api_key,
                    f"/teams/{team_id}/retention",
                    "PUT",
                    {"days": 7},
                )
                if member_policy["status"] != 404:
                    raise AssertionError("non-owner was allowed to change team retention")

                promoted = _operate(
                    page,
                    "member_role",
                    "Change a member role",
                    {"tenant": team_id, "sub": f"{project}-other", "role": "owner"},
                    expected_path=f"/teams/{team_id}/members/{project}-other/role",
                )
                demoted = _operate(
                    page,
                    "member_role",
                    "Change a member role",
                    {"tenant": team_id, "sub": f"{project}-other", "role": "member"},
                    expected_path=f"/teams/{team_id}/members/{project}-other/role",
                )
                last_owner_demotion = _operate(
                    page,
                    "member_role",
                    "Change a member role",
                    {"tenant": team_id, "sub": project, "role": "member"},
                    expected_path=f"/teams/{team_id}/members/{project}/role",
                    expected_status=409,
                )
                last_owner_removal = _operate(
                    page,
                    "remove_member",
                    "Remove a member",
                    {"tenant": team_id, "sub": project},
                    expected_path=f"/teams/{team_id}/members/{project}",
                    expected_method="DELETE",
                    expected_status=409,
                )
                if (
                    promoted.get("role") != "owner"
                    or demoted.get("role") != "member"
                    or not last_owner_demotion.get("detail")
                    or not last_owner_removal.get("detail")
                ):
                    raise AssertionError("owner could not change a member role")

                minted_personal = _operate(
                    page,
                    "mint_key",
                    "Create an access key",
                    {"label": f"qa-personal-{project}", "host": "browser-e2e"},
                    expected_path="/provision-key",
                )
                personal_key = minted_personal.get("api_key")
                personal_key_id = minted_personal.get("key_id")
                if not personal_key or not personal_key_id:
                    raise AssertionError("Workbench key creation omitted the one-time key")
                secret_values.append(personal_key)
                masked_key_field = page.locator("#result input[type='password']")
                if masked_key_field.count() != 1 or masked_key_field.input_value() != personal_key:
                    raise AssertionError("one-time key was not shown in the masked reveal control")
                keys_list = _operate(
                    page,
                    "keys",
                    "Your access keys",
                    {},
                    expected_path="/keys",
                    expected_method="GET",
                )
                keys_text = json.dumps(keys_list, ensure_ascii=False)
                if personal_key in keys_text or not any(
                    row.get("key_id") == personal_key_id for row in keys_list.get("keys", [])
                ):
                    raise AssertionError("key list leaked plaintext or omitted the new key")
                revoke = _operate(
                    page,
                    "revoke_key",
                    "Revoke an access key",
                    {"key_id": personal_key_id},
                    expected_path=f"/keys/{personal_key_id}",
                    expected_method="DELETE",
                )
                revoked_probe = _authenticated_request(page, personal_key, "/tenant")
                if revoke.get("revoked") is not True or revoked_probe["status"] != 401:
                    raise AssertionError("revoked access key remained usable")

                team_key_a = _operate(
                    page,
                    "mint_key",
                    "Create an access key",
                    {
                        "label": f"qa-team-owner-{project}",
                        "host": "browser-e2e",
                        "team": team_id,
                    },
                    expected_path="/provision-key",
                )
                team_key_b = _authenticated_request(
                    page,
                    second_api_key,
                    "/provision-key",
                    "POST",
                    {"label": f"qa-team-member-{project}", "host": "browser-e2e", "team": team_id},
                )
                if team_key_b["status"] != 200:
                    raise AssertionError("current team member could not mint their team key")
                team_key_a_value = team_key_a.get("api_key")
                team_key_b_value = team_key_b["body"].get("api_key")
                team_key_a_id = team_key_a.get("key_id")
                team_key_b_id = team_key_b["body"].get("key_id")
                if (
                    not team_key_a_value
                    or not team_key_b_value
                    or not team_key_a_id
                    or not team_key_b_id
                ):
                    raise AssertionError("team key mint did not return one-time credentials")
                secret_values.extend([team_key_a_value, team_key_b_value])
                owner_keys_after_team_mint = _operate(
                    page,
                    "keys",
                    "Your access keys",
                    {},
                    expected_path="/keys",
                    expected_method="GET",
                )
                owner_key_rows = owner_keys_after_team_mint.get("keys", [])
                member_keys_after_team_mint = _authenticated_request(
                    page, second_api_key, "/keys", "GET"
                )
                member_key_rows = member_keys_after_team_mint["body"].get("keys", [])
                if (
                    team_key_a_value in json.dumps(owner_keys_after_team_mint, ensure_ascii=False)
                    or not any(row.get("key_id") == team_key_a_id for row in owner_key_rows)
                    or member_keys_after_team_mint["status"] != 200
                    or team_key_b_value
                    in json.dumps(member_keys_after_team_mint, ensure_ascii=False)
                    or not any(row.get("key_id") == team_key_b_id for row in member_key_rows)
                ):
                    raise AssertionError("key listing omitted team keys or exposed plaintext")

                team_marker = f"TeamMemoryQA-{project}"
                team_saved = _authenticated_request(
                    page,
                    team_key_a_value,
                    "/memory/tools/remember",
                    "POST",
                    {
                        "text": f"{team_marker} shared evidence",
                        "kind": "fact",
                        "namespace": f"qa-{project}",
                        "thread_id": "shared-thread",
                    },
                )
                member_recall = _authenticated_request(
                    page,
                    team_key_b_value,
                    "/memory/tools/recall",
                    "POST",
                    {
                        "query": team_marker,
                        "namespace": f"qa-{project}",
                        "thread_id": "shared-thread",
                    },
                )
                personal_recall = _authenticated_request(
                    page,
                    second_api_key,
                    "/memory/tools/recall",
                    "POST",
                    {
                        "query": team_marker,
                        "namespace": f"qa-{project}",
                        "thread_id": "shared-thread",
                        "cross_scope": True,
                    },
                )
                shared_rows = member_recall["body"].get("memories", [])
                if (
                    team_saved["status"] != 200
                    or member_recall["status"] != 200
                    or not any(team_marker in row.get("content", "") for row in shared_rows)
                    or personal_recall["status"] != 200
                    or personal_recall["body"].get("memories") != []
                ):
                    raise AssertionError("team memory sharing or personal-scope isolation failed")
                removed = _operate(
                    page,
                    "remove_member",
                    "Remove a member",
                    {"tenant": team_id, "sub": f"{project}-other"},
                    expected_path=f"/teams/{team_id}/members/{project}-other",
                    expected_method="DELETE",
                )
                after_removal = _authenticated_request(
                    page,
                    team_key_b_value,
                    "/memory/tools/recall",
                    "POST",
                    {
                        "query": team_marker,
                        "namespace": f"qa-{project}",
                        "thread_id": "shared-thread",
                    },
                )
                after_removal_text = json.dumps(after_removal, ensure_ascii=False)
                if (
                    removed.get("removed") is not True
                    or after_removal["status"] != 404
                    or team_marker in after_removal_text
                    or team_id in after_removal_text
                ):
                    raise AssertionError(
                        "removed member's team key retained access or disclosed scope"
                    )
                evidence["W20"] = {
                    "owner_created_both_teams": True,
                    "owner_and_member_lists_are_membership_scoped": True,
                    "unrelated_identity_team_list_empty": True,
                }
                evidence["W21"] = {
                    "invite_accepted": accepted_b["status"] == 200,
                    "second_invite_declined": declined["status"] == 200,
                    "declined_team_not_visible_to_invitee": declined_team_id not in listed_b_ids,
                }
                evidence["W22"] = {
                    "role_promote_demote": True,
                    "last_owner_demotion_status": 409,
                    "last_owner_removal_status": 409,
                    "member_removed": removed.get("removed") is True,
                }
                evidence["W23"] = {
                    "one_time_personal_key_created": True,
                    "key_list_contains_no_plaintext": True,
                    "revoked_key_immediately_returns_401": True,
                    "owner_and_member_team_keys_created_and_listed": True,
                    "team_key_lists_contain_no_plaintext": True,
                }
                evidence["W24"] = {
                    "member_team_key_recalled_owner_memory": True,
                    "personal_memory_scope_did_not_leak_team_data": True,
                }
                evidence["W25"] = {
                    "removed_member_team_key_status": 404,
                    "response_disclosed_neither_team_nor_memory": True,
                }
                evidence["W26"] = {
                    "retention_days_saved_and_read": policy.get("retention_days"),
                    "zero_days_status": 422,
                    "non_owner_write_status": member_policy["status"],
                    "last_owner_policy_unchanged": invalid_policy.get("detail") is not None,
                }

                page.evaluate("window.__qaXssFired = 0")
                xss_payload = '<img src=x onerror="window.__qaXssFired=1">'
                text_controls_checked = _assert_all_text_controls_hold_inert_value(
                    page, xss_payload
                )
                page.locator('[data-group="investigation"]').click()
                _operate(
                    page,
                    "start_investigation",
                    "Start an investigation",
                    {"title": f"QA W30 {xss_payload}"},
                )
                _assert_safe_xss_render(page, xss_payload, "investigation title")
                _operate(
                    page,
                    "record_finding",
                    "Record a finding",
                    {
                        "summary": f"W30 {xss_payload}",
                        "detail": {
                            "quoted_input": xss_payload,
                            "nested": ["<svg onload=window.__qaXssFired=2>"],
                        },
                        "status": "open",
                    },
                )
                _assert_safe_xss_render(page, xss_payload, "finding summary/detail")
                _operate(
                    page,
                    "record_ruled_out",
                    "Record an excluded direction",
                    {
                        "direction": xss_payload,
                        "reason": f"W30 reason {xss_payload}",
                        "idempotency_key": f"{project}-xss",
                    },
                )
                _assert_safe_xss_render(page, xss_payload, "ruled-out direction/reason")
                _operate(
                    page,
                    "record_claim_provenance",
                    "Add evidence to a conclusion",
                    {
                        "claim": f"W30 {xss_payload}",
                        "source": "fixture://xss-browser-test",
                        "source_version": "v1",
                        "source_title": xss_payload,
                        "quote": xss_payload,
                        "stance": "support",
                        "locator": {"page": 1},
                        "confidence": 0.5,
                    },
                )
                _assert_safe_xss_render(page, xss_payload, "provenance claim/source/quote")
                page.locator('[data-group="memory"]').click()
                _operate(
                    page,
                    "remember",
                    "Save a memory",
                    {
                        "text": xss_payload,
                        "kind": "note",
                        "namespace": f"qa-{project}",
                        "thread_id": "xss-browser-test",
                        "tags": {"payload": xss_payload},
                    },
                )
                _operate(
                    page,
                    "recall",
                    "Recall memories",
                    {
                        "query": xss_payload,
                        "namespace": f"qa-{project}",
                        "thread_id": "xss-browser-test",
                    },
                )
                _assert_safe_xss_render(page, xss_payload, "memory content/tags")

                page.locator('[data-group="prompts"]').click()
                xss_template = _operate(
                    page,
                    "create_prompt_template",
                    "Create a prompt template",
                    {
                        "name": f"W30 {xss_payload}",
                        "prompt": f"Treat this as text only: {xss_payload}",
                    },
                )
                _assert_safe_xss_render(page, xss_payload, "prompt template name/prompt")
                _operate(
                    page,
                    "delete_prompt_template",
                    "Delete a prompt template",
                    {"template_id": xss_template["template_id"]},
                )

                page.locator('[data-group="team"]').click()
                _operate(
                    page,
                    "create_team",
                    "Create a team",
                    {"display_name": f"W30 {xss_payload}"},
                    expected_path="/teams",
                )
                _assert_safe_xss_render(page, xss_payload, "team display name")
                xss_key = _operate(
                    page,
                    "mint_key",
                    "Create an access key",
                    {"label": f"W30 {xss_payload}", "host": xss_payload},
                    expected_path="/provision-key",
                )
                xss_key_value = xss_key.get("api_key")
                if not xss_key_value:
                    raise AssertionError("W30 key creation omitted its one-time credential")
                secret_values.append(xss_key_value)
                _operate(
                    page,
                    "keys",
                    "Your access keys",
                    {},
                    expected_path="/keys",
                    expected_method="GET",
                )
                _assert_safe_xss_render(page, xss_payload, "access-key label/host")
                evidence["W30"] = {
                    "all_operation_text_controls_filled": text_controls_checked,
                    "investigation_title_inert": True,
                    "finding_summary_and_nested_detail_inert": True,
                    "ruled_out_direction_and_reason_inert": True,
                    "provenance_claim_source_quote_inert": True,
                    "memory_content_and_tags_inert": True,
                    "prompt_template_name_and_prompt_inert": True,
                    "team_display_name_inert": True,
                    "access_key_label_and_host_inert": True,
                    "payload_rendered_as_text": True,
                    "no_scriptable_dom_nodes_created": True,
                }

                page.get_by_role("button", name="Disconnect").click()
                if (
                    page.locator("#workspace").is_visible()
                    or page.locator("#access-key").input_value()
                ):
                    raise AssertionError("disconnect did not clear UI/key state")
                page.locator("#access-key").fill(xss_payload)
                with page.expect_response(
                    lambda response: (
                        response.url.endswith("/memory/tools") and response.request.method == "GET"
                    ),
                    timeout=15000,
                ) as xss_key_response:
                    page.get_by_role("button", name="Connect").click()
                xss_key_body = xss_key_response.value.text()
                if (
                    xss_key_response.value.status != 401
                    or xss_payload in xss_key_body
                    or xss_payload in page.locator("#status").inner_text()
                    or page.evaluate("window.__qaXssFired") != 0
                    or page.locator("#status img, #status svg, #status script").count()
                    or page.locator("#workspace").is_visible()
                ):
                    raise AssertionError(
                        "malicious login input executed, leaked, or escaped the closed auth path"
                    )
                page.locator("#access-key").fill("")
                evidence["W30"]["malicious_login_key_rejected_without_echo"] = True
                # The two expected 400 responses and the other negative cases
                # are independently asserted from fetch() response bodies. Some
                # Chromium runs report these as failed resources and some do not;
                # in live-index mode the observed 400s are included in the
                # expected console set so only unaccounted errors fail the run.
                expected_http_statuses = {401: 3, 404: 3, 409: 2, 422: 1}
                if variables["RAGFLOW_API_KEY"]:
                    expected_http_statuses[400] = 2
                expected_status_messages = {
                    status: [
                        message for message in console_errors if f"status of {status} (" in message
                    ]
                    for status in expected_http_statuses
                }
                expected_messages = {
                    message
                    for messages in expected_status_messages.values()
                    for message in messages
                }
                unexpected_console_errors = [
                    message for message in console_errors if message not in expected_messages
                ]
                actual_http_statuses = {
                    status: len(messages) for status, messages in expected_status_messages.items()
                }
                evidence["browser"] = {
                    "page_errors": len(page_errors),
                    "expected_http_error_console_messages": actual_http_statuses,
                    "unexpected_console_errors": len(unexpected_console_errors),
                    "disconnect_cleared_key": True,
                }
                if (
                    page_errors
                    or unexpected_console_errors
                    or actual_http_statuses != expected_http_statuses
                ):
                    raise AssertionError(
                        f"browser reported errors: page={page_errors!r}, console={console_errors!r}"
                    )
                browser.close()
            evidence["status"] = "PASS"
            result.update(evidence)
        finally:
            down = _run(
                compose + ["down", "--volumes", "--rmi", "local", "--remove-orphans"],
                timeout=120,
                secret_values=secret_values,
                check=False,
            )
            if down.returncode:
                result["cleanup"] = "FAIL"
            else:
                resource_queries = {
                    "containers": ["docker", "ps", "-aq"],
                    "volumes": ["docker", "volume", "ls", "-q"],
                    "networks": ["docker", "network", "ls", "-q"],
                    "images": ["docker", "image", "ls", "-q"],
                }
                remaining_counts: dict[str, int] = {}
                for resource, command in resource_queries.items():
                    query = _run(
                        command + ["--filter", f"label=com.docker.compose.project={project}"],
                        timeout=20,
                        secret_values=secret_values,
                        check=False,
                    )
                    remaining_counts[resource] = sum(
                        bool(line.strip()) for line in query.stdout.splitlines()
                    )
                result["cleanup_resources_remaining"] = remaining_counts
                result["cleanup"] = "PASS" if not any(remaining_counts.values()) else "FAIL"
            if result["cleanup"] != "PASS":
                raise RuntimeError("isolated Compose cleanup was incomplete")
            if variables["RAGFLOW_API_KEY"]:
                result["ragflow_cleanup"] = _cleanup_ragflow_workspace(variables["RAGFLOW_API_KEY"])
    return result


if __name__ == "__main__":
    try:
        print(json.dumps(_run_acceptance(), ensure_ascii=False, sort_keys=True))
    except Exception as error:
        print(json.dumps({"status": "FAIL", "error": str(error)[-1600:]}, ensure_ascii=False))
        raise SystemExit(1) from error
