"""Folder hygiene and the 500-line product-file guard (rescue task P7-1)."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import sysconfig
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAX_LINES = 500
SUFFIXES = {".py", ".js", ".html", ".css", ".sh"}
MODULARITY_ISSUE = ROOT / "docs/issues/2026-10-03-modularity-target-structures.md"

# CI harnesses still over the limit, each capped at its measured size (P7-1).
KNOWN_EXCEPTIONS: dict[str, int] = {
    "scripts/ci/run_ragflow_deterministic_operator_e2e.py": 585,
    "scripts/ci/run_ragflow_mock_model_operator_e2e.py": 509,
}


def _lines(path: Path) -> int:
    return len(path.read_bytes().splitlines())


def product_files() -> list[Path]:
    """Tracked agents_memory/ and scripts/ files plus root *.py; ragflow/ is never listed."""
    out = subprocess.run(
        ["git", "ls-files", "agents_memory", "scripts", "*.py"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.splitlines()
    paths = [
        ROOT / rel
        for rel in out
        if (rel.startswith(("agents_memory/", "scripts/")) or "/" not in rel)
        and Path(rel).suffix in SUFFIXES
    ]
    return [p for p in paths if p.is_file()]


def _is_test_file(path: Path) -> bool:
    name = path.name
    return (
        name.startswith("test_")
        or name.endswith("_test.py")
        or name == "conftest.py"
        or "_test_" in name
    )


def test_placeholders_and_root_helpers_are_gone():
    assert not (ROOT / "agents_memory/a2a").exists()
    assert not (ROOT / "agents_memory/claude-code-skills/auto_commit.py").exists()
    assert not (ROOT / "ragflow_qa_support.py").exists()
    assert (ROOT / "tests/_support/ragflow_qa_support.py").is_file()


# The repo root holds only these folders and the files a tool needs at the root.
# extensions/ is the checkout-only alias of agents_memory for agents-debate's gate (rescue row 10.6).
ROOT_DIRS = {
    "agents_memory",
    "config",
    "deploy",
    "docs",
    "extensions",
    "ragflow",
    "scripts",
    "tests",
}
ROOT_FILES = {
    ".dockerignore",  # Docker reads it from the build context, which is the repo root
    ".gitattributes",
    ".gitignore",
    "AGENTS.md",  # coding-agent tools read these two from the root
    "CLAUDE.md",
    "LICENSE",
    "NOTICE",
    "README.md",
    "pyproject.toml",
    "setup.py",  # setuptools build shim; must sit next to pyproject.toml
    "uv.lock",
}


def test_repo_root_holds_only_allowed_entries():
    tracked = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout.splitlines()
    dirs = {rel.split("/", 1)[0] for rel in tracked if "/" in rel}
    files = {rel for rel in tracked if "/" not in rel}
    assert dirs == ROOT_DIRS, "new root folder: add it to the layout doc and ROOT_DIRS, or move it"
    assert files == ROOT_FILES, (
        "loose root file: move it into a folder (see docs/architecture/repository-layout.md)"
    )


def test_product_files_exclude_ragflow_and_classify_tests():
    files = product_files()
    assert files and not any(p.relative_to(ROOT).parts[0] == "ragflow" for p in files)
    for name in ("test_x.py", "x_test.py", "conftest.py", "_server_test_support.py"):
        assert _is_test_file(Path(name))
    assert not _is_test_file(Path("scan_secrets.py"))


def test_wheel_ships_no_test_fixture_modules():  # MCQ-08: setup.py drops only test_*.py and conftest.py
    package = [
        p
        for p in product_files()
        if p.relative_to(ROOT).parts[0] == "agents_memory" and p.suffix == ".py"
    ]
    fixtures = [
        p.name
        for p in package
        if p.name.startswith("_") and ("support" in p.name or "fake" in p.name)
    ]
    assert fixtures == [], "move shared test fixtures to tests/_support"


def test_line_length_rule_is_on():  # MCQ-11: no file meets the 500-line rule with long lines
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert '"E501",' in pyproject.split("\n[tool.ruff.lint]\n")[1].split("ignore = [")[0]
    assert "max-line-length = 120" in pyproject and "line-length = 100" in pyproject
    assert 'ruff_check() { "$PY" -m ruff check . && "$PY" -m ruff format --check .; }' in (
        ROOT / "scripts/gate_local.sh"
    ).read_text(encoding="utf-8")


def test_no_product_file_exceeds_500_lines():
    over = {
        str(p.relative_to(ROOT)): _lines(p)
        for p in product_files()
        if not _is_test_file(p) and _lines(p) > MAX_LINES
    }
    assert {k: v for k, v in over.items() if k not in KNOWN_EXCEPTIONS} == {}


def test_known_exceptions_are_ci_harnesses_under_their_ceiling():
    issue = MODULARITY_ISSUE.read_text(encoding="utf-8")
    for path, ceiling in KNOWN_EXCEPTIONS.items():
        assert path.startswith("scripts/ci/")
        n = _lines(ROOT / path)
        assert MAX_LINES < n <= ceiling  # shrank under 500 -> delete the entry; grew -> split it
        assert f"`{path}`" in issue.split("## Accepted exceptions")[1]


def test_modularity_record_is_resolved():
    assert "## Status: RESOLVED" in MODULARITY_ISSUE.read_text(encoding="utf-8")


def test_test_named_files_hold_tests():
    """A ``*_test.py`` name skips the size guard, so it must hold pytest tests (not a manual client)."""
    for path in product_files():
        if path.name.endswith("_test.py"):
            assert "def test_" in path.read_text(encoding="utf-8"), path.relative_to(ROOT)
    assert not _is_test_file(ROOT / "scripts/interactive_client.py")


OLD = "custom" + "_services"  # split so this file is not a git-grep hit
HISTORICAL = [
    ":!docs/changelogs",
    ":!docs/review",
    ":!docs/plans",
    ":!docs/issues",
    ":!docs/learning",
    ":!docs/usage/20*",
]


def test_platform_package_moved_without_facade():
    assert (ROOT / "agents_memory/platform/app.py").is_file() and (
        ROOT / "agents_memory/platform/gateway/app.py"
    ).is_file()
    assert not (ROOT / "agents_memory" / OLD).exists()
    assert not list((ROOT / "agents_memory/platform").glob("web_gateway*.py"))
    assert importlib.util.find_spec(f"agents_memory.{OLD}") is None


def test_no_live_reference_to_the_old_package():
    out = subprocess.run(
        ["git", "grep", "-l", OLD, "--", ".", *HISTORICAL],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    assert out == ""


def test_stdlib_platform_is_not_shadowed():
    import platform

    import agents_memory.platform  # noqa: F401

    assert Path(platform.__file__).parent == Path(sysconfig.get_paths()["stdlib"])


def test_package_is_agents_memory_and_extensions_is_only_an_alias():  # MCQ-04
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert (
        'include = ["agents_memory*"]' in pyproject
    )  # the wheel never ships a top-level extensions
    tracked = subprocess.run(
        ["git", "ls-files", "extensions"], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout.split()
    # agents-debate's tier-2 gate starts only if extensions/platform/app.py exists (a marker).
    assert tracked == ["extensions/__init__.py", "extensions/platform/app.py"]
    code = (
        "import extensions.memory.repo as a, agents_memory.memory.repo as b; "
        "assert a is b and b.__spec__.name == 'agents_memory.memory.repo'"
    )
    subprocess.run([sys.executable, "-W", "error::ImportWarning", "-c", code], cwd=ROOT, check=True)
    # agents-debate's tier-2 gate runs these module paths from a checkout.
    for module in (
        "extensions.memory.migrate",
        "extensions.memory.provision",
        "extensions.memory.cli",
    ):
        out = subprocess.run(
            [sys.executable, "-m", module, "--help"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        assert out.returncode == 0 and "usage:" in out.stdout, (module, out.stderr[-300:])
    assert importlib.util.find_spec("extensions.platform.__main__") is not None


def test_no_live_reference_to_the_extensions_package():
    out = subprocess.run(
        [
            "git",
            "grep",
            "-n",
            "-E",
            r"(^|[^\w./-])extensions[./](memory|platform|auth|testing|claude)",
            "--",
            ".",
            *HISTORICAL,
            ":!docs/usage/upgrading-*",
            ":!docs/architecture/repository-layout.md",
            ":!ragflow",
            ":!extensions/__init__.py",
            ":!tests/test_repository_layout.py",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    assert out == ""
