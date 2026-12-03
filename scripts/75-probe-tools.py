"""Tool probes T8 and T9, plus checks S4 and R3, for the optional tool path (BUILD-SPEC 12.3, 12.4).

Run from anywhere after the tool=true rows of tests/test-plan.csv (M11/M12):
    python scripts/75-probe-tools.py --since <UTC start> [--check-network]

- T8: do tool calls reach the private mock from Teams and Copilot? Compares the tool=true plan
  slots with chargeback.tool.call spans per agent, and reports the failure and retry rate.
- T9: what does C6 learn about the user? Reports the UserSource mix (header, token, none) per
  agent and checks header user IDs against the ground truth.
- R3: chargeback.tool.call spans from the mock against Foundry's own MCP spans in C3 (if any) and, with
  M12, APIM gateway log rows.
- S4 (--check-network): sends an MCP initialize to MOCK_MCP_URL from this machine. From a
  laptop it must fail (the mock is private); from the jump box it must succeed.
Appends a "Tool path" section to out/attribution-findings.md (or writes out/tool-findings.md
when that report doesn't exist yet). Testers by label, no raw IDs.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib.azd_env import get_azd_env, require

REPO_ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "probe_attribution", Path(__file__).resolve().parent / "70-probe-attribution.py"
)
probe = importlib.util.module_from_spec(_spec)
sys.modules["probe_attribution"] = probe
_spec.loader.exec_module(probe)

PASS, FAIL, INCONCLUSIVE = probe.PASS, probe.FAIL, probe.INCONCLUSIVE
Finding = probe.Finding
START_MARKER = "<!-- tool-probes:start -->"
END_MARKER = "<!-- tool-probes:end -->"
RETRY_WINDOW = timedelta(seconds=60)


def evaluate_t8(calls: list[dict[str, Any]], plan: list[Any]) -> Finding:
    if not calls:
        return Finding(
            "T8", INCONCLUSIVE, "No chargeback.tool.call spans in the window."
        )
    failed = [c for c in calls if c.get("Status") != "ok"]
    retries = 0
    ordered = sorted(
        calls,
        key=lambda c: (
            c.get("AgentName"),
            c.get("Tool"),
            probe._dt(c["TimeGenerated"]),
        ),
    )
    for a, b in pairwise(ordered):
        if (
            a.get("AgentName") == b.get("AgentName")
            and a.get("Tool") == b.get("Tool")
            and a.get("Status") != "ok"
            and probe._dt(b["TimeGenerated"]) - probe._dt(a["TimeGenerated"])
            <= RETRY_WINDOW
        ):
            retries += 1
    by_agent: dict[str, list[int]] = {}
    for c in calls:
        stats = by_agent.setdefault(
            c.get("AgentName") or "(no x-chargeback-agent)", [0, 0]
        )
        stats[0] += 1
        stats[1] += c.get("Status") == "ok"
    evidence = probe._table(
        ["Agent", "Tool calls", "ok"],
        [[a, s[0], s[1]] for a, s in sorted(by_agent.items())],
    )
    summary = (
        f"{len(calls)} tool call(s), {len(failed)} not ok ({len(failed) / len(calls):.0%}), "
        f"{retries} likely retr{'y' if retries == 1 else 'ies'}."
    )
    slots = [r for r in plan if r.tool]
    if not slots:
        return Finding(
            "T8", INCONCLUSIVE, summary + " No tool=true rows in the plan.", evidence
        )
    reached = []
    for row in slots:
        hits = [
            c
            for c in calls
            if c.get("AgentName") == row.agent
            and c.get("Status") == "ok"
            and row.slot <= probe._dt(c["TimeGenerated"]) < row.slot + probe.SLOT
        ]
        reached.append([row.tester, row.agent, row.host, "yes" if hits else "no"])
    evidence += ["", "Tool rows of the test plan:"] + probe._table(
        ["Tester", "Agent", "Host", "Reached the mock"], reached
    )
    hit_count = sum(r[3] == "yes" for r in reached)
    if hit_count == 0:
        return Finding(
            "T8",
            INCONCLUSIVE,
            summary + " No tool=true slot had a tool call (control traffic only?).",
            evidence,
        )
    result = PASS if hit_count == len(reached) else FAIL
    return Finding(
        "T8",
        result,
        summary + f" {hit_count} of {len(reached)} tool=true slot(s) reached the mock.",
        evidence,
    )


def evaluate_t9(
    calls: list[dict[str, Any]], plan: list[Any], people: dict[str, dict[str, str]]
) -> Finding:
    if not calls:
        return Finding(
            "T9", INCONCLUSIVE, "No chargeback.tool.call spans in the window."
        )
    mix: dict[tuple[str, str], int] = {}
    matched = mismatched = 0
    for c in calls:
        key = (
            c.get("AgentName") or "(no x-chargeback-agent)",
            c.get("UserSource") or "none",
        )
        mix[key] = mix.get(key, 0) + 1
        hint = c.get("UserHint") or ""
        if hint:
            rows = [
                r
                for r in probe.truth(
                    plan, c.get("AgentName"), probe._dt(c["TimeGenerated"])
                )
                if not r.burst
            ]
            label = probe.who(people, hint)
            if rows and label == rows[0].tester:
                matched += 1
            elif rows and rows[0].tester in people:
                mismatched += 1
    evidence = probe._table(
        ["Agent", "UserSource", "Tool calls"],
        [[a, s, n] for (a, s), n in sorted(mix.items())],
    )
    hosted_header = any(s == "header" for (a, s) in mix if "hosted" in a)
    prompt_header = any(s == "header" for (a, s) in mix if "prompt" in a)
    summary = (
        "UserSource mix: "
        + ", ".join(f"{a} {s}={n}" for (a, s), n in sorted(mix.items()))
        + f". Header user IDs matching the slot's tester: {matched}, not matching: {mismatched}."
    )
    if mismatched:
        return Finding("T9", FAIL, summary, evidence)
    if hosted_header and not prompt_header:
        return Finding(
            "T9",
            PASS if matched else INCONCLUSIVE,
            summary
            + " As designed: the hosted agent stamps the user, the prompt agent can't (static headers only)."
            + ("" if matched else " Confirm against testers' Teams traffic."),
            evidence,
        )
    return Finding("T9", INCONCLUSIVE, summary, evidence)


def evaluate_r3(
    mock_calls: int,
    c3_tool_spans: int | None,
    gateway: dict[str, int] | None,
) -> Finding:
    """Mock spans vs the APIM tool gateway (M12). `gateway` holds `matched` (mock spans joined to
    an APIM request on the request ID, fn_ToolCalls ViaGateway) and `traced` (APIM's own
    chargeback.tool.call trace records). Foundry's MCP spans (C3) are reported for reference."""
    if mock_calls == 0:
        return Finding(
            "R3", INCONCLUSIVE, "No chargeback.tool.call spans in the window."
        )
    parts = [f"mock spans {mock_calls}"]
    if c3_tool_spans is not None:
        parts.append(f"Foundry C3 MCP spans {c3_tool_spans} (reference only)")
    if gateway is None:
        return Finding(
            "R3", PASS, "; ".join(parts) + ". No tool gateway (M12) to reconcile with."
        )
    matched, traced = gateway["matched"], gateway["traced"]
    parts.append(f"matched to an APIM request {matched}")
    parts.append(f"APIM tool-call trace records {traced}")
    ok = matched == mock_calls and traced >= mock_calls
    return Finding(
        "R3",
        PASS if ok else FAIL,
        "; ".join(parts)
        + (
            ". Every mock call went through APIM, and APIM logged each one (APIM can be higher when a call failed at the mock)."
            if ok
            else ". Some mock calls bypassed APIM or have no APIM trace record."
        ),
    )


