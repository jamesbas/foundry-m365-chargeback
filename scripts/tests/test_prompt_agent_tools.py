"""Tests for the prompt agent's MCP tool wiring in script 10 (BUILD-SPEC 7.3)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace

SCRIPTS = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "create_prompt_agent", SCRIPTS / "10-create-prompt-agent.py"
)
agent10 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(agent10)


def test_mock_url_is_optional() -> None:
    assert (
        agent10.mock_url({}) == "" and agent10.mock_url({"MOCK_MCP_URL": "none"}) == ""
    )
    assert agent10.mock_url({"MOCK_MCP_URL": "https://m/mcp"}) == "https://m/mcp"


def test_tool_spec_round_trips_through_the_sdk_model() -> None:
    from azure.ai.projects.models import MCPTool, PromptAgentDefinition

    spec = agent10.mock_tool_spec("https://m/mcp", "demo-prompt-agent")
    assert spec["headers"] == {"x-chargeback-agent": "demo-prompt-agent"}
    definition = PromptAgentDefinition(
        model="gpt-4.1", instructions="x", tools=[MCPTool(**spec)]
    )
    assert agent10.tool_specs(definition) == [spec]


def test_tool_changes_need_a_new_version() -> None:
    from azure.ai.projects.models import MCPTool, PromptAgentDefinition

    spec = agent10.mock_tool_spec("https://m/mcp", "demo-prompt-agent")
    latest = SimpleNamespace(
        definition=PromptAgentDefinition(
            model="gpt-4.1", instructions="x", tools=[MCPTool(**spec)]
        ),
        description="d",
    )
    assert not agent10.needs_new_version(latest, "gpt-4.1", "x", "d", [spec])
    assert agent10.needs_new_version(latest, "gpt-4.1", "x", "d", [])
    moved = {**spec, "server_url": "https://apim/snowflake-mcp/mcp"}
    assert agent10.needs_new_version(latest, "gpt-4.1", "x", "d", [moved])
