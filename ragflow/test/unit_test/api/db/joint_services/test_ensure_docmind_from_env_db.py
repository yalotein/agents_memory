"""Real-DB regression: ensure_docmind_from_env must resolve on the FIRST call.

create_instance()/insert() return the insert result (an int), not the row, so
the first call used to crash with `int has no attribute id`. Runs against the
local RAGFlow postgres configured by scripts/secrets.sh (skipped if unreachable).
"""

import json
from pathlib import Path

import pytest

from common.constants import LLMType
from api.db.joint_services import tenant_model_service as tms
from api.db.services.tenant_model_instance_service import TenantModelInstanceService
from api.db.services.tenant_model_provider_service import TenantModelProviderService
from api.db.services.tenant_model_service import TenantModelService
from common import settings
from common.misc_utils import get_uuid

FACTORIES = json.loads((Path(__file__).parents[5] / "conf/llm_factories.json").read_text())["factory_llm_infos"]


def _cleanup(tenant_id):
    provider = TenantModelProviderService.get_by_tenant_id_and_provider_name(tenant_id, "Docmind")
    if not provider:
        return
    for inst in TenantModelInstanceService.get_all_by_provider_id(provider.id):
        TenantModelService.model.delete().where(TenantModelService.model.instance_id == inst.id).execute()
        TenantModelInstanceService.model.delete().where(TenantModelInstanceService.model.id == inst.id).execute()
    TenantModelProviderService.model.delete().where(TenantModelProviderService.model.id == provider.id).execute()


def test_first_call_returns_resolvable_model(monkeypatch):
    tenant_id = get_uuid()
    monkeypatch.setattr(settings, "FACTORY_LLM_INFOS", FACTORIES, raising=False)
    monkeypatch.setenv("DOCMIND_ACCESS_KEY_ID", "test-id-not-real")
    monkeypatch.setenv("DOCMIND_ACCESS_KEY_SECRET", "test-secret-not-real")
    try:
        try:
            first = tms.ensure_docmind_from_env(tenant_id)
        except Exception as e:  # DB not reachable on this host
            if "connect" in str(e).lower():
                pytest.skip(f"local RAGFlow postgres not reachable: {type(e).__name__}")
            raise
        assert first and first.endswith("@Docmind")
        assert tms.ensure_docmind_from_env(tenant_id) == first  # idempotent, no duplicate rows
        cfg = tms.resolve_model_config(tenant_id, LLMType.OCR, first)
        assert cfg["llm_factory"] == "Docmind"
        provider = TenantModelProviderService.get_by_tenant_id_and_provider_name(tenant_id, "Docmind")
        assert len(TenantModelInstanceService.get_all_by_provider_id(provider.id)) == 1
    finally:
        _cleanup(tenant_id)
    assert TenantModelProviderService.get_by_tenant_id_and_provider_name(tenant_id, "Docmind") is None
