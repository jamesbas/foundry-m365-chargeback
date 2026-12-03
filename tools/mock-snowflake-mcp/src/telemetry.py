"""C6 telemetry for the mock: one chargeback.tool.call span per tool call (BUILD-SPEC 6.9).

Attribute names match kql/fn_ToolCalls.kql. Header values are hints set by agent code, never
authenticated identity. SQL text and results are only recorded when LOG_TOOL_ARGS=true.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from typing import Any

SPAN_NAME = "chargeback.tool.call"
# Set by the auth middleware from a validated token (entra mode); client copies are stripped.
CALLER_OID_HEADER = "x-chargeback-caller-oid"
CALLER_APPID_HEADER = "x-chargeback-caller-appid"
_HEADER_ATTRIBUTES = {
    "x-chargeback-agent": "chargeback.agent.name",
    "x-chargeback-user-oid": "chargeback.user.aad_object_id",
    "x-chargeback-conversation-id": "chargeback.conversation.id",
    "mcp-session-id": "mcp.session.id",
    # Set by the APIM tool gateway (M12): the join key to ApiManagementGatewayLogs.
    "x-chargeback-apim-request-id": "chargeback.apim.request_id",
    CALLER_OID_HEADER: "chargeback.caller.oid",
    CALLER_APPID_HEADER: "chargeback.caller.appid",
}


def log_tool_args() -> bool:
    return os.environ.get("LOG_TOOL_ARGS", "false").strip().lower() == "true"


def span_attributes(
    tool: str, status: str, rows: int, headers: Mapping[str, str] | None
) -> dict[str, Any]:
    """Attributes for one chargeback.tool.call span."""
    attrs: dict[str, Any] = {
        "mcp.tool.name": tool,
        "chargeback.tool.status": status,
        "chargeback.tool.rows": rows,
    }
    lowered = {k.lower(): v for k, v in (headers or {}).items()}
    for header, attribute in _HEADER_ATTRIBUTES.items():
        value = (lowered.get(header) or "").strip()
        if value:
            attrs[attribute] = value[:200]
    return attrs


def configure() -> bool:
    """Export spans to Application Insights with the app's managed identity, if configured.

    The template's Application Insights has local auth disabled, so the exporter must use an
    Entra credential; AZURE_CLIENT_ID selects the user-assigned identity.
    """
    if not os.environ.get("APPLICATIONINSIGHTS_CONNECTION_STRING"):
        return False
    from azure.identity import ManagedIdentityCredential
    from azure.monitor.opentelemetry import configure_azure_monitor

    # sampling_ratio=1.0: azure-monitor-opentelemetry 1.8 otherwise defaults to a rate-limited
    # sampler (5 traces per second, _utils/configurations.py), which dropped 2 of 10 tool-call
    # spans in M12 because each tool call arrives with a burst of MCP requests. C6 needs them all.
    configure_azure_monitor(
        credential=ManagedIdentityCredential(
            client_id=os.environ.get("AZURE_CLIENT_ID")
        ),
        logger_name="mock-snowflake-mcp",
        sampling_ratio=1.0,
    )
    logging.getLogger("azure.core.pipeline.policies.http_logging_policy").setLevel(
        logging.WARNING
    )
    return True
