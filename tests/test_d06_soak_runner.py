import copy
import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUNNER_PATH = ROOT / "in-depth test/scripts/run_d06_soak_candidate.py"
SPEC = importlib.util.spec_from_file_location("d06_soak_runner", RUNNER_PATH)
assert SPEC is not None and SPEC.loader is not None
RUNNER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(RUNNER)

SOAK_PATH = ROOT / "in-depth test/scripts/d06_platform_soak.py"
sys.path.insert(0, str(SOAK_PATH.parent))
SOAK_SPEC = importlib.util.spec_from_file_location("d06_platform_soak", SOAK_PATH)
assert SOAK_SPEC is not None and SOAK_SPEC.loader is not None
SOAK = importlib.util.module_from_spec(SOAK_SPEC)
SOAK_SPEC.loader.exec_module(SOAK)


def test_runner_streams_workload_output_to_durable_log(monkeypatch, tmp_path):
    log_path = tmp_path / "workload.jsonl"

    def fake_run(_command, **kwargs):
        kwargs["stdout"].write('{"progress":true}\n{"status":"PASS"}\n')
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(RUNNER.subprocess, "run", fake_run)
    return_code, output = RUNNER._run_workload(
        ["python", "workload.py"],
        cwd=tmp_path,
        env={},
        log_path=log_path,
    )

    assert return_code == 0
    assert output == log_path.read_text()
    assert output.endswith('{"status":"PASS"}\n')
    with pytest.raises(FileExistsError):
        RUNNER._run_workload(["python", "workload.py"], cwd=tmp_path, env={}, log_path=log_path)


def test_runner_captures_effective_runtime_limits_and_mapped_loopback_ports(monkeypatch, tmp_path):
    project = "qa"
    ports = {"platform": 23463, "gateway": 62955, "postgres": 24739}
    limits = {
        "platform": (1024**3, 1_000_000_000, "8009/tcp"),
        "gateway": (512 * 1024**2, 500_000_000, "8010/tcp"),
        "postgres": (512 * 1024**2, 500_000_000, "5432/tcp"),
    }

    def fake_run(command, **_kwargs):
        name = command[-1]
        service = name.removeprefix(f"{project}-").removesuffix("-1")
        memory, nano_cpus, container_port = limits[service]
        mapped = {container_port: [{"HostIp": "127.0.0.1", "HostPort": str(ports[service])}]}
        return SimpleNamespace(
            returncode=0,
            stdout=f"id-{service}|{nano_cpus}|{memory}|{json.dumps(mapped)}",
        )

    monkeypatch.setattr(RUNNER.subprocess, "run", fake_run)
    result = RUNNER._capture_runtime_inventory(project, ports, tmp_path / "runtime.json")

    assert result["project"] == project
    assert set(result["services"]) == set(limits)
    assert result["services"]["gateway"]["ports"]["8010/tcp"][0]["HostPort"] == "62955"
    assert result["services"]["platform"]["nano_cpus"] == 1_000_000_000


def test_runner_rejects_effective_runtime_limit_drift(monkeypatch, tmp_path):
    def fake_run(command, **_kwargs):
        name = command[-1]
        service = name.removeprefix("qa-").removesuffix("-1")
        port = {
            "platform": ("8009/tcp", 23463),
            "gateway": ("8010/tcp", 62955),
            "postgres": ("5432/tcp", 24739),
        }[service]
        return SimpleNamespace(
            returncode=0,
            stdout=f"id-{service}|1|1073741824|{json.dumps({port[0]: [{'HostIp': '127.0.0.1', 'HostPort': str(port[1])}]})}",
        )

    monkeypatch.setattr(RUNNER.subprocess, "run", fake_run)
    with pytest.raises(RuntimeError, match="effective container resource limit"):
        RUNNER._capture_runtime_inventory(
            "qa",
            {"platform": 23463, "gateway": 62955, "postgres": 24739},
            tmp_path / "runtime.json",
        )


def _valid_workload_summary():
    project = "qa"
    cycles = 1440
    containers = {f"{project}-{name}-1" for name in ("platform", "gateway", "postgres")}
    return {
        "status": "PASS",
        "target_duration_seconds": 86400,
        "duration_seconds": 86401,
        "cycles": cycles,
        "users": 5,
        "concurrency": 10,
        "interval_seconds": 60,
        "writes_attempted": cycles * 25,
        "writes_succeeded": cycles * 25,
        "recalls_attempted": cycles * 5,
        "recalls_succeeded": cycles * 5,
        "error_count": 0,
        "error_types": {},
        "isolation_violations": 0,
        "latency_ms": {"p50": 10.0, "p95": 20.0, "max": 30.0},
        "resource_samples": {
            "samples": 1380,
            "containers": {name: {} for name in containers},
        },
        "postgres_data_directory_samples": [
            {"elapsed_seconds": i * 60, "bytes": 1000 + i} for i in range(1200)
        ],
        "container_memory_trend": {
            name: {"first_bytes": 100, "last_bytes": 110, "peak_bytes": 120} for name in containers
        },
    }


