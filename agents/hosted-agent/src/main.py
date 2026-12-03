"""Hosted agent entry point: native Activity protocol with Fix 2 telemetry (BUILD-SPEC 7.2).

Adapted from the foundry-samples Python Activity echo sample (see SOURCE.md): the echo is
replaced by one model call per message, wrapped in the chargeback.turn span.

Never logs message text unless LOG_MESSAGE_CONTENT=true, and never logs tokens or headers.
"""

import asyncio
import contextvars
import logging
import os

from azure.ai.agentserver.activity import ActivityAgentServerHost
from azure.ai.agentserver.core import get_request_context
from azure.ai.projects import AIProjectClient
from azure.identity import DefaultAzureCredential
from chargeback_telemetry import aad_object_id, platform_user_id, record_turn
from mock_tool import INSTRUCTIONS as TOOL_INSTRUCTIONS
from mock_tool import mcp_url, mock_tool
from opentelemetry import trace

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s | %(message)s"
)
logger = logging.getLogger("demo-hosted-agent")

# MODEL_DEPLOYMENT_NAME comes from agent.yaml. FOUNDRY_PROJECT_ENDPOINT, FOUNDRY_AGENT_NAME and
# FOUNDRY_AGENT_VERSION are injected by the platform (hosted agent runtime contract).
MODEL = os.environ["MODEL_DEPLOYMENT_NAME"]
AGENT_NAME = os.environ.get("FOUNDRY_AGENT_NAME", "")
AGENT_VERSION = os.environ.get("FOUNDRY_AGENT_VERSION", "")
LOG_MESSAGE_CONTENT = (
    os.environ.get("LOG_MESSAGE_CONTENT", "false").strip().lower() == "true"
)
# M11 (optional): the mock Snowflake MCP server, or "" when the tool is off.
MOCK_MCP_URL = mcp_url(os.environ.get("MOCK_MCP_URL"))

tracer = trace.get_tracer("chargeback")
responses = (
    AIProjectClient(
        endpoint=os.environ["FOUNDRY_PROJECT_ENDPOINT"],
        credential=DefaultAzureCredential(),
    )
    .get_openai_client()
    .responses
)

host = ActivityAgentServerHost()
app = host.agent_app


@app.activity("message")
async def on_message(context, state):
    """Answer the message with one model call and record the chargeback.turn span."""
    act = context.activity
    text = (act.text or "").strip()
    if not text:
        return
    if LOG_MESSAGE_CONTENT:
        logger.info("Message text: %s", text)

    request_context = get_request_context()
    # The runtime contract requires forwarding x-agent-foundry-call-id on calls to Foundry.
    outbound_headers = request_context.platform_headers()
    loop = asyncio.get_running_loop()
    aad_oid = aad_object_id(act)
    platform_user = platform_user_id(request_context)
    extra: dict = {}
    if MOCK_MCP_URL:
        conversation = getattr(act, "conversation", None)
        extra = {
            "tools": [
                mock_tool(
                    MOCK_MCP_URL,
                    AGENT_NAME,
                    aad_oid,
                    platform_user,
                    getattr(conversation, "id", "") or "",
                )
            ],
            "instructions": TOOL_INSTRUCTIONS,
        }

    async def call_model():
        # Copy the context so the request context and the current span reach the worker thread.
        ctx = contextvars.copy_context()
        return await loop.run_in_executor(
            None,
            ctx.run,
            lambda: responses.create(
                model=MODEL,
                input=text,
                store=False,
                extra_headers=outbound_headers,
                **extra,
            ),
        )

    resp = await record_turn(
        tracer,
        act,
        call_model,
        aad_oid=aad_oid,
        platform_user=platform_user,
        agent_name=AGENT_NAME,
        agent_version=AGENT_VERSION,
    )
    # Guard outbound delivery so a transient failure doesn't make the Bot Connector retry (sample).
    try:
        await context.send_activity(resp.output_text)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not send the reply (%s).", type(exc).__name__)


@app.activity("conversationUpdate")
async def on_members_added(context, state):
    """Welcome new members."""
    for member in context.activity.members_added or []:
        if member.id != context.activity.recipient.id:
            try:
                await context.send_activity("Hi! Ask me a question about your data.")
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Could not send the welcome message (%s).", type(exc).__name__
                )


@app.error
async def on_error(context, error):
    """Return a generic error to the channel; log only the exception type."""
    logger.error("Handler error (%s).", type(error).__name__)
    await context.send_activity("Sorry, something went wrong. Please try again.")


if __name__ == "__main__":
    host.run()
