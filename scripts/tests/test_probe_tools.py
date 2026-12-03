"""Tests for scripts/75-probe-tools.py (BUILD-SPEC 12.3, 12.4: T8, T9, R3). Pure functions only."""

from __future__ import annotations

import importlib.util
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "probe_tools", SCRIPTS / "75-probe-tools.py"
)
tools = importlib.util.module_from_spec(_spec)
sys.modules["probe_tools"] = tools
_spec.loader.exec_module(tools)
probe = tools.probe

T0 = datetime(2026, 12, 3, 16, 15, tzinfo=UTC)
PEOPLE = {
    "tester1": {"objectId": "oid-1", "upn": ""},
    "tester2": {"objectId": "oid-2", "upn": ""},
}
PLAN = [
    probe.PlanRow(T0, "tester1", "demo-prompt-agent", "Teams", False, True),
    probe.PlanRow(
        T0 + timedelta(minutes=5),
        "tester2",
        "demo-hosted-agent",
        "Copilot",
        False,
        True,
    ),
]


def _call(
    minute: int, agent: str, status: str = "ok", hint: str = "", source: str = "none"
) -> dict:
    return {
        "TimeGenerated": T0 + timedelta(minutes=minute, seconds=20),
        "AgentName": agent,
        "Tool": "cortex_analyst_query",
        "Status": status,
        "UserHint": hint,
        "UserSource": source,
    }


def test_t8_passes_when_every_tool_slot_reaches_the_mock_and_counts_retries() -> None:
    calls = [
        _call(0, "demo-prompt-agent", "error"),
        _call(0, "demo-prompt-agent"),
        _call(5, "demo-hosted-agent", hint="oid-2", source="header"),
    ]
    finding = tools.evaluate_t8(calls, PLAN)
    assert finding.result == probe.PASS and "1 likely retry" in finding.summary
    assert tools.evaluate_t8(calls[:2], PLAN).result == probe.FAIL
    assert tools.evaluate_t8([], PLAN).result == probe.INCONCLUSIVE


def test_t9_header_users_match_ground_truth_only_for_the_hosted_agent() -> None:
    calls = [
        _call(0, "demo-prompt-agent"),
        _call(5, "demo-hosted-agent", hint="oid-2", source="header"),
    ]
    finding = tools.evaluate_t9(calls, PLAN, PEOPLE)
    assert (
        finding.result == probe.PASS
        and "matching the slot's tester: 1" in finding.summary
    )
    wrong = [_call(5, "demo-hosted-agent", hint="oid-1", source="header")]
    assert tools.evaluate_t9(wrong, PLAN, PEOPLE).result == probe.FAIL


def test_r3_reconciles_with_apim_when_the_gateway_exists() -> None:
    assert tools.evaluate_r3(3, 0, None).result == probe.PASS
    assert tools.evaluate_r3(3, 0, {"matched": 3, "traced": 4}).result == probe.PASS
    # A mock call with no matching APIM request bypassed the gateway.
    assert tools.evaluate_r3(3, 0, {"matched": 2, "traced": 3}).result == probe.FAIL
    # APIM didn't log a trace record for every call.
    assert tools.evaluate_r3(3, 0, {"matched": 3, "traced": 2}).result == probe.FAIL
    assert (
        tools.evaluate_r3(0, 0, {"matched": 0, "traced": 0}).result
        == probe.INCONCLUSIVE
    )


def test_report_section_is_replaced_not_duplicated() -> None:
    first = tools.render([probe.Finding("T8", probe.PASS, "a")], "")
    merged = tools.merge_report("# Report\n", first)
    second = tools.render([probe.Finding("T8", probe.FAIL, "b")], "")
    merged = tools.merge_report(merged, second)
    assert merged.count(tools.START_MARKER) == 1 and "**Result: FAIL.** b" in merged