def check_network(url: str, timeout: float = 10.0) -> tuple[bool, str]:
    """S4: try an MCP initialize. Returns (reachable, detail)."""
    import requests

    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "chargeback-probe", "version": "1.0"},
        },
    }
    try:
        response = requests.post(
            url,
            json=body,
            headers={
                "Accept": "application/json, text/event-stream",
                "Content-Type": "application/json",
            },
            timeout=timeout,
        )
    except requests.RequestException as exc:
        return False, type(exc).__name__
    session = response.headers.get("mcp-session-id", "")
    return response.status_code == 200 and bool(
        session
    ), f"HTTP {response.status_code}, session {'yes' if session else 'no'}"


def build_queries(start: datetime, end: datetime) -> dict[str, str]:
    s, e = probe._d(start), probe._d(end)
    return {
        "calls": f"fn_ToolCalls({s}, {e}) | project TimeGenerated, AgentName, Tool, Status, UserHint, CallerOid, UserSource, ConversationId, ViaGateway",
        "c3_tools": f"AppDependencies | where TimeGenerated between ({s} .. {e}) and AppRoleName == 'responsesapi' "
        "| where Name has 'mcp' or isnotempty(Properties['gen_ai.tool.name']) | count",
        "apim": f"AppTraces | where TimeGenerated between ({s} .. {e}) and Message == 'chargeback.tool.call' "
        "| where tostring(Properties['Service Type']) == 'API Management' | count",
    }


