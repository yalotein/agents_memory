"""
Request Tracker

Tracks agent requests through their lifecycle for monitoring,
debugging, and analytics purposes.
"""

import asyncio
import logging
from datetime import datetime, timezone
from typing import Optional

from supabase import create_client

from .models import AgentRequest, AgentResponse, ResponseStatus


logger = logging.getLogger(__name__)


class RequestTracker:
    """
    Tracks agent requests in Supabase for observability.

    Features:
    - Request lifecycle tracking
    - Parent-child relationship for delegated requests
    - Status updates
    - Performance metrics
    """

    def __init__(
        self,
        supabase_url: Optional[str] = None,
        supabase_key: Optional[str] = None,
    ):
        """
        Initialize the request tracker.

        Args:
            supabase_url: Supabase API URL
            supabase_key: Supabase API key (anon or service_role)
        """
        import os

        self.supabase_url = supabase_url or os.getenv("SUPABASE_URL")
        self.supabase_key = supabase_key or os.getenv("SUPABASE_ANON_KEY")

        if self.supabase_url and self.supabase_key:
            self.supabase = create_client(self.supabase_url, self.supabase_key)
            self.enabled = True
        else:
            self.supabase = None
            self.enabled = False
            logger.warning("Supabase not configured, request tracking disabled")

    async def track_request(self, request: AgentRequest) -> bool:
        """
        Record the start of a request.

        Args:
            request: The AgentRequest to track

        Returns:
            True if tracking successful, False otherwise
        """
        if not self.enabled:
            return False

        try:
            self.supabase.table("agent_requests").insert({
                "request_id": request.request_id,
                "source": request.source.value,
                "task_type": request.task_type,
                "status": "processing",
                "started_at": datetime.now(timezone.utc).isoformat(),
                "callback_url": request.callback_url,
                "session_id": request.session_id,
                "parent_request_id": request.parent_request_id,
                "metadata": request.metadata,
            }).execute()

            logger.debug(f"Tracked request start: {request.request_id}")
            return True

        except Exception as e:
            logger.error(f"Failed to track request: {e}")
            return False

    async def update_status(
        self,
        request_id: str,
        status: str,
        response: Optional[AgentResponse] = None,
        error: Optional[str] = None,
    ) -> bool:
        """
        Update the status of a tracked request.

        Args:
            request_id: The request ID to update
            status: New status value
            response: Optional AgentResponse with result
            error: Optional error message

        Returns:
            True if update successful, False otherwise
        """
        if not self.enabled:
            return False

        try:
            update_data = {
                "status": status,
                "completed_at": datetime.now(timezone.utc).isoformat(),
            }

            if response:
                update_data["result"] = response.result
                update_data["agent_type"] = response.agent_type

            if error:
                update_data["error"] = error

            self.supabase.table("agent_requests").update(
                update_data
            ).eq("request_id", request_id).execute()

            logger.debug(f"Updated request status: {request_id} -> {status}")
            return True

        except Exception as e:
            logger.error(f"Failed to update request status: {e}")
            return False

    async def get_request(self, request_id: str) -> Optional[dict]:
        """
        Retrieve tracking data for a request.

        Args:
            request_id: The request ID to retrieve

        Returns:
            Request tracking data or None if not found
        """
        if not self.enabled:
            return None

        try:
            result = self.supabase.table("agent_requests").select(
                "*"
            ).eq("request_id", request_id).single().execute()

            return result.data

        except Exception as e:
            logger.error(f"Failed to get request: {e}")
            return None

    async def get_session_history(
        self,
        session_id: str,
        limit: int = 20,
    ) -> list[dict]:
        """
        Get request history for a session.

        Args:
            session_id: The session ID
            limit: Maximum number of records to return

        Returns:
            List of request tracking data
        """
        if not self.enabled:
            return []

        try:
            result = self.supabase.table("agent_requests").select(
                "*"
            ).eq("session_id", session_id).order(
                "started_at", desc=True
            ).limit(limit).execute()

            return result.data

        except Exception as e:
            logger.error(f"Failed to get session history: {e}")
            return []

    async def get_metrics(
        self,
        source: Optional[str] = None,
        agent_type: Optional[str] = None,
        hours: int = 24,
    ) -> dict:
        """
        Get metrics for tracked requests.

        Args:
            source: Filter by source
            agent_type: Filter by agent type
            hours: Time window in hours

        Returns:
            Metrics dictionary
        """
        if not self.enabled:
            return {}

        try:
            from datetime import timedelta

            cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)

            query = self.supabase.table("agent_requests").select(
                "*"
            ).gte("started_at", cutoff.isoformat())

            if source:
                query = query.eq("source", source)
            if agent_type:
                query = query.eq("agent_type", agent_type)

            result = query.execute()

            # Calculate metrics
            requests = result.data or []
            total = len(requests)
            successful = sum(1 for r in requests if r.get("status") == "success")
            failed = sum(1 for r in requests if r.get("status") == "failed")

            # Calculate average duration
            durations = []
            for r in requests:
                if r.get("started_at") and r.get("completed_at"):
                    start = datetime.fromisoformat(r["started_at"])
                    end = datetime.fromisoformat(r["completed_at"])
                    durations.append((end - start).total_seconds())

            avg_duration = sum(durations) / len(durations) if durations else 0

            return {
                "total_requests": total,
                "successful": successful,
                "failed": failed,
                "success_rate": successful / total if total > 0 else 0,
                "avg_duration_seconds": avg_duration,
                "by_source": self._group_by(requests, "source"),
                "by_agent": self._group_by(requests, "agent_type"),
                "by_status": self._group_by(requests, "status"),
            }

        except Exception as e:
            logger.error(f"Failed to get metrics: {e}")
            return {}

    def _group_by(self, requests: list, field: str) -> dict:
        """Group requests by a field and count."""
        groups = {}
        for r in requests:
            value = r.get(field, "unknown")
            groups[value] = groups.get(value, 0) + 1
        return groups


