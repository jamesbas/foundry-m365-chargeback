"""In-memory SQLite "warehouse" over the synthetic CSVs, with a read-only guard (BUILD-SPEC 6.9).

- sql_execute allows exactly one SELECT (or WITH ... SELECT) statement, at most MAX_ROWS rows and
  QUERY_TIMEOUT_SEC seconds. A text check rejects anything else up front; an SQLite authorizer
  denies every write, ATTACH and PRAGMA, so the guard doesn't rely on the text check alone.
- cortex_analyst_query maps a question to one of a few canned intents by keyword.
Synthetic data only.
"""

from __future__ import annotations

import csv
import re
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
MAX_ROWS = 100
ANALYST_ROWS = 50
QUERY_TIMEOUT_SEC = 5.0
SYNTHETIC_NOTE = "synthetic data generated for the demo; not real business data"

_FORBIDDEN = re.compile(
    r"\b(insert|update|delete|replace|drop|create|alter|attach|detach|pragma|vacuum|reindex|analyze|begin|commit|rollback|savepoint|release)\b",
    re.IGNORECASE,
)
_ALLOWED_ACTIONS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_FUNCTION,
    getattr(sqlite3, "SQLITE_RECURSIVE", 33),
}


class QueryRejected(ValueError):
    """The statement isn't a single read-only SELECT."""


def check_select(statement: str) -> str:
    """Return the statement without a trailing semicolon, or raise QueryRejected."""
    text = (statement or "").strip()
    if text.endswith(";"):
        text = text[:-1].rstrip()
    if not text:
        raise QueryRejected("Empty statement.")
    if ";" in text:
        raise QueryRejected("Only one statement is allowed.")
    if not re.match(r"^(select|with)\b", text, re.IGNORECASE):
        raise QueryRejected("Only SELECT statements are allowed.")
    if _FORBIDDEN.search(text):
        raise QueryRejected("The statement contains a keyword that isn't allowed.")
    return text


def _authorizer(action: int, *_: Any) -> int:
    return sqlite3.SQLITE_OK if action in _ALLOWED_ACTIONS else sqlite3.SQLITE_DENY


@dataclass(frozen=True)
class Intent:
    name: str
    keywords: tuple[str, ...]
    question: str
    sql: str


INTENTS = (
    Intent(
        "contacts_by_region",
        ("most contacts", "contacts by region", "busiest region", "volume by region"),
        "Which region had the most contacts last month?",
        "SELECT r.region_name, SUM(v.contacts_offered) AS contacts "
        "FROM contact_volume v JOIN regions r USING (region_id) "
        "WHERE v.contact_date >= date((SELECT MAX(contact_date) FROM contact_volume), '-30 day') "
        "GROUP BY r.region_name ORDER BY contacts DESC",
    ),
    Intent(
        "abandonment_rate",
        ("abandon", "abandonment"),
        "What was the abandonment rate by region last week?",
        "SELECT r.region_name, ROUND(100.0 * SUM(v.contacts_abandoned) / SUM(v.contacts_offered), 1) AS abandonment_pct "
        "FROM contact_volume v JOIN regions r USING (region_id) "
        "WHERE v.contact_date >= date((SELECT MAX(contact_date) FROM contact_volume), '-7 day') "
        "GROUP BY r.region_name ORDER BY abandonment_pct DESC",
    ),
    Intent(
        "staffing_gap",
        ("staffing", "understaffed", "planned agents", "staff gap"),
        "Where were we most understaffed against the plan?",
        "SELECT r.region_name, SUM(s.planned_agents - s.actual_agents) AS agent_days_short "
        "FROM staffing_plan s JOIN regions r USING (region_id) "
        "GROUP BY r.region_name ORDER BY agent_days_short DESC",
    ),
    Intent(
        "handle_time",
        ("handle time", "aht"),
        "What is the average handle time by region?",
        "SELECT r.region_name, ROUND(AVG(v.avg_handle_time_sec), 0) AS avg_handle_time_sec "
        "FROM contact_volume v JOIN regions r USING (region_id) "
        "GROUP BY r.region_name ORDER BY avg_handle_time_sec DESC",
    ),
    Intent(
        "busiest_day",
        ("busiest day", "peak day", "highest day"),
        "What was the busiest day overall?",
        "SELECT contact_date, SUM(contacts_offered) AS contacts FROM contact_volume "
        "GROUP BY contact_date ORDER BY contacts DESC LIMIT 5",
    ),
    Intent(
        "weekly_trend",
        ("trend", "weekly", "per week", "by week"),
        "How did weekly contact volume trend?",
        "SELECT strftime('%Y-%W', contact_date) AS week, SUM(contacts_offered) AS contacts "
        "FROM contact_volume GROUP BY week ORDER BY week",
    ),
)


def match_intent(question: str) -> Intent | None:
    text = (question or "").lower()
    for intent in INTENTS:
        if any(k in text for k in intent.keywords):
            return intent
    return None


class Warehouse:
    """The synthetic tables in an in-memory SQLite database."""

    def __init__(self, data_dir: Path = DATA_DIR) -> None:
        self._conn = sqlite3.connect(":memory:", check_same_thread=False)
        for path in sorted(data_dir.glob("*.csv")):
            with path.open(encoding="utf-8", newline="") as handle:
                rows = list(csv.DictReader(handle))
            columns = list(rows[0])
            self._conn.execute(f"CREATE TABLE {path.stem} ({', '.join(columns)})")
            self._conn.executemany(
                f"INSERT INTO {path.stem} VALUES ({', '.join('?' for _ in columns)})",
                [[_value(r[c]) for c in columns] for r in rows],
            )
        self._conn.commit()
        self._conn.set_authorizer(_authorizer)

    def tables(self) -> dict[str, list[str]]:
        self._conn.set_authorizer(None)
        try:
            names = [
                r[0]
                for r in self._conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
                )
            ]
            return {
                n: [c[1] for c in self._conn.execute(f"PRAGMA table_info({n})")]
                for n in names
            }
        finally:
            self._conn.set_authorizer(_authorizer)

    def select(
        self,
        statement: str,
        max_rows: int = MAX_ROWS,
        timeout_sec: float = QUERY_TIMEOUT_SEC,
    ) -> tuple[list[dict[str, Any]], bool]:
        """Run one read-only SELECT. Returns (rows, truncated). Raises QueryRejected."""
        text = check_select(statement)
        deadline = time.monotonic() + timeout_sec
        self._conn.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
        try:
            cursor = self._conn.execute(text)
            names = [d[0] for d in cursor.description or []]
            fetched = cursor.fetchmany(max_rows + 1)
        except sqlite3.DatabaseError as exc:
            if "interrupted" in str(exc).lower():
                raise QueryRejected(
                    f"The query ran longer than {timeout_sec:g} seconds."
                ) from exc
            if "not authorized" in str(exc).lower():
                raise QueryRejected("The statement isn't read-only.") from exc
            raise
        finally:
            self._conn.set_progress_handler(None, 0)
        rows = [dict(zip(names, r, strict=True)) for r in fetched[:max_rows]]
        return rows, len(fetched) > max_rows


def _value(text: str) -> Any:
    try:
        return int(text)
    except ValueError:
        return text
