"""Tests for scripts 60 and 70 (BUILD-SPEC 12.2 step 12, 12.4). Pure functions only."""

from __future__ import annotations

import base64
import importlib.util
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent
T0 = datetime(2026, 12, 3, 15, 0, tzinfo=UTC)


def _load(name: str) -> ModuleType:
    module_name = name.replace("-", "_")
    spec = importlib.util.spec_from_file_location(module_name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    # Dataclasses look their module up in sys.modules.
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


control = _load("60-direct-control-calls")
probe = _load("70-probe-attribution")

PEOPLE = {
    "tester1": {"objectId": "oid-1", "upn": "t1@example.com"},
    "tester2": {"objectId": "oid-2", "upn": "t2@example.com"},
}


def _jwt(claims: dict) -> str:
    body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"h.{body}.s"


def _row(
    minutes: int, tester: str, agent: str = "demo-prompt-agent", burst: bool = False
):
    return probe.PlanRow(
        T0 + timedelta(minutes=minutes), tester, agent, "Teams", burst, False
    )


def test_activity_body_carries_tenant_and_operator_ids() -> None:
    body = control.activity_body("hi", "control-1", "oid-op", "op", "tid-1")
    assert body["channelId"] == "control" and body["serviceUrl"].startswith("https://")
    assert body["from"]["aadObjectId"] == "oid-op"
    assert body["conversation"] == {"id": "control-1", "tenantId": "tid-1"}
    assert body["channelData"] == {"tenant": {"id": "tid-1"}}
    assert control.token_claims(_jwt({"oid": "x", "tid": "y"})) == {
        "oid": "x",
        "tid": "y",
    }
    assert control.token_claims("not-a-jwt") == {}


class _Response:
    def __init__(self, payload: object) -> None:
        self._payload = payload

    def json(self) -> object:
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


def test_error_summary_keeps_only_the_service_error() -> None:
    error = {"error": {"code": "tool_user_error", "message": "A user error occurred."}}
    assert (
        control.error_summary(_Response(error))
        == "tool_user_error: A user error occurred."
    )
    assert control.error_summary(_Response(ValueError("not json"))) == ""
    assert len(control.error_summary(_Response({"error": "x" * 500}))) == 300


class _Client:
    def __init__(self, status: int) -> None:
        self.status, self.calls = status, 0

    def request(self, *args: object, **kwargs: object) -> _Response:
        self.calls += 1
        response = _Response({"error": {"code": "internal_error", "message": "x"}})
        response.status_code = self.status
        return response


def test_only_prompt_agent_calls_are_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(control.time, "sleep", lambda _s: None)
    prompt, hosted = _Client(500), _Client(500)
    control.send(prompt, "demo-prompt-agent", "", "q", {}, retries=2)
    result = control.send(hosted, "demo-hosted-agent", "hosted", "q", {}, retries=2)
    # A hosted 500 can follow a turn that already ran; retrying would charge it twice.
    assert (prompt.calls, hosted.calls) == (3, 1)
    assert result["attempts"] == 1 and result["error"] == "internal_error: x"


def test_committed_plan_covers_testers_agents_hosts_and_bursts() -> None:
    plan = probe.load_plan(SCRIPTS.parent / "tests" / "test-plan.csv")
    single = [r for r in plan if not r.burst]
    assert {r.tester for r in plan} == {"tester1", "tester2", "tester3"}
    assert {(r.agent, r.host) for r in single} == {
        (a, h)
        for a in ("demo-prompt-agent", "demo-hosted-agent")
        for h in ("Teams", "Copilot")
    }
    assert len({r.slot for r in single}) == len(single)
    assert all(
        b - a >= timedelta(minutes=5)
        for a, b in zip(
            sorted({r.slot for r in plan}), sorted({r.slot for r in plan})[1:]
        )
    )
    assert sum(r.burst for r in plan) >= 6 and not any(r.tool for r in plan)
    assert any(
        r.tool
        for r in probe.load_plan(
            SCRIPTS.parent / "tests" / "test-plan.csv", include_tool=True
        )
    )


def test_rebase_and_truth_use_five_minute_slots() -> None:
    plan = probe.rebase(
        [_row(0, "tester1"), _row(5, "tester2")], T0 + timedelta(days=1)
    )
    start = T0 + timedelta(days=1)
    assert [
        r.tester
        for r in probe.truth(plan, "demo-prompt-agent", start + timedelta(minutes=4))
    ] == ["tester1"]
    assert [
        r.tester
        for r in probe.truth(plan, "demo-prompt-agent", start + timedelta(minutes=5))
    ] == ["tester2"]
    assert probe.truth(plan, "demo-hosted-agent", start) == []


def test_testers_file_skips_placeholders(tmp_path: Path) -> None:
    path = tmp_path / "users.json"
    path.write_text(
        json.dumps(
            [
                {"tester": "tester1", "upn": "A@x.com", "objectId": "OID-A"},
                {"tester": "tester2", "upn": "<UPN of test user 2>", "objectId": "<x>"},
            ]
        ),
        encoding="utf-8",
    )
    assert probe.load_testers(path) == {
        "tester1": {"upn": "a@x.com", "objectId": "oid-a"}
    }
    assert probe.load_testers(tmp_path / "missing.json") == {}
    assert (
        probe.who(PEOPLE, "T1@EXAMPLE.COM") == "tester1" and probe.who(PEOPLE, "") == ""
    )


def test_percentile_is_nearest_rank() -> None:
    values = [float(v) for v in range(1, 21)]
    assert probe.percentile(values, 95) == 19.0 and probe.percentile(values, 50) == 10.0
    with pytest.raises(ValueError):
        probe.percentile([], 50)


def test_t2_passes_only_on_tester_ids() -> None:
    people = {**PEOPLE, probe.OPERATOR: {"objectId": "oid-op", "upn": ""}}
    operator_hit = [
        {
            "Tbl": "AppDependencies",
            "Key": "user.id",
            "AppRoleName": "responsesapi",
            "Person": probe.OPERATOR,
            "Spans": 3,
        }
    ]
    assert probe.evaluate_t2(operator_hit, 10, people).result == probe.INCONCLUSIVE
    tester_hit = [
        {**operator_hit[0], "Key": "enduser.id", "Person": "tester1", "Origin": "C3"}
    ]
    finding = probe.evaluate_t2(tester_hit, 10, people)
    assert finding.result == probe.PASS and "enduser.id" in finding.summary
    container_only = [{**tester_hit[0], "Key": "user.id", "Origin": "hosted container"}]
    finding = probe.evaluate_t2(container_only, 10, people)
    assert finding.result == probe.FAIL and "Fix 2 evidence" in finding.summary
    assert probe.evaluate_t2([], 10, people).result == probe.FAIL
    assert probe.evaluate_t2([], 0, people).result == probe.INCONCLUSIVE


def test_t4_separates_control_traffic_and_checks_the_tester() -> None:
    plan = [
        _row(0, "tester1", "demo-hosted-agent"),
        _row(5, "tester2", "demo-hosted-agent"),
    ]
    c4 = [
        {
            "TimeGenerated": T0 + timedelta(minutes=1),
            "AgentName": "demo-hosted-agent",
            "UserOid": "oid-1",
            "ChannelId": "msteams",
            "ConversationId": "a",
        },
        {
            "TimeGenerated": T0 + timedelta(minutes=6),
            "AgentName": "demo-hosted-agent",
            "UserOid": "oid-2",
            "ChannelId": "msteams",
            "ConversationId": "b",
        },
        {
            "TimeGenerated": T0,
            "AgentName": "demo-hosted-agent",
            "UserOid": "oid-op",
            "ChannelId": "control",
            "ConversationId": "control-1",
        },
    ]
    assert probe.evaluate_t4(c4, plan, PEOPLE).result == probe.PASS
    c4[1]["UserOid"] = "oid-1"
    assert probe.evaluate_t4(c4, plan, PEOPLE).result == probe.FAIL
    assert probe.evaluate_t4(c4[2:], plan, PEOPLE).result == probe.INCONCLUSIVE


def test_t5_stability_and_equality() -> None:
    stable = [
        {"UserOid": "oid-1", "PlatformUserId": "p1"},
        {"UserOid": "oid-1", "PlatformUserId": "p1"},
        {"UserOid": "oid-2", "PlatformUserId": "p2"},
    ]
    finding = probe.evaluate_t5(stable, PEOPLE)
    assert finding.result == probe.PASS and "opaque" in finding.summary
    shared = stable + [{"UserOid": "oid-2", "PlatformUserId": "p1"}]
    assert probe.evaluate_t5(shared, PEOPLE).result == probe.FAIL
    same = [{"UserOid": "oid-1", "PlatformUserId": "OID-1"}]
    assert probe.evaluate_t5(same, PEOPLE).metrics["equalsOid"] is True
    operator_only = [{"UserOid": "oid-op", "PlatformUserId": "p9"}]
    assert (
        probe.evaluate_t5(
            operator_only, {probe.OPERATOR: {"objectId": "oid-op", "upn": ""}}
        ).result
        == probe.INCONCLUSIVE
    )


def test_t3_suggests_skew_and_window() -> None:
    plan = [_row(0, "tester1"), _row(5, "tester2"), _row(10, "tester1", burst=True)]
    audit = [
        {
            "TimeGenerated": T0 + timedelta(seconds=40),
            "FoundryAgentName": "demo-prompt-agent",
            "UserId": "oid-1",
            "UserUpn": "",
        },
        {
            "TimeGenerated": T0 + timedelta(minutes=5, seconds=70),
            "FoundryAgentName": "demo-prompt-agent",
            "UserId": "",
            "UserUpn": "t2@example.com",
        },
    ]
    spans = [
        {"TimeGenerated": T0 + timedelta(seconds=10), "AgentName": "demo-prompt-agent"},
        {
            "TimeGenerated": T0 + timedelta(minutes=5, seconds=10),
            "AgentName": "demo-prompt-agent",
        },
    ]
    finding = probe.evaluate_t3(audit, spans, plan, PEOPLE)
    assert finding.result == probe.PASS
    assert finding.metrics == {"skewSec": 45, "windowSec": 30}
    assert probe.evaluate_t3([], spans, plan, PEOPLE).result == probe.INCONCLUSIVE


def test_t6_exact_join_detection() -> None:
    assert probe.evaluate_t6({"19:a"}, {"19:a"}, set()).result == probe.PASS
    assert probe.evaluate_t6({"19:a"}, {"b"}, {"c"}).result == probe.FAIL
    assert probe.evaluate_t6(set(), {"b"}, set()).result == probe.INCONCLUSIVE


def test_fix3_scoring_by_ground_truth() -> None:
    plan = [
        _row(0, "tester1"),
        _row(5, "tester2"),
        _row(10, "tester1", burst=True),
        _row(10, "tester2", burst=True),
    ]

    def alloc(minute: int, user: str, share: float, method: str) -> dict:
        return {
            "TimeGenerated": T0 + timedelta(minutes=minute, seconds=30),
            "AgentName": "demo-prompt-agent",
            "UserKey": user,
            "Share": share,
            "AttributionMethod": method,
            "Tokens": 100,
        }

    allocations = [
        alloc(0, "oid-1", 1.0, "Fix3-window"),
        alloc(5, "oid-1", 1.0, "Fix3-window"),
        alloc(10, "oid-1", 0.5, "Fix3-window-split"),
        alloc(10, "oid-2", 0.5, "Fix3-window-split"),
        alloc(30, "", 1.0, "Unattributed"),
    ]
    shares = probe.score_fix3(allocations, plan, PEOPLE)
    assert shares["scoredTokens"] == 300
    assert (
        round(shares["correct"], 3),
        round(shares["wrong"], 3),
        round(shares["ambiguous"], 3),
    ) == (0.333, 0.333, 0.333)
    finding = probe.evaluate_t7({120: allocations}, plan, PEOPLE, 0.95, audit_rows=4)
    assert finding.result == probe.FAIL and finding.metrics["windowSec"] == 120
    assert (
        probe.evaluate_t7({120: allocations}, plan, PEOPLE, 0.95, audit_rows=0).result
        == probe.INCONCLUSIVE
    )


def test_r1_and_r2() -> None:
    assert probe.evaluate_r1({"Rows": 4, "Keys": 4}, {"Shared": 2}).result == probe.PASS
    assert probe.evaluate_r1({"Rows": 5, "Keys": 4}, {}).result == probe.FAIL
    assert probe.evaluate_r1({"Rows": 0, "Keys": 0}, {}).result == probe.INCONCLUSIVE
    assert (
        probe.evaluate_r2(
            {"Cost": 1.0, "Tokens": 10}, {"Cost": 1.0, "Tokens": 10}
        ).result
        == probe.PASS
    )
    assert (
        probe.evaluate_r2(
            {"Cost": 1.1, "Tokens": 10}, {"Cost": 1.0, "Tokens": 10}
        ).result
        == probe.FAIL
    )


def _findings(**results: str) -> dict:
    keys = ("T1", "T2", "T3", "T4", "T5", "T6", "T7", "R1", "R2")
    return {k: probe.Finding(k, results.get(k, probe.INCONCLUSIVE), "") for k in keys}


@pytest.mark.parametrize(
    ("results", "expected"),
    [
        ({"T2": "PASS"}, "use Fix 1 for all agents"),
        ({"T2": "FAIL", "T4": "PASS", "T7": "PASS"}, "use it for chargeback"),
        ({"T2": "FAIL", "T5": "PASS", "T7": "FAIL"}, "showback only"),
        (
            {"T2": "FAIL", "T4": "FAIL", "T5": "FAIL", "T7": "FAIL"},
            "recommend Method 6B",
        ),
        ({}, "Decision pending"),
    ],
)
def test_decision_rules(results: dict, expected: str) -> None:
    decision = probe.decide(_findings(**results), 0.95)
    assert expected in decision
    # Per-user enforcement needs 6B regardless of which tracking fix passes.
    assert decision.endswith(probe.ENFORCEMENT_NOTE)


def test_template_has_a_placeholder_for_every_test() -> None:
    template = (SCRIPTS.parent / "docs" / "attribution-findings-template.md").read_text(
        encoding="utf-8"
    )
    for key in (
        "T1",
        "T2",
        "T3",
        "T4",
        "T5",
        "T6",
        "T7",
        "R1",
        "R2",
        "summary",
        "decision",
    ):
        assert "{{" + key + "}}" in template
    rendered = probe.render(
        template,
        {"T1": probe.section(probe.Finding("T1", probe.PASS, "ok", query="X"))},
    )
    assert "**Result: PASS.** ok" in rendered and "```kusto" in rendered


def test_queries_are_bounded_to_the_window() -> None:
    queries = probe.build_queries(T0, T0 + timedelta(hours=2), ["oid-1", ""], 30)
    assert all("datetime(2026-12-03T15:00:00Z)" in q for q in queries.values())
    assert 'dynamic(["oid-1"])' in queries["t2_hits"]
    assert (
        "fn_Chargeback(datetime(2026-12-03T15:00:00Z), datetime(2026-12-03T17:00:00Z), 120, 30)"
        in queries["r2"]
    )
    assert (
        "fn_Fix3Allocation(datetime(2026-12-03T15:00:00Z), datetime(2026-12-03T17:00:00Z), 60, 0)"
        in probe.fix3_query(T0, T0 + timedelta(hours=2), 60, 0)
    )
