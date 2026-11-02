import pytest

from common.doc_store.config import require_explicit_password


@pytest.mark.parametrize("config", [{}, {"password": ""}, {"password": "   "}, {"password": None}])
def test_document_engine_password_must_be_explicit(config):
    with pytest.raises(ValueError, match="must be explicitly configured"):
        require_explicit_password(config, "OceanBase")


def test_document_engine_keeps_explicit_password():
    assert require_explicit_password({"password": "configured-secret"}, "OceanBase") == "configured-secret"
