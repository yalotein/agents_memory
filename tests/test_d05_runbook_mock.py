"""Safety regression checks for the documented PostgreSQL backup/restore snippets.

These tests execute the shell examples with mock Docker/curl commands only.
They never contact a daemon, database, or external service.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNBOOK = ROOT / "docs/usage/platform-deployment.md"
FIXED_TIMESTAMP = "20261016T160000Z"
MOCK_DOCKER = r"""#!/usr/bin/env bash
set -euo pipefail
printf '%s\n' "$*" >> "$MOCK_DOCKER_LOG"
if [[ "$*" == *pg_dump* ]]; then
  if [[ "${MOCK_PG_DUMP_EMPTY:-0}" == 1 ]]; then exit 0; fi
  printf 'synthetic-postgres-dump'
  exit "${MOCK_PG_DUMP_EXIT:-0}"
fi
if [[ "$1" == ps ]]; then
  printf '%s' "${MOCK_CONTAINERS:-}"
  exit 0
fi
if [[ "$1" == volume && "$*" == *label=com.docker.compose.project=* ]]; then
  printf '%s' "${MOCK_PROJECT_VOLUMES:-}"
  exit 0
fi
if [[ "$1" == volume && "$*" == *--format* ]]; then
  printf '%s' "${MOCK_VOLUME_NAMES:-}"
  exit 0
fi
exit 0
"""
MOCK_CURL = "#!/usr/bin/env bash\nexit 0\n"
MOCK_DATE = f"""#!/usr/bin/env bash
if [[ "$*" == "-u +%Y%m%dT%H%M%SZ" ]]; then
  printf '%s\\n' '{FIXED_TIMESTAMP}'
else
  exec /usr/bin/date "$@"
