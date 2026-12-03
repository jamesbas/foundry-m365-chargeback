"""Tests for the mock Snowflake MCP server (BUILD-SPEC 6.9): guard, row cap, intents, spans,
auth middleware and an MCP round trip through the SDK's in-memory client."""

from __future__ import annotations

import asyncio
import json

import pytest
import server
from starlette.testclient import TestClient
from telemetry import span_attributes
from warehouse import INTENTS, QueryRejected, Warehouse, check_select, match_intent


@pytest.fixture(scope="module")
def wh() -> Warehouse:
    return Warehouse()


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO regions VALUES ('R9', 'x', 'y')",
        "SELECT 1; DROP TABLE regions",
        "ATTACH DATABASE 'x.db' AS x",
        "PRAGMA table_info(regions)",
        "select * from regions; select 1",
        "UPDATE regions SET region_name = 'x'",
        "",
    ],
)
def test_guard_rejects_anything_but_one_select(statement: str) -> None:
    with pytest.raises(QueryRejected):
        check_select(statement)


def test_authorizer_blocks_writes_even_past_the_text_check(wh: Warehouse) -> None:
    with pytest.raises(QueryRejected):
        wh.select(
            "WITH x AS (SELECT 1) SELECT * FROM x WHERE 1 = (SELECT load_extension('x'))"
        )


def test_select_returns_rows_and_caps_them(wh: Warehouse) -> None:
    rows, truncated = wh.select("SELECT * FROM contact_volume;")
    assert len(rows) == 100 and truncated
    rows, truncated = wh.select("SELECT region_id FROM regions ORDER BY region_id")
    assert [r["region_id"] for r in rows] == [
        "R1",
        "R2",
        "R3",
        "R4",
        "R5",
    ] and not truncated


def test_intents_match_by_keyword_and_run(wh: Warehouse) -> None:
    assert (
        match_intent("What was the ABANDONMENT rate last week?").name
        == "abandonment_rate"
    )
    assert (
        match_intent("Which region had the most contacts last month?").name
        == "contacts_by_region"
    )
    assert match_intent("tell me a joke") is None
    for intent in INTENTS:
        rows, _ = wh.select(intent.sql, max_rows=50)
        assert rows, intent.name


def test_tables_are_listed(wh: Warehouse) -> None:
    tables = wh.tables()
    assert set(tables) == {"regions", "contact_volume", "staffing_plan"}
    assert "contacts_offered" in tables["contact_volume"]


def test_span_attributes_map_headers_case_insensitively() -> None:
    attrs = span_attributes(
        "sql_execute",
        "ok",
        3,
        {
            "X-Chargeback-Agent": "demo-hosted-agent",
            "x-chargeback-user-oid": "oid-1",
            "Mcp-Session-Id": "s1",
            "X-Chargeback-APIM-Request-Id": "r-1",
            "x-other": "z",
        },
    )
    assert attrs == {
        "mcp.tool.name": "sql_execute",
        "chargeback.tool.status": "ok",
        "chargeback.tool.rows": 3,
        "chargeback.agent.name": "demo-hosted-agent",
        "chargeback.user.aad_object_id": "oid-1",
        "mcp.session.id": "s1",
        "chargeback.apim.request_id": "r-1",
    }
    assert span_attributes("list_tables", "ok", 3, None) == {
        "mcp.tool.name": "list_tables",
        "chargeback.tool.status": "ok",
        "chargeback.tool.rows": 3,
    }


def test_exporter_keeps_every_tool_call_span(monkeypatch: pytest.MonkeyPatch) -> None:
    """The distro's default rate-limited sampler dropped tool-call spans in M12."""
    import azure.monitor.opentelemetry as distro
    import telemetry

    seen: dict = {}
    monkeypatch.setenv(
        "APPLICATIONINSIGHTS_CONNECTION_STRING",
        "InstrumentationKey=00000000-0000-0000-0000-000000000000",
    )
    monkeypatch.setattr(distro, "configure_azure_monitor", lambda **kw: seen.update(kw))
    assert telemetry.configure() is True
    assert seen["sampling_ratio"] == 1.0


def test_mcp_round_trip_initialize_list_and_call() -> None:
    from mcp.client import Client

    async def run() -> tuple[set[str], dict, dict]:
        async with Client(server.mcp) as client:
            tools = {t.name for t in (await client.list_tools()).tools}
            analyst = await client.call_tool(
                "cortex_analyst_query", {"question": "abandonment rate by region"}
            )
            rejected = await client.call_tool(
                "sql_execute", {"statement": "DELETE FROM regions"}
            )
            return tools, _payload(analyst), _payload(rejected)

    tools, analyst, rejected = asyncio.run(run())
    assert tools == {"cortex_analyst_query", "sql_execute", "list_tables"}
    assert analyst["intent"] == "abandonment_rate" and len(analyst["rows"]) == 5
    assert "synthetic" in analyst["note"]
    assert "error" in rejected


def _payload(result: object) -> dict:
    structured = getattr(result, "structured_content", None) or getattr(
        result, "structuredContent", None
    )
    if structured:
        return structured.get("result", structured)
    return json.loads(result.content[0].text)


def test_http_app_serves_healthz_and_requires_a_token_in_entra_mode() -> None:
    app = server.EntraAuthMiddleware(
        server.mcp.streamable_http_app(host="0.0.0.0"), "entra", "tid", "aud"
    )
    with TestClient(app) as client:
        assert client.get("/healthz").text == "ok"
        assert client.post("/mcp", json={}).status_code == 401
        bad = client.post(
            "/mcp", json={}, headers={"Authorization": "Bearer not-a-jwt"}
        )
        assert bad.status_code == 401
