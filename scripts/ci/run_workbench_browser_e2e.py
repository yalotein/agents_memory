#!/usr/bin/env python3
"""Run Workbench browser acceptance in a disposable Compose project.

Requires Docker Compose, Playwright for Python, and a local Chrome/Chromium.
Creates an isolated Postgres volume and a one-time key; always tears down only
the uniquely named project and its volume/images. No provider credentials are
passed and no external model/corpus call is made. The Workbench has no tool
console, so the run covers the connect path only: W01 (blank and invalid keys)
and W30 (a malicious key is rejected without echo).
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
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]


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
        "RAGFLOW_API_KEY": "",
        "AM_PLATFORM_RAGFLOW_URL": "http://host.docker.internal:9380",
        "AM_PLATFORM_PORT": str(platform_port),
        "AM_GATEWAY_PORT": str(gateway_port),
        "AM_PLATFORM_BIND": "127.0.0.1",
        "AM_GATEWAY_BIND": "127.0.0.1",
    }
    secret_values = [value for key, value in variables.items() if "PASSWORD" in key]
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
                # The UI defaults to Chinese; the role names below are the English labels.
                page.add_init_script("localStorage.setItem('amUiLanguage', 'en')")
                page.on("pageerror", lambda error: page_errors.append(str(error)))
                page.on(
                    "console",
                    lambda message: (
                        console_errors.append(message.text) if message.type == "error" else None
                    ),
                )
                # Not "networkidle": Chromium never finishes the fire-and-forget
                # language POST whose body app.js does not read.
                page.goto(
                    f"http://127.0.0.1:{gateway_port}/workbench",
                    wait_until="load",
                    timeout=30000,
                )
                auth_requests = []
                page.on(
                    "request",
                    lambda request: (
                        auth_requests.append(request) if "/memory/tools" in request.url else None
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
                        response.url.endswith("/memory/tools/list_accessible_workspaces")
                        and response.request.method == "POST"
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
                        response.url.endswith("/memory/tools/list_accessible_workspaces")
                        and response.request.method == "POST"
                    ),
                    timeout=15000,
                ) as connect_response:
                    page.get_by_role("button", name="Connect").click()
                if (
                    connect_response.value.status != 200
                    or not page.locator("#workspace").is_visible()
                ):
                    raise AssertionError("Workbench authentication/workspace list did not complete")

                page.evaluate("window.__qaXssFired = 0")
                xss_payload = '<img src=x onerror="window.__qaXssFired=1">'
                page.get_by_role("button", name="Disconnect").click()
                # Disconnect awaits DELETE /workbench/session before it hides the chooser.
                page.locator("#connect-panel").wait_for(state="visible", timeout=10000)
                if (
                    page.locator("#workspace").is_visible()
                    or page.locator("#access-key").input_value()
                ):
                    raise AssertionError("disconnect did not clear UI/key state")
                page.locator("#access-key").fill(xss_payload)
                with page.expect_response(
                    lambda response: (
                        response.url.endswith("/memory/tools/list_accessible_workspaces")
                        and response.request.method == "POST"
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
                evidence["W30"] = {"malicious_login_key_rejected_without_echo": True}
                # 401s: the session probe on page load, the invalid key, the malicious key.
                expected_http_statuses = {401: 3}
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
            # Judge cleanup by residue, not by `down`'s exit code: services that share
            # one image id make `--rmi local` report an already-removed image.
            result["cleanup_down_exit"] = down.returncode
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
    return result


if __name__ == "__main__":
    try:
        print(json.dumps(_run_acceptance(), ensure_ascii=False, sort_keys=True))
    except Exception as error:
        print(json.dumps({"status": "FAIL", "error": str(error)[-1600:]}, ensure_ascii=False))
        raise SystemExit(1) from error
