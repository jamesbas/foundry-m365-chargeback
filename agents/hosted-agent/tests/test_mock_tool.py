"""Tests for the hosted agent's MCP tool definition (BUILD-SPEC 7.3)."""

from mock_tool import mcp_url, mock_tool


def test_tool_is_off_when_url_is_unset_or_none() -> None:
    assert mcp_url(None) == "" and mcp_url("none") == "" and mcp_url(" ") == ""
    assert mcp_url("https://m/mcp") == "https://m/mcp"


def test_headers_carry_agent_user_and_conversation() -> None:
    tool = mock_tool("https://m/mcp", "demo-hosted-agent", "oid-1", "p-1", "conv-1")
    assert tool["type"] == "mcp" and tool["require_approval"] == "never"
    assert tool["headers"] == {
        "x-chargeback-agent": "demo-hosted-agent",
        "x-chargeback-user-oid": "oid-1",
        "x-chargeback-conversation-id": "conv-1",
    }


def test_platform_id_is_the_fallback_user_and_empty_values_are_left_out() -> None:
    tool = mock_tool("https://m/mcp", "", "", "p-1", "")
    assert tool["headers"] == {
        "x-chargeback-agent": "demo-hosted-agent",
        "x-chargeback-user-oid": "p-1",
    }
