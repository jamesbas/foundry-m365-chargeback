# Source of `infra/foundry`

| | |
|---|---|
| Upstream repo | [microsoft-foundry/foundry-samples](https://github.com/microsoft-foundry/foundry-samples) |
| Path | `infrastructure/infrastructure-setup-bicep/19-private-network-agent-tools` |
| Commit | `cdf2bf2490a4ba5d4ce0b01e0a3d846d293c171b` (2026-11-06, "Align template 19 CA trust with public preview (#1147)") |
| Vendored on | 2026-12-01 |
| License | MIT, Copyright (c) 2025 Microsoft Corporation. The upstream repo's root `LICENSE` is copied to [LICENSE](LICENSE); the template files carry no per-file license header. |

`infra/main.bicep` calls this template as a module (BUILD-SPEC section 6.1). The template keeps its
API versions; don't upgrade them in this repo.

## What was vendored

Per BUILD-SPEC 6.1, only `main.bicep`, `main.bicepparam` and `modules-network-secured/`.

Left out, available upstream at the same commit:
- [README](https://github.com/microsoft-foundry/foundry-samples/blob/cdf2bf2490a4ba5d4ce0b01e0a3d846d293c171b/infrastructure/infrastructure-setup-bicep/19-private-network-agent-tools/README.md),
  including the account deletion and capability-host cleanup guidance.
- [Testing guide](https://github.com/microsoft-foundry/foundry-samples/blob/cdf2bf2490a4ba5d4ce0b01e0a3d846d293c171b/infrastructure/infrastructure-setup-bicep/19-private-network-agent-tools/tests/TESTING-GUIDE.md)
  and the `tests/` scripts.
- The sample tool servers: `mcp-http-server/`, `openapi-server/`, `a2a-server/` and
  `azure-function-server/`.
- `scripts/private-ca-trust/`, `add-project.bicep`, `createCapHost.sh`, `deleteCapHost.sh`,
  `get-existing-resources.ps1`, `diagrams/`, the compiled `azuredeploy.json` and the portal files.

## Changes from upstream

Every change is marked in the code with a `[foundry-m365-chargeback]` comment or is a `tags`
parameter. Re-apply them if you re-vendor a newer commit. Change 3 is an approved exception to the
"outputs, tags and 6.2 settings only" rule in `.github/copilot-instructions.md`.

### 1. `tags` parameter on every resource (allowed by BUILD-SPEC 6.1)

- `main.bicep`: new `param tags object = {}`, passed to every module that creates resources:
  `vnet`, `keyVault`, `aiAccount`, `aiDependencies`, `privateEndpointAndDNS`, `acr`,
  `applicationInsights`, `monitorPrivateLink` and `aiProject`.
- New `param tags object = {}` and `tags: tags` on every created resource in `modules-network-secured/`:
  - `vnet.bicep`: the virtual network. `network-agent-vnet.bicep` passes the tags through.
  - `key-vault.bicep`: the Key Vault.
  - `ai-account-identity.bicep`: the account and the model deployment.
  - `ai-project-identity.bicep`: the project.
  - `standard-dependent-resources.bicep`: Cosmos DB, AI Search and Storage.
  - `private-endpoint-and-dns.bicep`: the private endpoints. It also passes tags to each
    `private-dns-zone.bicep` call, which tags the zone and its VNet link.
  - `container-registry.bicep`: the registry, its private endpoint, DNS zone and VNet link.
  - `application-insights.bicep`: the Log Analytics workspace and Application Insights.
  - `monitor-private-link-scope.bicep`: the private link scope, DNS zones, VNet links and private endpoint.
- Resources that don't accept tags are unchanged: subnets, connections, capability hosts, DNS zone
  groups, scoped resources and role assignments.
- Not changed: `existing-vnet.bicep`, `subnet.bicep` and the `*-unique.bicep` modules. This repo's
  path through the template doesn't create resources with them.

### 2. Outputs (allowed by BUILD-SPEC 6.1)

The upstream `main.bicep` outputs only the Key Vault name and ID. Added:
- **Account and project:** `accountName`, `accountId`, `projectName`, `projectId`,
  `projectEndpoint`, `projectPrincipalId`.
- **Network:** `vnetId`, `vnetName`, `peSubnetId`, `agentSubnetId`, `mcpSubnetId`.
- **Registry:** `containerRegistryName`, `containerRegistryLoginServer`. Both are empty when
  `enableContainerRegistry` is false.
- **Observability:** `logAnalyticsWorkspaceId`, `appInsightsId`, `appInsightsConnectionString`,
  `privateLinkScopeId`.
- **Extras:** `modelDeploymentName` and `appInsightsName`.

Supporting module outputs:
- `ai-account-identity.bicep` gained `modelDeploymentName`.
- `application-insights.bicep` gained `appInsightsConnectionString`. Azure Monitor docs say "the
  connection string isn't considered a security token or key".

`projectEndpoint` uses the documented format
`https://<resource-name>.services.ai.azure.com/api/projects/<project-name>` ("Microsoft Foundry SDKs
and endpoints" on Microsoft Learn). The template sets the account's custom subdomain to the
account name. The deployed project's `AI Foundry API` endpoint matched this format in M1.

### 3. Private endpoint region (approved exception, 2026-12-01)

BUILD-SPEC allows only outputs, a tags parameter and the 6.2 observability settings. This change
was approved separately. It ports the upstream template 15 fix (#657, "honor location param for
private endpoints") that template 19 doesn't have yet at this commit.

- **Why:** `private-endpoint-and-dns.bicep` hard-coded `location: resourceGroup().location` on its
  private endpoints. With the resource group in eastus2 and the deployment (and VNet) in eastus,
  Azure rejected the endpoints with `InvalidResourceReference` ("both resources are in the same
  region").
- **What changed:**
  - `private-endpoint-and-dns.bicep`: new `param location string = resourceGroup().location`, which
    keeps upstream's default. All six private endpoints use it.
  - `main.bicep`: passes `location: location` to `privateEndpointAndDNS`.
- **When to drop it:** once upstream template 19 includes the fix.

### 4. Observability settings (allowed by BUILD-SPEC 6.2; milestone M2)

BUILD-SPEC 6.2 says to pass settings as template parameters where possible. The template had none
for these, so M2 added them. Every default keeps upstream behavior; `infra/main.bicep` sets the
6.2 values.

| Template parameter (`main.bicep`) | Module parameter (`application-insights.bicep`) | Upstream behavior | Value passed by this repo |
|---|---|---|---|
| `appInsightsDisablePublicIngestion` (default `true`) | `disablePublicIngestion` (existing) | Hard-coded `true` | `!appInsightsIngestionPublic` (default `true`) |
| `appInsightsDisableLocalAuth` (default `false`) | `disableLocalAuth` → `DisableLocalAuth` | Local auth on | `true` |
| `logRetentionDays` (default `30`) | `logRetentionDays` → workspace `retentionInDays` | Hard-coded `30` | `logRetentionDays` |
| `createAppInsightsApiKeyConnection` (default `true`) | `createApiKeyConnection` (gates the account connection) | Always created | `false` |

**Why the account connection is switched off.** It uses `authType: 'ApiKey'` with the connection
string as the key, so it stops working once local auth is disabled. It's also shared to all
projects (`isSharedToAll: true`), so it counted as the project's single allowed AppInsights
connection. `infra/modules/foundry-appinsights-connection.bicep` replaces it with a project
connection that uses `ProjectManagedIdentity`.

Switching it off doesn't remove a connection that's already deployed. In M2 the existing
`<account>-appinsights` connection was deleted once with `az rest --method delete` before
provisioning.

## Known template behavior to keep in mind

- **Names.** Names come from `resourceGroup().id` only (`uniqueSuffix`), and the private DNS zones
  have fixed names. Use one azd environment per resource group; `scripts/00-check-prereqs.ps1`
  enforces it.
- **Model defaults.** Template 19 defaults to `gpt-4o-mini`. `infra/main.bicep` always passes the
  BUILD-SPEC section 5 values (`gpt-4.1`). The template deploys one model only; extra deployments
  (`gpt-6.2-sol` by default, for the hosted agent) come from `infra/modules/model-deployments.bicep`
  on the same account, so the vendored files are unchanged.
- **Tracing stack (always deployed).** Template 19 always creates Log Analytics, Application Insights
  with private-only ingestion, and an Azure Monitor Private Link Scope. With the M2 settings above,
  Application Insights local auth is off and there's no key-based connection.
- **Smart detector rule.** Application Insights auto-creates a "Failure Anomalies" smart detector
  alert rule, and Storage auto-creates an Event Grid system topic. Neither carries the
  `azd-env-name` tag, so teardown (M10) must remove them explicitly.
- **AI Search local auth.** AI Search is created with `disableLocalAuth: false` and `aadOrApiKey`
  auth. Foundry connects with Entra ID (AAD), but Search API keys stay enabled. That's upstream
  behavior, not changed here.
- **Key Vault.** Upstream defaults `enableKeyVault` to `true`. `infra/main.bicep` passes `false`
  (BUILD-SPEC 5).
- **Container registry.** `infra/main.bicep` passes `enableContainerRegistry` (default `true`) and
  `developerIpCidr` (default empty). That deploys the private Premium registry, reachable only
  through its private endpoint; push images from the jump box.
- **`mcp-subnet`.** It's delegated to `Microsoft.App/environments`, which the internal Container Apps
  environment in M11 needs.
- **Region.** `location` must be on the template's `@allowed` list. `scripts/00-check-prereqs.ps1`
  reads the list from this file.
- **Teardown.** Purge the account, then allow about 20 minutes for the capability host to unlink
  from the subnets before deleting the VNet. A purge right after creation took about 50 minutes
  in M1.

## Hosted agent sample adoption (M5)

`agents/hosted-agent` is adapted from the foundry-samples Python Activity echo sample,
`samples/python/hosted-agents/bring-your-own/activity/echo` at commit
`a529d54ad6e3b0e566b2a66d0546f537e39d8c40` (MIT), as "Add a protocol adapter to your hosted agent"
(Microsoft Learn) directs. It isn't part of template 19; it's recorded here because it changes how
the template's private registry is used.

| Sample file | Here | Changes |
|---|---|---|
| `src/echo-activity/main.py` | `src/main.py` | Echo replaced by one model call per message inside the `chargeback.turn` span (`src/chargeback_telemetry.py`). Generic error reply instead of exception details. No message text in logs unless `LOG_MESSAGE_CONTENT=true` |
| `src/echo-activity/Dockerfile` | `Dockerfile` | Local runs only. Copies `src/` from the agent root; otherwise the same (`python:3.13-slim`, port 8088, bytecode precompile) |
| `src/echo-activity/requirements.txt` | `requirements.txt` | `azure-ai-agentserver-activity==1.0.0` (GA) instead of `1.0.0b1`, every package pinned, `azure-ai-projects` added, `python-dotenv` and `debugpy` dropped |
| `azure.yaml` (agent service) | `agent.yaml` | Same protocol (`activity` 2.0.0), size, `codeConfiguration` (`python_3_13`, `main.py`) and `PYTHONNOUSERSITE`; model deployment and telemetry variables added |

**Deviation 1 from BUILD-SPEC 7.2: no `azd deploy`.** The sample deploys with `azd deploy` and
its README says the azd extension then registers an Azure Bot (`<agent>-bot-uai`) and a Teams
channel. In `azure.ai.agents` 1.2.0 that happens for every Activity-protocol agent with no opt-out
(`internal/project/service_target_agent.go`, Azure/azure-dev). Method 2 publishing doesn't use a
Bot resource (the M4 publish created none), and BUILD-SPEC 7.2 says not to create one.
`scripts/20-deploy-hosted-agent.ps1` creates versions with the `azure-ai-projects` SDK instead.
Approved by the repo owner in M5.

**Deviation 2: source-code deployment, not an image from the private registry.** BUILD-SPEC 7.2
says to build the image on the jump box and push it to template 19's private registry. In M5,
every image version reported `active` but failed every session with `agent_version_failed`, with
no further detail, even after:

- pushing Docker schema 2 media types instead of OCI (Docker 29's containerd image store pushes
  OCI; microsoft/Foundry-Agent-Solution-Templates reports Foundry rejects OCI manifests);
- pinning the image by digest;
- adding a `ContainerRegistry` project connection (managed identity) to the registry;
- granting AcrPull to the agent identity as well as the project identity.

The same image started and passed `/readiness` on the jump box, and the same code deployed as
source (`create_version_from_code`, `remote_build`, `python_3_13`) started sessions and produced
the `chargeback.turn` span. "Set up private networking for Foundry Agent Service" also says
to use source-code deployment or a prebuilt image for private setups. So script 20 uploads
`src/` and `requirements.txt` as a deterministic ZIP; the Dockerfile is for local runs only and
the registry stays available for M11. The experiment's connection and role assignment were
removed. Approved by the repo owner in M5.
**Environment variable names.** The platform reserves the `FOUNDRY_` and `AGENT_` prefixes
("azure.yaml reference for hosted agents"), so the model deployment is `MODEL_DEPLOYMENT_NAME`
rather than BUILD-SPEC's `FOUNDRY_MODEL_NAME`. `APPLICATIONINSIGHTS_AUTH_MODE=entra` is set because
`azure-ai-agentserver-core` 2.3.0 exports to Application Insights with the agent's managed identity
only in that mode, and the template's Application Insights has local auth disabled.
