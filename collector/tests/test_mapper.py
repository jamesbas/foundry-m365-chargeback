"""Record mapping to CopilotAudit_CL and UserDirectory_CL rows (BUILD-SPEC 6.5, 9.2)."""

from __future__ import annotations

from datetime import UTC, datetime

from fakes import sample_record
from mapper import map_audit_record, map_directory_user

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
AUDIT_COLUMNS = {
    "TimeGenerated",
    "RecordId",
    "Operation",
    "RecordType",
    "UserId",
    "UserUpn",
    "AgentId",
    "AgentName",
    "AgentVersion",
    "AppIdentity",
    "AppHost",
    "ThreadId",
    "ClientRegion",
    "RawAuditData",
}


def test_maps_top_level_and_audit_data_fields() -> None:
    record = sample_record()
    row = map_audit_record(record, NOW)
    assert set(row) == AUDIT_COLUMNS
    assert row["RecordId"] == "rec-1"
    assert row["TimeGenerated"] == "2026-12-01T10:00:00Z"
    assert row["Operation"] == "CopilotInteraction"
    assert row["RecordType"] == "copilotInteraction"
    assert row["UserUpn"] == "test.user@example.com"
    assert row["AgentName"] == "Demo hosted assistant"
    assert row["AppHost"] == "Teams"
    assert row["ThreadId"] == "19:thread-1@thread.v2"
    assert row["ClientRegion"] == "NAM"
    assert row["RawAuditData"] is record["auditData"]


def test_missing_fields_become_empty_strings() -> None:
    row = map_audit_record({"id": "rec-2", "auditData": {}}, NOW)
    assert row["RecordId"] == "rec-2"
    assert row["TimeGenerated"] == NOW.isoformat()
    for column in AUDIT_COLUMNS - {"RecordId", "TimeGenerated", "RawAuditData"}:
        assert row[column] == "", column
    assert row["RawAuditData"] == {}


def test_tolerates_null_or_malformed_audit_data() -> None:
    assert map_audit_record({"id": "r", "auditData": None}, NOW)["AgentId"] == ""
    assert map_audit_record({"id": "r", "auditData": "oops"}, NOW)["RawAuditData"] == {}
    row = map_audit_record(sample_record(CopilotEventData=None), NOW)
    assert row["AppHost"] == "" and row["ThreadId"] == ""


def test_user_id_takes_only_a_guid_and_upn_comes_from_the_upn_fields() -> None:
    oid = "12D24F71-64C7-49B3-821F-F8884F3F373E"
    row = map_audit_record(
        {
            "id": "r",
            "userId": "a@example.com",
            "auditData": {"UserId": "a@example.com", "UserKey": oid},
        },
        NOW,
    )
    assert row["UserId"] == oid.lower() and row["UserUpn"] == "a@example.com"
    puid = map_audit_record(
        {
            "id": "r",
            "userId": "a@example.com",
            "auditData": {"UserKey": "10032001ABCDEF"},
        },
        NOW,
    )
    assert puid["UserId"] == "" and puid["UserUpn"] == "a@example.com"


def test_directory_user_maps_cost_center_and_tolerates_missing_org_data() -> None:
    user = {
        "id": "oid-1",
        "userPrincipalName": "a@example.com",
        "department": "Finance",
        "employeeOrgData": {"costCenter": "CC-1"},
    }
    assert map_directory_user(user, NOW) == {
        "TimeGenerated": NOW.isoformat(),
        "UserId": "oid-1",
        "UserUpn": "a@example.com",
        "Department": "Finance",
        "CostCenter": "CC-1",
        "Source": "graph",
    }
    bare = map_directory_user({"id": "oid-2", "employeeOrgData": None}, NOW)
    assert bare["CostCenter"] == "" and bare["Department"] == ""
