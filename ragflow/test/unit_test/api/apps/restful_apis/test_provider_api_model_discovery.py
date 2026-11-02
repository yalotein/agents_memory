from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest


class _RouteManager:
    def route(self, *_args, **_kwargs):
        return lambda function: function


def _load_provider_api(monkeypatch, list_provider_models):
    import api

    quart_module = ModuleType("quart")
    request = SimpleNamespace(method="GET", args={}, json_data={})

    async def get_json(silent=False):
        assert silent is True
        return request.json_data

    request.get_json = get_json
    quart_module.request = request
    monkeypatch.setitem(sys.modules, "quart", quart_module)

    apps_module = ModuleType("api.apps")
    apps_module.__path__ = []
    apps_module.login_required = lambda function: function
    apps_module.current_user = SimpleNamespace(id="qa-user")
    monkeypatch.setitem(sys.modules, "api.apps", apps_module)
    monkeypatch.setattr(api, "apps", apps_module, raising=False)

    api_utils_module = ModuleType("api.utils.api_utils")
    api_utils_module.add_tenant_id_to_kwargs = lambda function: function
    api_utils_module.get_error_argument_result = lambda message: {"code": 101, "message": message}
    api_utils_module.get_error_data_result = lambda message: {"code": 100, "message": message}
    api_utils_module.get_result = lambda **kwargs: {"code": 0, **kwargs}
    monkeypatch.setitem(sys.modules, "api.utils.api_utils", api_utils_module)

    services_module = ModuleType("api.apps.services")
    services_module.__path__ = []
    provider_service_module = ModuleType("api.apps.services.provider_api_service")
    provider_service_module.list_provider_models = list_provider_models
    services_module.provider_api_service = provider_service_module
    monkeypatch.setitem(sys.modules, "api.apps.services", services_module)
    monkeypatch.setitem(sys.modules, "api.apps.services.provider_api_service", provider_service_module)
    apps_module.services = services_module

    repo_root = Path(__file__).resolve().parents[5]
    module_path = repo_root / "api" / "apps" / "restful_apis" / "provider_api.py"
    spec = importlib.util.spec_from_file_location("test_provider_api_discovery_route", module_path)
    module = importlib.util.module_from_spec(spec)
    module.manager = _RouteManager()
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    return module, quart_module.request


@pytest.mark.asyncio
async def test_model_discovery_http_error_is_returned_as_safe_api_error(monkeypatch):
    async def list_models(_provider, _api_key, _base_url):
        raise ValueError("Provider model discovery failed with HTTP 401")

    module, request = _load_provider_api(monkeypatch, list_models)
    request.method = "POST"
    request.json_data = {"api_key": "qa-secret-key", "base_url": "https://private.example.invalid"}

    result = await module.list_provider_models("OpenAI-API-Compatible")

    assert result == {"code": 100, "message": "Provider model discovery failed with HTTP 401"}
    assert "qa-secret-key" not in repr(result)
    assert "private.example.invalid" not in repr(result)


@pytest.mark.asyncio
async def test_empty_model_list_remains_a_successful_empty_result(monkeypatch):
    async def list_models(_provider, _api_key, _base_url):
        return True, []

    module, request = _load_provider_api(monkeypatch, list_models)
    request.args = {}

    result = await module.list_provider_models("OpenAI-API-Compatible")

    assert result == {"code": 0, "data": []}


@pytest.mark.asyncio
async def test_model_discovery_rejects_credentials_in_get_query(monkeypatch):
    called = False

    async def list_models(_provider, _api_key, _base_url):
        nonlocal called
        called = True
        return True, []

    module, request = _load_provider_api(monkeypatch, list_models)
    request.args = {"api_key": "qa-secret-key"}

    result = await module.list_provider_models("OpenAI-API-Compatible")

    assert result["code"] != 0
    assert "POST" in result["message"]
    assert not called
