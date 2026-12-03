"""Offline checks for the KQL functions and the fixture harness (BUILD-SPEC 10, 15).

These run in the python CI job; the fixture tests themselves need a workspace (kql-tests.yml or
`python tests/kql/run_kql_tests.py`).
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import run_kql_tests as harness

REPO = harness.REPO_ROOT
BICEP = (REPO / "infra" / "modules" / "kql-functions.bicep").read_text(encoding="utf-8")


def test_manifest_bicep_and_files_list_the_same_functions() -> None:
    names = [f["name"] for f in harness.load_functions()]
    files = sorted(p.stem for p in harness.KQL_DIR.glob("fn_*.kql"))
    in_bicep = re.findall(
        r"^\s*(fn_\w+): loadTextContent\('\.\./\.\./kql/(fn_\w+)\.kql'\)",
        BICEP,
        re.MULTILINE,
    )
    assert sorted(names) == files
    assert sorted(alias for alias, _ in in_bicep) == files
    assert all(alias == file for alias, file in in_bicep)


def test_every_function_starts_with_a_header_naming_itself() -> None:
    for f in harness.load_functions():
        first = f["body"].splitlines()[0]
        assert first.startswith(f"// {f['name']}("), f["name"]


def test_functions_only_call_functions_defined_before_them() -> None:
    names = [f["name"] for f in harness.load_functions()]
    for i, f in enumerate(harness.load_functions()):
        called = set(re.findall(r"\b(fn_\w+)\(", f["body"])) - {f["name"]}
        assert called <= set(names[:i]), f"{f['name']} calls {called - set(names[:i])}"


def test_query_assembly_stubs_tables_and_renames_inlined_functions() -> None:
    test = "let AppDependencies = datatable(x:int)[1];\n//#FUNCTIONS\nfn_A() | take 1"
    functions = [
        {"name": "fn_A", "parameters": "", "body": "AppDependencies"},
        {"name": "fn_AB", "parameters": "", "body": "fn_A() | take 2"},
    ]
    query = harness.build_query(test, functions)
    assert "let AppDependencies = datatable(TimeGenerated" not in query
    assert "let CopilotAudit_CL = datatable(TimeGenerated" in query
    fixture_at = query.index("let AppDependencies = datatable(x:int)")
    assert fixture_at < query.index("let fixture_fn_A = () {")
    # Inlined copies are renamed everywhere, so tests never reach the deployed saved functions.
    assert "let fixture_fn_AB = () {\nfixture_fn_A() | take 2" in query
    assert query.rstrip().endswith("fixture_fn_A() | take 1")


def test_every_fixture_test_has_the_marker() -> None:
    tests = sorted(harness.TEST_DIR.glob("test_*.kql"))
    assert len(tests) >= 4
    assert all(harness.MARKER in t.read_text(encoding="utf-8") for t in tests)


def test_workbook_has_the_spec_tabs_parameters_and_resolvable_queries() -> None:
    workbook = json.loads(harness.WORKBOOK.read_text(encoding="utf-8"))
    tabs = next(i for i in workbook["items"] if i.get("type") == 11)
    labels = [link["linkLabel"] for link in tabs["content"]["links"]]
    assert labels == [
        "Overview",
        "Showback",
        "Chargeback",
        "Attribution quality",
        "Audit activity",
        "Tool calls",
        "Trace explorer",
    ]
    params = next(i for i in workbook["items"] if i.get("type") == 9)
    names = [p["name"] for p in params["content"]["parameters"]]
    assert names == [
        "TimeRange",
        "WindowSec",
        "SkewSec",
        "Agent",
        "CostCenter",
        "MinConfidence",
    ]
    queries = harness.workbook_queries(workbook)
    assert len(queries) >= 15
    assert workbook["fallbackResourceIds"] == ["__WORKSPACE_ID__"]
