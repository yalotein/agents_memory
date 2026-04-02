"""
标题: SupabaseRlsMemory - 用 Supabase（PostgREST + RLS）持久化对话消息

Input:
 - 参数:
   - supabase_url (str, required): Supabase 项目 URL（自托管一般是 http://<server>:8000）
   - supabase_anon_key (str, required): anon key（配合用户 JWT 才会被 RLS 隔离）
   - timeout_seconds (float, optional, default=15.0): HTTP 超时（秒）
 - 上下文:
   - 每次读写必须携带用户 JWT：Authorization: Bearer <access_token>
   - 表结构与 RLS 由 `supabase_schema.sql` 提供

Output:
 - create_session -> session_id (str)
 - append_message -> inserted row (dict)
 - get_recent_messages -> list[dict]
 - errors:
   - SupabaseAuthError: JWT 缺失/无效
   - SupabaseRlsError: RLS 拒绝（跨用户）
   - SupabaseRequestError: 其他错误

Why:
 - 用 RLS 做强隔离，避免 service role 绕过导致数据串号。

References:
 - Supabase REST API - https://supabase.com/docs/guides/api/rest
 - PostgREST insert/select - https://postgrest.org/en/stable/references/api/tables_views.html

Calls:
 - httpx.AsyncClient

Example:
 - mem = SupabaseRlsMemory(...)
 - sid = await mem.create_session(jwt=token)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

import httpx

Role = Literal["user", "assistant", "system"]


class SupabaseRequestError(RuntimeError):
    pass


class SupabaseAuthError(SupabaseRequestError):
    pass


class SupabaseRlsError(SupabaseRequestError):
    pass


def _raise_for_supabase_error(status_code: int, payload: Any) -> None:
    if status_code < 400:
        return
    if status_code in (401, 403):
        # Could be auth invalid or RLS reject; separate messages help debugging.
        raise SupabaseAuthError(f"Supabase auth/RLS failed ({status_code}): {payload!r}")
    raise SupabaseRequestError(f"Supabase request failed ({status_code}): {payload!r}")


@dataclass(frozen=True)
class SupabaseRlsMemory:
    supabase_url: str
    supabase_anon_key: str
    timeout_seconds: float = 60.0  # 增加超时时间到 60 秒

    @property
    def _rest_base(self) -> str:
        return self.supabase_url.rstrip("/") + "/rest/v1"

    def _headers(self, jwt: str) -> dict[str, str]:
        token = (jwt or "").strip()
        if not token:
            raise SupabaseAuthError("Missing Supabase JWT.")
        return {
            "apikey": self.supabase_anon_key,
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    async def create_session(self, *, jwt: str, title: str | None = None) -> str:
        url = f"{self._rest_base}/chat_sessions"
        body: dict[str, Any] = {}
        if title is not None:
            body["title"] = title
        headers = self._headers(jwt) | {"Prefer": "return=representation"}

        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            resp = await client.post(url, headers=headers, json=body)
            payload = resp.json() if resp.content else None
            _raise_for_supabase_error(resp.status_code, payload)
            if not isinstance(payload, list) or not payload or not isinstance(payload[0], dict) or "id" not in payload[0]:
                raise SupabaseRequestError(f"Unexpected create_session response: {payload!r}")
            return str(payload[0]["id"])

    async def append_message(
        self,
        *,
        jwt: str,
        session_id: str,
        role: Role,
        content: str,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        sid = (session_id or "").strip()
        text = (content or "").strip()
        if not sid:
            raise SupabaseRequestError("session_id is required")
        if not text:
            raise SupabaseRequestError("content is required")

        url = f"{self._rest_base}/chat_messages"
        headers = self._headers(jwt) | {"Prefer": "return=representation"}
        body = {"session_id": sid, "role": role, "content": text, "metadata": metadata or {}}

        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            resp = await client.post(url, headers=headers, json=body)
            payload = resp.json() if resp.content else None
            _raise_for_supabase_error(resp.status_code, payload)
            if not isinstance(payload, list) or not payload or not isinstance(payload[0], dict):
                raise SupabaseRequestError(f"Unexpected append_message response: {payload!r}")
            return payload[0]

    async def get_recent_messages(self, *, jwt: str, session_id: str, limit: int = 20) -> list[dict[str, Any]]:
        sid = (session_id or "").strip()
        if not sid:
            raise SupabaseRequestError("session_id is required")
        lim = int(limit)
        if lim < 1 or lim > 200:
            raise SupabaseRequestError("limit must be in [1,200]")

        url = f"{self._rest_base}/chat_messages"
        headers = self._headers(jwt)
        params = {
            "select": "id,session_id,role,content,metadata,created_at",
            "session_id": f"eq.{sid}",
            "order": "created_at.asc",
            "limit": str(lim),
        }

        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            resp = await client.get(url, headers=headers, params=params)
            payload = resp.json() if resp.content else None
            _raise_for_supabase_error(resp.status_code, payload)
            if not isinstance(payload, list):
                raise SupabaseRequestError(f"Unexpected get_recent_messages response: {payload!r}")
            return [x for x in payload if isinstance(x, dict)]

