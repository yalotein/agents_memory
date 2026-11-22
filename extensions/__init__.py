"""Checkout-only alias: ``extensions.*`` imports and ``python -m extensions.*`` run ``agents_memory.*``.

The package was renamed to ``agents_memory`` (rescue row 10.6). agents-debate's tier-2 gate
still runs ``python -m extensions.memory.provision``, ``-m extensions.memory.migrate``,
``-m extensions.platform`` and ``-m extensions.memory.cli`` from a checkout, so this folder
stays in the repository; the wheel does not ship it. That gate starts only when
``extensions/platform/app.py`` exists, hence the marker file there. Each ``extensions.X``
resolves to the same module object as ``agents_memory.X`` (no second copy, so singletons stay
single). Delete this folder once agents-debate calls ``agents_memory.*``.
"""

from __future__ import annotations

import importlib
import importlib.abc
import importlib.util
import sys

_REAL = "agents_memory"


class _Alias(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def find_spec(self, name, path=None, target=None):
        if not name.startswith(__name__ + "."):
            return None
        real = importlib.util.find_spec(_REAL + name[len(__name__) :])
        if real is None:
            return None
        package = real.submodule_search_locations is not None
        spec = importlib.util.spec_from_loader(name, self, origin=real.origin, is_package=package)
        spec.loader_state = real
        return spec

    def create_module(self, spec):
        module = importlib.import_module(spec.loader_state.name)  # the real module object
        spec.loader_state = (
            module.__spec__
        )  # importlib overwrites __spec__; exec_module restores it
        return module

    def exec_module(self, module):
        module.__spec__ = module.__spec__.loader_state  # already executed under its real name

    def get_code(self, name):  # runpy (python -m) asks for the code of the module it runs
        real = importlib.util.find_spec(_REAL + name[len(__name__) :])
        return real.loader.get_code(real.name)


if not any(isinstance(finder, _Alias) for finder in sys.meta_path):
    sys.meta_path.insert(0, _Alias())
