"""Shared SQLAlchemy engine construction for the agents_memory store (CQ-02).

The store engine was historically hand-built in three places — the repo's
``from_url``, the CLI's ``_local_store`` / ``_local_engine``, and the
orchestrator app's ``_db_engine`` — with the ``agents_memory`` schema literal
hardcoded in the connect ``options`` of the latter two. This module is the
single source: every caller passes its DSN (and optional pool tuning) and
gets back an engine whose connections pin ``search_path`` to :data:`SCHEMA`
with a short connect timeout, exactly like the historical inline builds.
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa

SCHEMA = "agents_memory"


def create_engine(
    url: str,
    *,
    connect_timeout: int = 5,
    pool_pre_ping: bool = False,
    pool_recycle: int | None = None,
) -> sa.Engine:
    """Build a store engine pinned to the ``agents_memory`` search path.

    ``connect_timeout`` (default 5s) matches every historical hand-built
    engine, so an unreachable DSN still fails fast and structured. Pool
    tuning is opt-in and passes through verbatim: the repo and the app turn
    on ``pool_pre_ping``, and the app additionally recycles connections after
    ``pool_recycle`` seconds. The CLI's admin engines historically used none
    of these — the defaults preserve that exactly.
    """
    kwargs: dict[str, Any] = {
        "future": True,
        "connect_args": {
            "options": f"-csearch_path={SCHEMA}",
            "connect_timeout": connect_timeout,
        },
    }
    if pool_pre_ping:
        kwargs["pool_pre_ping"] = True
    if pool_recycle is not None:
        kwargs["pool_recycle"] = pool_recycle
    return sa.create_engine(url, **kwargs)