def test_runner_removes_provider_and_compose_environment():
    cleaned = RUNNER._clean_environment(
        {
            "PATH": "/usr/bin",
            "RAGFLOW_API_KEY": "sentinel",
            "OPENROUTER_API_KEY": "sentinel",
            "SUPABASE_URL": "sentinel",
            "AM_POSTGRES_PASSWORD": "sentinel",
            "COMPOSE_PROJECT_NAME": "unrelated-project",
            "UNRELATED_RUNTIME_FLAG": "preserve",
        }
    )

    assert cleaned == {
        "PATH": "/usr/bin",
        "UNRELATED_RUNTIME_FLAG": "preserve",
        "AM_AGENT_MODE": "memory",
    }


def test_runner_rejects_provider_credentials_in_container_environment():
    RUNNER._assert_no_provider_credentials(
        {
            "AGENTS_MEMORY_AGENT_MODE": "memory",
            "RAGFLOW_API_KEY": "",
            "OPENROUTER_API_KEY": "",
        }
    )

    for key in ("RAGFLOW_LLM_API_KEY", "OPENROUTER_API_KEY", "SUPABASE_SERVICE_ROLE_KEY"):
        with pytest.raises(RuntimeError, match="refusing load"):
            RUNNER._assert_no_provider_credentials({key: "sentinel"})


def test_runner_requires_successful_teardown_and_empty_project(monkeypatch):
    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)
        if command[0] == "docker" and command[1:3] == ["image", "ls"]:
            return SimpleNamespace(returncode=0, stdout="postgres:16\n")
        if command[0] == "docker":
            return SimpleNamespace(returncode=0, stdout="")
        return SimpleNamespace(returncode=0, stdout="")

    monkeypatch.setattr(RUNNER.subprocess, "run", fake_run)
    RUNNER._cleanup_project(["docker", "compose", "--project-name", "qa"], "qa")

    assert calls[0][-5:] == ["down", "--rmi", "local", "--volumes", "--remove-orphans"]
    assert len(calls) == 5


def test_runner_fails_cleanup_on_teardown_error(monkeypatch):
    monkeypatch.setattr(
        RUNNER.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(returncode=1, stdout=""),
    )
    with pytest.raises(RuntimeError, match="teardown"):
        RUNNER._cleanup_project(["docker", "compose"], "qa")


@pytest.mark.parametrize(
    ("command_prefix", "stdout", "message"),
    [
        (["docker", "ps"], "container-id", "containers"),
        (["docker", "volume", "ls"], "volume-name", "volumes"),
        (["docker", "network", "ls"], "network-id", "networks"),
    ],
)
def test_runner_fails_cleanup_when_project_resources_remain(
    monkeypatch, command_prefix, stdout, message
):
    def fake_run(command, **_kwargs):
        if command[: len(command_prefix)] == command_prefix:
            return SimpleNamespace(returncode=0, stdout=stdout)
        return SimpleNamespace(returncode=0, stdout="")

    monkeypatch.setattr(RUNNER.subprocess, "run", fake_run)
    with pytest.raises(RuntimeError, match=message):
        RUNNER._cleanup_project(["docker", "compose"], "qa")


def test_runner_fails_cleanup_when_project_image_remains(monkeypatch):
    def fake_run(command, **_kwargs):
        if command[1:3] == ["image", "ls"]:
            return SimpleNamespace(returncode=0, stdout="qa-platform:latest\n")
        return SimpleNamespace(returncode=0, stdout="")

    monkeypatch.setattr(RUNNER.subprocess, "run", fake_run)
    with pytest.raises(RuntimeError, match="image"):
        RUNNER._cleanup_project(["docker", "compose"], "qa")


@pytest.mark.parametrize(("snapshot_status", "expected_exit"), [("PASS", 0), ("FAIL", 2)])
def test_runner_captures_database_before_teardown_and_gates_exit(
    monkeypatch, tmp_path, snapshot_status, expected_exit, capsys
):
    events = []
    project = "d06-order-test"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            str(RUNNER_PATH),
            "--project",
            project,
            "--duration-seconds",
            "1",
            "--workload-log",
            str(tmp_path / "workload.jsonl"),
        ],
    )
    monkeypatch.setattr(RUNNER, "_free_port", iter((21001, 21002, 21003)).__next__)

    def fake_subprocess_run(command, **_kwargs):
        if command[:2] == ["docker", "inspect"]:
            return SimpleNamespace(returncode=0, stdout="[]")
        return SimpleNamespace(returncode=0, stdout="")

    def fake_workload(*_args, **_kwargs):
        events.append("workload")
        return 0, '{"status":"PASS"}'

    def fake_snapshot(**kwargs):
        events.append("snapshot")
        assert kwargs["project"] == project
        assert kwargs["output"] == tmp_path / f"{project}-final-db-snapshot.json"
        return {"status": snapshot_status}

    monkeypatch.setattr(RUNNER.subprocess, "run", fake_subprocess_run)
    monkeypatch.setattr(RUNNER, "_capture_runtime_inventory", lambda *_args, **_kwargs: {})
    monkeypatch.setattr(RUNNER, "_run_workload", fake_workload)
    monkeypatch.setattr(RUNNER, "_capture_final_database_snapshot", fake_snapshot)
    monkeypatch.setattr(
        RUNNER,
        "_audit_workload_output",
        lambda *_args, **_kwargs: {"status": "PASS", "failures": []},
    )

    def cleanup(*_args, **_kwargs):
        events.append("cleanup")

    monkeypatch.setattr(RUNNER, "_cleanup_project", cleanup)

    assert RUNNER.main() == expected_exit
    assert events == ["workload", "snapshot", "cleanup"]
    assert json.loads(capsys.readouterr().out)["final_db_snapshot"]["status"] == snapshot_status


