"""One collector run (BUILD-SPEC 6.5). Never waits for a query inside a run.

1. If the newest window ended at least (LOOKBACK_HOURS - OVERLAP_HOURS) ago, create an audit log
   query for [now - LOOKBACK_HOURS, now] and save it under pending/.
2. Poll every pending query: succeeded -> page through records, map, upload, move to done/;
   failed or cancelled -> move to failed/; anything else -> leave it for the next run.

Overlapping windows are expected; the KQL layer de-duplicates on RecordId (BUILD-SPEC 10).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from audit_client import TERMINAL_FAILED, TERMINAL_OK
from mapper import map_audit_record
from state import DONE, FAILED, QueryStore

from config import AUDIT_STREAM, Settings

log = logging.getLogger("collector")


@dataclass
class RunSummary:
    created: str = ""
    uploaded: dict[str, int] = field(default_factory=dict)
    failed: list[str] = field(default_factory=list)
    still_running: list[str] = field(default_factory=list)


def run_audit_cycle(
    now: datetime, settings: Settings, audit: Any, store: QueryStore, uploader: Any
) -> RunSummary:
    summary = RunSummary()

    last_end = store.last_window_end()
    if last_end is None or now - last_end >= timedelta(
        hours=settings.query_interval_hours
    ):
        start = now - timedelta(hours=settings.lookback_hours)
        name = f"foundry-agents-{now:%Y%m%d%H%M}"
        query_id = audit.create_query(start, now, settings.operations, name)
        store.add_pending(
            {
                "id": query_id,
                "displayName": name,
                "start": start.isoformat(),
                "end": now.isoformat(),
                "createdAt": now.isoformat(),
            }
        )
        store.set_last_window_end(now)
        summary.created = query_id
        log.info("Created audit log query %s for %s to %s.", query_id, start, now)

    for query in store.list_pending():
        status = audit.get_status(query["id"])
        if status == TERMINAL_OK:
            rows = (map_audit_record(r, now) for r in audit.records(query["id"]))
            count = uploader.upload(AUDIT_STREAM, rows)
            store.move(
                query, DONE, status=status, records=count, finishedAt=now.isoformat()
            )
            summary.uploaded[query["id"]] = count
            log.info("Query %s succeeded: uploaded %d records.", query["id"], count)
        elif status in TERMINAL_FAILED:
            store.move(query, FAILED, status=status, finishedAt=now.isoformat())
            summary.failed.append(query["id"])
            log.error("Query %s ended with status %s.", query["id"], status)
        else:
            summary.still_running.append(query["id"])
    return summary
