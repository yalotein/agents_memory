from __future__ import annotations

from scripts.ci import gate_team_corpus_retention, smoke_live_stdio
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


def test_stdio_two_key_preflight_rejects_malformed_dataset_list(monkeypatch) -> None:
    import httpx

    response = Response(200, {"code": 0, "data": {"unexpected": "shape"}})
    response.raise_for_status = lambda: None
    monkeypatch.setattr(httpx, "request", lambda *args, **kwargs: response)
    monkeypatch.setenv(smoke_live_stdio.RAGFLOW_KEY_ENV, "synthetic-test-key")

    try:
        smoke_live_stdio._ragflow_admin_request("GET", "/datasets", require_dataset_list=True)
    except RuntimeError as exc:
        assert str(exc) == "dataset list returned malformed data"
    else:
        raise AssertionError("malformed dataset-list payload passed preflight")


def test_retention_gate_distinguishes_target_rejection_from_missing_stack(
    monkeypatch, capsys
) -> None:
    monkeypatch.setattr(gate_team_corpus_retention.H, "preflight", lambda: ("fail", "HTTP 403"))
    assert gate_team_corpus_retention.main() == 1
    assert capsys.readouterr().out.startswith("FAIL: HTTP 403")

    monkeypatch.setattr(gate_team_corpus_retention.H, "preflight", lambda: ("skip", "no DSN"))
    assert gate_team_corpus_retention.main() == 0
    assert capsys.readouterr().out.startswith("SKIP: no DSN")


def test_retention_gate_key_summary_never_echoes_minted_key() -> None:
    secret = "sk_am_one_time_sensitive_test_key"
    summary = gate_team_corpus_retention._key_mint_summary(secret)
    assert summary == "present=True expected_prefix=True"
    assert secret not in summary