fi
"""


def runbook_blocks() -> tuple[str, str]:
    text = RUNBOOK.read_text(encoding="utf-8")
    section = text.split("## Database backup and clean-target restore (partial coverage)", 1)[1]
    section = section.split("## Stop and retain data", 1)[0]
    blocks = re.findall(r"```bash\n(.*?)\n```", section, re.DOTALL)
    if len(blocks) != 2:
        raise AssertionError(f"expected two D05 bash blocks, found {len(blocks)}")
    return blocks[0], blocks[1]


@unittest.skipUnless(
    sys.platform.startswith("linux"),
    "runbook snippets target GNU coreutils (mv -T, sha256sum) on the Linux deploy host",
)
class D05RunbookMockTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.log = self.root / "docker.log"
        self._write_executable(self.bin / "docker", MOCK_DOCKER)
        self._write_executable(self.bin / "curl", MOCK_CURL)
        self._write_executable(self.bin / "date", MOCK_DATE)
        self.source_block, self.restore_block = runbook_blocks()
        self.env = os.environ.copy()
        self.env["PATH"] = f"{self.bin}{os.pathsep}{self.env.get('PATH', '')}"
        self.env["MOCK_DOCKER_LOG"] = str(self.log)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _write_executable(self, path: Path, contents: str) -> None:
        path.write_text(contents, encoding="utf-8")
        path.chmod(0o700)

    def _run(
        self, script: str, *, env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", "-euo", "pipefail", "-c", script],
            cwd=self.root,
            env=env or self.env,
            text=True,
            capture_output=True,
            check=False,
        )

    def _source_script(self, backup_dir: Path) -> str:
        return self.source_block.replace(
            "backup_dir=/secure/backup/location",
            f"backup_dir={shlex.quote(str(backup_dir))}",
        )

    def _restore_script(self, backup_file: Path, project: str, digest: str) -> str:
        script = self.restore_block
        script = script.replace(
            "backup_file=/secure/restore/location/agents-memory-YYYYMMDDTHHMMSSZ.dump",
            f"backup_file={shlex.quote(str(backup_file))}",
        )
        script = script.replace("backup_sha256=PASTE_SOURCE_SHA256_HERE", f"backup_sha256={digest}")
        script = script.replace("project=REPLACE_WITH_UNIQUE_PROJECT_NAME", f"project={project}")
        return script

    def _docker_log(self) -> list[str]:
        return self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []

    def test_valid_backup_publishes_private_nonempty_file(self) -> None:
        backup_dir = self.root / "backup"
        backup_dir.mkdir(mode=0o700)
        result = self._run(self._source_script(backup_dir))
        target = backup_dir / f"agents-memory-{FIXED_TIMESTAMP}.dump"
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(target.read_bytes(), b"synthetic-postgres-dump")
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
        self.assertEqual(list(backup_dir.glob(".agents-memory-backup.*")), [])

    def test_timestamp_collision_preserves_prior_backup_and_skips_dump(self) -> None:
        backup_dir = self.root / "backup"
        backup_dir.mkdir(mode=0o700)
        target = backup_dir / f"agents-memory-{FIXED_TIMESTAMP}.dump"
        target.write_bytes(b"previous-valid-backup")
        self.log.write_text("", encoding="utf-8")
        result = self._run(self._source_script(backup_dir))
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(target.read_bytes(), b"previous-valid-backup")
        self.assertEqual(self._docker_log(), [])

    def test_repeated_backup_run_preserves_first_completed_dump(self) -> None:
        backup_dir = self.root / "backup"
        backup_dir.mkdir(mode=0o700)
        script = self._source_script(backup_dir)
        first = self._run(script)
        target = backup_dir / f"agents-memory-{FIXED_TIMESTAMP}.dump"
        self.assertEqual(first.returncode, 0, first.stderr)
        first_contents = target.read_bytes()
        self.log.write_text("", encoding="utf-8")
        second = self._run(script)
        self.assertNotEqual(second.returncode, 0)
        self.assertEqual(target.read_bytes(), first_contents)
        self.assertEqual(self._docker_log(), [])

    def test_pg_dump_failure_removes_only_temp_file(self) -> None:
        backup_dir = self.root / "backup"
        backup_dir.mkdir(mode=0o700)
        env = self.env | {"MOCK_PG_DUMP_EXIT": "42"}
        result = self._run(self._source_script(backup_dir), env=env)
        target = backup_dir / f"agents-memory-{FIXED_TIMESTAMP}.dump"
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(target.exists())
        self.assertEqual(list(backup_dir.glob(".agents-memory-backup.*")), [])

    def test_empty_pg_dump_is_rejected(self) -> None:
        backup_dir = self.root / "backup"
        backup_dir.mkdir(mode=0o700)
        env = self.env | {"MOCK_PG_DUMP_EMPTY": "1"}
        result = self._run(self._source_script(backup_dir), env=env)
        target = backup_dir / f"agents-memory-{FIXED_TIMESTAMP}.dump"
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(target.exists())
        self.assertEqual(list(backup_dir.glob(".agents-memory-backup.*")), [])

    def test_no_clobber_rename_preserves_concurrent_target(self) -> None:
        backup_dir = self.root / "backup"
        backup_dir.mkdir(mode=0o700)
        real_mv = shutil.which("mv")
        assert real_mv is not None
        self._write_executable(
            self.bin / "mv",
            f"""#!/usr/bin/env bash
