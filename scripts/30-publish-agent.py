"""Publish an agent to Microsoft 365 Copilot and Teams with Method 2 (BUILD-SPEC 8).

Run from inside the VNet (jump box, VPN or ExpressRoute), for example:
    python scripts/30-publish-agent.py --agent demo-prompt-agent --scope Shared \
        --display-name "Demo data assistant" --cost-center demo-cc-001 --owner "Jaime Basilico" \
        --download-package

Steps:
1. GET the agent; save its endpoint settings to out/<agent>-before.json.
2. Merge: keep every protocol and non-Bot-Service scheme, set
   activity.enable_m365_public_endpoint, add BotServiceRbac (Shared) or BotServiceTenant (Tenant).
3. PATCH the agent endpoint.
4. GET again and fail loudly unless the settings are all present.
5. Optional: download the app package to out/<agent>-appPackage.zip and read its IDs.
6. Publish; keep the returned titleId.
7. Write the AgentCatalog_CL row through the Logs Ingestion API and to out/catalog.json.
8. Print the next steps.

Developer metadata shown in the store comes from the azd environment (PUBLISH_DEVELOPER_NAME,
PUBLISH_DEVELOPER_URL, PUBLISH_PRIVACY_URL, PUBLISH_TERMS_URL) or the matching arguments.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib.azd_env import get_azd_env, require
from lib.foundry import (
    FoundryClient,
    default_credential,
    ensure_project_reachable,
    raise_for_status,
)
from lib.ingest import upload_rows
from lib.publish import (
    SCOPES,
    build_publish_body,
    catalog_row,
    manifest_ids,
    merge_agent_endpoint,
    upsert_catalog,
    verify_agent_endpoint,
)

OUT_DIR = Path(__file__).resolve().parent.parent / "out"


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Publish a Foundry agent to Microsoft 365 (Method 2)."
    )
    p.add_argument("--agent", required=True, help="Agent name.")
    p.add_argument(
        "--scope", required=True, choices=[s for s in SCOPES if s != "Personal"]
    )
    p.add_argument(
        "--display-name", required=True, help="Display name in Teams and Copilot."
    )
    p.add_argument(
        "--app-version", default="1.0.0", help="Semantic version; bump it to republish."
    )
    p.add_argument(
        "--cost-center", required=True, help="Owning cost center (unattributed usage)."
    )
    p.add_argument("--owner", required=True, help="Agent owner.")
    p.add_argument(
        "--download-package", action="store_true", help="Also save the app package."
    )
    p.add_argument("--developer-name")
    p.add_argument("--developer-url")
    p.add_argument("--privacy-url")
    p.add_argument("--terms-url")
    p.add_argument(
        "--environment", help="azd environment name (default: the selected one)."
    )
    return p.parse_args(argv)


def _metadata(args: argparse.Namespace, env: dict[str, str]) -> dict[str, str]:
    values = {
        "developer_name": args.developer_name or env.get("PUBLISH_DEVELOPER_NAME", ""),
        "developer_website_url": args.developer_url
        or env.get("PUBLISH_DEVELOPER_URL", ""),
        "privacy_url": args.privacy_url or env.get("PUBLISH_PRIVACY_URL", ""),
        "terms_of_use_url": args.terms_url or env.get("PUBLISH_TERMS_URL", ""),
    }
    missing = [k for k, v in values.items() if not v]
    if missing:
        raise SystemExit(
            f"Missing publish metadata: {', '.join(missing)}. Set PUBLISH_DEVELOPER_NAME, "
            "PUBLISH_DEVELOPER_URL, PUBLISH_PRIVACY_URL and PUBLISH_TERMS_URL with azd env set, "
            "or pass the matching arguments."
        )
    return values


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None, credential: Any | None = None) -> int:
    args = parse_args(argv)
    env_all = get_azd_env(args.environment)
    env = require(env_all, ["FOUNDRY_PROJECT_ENDPOINT", "FOUNDRY_PROJECT_NAME"])
    metadata = _metadata(args, env_all)
    credential = credential or default_credential()
    client = FoundryClient(env["FOUNDRY_PROJECT_ENDPOINT"], credential)
    ensure_project_reachable(client)
    agent_path = f"/agents/{args.agent}"

    # 1. Read the current endpoint settings.
    response = client.request("GET", agent_path)
    raise_for_status(response, f"GET agent {args.agent}")
    agent = response.json()
    before = agent.get("agent_endpoint") or {}
    latest_version = str(
        ((agent.get("versions") or {}).get("latest") or {}).get("version", "")
    )
    _write_json(OUT_DIR / f"{args.agent}-before.json", before)
    print(f"Saved the current endpoint settings to out/{args.agent}-before.json.")

    # 2-3. Merge and PATCH.
    merged = merge_agent_endpoint(before, args.scope)
    response = client.request(
        "PATCH",
        agent_path,
        json_body={"agent_endpoint": merged},
        content_type="application/merge-patch+json",
    )
    raise_for_status(response, "PATCH agent endpoint")
    print(
        "Updated the agent endpoint: protocols "
        f"{sorted(merged['protocol_configuration'])}, schemes "
        f"{[s['type'] for s in merged['authorization_schemes']]}."
    )

    # 4. Verify.
    response = client.request("GET", agent_path)
    raise_for_status(response, f"GET agent {args.agent} after PATCH")
    problems = verify_agent_endpoint(response.json().get("agent_endpoint"), args.scope)
    if problems:
        raise SystemExit(
            f"Endpoint check failed after the PATCH: {'; '.join(problems)}."
        )
    print(
        "Verified: Activity protocol, public M365 endpoint flag, Bot Service scheme and AzureRbac."
    )

    body = build_publish_body(
        display_name=args.display_name,
        scope=args.scope,
        app_version=args.app_version,
        **metadata,
    )

    # 5. Optional package download.
    ids: dict[str, str] = {}
    if args.download_package:
        response = client.request(
            "POST", f"{agent_path}/microsoft365/zip", json_body=body, timeout=180
        )
        raise_for_status(response, "Download app package")
        package_path = OUT_DIR / f"{args.agent}-appPackage.zip"
        package_path.write_bytes(response.content)
        ids = manifest_ids(response.content)
        print(
            f"Saved out/{package_path.name}: app ID {ids['M365AppId']}, bot ID {ids['BotId']}."
        )

    # 6. Publish.
    response = client.request(
        "POST", f"{agent_path}/microsoft365/publish", json_body=body, timeout=300
    )
    if response.status_code >= 400 and "already exists" in response.text.lower():
        raise SystemExit(
            f"App version {args.app_version} is already published. Rerun with a higher --app-version."
        )
    raise_for_status(response, "Publish to Microsoft 365")
    title_id = str((response.json() if response.content else {}).get("titleId", ""))
    print(
        f"Published {args.agent} at {args.scope} scope, app version {args.app_version}, title ID {title_id}."
    )

    # 7. Catalog row.
    row = catalog_row(
        agent_name=args.agent,
        agent_version=latest_version,
        display_name=args.display_name,
        scope=args.scope,
        owner_cost_center=args.cost_center,
        owner=args.owner,
        project_name=env["FOUNDRY_PROJECT_NAME"],
        title_id=title_id,
        ids=ids,
    )
    catalog_path = OUT_DIR / "catalog.json"
    existing = (
        json.loads(catalog_path.read_text(encoding="utf-8"))
        if catalog_path.exists()
        else []
    )
    _write_json(catalog_path, upsert_catalog(existing, row))
    print("Updated out/catalog.json.")
    try:
        upload_rows("Custom-AgentCatalog_CL", [row], credential=credential)
        print("Uploaded the catalog row to AgentCatalog_CL.")
    except Exception as exc:  # noqa: BLE001 - the publish already succeeded; report and continue.
        print(
            f"Couldn't upload the catalog row ({type(exc).__name__}). Load it later with: "
            "python scripts/lib/ingest.py --stream Custom-AgentCatalog_CL --file <file with the row>"
        )

    # 8. Next steps.
    if args.scope == "Tenant":
        print(
            "Next: a Microsoft 365 admin approves the request in the admin center; the agent then "
            "appears under Built by your org."
        )
    else:
        print(
            "Next: the agent appears under Your agents in Teams and Microsoft 365 Copilot. Run "
            "scripts/40-grant-agent-access.ps1 so test users get Foundry Agent Consumer."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
