"""Microsoft Graph client for Purview audit log queries and the directory (BUILD-SPEC 6.5).

Audit log queries are asynchronous: create one, poll its status on later runs, then page through
its records. Endpoints ("auditLogQuery" and "List records", Microsoft Graph v1.0):
    POST {base}/security/auditLog/queries
    GET  {base}/security/auditLog/queries/{id}           -> status
    GET  {base}/security/auditLog/queries/{id}/records   -> pages linked by @odata.nextLink

Never log request headers, tokens or record contents.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from typing import Any

import requests

GRAPH_SCOPE = "https://graph.microsoft.com/.default"
RETRY_STATUSES = (429, 500, 502, 503, 504)
TERMINAL_OK = "succeeded"
TERMINAL_FAILED = ("failed", "cancelled")


class GraphError(RuntimeError):
    """A Graph call failed; the message carries the status and Graph's error code, not the body."""

    def __init__(self, action: str, status: int, code: str) -> None:
        hint = ""
        if status in (401, 403):
            hint = (
                " The collector identity needs the Graph application permission"
                " AuditLogsQuery.Read.All (scripts/05-grant-graph-permissions.ps1)."
            )
        super().__init__(f"{action} failed with HTTP {status} ({code}).{hint}")
        self.status = status


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class GraphClient:
    """Minimal Graph REST client: bearer token from a credential, retries with Retry-After."""

    def __init__(
        self,
        base: str,
        credential: Any,
        session: Any | None = None,
        max_retries: int = 4,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.base = base.rstrip("/")
        self._credential = credential
        self._session = session or requests.Session()
        self._max_retries = max_retries
        self._sleep = sleep
        self._token: str | None = None
        self._expires_on = 0

    def _bearer(self) -> str:
        if self._token is None or self._expires_on - time.time() < 120:
            access = self._credential.get_token(GRAPH_SCOPE)
            self._token, self._expires_on = access.token, int(access.expires_on)
        return self._token

    def request(
        self, method: str, url: str, action: str, json_body: Any | None = None
    ) -> dict:
        if not url.startswith("https://"):
            url = f"{self.base}{url}"
        for attempt in range(self._max_retries + 1):
            response = self._session.request(
                method,
                url,
                json=json_body,
                headers={"Authorization": f"Bearer {self._bearer()}"},
                timeout=60,
            )
            if response.status_code in RETRY_STATUSES and attempt < self._max_retries:
                retry_after = response.headers.get("Retry-After", "")
                self._sleep(
                    float(retry_after) if retry_after.isdigit() else 2.0 * (attempt + 1)
                )
                continue
            if response.status_code >= 400:
                try:
                    code = response.json().get("error", {}).get("code", "unknown")
                except ValueError:
                    code = "unknown"
                raise GraphError(action, response.status_code, code)
            return response.json() if response.content else {}
        raise AssertionError("unreachable")

    def paged(self, path: str, action: str) -> Iterator[dict]:
        """Yield every item across pages, following @odata.nextLink."""
        url: str | None = path
        while url:
            page = self.request("GET", url, action)
            yield from page.get("value", [])
            url = page.get("@odata.nextLink")


class AuditClient:
    def __init__(self, graph: GraphClient) -> None:
        self.graph = graph

    def create_query(
        self,
        start: datetime,
        end: datetime,
        operations: tuple[str, ...],
        display_name: str,
    ) -> str:
        body = {
            "displayName": display_name,
            "filterStartDateTime": _iso(start),
            "filterEndDateTime": _iso(end),
            "operationFilters": list(operations),
        }
        result = self.graph.request(
            "POST", "/security/auditLog/queries", "Create audit log query", body
        )
        return str(result["id"])

    def get_status(self, query_id: str) -> str:
        result = self.graph.request(
            "GET", f"/security/auditLog/queries/{query_id}", "Get audit log query"
        )
        return str(result.get("status", "")).lower()

    def records(self, query_id: str) -> Iterator[dict]:
        return self.graph.paged(
            f"/security/auditLog/queries/{query_id}/records", "List audit log records"
        )


def directory_users(graph: GraphClient, group_id: str = "") -> Iterator[dict]:
    """Users with department and cost center: members of group_id, or every user.

    Group members need GroupMember.ReadBasic.All in addition to User.Read.All
    ("List group members", Microsoft Graph v1.0).
    """
    select = "$select=id,userPrincipalName,department,employeeOrgData"
    path = (
        f"/groups/{group_id}/members/microsoft.graph.user?{select}"
        if group_id
        else f"/users?{select}"
    )
    return graph.paged(path, "List directory users")
