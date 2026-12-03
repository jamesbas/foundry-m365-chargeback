"""Run attribution tests T1-T7, R1 and R2 and write the findings report (BUILD-SPEC 12.4).

Run from anywhere (workspace query access is open), after the scripted conversations in
tests/test-plan.csv and the audit delay:
    python scripts/70-probe-attribution.py --since 2026-12-03T15:00:00Z [--until ...]

- Ground truth: tests/test-plan.csv. Its slots are rebased so the first slot equals --since.
  Each slot is 5 minutes; burst rows share one slot. Rows with tool=true count only with
  --include-tool (M11).
- Testers: env/test-users.json (git-ignored; copy env/test-users.example.json). The operator who
  runs the script is added as "operator (control)", so control calls from
  scripts/60-direct-control-calls.py count as evidence but never as a tester result.
- Queries use the saved functions (BUILD-SPEC 10) through the Azure Monitor Query SDK.
- Writes out/attribution-findings.md from docs/attribution-findings-template.md. The report
  names testers by label and attribute names, not by ID.

Results are PASS, FAIL or INCONCLUSIVE (no data for that test in the window). Exit code 0
unless a query fails.
"""

from __future__ import annotations

import argparse
import base64
import csv
import json
import statistics
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib.azd_env import get_azd_env, require

REPO_ROOT = Path(__file__).resolve().parent.parent
SLOT = timedelta(minutes=5)
PASS, FAIL, INCONCLUSIVE = "PASS", "FAIL", "INCONCLUSIVE"
CONTROL_CHANNELS = ("control", "test")
OPERATOR = "operator (control)"


# ---------------------------------------------------------------- ground truth


@dataclass(frozen=True)
class PlanRow:
    slot: datetime
    tester: str
    agent: str
    host: str
    burst: bool
    tool: bool


@dataclass
class Finding:
    test: str
    result: str
    summary: str
    evidence: list[str] = field(default_factory=list)
    query: str = ""
    metrics: dict[str, Any] = field(default_factory=dict)


def _bool(value: str) -> bool:
    return (value or "").strip().lower() == "true"


def parse_time(value: str) -> datetime:
    value = value.strip().replace("Z", "+00:00")
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def load_plan(path: Path, include_tool: bool = False) -> list[PlanRow]:
    with path.open(encoding="utf-8", newline="") as handle:
        rows = [
            PlanRow(
                slot=parse_time(r["slot"]),
                tester=r["tester"].strip(),
                agent=r["agent"].strip(),
                host=r["host"].strip(),
                burst=_bool(r.get("burst", "")),
                tool=_bool(r.get("tool", "")),
            )
            for r in csv.DictReader(handle)
        ]
    return [r for r in rows if include_tool or not r.tool]


def rebase(plan: list[PlanRow], since: datetime) -> list[PlanRow]:
    """Shift every slot so the first one starts at `since`."""
    if not plan:
        return plan
    offset = since - min(r.slot for r in plan)
    return [
        PlanRow(r.slot + offset, r.tester, r.agent, r.host, r.burst, r.tool)
        for r in plan
    ]


def truth(plan: list[PlanRow], agent: str, when: datetime) -> list[PlanRow]:
    """Plan rows for this agent whose 5-minute slot contains `when`."""
    return [r for r in plan if r.agent == agent and r.slot <= when < r.slot + SLOT]


def load_testers(path: Path) -> dict[str, dict[str, str]]:
    """tester label -> {"upn", "objectId"} (lowercase). Missing file or placeholders -> {}."""
    if not path.exists():
        return {}
    testers = {}
    for entry in json.loads(path.read_text(encoding="utf-8")):
        upn = str(entry.get("upn", "")).strip().lower()
        oid = str(entry.get("objectId", "")).strip().lower()
        if upn.startswith("<") or oid.startswith("<"):
            continue
        testers[str(entry["tester"])] = {"upn": upn, "objectId": oid}
    return testers


def operator_identity(token: str) -> dict[str, str]:
    """Object ID and UPN from the operator's own token (labels only, never authorization)."""
    try:
        payload = token.split(".")[1]
        claims = json.loads(
            base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
        )
    except (IndexError, ValueError):
        return {}
    return {
        "objectId": str(claims.get("oid", "")).lower(),
        "upn": str(claims.get("upn") or claims.get("unique_name") or "").lower(),
    }


