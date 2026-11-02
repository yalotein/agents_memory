"""Validate a read-only RAGFlow dataset-list response before live test setup."""

from __future__ import annotations


def dataset_list_error(response) -> str | None:
    """Return a safe diagnostic unless the authenticated list API succeeded."""
    status_code = getattr(response, "status_code", None)
    if status_code != 200:
        safe_status = status_code if type(status_code) is int else "unknown"
        return f"dataset list returned HTTP {safe_status}"
    try:
        payload = response.json()
    except (TypeError, ValueError):
        return "dataset list returned invalid JSON"
    if not isinstance(payload, dict):
        return "dataset list returned a non-object response"
    code = payload.get("code")
    if type(code) is not int or code != 0:
        # Response fields are untrusted and may contain echoed credentials.
        return "dataset list returned a nonzero or invalid API code"
    if not isinstance(payload.get("data"), list):
        return "dataset list returned malformed data"
    return None
