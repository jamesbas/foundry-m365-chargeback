"""Fix 2 telemetry: the chargeback.turn span (BUILD-SPEC 7.2).

One span per model call, carrying the caller's IDs next to the token counts. The IDs are for
attribution only, never for authorization: Foundry has already authorized the caller before the
activity arrives. Never put message text, tokens or headers on the span.

No package imports here, so the attribute logic can be unit-tested without the agent's
dependencies; main.py passes in the tracer and the model call.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

SPAN_NAME = "chargeback.turn"


def aad_object_id(activity: Any) -> str:
    """Entra object ID of the sender (Activity `from.aadObjectId`), or "" if absent (test T4)."""
    sender = getattr(activity, "from_property", None)
    return getattr(sender, "aad_object_id", None) or ""


def platform_user_id(request_context: Any) -> str:
    """Opaque `x-agent-user-id` from the request context (container protocol 2.0.0), or ""."""
    return getattr(request_context, "user_id", None) or ""


def turn_attributes(
    activity: Any,
    response: Any,
    *,
    aad_oid: str,
    platform_user: str,
    agent_name: str,
    agent_version: str,
) -> dict[str, str | int]:
    """Span attributes for one model call, exactly as BUILD-SPEC 7.2 defines them."""
    conversation = getattr(activity, "conversation", None)
    usage = response.usage
    details = getattr(usage, "input_tokens_details", None)
    return {
        "chargeback.user.aad_object_id": aad_oid or "",
        "chargeback.user.platform_id": platform_user or "",
        "chargeback.channel.id": getattr(activity, "channel_id", None) or "",
        "chargeback.channel.conversation_id": (
            getattr(conversation, "id", None) if conversation else ""
        )
        or "",
        "gen_ai.agent.name": agent_name,
        "chargeback.agent.version": agent_version,
        "gen_ai.response.id": response.id,
        "gen_ai.response.model": response.model,
        "gen_ai.usage.input_tokens": usage.input_tokens,
        "gen_ai.usage.output_tokens": usage.output_tokens,
        "chargeback.usage.cached_input_tokens": getattr(details, "cached_tokens", 0)
        or 0,
    }


async def record_turn(
    tracer: Any,
    activity: Any,
    call_model: Callable[[], Awaitable[Any]],
    *,
    aad_oid: str,
    platform_user: str,
    agent_name: str,
    agent_version: str,
) -> Any:
    """Run one model call inside a chargeback.turn span and return the model response."""
    with tracer.start_as_current_span(SPAN_NAME) as span:
        response = await call_model()
        span.set_attributes(
            turn_attributes(
                activity,
                response,
                aad_oid=aad_oid,
                platform_user=platform_user,
                agent_name=agent_name,
                agent_version=agent_version,
            )
        )
    return response
