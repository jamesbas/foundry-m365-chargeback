"""Export a month of chargeback rows to CSV for FinOps (BUILD-SPEC 11.4).

Run from anywhere (workspace query access is open):
    python scripts/80-export-chargeback.py [--month YYYY-MM] [--window-sec 120] [--skew-sec 0]

Runs fn_Chargeback for the month with the Azure Monitor Query SDK and writes
out/chargeback-<yyyy-MM>.csv, including AttributionMethod and Confidence. It also runs
fn_Showback for the same range and checks the totals invariant (check R2): the exported cost
and tokens must equal showback, within rounding. Exits 1 if they don't.
"""

from __future__ import annotations

import argparse
import csv
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib.azd_env import get_azd_env, require

REPO_ROOT = Path(__file__).resolve().parent.parent
COLUMNS = (
    "Day",
    "CostCenter",
    "UserKey",
    "UserUpn",
    "AgentName",
    "Model",
    "AttributionMethod",
    "Confidence",
    "ModelCalls",
    "InputTokens",
    "OutputTokens",
    "CachedInputTokens",
    "TotalTokens",
    "Cost",
)
TOLERANCE = 1e-6


def month_range(month: str) -> tuple[datetime, datetime]:
    """[first instant of the month, first instant of the next month) in UTC."""
    start = datetime.strptime(month, "%Y-%m").replace(tzinfo=UTC)
    end = (
        start.replace(year=start.year + 1, month=1)
        if start.month == 12
        else start.replace(month=start.month + 1)
    )
    return start, end


def queries(
    start: datetime, end: datetime, window_sec: int, skew_sec: int
) -> tuple[str, str]:
    # fn_* use "between (start .. end)", which is inclusive: stop one tick before the next month.
    args = f"datetime({start:%Y-%m-%dT%H:%M:%SZ}), datetime({end:%Y-%m-%dT%H:%M:%SZ}) - 1tick"
    chargeback = (
        f"fn_Chargeback({args}, {window_sec}, {skew_sec})"
        " | order by Day asc, CostCenter asc, UserKey asc, AgentName asc, Model asc"
    )
    showback = f"fn_Showback({args}) | summarize Cost = sum(Cost), TotalTokens = sum(TotalTokens), Rows = count()"
    return chargeback, showback


def totals(rows: list[dict[str, Any]]) -> tuple[float, float]:
    return (
        sum(float(r.get("Cost") or 0) for r in rows),
        sum(float(r.get("TotalTokens") or 0) for r in rows),
    )


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            out = dict(row)
            if isinstance(out.get("Day"), datetime):
                out["Day"] = out["Day"].date().isoformat()
            # Display rounding only; the R2 check uses the unrounded totals.
            if isinstance(out.get("Cost"), float):
                out["Cost"] = round(out["Cost"], 10)
            writer.writerow(out)


def main(argv: list[str] | None = None, credential: Any | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Export a month of chargeback rows to CSV."
    )
    parser.add_argument(
        "--month",
        default=datetime.now(UTC).strftime("%Y-%m"),
        help="YYYY-MM (default: this month).",
    )
    parser.add_argument(
        "--window-sec", type=int, default=120, help="Fix 3 window (default 120)."
    )
    parser.add_argument(
        "--skew-sec", type=int, default=0, help="Fix 3 skew from test T3 (default 0)."
    )
    parser.add_argument(
        "--workspace-id",
        help="Workspace customer ID (default: LOG_ANALYTICS_WORKSPACE_CUSTOMER_ID).",
    )
    parser.add_argument(
        "--environment", help="azd environment name (default: the selected one)."
    )
    args = parser.parse_args(argv)

    from lib.loganalytics import query_rows

    workspace_id = (
        args.workspace_id
        or require(
            get_azd_env(args.environment), ["LOG_ANALYTICS_WORKSPACE_CUSTOMER_ID"]
        )["LOG_ANALYTICS_WORKSPACE_CUSTOMER_ID"]
    )
    start, end = month_range(args.month)
    chargeback_query, showback_query = queries(
        start, end, args.window_sec, args.skew_sec
    )

    rows = query_rows(workspace_id, chargeback_query, credential)
    path = REPO_ROOT / "out" / f"chargeback-{args.month}.csv"
    write_csv(path, rows)
    cost, tokens = totals(rows)
    show = query_rows(workspace_id, showback_query, credential)[0]
    show_cost, show_tokens = float(show["Cost"] or 0), float(show["TotalTokens"] or 0)

    print(f"Wrote {len(rows)} row(s) to out/{path.name}.")
    print(
        f"Chargeback: cost {cost:.6f}, tokens {tokens:.0f}. Showback: cost {show_cost:.6f}, tokens {show_tokens:.0f}."
    )
    if abs(cost - show_cost) > TOLERANCE or abs(tokens - show_tokens) > TOLERANCE * max(
        1.0, show_tokens
    ):
        print("R2 failed: the export doesn't match showback for the same range.")
        return 1
    print("R2 passed: the export matches showback.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
