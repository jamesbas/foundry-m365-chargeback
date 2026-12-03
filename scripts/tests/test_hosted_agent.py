"""Tests for the hosted agent definition helpers in scripts/lib/hosted_agent.py (BUILD-SPEC 7.2)."""

from __future__ import annotations

import hashlib
import io
import zipfile
from types import SimpleNamespace

import pytest
from lib.hosted_agent import (
    build_code_zip,
    build_definition,
    definition_matches,
    resolve_env_refs,
    version_status,
)

SPEC = {
    "name": "demo-hosted-agent",
    "protocols": [{"protocol": "activity", "version": "2.0.0"}],
    "codeConfiguration": {
        "runtime": "python_3_13",
        "entryPoint": ["python", "main.py"],
    },
    "container": {"resources": {"cpu": "0.5", "memory": "1Gi"}},
    "env": {
        "MODEL_DEPLOYMENT_NAME": "${FOUNDRY_MODEL_DEPLOYMENT_NAME}",
        "LOG_MESSAGE_CONTENT": "false",
    },
}
ENV = {"FOUNDRY_MODEL_DEPLOYMENT_NAME": "gpt-4.1"}


def test_build_definition_resolves_azd_values_and_sets_the_code_hash() -> None:
    assert build_definition(SPEC, ENV, "abc") == {
        "cpu": "0.5",
        "memory": "1Gi",
        "environment_variables": {
            "MODEL_DEPLOYMENT_NAME": "gpt-4.1",
            "LOG_MESSAGE_CONTENT": "false",
        },
        "protocol_versions": [{"protocol": "activity", "version": "2.0.0"}],
        "code_configuration": {
            "runtime": "python_3_13",
            "entry_point": ["python", "main.py"],
            "dependency_resolution": "remote_build",
            "content_hash": "abc",
        },
    }


def test_missing_azd_value_fails() -> None:
    with pytest.raises(SystemExit, match="FOUNDRY_MODEL_DEPLOYMENT_NAME"):
        resolve_env_refs("${FOUNDRY_MODEL_DEPLOYMENT_NAME}", {})


def test_optional_azd_value_uses_its_default() -> None:
    assert resolve_env_refs("${MOCK_MCP_URL:-}", {}) == ""
    assert resolve_env_refs("${MOCK_MCP_URL:-none}", {}) == "none"
    assert (
        resolve_env_refs("${MOCK_MCP_URL:-}", {"MOCK_MCP_URL": "https://m/mcp"})
        == "https://m/mcp"
    )


@pytest.mark.parametrize(
    "name", ["FOUNDRY_MODEL_NAME", "AGENT_X", "APPLICATIONINSIGHTS_CONNECTION_STRING"]
)
def test_platform_reserved_variables_are_rejected(name: str) -> None:
    spec = {**SPEC, "env": {name: "x"}}
    with pytest.raises(SystemExit, match="reserved"):
        build_definition(spec, ENV, "abc")


def test_code_zip_is_deterministic_and_ignores_line_endings() -> None:
    unix = build_code_zip({"main.py": b"print(1)\n", "requirements.txt": b"x==1\n"})
    windows = build_code_zip(
        {"requirements.txt": b"x==1\r\n", "main.py": b"print(1)\r\n"}
    )
    assert hashlib.sha256(unix).hexdigest() == hashlib.sha256(windows).hexdigest()
    with zipfile.ZipFile(io.BytesIO(unix)) as archive:
        assert archive.namelist() == ["main.py", "requirements.txt"]
        # Plain MS-DOS entries: the same bytes on Windows and Linux, and accepted by the service.
        assert {(i.create_system, i.external_attr) for i in archive.infolist()} == {
            (0, 0x20)
        }


def test_version_status_reads_the_sdk_enum_value() -> None:
    from azure.ai.projects.models import AgentVersionStatus

    assert version_status(SimpleNamespace(status=AgentVersionStatus.ACTIVE)) == "active"
    assert version_status(SimpleNamespace(status="Failed")) == "failed"
    assert version_status(SimpleNamespace(status=None)) == ""


def test_definition_matches_only_identical_code_and_settings() -> None:
    desired = build_definition(SPEC, ENV, "hash-1")
    assert definition_matches(
        {"kind": "hosted", "container_protocol_versions": [], **desired}, desired
    )
    assert not definition_matches(None, desired)
    assert not definition_matches({"kind": "prompt", **desired}, desired)
    assert not definition_matches(
        {"kind": "hosted", **build_definition(SPEC, ENV, "hash-0")}, desired
    )
