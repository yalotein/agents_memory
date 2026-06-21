"""Tests for the ``git status --porcelain`` parser in ``auto_commit.py``.

The skills directory uses a hyphen (``extensions/claude-code-skills``) so it is
not an importable package; load the module by file path. The parser is fed
porcelain text directly and ``status()`` is exercised with a mocked ``_run`` so
no real git repository is required.
"""
import importlib.util
from pathlib import Path

import pytest

# Locate the in-scope module by file path (hyphenated dir is not a package).
_MODULE_PATH = (
    Path(__file__).resolve().parent.parent
    / "extensions"
    / "claude-code-skills"
    / "auto_commit.py"
)

if not _MODULE_PATH.exists():
    pytest.skip(f"auto_commit.py not present at {_MODULE_PATH}", allow_module_level=True)

_spec = importlib.util.spec_from_file_location("auto_commit_under_test", _MODULE_PATH)
auto_commit = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(auto_commit)


# A representative mixed porcelain v1 sample.
#   ' M file.py'           -> modified (worktree), leading space MUST survive
#   'A  new.py'            -> added/staged
#   '?? u.py'              -> untracked
#   'R  old.py -> new.py'  -> rename, destination path
#   ' M path with spaces.py' -> path containing spaces preserved intact
#   'MM staged_then_mod.py'  -> both index and worktree modified
PORCELAIN_SAMPLE = (
    " M file.py\n"
    "A  new.py\n"
    "?? u.py\n"
    "R  old.py -> new.py\n"
    " M path with spaces.py\n"
    "MM staged_then_mod.py\n"
)


def _paths(entries):
    """Strip the ``XY `` (3 char) prefix from each normalized entry."""
    return [e[3:] for e in entries]


def test_parse_porcelain_preserves_paths_and_codes():
    entries = auto_commit.parse_porcelain(PORCELAIN_SAMPLE)
    assert entries == [
        " M file.py",
        "A  new.py",
        "?? u.py",
        "R  new.py",  # rename collapses to destination path
        " M path with spaces.py",
        "MM staged_then_mod.py",
    ]


def test_parse_porcelain_paths_extractable():
    entries = auto_commit.parse_porcelain(PORCELAIN_SAMPLE)
    assert _paths(entries) == [
        "file.py",
        "new.py",
        "u.py",
        "new.py",
        "path with spaces.py",
        "staged_then_mod.py",
    ]


def test_modified_file_leading_space_not_stripped():
    # The classic .strip() bug: ' M file.py' must NOT become 'M file.py'.
    entries = auto_commit.parse_porcelain(" M file.py\n")
    assert entries == [" M file.py"]
    assert entries[0][0] == " "          # X (index) column empty
    assert entries[0][1] == "M"          # Y (worktree) column modified
    assert entries[0][3:] == "file.py"   # path intact


def test_untracked_bucket_detection():
    entries = auto_commit.parse_porcelain("?? u.py\n")
    assert entries == ["?? u.py"]
    assert entries[0].startswith("?? ")
    assert entries[0][3:] == "u.py"


def test_rename_takes_destination_path():
    entries = auto_commit.parse_porcelain("R  old.py -> new.py\n")
    assert entries == ["R  new.py"]
    assert entries[0][3:] == "new.py"


def test_copy_takes_destination_path():
    entries = auto_commit.parse_porcelain("C  src.py -> copy.py\n")
    assert entries == ["C  copy.py"]
    assert entries[0][3:] == "copy.py"


def test_path_with_spaces_preserved():
    entries = auto_commit.parse_porcelain(" M dir with spaces/a b c.py\n")
    assert entries[0][3:] == "dir with spaces/a b c.py"


def test_empty_and_blank_lines_ignored():
    assert auto_commit.parse_porcelain("") == []
    assert auto_commit.parse_porcelain("\n\n") == []
    # A path that is shorter than the minimum 4-char "XY p" form is dropped.
    assert auto_commit.parse_porcelain("??\n") == []


def test_status_buckets_via_mocked_run():
    """``status()`` must classify buckets from the XY code, not .strip()."""

    class _FakeProc:
        def __init__(self, out):
            self.stdout = out
            self.returncode = 0

    git = auto_commit.GitManager.__new__(auto_commit.GitManager)
    git.repo_path = Path(".")
    git.branch = "test-branch"
    git._run = lambda cmd, check=True: _FakeProc(PORCELAIN_SAMPLE)

    status = git.status()

    assert status["branch"] == "test-branch"
    assert status["changed_files"] == 6
    assert status["untracked"] == 1
    # Staged (X column populated, not '?'/' '): A , R , MM  -> 3 entries.
    assert status["staged"] == 3
    # files are normalized entries with intact paths.
    assert " M path with spaces.py" in status["files"]
    assert "R  new.py" in status["files"]


def test_auto_commit_additions_modifications_split():
    """Downstream slicing in auto_commit() relies on the 'XY ' prefix shape."""
    entries = auto_commit.parse_porcelain(PORCELAIN_SAMPLE)
    additions = [f[3:] for f in entries if f.startswith("?? ")]
    modifications = [f[3:] for f in entries if not f.startswith("?? ") and f]
    assert additions == ["u.py"]
    assert modifications == [
        "file.py",
        "new.py",
        "new.py",
        "path with spaces.py",
        "staged_then_mod.py",
    ]
