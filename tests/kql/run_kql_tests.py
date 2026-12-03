"""Run the KQL fixture tests (BUILD-SPEC 10, 15) and the saved-function smoke run.

Fixture tests (default): every tests/kql/test_*.kql file runs in a Log Analytics workspace, with
no real data. The harness builds one query per file:

1. empty datatable() stand-ins for every table the functions read, except the ones the test
   defines itself, so a test never reads real data;
2. the test's own fixture lets (the part before the //#FUNCTIONS marker);
3. every kql/fn_*.kql function inlined as a let, in kql/functions.json order, so the test runs
   the repo's code rather than the deployed copies;
4. the test's assertion query (after the marker), which returns rows of
   Check:string, Passed:bool, Detail:string.

Smoke run (--smoke): calls each deployed saved function in the workspace over the last 7 days
and reports errors (BUILD-SPEC 16, M7 "done when").

Workbook run (--workbook): runs every query in workbooks/chargeback.workbook.json (tiles,
charts, grids and parameter dropdowns) with default parameter values, against the deployed
functions and real data (BUILD-SPEC 16, M8).

Usage:
    python tests/kql/run_kql_tests.py [--workspace-id <customer ID>] [--smoke | --workbook] [--only <name>]

The workspace ID defaults to LOG_ANALYTICS_WORKSPACE_CUSTOMER_ID from `azd env get-values`.
Needs Log Analytics Reader on the workspace. Query access is open (private link scope query mode
"Open"), so this runs from the laptop or CI.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
KQL_DIR = REPO_ROOT / "kql"
TEST_DIR = Path(__file__).resolve().parent
MARKER = "//#FUNCTIONS"

# Columns the functions read from each table (BUILD-SPEC 9.2 and the workspace App* tables).
TABLE_SCHEMAS: dict[str, str] = {
    "AppDependencies": (
        "TimeGenerated:datetime, Id:string, OperationId:string, Name:string, AppRoleName:string,"
        " DurationMs:real, Success:bool, Properties:dynamic"
    ),
    "AppRequests": (
        "TimeGenerated:datetime, Id:string, OperationId:string, Name:string, AppRoleName:string,"
        " DurationMs:real, Success:bool, Properties:dynamic"
    ),
    "CopilotAudit_CL": (
        "TimeGenerated:datetime, RecordId:string, Operation:string, RecordType:string,"
        " UserId:string, UserUpn:string, AgentId:string, AgentName:string, AgentVersion:string,"
        " AppIdentity:string, AppHost:string, ThreadId:string, ClientRegion:string,"
        " RawAuditData:dynamic"
    ),
    "AgentCatalog_CL": (
        "TimeGenerated:datetime, FoundryAgentName:string, FoundryAgentVersion:string,"
        " DisplayName:string, M365AppId:string, BotId:string, TitleId:string,"
        " PublishScope:string, OwnerCostCenter:string, Owner:string, ProjectName:string"
    ),
    "ModelPricing_CL": (
        "TimeGenerated:datetime, ModelPrefix:string, DeploymentType:string, InputPer1M:real,"
        " CachedInputPer1M:real, OutputPer1M:real, Currency:string, EffectiveFrom:datetime,"
        " Source:string, LongContextThreshold:long, LongInputPer1M:real,"
        " LongCachedInputPer1M:real, LongOutputPer1M:real"
    ),
    "UserDirectory_CL": (
        "TimeGenerated:datetime, UserId:string, UserUpn:string, Department:string,"
        " CostCenter:string, Source:string"
    ),
}


def load_functions(kql_dir: Path = KQL_DIR) -> list[dict[str, str]]:
    manifest = json.loads((kql_dir / "functions.json").read_text(encoding="utf-8"))
    functions = []
    for entry in manifest["functions"]:
        body = (kql_dir / f"{entry['name']}.kql").read_text(encoding="utf-8").strip()
        functions.append(
            {"name": entry["name"], "parameters": entry["parameters"], "body": body}
        )
    return functions


FIXTURE_PREFIX = "fixture_"


def _rename_calls(text: str, names: list[str]) -> str:
    """Point every call of a repo function at its inlined fixture copy.

    A let with the same name as a deployed saved function fails semantic analysis (SEM0001, seen
    in M7), so the inlined copies get a prefix and the tests can never reach the deployed ones.
    """
    pattern = re.compile(r"\b(" + "|".join(map(re.escape, names)) + r")\b")
    return pattern.sub(lambda m: FIXTURE_PREFIX + m.group(1), text) if names else text


def function_lets(functions: list[dict[str, str]]) -> str:
    names = [f["name"] for f in functions]
    return "\n".join(
        f"let {FIXTURE_PREFIX}{f['name']} = ({f['parameters']}) {{\n"
        f"{_rename_calls(f['body'], names)}\n}};"
        for f in functions
    )


def defined_tables(fixture: str) -> set[str]:
    return {
        name
        for name in TABLE_SCHEMAS
        if re.search(rf"^\s*let\s+{name}\s*=", fixture, re.MULTILINE)
    }


def build_query(test_text: str, functions: list[dict[str, str]]) -> str:
    if MARKER not in test_text:
        raise ValueError(f"test file has no {MARKER} marker")
    fixture, assertions = test_text.split(MARKER, 1)
    defaults = "\n".join(
        f"let {name} = datatable({schema})[];"
        for name, schema in TABLE_SCHEMAS.items()
        if name not in defined_tables(fixture)
    )
    names = [f["name"] for f in functions]
    return "\n".join(
        [
            defaults,
            fixture.strip(),
            function_lets(functions),
            _rename_calls(assertions.strip(), names),
        ]
    )


def smoke_queries(functions: list[dict[str, str]]) -> dict[str, str]:
    args = {
        "": "",
        "start:datetime, end:datetime": "ago(7d), now()",
        "start:datetime, end:datetime, windowSec:int, skewSec:int": "ago(7d), now(), 120, 0",
    }
    return {
        f["name"]: f"{f['name']}({args[f['parameters']]}) | take 5" for f in functions
    }


WORKBOOK = REPO_ROOT / "workbooks" / "chargeback.workbook.json"
# Default parameter values used to run the workbook's queries outside the portal.
WORKBOOK_DEFAULTS = {
    "{TimeRange:start}": "ago(7d)",
    "{TimeRange:end}": "now()",
    "{WindowSec}": "120",
    "{SkewSec}": "0",
    "{Agent}": "'*'",
    "{CostCenter}": "'*'",
    "{MinConfidence}": "none",
    "{PtuMonthlyCost}": "0",
    "{PtuOutputWeight}": "1",
    "{Conversation}": "",
}


def workbook_queries(workbook: dict[str, Any]) -> dict[str, str]:
    """Every query in the workbook (items and parameter dropdowns) with default parameter values."""
    found: dict[str, str] = {}

    def walk(items: list[dict[str, Any]]) -> None:
        for item in items:
            content = item.get("content", {})
            if item.get("type") == 3:
                found[item["name"]] = content["query"]
            for param in content.get("parameters", []):
                if "query" in param:
                    found[f"parameter {param['name']}"] = param["query"]
            walk(content.get("items", []))

    walk(workbook["items"])
    resolved = {}
    for name, query in found.items():
        for token, value in WORKBOOK_DEFAULTS.items():
            query = query.replace(token, value)
        leftover = re.findall(r"\{[A-Za-z]+(?::\w+)?\}", query)
        if leftover:
            raise ValueError(
                f"{name}: no default for {', '.join(sorted(set(leftover)))}"
            )
        resolved[name] = query
    return resolved


def _workspace_id(value: str | None) -> str:
    if value:
        return value
    out = subprocess.run(
        ["azd", "env", "get-value", "LOG_ANALYTICS_WORKSPACE_CUSTOMER_ID"],
        capture_output=True,
        text=True,
        shell=sys.platform == "win32",
        check=False,
    )
    if out.returncode != 0 or not out.stdout.strip():
        raise SystemExit(
            "Pass --workspace-id or select an azd environment with a provisioned workspace."
        )
    return out.stdout.strip()


def _run(
    client: Any, workspace_id: str, query: str
) -> tuple[list[dict[str, Any]], str]:
    from azure.monitor.query import LogsQueryStatus

    result = client.query_workspace(workspace_id, query, timespan=None)
    if result.status != LogsQueryStatus.SUCCESS:
        error = getattr(result, "partial_error", None)
        return [], f"partial result: {getattr(error, 'message', error)}"
    table = result.tables[0]
    return [dict(zip(table.columns, row, strict=True)) for row in table.rows], ""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the KQL fixture tests or the smoke run."
    )
    parser.add_argument("--workspace-id", help="Log Analytics workspace (customer) ID.")
    parser.add_argument(
        "--smoke",
        action="store_true",
        help="Call each deployed saved function instead.",
    )
    parser.add_argument(
        "--workbook",
        action="store_true",
        help="Run every workbook query with default parameter values instead.",
    )
    parser.add_argument(
        "--only", help="Run one test file (stem), function (smoke) or query (workbook)."
    )
    args = parser.parse_args(argv)

    from azure.core.exceptions import HttpResponseError
    from azure.identity import DefaultAzureCredential
    from azure.monitor.query import LogsQueryClient

    workspace_id = _workspace_id(args.workspace_id)
    client = LogsQueryClient(
        DefaultAzureCredential(exclude_managed_identity_credential=True)
    )
    functions = load_functions()
    failures = 0

    if args.smoke or args.workbook:
        queries = (
            workbook_queries(json.loads(WORKBOOK.read_text(encoding="utf-8")))
            if args.workbook
            else smoke_queries(functions)
        )
        for name, query in queries.items():
            if args.only and name != args.only:
                continue
            try:
                rows, problem = _run(client, workspace_id, query)
            except HttpResponseError as exc:
                rows, problem = (
                    [],
                    exc.message.splitlines()[0] if exc.message else str(exc),
                )
            failures += bool(problem)
            print(
                f"{'FAIL' if problem else 'ok  '} {name}: {problem or f'{len(rows)} row(s)'}"
            )
        print(f"\n{len(queries) - failures} query(ies) ran, {failures} failed.")
        return 1 if failures else 0

    tests = sorted(TEST_DIR.glob("test_*.kql"))
    for path in tests:
        if args.only and path.stem != args.only:
            continue
        query = build_query(path.read_text(encoding="utf-8"), functions)
        try:
            rows, problem = _run(client, workspace_id, query)
        except HttpResponseError as exc:
            rows, problem = [], exc.message or str(exc)
        if problem:
            failures += 1
            print(f"FAIL {path.name}: {problem}")
            continue
        if not rows:
            failures += 1
            print(f"FAIL {path.name}: no check rows returned")
            continue
        for row in rows:
            ok = row.get("Passed") is True
            failures += not ok
            print(
                f"{'ok  ' if ok else 'FAIL'} {path.stem}: {row.get('Check')} ({row.get('Detail')})"
            )
    print(f"\n{'All checks passed.' if not failures else f'{failures} failure(s).'}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