class InMemoryTracker(RequestTracker):
    """
    In-memory fallback tracker when Supabase is not available.

    Useful for development and testing.
    """

    def __init__(self):
        """Initialize in-memory storage."""
        super().__init__()
        self._storage = {}
        self._by_session = {}
        self.enabled = True

    async def track_request(self, request: AgentRequest) -> bool:
        """Store request in memory."""
        self._storage[request.request_id] = {
            "request_id": request.request_id,
            "source": request.source.value,
            "task_type": request.task_type,
            "status": "processing",
            "started_at": datetime.now(timezone.utc).isoformat(),
            "callback_url": request.callback_url,
            "session_id": request.session_id,
            "parent_request_id": request.parent_request_id,
            "metadata": request.metadata,
        }

        if request.session_id:
            if request.session_id not in self._by_session:
                self._by_session[request.session_id] = []
            self._by_session[request.session_id].append(request.request_id)

        return True

    async def update_status(
        self,
        request_id: str,
        status: str,
        response: Optional[AgentResponse] = None,
        error: Optional[str] = None,
    ) -> bool:
        """Update request in memory."""
        if request_id in self._storage:
            self._storage[request_id]["status"] = status
            self._storage[request_id]["completed_at"] = datetime.now(timezone.utc).isoformat()

            if response:
                self._storage[request_id]["result"] = response.result
                self._storage[request_id]["agent_type"] = response.agent_type

            if error:
                self._storage[request_id]["error"] = error

            return True
        return False

    async def get_request(self, request_id: str) -> Optional[dict]:
        """Get request from memory."""
        return self._storage.get(request_id)

    async def get_session_history(
        self,
        session_id: str,
        limit: int = 20,
    ) -> list[dict]:
        """Get session history from memory."""
        if session_id not in self._by_session:
            return []

        request_ids = self._by_session[session_id][-limit:]
        return [
            self._storage[rid]
            for rid in request_ids
            if rid in self._storage
        ]

    async def get_metrics(
        self,
        source: Optional[str] = None,
        agent_type: Optional[str] = None,
        hours: int = 24,
    ) -> dict:
        """Calculate metrics from in-memory storage."""
        from datetime import timedelta

        cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)

        requests = [
            r for r in self._storage.values()
            if datetime.fromisoformat(r["started_at"]) >= cutoff
        ]

        if source:
            requests = [r for r in requests if r["source"] == source]
        if agent_type:
            requests = [r for r in requests if r.get("agent_type") == agent_type]

        total = len(requests)
        successful = sum(1 for r in requests if r["status"] == "success")
        failed = sum(1 for r in requests if r["status"] == "failed")

        return {
            "total_requests": total,
            "successful": successful,
            "failed": failed,
            "success_rate": successful / total if total > 0 else 0,
            "avg_duration_seconds": 0,  # Not tracked in memory
            "by_source": self._group_by(requests, "source"),
            "by_agent": self._group_by(requests, "agent_type"),
            "by_status": self._group_by(requests, "status"),
        }