def render(findings: list[Finding], network: str) -> str:
    lines = [START_MARKER, "", "## Tool path (M11/M12): T8, T9, R3 and S4", ""]
    lines += probe._table(
        ["Test", "Result", "Summary"], [[f.test, f.result, f.summary] for f in findings]
    )
    if network:
        lines += ["", f"**S4 from this machine:** {network}"]
    for f in findings:
        lines += ["", f"### {f.test}", "", probe.section(f)]
    lines += ["", END_MARKER, ""]
    return "\n".join(lines)


def merge_report(existing: str, block: str) -> str:
    if START_MARKER in existing and END_MARKER in existing:
        head, rest = existing.split(START_MARKER, 1)
        tail = rest.split(END_MARKER, 1)[1]
        return head + block.rstrip("\n") + tail
    return existing.rstrip("\n") + "\n\n" + block


def main(argv: list[str] | None = None, credential: Any | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run tool probes T8, T9 and R3 (M11/M12)."
    )
    parser.add_argument(
        "--since", required=True, help="UTC start of the test conversations."
    )
    parser.add_argument("--until", help="UTC end (default: now).")
    parser.add_argument(
        "--plan", type=Path, default=REPO_ROOT / "tests" / "test-plan.csv"
    )
    parser.add_argument(
        "--testers", type=Path, default=REPO_ROOT / "env" / "test-users.json"
    )
    parser.add_argument(
        "--check-network", action="store_true", help="S4: try MCP initialize from here."
    )
    parser.add_argument(
        "--workspace-id", help="Default: LOG_ANALYTICS_WORKSPACE_CUSTOMER_ID."
    )
    parser.add_argument(
        "--environment", help="azd environment name (default: the selected one)."
    )
    args = parser.parse_args(argv)

    from azure.identity import DefaultAzureCredential
    from lib.loganalytics import query_rows

    env = get_azd_env(args.environment)
    network = ""
    if args.check_network:
        url = (env.get("MOCK_MCP_URL") or "").strip()
        if not url:
            raise SystemExit(
                "MOCK_MCP_URL isn't set: deploy the mock first (deployMockTools = true)."
            )
        reachable, detail = check_network(url)
        network = f"{'reachable' if reachable else 'not reachable'} ({detail})"
        print(f"S4: {url} is {network} from this machine.")

    credential = credential or DefaultAzureCredential(
        exclude_managed_identity_credential=True
    )
    workspace_id = (
        args.workspace_id
        or require(env, ["LOG_ANALYTICS_WORKSPACE_CUSTOMER_ID"])[
            "LOG_ANALYTICS_WORKSPACE_CUSTOMER_ID"
        ]
    )
    start = probe.parse_time(args.since)
    end = probe.parse_time(args.until) if args.until else datetime.now(UTC)
    plan = probe.rebase(probe.load_plan(args.plan, include_tool=True), start)
    people = probe.load_testers(args.testers)
    operator = probe.operator_identity(
        credential.get_token("https://api.loganalytics.io/.default").token
    )
    if operator.get("objectId"):
        people[probe.OPERATOR] = operator

    queries = build_queries(start, end)
    calls = query_rows(workspace_id, queries["calls"], credential)
    c3_tools = int(
        query_rows(workspace_id, queries["c3_tools"], credential)[0]["Count"]
    )
    gateway = None
    if (env.get("DEPLOY_TOOL_GATEWAY") or "").lower() == "true" or env.get("APIM_NAME"):
        gateway = {
            "matched": sum(1 for c in calls if c.get("ViaGateway") is True),
            "traced": int(
                query_rows(workspace_id, queries["apim"], credential)[0]["Count"]
            ),
        }

    findings = [
        evaluate_t8(calls, plan),
        evaluate_t9(calls, plan, people),
        evaluate_r3(len(calls), c3_tools, gateway),
    ]
    for f, q in zip(
        findings, (queries["calls"], queries["calls"], queries["apim"]), strict=True
    ):
        f.query = q
    block = render(findings, network)
    report = REPO_ROOT / "out" / "attribution-findings.md"
    if not report.exists():
        report = REPO_ROOT / "out" / "tool-findings.md"
    report.parent.mkdir(parents=True, exist_ok=True)
    existing = (
        report.read_text(encoding="utf-8") if report.exists() else "# Tool findings\n"
    )
    report.write_text(merge_report(existing, block), encoding="utf-8")
    for f in findings:
        print(f"{f.test}: {f.result}")
    print(f"Wrote the tool section to {report.relative_to(REPO_ROOT)}.")
    print(
        json.dumps({"calls": len(calls), "c3ToolSpans": c3_tools, "gateway": gateway})
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
