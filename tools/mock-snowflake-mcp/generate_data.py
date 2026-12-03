"""Generate the synthetic CSVs in data/ with a fixed random seed (BUILD-SPEC 6.9). Synthetic data only.

A small workforce-operations set: 5 regions, 90 days of daily contact volume and the staffing
plan. No real customer data, ever. Run from anywhere:
    python tools/mock-snowflake-mcp/generate_data.py
The output is deterministic, so the committed CSVs only change when this script changes.
"""

from __future__ import annotations

import csv
import random
from datetime import date, timedelta
from pathlib import Path

SEED = 20261203
DAYS = 90
START = date(2026, 9, 1)
DATA = Path(__file__).resolve().parent / "data"
REGIONS = [
    ("R1", "North", "America/New_York"),
    ("R2", "South", "America/Chicago"),
    ("R3", "East", "Europe/London"),
    ("R4", "West", "America/Los_Angeles"),
    ("R5", "Central", "Europe/Berlin"),
]


def generate() -> dict[str, list[dict[str, object]]]:
    rng = random.Random(SEED)
    regions = [
        {"region_id": r, "region_name": n, "timezone": tz} for r, n, tz in REGIONS
    ]
    volume, staffing = [], []
    for day in range(DAYS):
        d = START + timedelta(days=day)
        weekend = d.weekday() >= 5
        for region_id, _, _ in REGIONS:
            base = rng.randint(600, 1400) // (2 if weekend else 1)
            offered = base + rng.randint(-50, 50)
            abandoned = int(offered * rng.uniform(0.02, 0.12))
            volume.append(
                {
                    "contact_date": d.isoformat(),
                    "region_id": region_id,
                    "contacts_offered": offered,
                    "contacts_handled": offered - abandoned,
                    "contacts_abandoned": abandoned,
                    "avg_handle_time_sec": rng.randint(240, 540),
                }
            )
            planned = max(4, offered // 40)
            staffing.append(
                {
                    "plan_date": d.isoformat(),
                    "region_id": region_id,
                    "planned_agents": planned,
                    "actual_agents": max(1, planned + rng.randint(-4, 2)),
                }
            )
    return {"regions": regions, "contact_volume": volume, "staffing_plan": staffing}


def write(tables: dict[str, list[dict[str, object]]], folder: Path = DATA) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, rows in tables.items():
        with (folder / f"{name}.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(
                handle, fieldnames=list(rows[0]), lineterminator="\n"
            )
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    tables = generate()
    write(tables)
    print(
        ", ".join(f"{name}: {len(rows)} rows" for name, rows in tables.items())
        + f" (seed {SEED})."
    )
