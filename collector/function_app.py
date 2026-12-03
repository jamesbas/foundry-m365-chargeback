"""Audit collector Function app, C1 (BUILD-SPEC 6.5). Python v2 programming model.

- collect_audit: timer on COLLECTOR_SCHEDULE (NCRONTAB, from collectorScheduleCron). Creates and
  polls Purview audit log queries and uploads finished records to CopilotAudit_CL.
- sync_user_directory: daily timer, registered only when SYNC_USER_DIRECTORY is true. Writes
  department and cost center to UserDirectory_CL.

Authentication is the app's system-assigned managed identity everywhere (Graph, the DCR, the
state blobs). Logs carry counts and IDs only, never record contents.
"""

import logging
import os
from datetime import UTC, datetime

import azure.functions as func
from audit_client import AuditClient, GraphClient, directory_users
from azure.identity import DefaultAzureCredential
from azure.storage.blob import BlobServiceClient
from cycle import run_audit_cycle
from ingest import Uploader
from mapper import map_directory_user
from state import QueryStore

from config import DIRECTORY_STREAM, Settings

app = func.FunctionApp()
log = logging.getLogger("collector")
# The Azure SDK logs every request URL and header name at INFO; keep only warnings.
logging.getLogger("azure.core.pipeline.policies.http_logging_policy").setLevel(
    logging.WARNING
)


def _clients(settings: Settings):
    credential = DefaultAzureCredential()
    graph = GraphClient(settings.graph_base, credential)
    uploader = Uploader(settings.dcr_endpoint, settings.dcr_immutable_id, credential)
    return credential, graph, uploader


@app.timer_trigger(
    schedule="%COLLECTOR_SCHEDULE%", arg_name="timer", run_on_startup=False
)
def collect_audit(timer: func.TimerRequest) -> None:
    settings = Settings.from_env()
    credential, graph, uploader = _clients(settings)
    container = BlobServiceClient(
        settings.state_blob_service_uri, credential=credential
    ).get_container_client(settings.state_container)
    summary = run_audit_cycle(
        datetime.now(UTC),
        settings,
        AuditClient(graph),
        QueryStore(container),
        uploader,
    )
    log.info(
        "Audit run: created=%s uploaded=%s failed=%s running=%s",
        summary.created or "-",
        summary.uploaded,
        summary.failed,
        summary.still_running,
    )


if os.environ.get("SYNC_USER_DIRECTORY", "").strip().lower() == "true":

    @app.timer_trigger(schedule="0 30 2 * * *", arg_name="timer", run_on_startup=False)
    def sync_user_directory(timer: func.TimerRequest) -> None:
        settings = Settings.from_env()
        _, graph, uploader = _clients(settings)
        now = datetime.now(UTC)
        rows = (
            map_directory_user(u, now)
            for u in directory_users(graph, settings.test_user_group_id)
        )
        log.info(
            "Directory sync: uploaded %d users.",
            uploader.upload(DIRECTORY_STREAM, rows),
        )
