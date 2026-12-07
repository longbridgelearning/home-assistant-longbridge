"""A small client for the Longbridge public API, version 1."""

from __future__ import annotations

from typing import Any

import aiohttp

from .const import DEFAULT_BASE_URL

TIMEOUT = aiohttp.ClientTimeout(total=20)


class LongbridgeError(Exception):
    """Any error from the Longbridge API."""

    def __init__(self, message: str, *, code: str = "error", status: int | None = None) -> None:
        """Keep the API's code and message."""
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status


class LongbridgeConnectionError(LongbridgeError):
    """Longbridge could not be reached, or answered 5xx (try again later)."""


class LongbridgeAuthError(LongbridgeError):
    """The API key was refused (401)."""


class LongbridgeRequestError(LongbridgeError):
    """The request was refused (400, 403, 404, 409, 429): the message says why."""


def normalize_base_url(url: str | None) -> str:
    """Return the base URL without a trailing slash or /v1."""
    url = (url or DEFAULT_BASE_URL).strip().rstrip("/")
    if url.endswith("/v1"):
        url = url[: -len("/v1")]
    return url


class LongbridgeClient:
    """Calls `/v1/...` with a family API key."""

    def __init__(self, session: aiohttp.ClientSession, api_key: str, base_url: str | None = None) -> None:
        """Set up the client."""
        self._session = session
        self._api_key = api_key
        self.base_url = normalize_base_url(base_url)

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
    ) -> Any:
        url = f"{self.base_url}/v1{path}"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Accept": "application/json",
        }
        if params:
            params = {k: str(v) for k, v in params.items() if v is not None}
        try:
            async with self._session.request(
                method, url, headers=headers, params=params, json=json, timeout=TIMEOUT
            ) as resp:
                try:
                    body = await resp.json(content_type=None)
                except aiohttp.ContentTypeError, ValueError:
                    body = None
                if resp.status < 400:
                    return body
                error = body.get("error") if isinstance(body, dict) else None
                if not isinstance(error, dict):
                    error = {}
                code = str(error.get("code") or f"http_{resp.status}")
                message = str(error.get("message") or f"Longbridge answered HTTP {resp.status}")
                if resp.status == 401:
                    raise LongbridgeAuthError(message, code=code, status=resp.status)
                if resp.status >= 500:
                    raise LongbridgeConnectionError(message, code=code, status=resp.status)
                raise LongbridgeRequestError(message, code=code, status=resp.status)
        except (TimeoutError, aiohttp.ClientError) as err:
            raise LongbridgeConnectionError(f"Could not reach Longbridge: {err}", code="cannot_connect") from err

    # Reads.

    async def get_family(self) -> dict[str, Any]:
        """GET /v1/family: the family and its people."""
        return await self._request("GET", "/family")

    async def get_summary(self, date: str | None = None) -> dict[str, Any]:
        """GET /v1/summary: every child's day at a glance."""
        return await self._request("GET", "/summary", params={"date": date})

    async def get_events(self, after: int | None = None, limit: int | None = None) -> dict[str, Any]:
        """GET /v1/events: events after a cursor, oldest first."""
        return await self._request("GET", "/events", params={"after": after, "limit": limit})

    async def get_triggers(self) -> list[dict[str, Any]]:
        """GET /v1/triggers."""
        return await self._request("GET", "/triggers") or []

    async def get_chores(self) -> list[dict[str, Any]]:
        """GET /v1/chores."""
        return await self._request("GET", "/chores") or []

    # Writes.

    async def fire_trigger(
        self,
        trigger_id: str | int,
        *,
        assign_to: str | None = None,
        due_by: str | None = None,
        available_at: str | None = None,
    ) -> dict[str, Any]:
        """POST /v1/triggers/{id}/fire: answers an Assignment."""
        body = _compact({"assign_to": assign_to, "due_by": due_by, "available_at": available_at})
        return await self._request("POST", f"/triggers/{trigger_id}/fire", json=body)

    async def assign_chore(
        self,
        chore_id: str | int,
        *,
        person: str | None = None,
        people: list[str] | None = None,
        date: str | None = None,
        fcfs: bool | None = None,
        due_by: str | None = None,
        available_at: str | None = None,
    ) -> dict[str, Any]:
        """POST /v1/chores/{id}/assign: answers an Assignment."""
        body = _compact(
            {
                "person": person,
                "people": people,
                "date": date,
                "fcfs": fcfs,
                "due_by": due_by,
                "available_at": available_at,
            }
        )
        return await self._request("POST", f"/chores/{chore_id}/assign", json=body)

    async def complete_schedule(
        self,
        schedule_id: str | int,
        *,
        person: str | None = None,
        date: str | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        """POST /v1/schedules/{id}/complete."""
        body = _compact({"person": person, "date": date, "note": note})
        return await self._request("POST", f"/schedules/{schedule_id}/complete", json=body)

    async def approve(self, completion_id: str | int, note: str | None = None) -> dict[str, Any]:
        """POST /v1/approvals/{id}/approve."""
        return await self._request("POST", f"/approvals/{completion_id}/approve", json=_compact({"note": note}))

    async def reject(self, completion_id: str | int, note: str | None = None) -> dict[str, Any]:
        """POST /v1/approvals/{id}/reject."""
        return await self._request("POST", f"/approvals/{completion_id}/reject", json=_compact({"note": note}))

    async def approve_all(self) -> dict[str, Any]:
        """POST /v1/approvals/approve-all."""
        return await self._request("POST", "/approvals/approve-all", json={})


def _compact(body: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in body.items() if v is not None}
