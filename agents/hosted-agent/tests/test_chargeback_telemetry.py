"""Tests for the chargeback.turn span attributes (BUILD-SPEC 7.2)."""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
from types import SimpleNamespace

from chargeback_telemetry import (
    SPAN_NAME,
    aad_object_id,
    platform_user_id,
    record_turn,
    turn_attributes,
)


def _activity(
    aad: str | None = "oid-1", conversation: str | None = "conv-1"
) -> SimpleNamespace:
    return SimpleNamespace(
        from_property=SimpleNamespace(aad_object_id=aad) if aad is not None else None,
        channel_id="msteams",
        conversation=SimpleNamespace(id=conversation)
        if conversation is not None
        else None,
    )


def _response(cached: int | None = 5) -> SimpleNamespace:
    details = SimpleNamespace(cached_tokens=cached) if cached is not None else None
    return SimpleNamespace(
        id="resp_1",
        model="gpt-4.1",
        usage=SimpleNamespace(
            input_tokens=100, output_tokens=20, input_tokens_details=details
        ),
    )


class _FakeTracer:
    def __init__(self) -> None:
        self.spans: list[tuple[str, dict]] = []

    @contextmanager
    def start_as_current_span(self, name: str):
        attrs: dict = {}
        yield SimpleNamespace(set_attributes=attrs.update)
        self.spans.append((name, attrs))


def test_attributes_carry_user_ids_and_token_counts() -> None:
    attrs = turn_attributes(
        _activity(),
        _response(),
        aad_oid="oid-1",
        platform_user="pu-1",
        agent_name="demo-hosted-agent",
        agent_version="3",
    )
    assert attrs == {
        "chargeback.user.aad_object_id": "oid-1",
        "chargeback.user.platform_id": "pu-1",
        "chargeback.channel.id": "msteams",
        "chargeback.channel.conversation_id": "conv-1",
        "gen_ai.agent.name": "demo-hosted-agent",
        "chargeback.agent.version": "3",
        "gen_ai.response.id": "resp_1",
        "gen_ai.response.model": "gpt-4.1",
        "gen_ai.usage.input_tokens": 100,
        "gen_ai.usage.output_tokens": 20,
        "chargeback.usage.cached_input_tokens": 5,
    }


def test_missing_ids_conversation_and_cache_details_become_empty_or_zero() -> None:
    act = _activity(aad=None, conversation=None)
    assert aad_object_id(act) == ""
    assert platform_user_id(SimpleNamespace(user_id=None)) == ""
    attrs = turn_attributes(
        act,
        _response(cached=None),
        aad_oid="",
        platform_user="",
        agent_name="",
        agent_version="",
    )
    assert attrs["chargeback.channel.conversation_id"] == ""
    assert attrs["chargeback.usage.cached_input_tokens"] == 0
    assert all(value is not None for value in attrs.values())


def test_record_turn_emits_one_span_per_model_call() -> None:
    tracer = _FakeTracer()

    async def call_model() -> SimpleNamespace:
        return _response()

    async def run() -> None:
        for _ in range(2):
            await record_turn(
                tracer,
                _activity(),
                call_model,
                aad_oid="oid-1",
                platform_user="pu-1",
                agent_name="a",
                agent_version="1",
            )

    asyncio.run(run())
    assert [name for name, _ in tracer.spans] == [SPAN_NAME, SPAN_NAME]
    assert {
        attrs["chargeback.channel.conversation_id"] for _, attrs in tracer.spans
    } == {"conv-1"}
