"""Named API-key ring for the memory MCP server (M5, multi-key hosting).

A hosted MCP server fronts many keys, not one. An operator keeps a JSON object
``{"alias": "sk_am_..."}`` at the path named by ``$AGENTS_MEMORY_KEYRING`` so a
stdio server names a key (``AGENTS_MEMORY_KEY_ALIAS=alice``) instead of holding
plaintext in its env. The alias resolves to the same ``sk_am_`` key a client would
otherwise present directly, so everything downstream (hash lookup, team
membership exchange, closed envelopes) is unchanged — this module only owns
the name -> key step.

The 0.1 CLI's ``$AGENTS_MEMORY_TEAM_KEYRING`` is read as this ring for 0.2.x,
with a stderr deprecation line; ``am`` resolves ``--team T`` as the alias ``T``.

Failure contract (the MCP layer never sees a raw traceback):

* unset env var or missing file  -> empty ring: the default single-key
  behavior is byte-identical to before this module existed.
* malformed JSON, or a top-level value that is not a ``str -> str`` object
  -> :class:`~extensions.memory.errors.MemoryError` with ``VALIDATION_ERROR``
  (a broken operator config, surfaced as the closed envelope at the ``_guard``
  choke point).
* unknown alias -> :class:`~extensions.memory.errors.MemoryError` with
  ``NOT_FOUND`` (the ownership-404 shape, same as a cross-tenant read, with
  the alias in ``details``) — a mistyped alias leaks nothing about which
  aliases exist.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Mapping
from pathlib import Path

from .errors import MemoryError, MemoryErrorCode

# Where the server and ``am`` find the alias -> key map.
KEYRING_PATH_ENV = "AGENTS_MEMORY_KEYRING"
# 0.2.x alias of KEYRING_PATH_ENV (removed in 0.3.0).
LEGACY_KEYRING_PATH_ENV = "AGENTS_MEMORY_TEAM_KEYRING"
# Which ring entry a stdio MCP server presents when AGENTS_MEMORY_API_KEY is unset.
KEY_ALIAS_ENV = "AGENTS_MEMORY_KEY_ALIAS"


def keyring_path(env: Mapping[str, str] = os.environ) -> str | None:
    """``AGENTS_MEMORY_KEYRING``, else the deprecated ``AGENTS_MEMORY_TEAM_KEYRING`` (with a stderr line)."""
    if env.get(KEYRING_PATH_ENV):
        return env[KEYRING_PATH_ENV]
    legacy = env.get(LEGACY_KEYRING_PATH_ENV)
    if legacy:
        print(f"am: '{LEGACY_KEYRING_PATH_ENV}' is deprecated; use '{KEYRING_PATH_ENV}'", file=sys.stderr)
    return legacy or None


class Keyring:
    """An immutable alias -> ``sk_am_`` key map.

    Construction is side-effect free; loading from disk happens in the
    ``from_*`` classmethods so tests can inject ``Keyring({...})`` directly.
    """

    def __init__(self, keys: dict[str, str] | None = None) -> None:
        self._keys = dict(keys or {})

    @property
    def configured(self) -> bool:
        """An injected ring is explicit; an env ring needs ``AGENTS_MEMORY_KEYRING``."""
        return True

    @classmethod
    def from_env(cls, env_var: str = KEYRING_PATH_ENV) -> Keyring:
        """Load the ring from the ``env_var`` path.

        An unset env var or a missing file yields the empty ring — the
        server then behaves exactly like the pre-M5 single-key default.
        """
        path = keyring_path() if env_var == KEYRING_PATH_ENV else os.environ.get(env_var)
        if not path:
            return cls()
        return cls.from_file(path)

    @classmethod
    def from_file(cls, path: str | os.PathLike[str]) -> Keyring:
        """Load ``{"alias": "sk_am_..."}`` from ``path``.

        Raises :class:`MemoryError` with ``VALIDATION_ERROR`` when the file
        does not parse as JSON or is not a ``str -> str`` object — the server
        maps that onto the closed envelope at its choke point, so a broken
        config file never becomes a client-visible traceback.
        """
        p = Path(path)
        if not p.is_file():
            return cls()
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise MemoryError(
                f"keyring file is not valid JSON: {exc}",
                code=MemoryErrorCode.VALIDATION_ERROR,
                details={"path": str(p)},
            ) from exc
        if not isinstance(data, dict) or not all(
            isinstance(alias, str) and isinstance(key, str)
            for alias, key in data.items()
        ):
            raise MemoryError(
                "keyring file must be a JSON object mapping alias -> sk_am_ key",
                code=MemoryErrorCode.VALIDATION_ERROR,
                details={"path": str(p)},
            )
        return cls(data)

    @classmethod
    def lazy_from_env(cls, env_var: str = KEYRING_PATH_ENV) -> Keyring:
        """A ring that loads from ``env_var`` on first use and caches the result.

        ``build_server`` uses this when no ring is injected, so a server built
        while the env var is unset never touches the filesystem until a tool
        presents an alias — existing single-key callers
        stay hermetic and byte-identical.
        """
        return _LazyKeyring(env_var)

    def resolve(self, alias: str) -> str:
        """Return the key bound to ``alias``.

        Raises :class:`MemoryError` with ``NOT_FOUND`` (and the alias in
        ``details``) for an unknown alias — the same closed ownership-404
        shape a cross-tenant read uses.
        """
        try:
            return self._keys[alias]
        except KeyError:
            raise MemoryError(
                f"unknown key alias: {alias}",
                code=MemoryErrorCode.NOT_FOUND,
                details={"alias": alias},
            ) from None


class _LazyKeyring(Keyring):
    """Defers :meth:`Keyring.from_env` until the first ``resolve`` call.

    The loaded ring is cached, so a malformed file fails identically on
    every call (the closed envelope, never a traceback) without re-reading
    the filesystem each time.
    """

    def __init__(self, env_var: str) -> None:
        super().__init__()
        self._env_var = env_var
        self._loaded: Keyring | None = None

    @property
    def configured(self) -> bool:
        legacy = self._env_var == KEYRING_PATH_ENV and os.environ.get(LEGACY_KEYRING_PATH_ENV)
        return bool(os.environ.get(self._env_var) or legacy)

    def resolve(self, alias: str) -> str:
        if self._loaded is None:
            self._loaded = Keyring.from_env(self._env_var)
        return self._loaded.resolve(alias)
