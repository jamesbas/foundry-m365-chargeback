"""Upload rows to custom tables through the Logs Ingestion API, in batches (BUILD-SPEC 6.4, 6.5).

Limits ("Azure Monitor service limits", Logs Ingestion API): 1 MB per API call, compressed or
not, and 64 KB per field (longer values are truncated by the service). Batches stay under
MAX_BATCH_BYTES of JSON so every call fits.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable
from typing import Any

MAX_BATCH_BYTES = 900_000
log = logging.getLogger("collector.ingest")


def _size(row: dict[str, Any]) -> int:
    return len(json.dumps(row, separators=(",", ":"), default=str).encode("utf-8"))


def split_batches(
    rows: Iterable[dict[str, Any]], max_bytes: int = MAX_BATCH_BYTES
) -> list[list[dict[str, Any]]]:
    """Group rows into JSON arrays of at most max_bytes.

    A row that can't fit on its own loses its RawAuditData (replaced by a marker) rather than
    failing the whole upload; the mapped columns are kept.
    """
    batches: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    current_size = 2  # the enclosing []
    for row in rows:
        size = _size(row)
        if size + 2 > max_bytes and "RawAuditData" in row:
            row = {**row, "RawAuditData": {"_truncated": True, "_bytes": size}}
            size = _size(row)
            log.warning(
                "A record was too large for one upload; RawAuditData was replaced."
            )
        if current and current_size + size + 1 > max_bytes:
            batches.append(current)
            current, current_size = [], 2
        current.append(row)
        current_size += size + (1 if len(current) > 1 else 0)
    if current:
        batches.append(current)
    return batches


class Uploader:
    """Logs Ingestion API uploader for the Direct DCR."""

    def __init__(
        self, endpoint: str, rule_id: str, credential: Any, client: Any | None = None
    ) -> None:
        if client is None:
            from azure.monitor.ingestion import LogsIngestionClient

            client = LogsIngestionClient(endpoint=endpoint, credential=credential)
        self._client = client
        self._rule_id = rule_id

    def upload(self, stream_name: str, rows: Iterable[dict[str, Any]]) -> int:
        """Upload rows; returns the number of rows sent."""
        sent = 0
        for batch in split_batches(rows):
            self._client.upload(
                rule_id=self._rule_id, stream_name=stream_name, logs=batch
            )
            sent += len(batch)
        return sent
