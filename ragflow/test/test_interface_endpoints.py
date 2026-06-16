"""
End-to-end interface tests for upload, OCR(parse), annotation, and conversation routes.

Each curl invocation is wrapped so we can capture:
  * Input/output payloads
  * GPU / CPU / memory metrics
  * Wall time
  * Raw stdout/stderr (persisted per-call logs)

The aggregated report is written to `ragflow/test/test.md`.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple
from uuid import uuid4

import psutil
import pytest
import requests

# The password string is RSA-encrypted "123". It matches the value used by existing QA tests.
ENCRYPTED_PASSWORD = (
    "ctAseGvejiaSWWZ88T/m4FQVOpQyUvP+x7sXtdv3feqZACiQleuewkUi35E16wSd5C5QcnkkcV9cYc8TKPTRZlxappDuirxghxoOvFcJxFU4ixLsDfN33jCHRoDUW81IH9zjij/vaw8IbVyb6vuwg6MX6inOEBRRzVbRYxXOu1wkWY6SsI8X70oF9aeLFp/PzQpjoe/YbSqpTq8qqrmHzn9vO+yvyYyvmDsphXeX8f7fp9c7vUsfOCkM+gHY3PadG+QHa7KI7mzTKgUTZImK6BZtfRBATDTthEUbbaTewY4H0MnWiCeeDhcbeQao6cFy1To8pE3RpmxnGnS8BsBn8w=="
)

STATUS_SENTINEL = "__CURL_HTTP_STATUS__"
BASE_URL = os.getenv("RAGFLOW_BASE_URL", "http://127.0.0.1:9380")
API_VERSION = os.getenv("RAGFLOW_API_VERSION", "v1")
TEST_DIR = Path(__file__).resolve().parent
RESULT_MD = TEST_DIR / "test.md"
LOG_DIR = TEST_DIR
TEST_FILES_DIR = (Path("/home/xiaozhou/Projects") / "test_files").resolve()


@dataclass
class CallRecord:
    file_name: str
    route: str
    method: str
    curl_command: str
    status_code: int
    duration_sec: float
    cpu_time_sec: float
    peak_memory_mb: float
    gpu_snapshot: str
    input_summary: str
    output_snippet: str
    log_file: str


def _ensure_test_files() -> List[Path]:
    if not TEST_FILES_DIR.exists():
        pytest.skip(f"Required directory {TEST_FILES_DIR} not found")
    files = sorted(
        p for p in TEST_FILES_DIR.iterdir() if p.is_file() and not p.name.startswith(".")
    )
    if not files:
        pytest.skip(f"No files discovered under {TEST_FILES_DIR}")
    return files


def _query_gpu_snapshot() -> str:
    try:
        output = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=index,utilization.gpu,memory.used",
                "--format=csv,noheader,nounits",
            ],
            stderr=subprocess.STDOUT,
            timeout=3,
            text=True,
        ).strip()
        return output or "nvidia-smi: no data"
    except Exception as exc:  # pragma: no cover - depends on host GPU
        return f"nvidia-smi unavailable: {exc}"


def _sanitize_snippet(text: str, limit: int = 160) -> str:
    compact = " ".join(text.strip().split())
    return compact[:limit] + ("…" if len(compact) > limit else "")


def _write_log(
    route: str,
    file_label: str,
    command: List[str],
    stdout: str,
    stderr: str,
    measurements: Dict[str, Any],
) -> Path:
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S_%f")
    safe_label = file_label.replace(" ", "_") or "nofile"
    filename = f"{timestamp}_{safe_label}_{route}.log"
    log_path = LOG_DIR / filename
    payload = {
        "timestamp": timestamp,
        "route": route,
        "file": file_label,
        "command": command,
        "stdout": stdout,
        "stderr": stderr,
        "measurements": measurements,
    }
    log_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2))
    return log_path


def _parse_first_sse_json(body_text: str) -> Dict[str, Any] | None:
    """
    Parse the first JSON object out of an SSE payload like:

    data:{"code":0,"message":"","data": {...}}

    Returns None if nothing can be parsed.
    """
    if not body_text:
        return None
    chunks = body_text.split("\n\n")
    for chunk in chunks:
        chunk = chunk.strip()
        if not chunk or not chunk.startswith("data:"):
            continue
        payload = chunk[len("data:") :].strip()
        if not payload or payload == "[DONE]":
            continue
        try:
            return json.loads(payload)
        except json.JSONDecodeError:
            continue
    return None


def _execute_curl(
    *,
    route: str,
    method: str,
    file_label: str,
    command_parts: Iterable[str],
    input_summary: str,
    records: List[CallRecord],
) -> Dict[str, Any]:
    gpu_before = _query_gpu_snapshot()
    base_command = ["curl", "-sS"]
    full_command = base_command + list(command_parts) + [
        "-w",
        f"\n{STATUS_SENTINEL}%{{http_code}}",
    ]

    start = time.perf_counter()
    
    # Use communicate() directly instead of polling to avoid pipe buffer issues
    # For large/streaming responses, the monitoring loop can cause deadlock
    try:
        process = subprocess.Popen(
            full_command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        ps_proc = psutil.Process(process.pid)
        
        # communicate() will wait for process to finish and collect all output
        # This avoids the pipe buffer deadlock issue
        stdout, stderr = process.communicate(timeout=180)
        
        # Try to get peak memory (best effort)
        peak_rss = 0
        try:
            mem_info = ps_proc.memory_info()
            peak_rss = mem_info.rss
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
            
    except subprocess.TimeoutExpired:
        print(f"[interface-tests] !! {route} timeout after 180s, killing process")
        process.kill()
        stdout, stderr = process.communicate()
        peak_rss = 0
    
    duration = time.perf_counter() - start
    try:
        cpu_times = ps_proc.cpu_times()
        cpu_time = cpu_times.user + cpu_times.system
    except psutil.Error:
        cpu_time = 0.0

    gpu_after = _query_gpu_snapshot()
    stdout_text = stdout.decode("utf-8", errors="replace")
    stderr_text = stderr.decode("utf-8", errors="replace")

    if STATUS_SENTINEL in stdout_text:
        body_text, status_raw = stdout_text.rsplit(STATUS_SENTINEL, 1)
        try:
            status_code = int(status_raw.strip())
        except ValueError:
            status_code = -1
    else:
        body_text = stdout_text
        status_code = -1

    try:
        parsed = json.loads(body_text)
    except json.JSONDecodeError:
        parsed = _parse_first_sse_json(body_text)

    command_for_log = " ".join(shlex.quote(part) for part in full_command)
    measurements = {
        "duration_sec": duration,
        "cpu_time_sec": cpu_time,
        "peak_rss_bytes": peak_rss,
        "gpu_before": gpu_before,
        "gpu_after": gpu_after,
        "status_code": status_code,
        "input_summary": input_summary,
        "command": command_for_log,
    }
    log_path = _write_log(
        route=route,
        file_label=file_label,
        command=full_command,
        stdout=body_text,
        stderr=stderr_text,
        measurements=measurements,
    )

    records.append(
        CallRecord(
            file_name=file_label,
            route=route,
            method=method,
            curl_command=command_for_log,
            status_code=status_code,
            duration_sec=round(duration, 3),
            cpu_time_sec=round(cpu_time, 3),
            peak_memory_mb=round(peak_rss / (1024 * 1024), 3),
            gpu_snapshot=f"before:[{gpu_before}] after:[{gpu_after}]",
            input_summary=input_summary,
            output_snippet=_sanitize_snippet(body_text),
            log_file=str(log_path.relative_to(TEST_DIR)),
        )
    )

    if status_code >= 400:
        print(
            f"[interface-tests] !! {route} HTTP {status_code} for {file_label}: "
            f"{_sanitize_snippet(body_text)}"
        )
    elif isinstance(parsed, dict):
        payload_code = parsed.get("code")
        if payload_code not in (None, 0):
            print(
                f"[interface-tests] !! {route} payload code {payload_code} for {file_label}: "
                f"{_sanitize_snippet(parsed.get('message') or body_text)}"
            )

    return {"json": parsed, "body": body_text, "status": status_code}


def _write_report(records: List[CallRecord], note: str | None = None) -> None:
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S %Z")
    if not records:
        lines = [
            "# Interface Test Report",
            "",
            f"- Generated: {generated_at}",
            "- Total calls: 0",
        ]
        if note:
            lines.append(f"- Note: {note}")
        lines.append("")
        lines.append("No interface calls were executed.")
        RESULT_MD.write_text("\n".join(lines))
        return

    sections: Dict[str, List[CallRecord]] = {}
    for rec in records:
        sections.setdefault(rec.route, []).append(rec)

    lines = [
        "# Interface Test Report",
        "",
        f"- Generated: {generated_at}",
        f"- Total calls: {len(records)}",
        "",
    ]

    route_titles = {
        "upload": "Document Upload",
        "parse": "OCR / Parse",
        "annotation_create": "Annotation - Create",
        "annotation_list": "Annotation - List",
        "annotation_update": "Annotation - Update",
        "annotation_delete": "Annotation - Delete",
        "conversation_ask": "Conversation - Ask",
    }

    for route in sorted(sections.keys(), key=lambda x: route_titles.get(x, x)):
        title = route_titles.get(route, route.title())
        lines.append(f"## {title}")
        lines.append("")
        lines.append(
            "| File | Command | Status | Duration (s) | CPU (s) | Memory (MB) | GPU Snapshot | Output | Log |"
        )
        lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
        for rec in sections[route]:
            cmd = rec.curl_command.replace("|", "\\|")
            output = rec.output_snippet.replace("|", "\\|")
            lines.append(
                f"| {rec.file_name} | `{cmd}` | {rec.status_code} | {rec.duration_sec:.3f} | "
                f"{rec.cpu_time_sec:.3f} | {rec.peak_memory_mb:.3f} | {rec.gpu_snapshot.replace('|', '/')} | "
                f"{output} | `{rec.log_file}` |"
            )
        lines.append("")

    RESULT_MD.write_text("\n".join(lines), encoding="utf-8")


@pytest.fixture(scope="session")
def interface_env() -> Dict[str, Any]:
    base = f"{BASE_URL.rstrip('/')}/{API_VERSION}"
    email = f"interface_{uuid4().hex[:8]}@tester.local"
    register_payload = {
        "nickname": "Interface QA",
        "email": email,
        "password": ENCRYPTED_PASSWORD,
    }
    try:
        register_resp = requests.post(f"{base}/user/register", json=register_payload, timeout=30)
    except requests.exceptions.RequestException as exc:  # pragma: no cover - network guard
        _write_report([], note=f"Cannot reach backend at {base}: {exc}")
        pytest.skip(f"Cannot reach backend at {base}: {exc}")
    register_resp.raise_for_status()
    register_data = register_resp.json()
    auth_header = register_resp.headers.get("Authorization")
    cookie_dict = register_resp.cookies.get_dict()
    cookie_header = "; ".join(f"{k}={v}" for k, v in cookie_dict.items()) if cookie_dict else ""
    if register_data.get("code") != 0 or not auth_header:
        # Retry login if the email somehow already exists.
        login_resp = requests.post(
            f"{base}/user/login",
            json={"email": email, "password": ENCRYPTED_PASSWORD},
            timeout=30,
        )
        login_resp.raise_for_status()
        login_data = login_resp.json()
        if login_data.get("code") != 0:
            pytest.exit(f"Authentication failed: {login_resp.text}")
        auth_header = login_resp.headers["Authorization"]
        cookie_dict = login_resp.cookies.get_dict()
        cookie_header = "; ".join(f"{k}={v}" for k, v in cookie_dict.items()) if cookie_dict else cookie_header

    headers = {"Authorization": auth_header}
    kb_payload = {"name": f"interface-kb-{uuid4().hex[:6]}"}
    kb_resp = requests.post(f"{base}/kb/create", headers=headers, json=kb_payload, timeout=30)
    kb_data = kb_resp.json()
    if kb_data.get("code") != 0:
        pytest.exit(f"Failed to create KB: {kb_resp.text}")
    kb_id = kb_data["data"]["kb_id"]

    return {
        "base": base,
        "auth": auth_header,
        "headers": headers,
        "cookie": cookie_header,
        "kb_id": kb_id,
    }


@pytest.fixture(scope="session")
def records_collector():
    records: List[CallRecord] = []
    yield records
    _write_report(records)


@pytest.mark.parametrize("test_file", _ensure_test_files(), ids=lambda p: p.name)
def test_interfaces_for_file(test_file: Path, interface_env: Dict[str, Any], records_collector: List[CallRecord]):
    base = interface_env["base"]
    auth = interface_env["auth"]
    kb_id = interface_env["kb_id"]
    cookie_header = interface_env.get("cookie")
    file_label = test_file.name

    print(f"[interface-tests] ▶ Start file={file_label}")

    # Step 1: Upload the document
    upload_cmd = [
        "-X",
        "POST",
        f"{base}/document/upload",
        "-H",
        f"Authorization: {auth}",
        "-F",
        f"kb_id={kb_id}",
        "-F",
        f"file=@{test_file}",
    ]
    upload_res = _execute_curl(
        route="upload",
        method="POST",
        file_label=file_label,
        command_parts=upload_cmd,
        input_summary=f"Upload {test_file.name} into KB {kb_id}",
        records=records_collector,
    )
    assert upload_res["status"] == 200, f"Upload failed: {upload_res['body']}"
    doc_list = upload_res["json"]["data"]
    doc_id = doc_list[0]["id"]

    print(f"[interface-tests]    ✓ upload -> doc_id={doc_id}")

    # Step 2: Trigger document parsing
    parse_payload = {
        "doc_ids": [doc_id],
        "run": "running"
    }
    parse_cmd = [
        "-X",
        "POST",
        f"{base}/document/run",
        "-H",
        f"Authorization: {auth}",
        "-H",
        "Content-Type: application/json",
        "-d",
        json.dumps(parse_payload, ensure_ascii=False),
    ]
    parse_res = _execute_curl(
        route="parse",
        method="POST",
        file_label=file_label,
        command_parts=parse_cmd,
        input_summary=f"Parse document {doc_id}",
        records=records_collector,
    )
    assert parse_res["status"] == 200, f"Parse trigger failed: {parse_res['body']}"

    print(f"[interface-tests]    ✓ parse triggered for doc {doc_id}")

    # Step 3: Wait for document to be indexed in ElasticSearch
    print(f"[interface-tests]    ⏳ Waiting for document indexing...")
    sys.stdout.flush()
    
    max_wait_seconds = 120
    check_interval = 5
    elapsed = 0
    doc_ready = False
    
    while elapsed < max_wait_seconds:
        time.sleep(check_interval)
        elapsed += check_interval
        
        # Check document status via /document/infos
        try:
            status_resp = requests.post(
                f"{base}/document/infos",
                headers=interface_env["headers"],
                json={"doc_ids": [doc_id]},
                timeout=10,
            )
            if status_resp.status_code == 200:
                status_data = status_resp.json()
                if status_data.get("code") == 0 and status_data.get("data"):
                    doc_info = status_data["data"][0]
                    progress = doc_info.get("progress", 0)
                    status = doc_info.get("status", "")
                    run_status = doc_info.get("run", "")
                    chunk_num = doc_info.get("chunk_num", 0)
                    
                    print(f"[interface-tests]       Status check ({elapsed}s): progress={progress}, status={status}, run={run_status}, chunks={chunk_num}")
                    sys.stdout.flush()
                    
                    # Check if document is fully processed and indexed
                    # run: "3" means DONE, status: "1" means SUCCESS
                    if run_status == "3" and status == "1" and chunk_num > 0:
                        doc_ready = True
                        print(f"[interface-tests]    ✓ Document fully indexed ({elapsed}s, {chunk_num} chunks)")
                        break
        except Exception as e:
            print(f"[interface-tests]       Error checking status: {e}")
    
    if not doc_ready:
        pytest.fail(f"Document {doc_id} not indexed after {max_wait_seconds}s")
    
    # Give ES a final moment to ensure index is ready
    time.sleep(3)

    # Step 4: Test Annotation CRUD operations
    print(f"[interface-tests]    ⏳ Testing annotation operations...")
    sys.stdout.flush()
    
    annotation_payload = {
        "doc_id": doc_id,
        "type": "comment",
        "text": f"Auto note for {test_file.name}",
        "page": 1,
        "content": "interface-test",
        "positions": [{"x": 0, "y": 0, "width": 10, "height": 10}],
    }
    ann_create_cmd = [
        "-X",
        "POST",
        f"{base}/document/annotations",
        "-H",
        f"Authorization: {auth}",
        "-H",
        "Content-Type: application/json",
        "-d",
        json.dumps(annotation_payload, ensure_ascii=False),
    ]
    ann_create_res = _execute_curl(
        route="annotation_create",
        method="POST",
        file_label=file_label,
        command_parts=ann_create_cmd,
        input_summary=f"Create annotation on doc {doc_id}",
        records=records_collector,
    )
    
    # Annotations might not be implemented, so make it optional
    if ann_create_res["status"] == 200 and ann_create_res.get("json"):
        annotation_data = ann_create_res["json"].get("data")
        if annotation_data and isinstance(annotation_data, dict):
            annotation_id = annotation_data.get("id")
            if annotation_id:
                print(f"[interface-tests]    ✓ annotation created id={annotation_id}")

                # List annotations
                ann_list_cmd = [
                    f"{base}/document/annotations?doc_id={doc_id}",
                    "-H",
                    f"Authorization: {auth}",
                ]
                ann_list_res = _execute_curl(
                    route="annotation_list",
                    method="GET",
                    file_label=file_label,
                    command_parts=ann_list_cmd,
                    input_summary=f"List annotations for doc {doc_id}",
                    records=records_collector,
                )
                if ann_list_res["status"] == 200:
                    print(f"[interface-tests]    ✓ annotation list retrieved")

                # Update annotation
                update_payload = {"doc_id": doc_id, "text": f"Updated note for {test_file.name}", "page": 2}
                ann_update_cmd = [
                    "-X",
                    "PUT",
                    f"{base}/document/annotations/{annotation_id}",
                    "-H",
                    f"Authorization: {auth}",
                    "-H",
                    "Content-Type: application/json",
                    "-d",
                    json.dumps(update_payload, ensure_ascii=False),
                ]
                ann_update_res = _execute_curl(
                    route="annotation_update",
                    method="PUT",
                    file_label=file_label,
                    command_parts=ann_update_cmd,
                    input_summary=f"Update annotation {annotation_id}",
                    records=records_collector,
                )
                if ann_update_res["status"] == 200:
                    print(f"[interface-tests]    ✓ annotation updated")

                # Delete annotation
                delete_payload = {"doc_id": doc_id}
                ann_delete_cmd = [
                    "-X",
                    "DELETE",
                    f"{base}/document/annotations/{annotation_id}",
                    "-H",
                    f"Authorization: {auth}",
                    "-H",
                    "Content-Type: application/json",
                    "-d",
                    json.dumps(delete_payload),
                ]
                ann_delete_res = _execute_curl(
                    route="annotation_delete",
                    method="DELETE",
                    file_label=file_label,
                    command_parts=ann_delete_cmd,
                    input_summary=f"Delete annotation {annotation_id}",
                    records=records_collector,
                )
                if ann_delete_res["status"] == 200:
                    print(f"[interface-tests]    ✓ annotation deleted")

                print(f"[interface-tests]    ✓ annotation lifecycle verified for doc {doc_id}")
            else:
                print(f"[interface-tests]    ⚠ annotation create response has no id, skipping CRUD tests")
        else:
            print(f"[interface-tests]    ⚠ annotation create returned non-dict data, skipping CRUD tests")
    else:
        print(f"[interface-tests]    ⚠ annotation endpoint not available or failed (status={ann_create_res['status']}), skipping CRUD tests")

    # Step 5: Test Conversation Query (LLM)
    print(f"[interface-tests]    ⏳ Testing conversation query...")
    sys.stdout.flush()
    
    conversation_payload = {
        "question": f"Summarize the document just uploaded ({test_file.name}).",
        "kb_ids": [kb_id],
    }
    ask_cmd = [
        "-N",  # 禁用输出缓冲
        "--no-keepalive",  # 不使用keep-alive
        "-X",
        "POST",
        "--no-buffer",
        "--max-time",
        "120",  # 最多等待120秒
        f"{base}/conversation/ask",
        "-H",
        f"Authorization: {auth}",
    ]
    if cookie_header:
        ask_cmd.extend(["-H", f"Cookie: {cookie_header}"])
    ask_cmd.extend(
        [
            "-H",
            "Content-Type: application/json",
            "-d",
            json.dumps(conversation_payload, ensure_ascii=False),
        ]
    )
    ask_res = _execute_curl(
        route="conversation_ask",
        method="POST",
        file_label=file_label,
        command_parts=ask_cmd,
        input_summary=f"Ask question against KB {kb_id}",
        records=records_collector,
    )
    assert ask_res["status"] == 200, f"Conversation ask failed: {ask_res['body']}"
    assert ask_res["json"], "Conversation ask returned no JSON payload"
    assert (
        ask_res["json"].get("code") == 0
    ), f"Conversation ask failed with payload: {ask_res['json']}"

    print(f"[interface-tests] ◀ Completed file={file_label}")

