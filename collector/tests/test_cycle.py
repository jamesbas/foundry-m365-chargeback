"""Pending/done/failed blob handling and the run cycle (BUILD-SPEC 6.5)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from audit_client import AuditClient, GraphClient
from cycle import run_audit_cycle
from fakes import (
    FakeContainer,
    FakeCredential,
    FakeIngestionClient,
    FakeResponse,
    FakeSession,
    sample_record,
)
from ingest import Uploader
from state import QueryStore

from config import Settings

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
SETTINGS = Settings.from_env(
    {
        "DCR_ENDPOINT": "https://dcr.example",
        "DCR_IMMUTABLE_ID": "dcr-1",
        "STATE_BLOB_SERVICE_URI": "https://st.example",
    }
)


class FakeAudit:
    """Scripted audit client: statuses per query ID, records per query ID."""

    def __init__(
        self, statuses: dict[str, str], records: dict[str, list] | None = None
    ) -> None:
        self.statuses = statuses
        self.record_pages = records or {}
        self.created: list[tuple] = []

    def create_query(self, start, end, operations, name) -> str:
        self.created.append((start, end, operations, name))
        query_id = f"new-{len(self.created)}"
        self.statuses.setdefault(query_id, "notStarted")
        return query_id

    def get_status(self, query_id: str) -> str:
        return self.statuses[query_id]

    def records(self, query_id: str):
        return iter(self.record_pages.get(query_id, []))


def _uploader() -> tuple[Uploader, FakeIngestionClient]:
    client = FakeIngestionClient()
    return Uploader("https://dcr.example", "dcr-1", None, client=client), client


def test_settings_defaults_match_the_spec() -> None:
    assert SETTINGS.graph_base == "https://graph.microsoft.com/v1.0"
    assert SETTINGS.operations == ("CopilotInteraction", "ConnectedAIAppInteraction")
    assert (
        SETTINGS.lookback_hours,
        SETTINGS.overlap_hours,
        SETTINGS.query_interval_hours,
    ) == (6, 3, 3)


def test_first_run_creates_a_six_hour_query_and_keeps_it_pending() -> None:
    container = FakeContainer()
    audit = FakeAudit({})
    summary = run_audit_cycle(
        NOW, SETTINGS, audit, QueryStore(container), _uploader()[0]
    )
    (start, end, operations, name) = audit.created[0]
    assert (end - start, name) == (timedelta(hours=6), "foundry-agents-202612011200")
    assert operations == ("CopilotInteraction", "ConnectedAIAppInteraction")
    assert summary.created == "new-1" and summary.still_running == ["new-1"]
    assert "pending/new-1.json" in container.blobs
    assert QueryStore(container).last_window_end() == NOW


def test_no_new_query_until_the_interval_has_passed() -> None:
    container = FakeContainer()
    QueryStore(container).set_last_window_end(NOW - timedelta(hours=1))
    audit = FakeAudit({})
    run_audit_cycle(NOW, SETTINGS, audit, QueryStore(container), _uploader()[0])
    assert audit.created == []
    run_audit_cycle(
        NOW + timedelta(hours=2), SETTINGS, audit, QueryStore(container), _uploader()[0]
    )
    assert len(audit.created) == 1


def test_succeeded_query_is_uploaded_and_moved_to_done() -> None:
    container = FakeContainer()
    store = QueryStore(container)
    store.set_last_window_end(NOW)
    store.add_pending({"id": "q-ok"})
    store.add_pending({"id": "q-bad"})
    store.add_pending({"id": "q-run"})
    audit = FakeAudit(
        {"q-ok": "succeeded", "q-bad": "failed", "q-run": "running"},
        {"q-ok": [sample_record("r1"), sample_record("r2")]},
    )
    uploader, client = _uploader()
    summary = run_audit_cycle(NOW, SETTINGS, audit, store, uploader)

    assert summary.uploaded == {"q-ok": 2}
    assert summary.failed == ["q-bad"] and summary.still_running == ["q-run"]
    assert sorted(container.blobs) == [
        "done/q-ok.json",
        "failed/q-bad.json",
        "pending/q-run.json",
        "state/last-window.json",
    ]
    assert json.loads(container.blobs["done/q-ok.json"])["records"] == 2
    ((_, stream, logs),) = client.calls
    assert stream == "Custom-CopilotAudit_CL"
    assert [row["RecordId"] for row in logs] == ["r1", "r2"]


def test_multi_page_records_flow_end_to_end_through_graph_paging() -> None:
    base = "https://graph.microsoft.com/v1.0"
    session = FakeSession(
        [
            FakeResponse(200, {"id": "q-1", "status": "succeeded"}),
            FakeResponse(
                200,
                {
                    "value": [sample_record("r1")],
                    "@odata.nextLink": f"{base}/security/auditLog/queries/q-1/records?$skiptoken=1",
                },
            ),
            FakeResponse(200, {"value": [sample_record("r2"), sample_record("r3")]}),
        ]
    )
    audit = AuditClient(GraphClient(base, FakeCredential(), session=session))
    container = FakeContainer()
    store = QueryStore(container)
    store.set_last_window_end(NOW)
    store.add_pending({"id": "q-1"})
    uploader, client = _uploader()
    summary = run_audit_cycle(NOW, SETTINGS, audit, store, uploader)
    assert summary.uploaded == {"q-1": 3}
    assert [row["RecordId"] for _, _, logs in client.calls for row in logs] == [
        "r1",
        "r2",
        "r3",
    ]