def test_soak_requires_resource_and_database_time_series_for_full_coverage():
    result = SOAK._sampling_coverage(
        86400,
        60,
        1440,
        {
            "samples": 1380,
            "containers": {f"project-{name}-1": {} for name in ("postgres", "platform", "gateway")},
        },
        [{"bytes": 10}] * 1200,
        "project",
    )

    assert result["complete"] is True
    assert result["resource_samples_required"] == 1152
    assert result["db_samples_required"] == 1152


def test_soak_rejects_missing_resource_or_database_series():
    result = SOAK._sampling_coverage(
        86400,
        60,
        1440,
        {"samples": 20, "containers": {"project-platform-1": {}}},
        [{"bytes": 10}],
        "project",
    )

    assert result["complete"] is False
    assert set(result["missing_containers"]) == {
        "project-postgres-1",
        "project-gateway-1",
    }


def test_runner_audits_final_summary_and_accepts_complete_run():
    summary = _valid_workload_summary()
    stdout = '{"progress": true}\n' + json.dumps(summary) + "\n"

    result = RUNNER._audit_workload_output(
        stdout,
        project="qa",
        duration_seconds=86400,
        interval_seconds=60,
        stats_interval_seconds=60,
    )

    assert result["status"] == "PASS"
    assert result["failures"] == []
    assert result["resource_samples_required"] == 1152
    assert result["database_samples_required"] == 1152


@pytest.mark.parametrize(
    ("mutate", "expected_failure"),
    [
        (lambda d: d["resource_samples"].update(samples=100), "resource_sample_coverage"),
        (
            lambda d: d["postgres_data_directory_samples"].__setitem__(
                slice(None), d["postgres_data_directory_samples"][:100]
            ),
            "database_sample_coverage",
        ),
        (lambda d: d["container_memory_trend"].pop("qa-gateway-1"), "memory_trend_coverage"),
        (lambda d: d.update(error_count=1), "request_errors"),
        (lambda d: d.update(isolation_violations=1), "identity_isolation"),
        (lambda d: d.update(users=4), "user_count"),
        (lambda d: d.update(concurrency=5), "concurrency"),
        (lambda d: d.update(interval_seconds=30), "workload_interval"),
        (lambda d: d["latency_ms"].update(p95=None), "latency_p95_invalid"),
        (
            lambda d: d["postgres_data_directory_samples"].__setitem__(
                1,
                {
                    "elapsed_seconds": d["postgres_data_directory_samples"][0]["elapsed_seconds"],
                    "bytes": 1001,
                },
            ),
            "database_sample_time_not_monotonic",
        ),
        (lambda d: d.update(duration_seconds=80000), "elapsed_duration"),
        (
            lambda d: d["container_memory_trend"]["qa-platform-1"].update(
                peak_bytes=int(1024**3 * 0.8) + 1
            ),
            "memory_headroom_budget",
        ),
        (
            lambda d: d["container_memory_trend"]["qa-platform-1"].update(
                last_bytes=100 + 200 * 1024**2,
                peak_bytes=100 + 200 * 1024**2,
            ),
            "memory_growth_budget",
        ),
    ],
)
def test_runner_rejects_incomplete_final_summary(mutate, expected_failure):
    summary = copy.deepcopy(_valid_workload_summary())
    mutate(summary)

    result = RUNNER._audit_workload_output(
        json.dumps(summary),
        project="qa",
        duration_seconds=86400,
        interval_seconds=60,
        stats_interval_seconds=60,
    )

    assert result["status"] == "FAIL"
    assert expected_failure in result["failures"]


def test_runner_rejects_missing_final_json_summary():
    with pytest.raises(RuntimeError, match="final JSON summary"):
        RUNNER._audit_workload_output(
            '{"progress": true}',
            project="qa",
            duration_seconds=86400,
            interval_seconds=60,
            stats_interval_seconds=60,
        )
