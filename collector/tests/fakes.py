"""Shared test doubles for the collector tests (synthetic data only)."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any


def sample_record(record_id: str = "rec-1", **audit_overrides: Any) -> dict[str, Any]:
    """A synthetic auditLogRecord shaped like the Graph v1.0 resource."""
    audit = {
        "Id": record_id,
        "Operation": "CopilotInteraction",
        "AgentId": "T_00000000-0000-0000-0000-000000000001",
        "AgentName": "Demo hosted assistant",
        "AgentVersion": "1.0.0",
        "AppIdentity": "ConnectedAIApp.AzureAI.example",
        "ClientRegion": "NAM",
        "CopilotEventData": {"AppHost": "Teams", "ThreadId": "19:thread-1@thread.v2"},
        **audit_overrides,
    }
    return {
        "id": record_id,
        "createdDateTime": "2026-12-01T10:00:00Z",
        "auditLogRecordType": "copilotInteraction",
        "operation": "CopilotInteraction",
        "userId": "00000000-0000-0000-0000-0000000000aa",
        "userPrincipalName": "test.user@example.com",
        "auditData": audit,
    }


class FakeResponse:
    def __init__(
        self, status: int, body: Any = None, headers: dict | None = None
    ) -> None:
        self.status_code = status
        self._body = body
        self.headers = headers or {}
        self.content = b"" if body is None else json.dumps(body).encode()

    def json(self) -> Any:
        if self._body is None:
            raise ValueError("no body")
        return self._body


class FakeSession:
    """Returns queued responses in order and records each call."""

    def __init__(self, responses: list[FakeResponse]) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[str, str, Any]] = []

    def request(
        self, method: str, url: str, json: Any = None, **_: Any
    ) -> FakeResponse:
        self.calls.append((method, url, json))
        return self.responses.pop(0)


class FakeCredential:
    def get_token(self, *scopes: str) -> SimpleNamespace:
        return SimpleNamespace(token="test-token", expires_on=4_102_444_800)


class FakeContainer:
    """In-memory stand-in for azure.storage.blob.ContainerClient."""

    def __init__(self) -> None:
        self.blobs: dict[str, bytes] = {}

    def upload_blob(self, name: str, data: bytes, overwrite: bool = False) -> None:
        if name in self.blobs and not overwrite:
            raise FileExistsError(name)
        self.blobs[name] = data

    def download_blob(self, name: str) -> SimpleNamespace:
        return SimpleNamespace(readall=lambda: self.blobs[name])

    def delete_blob(self, name: str) -> None:
        del self.blobs[name]

    def list_blobs(self, name_starts_with: str = "") -> list[SimpleNamespace]:
        return [
            SimpleNamespace(name=n)
            for n in self.blobs
            if n.startswith(name_starts_with)
        ]


class FakeIngestionClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, list]] = []

    def upload(self, rule_id: str, stream_name: str, logs: list) -> None:
        self.calls.append((rule_id, stream_name, logs))
