import importlib.util
import json
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parents[1] / "in-depth test/scripts/d06_final_db_snapshot.py"
_SPEC = importlib.util.spec_from_file_location("d06_final_db_snapshot", _SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
SNAPSHOT = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(SNAPSHOT)
_AUDIT_SCRIPT = Path(__file__).resolve().parents[1] / "in-depth test/scripts/audit_d06_candidate.py"
_AUDIT_SPEC = importlib.util.spec_from_file_location("d06_final_db_snapshot_audit", _AUDIT_SCRIPT)
assert _AUDIT_SPEC is not None and _AUDIT_SPEC.loader is not None
AUDIT = importlib.util.module_from_spec(_AUDIT_SPEC)
_AUDIT_SPEC.loader.exec_module(AUDIT)


def test_read_loopback_dsn_does_not_accept_remote_host(tmp_path):
    proc = tmp_path / "117324"
    proc.mkdir()
    (proc / "environ").write_bytes(
        b"D06_ADMIN_DSN=host=db.internal dbname=agents_memory password=not-for-output\0"
    )
    try:
        SNAPSHOT.read_loopback_dsn(117324, proc_root=tmp_path)
    except ValueError as exc:
        assert "non-loopback" in str(exc)
    else:
        raise AssertionError("remote database host must be rejected")


def test_read_loopback_dsn_rejects_remote_hostaddr_even_with_loopback_host(tmp_path):
    proc = tmp_path / "117324"
    proc.mkdir()
    (proc / "environ").write_bytes(
        b"D06_ADMIN_DSN=host=127.0.0.1 hostaddr=192.0.2.44 dbname=agents_memory\0"
    )
    try:
        SNAPSHOT.read_loopback_dsn(117324, proc_root=tmp_path)
    except ValueError as exc:
        assert "non-loopback" in str(exc)
    else:
        raise AssertionError("remote hostaddr must be rejected")


def test_final_workload_summary_ignores_progress_and_reads_terminal_json(tmp_path):
    log = tmp_path / "workload.jsonl"
    log.write_text(
        json.dumps({"progress": True, "cycles": 10})
        + "\n"
        + json.dumps({"status": "PASS", "target_duration_seconds": 86400, "cycles": 20})
        + "\n"
    )
    assert SNAPSHOT.final_workload_summary(log)["cycles"] == 20


def test_evaluate_requires_database_to_match_terminal_workload():
    summary = {
        "status": "PASS",
        "duration_seconds": 86400,
        "target_duration_seconds": 86400,
        "cycles": 680,
        "users": 5,
        "writes_attempted": 17000,
        "writes_succeeded": 17000,
        "recalls_attempted": 3400,
        "recalls_succeeded": 3400,
        "error_count": 0,
        "isolation_violations": 0,
    }
    database = {
        "active_rows": 17000,
        "nonactive_rows": 0,
        "null_identity_rows": 0,
        "threads": 680,
        "tenants": 5,
        "users": 5,
        "malformed_threads": 0,
        "per_identity_anomalies": 0,
    }
    assert SNAPSHOT.evaluate(summary, database)["status"] == "PASS"
    summary["recalls_attempted"] = 0
    result = SNAPSHOT.evaluate(summary, database)
    assert result["status"] == "FAIL"
    assert "recalls_do_not_match_cycles" in result["failures"]
    summary["recalls_attempted"] = 3400
    summary["duration_seconds"] = 86399
    assert "workload_duration_below_target" in SNAPSHOT.evaluate(summary, database)["failures"]
    summary["duration_seconds"] = 86400
    database["active_rows"] += 25
    result = SNAPSHOT.evaluate(summary, database)
    assert result["status"] == "FAIL"
    assert "database_rows_do_not_match_successful_writes" in result["failures"]


def test_capture_final_snapshot_persists_project_bound_result_before_return(monkeypatch, tmp_path):
    summary = {
        "status": "PASS",
        "duration_seconds": 86400,
        "target_duration_seconds": 86400,
        "cycles": 1,
        "users": 5,
        "writes_attempted": 25,
        "writes_succeeded": 25,
        "recalls_attempted": 5,
        "recalls_succeeded": 5,
        "error_count": 0,
        "isolation_violations": 0,
    }
    workload_log = tmp_path / "workload.jsonl"
    workload_log.write_text(json.dumps(summary) + "\n")

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    monkeypatch.setattr(SNAPSHOT, "_connect_loopback", lambda _dsn: Connection())
    monkeypatch.setattr(
        SNAPSHOT,
        "_database_aggregate_on_connection",
        lambda _connection: {
            "active_rows": 25,
            "nonactive_rows": 0,
            "null_identity_rows": 0,
            "threads": 1,
            "tenants": 5,
            "users": 5,
            "malformed_threads": 0,
            "per_identity_anomalies": 0,
        },
    )

    output = tmp_path / "final-db-snapshot.json"
    result = SNAPSHOT.capture_final_snapshot(
        dsn="redacted-dsn",
        workload_log=workload_log,
        output=output,
        project="d06-test",
    )

    assert result["status"] == "PASS"
    assert result["project"] == "d06-test"
    assert json.loads(output.read_text()) == result
    assert "redacted-dsn" not in output.read_text()
    audit = AUDIT._audit_final_db_snapshot(output, project="d06-test", summary=summary)
    assert audit["status"] == "PASS"
    assert audit["failures"] == []


def test_run_opens_loopback_connection_before_waiting_for_terminal_summary(monkeypatch, tmp_path):
    events = []
    proc = tmp_path / "proc" / "117324"
    proc.mkdir(parents=True)
    (proc / "environ").write_bytes(b"D06_ADMIN_DSN=host=127.0.0.1 dbname=agents_memory\0")
    workload_log = tmp_path / "workload.jsonl"
    workload_log.write_text("terminal summary is mocked\n")

    class Connection:
        class Info:
            hostaddr = "127.0.0.1"

        info = Info()

        def close(self):
            events.append("close")

    connection = Connection()

    def connect(*_args, **_kwargs):
        events.append("connect")
        return connection

    def summary(*_args, **_kwargs):
        events.append("summary")
        return {
            "status": "PASS",
            "duration_seconds": 86400,
            "target_duration_seconds": 86400,
            "cycles": 1,
            "users": 5,
            "writes_attempted": 25,
            "writes_succeeded": 25,
            "recalls_attempted": 5,
            "recalls_succeeded": 5,
            "error_count": 0,
            "isolation_violations": 0,
        }

    monkeypatch.setattr(SNAPSHOT.psycopg, "connect", connect)
    monkeypatch.setattr(SNAPSHOT, "final_workload_summary", summary)
    monkeypatch.setattr(
        SNAPSHOT,
        "_database_connection_counts",
        lambda _connection: {
            "connections": 3,
            "active_connections": 0,
            "idle_connections": 3,
            "idle_in_transaction_connections": 0,
            "max_connections": 100,
        },
    )
    monkeypatch.setattr(
        SNAPSHOT,
        "_database_aggregate_on_connection",
        lambda _connection: {
            "active_rows": 25,
            "nonactive_rows": 0,
            "null_identity_rows": 0,
            "threads": 1,
            "tenants": 5,
            "users": 5,
            "malformed_threads": 0,
            "per_identity_anomalies": 0,
        },
    )

    result = SNAPSHOT.run(
        pid=117324,
        workload_log=workload_log,
        output=tmp_path / "snapshot.json",
        timeout_seconds=1,
        poll_interval_seconds=0.001,
        proc_root=tmp_path / "proc",
    )

    assert result["status"] == "PASS"
    assert events.index("connect") < events.index("summary")
    assert events[-1] == "close"
    observation = result["connection_observation"]
    assert observation["valid_samples"] == 2
    assert observation["sample_errors"] == 0
    assert observation["coverage_status"] == "PARTIAL"
    assert "does not determine database snapshot status" in observation["scope"]


def test_connection_observation_requires_coverage_boundaries_and_small_gaps(tmp_path):
    log = tmp_path / "connections.jsonl"
    log.write_text(
        "\n".join(
            json.dumps(
                {
                    "elapsed_seconds": elapsed,
                    "connections": 4,
                    "max_connections": 100,
                }
            )
            for elapsed in (0, 60, 120, 180)
        )
        + "\n"
    )
    complete = SNAPSHOT._summarize_connection_samples(
        log, started_at_utc="start", target_duration_seconds=180, interval_seconds=60
    )
    assert complete["coverage_status"] == "FULL"
    assert complete["max_gap_seconds"] == 60

    log.write_text(
        "\n".join(
            json.dumps(
                {
                    "elapsed_seconds": elapsed,
                    "connections": 4,
                    "max_connections": 100,
                }
            )
            for elapsed in (0, 60, 180)
        )
        + "\n"
    )
    gap = SNAPSHOT._summarize_connection_samples(
        log, started_at_utc="start", target_duration_seconds=180, interval_seconds=60
    )
    assert gap["coverage_status"] == "FULL"  # Two intervals is the configured tolerance.
    assert gap["max_gap_seconds"] == 120

    log.write_text(
        json.dumps({"elapsed_seconds": 30, "connections": 4, "max_connections": 100})
        + "\n"
        + json.dumps({"elapsed_seconds": 180, "sample_error_type": "OperationalError"})
        + "\n"
        + json.dumps({"elapsed_seconds": 180, "connections": 4, "max_connections": 100})
        + "\n"
    )
    partial = SNAPSHOT._summarize_connection_samples(
        log, started_at_utc="start", target_duration_seconds=180, interval_seconds=60
    )
    assert partial["coverage_status"] == "ERRORS"
    assert partial["full_soak_coverage"] is False


def test_run_reconnects_with_consistent_keepalives_after_sample_failure(monkeypatch, tmp_path):
    proc = tmp_path / "proc" / "117324"
    proc.mkdir(parents=True)
    (proc / "environ").write_bytes(b"D06_ADMIN_DSN=host=127.0.0.1 dbname=agents_memory\0")
    workload_log = tmp_path / "workload.jsonl"
    workload_log.write_text('{"progress":true}\n')
    clock = [0.0]
    sleeps = [0]
    connections = []
    connect_kwargs = []

    class Connection:
        class Info:
            hostaddr = "127.0.0.1"

        info = Info()
        closed = False

        def close(self):
            self.closed = True

    def fake_connect(_dsn, **kwargs):
        connect_kwargs.append(kwargs)
        connection = Connection()
        connections.append(connection)
        return connection

    def fake_counts(connection):
        # Fail the second observation on the original session, then prove the
        # replacement connection serves both subsequent samples.
        if connection is connections[0] and len(connections) == 1 and sleeps[0] > 0:
            raise SNAPSHOT.psycopg.OperationalError("sanitized test failure")
        return {
            "connections": 3,
            "active_connections": 0,
            "idle_connections": 3,
            "idle_in_transaction_connections": 0,
            "max_connections": 100,
        }

    def fake_sleep(seconds):
        sleeps[0] += 1
        clock[0] += seconds
        if sleeps[0] == 2:
            workload_log.write_text(
                '{"status":"PASS","duration_seconds":86400,'
                '"target_duration_seconds":86400,"cycles":1,"users":5,'
                '"writes_attempted":25,"writes_succeeded":25,'
                '"recalls_attempted":5,"recalls_succeeded":5,'
                '"error_count":0,"isolation_violations":0}\n'
            )

    monkeypatch.setattr(SNAPSHOT.psycopg, "connect", fake_connect)
    monkeypatch.setattr(SNAPSHOT, "_database_connection_counts", fake_counts)
    monkeypatch.setattr(SNAPSHOT.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(SNAPSHOT.time, "sleep", fake_sleep)
    monkeypatch.setattr(
        SNAPSHOT,
        "_database_aggregate_on_connection",
        lambda _connection: {
            "active_rows": 25,
            "nonactive_rows": 0,
            "null_identity_rows": 0,
            "threads": 1,
            "tenants": 5,
            "users": 5,
            "malformed_threads": 0,
            "per_identity_anomalies": 0,
        },
    )

    result = SNAPSHOT.run(
        pid=117324,
        workload_log=workload_log,
        output=tmp_path / "snapshot.json",
        timeout_seconds=180,
        poll_interval_seconds=60,
        proc_root=tmp_path / "proc",
    )

    assert result["status"] == "PASS"
    assert len(connections) == 2
    assert connections[0].closed is True
    assert connections[1].closed is True
    assert connect_kwargs[0] == connect_kwargs[1]
    assert connect_kwargs[0]["keepalives_idle"] == 60
    assert connect_kwargs[0]["keepalives_interval"] == 10
    assert result["connection_observation"]["sample_errors"] == 1
    assert result["connection_observation"]["coverage_status"] == "ERRORS"
