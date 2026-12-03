# Architecture

![Method 2: observability and chargeback](images/method-02b-observability-chargeback.png)

*Target architecture for a customer, shown as Contoso. This demo builds everything shown except the customer's existing APIM,
Snowflake Cortex MCP over AWS PrivateLink and the phase-2 AI gateway. M11 and M12 add an optional
mock of the Snowflake tool path.*

The source of truth for every detail is [BUILD-SPEC.md](BUILD-SPEC.md) (sections 2, 6 and 9). For
why the demo uses Method 2, and how it compares with the other ways to connect Microsoft 365
Copilot and Teams to a private Foundry project, see [why-method-2.md](why-method-2.md).

## What gets deployed

```mermaid
flowchart LR
  subgraph M365["Microsoft 365 tenant"]
    U["Test users"] --> CH["Teams / Microsoft 365 Copilot"]
    PV[("Purview audit<br/>C1")]
    AUR["Agents usage report<br/>C2 (manual, optional)"]
  end
  CH -- "Activity Protocol over public HTTPS<br/>source-IP filtered + token validated" --> ROUTE
  subgraph AZ["Existing resource group"]
    subgraph FDY["Foundry account (public network access disabled)"]
      ROUTE["Activity route<br/>enable_m365_public_endpoint"]
      PA["Prompt agent<br/>gpt-4.1"]
      HA["Hosted agent<br/>native Activity + Fix 2 spans<br/>gpt-6.2-sol"]
      MD[("Model deployments<br/>gpt-4.1, gpt-6.2-sol")]
    end
    subgraph VNET["Foundry VNet (template 19)"]
      PE["Private endpoints"]
      AS["Delegated agent subnet"]
      MCP["Mock Snowflake MCP (optional, M11)<br/>internal Container Apps on mcp-subnet"]
    end
    subgraph JVNET["Jump box VNet (peered)"]
      JB["Jump box VM (Bastion)"]
      FNI["Collector subnet"]
      TGW["APIM tool gateway (optional, M12)<br/>internal mode, apim-subnet"]
    end
    AI[("Application Insights<br/>local auth off, private ingestion")]
    LAW[("Log Analytics<br/>custom tables, KQL functions,<br/>trace content filter")]
    FN["Audit collector (Function)<br/>managed identity"]
    WB["Workbook<br/>showback + chargeback"]
  end
  ROUTE --> PA
  ROUTE --> HA
  PA --> MD
  HA --> MD
  PA -. "C3 server-side traces" .-> AI
  HA -. "C3 + C4 code spans" .-> AI
  AI --> LAW
  FN -- "Graph audit log query" --> PV
  FN -- "Logs Ingestion API (DCR)" --> LAW
  JB -- "create, deploy, publish<br/>through private endpoints" --> PE
  PE --> FDY
  PA -. "MCP tool call (data proxy)" .-> TGW
  HA -. "MCP tool call + x-chargeback-* headers" .-> TGW
  TGW -- "request ID header" --> MCP
  TGW -. "C6 requests, traces, metric" .-> AI
  MCP -. "C6 chargeback.tool.call spans" .-> AI
  LAW --> WB
```

