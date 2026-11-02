import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
AUDIT_PATH = ROOT / "in-depth test/scripts/audit_d06_candidate.py"
SPEC = importlib.util.spec_from_file_location("audit_d06_candidate", AUDIT_PATH)
assert SPEC is not None and SPEC.loader is not None
AUDIT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(AUDIT)


def _rows(project="qa"):
    names = [f"{project}-{service}-1" for service in ("platform", "gateway", "postgres")]

    def full(elapsed):
        return {
            "project": project,
            "watch_elapsed_seconds": elapsed,
            "present_containers": names,
            "containers": {
                name: {
                    "id": name,
                    "status": "running",
                    "health": "healthy",
                    "restart_count": 0,
                    "oom_killed": False,
                }
                for name in names
            },
            "stats": {
                name: {
                    "cpu": "1%",
                    "memory": "10MiB / 1GiB" if name.endswith("-platform-1") else "10MiB / 512MiB",
                }
                for name in names
            },
        }

    partial = {"project": project, "watch_elapsed_seconds": 1, "present_containers": [names[0]]}
    shutdown_partial = {
        "project": project,
        "watch_elapsed_seconds": 184,
        "present_containers": names[:2],
    }
    return [
        {"project": project, "watch_elapsed_seconds": 0, "present_containers": []},
        partial,
        full(5),
        full(65),
        full(125),
        shutdown_partial,
        {"project": project, "watch_elapsed_seconds": 185, "present_containers": []},
    ]


def _audit(rows, duration_seconds=120, interval_seconds=60):
    import json

    return AUDIT._audit_watch_log(
        "\n".join(json.dumps(row) for row in rows),
        project="qa",
        duration_seconds=duration_seconds,
        interval_seconds=interval_seconds,
    )


def _write_final_artifacts(tmp_path: Path, project="qa"):
    inventory_path = tmp_path / f"{project}-runtime-inventory.json"
    snapshot_path = tmp_path / f"{project}-final-db-snapshot.json"
    barrier_path = tmp_path / f"{project}-snapshot-barrier-guard-v2.json"
    ports = {"platform": "23463", "gateway": "62955", "postgres": "24739"}
    limits = {
        "platform": (1024**3, 1_000_000_000),
        "gateway": (512 * 1024**2, 500_000_000),
        "postgres": (512 * 1024**2, 500_000_000),
    }
    services = {}
    for service, (memory, nano_cpus) in limits.items():
        services[service] = {
            "container_id": f"id-{service}",
            "memory_bytes": memory,
            "nano_cpus": nano_cpus,
            "ports": {f"{service}/tcp": [{"HostIp": "127.0.0.1", "HostPort": ports[service]}]},
        }
    inventory_path.write_text(
        json.dumps({"project": project, "services": services}), encoding="utf-8"
    )
    summary = {
        "status": "PASS",
        "duration_seconds": 86400,
        "target_duration_seconds": 86400,
        "cycles": 1,
        "writes_attempted": 25,
        "writes_succeeded": 25,
        "recalls_attempted": 5,
        "recalls_succeeded": 5,
        "error_count": 0,
        "isolation_violations": 0,
        "users": 5,
    }
    snapshot_path.write_text(
        json.dumps(
            {
                "status": "PASS",
                "failures": [],
                "captured_at_utc": "2026-10-16T00:00:00+00:00",
                "workload": summary,
                "database": {
                    "active_rows": 25,
                    "nonactive_rows": 0,
                    "null_identity_rows": 0,
                    "threads": 1,
                    "tenants": 5,
                    "users": 5,
                    "malformed_threads": 0,
                    "per_identity_anomalies": 0,
                },
            }
        ),
        encoding="utf-8",
    )
    barrier_path.write_text(
        json.dumps(
            {
                "project": project,
                "status": "PASS",
                "snapshot_status": "PASS",
                "summary_observed": True,
                "runner_was_stopped": True,
            }
        ),
        encoding="utf-8",
    )
    return inventory_path, snapshot_path, summary


def test_snapshot_barrier_audit_requires_all_terminal_safety_evidence(tmp_path):
    barrier_path = tmp_path / "barrier.json"
    barrier_path.write_text(
        json.dumps(
            {
                "project": "qa",
                "status": "PASS",
                "snapshot_status": "PASS",
                "summary_observed": True,
                "runner_was_stopped": True,
            }
        )
    )

    assert AUDIT._audit_snapshot_barrier(barrier_path, project="qa") == {
        "status": "PASS",
        "failures": [],
    }

    barrier_path.write_text(json.dumps({"project": "qa", "status": "WAITING"}))
    result = AUDIT._audit_snapshot_barrier(barrier_path, project="qa")

    assert result["status"] == "FAIL"
    assert result["failures"] == [
        "snapshot_barrier_not_pass",
        "snapshot_barrier_snapshot_not_pass",
        "snapshot_barrier_summary_missing",
        "snapshot_barrier_runner_stop_not_confirmed",
    ]


