import contextvars

from common.connection_utils import timeout


def test_sync_timeout_runs_callable_with_caller_context():
    request_id = contextvars.ContextVar("request_id_for_timeout_test", default=None)

    @timeout(seconds=1)
    def read_request_id():
        return request_id.get()

    token = request_id.set("qa-request")
    try:
        assert read_request_id() == "qa-request"
    finally:
        request_id.reset(token)