| Area | Resources | Built by |
|---|---|---|
| Private Foundry | Foundry account and project with public network access **disabled**, BYO VNet (`agent-subnet`, `pe-subnet`, `mcp-subnet`), private endpoints and DNS zones, Standard-setup Cosmos DB, AI Search and Storage, private Premium container registry | Vendored foundry-samples template 19 (`infra/foundry`, see `SOURCE.md`) |
| Models | `gpt-4.1` (template's primary deployment, used by the prompt agent) and `gpt-6.2-sol` (used by the hosted agent) | Template 19 plus `infra/modules/model-deployments.bicep` |
| Observability | The template's Log Analytics workspace, Application Insights (local auth off, private ingestion through the private link scope), the project's tracing connection (project managed identity), Foundry diagnostic settings | `observability.bicep`, `foundry-appinsights-connection.bicep` |
| Data plumbing | Five custom tables, a Direct DCR for the Logs Ingestion API, 10 saved KQL functions, the chargeback workbook | `custom-tables.bicep`, `dcr.bicep`, `kql-functions.bicep`, `workbook.bicep` |
| Privacy | Workspace transformation DCR that strips `gen_ai` message attributes; `AppGenAIContent` set to a protected table with 4-day retention | `trace-content-filter.bicep`, `scripts/07-protect-trace-content.ps1` (postprovision hook) |
| Audit collector (C1) | Flex Consumption Function (Python 3.11), system-assigned identity, identity-based storage behind a blob private endpoint, VNet-integrated in the jump box VNet | `audit-collector.bicep`, `collector/` |
| Operator access | Bastion and an Ubuntu jump box in a peered VNet linked to every private DNS zone | `jumpbox.bicep` |
| Agents | `demo-prompt-agent` (scripts 10, 30) and `demo-hosted-agent` (native Activity, source-code deployment, scripts 20, 25, 30) | `agents/`, `scripts/` |
| Mock tool (M11, optional) | Internal Container Apps environment on `mcp-subnet`, the `mock-snowflake-mcp` app with a user-assigned identity (AcrPull, Monitoring Metrics Publisher), a private DNS zone for the environment's default domain linked to both VNets | `mock-tools.bicep`, `aca-private-dns.bicep`, `tools/mock-snowflake-mcp/`, script 15 |
| Tool gateway (M12, optional) | APIM Developer in internal mode in `apim-subnet` of the jump box VNet (the template re-applies its own subnet list, so the gateway can't live in the Foundry VNet), its NSG, an Application Insights logger with the APIM managed identity, gateway logs to the workspace, a private DNS zone for the gateway host. When the gateway is on, the agents' MCP tool calls go through APIM. With the gateway off, they go straight to the mock | `tool-gateway.bicep`, `jumpbox.bicep`, `apim/policies/mcp-tool-gateway.xml` |

Everything carries the `azd-env-name` tag. `infra/main.bicep` is resource-group scoped and
deploys into the existing group in `AZURE_RESOURCE_GROUP`; nothing in the repo creates or
deletes a resource group.

## One turn, end to end

```mermaid
sequenceDiagram
  autonumber
  participant U as User (Teams or M365 Copilot)
  participant CH as Microsoft channel service
  participant F as Foundry Activity route
  participant A as Agent (prompt or hosted)
  participant M as Model
  participant T as App Insights / Log Analytics
  participant P as Purview audit
  participant C as Audit collector
  U->>CH: Message
  CH->>F: Activity over public HTTPS (IP-filtered)
  F->>F: Validate channel token, tenant and RBAC (user is known here)
  F->>A: Route to the active agent version
  A->>M: Model call(s)
  A-->>T: C3 server-side spans (tokens; no documented user field)
  A-->>T: C4 hosted-agent span (user ID + tokens)
  A->>CH: Reply (separate outbound call)
  CH-->>P: C1 audit record (user, agent, time)
  C->>P: Graph audit log query (hourly)
  C->>T: Logs Ingestion API to CopilotAudit_CL
```

## Capture points

| # | Source | Lands in | User ID? | Status in this demo |
|---|---|---|---|---|
| C1 | Purview audit, Copilot interaction records | `CopilotAudit_CL` | Yes (UPN; object ID when the record carries a GUID) | Collector deployed; waiting on the Graph admin grant |
| C2 | Microsoft 365 admin center Agents usage report | `AgentsUsageReport_CL` | UPN, per agent | Optional manual CSV import (script 51) |
| C3 | Foundry server-side tracing | `AppDependencies` / `AppRequests` | None documented (Fix 1 is test T2) | Working; message attributes stripped at ingestion |
| C4 | Hosted-agent `chargeback.turn` span | `AppDependencies` | `aadObjectId` and `x-agent-user-id` (Fix 2) | Working |
| C5 | AI gateway for the agent's model calls (APIM or Azure AI Gateway) | Gateway logs and metrics | No: the caller is the project identity | **Out of scope in this demo** (`enableModelGateway = false` deploys nothing). Not ruled out by Method 2; see [Gateway positions](#gateway-positions-and-c5) |
| C6 | Tool-call telemetry (mock MCP, APIM) | `AppDependencies` (mock spans); `AppRequests`, `AppTraces`, `AppMetrics` and `ApiManagementGatewayLogs` (APIM) | Header hint (hosted agent) or token | Working for direct calls with M11 and M12: the hosted agent's calls carry the user, the prompt agent's carry only the agent name |

## Gateway positions and C5

Method 2 removes only one of the three places APIM can sit, the one **in front of the agent**,
because Microsoft 365 channel traffic arrives on a Foundry-managed route. The other two still
work with Method 2:

| Position | In this demo | Notes |
|---|---|---|
| In front of the agent (front door) | Not possible with Method 2 | Needed for per-user quotas, throttling and a gateway-verified identity. Methods 4 and 6B keep it. Even there, it sees one request per agent call, not the model calls inside the run or the reply that goes back to Teams separately |
| Behind the agent, on its model calls (AI gateway, **C5**) | **Out of scope**: `enableModelGateway = false` deploys nothing | Compatible with Method 2. It would add per-project or per-agent token limits, routing and failover across deployments, PTU spillover, semantic caching and content safety for every model call. It never sees the user (the on-behalf-of token goes to tools, not the model gateway). Some Foundry features (Foundry IQ, agent memory, guardrails) don't support connected models, and the gateway must be reachable from Foundry's managed inference plane, not just the VNet. Start with *Bring your own model to Foundry Agent Service* and *Configure Azure AI Gateway in your Foundry resources* |
| Behind the agent, on its tool calls (C6) | Optional M12: an internal APIM in front of the mock MCP server | Shows how a tool gateway logs tool calls, and learns the user only when the agent sends it |

C5 was left out to keep the demo focused on what's new about Method 2: user attribution without
a front door. If you add it, its logs give a second, independent record of tokens per model call
alongside C3, but they don't carry the user, so attribution still goes through Fix 1, 2 or 3. The full
comparison is in [why-method-2.md](why-method-2.md#method-2-removes-one-gateway-position-not-the-ai-gateway).

## Trust boundaries

- **Inbound to the agents.** With public network access disabled, only the Activity Protocol
  route is public, and only for Microsoft's channel service: it's source-IP filtered and token
  validated, then `BotServiceRbac` checks the user's Foundry Agent Consumer role (Shared scope).
  The Responses route, the management API and everything else stay private (smoke test S1).
- **Operators** reach the project only from inside the network (the jump box through Bastion).
  The jump box VM's own identity has no Foundry roles; operators sign in as themselves.
- **Telemetry** goes to Application Insights with Entra-only ingestion through the private link
  scope, under two identities: the project's managed identity (C3) and the hosted agent's
  identity (C4). Both have Monitoring Metrics Publisher.
- **User IDs in telemetry** are for attribution only, never authorization. Foundry has already
  authorized the caller before an agent runs.
- **The audit collector** is the most privileged component (`AuditLogsQuery.Read.All` reads the
  whole tenant's audit log). It uses a managed identity, no secrets, and storage with shared-key
  access off.

## Deviations from the original plan (all recorded in BUILD-SPEC and `infra/foundry/SOURCE.md`)

- The hosted agent isn't an azd service: the azd agents extension always creates an Azure Bot,
  and Method 2 doesn't use one. Script 20 creates source-code versions with the
  `azure-ai-projects` SDK, because image versions from the private registry never started.
- The audit collector and the jump box run in a peered VNet in a second region (eastus2) where
  VM capacity was available; the Foundry account is in eastus.
- Graph permissions are granted by script 05 (`useGraphBicepExtension = false`) because the
  operator isn't a directory admin in the demo tenant.
- Content filtering (`trace-content-filter.bicep`, script 07) was added after M7 showed message
  text in C3 spans.
