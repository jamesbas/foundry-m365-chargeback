"""Batch splitting under the Logs Ingestion API size limit (BUILD-SPEC 6.5)."""

from __future__ import annotations

import json

from fakes import FakeIngestionClient
from ingest import MAX_BATCH_BYTES, Uploader, split_batches


def _json_size(batch: list[dict]) -> int:
    return len(json.dumps(batch, separators=(",", ":")).encode("utf-8"))


def test_batches_stay_under_the_limit_and_keep_every_row_in_order() -> None:
    rows = [
        {"RecordId": str(i), "RawAuditData": {"pad": "x" * 200}} for i in range(100)
    ]
    batches = split_batches(rows, max_bytes=2_000)
    assert len(batches) > 1
    assert all(_json_size(b) <= 2_000 for b in batches)
    assert [r["RecordId"] for b in batches for r in b] == [str(i) for i in range(100)]


def test_small_input_is_one_batch_and_empty_input_is_none() -> None:
    assert len(split_batches([{"a": 1}, {"a": 2}])) == 1
    assert split_batches([]) == []


def test_oversized_record_keeps_columns_and_drops_raw_audit_data() -> None:
    big = {"RecordId": "big", "RawAuditData": {"blob": "x" * 5_000}}
    (batch,) = split_batches([big], max_bytes=1_000)
    assert batch[0]["RecordId"] == "big"
    assert batch[0]["RawAuditData"]["_truncated"] is True
    assert _json_size(batch) <= 1_000


def test_uploader_sends_one_call_per_batch_to_the_stream() -> None:
    client = FakeIngestionClient()
    rows = [
        {"RecordId": str(i), "RawAuditData": {"pad": "x" * 300_000}} for i in range(4)
    ]
    sent = Uploader(
        "https://dcr.example", "dcr-immutable-id", None, client=client
    ).upload("Custom-CopilotAudit_CL", rows)
    assert sent == 4
    assert len(client.calls) > 1
    assert {(rule, stream) for rule, stream, _ in client.calls} == {
        ("dcr-immutable-id", "Custom-CopilotAudit_CL")
    }
    assert all(_json_size(logs) <= MAX_BATCH_BYTES for _, _, logs in client.calls)
