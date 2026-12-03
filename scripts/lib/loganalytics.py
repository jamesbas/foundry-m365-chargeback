"""Run Log Analytics queries with the Azure Monitor Query SDK (BUILD-SPEC 11.4).

Query access to the workspace is open (private link scope query mode "Open"), so this works
from the laptop. The caller needs Log Analytics Reader on the workspace (rbac.bicep grants it to
operators).
"""

from __future__ import annotations

from typing import Any


def query_rows(
    workspace_id: str, query: str, credential: Any | None = None
) -> list[dict[str, Any]]:
    """Run a query and return the first table as a list of dicts. Raises on errors or partial results."""
    from azure.identity import DefaultAzureCredential
    from azure.monitor.query import LogsQueryClient, LogsQueryStatus

    client = LogsQueryClient(
        credential or DefaultAzureCredential(exclude_managed_identity_credential=True)
    )
    result = client.query_workspace(workspace_id, query, timespan=None)
    if result.status != LogsQueryStatus.SUCCESS:
        error = getattr(result, "partial_error", None)
        raise RuntimeError(
            f"Query returned a partial result: {getattr(error, 'message', error)}"
        )
    table = result.tables[0]
    return [dict(zip(table.columns, row, strict=True)) for row in table.rows]
