"""Collector settings from Function app settings (BUILD-SPEC 6.5)."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

# v1.0 serves POST /security/auditLog/queries ("Create auditLogQuery", Microsoft Graph v1.0 reference).
DEFAULT_GRAPH_BASE = "https://graph.microsoft.com/v1.0"
DEFAULT_OPERATIONS = "CopilotInteraction,ConnectedAIAppInteraction"
AUDIT_STREAM = "Custom-CopilotAudit_CL"
DIRECTORY_STREAM = "Custom-UserDirectory_CL"


def _bool(value: str | None) -> bool:
    return (value or "").strip().lower() in ("1", "true", "yes")


@dataclass(frozen=True)
class Settings:
    graph_base: str
    operations: tuple[str, ...]
    lookback_hours: int
    overlap_hours: int
    dcr_endpoint: str
    dcr_immutable_id: str
    state_blob_service_uri: str
    state_container: str
    sync_user_directory: bool
    test_user_group_id: str

    @property
    def query_interval_hours(self) -> int:
        """Hours between new audit queries: windows of LOOKBACK_HOURS overlap by OVERLAP_HOURS."""
        return max(1, self.lookback_hours - self.overlap_hours)

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> Settings:
        missing = [
            name
            for name in ("DCR_ENDPOINT", "DCR_IMMUTABLE_ID", "STATE_BLOB_SERVICE_URI")
            if not env.get(name)
        ]
        if missing:
            raise RuntimeError(f"Missing app settings: {', '.join(missing)}.")
        operations = tuple(
            op.strip()
            for op in env.get("AUDIT_OPERATIONS", DEFAULT_OPERATIONS).split(",")
            if op.strip()
        )
        return cls(
            graph_base=env.get("GRAPH_BASE", DEFAULT_GRAPH_BASE).rstrip("/"),
            operations=operations,
            lookback_hours=int(env.get("LOOKBACK_HOURS", "6")),
            overlap_hours=int(env.get("OVERLAP_HOURS", "3")),
            dcr_endpoint=env["DCR_ENDPOINT"],
            dcr_immutable_id=env["DCR_IMMUTABLE_ID"],
            state_blob_service_uri=env["STATE_BLOB_SERVICE_URI"],
            state_container=env.get("STATE_CONTAINER", "audit-queries"),
            sync_user_directory=_bool(env.get("SYNC_USER_DIRECTORY")),
            test_user_group_id=env.get("TEST_USER_GROUP_ID", ""),
        )
