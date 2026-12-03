"""Tests for the publish body merge and helpers in scripts/lib/publish.py (BUILD-SPEC 8, 15)."""

from __future__ import annotations

import copy
import io
import json
import zipfile

import pytest
from lib.publish import (
    build_publish_body,
    catalog_row,
    manifest_ids,
    merge_agent_endpoint,
    upsert_catalog,
    verify_agent_endpoint,
)


def _types(merged: dict) -> list[str]:
    return [s["type"] for s in merged["authorization_schemes"]]


def test_keeps_responses_and_enables_m365_activity() -> None:
    current = {
        "protocol_configuration": {"responses": {}},
        "authorization_schemes": [{"type": "AzureRbac"}],
    }
    merged = merge_agent_endpoint(current, "Shared")
    assert merged["protocol_configuration"] == {
        "responses": {},
        "activity": {"enable_m365_public_endpoint": True},
    }


def test_empty_endpoint_keeps_default_responses_and_adds_azure_rbac() -> None:
    merged = merge_agent_endpoint({}, "Shared")
    assert "responses" in merged["protocol_configuration"]
    assert _types(merged) == ["AzureRbac", "BotServiceRbac"]


def test_keeps_existing_activity_settings_of_a_hosted_agent() -> None:
    current = {"protocol_configuration": {"activity": {"version": "2.0.0"}}}
    merged = merge_agent_endpoint(current, "Shared")
    assert merged["protocol_configuration"] == {
        "activity": {"version": "2.0.0", "enable_m365_public_endpoint": True}
    }


def test_keeps_azure_rbac_and_other_schemes_once() -> None:
    current = {
        "protocol_configuration": {"responses": {}},
        "authorization_schemes": [
            {"type": "AzureRbac"},
            {"type": "AgentBlueprint", "rules": {"a": 1}},
        ],
    }
    merged = merge_agent_endpoint(current, "Shared")
    assert _types(merged) == ["AzureRbac", "AgentBlueprint", "BotServiceRbac"]
    assert merged["authorization_schemes"][1]["rules"] == {"a": 1}


def test_entra_alias_counts_as_azure_rbac() -> None:
    merged = merge_agent_endpoint(
        {"authorization_schemes": [{"type": "Entra"}]}, "Shared"
    )
    assert _types(merged) == ["Entra", "BotServiceRbac"]


@pytest.mark.parametrize("old", ["BotService", "BotServiceRbac", "BotServiceTenant"])
def test_replaces_any_existing_bot_service_scheme(old: str) -> None:
    current = {"authorization_schemes": [{"type": "AzureRbac"}, {"type": old}]}
    assert _types(merge_agent_endpoint(current, "Tenant")) == [
        "AzureRbac",
        "BotServiceTenant",
    ]
    assert _types(merge_agent_endpoint(current, "Shared")) == [
        "AzureRbac",
        "BotServiceRbac",
    ]


def test_shared_and_tenant_pick_different_schemes() -> None:
    assert _types(merge_agent_endpoint({}, "Shared"))[-1] == "BotServiceRbac"
    assert _types(merge_agent_endpoint({}, "Tenant"))[-1] == "BotServiceTenant"
    with pytest.raises(ValueError):
        merge_agent_endpoint({}, "Everyone")


def test_merge_doesnt_change_the_input() -> None:
    current = {
        "protocol_configuration": {"activity": {"x": 1}},
        "authorization_schemes": [{"type": "BotServiceTenant"}],
    }
    snapshot = copy.deepcopy(current)
    merge_agent_endpoint(current, "Shared")
    assert current == snapshot


def test_verify_accepts_the_merged_endpoint_and_reports_gaps() -> None:
    assert verify_agent_endpoint(merge_agent_endpoint({}, "Shared"), "Shared") == []
    problems = verify_agent_endpoint(
        {
            "protocol_configuration": {"responses": {}},
            "authorization_schemes": [{"type": "BotServiceTenant"}],
        },
        "Shared",
    )
    assert "activity protocol is missing" in problems
    assert "AzureRbac (or Entra) scheme is missing" in problems
    assert "BotServiceRbac scheme is missing" in problems
    assert any("BotServiceTenant" in p for p in problems)


def test_publish_body_has_the_spec_fields() -> None:
    body = build_publish_body(
        display_name="Demo",
        scope="Shared",
        app_version="1.0.0",
        developer_name="Dev",
        developer_website_url="https://example.org",
        privacy_url="https://example.org/privacy",
        terms_of_use_url="https://example.org/terms",
    )
    assert body["publishScope"] == "Shared"
    assert body["performBotRegistration"] is True
    assert body["publishAsAutopilot"] is False


def test_manifest_ids_read_from_package() -> None:
    manifest = {
        "id": "app-1",
        "bots": [{"botId": "bot-1"}],
        "webApplicationInfo": {"id": "web-1"},
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
    assert manifest_ids(buffer.getvalue()) == {
        "M365AppId": "app-1",
        "BotId": "bot-1",
        "WebApplicationId": "web-1",
    }


def test_upsert_catalog_replaces_the_same_agent_and_scope() -> None:
    def row(version: str) -> dict:
        return catalog_row(
            agent_name="a",
            agent_version=version,
            display_name="A",
            scope="Shared",
            owner_cost_center="cc",
            owner="o",
            project_name="p",
            title_id="t",
        )

    entries = upsert_catalog([row("1")], row("2"))
    assert [e["FoundryAgentVersion"] for e in entries] == ["2"]