def test_snapshot_barrier_audit_fails_when_artifact_is_missing(tmp_path):
    result = AUDIT._audit_snapshot_barrier(tmp_path / "missing.json", project="qa")

    assert result == {
        "status": "FAIL",
        "failures": ["snapshot_barrier_missing_or_invalid"],
    }


def test_runtime_audit_accepts_continuous_healthy_services_and_clean_teardown():
    result = _audit(_rows())

    assert result["status"] == "PASS"
    assert result["healthy_service_samples"] == 3
    assert result["observed_duration_seconds"] == 120
    assert result["teardown_observed"] is True


def test_runtime_audit_rejects_restart_and_oom():
    rows = _rows()
    rows[2]["containers"]["qa-gateway-1"]["restart_count"] = 1
    rows[2]["containers"]["qa-postgres-1"]["oom_killed"] = True

    result = _audit(rows)

    assert result["status"] == "FAIL"
    assert "service_restarted" in result["failures"]
    assert "service_oom_state" in result["failures"]


def test_runtime_audit_parses_resource_values_and_checks_observer_memory_budget():
    rows = _rows()
    rows[2]["stats"]["qa-platform-1"]["memory"] = "900MiB / 1GiB"

    result = _audit(rows)

    assert result["status"] == "FAIL"
    assert "observer_memory_headroom_budget" in result["failures"]
    assert result["memory_trend"]["qa-platform-1"]["peak_bytes"] == 900 * 1024**2


def test_runtime_audit_rejects_malformed_cpu_memory_and_effective_memory_limit():
    rows = _rows()
    rows[2]["stats"]["qa-platform-1"]["cpu"] = "unknown"
    rows[2]["stats"]["qa-gateway-1"]["memory"] = "10 elephants / 512MiB"
    rows[2]["stats"]["qa-postgres-1"]["memory"] = "10MiB / 1GiB"

    result = _audit(rows)

    assert result["status"] == "FAIL"
    assert "invalid_cpu_stats" in result["failures"]
    assert "invalid_memory_stats" in result["failures"]
    assert "memory_limit_mismatch" in result["failures"]


def test_runtime_audit_rejects_gaps_missing_coverage_and_unobserved_teardown():
    rows = _rows()
    rows.pop()
    rows[-1]["watch_elapsed_seconds"] = 400

    result = _audit(rows, duration_seconds=240)

    assert result["status"] == "FAIL"
    assert "project_teardown_not_observed" in result["failures"]
    assert "observer_sampling_gap" in result["failures"]
    assert "observer_sample_coverage" in result["failures"]


def test_runtime_audit_rejects_enough_samples_with_insufficient_elapsed_coverage():
    rows = _rows()
    rows.pop(4)

    result = _audit(rows, duration_seconds=120)

    assert result["healthy_service_samples"] == 2
    assert result["observed_duration_seconds"] == 60
    assert result["status"] == "FAIL"
    assert "observer_duration_coverage" in result["failures"]


def test_postrun_port_audit_requires_every_captured_port_to_be_released():
    clean = AUDIT._audit_released_host_ports([62955, 23463, 24739], "")
    occupied = AUDIT._audit_released_host_ports(
        [62955, 23463, 24739],
        "LISTEN 0 4096 127.0.0.1:62955 0.0.0.0:*\nLISTEN 0 4096 127.0.0.1:23463 0.0.0.0:*\n",
    )

    assert clean["status"] == "PASS"
    assert clean["checked_ports"] == [23463, 24739, 62955]
    assert occupied["status"] == "FAIL"
    assert occupied["occupied_ports"] == [23463, 62955]
    assert "host_ports_still_listening" in occupied["failures"]


def test_postrun_port_audit_rejects_missing_or_invalid_inventory():
    assert "invalid_host_port_inventory" in AUDIT._audit_released_host_ports([], "")["failures"]
    assert (
        "invalid_host_port_inventory" in AUDIT._audit_released_host_ports([62955], "")["failures"]
    )
    assert (
        "invalid_host_port_inventory"
        in AUDIT._audit_released_host_ports([62955, 62955, 24739], "")["failures"]
    )
    assert (
        "invalid_host_port_inventory" in AUDIT._audit_released_host_ports([70000], "")["failures"]
    )


