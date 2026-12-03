"""Mock Snowflake MCP server: Streamable HTTP, synthetic data only (BUILD-SPEC 6.9).

Stands in for a Snowflake-managed MCP server so the demo can show tool calls leaving through
the VNet and what tool telemetry (C6) can and can't see. Built on the MCP Python SDK 2.x
(MCPServer; FastMCP was renamed in 2.0). Stateful Streamable HTTP sessions (mcp-session-id) at
/mcp on port 8080, plus GET /healthz for probes.

Environment:
- MOCK_AUTH_MODE: none (default; network isolation only) or entra (validate a Microsoft Entra
  bearer token: signature, issuer for MOCK_AUTH_TENANT_ID, audience MOCK_AUTH_AUDIENCE).
- MOCK_LATENCY_MS: optional delay per tool call, to imitate warehouse latency.
- LOG_TOOL_ARGS: record SQL text in spans only when "true" (default false).
- APPLICATIONINSIGHTS_CONNECTION_STRING, AZURE_CLIENT_ID: C6 export with the managed identity.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any

from mcp.server.mcpserver import Context, MCPServer
from opentelemetry import trace
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send
from telemetry import (
    CALLER_APPID_HEADER,
    CALLER_OID_HEADER,
    SPAN_NAME,
    configure,
    log_tool_args,
    span_attributes,
)
from warehouse import (
    ANALYST_ROWS,
    INTENTS,
    SYNTHETIC_NOTE,
    QueryRejected,
    Warehouse,
    match_intent,
)

logger = logging.getLogger("mock-snowflake-mcp")
tracer = trace.get_tracer("mock-snowflake-mcp")
warehouse = Warehouse()

mcp = MCPServer(
    name="mock-snowflake-mcp",
    instructions=(
        "Mock of a Snowflake-managed MCP server for a demo. Every answer comes from SYNTHETIC "
        "workforce-operations data (regions, daily contact volume, staffing plan). Tell the user "
        "the data is synthetic."
    ),
)


async def _latency() -> None:
    delay = int(os.environ.get("MOCK_LATENCY_MS", "0") or 0)
    if delay > 0:
        await asyncio.sleep(delay / 1000)


def _record(
    ctx: Context | None, tool: str, status: str, rows: int, sql: str = ""
) -> None:
    headers = None
    if ctx is not None:
        try:
            headers = ctx.headers
        except ValueError:
            headers = None
    with tracer.start_as_current_span(SPAN_NAME) as span:
        span.set_attributes(span_attributes(tool, status, rows, headers))
        if sql and log_tool_args():
            span.set_attribute("chargeback.tool.sql", sql[:2000])


@mcp.tool(
    description=(
        "Answer a business question about SYNTHETIC workforce-operations data (contact volume, "
        "abandonment, staffing, handle time) like Snowflake Cortex Analyst. Returns the SQL it "
        "ran and up to 50 rows. The data is synthetic."
    )
)
async def cortex_analyst_query(question: str, ctx: Context) -> dict[str, Any]:
    await _latency()
    intent = match_intent(question)
    if intent is None:
        _record(ctx, "cortex_analyst_query", "ok", 0)
        return {
            "note": SYNTHETIC_NOTE,
            "message": "No matching question. Try one of the examples.",
            "examples": [i.question for i in INTENTS],
        }
    rows, _ = warehouse.select(intent.sql, max_rows=ANALYST_ROWS)
    _record(ctx, "cortex_analyst_query", "ok", len(rows), intent.sql)
    return {
        "intent": intent.name,
        "sql": intent.sql,
        "rows": rows,
        "note": SYNTHETIC_NOTE,
    }


@mcp.tool(
    description=(
        "Run one read-only SELECT statement against the SYNTHETIC tables (at most 100 rows, "
        "5-second timeout). Use list_tables first. The data is synthetic."
    )
)
async def sql_execute(statement: str, ctx: Context) -> dict[str, Any]:
    await _latency()
    try:
        rows, truncated = warehouse.select(statement)
    except QueryRejected as exc:
        _record(ctx, "sql_execute", "rejected", 0, statement)
        return {"error": str(exc), "note": SYNTHETIC_NOTE}
    except Exception as exc:  # noqa: BLE001
        _record(ctx, "sql_execute", "error", 0, statement)
        return {
            "error": f"Query failed ({type(exc).__name__}).",
            "note": SYNTHETIC_NOTE,
        }
    _record(ctx, "sql_execute", "ok", len(rows), statement)
    return {"rows": rows, "truncated": truncated, "note": SYNTHETIC_NOTE}


@mcp.tool(description="List the SYNTHETIC tables and their columns.")
async def list_tables(ctx: Context) -> dict[str, Any]:
    tables = warehouse.tables()
    _record(ctx, "list_tables", "ok", len(tables))
    return {"tables": tables, "note": SYNTHETIC_NOTE}


@mcp.custom_route("/healthz", methods=["GET"])
async def healthz(_: Request) -> PlainTextResponse:
    return PlainTextResponse("ok")


class EntraAuthMiddleware:
    """In entra mode, require a valid Microsoft Entra bearer token on /mcp.

    Client-sent copies of the internal caller headers are always removed. With a valid token,
    the caller's oid and appid are added as those headers so tools can record them.
    """

    def __init__(
        self, app: ASGIApp, mode: str, tenant_id: str = "", audience: str = ""
    ) -> None:
        self.app = app
        self.mode = mode
        self.tenant_id = tenant_id
        self.audience = audience
        self._jwks: Any = None

    def _claims(self, token: str) -> dict[str, Any]:
        import jwt

        if self._jwks is None:
            self._jwks = jwt.PyJWKClient(
                f"https://login.microsoftonline.com/{self.tenant_id}/discovery/v2.0/keys"
            )
        key = self._jwks.get_signing_key_from_jwt(token).key
        return jwt.decode(
            token,
            key,
            algorithms=["RS256"],
            audience=self.audience,
            issuer=[
                f"https://login.microsoftonline.com/{self.tenant_id}/v2.0",
                f"https://sts.windows.net/{self.tenant_id}/",
            ],
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        internal = (CALLER_OID_HEADER.encode(), CALLER_APPID_HEADER.encode())
        headers = [
            (k, v) for k, v in scope.get("headers", []) if k.lower() not in internal
        ]
        if self.mode == "entra" and scope.get("path", "").startswith("/mcp"):
            auth = dict(headers).get(b"authorization", b"").decode()
            try:
                if not auth.lower().startswith("bearer "):
                    raise ValueError("missing bearer token")
                claims = self._claims(auth[7:])
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Rejected a request without a valid token (%s).", type(exc).__name__
                )
                response = JSONResponse({"error": "unauthorized"}, status_code=401)
                await response(scope, receive, send)
                return
            headers.append((internal[0], str(claims.get("oid", "")).encode()))
            headers.append(
                (
                    internal[1],
                    str(claims.get("appid") or claims.get("azp") or "").encode(),
                )
            )
        await self.app({**scope, "headers": headers}, receive, send)


def create_app() -> ASGIApp:
    configure()
    app = mcp.streamable_http_app(host="0.0.0.0")
    return EntraAuthMiddleware(
        app,
        os.environ.get("MOCK_AUTH_MODE", "none").strip().lower(),
        os.environ.get("MOCK_AUTH_TENANT_ID", ""),
        os.environ.get("MOCK_AUTH_AUDIENCE", ""),
    )


if __name__ == "__main__":
    import uvicorn

    logging.basicConfig(level=logging.INFO)
    logger.info("Tables: %s", json.dumps(sorted(warehouse.tables())))
    uvicorn.run(create_app(), host="0.0.0.0", port=int(os.environ.get("PORT", "8080")))
