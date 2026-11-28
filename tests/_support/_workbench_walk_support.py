"""The static Workbench in Chromium with a mocked API, for the keyboard walk (review F5).

Every request goes through one Playwright route: ``/workbench/*`` is served from the package's web
folder, the API paths answer from ``MockApi``. Nothing listens on a port and no gateway runs.
The values here are throwaway fixtures, never real credentials.
"""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlsplit

WEB = Path(__file__).resolve().parents[2] / "agents_memory" / "memory" / "web"
ORIGIN = "http://workbench.test"
NEW_KEY = "am_walk_" + "k" * 32  # the key the mocked POST /am/v1/keys mints, shown once
TYPES = {
    ".html": "text/html",
    ".js": "text/javascript",
    ".css": "text/css",
    ".json": "application/json",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
}
ME = {
    "user_id": "u_walk",
    "email": "walker@example.test",
    "language": None,
    "auth_method": "session",
}
TEAM = "team_walk"
WORKSPACES = {
    "workspaces": [
        {"workspace_id": "u_walk", "kind": "personal", "role": "owner"},
        {
            "workspace_id": TEAM,
            "kind": "team",
            "role": "owner",
            "name": "Walk team",
            "datasets": [
                {"dataset_id": "ds1", "name": None},
                {"dataset_id": "ds2", "name": "Contracts"},
            ],
        },
    ],
    "current_workspace_id": TEAM,
}
DAY = "2026-11-01T09:30:00Z"
TOOLS = {
    "recall_memory": {
        "total": 1,
        "memories": [
            {
                "memory_id": "m1",
                "content": "Ship on Friday",
                "kind": "decision",
                "namespace": "agent",
                "thread_id": "t1",
                "tags": {"topic": "release"},
                "author_user_id": "u_walk",
                "created_at": DAY,
            }
        ],
    },
    "list_memory_threads": {
        "summaries": [{"namespace": "agent", "thread_id": "t1"}],
        "next_cursor": None,
    },
    "list_investigations": {
        "investigations": [
            {
                "id": "inv1",
                "title": "Pricing",
                "finding_count": 1,
                "ruled_out_count": 1,
                "provenance_count": 1,
            }
        ],
        "next_cursor": "c2",
    },
    "recall_investigation": {
        "why": "One source contradicts the rise.",
        "budget": {"dropped": {}, "fetch": {}},
        "items": {
            "what_matters_now": [{"summary": "Price rises", "tags": ["contested"]}],
            "still_open": [{"summary": "Churn grows", "gap": "no_provenance"}],
            "decided": [{"summary": "Market is small", "kind": "finding"}],
            "overflow": 0,
        },
    },
    "list_ruled_out": {
        "ruled_out": [{"direction": "Free tier", "reason": "too costly", "created_at": DAY}]
    },
    "get_provenance": {
        "truncated": False,
        "provenance": [
            {
                "claim": "price rises",
                "stance": "contradict",
                "source_title": "Q3 report",
                "source_ref": "q3.pdf",
                "locator": {"page": 4},
                "quote": "flat prices",
                "redacted": False,
            }
        ],
    },
    "list_documents": {"documents": [{"document_id": "doc1", "name": "contract.pdf"}]},
    "list_annotations": {
        "annotations": [
            {
                "annotation_id": "a1",
                "quote": "net 30",
                "body": "Check the terms",
                "visibility": "team",
                "author_user_id": "u_walk",
                "created_at": DAY,
            }
        ]
    },
}


class MockApi:
    """Answers the Workbench's requests; ``unexpected`` lists any path it has no answer for."""

    def __init__(self) -> None:
        self.unexpected: list[str] = []
        self.keys = [
            {
                "key_id": "k1",
                "label": "laptop",
                "pinned_workspace_id": None,
                "created_at": DAY,
                "expires_at": None,
            }
        ]

    def answer(self, method: str, path: str, body: dict) -> tuple[int, object]:
        team = f"/am/v1/teams/{TEAM}"
        fixed = {
            ("GET", "/ready"): {"status": "ready", "mode": "full"},
            ("POST", "/am/v1/auth/session"): {"access_token": "walk-session"},
            ("GET", "/am/v1/me"): ME,
            ("PATCH", "/am/v1/me"): ME,
            ("GET", "/am/v1/workspaces"): WORKSPACES,
            ("GET", team): {
                "team_id": TEAM,
                "name": "Walk team",
                "role": "owner",
                "retention_days": 30,
            },
            ("GET", f"{team}/members?limit=200"): {
                "members": [
                    {"user_id": "u_walk", "email": ME["email"], "role": "owner"},
                    {"user_id": "u_mate", "email": "mate@example.test", "role": "member"},
                ]
            },
            ("GET", f"/am/v1/workspaces/{TEAM}/datasets"): {
                "workspace_id": TEAM,
                "datasets": [
                    {"dataset_id": "ds1", "name": None, "is_default": True},
                    {"dataset_id": "ds2", "name": "Contracts", "is_default": False},
                ],
            },
        }
        if (method, path) in fixed:
            return 200, fixed[(method, path)]
        if method == "GET" and path == "/workbench/session":
            return 404, {}  # no gateway: the Workbench keeps the session token in memory
        if method == "POST" and path == "/workbench/language":
            return 204, None
        if method == "GET" and path == "/am/v1/keys?limit=200":
            return 200, {"keys": self.keys}
        if method == "POST" and path == "/am/v1/keys":
            made = {"key_id": f"k{len(self.keys) + 1}", "label": body["label"], "created_at": DAY}
            self.keys.append({**made, "pinned_workspace_id": None, "expires_at": None})
            return 201, {**made, "api_key": NEW_KEY}
        name = path.removeprefix("/am/v1/tools/")
        if method == "POST" and name in TOOLS:
            return 200, TOOLS[name]
        self.unexpected.append(f"{method} {path}")
        return 404, {"error": {"code": "NOT_FOUND", "message": "no mock"}}

    def handle(self, route) -> None:
        request = route.request
        url = urlsplit(request.url)
        if url.path.startswith("/workbench/") and request.method == "GET":
            rel = url.path.removeprefix("/workbench/") or "index.html"
            if rel not in ("session", "language"):
                file = (WEB / rel).resolve()
                if WEB in file.parents and file.is_file():
                    return route.fulfill(
                        body=file.read_bytes(), content_type=TYPES.get(file.suffix, "text/plain")
                    )
        path = url.path + (f"?{url.query}" if url.query else "")
        body = json.loads(request.post_data) if request.post_data else {}
        status, data = self.answer(request.method, path, body)
        if data is None:
            return route.fulfill(status=status)
        return route.fulfill(status=status, content_type="application/json", body=json.dumps(data))
