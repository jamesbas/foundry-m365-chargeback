"""Create or update the prompt agent (BUILD-SPEC 7.1).

Run from inside the VNet (jump box, VPN or ExpressRoute):
    python scripts/10-create-prompt-agent.py

Reads agents/prompt-agent/agent.config.json and instructions.md, and the project endpoint and
model deployment from `azd env get-values`. Creates a new agent version only when the model,
instructions or description changed, then prints the agent name and version. It leaves the
endpoint's default AzureRbac scheme in place; scripts/30-publish-agent.py adds Activity and
Bot Service settings later.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib.azd_env import get_azd_env, require
from lib.foundry import FoundryClient, default_credential, ensure_project_reachable

REPO_ROOT = Path(__file__).resolve().parent.parent
AGENT_DIR = REPO_ROOT / "agents" / "prompt-agent"
MOCK_SERVER_LABEL = "snowflake_mock"
MOCK_ALLOWED_TOOLS = ["cortex_analyst_query", "sql_execute", "list_tables"]
MOCK_INSTRUCTIONS = (
    "You have a snowflake_mock tool with SYNTHETIC workforce-operations data (regions, daily "
    "contact volume, staffing plan). Use it for data questions, prefer cortex_analyst_query, and "
    "always say the data is synthetic."
)


def mock_tool_spec(url: str, agent_name: str) -> dict[str, Any]:
    """The MCP tool for the mock (BUILD-SPEC 7.3). A prompt agent can only send static
    headers, so the mock never learns the user on prompt-agent calls."""
    # VERIFY (mockToolsAuthMode = entra): add project_connection_id for an Entra MCP connection.
    return {
        "server_label": MOCK_SERVER_LABEL,
        "server_url": url,
        "require_approval": "never",
        "allowed_tools": MOCK_ALLOWED_TOOLS,
        "headers": {"x-chargeback-agent": agent_name},
    }


def mock_url(env: dict[str, str]) -> str:
    value = (env.get("MOCK_MCP_URL") or "").strip()
    return "" if value.lower() in ("", "none") else value


def tool_specs(definition: Any) -> list[dict[str, Any]]:
    """The MCP tool fields this script manages, from an existing agent definition."""
    keys = (
        "server_label",
        "server_url",
        "require_approval",
        "allowed_tools",
        "headers",
    )
    specs = []
    for tool in getattr(definition, "tools", None) or []:
        data = tool.as_dict() if hasattr(tool, "as_dict") else dict(tool)
        if data.get("type") == "mcp":
            specs.append({k: data.get(k) for k in keys})
    return specs


def load_agent_files(agent_dir: Path = AGENT_DIR) -> tuple[dict[str, Any], str]:
    config: dict[str, Any] = json.loads(
        (agent_dir / "agent.config.json").read_text(encoding="utf-8")
    )
    instructions = (agent_dir / "instructions.md").read_text(encoding="utf-8").strip()
    return config, instructions


def needs_new_version(
    latest: Any | None,
    model: str,
    instructions: str,
    description: str,
    tools: list[dict[str, Any]] | None = None,
) -> bool:
    """True when there's no version yet or the latest one differs."""
    if latest is None:
        return True
    definition = getattr(latest, "definition", None)
    return (
        getattr(definition, "kind", None) != "prompt"
        or getattr(definition, "model", None) != model
        or (getattr(definition, "instructions", None) or "").strip() != instructions
        or (getattr(latest, "description", None) or "") != description
        or tool_specs(definition) != (tools or [])
    )


def main(argv: list[str] | None = None, credential: Any | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Create or update the demo prompt agent."
    )
    parser.add_argument(
        "--environment", help="azd environment name (default: the selected one)."
    )
    args = parser.parse_args(argv)

    from azure.ai.projects import AIProjectClient
    from azure.ai.projects.models import MCPTool, PromptAgentDefinition
    from azure.core.exceptions import ResourceNotFoundError

    all_env = get_azd_env(args.environment)
    env = require(
        all_env, ["FOUNDRY_PROJECT_ENDPOINT", "FOUNDRY_MODEL_DEPLOYMENT_NAME"]
    )
    config, instructions = load_agent_files()
    name = config["name"]
    model = config.get("model") or env["FOUNDRY_MODEL_DEPLOYMENT_NAME"]
    description = config.get("description", "")
    url = mock_url(all_env)
    tools = [mock_tool_spec(url, name)] if url else []
    if tools:
        instructions = f"{instructions}\n\n{MOCK_INSTRUCTIONS}"

    credential = credential or default_credential()
    ensure_project_reachable(FoundryClient(env["FOUNDRY_PROJECT_ENDPOINT"], credential))

    with AIProjectClient(
        endpoint=env["FOUNDRY_PROJECT_ENDPOINT"], credential=credential
    ) as project:
        try:
            latest = project.agents.get(name).versions.latest
        except ResourceNotFoundError:
            latest = None

        if not needs_new_version(latest, model, instructions, description, tools):
            print(
                f"No change: {name} version {latest.version} already uses model {model}, the current instructions and {len(tools)} MCP tool(s)."
            )
            return 0

        agent = project.agents.create_version(
            agent_name=name,
            definition=PromptAgentDefinition(
                model=model,
                instructions=instructions,
                tools=[MCPTool(**t) for t in tools] or None,
            ),
            description=description,
        )
        action = "Created" if latest is None else "Updated"
        print(
            f"{action}: {agent.name} version {agent.version} (model {model}, {len(tools)} MCP tool(s))."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