def test_runtime_inventory_rejects_cpu_drift_and_mismatched_ports(tmp_path):
    inventory_path, _snapshot_path, _summary = _write_final_artifacts(tmp_path)
    port_result = AUDIT._audit_runtime_inventory(
        inventory_path,
        project="qa",
        expected_ports=[62955, 23463, 24740],
    )
    assert "host_port_inventory_mismatch" in port_result["failures"]

    inventory = json.loads(inventory_path.read_text())
    inventory["services"]["platform"]["nano_cpus"] = 500_000_000
    inventory_path.write_text(json.dumps(inventory))

    result = AUDIT._audit_runtime_inventory(
        inventory_path,
        project="qa",
        expected_ports=[62955, 23463, 24739],
    )

    assert result["status"] == "FAIL"
    assert "runtime_cpu_limit_mismatch" in result["failures"]


def test_snapshot_audit_rejects_database_counts_that_disagree_with_summary(tmp_path):
    _inventory_path, snapshot_path, summary = _write_final_artifacts(tmp_path)
    snapshot = json.loads(snapshot_path.read_text())
    snapshot["database"]["active_rows"] = 26
    snapshot_path.write_text(json.dumps(snapshot))

    result = AUDIT._audit_final_db_snapshot(snapshot_path, project="qa", summary=summary)

    assert result["status"] == "FAIL"
    assert "final_db_snapshot_row_count_mismatch" in result["failures"]


def test_docker_residue_audit_fails_for_leftover_resources_and_images(monkeypatch):
    def fake_run(command, **_kwargs):
        if command[1:3] == ["ps", "-a"]:
            output = "container-id\n"
        elif command[1:3] == ["volume", "ls"]:
            output = "qa-data\n"
        elif command[1:3] == ["network", "ls"]:
            output = "qa_default\n"
        elif command[1:3] == ["image", "ls"]:
            output = "qa-platform:latest\nother/image:stable\n"
        else:
            raise AssertionError(command)
        return SimpleNamespace(returncode=0, stdout=output)

    monkeypatch.setattr(AUDIT.subprocess, "run", fake_run)

    result = AUDIT._audit_docker_residue("qa")

    assert result["status"] == "FAIL"
    assert result["failures"] == ["docker_project_resources_remain"]
    assert result["remaining"] == {
        "containers": ["container-id"],
        "volumes": ["qa-data"],
        "networks": ["qa_default"],
        "images": ["qa-platform:latest"],
    }


def test_docker_residue_audit_fails_closed_when_a_probe_fails(monkeypatch):
    def fake_run(command, **_kwargs):
        code = 1 if command[1:3] == ["network", "ls"] else 0
        return SimpleNamespace(returncode=code, stdout="")

    monkeypatch.setattr(AUDIT.subprocess, "run", fake_run)

    result = AUDIT._audit_docker_residue("qa")

    assert result["status"] == "FAIL"
    assert result["failures"] == ["docker_networks_probe_failed"]


def test_docker_residue_audit_fails_closed_when_docker_is_unavailable(monkeypatch):
    def missing_docker(*_args, **_kwargs):
        raise FileNotFoundError("docker")

    monkeypatch.setattr(AUDIT.subprocess, "run", missing_docker)

    result = AUDIT._audit_docker_residue("qa")

    assert result["status"] == "FAIL"
    assert result["failures"] == [
        "docker_containers_probe_unavailable",
        "docker_images_probe_unavailable",
        "docker_networks_probe_unavailable",
        "docker_volumes_probe_unavailable",
    ]


def test_final_audit_fails_when_a_captured_port_is_still_listening(monkeypatch, tmp_path):
    runner_log = tmp_path / "runner.jsonl"
    workload_log = tmp_path / "workload.jsonl"
    watch_log = tmp_path / "watch.jsonl"
    runner_log.write_text(
        json.dumps(
            {
                "compose_project": "qa",
                "cleanup": "PASS",
                "workload_return_code": 0,
            }
        )
    )
    workload_log.write_text("summary")
    watch_log.write_text("samples")
    monkeypatch.setattr(
        AUDIT.RUNNER,
        "_audit_workload_output",
        lambda *_args, **_kwargs: {"status": "PASS"},
    )
    monkeypatch.setattr(
        AUDIT,
        "_audit_watch_log",
        lambda *_args, **_kwargs: {"status": "PASS"},
    )

    def fake_run(command, **_kwargs):
        output = "LISTEN 0 4096 127.0.0.1:62955 0.0.0.0:*\n" if command[0] == "ss" else ""
        return SimpleNamespace(returncode=0, stdout=output)

    monkeypatch.setattr(AUDIT.subprocess, "run", fake_run)

    result = AUDIT.audit(
        project="qa",
        duration_seconds=86400,
        interval_seconds=60,
        runner_log=runner_log,
        workload_log=workload_log,
        watch_log=watch_log,
        host_ports=[62955, 23463, 24739],
    )

    assert result["status"] == "FAIL"
    assert result["host_ports"]["occupied_ports"] == [62955]


