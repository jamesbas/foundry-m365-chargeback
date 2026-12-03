"""Pure helpers for Method 2 publishing (BUILD-SPEC 8). No network or Azure imports.

The agent endpoint PATCH replaces `protocol_configuration` and `authorization_schemes`, so the
merge keeps everything the endpoint already has ("Publish agents to Microsoft Copilot and
Microsoft Teams by using the REST API", Microsoft Learn). Only one of BotService,
BotServiceRbac and BotServiceTenant can be set at a time ("Configure agent endpoint
authorization", Microsoft Learn).
"""

from __future__ import annotations

import copy
import io
import json
import zipfile
from typing import Any

SCOPES = ("Shared", "Tenant", "Personal")
BOT_SCHEME_FOR_SCOPE = {
    "Shared": "BotServiceRbac",
    "Personal": "BotServiceRbac",
    "Tenant": "BotServiceTenant",
}
# Learn: AzureRbac has an alias, Entra, with the same runtime behavior.
DIRECT_RBAC_SCHEMES = ("AzureRbac", "Entra")
SHORT_DESCRIPTION = "Demo agent: Method 2 observability"
FULL_DESCRIPTION = "Foundry agent published to Microsoft 365 from a private project."


def bot_scheme_for(scope: str) -> str:
    if scope not in BOT_SCHEME_FOR_SCOPE:
        raise ValueError(f"Unknown publish scope '{scope}'. Use Shared or Tenant.")
    return BOT_SCHEME_FOR_SCOPE[scope]


def _is_bot_service(scheme: dict[str, Any]) -> bool:
    return str(scheme.get("type", "")).startswith("BotService")


def merge_agent_endpoint(current: dict[str, Any] | None, scope: str) -> dict[str, Any]:
    """Return the `agent_endpoint` body for the PATCH in BUILD-SPEC 8 step 3.

    - Keeps every existing protocol and sets activity.enable_m365_public_endpoint = true.
    - An endpoint with no protocol configuration uses the default Responses protocol, so the
      merge adds `responses: {}` to keep it.
    - Keeps every non-Bot-Service scheme, makes sure AzureRbac (or its Entra alias) is present,
      drops any BotService* scheme and adds the one for the scope.
    """
    bot_scheme = bot_scheme_for(scope)
    current = current or {}

    protocols: dict[str, Any] = copy.deepcopy(
        current.get("protocol_configuration") or {}
    )
    if not protocols:
        protocols["responses"] = {}
    activity = dict(protocols.get("activity") or {})
    activity["enable_m365_public_endpoint"] = True
    protocols["activity"] = activity

    schemes = [
        copy.deepcopy(s)
        for s in (current.get("authorization_schemes") or [])
        if not _is_bot_service(s)
    ]
    if not any(s.get("type") in DIRECT_RBAC_SCHEMES for s in schemes):
        schemes.insert(0, {"type": "AzureRbac"})
    schemes.append({"type": bot_scheme})

    return {"protocol_configuration": protocols, "authorization_schemes": schemes}


def verify_agent_endpoint(
    endpoint_config: dict[str, Any] | None, scope: str
) -> list[str]:
    """Return the problems found after the PATCH (empty list means OK). BUILD-SPEC 8 step 4."""
    problems: list[str] = []
    cfg = endpoint_config or {}
    protocols = cfg.get("protocol_configuration") or {}
    activity = protocols.get("activity")
    if activity is None:
        problems.append("activity protocol is missing")
    elif activity.get("enable_m365_public_endpoint") is not True:
        problems.append("activity.enable_m365_public_endpoint isn't true")
    types = [s.get("type") for s in (cfg.get("authorization_schemes") or [])]
    if not any(t in DIRECT_RBAC_SCHEMES for t in types):
        problems.append("AzureRbac (or Entra) scheme is missing")
    expected = bot_scheme_for(scope)
    if expected not in types:
        problems.append(f"{expected} scheme is missing")
    others = [t for t in types if t and t.startswith("BotService") and t != expected]
    if others:
        problems.append(f"unexpected Bot Service schemes: {', '.join(others)}")
    return problems


def build_publish_body(
    *,
    display_name: str,
    scope: str,
    app_version: str,
    developer_name: str,
    developer_website_url: str,
    privacy_url: str,
    terms_of_use_url: str,
) -> dict[str, Any]:
    """Body for `/microsoft365/publish` and `/microsoft365/zip` (BUILD-SPEC 8 steps 5 and 6)."""
    bot_scheme_for(scope)
    return {
        "agentDisplayName": display_name,
        "performBotRegistration": True,
        "publishScope": scope,
        "publishAsAutopilot": False,
        "appVersion": app_version,
        "shortDescription": SHORT_DESCRIPTION,
        "fullDescription": FULL_DESCRIPTION,
        "developerName": developer_name,
        "developerWebsiteUrl": developer_website_url,
        "privacyUrl": privacy_url,
        "termsOfUseUrl": terms_of_use_url,
    }


def manifest_ids(package: bytes) -> dict[str, str]:
    """Read `id`, `bots[0].botId` and `webApplicationInfo.id` from the app package's manifest.json."""
    with zipfile.ZipFile(io.BytesIO(package)) as zf:
        name = next(
            (n for n in zf.namelist() if n.lower().endswith("manifest.json")), None
        )
        if name is None:
            raise ValueError("The app package has no manifest.json.")
        manifest = json.loads(zf.read(name).decode("utf-8-sig"))
    bots = manifest.get("bots") or [{}]
    return {
        "M365AppId": str(manifest.get("id", "")),
        "BotId": str(bots[0].get("botId", "")),
        "WebApplicationId": str(
            (manifest.get("webApplicationInfo") or {}).get("id", "")
        ),
    }


def catalog_row(
    *,
    agent_name: str,
    agent_version: str,
    display_name: str,
    scope: str,
    owner_cost_center: str,
    owner: str,
    project_name: str,
    title_id: str,
    ids: dict[str, str] | None = None,
) -> dict[str, Any]:
    """One AgentCatalog_CL row (BUILD-SPEC 9.2)."""
    ids = ids or {}
    return {
        "FoundryAgentName": agent_name,
        "FoundryAgentVersion": agent_version,
        "DisplayName": display_name,
        "M365AppId": ids.get("M365AppId", ""),
        "BotId": ids.get("BotId", ""),
        "TitleId": title_id,
        "PublishScope": scope,
        "OwnerCostCenter": owner_cost_center,
        "Owner": owner,
        "ProjectName": project_name,
    }


def upsert_catalog(
    entries: list[dict[str, Any]], row: dict[str, Any]
) -> list[dict[str, Any]]:
    """Replace the entry for the same agent (and scope) in out/catalog.json, or append it."""
    key = (row["FoundryAgentName"], row["PublishScope"])
    kept = [
        e for e in entries if (e.get("FoundryAgentName"), e.get("PublishScope")) != key
    ]
    return [*kept, row]
