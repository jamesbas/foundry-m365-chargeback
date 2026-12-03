"""Upload rows to a custom Log Analytics table through the Logs Ingestion API.

Uses the Direct DCR from infra/modules/dcr.bicep (BUILD-SPEC 6.4): the DCR's logs ingestion
endpoint (DCR_ENDPOINT), its immutable ID (DCR_IMMUTABLE_ID) and one stream per table
(Custom-<Table>). The caller needs Monitoring Metrics Publisher on the DCR (rbac.bicep grants it
to operators). The DCR endpoint is public. From the jump box it also resolves to its public
address (checked in M4), so uploads work from the laptop and from inside the VNet.

Usage as a script (prints counts only, never row contents):
    python scripts/lib/ingest.py --smoke-test
    python scripts/lib/ingest.py --stream Custom-AgentCatalog_CL --file rows.json
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    # Allow `python scripts/lib/ingest.py` as well as `from lib.ingest import ...` from scripts/.
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lib.azd_env import get_azd_env, require

STREAM_PREFIX = "Custom-"
SMOKE_TEST_AGENT = "m3-smoke-test"


def normalize_rows(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Copy the rows and add TimeGenerated (UTC, ISO 8601) where it's missing."""
    now = datetime.now(UTC).isoformat()
    out: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item.setdefault("TimeGenerated", now)
        out.append(item)
    return out


def upload_rows(
    stream_name: str,
    rows: Iterable[Mapping[str, Any]],
    *,
    endpoint: str | None = None,
    rule_id: str | None = None,
    credential: Any | None = None,
) -> int:
    """Upload rows to a DCR stream and return how many were sent.

    Endpoint and rule ID default to DCR_ENDPOINT and DCR_IMMUTABLE_ID from the azd environment.
    The SDK splits large uploads into requests under the service size limit.
    """
    if not stream_name.startswith(STREAM_PREFIX):
        raise ValueError(
            f"Stream names start with '{STREAM_PREFIX}', got '{stream_name}'."
        )
    body = normalize_rows(rows)
    if not body:
        return 0
    if endpoint is None or rule_id is None:
        values = require(get_azd_env(), ["DCR_ENDPOINT", "DCR_IMMUTABLE_ID"])
        endpoint = endpoint or values["DCR_ENDPOINT"]
        rule_id = rule_id or values["DCR_IMMUTABLE_ID"]

    from azure.identity import DefaultAzureCredential
    from azure.monitor.ingestion import LogsIngestionClient

    # Operators run this; skip the jump box VM's managed identity (see lib/foundry.py).
    cred = credential or DefaultAzureCredential(
        exclude_managed_identity_credential=True
    )
    with LogsIngestionClient(endpoint=endpoint, credential=cred) as client:
        client.upload(rule_id=rule_id, stream_name=stream_name, logs=body)
    return len(body)


def smoke_test_row(project_name: str) -> dict[str, Any]:
    """One clearly labeled AgentCatalog_CL row for the M3 check; it matches no real agent."""
    return {
        "FoundryAgentName": SMOKE_TEST_AGENT,
        "FoundryAgentVersion": "0",
        "DisplayName": "M3 smoke test (not an agent)",
        "M365AppId": "",
        "BotId": "",
        "TitleId": "",
        "PublishScope": "none",
        "OwnerCostCenter": SMOKE_TEST_AGENT,
        "Owner": SMOKE_TEST_AGENT,
        "ProjectName": project_name,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--smoke-test",
        action="store_true",
        help=f"Upload one '{SMOKE_TEST_AGENT}' row to AgentCatalog_CL.",
    )
    group.add_argument("--file", type=Path, help="JSON file with an array of rows.")
    parser.add_argument(
        "--stream", help="Stream name, for example Custom-AgentCatalog_CL."
    )
    args = parser.parse_args(argv)

    if args.smoke_test:
        project = get_azd_env().get("FOUNDRY_PROJECT_NAME", "")
        stream, rows = "Custom-AgentCatalog_CL", [smoke_test_row(project)]
    else:
        if not args.stream:
            parser.error("--stream is required with --file")
        stream, rows = args.stream, json.loads(args.file.read_text(encoding="utf-8"))

    count = upload_rows(stream, rows)
    print(
        f"Uploaded {count} row(s) to {stream}. Allow a few minutes before querying the table."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