def test_final_audit_fails_closed_when_ss_is_unavailable(monkeypatch, tmp_path):
    runner_log = tmp_path / "runner.jsonl"
    workload_log = tmp_path / "workload.jsonl"
    watch_log = tmp_path / "watch.jsonl"
    runner_log.write_text(
        json.dumps(
            {
                "compose_project": "qa",
                "cleanup": "PASS",
                "workload_return_code": 0,
            }
        )
    )
    workload_log.write_text("summary")
    watch_log.write_text("samples")
    monkeypatch.setattr(
        AUDIT.RUNNER,
        "_audit_workload_output",
        lambda *_args, **_kwargs: {"status": "PASS"},
    )
    monkeypatch.setattr(
        AUDIT,
        "_audit_watch_log",
        lambda *_args, **_kwargs: {"status": "PASS"},
    )

    def fake_run(command, **_kwargs):
        if command[0] == "ss":
            raise FileNotFoundError("ss")
        return SimpleNamespace(returncode=0, stdout="")

    monkeypatch.setattr(AUDIT.subprocess, "run", fake_run)

    result = AUDIT.audit(
        project="qa",
        duration_seconds=86400,
        interval_seconds=60,
        runner_log=runner_log,
        workload_log=workload_log,
        watch_log=watch_log,
        host_ports=[62955, 23463, 24739],
    )

    assert result["status"] == "FAIL"
    assert result["host_ports"]["failures"] == ["host_port_probe_unavailable"]


def test_final_audit_passes_port_gate_when_all_ports_are_released(monkeypatch, tmp_path):
    monkeypatch.setattr(AUDIT, "ROOT", tmp_path)
    runner_log = tmp_path / "runner.jsonl"
    workload_log = tmp_path / "workload.jsonl"
    watch_log = tmp_path / "watch.jsonl"
    runner_log.write_text(
        json.dumps(
            {
                "compose_project": "qa",
                "cleanup": "PASS",
                "workload_return_code": 0,
            }
        )
    )
    inventory_path, snapshot_path, summary = _write_final_artifacts(tmp_path)
    default_result_dir = tmp_path / "in-depth test/results"
    default_result_dir.mkdir(parents=True)
    (default_result_dir / "qa-snapshot-barrier-guard-v2.json").write_text(
        (tmp_path / "qa-snapshot-barrier-guard-v2.json").read_text(), encoding="utf-8"
    )
    workload_log.write_text(json.dumps(summary) + "\n")
    watch_log.write_text("samples")
    monkeypatch.setattr(
        AUDIT.RUNNER,
        "_audit_workload_output",
        lambda *_args, **_kwargs: {"status": "PASS"},
    )
    monkeypatch.setattr(
        AUDIT,
        "_audit_watch_log",
        lambda *_args, **_kwargs: {
            "status": "PASS",
            "container_ids": {
                "qa-platform-1": "id-plat",
                "qa-gateway-1": "id-gate",
                "qa-postgres-1": "id-post",
            },
        },
    )
    monkeypatch.setattr(
        AUDIT.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(returncode=0, stdout=""),
    )

    result = AUDIT.audit(
        project="qa",
        duration_seconds=86400,
        interval_seconds=60,
        runner_log=runner_log,
        workload_log=workload_log,
        watch_log=watch_log,
        host_ports=[62955, 23463, 24739],
        runtime_inventory=inventory_path,
        db_snapshot=snapshot_path,
    )

    assert result["status"] == "PASS"
    assert result["host_ports"]["checked_ports"] == [23463, 24739, 62955]
    assert result["runtime_inventory"]["status"] == "PASS"
    assert result["final_database_snapshot"]["status"] == "PASS"
    assert result["snapshot_barrier"] == {"status": "PASS", "failures": []}


