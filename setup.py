"""Build shim: project metadata lives in pyproject.toml; this file exists only
to keep co-located test modules out of the built wheel.

test_*.py / conftest.py live next to the code they test (e.g.
agents_memory/memory/), so setuptools discovers them as ordinary package modules
and ships them in the wheel — importable from production installs. No
pyproject-only knob removes them: exclude-package-data prunes package DATA
files only, and packages.find exclude matches package names only (both proven
by build on 2026-10-03 — see docs/issues/2026-09-29-test-suite-hygiene.md).
The sdist manifest is unaffected; test files remain in the sdist on purpose.
"""

from setuptools import setup
from setuptools.command.build_py import build_py


class BuildPyExcludeTests(build_py):
    def find_package_modules(self, package, package_dir):
        modules = super().find_package_modules(package, package_dir)
        return [
            (pkg, mod, path)
            for pkg, mod, path in modules
            if not (mod.startswith("test_") or mod == "conftest")
        ]


setup(cmdclass={"build_py": BuildPyExcludeTests})
