"""Graph audit client: query body, paging, retries and errors (BUILD-SPEC 6.5)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from audit_client import AuditClient, GraphClient, GraphError, directory_users
from fakes import FakeCredential, FakeResponse, FakeSession

BASE = "https://graph.microsoft.com/v1.0"


def _client(
    responses: list[FakeResponse],
) -> tuple[GraphClient, FakeSession, list[float]]:
    session = FakeSession(responses)
    sleeps: list[float] = []
    return (
        GraphClient(BASE, FakeCredential(), session=session, sleep=sleeps.append),
        session,
        sleeps,
    )


def test_create_query_sends_window_and_operations() -> None:
    graph, session, _ = _client(
        [FakeResponse(201, {"id": "q-1", "status": "notStarted"})]
    )
    start = datetime(2026, 12, 1, 6, tzinfo=UTC)
    end = datetime(2026, 12, 1, 12, tzinfo=UTC)
    query_id = AuditClient(graph).create_query(
        start,
        end,
        ("CopilotInteraction", "ConnectedAIAppInteraction"),
        "foundry-agents-x",
    )
    assert query_id == "q-1"
    method, url, body = session.calls[0]
    assert (method, url) == ("POST", f"{BASE}/security/auditLog/queries")
    assert body == {
        "displayName": "foundry-agents-x",
        "filterStartDateTime": "2026-12-01T06:00:00Z",
        "filterEndDateTime": "2026-12-01T12:00:00Z",
        "operationFilters": ["CopilotInteraction", "ConnectedAIAppInteraction"],
    }


def test_records_follow_next_link_across_pages() -> None:
    next1 = f"{BASE}/security/auditLog/queries/q-1/records?$skiptoken=a"
    next2 = f"{BASE}/security/auditLog/queries/q-1/records?$skiptoken=b"
    graph, session, _ = _client(
        [
            FakeResponse(
                200, {"value": [{"id": "1"}, {"id": "2"}], "@odata.nextLink": next1}
            ),
            FakeResponse(200, {"value": [{"id": "3"}], "@odata.nextLink": next2}),
            FakeResponse(200, {"value": []}),
        ]
    )
    ids = [r["id"] for r in AuditClient(graph).records("q-1")]
    assert ids == ["1", "2", "3"]
    assert [url for _, url, _ in session.calls] == [
        f"{BASE}/security/auditLog/queries/q-1/records",
        next1,
        next2,
    ]


def test_throttling_is_retried_with_retry_after() -> None:
    graph, _, sleeps = _client(
        [
            FakeResponse(
                429, {"error": {"code": "TooManyRequests"}}, {"Retry-After": "7"}
            ),
            FakeResponse(200, {"id": "q-1", "status": "Running"}),
        ]
    )
    assert AuditClient(graph).get_status("q-1") == "running"
    assert sleeps == [7.0]


def test_forbidden_explains_the_missing_graph_permission() -> None:
    graph, _, _ = _client(
        [FakeResponse(403, {"error": {"code": "Forbidden", "message": "x"}})]
    )
    with pytest.raises(GraphError, match="AuditLogsQuery.Read.All") as error:
        AuditClient(graph).get_status("q-1")
    assert error.value.status == 403


def test_directory_users_uses_group_members_when_a_group_is_set() -> None:
    graph, session, _ = _client([FakeResponse(200, {"value": [{"id": "u"}]})])
    assert [u["id"] for u in directory_users(graph, "g-1")] == ["u"]
    assert session.calls[0][1].startswith(
        f"{BASE}/groups/g-1/members/microsoft.graph.user?"
    )
