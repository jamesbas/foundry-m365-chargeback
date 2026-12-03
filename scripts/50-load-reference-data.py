"""Load reference data: model prices, the agent catalog and the user directory (BUILD-SPEC 9.3).

Run from anywhere (the DCR ingestion endpoint is public):
    python scripts/50-load-reference-data.py [--pricing FILE] [--cost-centers FILE] [--catalog FILE]

- ModelPricing_CL from config/model-pricing.local.json when it exists, else
  config/model-pricing.json. Refuses to load while any price is null: FinOps fills them in from
  the rate card or the Azure retail prices; the repo never invents a price. A model can add a
  `longContext` block (prices for requests above `thresholdInputTokens` input tokens, for
  example gpt-6.2-sol); with a null threshold the tier is loaded but not applied.
- UserDirectory_CL from config/cost-centers.json (copy of cost-centers.example.json, git-ignored),
  unless SYNC_USER_DIRECTORY is true (the collector syncs it from Graph instead).
- AgentCatalog_CL from out/catalog.json if it exists. scripts/30-publish-agent.py already uploads
  each row when it publishes; this reloads them, for example after rebuilding the workspace.

Re-running is safe: the KQL functions keep the latest row per price prefix, catalog agent and
user. Prints counts only, never user details.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib.azd_env import get_azd_env

REPO_ROOT = Path(__file__).resolve().parent.parent
CONFIG = REPO_ROOT / "config"
PRICE_FIELDS = ("inputPer1M", "cachedInputPer1M", "outputPer1M")
CATALOG_FIELDS = (
    "FoundryAgentName",
    "FoundryAgentVersion",
    "DisplayName",
    "M365AppId",
    "BotId",
    "TitleId",
    "PublishScope",
    "OwnerCostCenter",
    "Owner",
    "ProjectName",
)


def default_pricing_path(config_dir: Path = CONFIG) -> Path:
    local = config_dir / "model-pricing.local.json"
    return local if local.exists() else config_dir / "model-pricing.json"


def pricing_rows(pricing: dict[str, Any], now: datetime) -> list[dict[str, Any]]:
    """ModelPricing_CL rows. Raises SystemExit listing every missing price."""
    models = pricing.get("models") or []
    problems: list[str] = []
    if not models:
        problems.append("no models listed")
    for i, model in enumerate(models):
        label = model.get("modelPrefix") or f"models[{i}]"
        if not model.get("modelPrefix") or not model.get("deploymentType"):
            problems.append(f"{label}: modelPrefix and deploymentType are required")
        for field in PRICE_FIELDS:
            value = model.get(field)
            if value is None:
                problems.append(f"{label}: {field} is null")
            elif not _is_price(value):
                problems.append(f"{label}: {field} must be a non-negative number")
        if (
            model.get("deploymentType") == "ProvisionedManaged"
            and pricing.get("ptuOutputWeight") is None
        ):
            problems.append(
                f"{label}: ptuOutputWeight is required for ProvisionedManaged deployments"
            )
        long_context = model.get("longContext")
        if long_context is not None:
            if not isinstance(long_context, dict):
                problems.append(f"{label}: longContext must be an object")
                continue
            for field in PRICE_FIELDS:
                value = long_context.get(field)
                if value is None:
                    problems.append(f"{label}: longContext.{field} is null")
                elif not _is_price(value):
                    problems.append(
                        f"{label}: longContext.{field} must be a non-negative number"
                    )
            threshold = long_context.get("thresholdInputTokens")
            if threshold is not None and (
                not isinstance(threshold, int)
                or isinstance(threshold, bool)
                or threshold <= 0
            ):
                problems.append(
                    f"{label}: longContext.thresholdInputTokens must be a positive integer or null"
                )
    if problems:
        raise SystemExit(
            "Refusing to load prices (BUILD-SPEC 9.3): "
            + "; ".join(problems)
            + ". FinOps fills them in; the repo never invents a price."
        )
    currency = pricing.get("currency", "")
    return [_price_row(m, currency, now) for m in models]


def _is_price(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and value >= 0


def _price_row(model: dict[str, Any], currency: str, now: datetime) -> dict[str, Any]:
    long_context = model.get("longContext") or {}
    threshold = long_context.get("thresholdInputTokens")
    return {
        "TimeGenerated": now.isoformat(),
        "ModelPrefix": model["modelPrefix"],
        "DeploymentType": model["deploymentType"],
        "InputPer1M": float(model["inputPer1M"]),
        "CachedInputPer1M": float(model["cachedInputPer1M"]),
        "OutputPer1M": float(model["outputPer1M"]),
        "Currency": model.get("currency", currency),
        "EffectiveFrom": model.get("effectiveFrom") or now.date().isoformat(),
        "Source": model.get("source") or "",
        "LongContextThreshold": threshold,
        **{
            f"Long{field[0].upper()}{field[1:]}": (
                float(long_context[field]) if long_context else None
            )
            for field in PRICE_FIELDS
        },
    }


def unapplied_long_context(pricing: dict[str, Any]) -> list[str]:
    """Model prefixes with long-context prices but no threshold (tier not applied)."""
    return [
        m["modelPrefix"]
        for m in pricing.get("models") or []
        if isinstance(m.get("longContext"), dict)
        and m["longContext"].get("thresholdInputTokens") is None
    ]


def directory_rows(cost_centers: dict[str, Any], now: datetime) -> list[dict[str, Any]]:
    """UserDirectory_CL rows (Source = file). Raises SystemExit for entries without an ID."""
    rows = []
    for i, user in enumerate(cost_centers.get("users") or []):
        if not (user.get("userId") or user.get("userUpn")):
            raise SystemExit(f"cost centers users[{i}]: userId or userUpn is required.")
        rows.append(
            {
                "TimeGenerated": now.isoformat(),
                "UserId": user.get("userId", ""),
                "UserUpn": user.get("userUpn", ""),
                "Department": user.get("department", ""),
                "CostCenter": user.get("costCenter", ""),
                "Source": "file",
            }
        )
    return rows


def catalog_rows(catalog: list[dict[str, Any]], now: datetime) -> list[dict[str, Any]]:
    return [
        {
            "TimeGenerated": now.isoformat(),
            **{f: str(row.get(f, "")) for f in CATALOG_FIELDS},
        }
        for row in catalog
        if row.get("FoundryAgentName")
    ]


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None, credential: Any | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Load prices, the agent catalog and the user directory."
    )
    parser.add_argument(
        "--pricing",
        type=Path,
        help="Pricing JSON (default: model-pricing.local.json, else model-pricing.json).",
    )
    parser.add_argument(
        "--cost-centers", type=Path, default=CONFIG / "cost-centers.json"
    )
    parser.add_argument(
        "--catalog", type=Path, default=REPO_ROOT / "out" / "catalog.json"
    )
    parser.add_argument("--skip-pricing", action="store_true")
    parser.add_argument(
        "--environment", help="azd environment name (default: the selected one)."
    )
    args = parser.parse_args(argv)

    from lib.ingest import upload_rows

    now = datetime.now(UTC)
    env = get_azd_env(args.environment)

    if not args.skip_pricing:
        path = args.pricing or default_pricing_path()
        pricing = _load_json(path)
        rows = pricing_rows(pricing, now)
        count = upload_rows("Custom-ModelPricing_CL", rows, credential=credential)
        print(f"Loaded {count} price row(s) into ModelPricing_CL from {path.name}.")
        for prefix in unapplied_long_context(pricing):
            print(
                f"Note: {prefix} has long-context prices but no thresholdInputTokens, so every "
                "call is priced at the base rates until FinOps sets it."
            )

    if env.get("SYNC_USER_DIRECTORY", "").lower() == "true":
        print(
            "Skipped UserDirectory_CL: SYNC_USER_DIRECTORY is true, so the collector syncs it from Graph."
        )
    elif args.cost_centers.exists():
        rows = directory_rows(_load_json(args.cost_centers), now)
        count = upload_rows("Custom-UserDirectory_CL", rows, credential=credential)
        print(
            f"Loaded {count} user(s) into UserDirectory_CL from {args.cost_centers.name}."
        )
    else:
        print(
            f"Skipped UserDirectory_CL: {args.cost_centers.name} doesn't exist. Copy "
            "config/cost-centers.example.json to config/cost-centers.json and fill it in; "
            "chargeback falls back to the agent owner's cost center meanwhile."
        )

    if args.catalog.exists():
        rows = catalog_rows(_load_json(args.catalog), now)
        count = upload_rows("Custom-AgentCatalog_CL", rows, credential=credential)
        print(
            f"Loaded {count} agent catalog row(s) into AgentCatalog_CL from {args.catalog.name}."
        )
    else:
        print(
            f"Skipped AgentCatalog_CL: {args.catalog} doesn't exist (script 30 uploads catalog rows when it publishes)."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
