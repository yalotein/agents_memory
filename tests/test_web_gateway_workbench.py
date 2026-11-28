"""P5-8: RAGFlow member mode shows the account and the workspace in the avatar nickname."""

import json

import httpx
import pytest
from _repo_test_support import requires_db

PERSONAL = "u_a"  # conftest ACCOUNT_ID


@requires_db
def test_profile_names_the_account_and_the_workspace(
    entered,
):  # account_label comes from /am/v1/me email
    data = entered.client.get("/api/v1/users/me").json()["data"]
    assert data["nickname"] == "a@example.test · Team A" and data["email"] == ""


@requires_db
@pytest.mark.parametrize(
    "language,label",
    [("en", "Personal workspace"), ("zh", "个人空间"), (None, "Personal workspace")],
)
def test_personal_workspace_is_named_in_the_ui_language(gateway, tenant_rows, language, label):
    tenant_rows(
        PERSONAL, "active", "tok-p"
    )  # only a workspace on its own tenant is served (P10-12)
    gateway.directory[0]["dataset_id"] = "ds-p"
    gateway.on(
        "/am/v1/tools/list_documents",
        lambda g, request: httpx.Response(
            200, content=json.dumps({"workspace_id": PERSONAL, "dataset_id": "ds-p"})
        ),
    )
    assert gateway.enter(PERSONAL).status_code == 200
    if language:
        gateway.client.cookies.set("am_ui_language", language)
    data = gateway.client.get("/api/v1/users/me").json()["data"]
    assert data["nickname"] == f"a@example.test · {label}"
