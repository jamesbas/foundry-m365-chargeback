# Copilot instructions

This repo is a demo of Microsoft Foundry agents published to Microsoft 365 Copilot and Teams
from a private Foundry project (Method 2), with user-level observability and chargeback and
no APIM. docs/BUILD-SPEC.md is the source of truth. Read the relevant section before changing
anything, and build one milestone (section 16) at a time.

## Never invent
- API versions, SDK class or method names, REST fields, span attribute names, role IDs, Graph
  permission IDs, or prices. Confirm them in the installed package or on Microsoft Learn.
- If you can't confirm something, write a `# VERIFY: <what and where to check>` comment (or
  `// VERIFY:` in Bicep and KQL) and use an obvious placeholder. Never guess silently.

## Azure and Bicep
- One responsibility per module in infra/modules. Reuse the API versions in infra/foundry.
- Output every name and ID that scripts need. Never output secrets.
- Managed identity and Entra auth everywhere. No keys, no SAS, no local auth.
- infra/main.bicep is resource-group scoped (targetScope = 'resourceGroup') and deploys into
  the existing resource group in AZURE_RESOURCE_GROUP. Never create a resource group in Bicep.
- Tag every resource with azd-env-name. Never hard-code a subscription ID, resource group
  name or tenant ID; read them from `azd env get-values`.
- Teardown never deletes the resource group. It deletes only resources tagged with the
  current azd environment, after confirmation.
- Don't modify infra/foundry beyond adding outputs, a tags parameter and the observability
  settings in BUILD-SPEC 6.2. Record any change in SOURCE.md.
- M11 and M12 stay behind deployMockTools and deployToolGateway (default false). With both off,
  provisioning must not create any of their resources.

## Scripts
- Python 3.11 with type hints, ruff, pytest. PowerShell 7 with Set-StrictMode and
  $ErrorActionPreference = 'Stop'.
- Scripts are idempotent, read settings from `azd env get-values`, and print what they changed.
- Anything that calls the Foundry project endpoint must first check that the endpoint is
  reachable and, if not, exit with "Run this from inside the VNet (jump box, VPN or
  ExpressRoute)".
- Use DefaultAzureCredential. The Foundry data-plane token scope is https://ai.azure.com/.default.

## Telemetry and privacy
- Never log prompts, replies, headers or tokens. Only the span attributes defined in
  BUILD-SPEC section 7.2 may hold user IDs.
- User IDs are for attribution only, never for authorization decisions.
- The mock MCP server in tools/ serves synthetic data only. Never connect it to real data, and
  never treat x-chargeback-* headers as authentication.

## KQL
- Use workspace table names (AppDependencies, AppRequests, Properties), not Application
  Insights names.
- Every function file starts with a header comment and has a datatable() fixture test.
- Chargeback rows always carry AttributionMethod and Confidence.

## Docs
- Keep README's automated-vs-manual table and docs/demo-runbook.md in step with the scripts.