def who(people: dict[str, dict[str, str]], value: str) -> str:
    """Label of the tester (or operator) whose object ID or UPN equals `value`, else ""."""
    value = (value or "").strip().lower()
    if not value:
        return ""
    for label, ids in people.items():
        if value in (ids.get("objectId"), ids.get("upn")):
            return label
    return ""


def percentile(values: list[float], pct: float) -> float:
    """Nearest-rank percentile (pct in 0-100)."""
    if not values:
        raise ValueError("no values")
    ordered = sorted(values)
    rank = max(1, -(-len(ordered) * pct // 100))
    return ordered[int(rank) - 1]


def _stats(values: list[float]) -> str:
    return (
        f"n={len(values)}, median {statistics.median(values):.0f}s, "
        f"p95 {percentile(values, 95):.0f}s, max {max(values):.0f}s"
    )


def _table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    if not rows:
        return ["_(no rows)_"]
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return lines


def _dt(value: Any) -> datetime:
    return value if isinstance(value, datetime) else parse_time(str(value))


def is_control(row: dict[str, Any]) -> bool:
    channel = str(row.get("ChannelId") or "").lower()
    conversation = str(row.get("ConversationId") or "").lower()
    return channel in CONTROL_CHANNELS or conversation.startswith(
        ("control-", "m5-smoke")
    )


# ---------------------------------------------------------------- evaluators (pure)


def evaluate_t1(
    groups: list[dict[str, Any]],
    matches: list[dict[str, Any]],
    rows: list[dict[str, Any]],
    plan: list[PlanRow],
    people: dict[str, dict[str, str]],
) -> Finding:
    if not groups:
        return Finding(
            "T1",
            INCONCLUSIVE,
            "No audit records in the window (CopilotAudit_CL is empty).",
        )
    evidence = ["Record types:"]
    evidence += _table(
        ["Operation", "RecordType", "AppIdentity", "Records"],
        [
            [g["Operation"], g["RecordType"], g["AppIdentity"], g["Records"]]
            for g in groups
        ],
    )
    evidence += ["", "Agent IDs and the catalog key they matched:"]
    evidence += _table(
        ["AgentId", "AgentName", "Foundry agent", "Matched on", "Records"],
        [
            [
                m["AgentId"],
                m["AgentName"],
                m["FoundryAgentName"] or "(none)",
                m["MatchedOn"] or "(none)",
                m["Records"],
            ]
            for m in matches
        ],
    )
    delays = []
    for row in rows:
        label = who(people, row.get("UserId")) or who(people, row.get("UserUpn"))
        agent = row.get("FoundryAgentName") or ""
        sent = [
            r.slot
            for r in plan
            if r.tester == label
            and r.agent == agent
            and r.slot <= _dt(row["TimeGenerated"]) + SLOT
        ]
        if sent and row.get("Ingested"):
            delays.append((_dt(row["Ingested"]) - max(sent)).total_seconds())
    mapped = sum(m["Records"] for m in matches if m.get("FoundryAgentName"))
    keys = sorted({m["MatchedOn"] for m in matches if m.get("MatchedOn")})
    summary = (
        f"{sum(g['Records'] for g in groups)} audit record(s); operations "
        f"{', '.join(sorted({g['Operation'] for g in groups}))}; {mapped} mapped to a Foundry agent"
        + (f" on {', '.join(keys)}" if keys else "")
        + "."
    )
    if delays:
        summary += f" Slot-to-ingestion delay: {_stats(delays)}."
    result = PASS if mapped else FAIL
    return Finding(
        "T1", result, summary, evidence, metrics={"delays": delays, "keys": keys}
    )


def evaluate_t2(
    hits: list[dict[str, Any]], c3_spans: int, people: dict[str, dict[str, str]]
) -> Finding:
    """Fix 1 counts only C3 (Foundry server-side) hits. Hits in a hosted agent's own container
    telemetry are reported as a note: they're Fix 2 evidence, not Fix 1."""
    if c3_spans == 0:
        return Finding("T2", INCONCLUSIVE, "No C3 spans in the window.")
    if not people:
        return Finding("T2", INCONCLUSIVE, "No tester or operator IDs to search for.")
    found = [h for h in hits if h["Person"]]
    c3 = [h for h in found if h.get("Origin", "C3") == "C3"]
    container = [h for h in found if h.get("Origin", "C3") != "C3"]
    evidence = _table(
        ["Origin", "Table", "Attribute", "AppRoleName", "Person", "Spans"],
        [
            [
                h.get("Origin", "C3"),
                h["Tbl"],
                h["Key"],
                h["AppRoleName"],
                h["Person"],
                h["Spans"],
            ]
            for h in found
        ],
    )
    note = ""
    if container:
        note = (
            " Hosted-agent container telemetry carries the caller's ID in "
            + ", ".join(sorted({h["Key"] for h in container}))
            + " (Fix 2 evidence, not Fix 1)."
        )
    testers = sorted({h["Person"] for h in c3 if h["Person"] != OPERATOR})
    if testers:
        keys = sorted({h["Key"] for h in c3 if h["Person"] != OPERATOR})
        return Finding(
            "T2",
            PASS,
            f"Tester IDs found in C3 attributes: {', '.join(keys)}.{note}",
            evidence,
            metrics={"keys": keys},
        )
    if c3:
        return Finding(
            "T2",
            INCONCLUSIVE,
            "Only the operator's own ID appears in C3 (control calls), in "
            + ", ".join(sorted({h["Key"] for h in c3}))
            + f". Rerun with Teams or Copilot traffic from the testers.{note}",
            evidence,
        )
    has_testers = any(p != OPERATOR for p in people)
    result = FAIL if has_testers else INCONCLUSIVE
    scope = (
        ""
        if has_testers
        else " No tester IDs were available (env/test-users.json), so this covers the operator's control calls only."
    )
    return Finding(
        "T2",
        result,
        f"No tester or operator ID in any of {c3_spans} C3 span(s).{scope}{note}",
        evidence if container else [],
    )


def evaluate_t3(
    audit: list[dict[str, Any]],
    spans: list[dict[str, Any]],
    plan: list[PlanRow],
    people: dict[str, dict[str, str]],
) -> Finding:
    if not audit:
        return Finding("T3", INCONCLUSIVE, "No audit records in the window.")
    offsets = []
    for row in plan:
        if row.burst:
            continue
        a = [
            _dt(x["TimeGenerated"])
            for x in audit
            if x.get("FoundryAgentName") == row.agent
            and (who(people, x.get("UserId")) or who(people, x.get("UserUpn")))
            == row.tester
            and row.slot <= _dt(x["TimeGenerated"]) < row.slot + SLOT
        ]
        s = [
            _dt(x["TimeGenerated"])
            for x in spans
            if x.get("AgentName") == row.agent
            and row.slot <= _dt(x["TimeGenerated"]) < row.slot + SLOT
        ]
        if len(a) == 1 and len(s) == 1:
            offsets.append((a[0] - s[0]).total_seconds())
    if not offsets:
        return Finding(
            "T3",
            INCONCLUSIVE,
            "No non-burst slot had exactly one audit record and one C3 span.",
        )
    median = statistics.median(offsets)
    spread = max(abs(o - median) for o in offsets)
    window = max(30, int(-(-spread // 30) * 30))
    return Finding(
        "T3",
        PASS,
        f"Audit minus span offset: {_stats(offsets)}. Suggested skewSec = {median:.0f}, minimum windowSec = {window}.",
        metrics={"skewSec": round(median), "windowSec": window},
    )


def evaluate_t4(
    c4: list[dict[str, Any]], plan: list[PlanRow], people: dict[str, dict[str, str]]
) -> Finding:
    if not c4:
        return Finding("T4", INCONCLUSIVE, "No C4 chargeback.turn spans in the window.")
    control = [r for r in c4 if is_control(r)]
    channel = [r for r in c4 if not is_control(r)]
    control_note = (
        f" Control traffic: {sum(1 for r in control if r.get('UserOid'))} of {len(control)} span(s) carry aadObjectId."
        if control
        else ""
    )
    if not channel:
        return Finding(
            "T4",
            INCONCLUSIVE,
            "No Teams or Copilot traffic reached the hosted agent." + control_note,
        )
    by_host: dict[str, list[int]] = {}
    mismatched = 0
    for r in channel:
        rows = [
            t
            for t in truth(plan, r["AgentName"], _dt(r["TimeGenerated"]))
            if not t.burst
        ]
        host = rows[0].host if rows else f"channel {r.get('ChannelId') or '?'}"
        stats = by_host.setdefault(host, [0, 0, 0])
        stats[0] += 1
        if r.get("UserOid"):
            stats[1] += 1
            if (
                rows
                and people.get(rows[0].tester, {}).get("objectId")
                == str(r["UserOid"]).lower()
            ):
                stats[2] += 1
            elif rows and rows[0].tester in people:
                mismatched += 1
    evidence = _table(
        ["Host", "Spans", "With aadObjectId", "Matches the tester"],
        [[h, s[0], s[1], s[2]] for h, s in sorted(by_host.items())],
    )
    total = sum(s[0] for s in by_host.values())
    with_oid = sum(s[1] for s in by_host.values())
    share = with_oid / total
    result = PASS if share == 1.0 and mismatched == 0 else FAIL
    return Finding(
        "T4",
        result,
        f"{with_oid} of {total} channel span(s) ({share:.0%}) carry aadObjectId; {mismatched} don't match the slot's tester.{control_note}",
        evidence,
        metrics={"share": share},
    )


def evaluate_t5(c4: list[dict[str, Any]], people: dict[str, dict[str, str]]) -> Finding:
    pairs = [
        (str(r["UserOid"]).lower(), str(r["PlatformUserId"]))
        for r in c4
        if r.get("UserOid") and r.get("PlatformUserId")
    ]
    if not pairs:
        return Finding(
            "T5",
            INCONCLUSIVE,
            "No C4 span carries both aadObjectId and x-agent-user-id.",
        )
    per_user: dict[str, set[str]] = {}
    per_platform: dict[str, set[str]] = {}
    for oid, pid in pairs:
        per_user.setdefault(oid, set()).add(pid)
        per_platform.setdefault(pid, set()).add(oid)
    unstable = [o for o, p in per_user.items() if len(p) > 1]
    shared = [p for p, o in per_platform.items() if len(o) > 1]
    equals_oid = all(pid.lower() == oid for oid, pid in pairs)
    evidence = _table(
        ["Person", "Distinct platform IDs", "Spans", "Platform ID equals object ID"],
        [
            [
                who(people, oid) or "other user",
                len(pids),
                sum(1 for o, _ in pairs if o == oid),
                all(p.lower() == oid for p in pids),
            ]
            for oid, pids in sorted(per_user.items())
        ],
    )
    only_control = all(who(people, oid) == OPERATOR for oid in per_user)
    result = PASS if not unstable and not shared else FAIL
    summary = (
        f"{len(per_user)} user(s), {len(pairs)} span(s): "
        + (
            "stable (one platform ID per user, none shared)"
            if result == PASS
            else f"{len(unstable)} user(s) with several IDs, {len(shared)} shared ID(s)"
        )
        + (
            "; the platform ID equals the object ID, so no map is needed."
            if equals_oid
            else "; the platform ID is opaque, so fn_PlatformUserMap is needed."
        )
    )
    if only_control:
        result = INCONCLUSIVE if result == PASS else result
        summary += (
            " Control traffic only: confirm across Teams and Copilot with the testers."
        )
    return Finding("T5", result, summary, evidence, metrics={"equalsOid": equals_oid})


def evaluate_t6(thread_ids: set[str], c4_ids: set[str], c3_ids: set[str]) -> Finding:
    if not thread_ids:
        return Finding("T6", INCONCLUSIVE, "No audit ThreadId values in the window.")
    c4_match, c3_match = thread_ids & c4_ids, thread_ids & c3_ids
    evidence = _table(
        ["Compared with", "Distinct IDs", "Equal to an audit ThreadId"],
        [
            ["C4 chargeback.channel.conversation_id", len(c4_ids), len(c4_match)],
            ["C3 gen_ai.conversation.id", len(c3_ids), len(c3_match)],
        ],
    )
    if c4_match or c3_match:
        where = ", ".join(n for n, m in (("C4", c4_match), ("C3", c3_match)) if m)
        return Finding(
            "T6",
            PASS,
            f"Audit ThreadId equals the {where} conversation ID: an exact join is possible.",
            evidence,
        )
    return Finding(
        "T6",
        FAIL,
        f"None of {len(thread_ids)} audit ThreadId value(s) equals a span conversation ID.",
        evidence,
    )


def score_fix3(
    allocations: list[dict[str, Any]],
    plan: list[PlanRow],
    people: dict[str, dict[str, str]],
) -> dict[str, float]:
    """Token-weighted shares: correct, ambiguous, wrong, unattributed, plus the scored total."""
    totals = {"correct": 0.0, "ambiguous": 0.0, "wrong": 0.0, "unattributed": 0.0}
    for row in allocations:
        rows = truth(plan, row["AgentName"], _dt(row["TimeGenerated"]))
        if not rows:
            continue
        weight = float(row["Tokens"] or 0) * float(row["Share"] or 0)
        method = row["AttributionMethod"]
        if method == "Unattributed":
            totals["unattributed"] += weight
        elif method == "Fix3-window-split" or len(rows) > 1:
            totals["ambiguous"] += weight
        elif who(people, row["UserKey"]) == rows[0].tester:
            totals["correct"] += weight
        else:
            totals["wrong"] += weight
    scored = sum(totals.values())
    shares = {k: (v / scored if scored else 0.0) for k, v in totals.items()}
    shares["scoredTokens"] = scored
    return shares


def evaluate_t7(
    by_window: dict[int, list[dict[str, Any]]],
    plan: list[PlanRow],
    people: dict[str, dict[str, str]],
    threshold: float,
    audit_rows: int,
) -> Finding:
    if not audit_rows:
        return Finding(
            "T7",
            INCONCLUSIVE,
            "No audit records in the window, so Fix 3 has no candidates.",
        )
    if not any(p != OPERATOR for p in people):
        return Finding(
            "T7",
            INCONCLUSIVE,
            "No tester IDs (env/test-users.json), so Fix 3 can't be scored.",
        )
    rows, best = [], (0.0, None)
    for window, allocations in sorted(by_window.items()):
        s = score_fix3(allocations, plan, people)
        rows.append(
            [
                window,
                f"{s['correct']:.1%}",
                f"{s['ambiguous']:.1%}",
                f"{s['wrong']:.1%}",
                f"{s['unattributed']:.1%}",
                f"{s['scoredTokens']:.0f}",
            ]
        )
        if s["scoredTokens"] and s["correct"] >= best[0]:
            best = (s["correct"], window)
    evidence = _table(
        ["windowSec", "Correct", "Ambiguous", "Wrong", "Unattributed", "Scored tokens"],
        rows,
    )
    if best[1] is None:
        return Finding(
            "T7",
            INCONCLUSIVE,
            "No prompt-agent call fell in a test-plan slot.",
            evidence,
        )
    result = PASS if best[0] >= threshold else FAIL
    return Finding(
        "T7",
        result,
        f"Best accuracy {best[0]:.1%} at windowSec {best[1]} (threshold {threshold:.0%}).",
        evidence,
        metrics={"accuracy": best[0], "windowSec": best[1]},
    )


def evaluate_r1(usage: dict[str, Any], shared: dict[str, Any]) -> Finding:
    rows, keys = int(usage.get("Rows") or 0), int(usage.get("Keys") or 0)
    if rows == 0:
        return Finding("R1", INCONCLUSIVE, "No model calls in the window.")
    summary = (
        f"fn_ModelUsage: {rows} row(s) for {keys} model call(s). {int(shared.get('Shared') or 0)} response(s) "
        f"have both a C3 and a C4 span and are counted once."
    )
    return Finding("R1", PASS if rows == keys else FAIL, summary)


def evaluate_r2(
    chargeback: dict[str, Any], showback: dict[str, Any], tolerance: float = 1e-9
) -> Finding:
    cb_cost, sb_cost = (
        float(chargeback.get("Cost") or 0),
        float(showback.get("Cost") or 0),
    )
    cb_tokens, sb_tokens = (
        float(chargeback.get("Tokens") or 0),
        float(showback.get("Tokens") or 0),
    )
    if sb_tokens == 0:
        return Finding("R2", INCONCLUSIVE, "No usage in the window.")
    ok = abs(cb_cost - sb_cost) <= tolerance and abs(cb_tokens - sb_tokens) <= max(
        1e-6, sb_tokens * 1e-9
    )
    return Finding(
        "R2",
        PASS if ok else FAIL,
        f"Chargeback cost {cb_cost:.6f}, showback cost {sb_cost:.6f}; tokens {cb_tokens:.0f} vs {sb_tokens:.0f}.",
    )


ENFORCEMENT_NOTE = (
    "Whatever these results say, agents that need per-user token quotas or throttling need Method 6B: "
    "these tests decide per-user tracking, and only a gateway in front of the agent can enforce limits."
)


def decide(findings: dict[str, Finding], threshold: float) -> str:
    """The BUILD-SPEC 12.4 decision rules."""
    t2, t4, t5, t7 = (findings[k].result for k in ("T2", "T4", "T5", "T7"))
    if t2 == PASS:
        return f"**T2 passes: use Fix 1 for all agents.**\n\n{ENFORCEMENT_NOTE}"
    lines = []
    if t4 == PASS or t5 == PASS:
        lines.append("**Use Fix 2 for hosted agents** (T4 or T5 passes).")
        if t7 == PASS:
            lines.append(
                f"For prompt agents, Fix 3 meets the FinOps threshold ({threshold:.0%}): use it for chargeback."
            )
        elif t7 == FAIL:
            lines.append(
                f"For prompt agents, Fix 3 is below the threshold ({threshold:.0%}): use it for showback only, or wrap "
                "the prompt agent as a hosted agent."
            )
        else:
            lines.append(
                "For prompt agents, T7 is inconclusive: decide between Fix 3 and wrapping after a full test run."
            )
    elif all(r == FAIL for r in (t2, t4, t5)) and t7 == FAIL:
        lines.append(
            "**None of the fixes passes the threshold:** recommend Method 6B for the agents that need exact "
            "per-user chargeback."
        )
    else:
        lines.append(
            "**Decision pending.** T2, T4, T5 or T7 is inconclusive: run the scripted conversations "
            "(runbook step 11), wait for the audit delay, and rerun this script."
        )
    if t2 == FAIL:
        lines.append(
            "T2 fails: confirm with the Foundry product group (the pilot exit criterion)."
        )
    lines.append(ENFORCEMENT_NOTE)
    return "\n\n".join(lines)


def render(template: str, values: dict[str, str]) -> str:
    for key, value in values.items():
        template = template.replace("{{" + key + "}}", value)
    return template


def section(f: Finding) -> str:
    parts = [f"**Result: {f.result}.** {f.summary}"]
    if f.evidence:
        parts += ["", *f.evidence]
    if f.query:
        parts += [
            "",
            "<details><summary>Evidence query</summary>",
            "",
            "```kusto",
            f.query.strip(),
            "```",
            "",
            "</details>",
        ]
    return "\n".join(parts)


# ---------------------------------------------------------------- queries


def _d(value: datetime) -> str:
    return f"datetime({value.astimezone(UTC).strftime('%Y-%m-%dT%H:%M:%SZ')})"


def build_queries(
    start: datetime, end: datetime, ids: list[str], skew: int
) -> dict[str, str]:
    s, e = _d(start), _d(end)
    id_list = json.dumps(sorted({i for i in ids if i}))
    return {
        "t1_groups": f"CopilotAudit_CL | where TimeGenerated between ({s} .. {e}) | summarize arg_max(TimeGenerated, *) by RecordId "
        "| summarize Records = count() by Operation, RecordType, AppIdentity | order by Records desc",
        "t1_matches": f"fn_AuditInteractions({s}, {e}) | summarize Records = count() by AgentId, AgentName, FoundryAgentName, MatchedOn",
        "audit_rows": f"fn_AuditInteractions({s}, {e}) | join kind=leftouter (CopilotAudit_CL | where TimeGenerated between ({s} .. {e}) "
        "| extend Ingested = ingestion_time() | summarize Ingested = min(Ingested) by RecordId) on RecordId "
        "| project TimeGenerated, Ingested, UserId, UserUpn, FoundryAgentName, ThreadId",
        "t2_hits": f"let ids = dynamic({id_list});\n"
        "// Hosted-agent containers (the roles that emit chargeback.turn) are Fix 2 territory, not C3.\n"
        f"let hostedRoles = AppDependencies | where TimeGenerated between ({s} .. {e}) and Name == 'chargeback.turn' | distinct AppRoleName;\n"
        f"union withsource = Tbl AppDependencies, AppRequests, AppTraces\n| where TimeGenerated between ({s} .. {e}) and Name != 'chargeback.turn'\n"
        "| extend Origin = iff(AppRoleName in (hostedRoles), 'hosted container', 'C3')\n"
        "| mv-expand kv = Properties\n| extend Key = tostring(bag_keys(kv)[0])\n| where Key !startswith 'chargeback.'\n"
        "| extend Value = tolower(tostring(kv[Key]))\n| mv-apply id = ids to typeof(string) on (where Value contains id)\n"
        "| summarize Spans = count() by Tbl, Origin, Key, AppRoleName, id",
        "t2_count": f"let hostedRoles = AppDependencies | where TimeGenerated between ({s} .. {e}) and Name == 'chargeback.turn' | distinct AppRoleName;\n"
        f"union AppDependencies, AppRequests | where TimeGenerated between ({s} .. {e}) and Name != 'chargeback.turn' "
        "and AppRoleName !in (hostedRoles) | where isnotempty(Properties['gen_ai.operation.name']) or AppRoleName == 'responsesapi' | count",
        "c3_spans": f"fn_FoundrySpans | where TimeGenerated between ({s} .. {e}) and Source == 'C3' "
        "| project TimeGenerated, AgentName, ConversationId",
        "c4_spans": f"fn_FoundrySpans | where TimeGenerated between ({s} .. {e}) and Source == 'C4' "
        "| project TimeGenerated, AgentName, UserOid, PlatformUserId, ChannelId, ConversationId",
        "r1_usage": f"fn_ModelUsage({s}, {e}) | summarize Rows = count(), Keys = dcount(DedupeKey)",
        "r1_shared": f"fn_FoundrySpans | where TimeGenerated between ({s} .. {e}) and isnotempty(ResponseId) "
        "| summarize Sources = make_set(Source) by ResponseId | summarize Shared = countif(array_length(Sources) > 1), Responses = count()",
        "r2": f"union (fn_Chargeback({s}, {e}, 120, {skew}) | summarize Cost = sum(Cost), Tokens = todouble(sum(TotalTokens)) | extend Src = 'chargeback'), "
        f"(fn_Showback({s}, {e}) | summarize Cost = sum(Cost), Tokens = todouble(sum(TotalTokens)) | extend Src = 'showback')",
    }


def fix3_query(start: datetime, end: datetime, window: int, skew: int) -> str:
    return (
        f"fn_Fix3Allocation({_d(start)}, {_d(end)}, {window}, {skew}) "
        "| project TimeGenerated, AgentName, DedupeKey, UserKey, Share, AttributionMethod, Tokens = InputTokens + OutputTokens"
    )


# ---------------------------------------------------------------- main


def main(argv: list[str] | None = None, credential: Any | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run attribution tests T1-T7, R1 and R2."
    )
    parser.add_argument(
        "--since", required=True, help="UTC start of runbook step 11 (ISO 8601)."
    )
    parser.add_argument("--until", help="UTC end of the window (default: now).")
    parser.add_argument(
        "--plan", type=Path, default=REPO_ROOT / "tests" / "test-plan.csv"
    )
    parser.add_argument(
        "--testers", type=Path, default=REPO_ROOT / "env" / "test-users.json"
    )
    parser.add_argument(
        "--include-tool", action="store_true", help="Count tool=true rows (M11)."
    )
    parser.add_argument(
        "--skew-sec",
        type=int,
        default=0,
        help="Fix 3 skew (default 0; T3 suggests a value).",
    )
    parser.add_argument(
        "--windows", default="30,60,120,300", help="windowSec values for T7."
    )
    parser.add_argument(
        "--fix3-threshold",
        type=float,
        default=0.95,
        help="fix3AccuracyThreshold (default 0.95).",
    )
    parser.add_argument(
        "--workspace-id", help="Default: LOG_ANALYTICS_WORKSPACE_CUSTOMER_ID."
    )
    parser.add_argument(
        "--out", type=Path, default=REPO_ROOT / "out" / "attribution-findings.md"
    )
    parser.add_argument(
        "--environment", help="azd environment name (default: the selected one)."
    )
    args = parser.parse_args(argv)

    from azure.identity import DefaultAzureCredential
    from lib.loganalytics import query_rows

    credential = credential or DefaultAzureCredential(
        exclude_managed_identity_credential=True
    )
    workspace_id = (
        args.workspace_id
        or require(
            get_azd_env(args.environment), ["LOG_ANALYTICS_WORKSPACE_CUSTOMER_ID"]
        )["LOG_ANALYTICS_WORKSPACE_CUSTOMER_ID"]
    )
    start = parse_time(args.since)
    end = parse_time(args.until) if args.until else datetime.now(UTC)
    plan = rebase(load_plan(args.plan, args.include_tool), start)
    people = load_testers(args.testers)
    operator = operator_identity(
        credential.get_token("https://api.loganalytics.io/.default").token
    )
    if operator.get("objectId"):
        people[OPERATOR] = operator
    ids = [v for p in people.values() for v in (p.get("objectId"), p.get("upn"))]

    queries = build_queries(start, end, ids, args.skew_sec)

    def run(name: str) -> list[dict[str, Any]]:
        return query_rows(workspace_id, queries[name], credential)

    audit_rows = run("audit_rows")
    c3 = run("c3_spans")
    c4 = run("c4_spans")
    hits = run("t2_hits") if ids else []
    for h in hits:
        h["Person"] = who(people, h.pop("id", ""))
    windows = [int(w) for w in args.windows.split(",") if w.strip()]
    by_window = {
        w: query_rows(
            workspace_id, fix3_query(start, end, w, args.skew_sec), credential
        )
        for w in windows
    }
    r2 = {r["Src"]: r for r in run("r2")}

    findings = {
        "T1": evaluate_t1(
            run("t1_groups"), run("t1_matches"), audit_rows, plan, people
        ),
        "T2": evaluate_t2(hits, int(run("t2_count")[0]["Count"]), people),
        "T3": evaluate_t3(audit_rows, c3, plan, people),
        "T4": evaluate_t4(c4, plan, people),
        "T5": evaluate_t5(c4, people),
        "T6": evaluate_t6(
            {str(r["ThreadId"]) for r in audit_rows if r.get("ThreadId")},
            {str(r["ConversationId"]) for r in c4 if r.get("ConversationId")},
            {str(r["ConversationId"]) for r in c3 if r.get("ConversationId")},
        ),
        "T7": evaluate_t7(
            by_window, plan, people, args.fix3_threshold, len(audit_rows)
        ),
        "R1": evaluate_r1(run("r1_usage")[0], run("r1_shared")[0]),
        "R2": evaluate_r2(r2.get("chargeback", {}), r2.get("showback", {})),
    }
    evidence_queries = {
        "T1": queries["t1_groups"],
        "T2": build_queries(start, end, ["<tester and operator IDs>"], args.skew_sec)[
            "t2_hits"
        ],
        "T3": queries["audit_rows"],
        "T4": queries["c4_spans"],
        "T5": queries["c4_spans"],
        "T6": queries["audit_rows"],
        "T7": fix3_query(start, end, 120, args.skew_sec),
        "R1": queries["r1_usage"],
        "R2": queries["r2"],
    }
    for key, f in findings.items():
        f.query = evidence_queries[key]

    summary = _table(
        ["Test", "Result", "Summary"],
        [[k, f.result, f.summary] for k, f in findings.items()],
    )
    template = (REPO_ROOT / "docs" / "attribution-findings-template.md").read_text(
        encoding="utf-8"
    )
    report = render(
        template,
        {
            "generated": datetime.now(UTC).strftime("%Y-%m-%d %H:%M"),
            "window": f"{start:%Y-%m-%d %H:%M} to {end:%Y-%m-%d %H:%M}",
            "workspace": workspace_id,
            "plan": f"{args.plan.name}: {len(plan)} row(s), {sum(r.burst for r in plan)} in burst slots",
            "testers": ", ".join(sorted(people)) or "none",
            "threshold": f"{args.fix3_threshold:.0%}",
            "summary": "\n".join(summary),
            "decision": decide(findings, args.fix3_threshold),
            **{k: section(f) for k, f in findings.items()},
        },
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(report, encoding="utf-8")
    for key, f in findings.items():
        print(f"{key}: {f.result}")
    print(
        f"Wrote {args.out.relative_to(REPO_ROOT) if args.out.is_relative_to(REPO_ROOT) else args.out}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
