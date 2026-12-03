"""Audit query state in the Function's storage account (BUILD-SPEC 6.5).

Blobs in one container:
    pending/<query id>.json   created, not finished
    done/<query id>.json      records uploaded
    failed/<query id>.json    Graph reported failed or cancelled
    state/last-window.json    end of the newest query window, so runs don't create a query
                              every hour
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

PENDING = "pending/"
DONE = "done/"
FAILED = "failed/"
LAST_WINDOW = "state/last-window.json"


class QueryStore:
    def __init__(self, container: Any) -> None:
        """container: an azure.storage.blob ContainerClient (or a test double)."""
        self._container = container

    def _write(self, name: str, data: dict[str, Any]) -> None:
        self._container.upload_blob(
            name, json.dumps(data).encode("utf-8"), overwrite=True
        )

    def _read(self, name: str) -> dict[str, Any]:
        return json.loads(self._container.download_blob(name).readall())

    def add_pending(self, query: dict[str, Any]) -> None:
        self._write(f"{PENDING}{query['id']}.json", query)

    def list_pending(self) -> list[dict[str, Any]]:
        names = sorted(
            b.name for b in self._container.list_blobs(name_starts_with=PENDING)
        )
        return [self._read(name) for name in names]

    def move(self, query: dict[str, Any], prefix: str, **extra: Any) -> None:
        """Move a pending query to done/ or failed/, adding extra fields (counts, status)."""
        self._write(f"{prefix}{query['id']}.json", {**query, **extra})
        self._container.delete_blob(f"{PENDING}{query['id']}.json")

    def last_window_end(self) -> datetime | None:
        names = {
            b.name for b in self._container.list_blobs(name_starts_with=LAST_WINDOW)
        }
        if LAST_WINDOW not in names:
            return None
        return datetime.fromisoformat(self._read(LAST_WINDOW)["end"])

    def set_last_window_end(self, end: datetime) -> None:
        self._write(LAST_WINDOW, {"end": end.isoformat()})
