"""MCP tool definition for the mock Snowflake server (BUILD-SPEC 7.3, M11).

The hosted agent passes the tool on each responses.create call, with per-request headers built
from the Activity, so the mock's chargeback.tool.call span can carry the user. The headers are
attribution hints, never authentication. No package imports, so this is unit-testable.
"""

from __future__ import annotations

from typing import Any

SERVER_LABEL = "snowflake_mock"
ALLOWED_TOOLS = ["cortex_analyst_query", "sql_execute", "list_tables"]
INSTRUCTIONS = (
    "You have a snowflake_mock tool with SYNTHETIC workforce-operations data (regions, daily "
    "contact volume, staffing plan). Use it for data questions, prefer cortex_analyst_query, and "
    "always say the data is synthetic."
)


def mcp_url(value: str | None) -> str:
    """The mock's URL, or "" when the tool is off (unset, empty or "none")."""
    value = (value or "").strip()
    return "" if value.lower() in ("", "none") else value


def mock_tool(
    url: str, agent_name: str, aad_oid: str, platform_user: str, conversation_id: str
) -> dict[str, Any]:
    headers = {"x-chargeback-agent": agent_name or "demo-hosted-agent"}
    user = aad_oid or platform_user
    if user:
        headers["x-chargeback-user-oid"] = user
    if conversation_id:
        headers["x-chargeback-conversation-id"] = conversation_id
    return {
        "type": "mcp",
        "server_label": SERVER_LABEL,
        "server_url": url,
        "require_approval": "never",
        "allowed_tools": ALLOWED_TOOLS,
        "headers": headers,
    }
