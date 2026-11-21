from __future__ import annotations

from scripts.ci.ragflow_live_preflight import dataset_list_error


class Response:
    def __init__(self, status_code: int, payload):
        self.status_code = status_code
        self.payload = payload

    def json(self):
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


def test_dataset_list_preflight_accepts_empty_and_nonempty_successes() -> None:
    assert dataset_list_error(Response(200, {"code": 0, "data": []})) is None
    assert dataset_list_error(Response(200, {"code": 0, "data": [{"id": "ds"}]})) is None


def test_dataset_list_preflight_rejects_http_auth_and_plan_failures() -> None:
    assert dataset_list_error(Response(401, {})) == "dataset list returned HTTP 401"
    assert dataset_list_error(Response(403, {})) == "dataset list returned HTTP 403"
    assert (
        dataset_list_error(Response(200, {"code": 401, "message": "private"}))
        == "dataset list returned a nonzero or invalid API code"
    )
    assert (
        dataset_list_error(Response(200, {"code": False, "data": []}))
        == "dataset list returned a nonzero or invalid API code"
    )
    secret = "token-that-must-not-be-logged"
    error = dataset_list_error(Response(200, {"code": secret, "data": []}))
    assert error == "dataset list returned a nonzero or invalid API code"
    assert secret not in error


def test_dataset_list_preflight_rejects_malformed_responses_without_echoing_body() -> None:
    assert (
        dataset_list_error(Response(200, ValueError("do-not-echo")))
        == "dataset list returned invalid JSON"
    )
    assert dataset_list_error(Response(200, [])) == "dataset list returned a non-object response"
    assert (
        dataset_list_error(Response(200, {"code": 0, "data": None}))
        == "dataset list returned malformed data"
    )

