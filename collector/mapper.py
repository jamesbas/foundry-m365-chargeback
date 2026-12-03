"""Map Graph records to custom table rows (BUILD-SPEC 6.5 and 9.2)."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

_GUID = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE
)


def _text(value: Any) -> str:
    return "" if value is None else str(value)


def _object_id(*candidates: Any) -> str:
    """First GUID-shaped candidate, lowercased, or "" (UPNs and PUIDs aren't object IDs)."""
    for value in candidates:
        text = _text(value).strip()
        if _GUID.match(text):
            return text.lower()
    return ""


def map_audit_record(
    record: dict[str, Any], now: datetime | None = None
) -> dict[str, Any]:
    """One auditLogRecord -> one CopilotAudit_CL row. Missing fields become empty strings.

    Top-level names follow the auditLogRecord resource (Microsoft Graph v1.0); auditData names
    follow the documented Copilot audit schema (Learn: "Audit logs for Copilot and AI
    applications" and the Management Activity API Copilot schema): AgentId, AgentName,
    AgentVersion, AppIdentity and ClientRegion at the top level, AppHost and ThreadId under
    CopilotEventData. In that schema UserId is the UPN, and UserKey is a GUID for Copilot records
    (a PUID for SharePoint and Exchange), so UserId (object ID) only takes a GUID-shaped value
    and is empty otherwise. Test T1 confirms the values on real records; RawAuditData keeps
    everything for that check.
    """
    audit = record.get("auditData") or {}
    if not isinstance(audit, dict):
        audit = {}
    event = audit.get("CopilotEventData") or {}
    if not isinstance(event, dict):
        event = {}
    created = record.get("createdDateTime") or audit.get("CreationTime")
    return {
        "TimeGenerated": _text(created) or (now or datetime.now(UTC)).isoformat(),
        "RecordId": _text(record.get("id") or audit.get("Id")),
        "Operation": _text(record.get("operation") or audit.get("Operation")),
        "RecordType": _text(
            record.get("auditLogRecordType") or audit.get("RecordType")
        ),
        "UserId": _object_id(audit.get("UserKey"), record.get("userId")),
        "UserUpn": _text(
            record.get("userPrincipalName")
            or audit.get("UserId")
            or (record.get("userId") if "@" in _text(record.get("userId")) else "")
        ),
        "AgentId": _text(audit.get("AgentId")),
        "AgentName": _text(audit.get("AgentName")),
        "AgentVersion": _text(audit.get("AgentVersion")),
        "AppIdentity": _text(audit.get("AppIdentity")),
        "AppHost": _text(event.get("AppHost")),
        "ThreadId": _text(event.get("ThreadId")),
        "ClientRegion": _text(audit.get("ClientRegion")),
        "RawAuditData": audit,
    }


def map_directory_user(user: dict[str, Any], now: datetime) -> dict[str, Any]:
    """One Graph user -> one UserDirectory_CL row (Source = graph).

    employeeOrgData.costCenter is often empty: in the demo tenant it was null for every user
    checked (December 2026). In that case load config/cost-centers.json with
    scripts/50-load-reference-data.py instead (SYNC_USER_DIRECTORY = false, the default).
    """
    org = user.get("employeeOrgData") or {}
    return {
        "TimeGenerated": now.isoformat(),
        "UserId": _text(user.get("id")),
        "UserUpn": _text(user.get("userPrincipalName")),
        "Department": _text(user.get("department")),
        "CostCenter": _text(org.get("costCenter") if isinstance(org, dict) else ""),
        "Source": "graph",
    }
