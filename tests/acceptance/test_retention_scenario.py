"""The retention scenario reads team rows as ``retention_job`` does: over the owner DSN.

Under 0019 the app role sees no team bindings without a member context, so an app-DSN
engine finds no memory dataset and the scenario's projection checks fail (0.3.0 release exit).
"""

from __future__ import annotations

import os

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import make_url

from agents_memory.memory._dsn import APP_DSN_ENV, MIGRATE_DSN_ENV
from scripts.acceptance.scenarios import retention

pytestmark = pytest.mark.skipif(
    not (os.environ.get(APP_DSN_ENV) and os.environ.get(MIGRATE_DSN_ENV)),
    reason="requires explicit loopback QA app and owner DSNs",
)


def test_store_uses_the_owner_dsn():
    env = {
        APP_DSN_ENV: os.environ[APP_DSN_ENV],
        MIGRATE_DSN_ENV: os.environ[MIGRATE_DSN_ENV],
        "RAGFLOW_API_KEY": "unused",
        "RAGFLOW_BASE_URL": "http://127.0.0.1:9",
    }
    engine, _index = retention._store(env)
    try:
        with engine.connect() as conn:
            user = conn.execute(sa.text("SELECT current_user")).scalar_one()
    finally:
        engine.dispose()
    assert user == make_url(env[MIGRATE_DSN_ENV]).username
    assert user != make_url(env[APP_DSN_ENV]).username
