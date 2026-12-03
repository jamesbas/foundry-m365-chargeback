"""Tests for scripts 50, 51 and 80 (BUILD-SPEC 9.2, 9.3, 11.4). Pure functions only."""

from __future__ import annotations

import importlib.util
import json
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent
NOW = datetime(2026, 12, 2, tzinfo=UTC)


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        name.replace("-", "_"), SCRIPTS / f"{name}.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ref = _load("50-load-reference-data")
usage = _load("51-import-agents-usage-csv")
export = _load("80-export-chargeback")


def _priced(**overrides: object) -> dict:
    model = {
        "modelPrefix": "gpt-4.1",
        "deploymentType": "GlobalStandard",
        "inputPer1M": 2.0,
        "cachedInputPer1M": 0.5,
        "outputPer1M": 8.0,
        "effectiveFrom": "2025-04-01",
        "source": "fixture",
        **overrides,
    }
    return {"currency": "USD", "ptuOutputWeight": None, "models": [model]}


def test_committed_pricing_file_is_refused_because_prices_are_null() -> None:
    committed = json.loads(
        (SCRIPTS.parent / "config" / "model-pricing.json").read_text(encoding="utf-8")
    )
    with pytest.raises(SystemExit, match="inputPer1M is null.*never invents a price"):
        ref.pricing_rows(committed, NOW)


def test_filled_prices_become_pricing_rows() -> None:
    (row,) = ref.pricing_rows(_priced(), NOW)
    assert row["ModelPrefix"] == "gpt-4.1" and row["Currency"] == "USD"
    assert (row["InputPer1M"], row["CachedInputPer1M"], row["OutputPer1M"]) == (
        2.0,
        0.5,
        8.0,
    )


@pytest.mark.parametrize("bad", [-1, "2", True])
def test_prices_must_be_non_negative_numbers(bad: object) -> None:
    with pytest.raises(SystemExit, match="non-negative number"):
        ref.pricing_rows(_priced(outputPer1M=bad), NOW)


def test_ptu_needs_an_output_weight() -> None:
    with pytest.raises(SystemExit, match="ptuOutputWeight"):
        ref.pricing_rows(_priced(deploymentType="ProvisionedManaged"), NOW)


def test_local_pricing_file_is_preferred(tmp_path: Path) -> None:
    assert ref.default_pricing_path(tmp_path).name == "model-pricing.json"
    (tmp_path / "model-pricing.local.json").write_text("{}", encoding="utf-8")
    assert ref.default_pricing_path(tmp_path).name == "model-pricing.local.json"


def test_directory_rows_need_an_id_and_example_file_loads() -> None:
    example = json.loads(
        (SCRIPTS.parent / "config" / "cost-centers.example.json").read_text(
            encoding="utf-8"
        )
    )
    rows = ref.directory_rows(example, NOW)
    assert {r["Source"] for r in rows} == {"file"} and rows[0][
        "CostCenter"
    ] == "CC-1001"
    with pytest.raises(SystemExit, match="userId or userUpn"):
        ref.directory_rows({"users": [{"costCenter": "x"}]}, NOW)


def test_catalog_rows_keep_catalog_columns_only() -> None:
    rows = ref.catalog_rows(
        [
            {"FoundryAgentName": "a", "TitleId": "T_1", "Extra": "x"},
            {"DisplayName": "no name"},
        ],
        NOW,
    )
    assert len(rows) == 1 and rows[0]["TitleId"] == "T_1" and "Extra" not in rows[0]


def test_usage_report_headers_map_and_rows_keep_raw_data() -> None:
    headers = [
        "Report Refresh Date",
        "User Principal Name",
        "Agent Name",
        "Activity Count",
        "Something New",
    ]
    mapping, unmapped = usage.map_headers(headers)
    assert mapping["UserUpn"] == "User Principal Name" and unmapped == ["Something New"]
    record = dict(
        zip(headers, ["2026-11-30", "a@example.com", "Demo", "7", "x"], strict=True)
    )
    (row,) = usage.to_rows([record], mapping, NOW)
    assert row["ActivityCount"] == 7 and row["ReportRefreshDate"].startswith(
        "2026-11-30"
    )
    assert row["RawRow"] == record


def test_documented_users_and_agent_details_columns_map() -> None:
    headers = [
        "Agent ID",
        "Agent name",
        "Creator type",
        "Username",
        "Responses sent to users",
        "Last activity date (UTC)",
    ]
    mapping, unmapped = usage.map_headers(headers)
    assert unmapped == ["Creator type"]
    assert mapping["UserUpn"] == "Username"
    assert mapping["ActivityCount"] == "Responses sent to users"
    assert mapping["LastActivityDate"] == "Last activity date (UTC)"
    record = dict(
        zip(headers, ["T_1", "Demo", "Your org", "a@x", "3", "2026-12-01"], strict=True)
    )
    (row,) = usage.to_rows([record], mapping, NOW, report_period="30")
    assert row["ReportPeriod"] == "30" and row["ReportRefreshDate"] == NOW.isoformat()
    assert row["ActivityCount"] == 3 and row["AgentId"] == "T_1"


def test_long_context_prices_load_and_null_threshold_is_reported() -> None:
    pricing = _priced(
        modelPrefix="gpt-6.2-sol",
        longContext={
            "thresholdInputTokens": None,
            "inputPer1M": 4.0,
            "cachedInputPer1M": 0.2,
            "outputPer1M": 15.0,
        },
    )
    (row,) = ref.pricing_rows(pricing, NOW)
    assert row["LongContextThreshold"] is None
    assert (
        row["LongInputPer1M"],
        row["LongCachedInputPer1M"],
        row["LongOutputPer1M"],
    ) == (
        4.0,
        0.2,
        15.0,
    )
    assert ref.unapplied_long_context(pricing) == ["gpt-6.2-sol"]
    (base,) = ref.pricing_rows(_priced(), NOW)
    assert base["LongContextThreshold"] is None and base["LongInputPer1M"] is None


@pytest.mark.parametrize(
    ("long_context", "message"),
    [
        (
            {
                "thresholdInputTokens": 0,
                "inputPer1M": 1,
                "cachedInputPer1M": 1,
                "outputPer1M": 1,
            },
            "positive integer",
        ),
        (
            {
                "thresholdInputTokens": 10,
                "inputPer1M": None,
                "cachedInputPer1M": 1,
                "outputPer1M": 1,
            },
            "longContext.inputPer1M is null",
        ),
        ("yes", "must be an object"),
    ],
)
def test_long_context_block_is_validated(long_context: object, message: str) -> None:
    with pytest.raises(SystemExit, match=message):
        ref.pricing_rows(_priced(longContext=long_context), NOW)


def test_month_range_and_queries_cover_exactly_one_month() -> None:
    assert export.month_range("2026-12") == (
        datetime(2026, 12, 1, tzinfo=UTC),
        datetime(2027, 1, 1, tzinfo=UTC),
    )
    chargeback, showback = export.queries(*export.month_range("2026-11"), 120, 30)
    assert (
        "fn_Chargeback(datetime(2026-11-01T00:00:00Z), datetime(2026-12-01T00:00:00Z) - 1tick, 120, 30)"
        in chargeback
    )
    assert showback.startswith(
        "fn_Showback(datetime(2026-11-01T00:00:00Z), datetime(2026-12-01T00:00:00Z) - 1tick)"
    )
