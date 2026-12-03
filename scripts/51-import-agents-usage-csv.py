"""Import the Microsoft 365 Agents usage report CSV into AgentsUsageReport_CL (C2, optional).

Run from anywhere, after exporting the report from the Microsoft 365 admin center
(Reports > Usage > Microsoft Copilot > Agents, "Users and agent details" table):
    python scripts/51-import-agents-usage-csv.py --file <report>.csv --report-period 30

Column names follow the report's documented "Users and agent details" table (Learn: "Microsoft
Copilot Agents usage report"): Agent ID, Agent name, Creator type, Username, Responses sent to
users, Last activity date (UTC). The report has no refresh-date or period column, so the period
comes from --report-period and the refresh date is the import date. Older spellings are still
accepted; every header that isn't mapped is printed, and the whole row is kept in RawRow.
Usernames are hidden by default in usage reports (a Global Administrator setting): rows then
carry an anonymized value in UserUpn.
Prints counts and header names only, never user details.
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

# Planned column -> normalized header spellings (lowercase letters and digits only). The first
# spelling of each is the documented report column.
HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "ReportRefreshDate": ("reportrefreshdate",),
    "ReportPeriod": ("reportperiod",),
    "UserUpn": ("username", "userprincipalname", "userupn", "upn"),
    "AgentName": ("agentname", "name"),
    "AgentId": ("agentid", "id", "appid"),
    "LastActivityDate": ("lastactivitydateutc", "lastactivitydate"),
    "ActivityCount": (
        "responsessenttousers",
        "activitycount",
        "count",
        "interactions",
        "interactioncount",
    ),
}
# Not in the documented report: filled from --report-period and the import date.
DERIVED_COLUMNS = ("ReportRefreshDate", "ReportPeriod")
DATE_COLUMNS = ("ReportRefreshDate", "LastActivityDate")


def _normalize(header: str) -> str:
    return re.sub(r"[^a-z0-9]", "", header.lower())


def map_headers(headers: list[str]) -> tuple[dict[str, str], list[str]]:
    """Return (planned column -> CSV header, unmapped headers)."""
    mapping: dict[str, str] = {}
    for header in headers:
        key = _normalize(header)
        for column, aliases in HEADER_ALIASES.items():
            if column not in mapping and key in aliases:
                mapping[column] = header
                break
    used = set(mapping.values())
    return mapping, [h for h in headers if h not in used]


def _date(value: str) -> str | None:
    value = (value or "").strip()
    if not value:
        return None
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(value, fmt).replace(tzinfo=UTC).isoformat()
        except ValueError:
            continue
    return None


def _int(value: str) -> int | None:
    try:
        return int(float((value or "").strip()))
    except ValueError:
        return None


def to_rows(
    records: list[dict[str, str]],
    mapping: dict[str, str],
    now: datetime,
    report_period: str = "",
) -> list[dict[str, Any]]:
    rows = []
    for record in records:
        row: dict[str, Any] = {
            "TimeGenerated": now.isoformat(),
            "ReportRefreshDate": now.isoformat(),
            "ReportPeriod": report_period,
            "RawRow": record,
        }
        for column, header in mapping.items():
            value = record.get(header, "")
            if column in DATE_COLUMNS:
                row[column] = _date(value)
            elif column == "ActivityCount":
                row[column] = _int(value)
            else:
                row[column] = value
        rows.append(row)
    return rows


def main(argv: list[str] | None = None, credential: Any | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Import the Agents usage report CSV (C2)."
    )
    parser.add_argument(
        "--file",
        type=Path,
        required=True,
        help="CSV exported from the Microsoft 365 admin center.",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Map and count rows without uploading."
    )
    parser.add_argument(
        "--report-period",
        default="",
        help="Period selected in the admin center when exporting, in days (7 or 30).",
    )
    args = parser.parse_args(argv)

    with args.file.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        records = list(reader)
        headers = reader.fieldnames or []
    mapping, unmapped = map_headers(headers)
    missing = [
        c for c in HEADER_ALIASES if c not in mapping and c not in DERIVED_COLUMNS
    ]
    if missing:
        print(
            f"Columns not found (left empty; the row is kept in RawRow): {', '.join(missing)}."
        )
    if unmapped:
        print(f"Headers not mapped (kept in RawRow only): {', '.join(unmapped)}.")
    rows = to_rows(records, mapping, datetime.now(UTC), args.report_period)
    if args.dry_run:
        print(f"Dry run: {len(rows)} row(s) mapped, nothing uploaded.")
        return 0

    from lib.ingest import upload_rows

    count = upload_rows("Custom-AgentsUsageReport_CL", rows, credential=credential)
    print(f"Loaded {count} row(s) into AgentsUsageReport_CL from {args.file.name}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