set -euo pipefail
dest=${{@: -1}}
printf 'concurrent-valid-backup' > "$dest"
exec {shlex.quote(real_mv)} "$@"
""",
        )
        result = self._run(self._source_script(backup_dir))
        target = backup_dir / f"agents-memory-{FIXED_TIMESTAMP}.dump"
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(target.read_bytes(), b"concurrent-valid-backup")
        self.assertEqual(list(backup_dir.glob(".agents-memory-backup.*")), [])

    def _restore_fixture(self) -> tuple[Path, str]:
        backup_file = self.root / "source.dump"
        backup_file.write_bytes(b"synthetic-postgres-dump")
        digest = subprocess.check_output(["sha256sum", str(backup_file)], text=True).split()[0]
        return backup_file, digest

    def test_restore_requires_operator_project_placeholder_replacement(self) -> None:
        backup_file, digest = self._restore_fixture()
        script = self._restore_script(backup_file, "REPLACE_WITH_UNIQUE_PROJECT_NAME", digest)
        result = self._run(script)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self._docker_log(), [])

    def test_wrong_restore_checksum_fails_before_docker_inventory(self) -> None:
        backup_file, _ = self._restore_fixture()
        script = self._restore_script(backup_file, "d05-wrong-digest", "0" * 64)
        result = self._run(script)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self._docker_log(), [])

    def test_existing_project_container_fails_before_compose_mutation(self) -> None:
        backup_file, digest = self._restore_fixture()
        env = self.env | {"MOCK_CONTAINERS": "existing-container"}
        result = self._run(self._restore_script(backup_file, "d05-target-1", digest), env=env)
        self.assertNotEqual(result.returncode, 0)
        log = self._docker_log()
        self.assertTrue(log and log[0].startswith("ps -aq"), log)
        self.assertFalse(any(call.startswith("compose ") for call in log), log)

    def test_existing_project_volume_fails_before_compose_mutation(self) -> None:
        backup_file, digest = self._restore_fixture()
        env = self.env | {"MOCK_PROJECT_VOLUMES": "existing-project-volume"}
        result = self._run(self._restore_script(backup_file, "d05-target-2", digest), env=env)
        self.assertNotEqual(result.returncode, 0)
        log = self._docker_log()
        self.assertTrue(
            any("label=com.docker.compose.project=d05-target-2" in call for call in log), log
        )
        self.assertFalse(any(call.startswith("compose ") for call in log), log)

    def test_exact_volume_name_collision_fails_before_compose_mutation(self) -> None:
        backup_file, digest = self._restore_fixture()
        env = self.env | {"MOCK_VOLUME_NAMES": "d05-target-3_platform_data"}
        result = self._run(self._restore_script(backup_file, "d05-target-3", digest), env=env)
        self.assertNotEqual(result.returncode, 0)
        log = self._docker_log()
        self.assertTrue(any("--format" in call for call in log), log)
        self.assertFalse(any(call.startswith("compose ") for call in log), log)

    def test_valid_restore_checks_resources_then_restores_in_order(self) -> None:
        backup_file, digest = self._restore_fixture()
        project = "d05-fresh-target"
        result = self._run(self._restore_script(backup_file, project, digest))
        self.assertEqual(result.returncode, 0, result.stderr)
        log = self._docker_log()
        self.assertTrue(log[0].startswith("ps -aq"), log)
        self.assertTrue(
            any("label=com.docker.compose.project=d05-fresh-target" in call for call in log), log
        )
        commands = [
            next(
                i
                for i, call in enumerate(log)
                if call.startswith("compose ")
                and "up -d --wait --wait-timeout 180 postgres" in call
            ),
            # roles first: the dump's owners and grants name them (MTO-02)
            next(
                i
                for i, call in enumerate(log)
                if call.startswith("compose ") and "run --rm provision" in call
            ),
            next(i for i, call in enumerate(log) if "dropdb --maintenance-db=postgres" in call),
            next(i for i, call in enumerate(log) if "createdb --maintenance-db=postgres" in call),
            next(
                i
                for i, call in enumerate(log)
                if "REVOKE CONNECT ON DATABASE agents_memory FROM PUBLIC" in call
            ),
            next(i for i, call in enumerate(log) if "pg_restore --exit-on-error" in call),
            next(
                i
                for i, call in enumerate(log)
                if call.startswith("compose ") and "up -d --build --wait --wait-timeout 180" in call
            ),
        ]
        self.assertEqual(commands, sorted(commands), log)


if __name__ == "__main__":
    unittest.main()