def test_final_audit_fails_when_terminal_database_snapshot_is_missing(monkeypatch, tmp_path):
    runner_log = tmp_path / "runner.jsonl"
    workload_log = tmp_path / "workload.jsonl"
    watch_log = tmp_path / "watch.jsonl"
    inventory_path, _snapshot_path, summary = _write_final_artifacts(tmp_path)
    runner_log.write_text(
        json.dumps({"compose_project": "qa", "cleanup": "PASS", "workload_return_code": 0})
    )
    workload_log.write_text(json.dumps(summary) + "\n")
    watch_log.write_text("samples")
    monkeypatch.setattr(
        AUDIT.RUNNER,
        "_audit_workload_output",
        lambda *_args, **_kwargs: {"status": "PASS"},
    )
    monkeypatch.setattr(
        AUDIT,
        "_audit_watch_log",
        lambda *_args, **_kwargs: {
            "status": "PASS",
            "container_ids": {
                "qa-platform-1": "id-platform",
                "qa-gateway-1": "id-gateway",
                "qa-postgres-1": "id-postgres",
            },
        },
    )
    monkeypatch.setattr(
        AUDIT.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(returncode=0, stdout=""),
    )

    result = AUDIT.audit(
        project="qa",
        duration_seconds=86400,
        interval_seconds=60,
        runner_log=runner_log,
        workload_log=workload_log,
        watch_log=watch_log,
        host_ports=[62955, 23463, 24739],
        runtime_inventory=inventory_path,
        db_snapshot=tmp_path / "missing-final-db.json",
        snapshot_barrier=tmp_path / "qa-snapshot-barrier-guard-v2.json",
    )

    assert result["status"] == "FAIL"
    assert "final_db_snapshot_missing_or_invalid" in result["final_database_snapshot"]["failures"]


def test_final_audit_fails_when_docker_reports_project_residue(monkeypatch, tmp_path):
    runner_log = tmp_path / "runner.jsonl"
    workload_log = tmp_path / "workload.jsonl"
    watch_log = tmp_path / "watch.jsonl"
    runner_log.write_text(
        json.dumps(
            {
                "compose_project": "qa",
                "cleanup": "PASS",
                "workload_return_code": 0,
            }
        )
    )
    workload_log.write_text("summary")
    watch_log.write_text("samples")
    monkeypatch.setattr(
        AUDIT.RUNNER,
        "_audit_workload_output",
        lambda *_args, **_kwargs: {"status": "PASS"},
    )
    monkeypatch.setattr(
        AUDIT,
        "_audit_watch_log",
        lambda *_args, **_kwargs: {"status": "PASS"},
    )

    def fake_run(command, **_kwargs):
        output = "container-id\n" if command[1:3] == ["ps", "-a"] else ""
        return SimpleNamespace(returncode=0, stdout=output)

    monkeypatch.setattr(AUDIT.subprocess, "run", fake_run)

    result = AUDIT.audit(
        project="qa",
        duration_seconds=86400,
        interval_seconds=60,
        runner_log=runner_log,
        workload_log=workload_log,
        watch_log=watch_log,
        host_ports=[62955, 23463, 24739],
    )

    assert result["status"] == "FAIL"
    assert result["docker_residue"]["remaining"]["containers"] == ["container-id"]


def test_final_audit_fails_closed_when_docker_is_unavailable(monkeypatch, tmp_path):
    runner_log = tmp_path / "runner.jsonl"
    workload_log = tmp_path / "workload.jsonl"
    watch_log = tmp_path / "watch.jsonl"
    runner_log.write_text(
        json.dumps(
            {
                "compose_project": "qa",
                "cleanup": "PASS",
                "workload_return_code": 0,
            }
        )
    )
    workload_log.write_text("summary")
    watch_log.write_text("samples")
    monkeypatch.setattr(
        AUDIT.RUNNER,
        "_audit_workload_output",
        lambda *_args, **_kwargs: {"status": "PASS"},
    )
    monkeypatch.setattr(
        AUDIT,
        "_audit_watch_log",
        lambda *_args, **_kwargs: {"status": "PASS"},
    )

    def fake_run(command, **_kwargs):
        if command[0] == "docker":
            raise FileNotFoundError("docker")
        return SimpleNamespace(returncode=0, stdout="")

    monkeypatch.setattr(AUDIT.subprocess, "run", fake_run)

    result = AUDIT.audit(
        project="qa",
        duration_seconds=86400,
        interval_seconds=60,
        runner_log=runner_log,
        workload_log=workload_log,
        watch_log=watch_log,
        host_ports=[62955, 23463, 24739],
    )

    assert result["status"] == "FAIL"
    assert "docker_containers_probe_unavailable" in result["docker_residue"]["failures"]
