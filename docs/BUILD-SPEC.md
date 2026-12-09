# Build spec: Foundry agents published to Microsoft 365 Copilot and Teams (Method 2) with observability and chargeback without APIM

| | |
|---|---|
| **Purpose** | Give GitHub Copilot in VS Code everything it needs to build a demo repo as Infrastructure as Code. The repo shows Method 2: a private Foundry project publishes its agents to Microsoft 365 Copilot and Teams through the REST API, then captures user-level agent and LLM usage for showback and chargeback, with no APIM in front of the agent. |
| **Audience** | Jaime Basilico (builder), GitHub Copilot (agent mode), customer platform and FinOps teams (demo viewers) |
| **Companion document** | *Publishing Microsoft Foundry agents to Microsoft 365 Copilot and Teams: options for a private Foundry deployment*, sections "Method 2" and "Method 2: Observability and chargeback without APIM". A public summary of it, without customer details, is [why-method-2.md](why-method-2.md) |
| **Style references** | [aionic/APIM-Demo](https://github.com/aionic/APIM-Demo) (modular IaC, workbook, smoke and teardown scripts, telemetry walkthrough) and [jamesbas/convbipoc](https://github.com/jamesbas/convbipoc) (private Foundry, Bicep, Python agent scripts, "what's automated vs manual" table) |
| **Suggested repo name** | `foundry-m365-publish-chargeback-demo` |
| **Version** | 1.2, December 1, 2026. Adds an optional mock Snowflake MCP tool (M11, Section 6.9) and an optional APIM tool gateway for C6 (M12, Section 6.10), and moves the Foundry base to template 19, which supports tools behind the VNet. Version 1.1 added deployment into an existing resource group (Section 5.1) and a teardown that never deletes it (Section 14) |

---

## 0. How to use this spec with GitHub Copilot

1. Create an empty GitHub repo. Copy this file to `docs/BUILD-SPEC.md`.
2. Create `.github/copilot-instructions.md` from Appendix A. Copilot reads it on every request.
3. In VS Code, install: GitHub Copilot and Copilot Chat, GitHub Copilot for Azure (it includes the Microsoft Foundry skill, which Microsoft Learn recommends for private networking and hosted agent work), Bicep, Azure Developer CLI, Python, PowerShell, and a Kusto (KQL) language extension.
4. Build **one milestone at a time** with Copilot in agent mode (Section 16). Each milestone has a ready-to-paste prompt and a "done when" check. Review every diff before you accept it.
5. **VERIFY markers.** Anything marked **VERIFY** in this spec is a detail that wasn't confirmed in Microsoft documentation when this spec was written (an SDK method name, a span attribute, a response field). Copilot must check it against current docs or the installed SDK. If it can't confirm the detail, it should leave a `# VERIFY:` comment in the code, not invent a value.
6. Where to run commands:
   - **Anywhere** (laptop or CI): `azd provision`, Bicep, Log Analytics queries, the audit collector.
   - **From inside the network only** (jump box, VPN or ExpressRoute): anything that calls the Foundry project endpoint, because public network access is disabled. That includes creating agents, deploying the hosted agent, publishing, and granting agent access.
7. **Deployment target.** The demo deploys into an **existing resource group** that you set in the azd environment (Section 5.1). `infra/main.bicep` is resource-group scoped. No file in the repo contains a subscription ID, resource group name or tenant ID. Teardown never deletes the resource group (Section 14).
8. **Optional tool path.** M11 and M12 add a mock Snowflake MCP server and an optional APIM gateway in front of it. They're off by default (`deployMockTools`, `deployToolGateway`), and the core demo (M0–M10) doesn't need them. The demo never connects to a real Snowflake account.

---

## 1. What the demo proves

### Why this demo exists

Microsoft 365 Copilot and Teams can only call agent endpoints that are routable over the public internet, so a Foundry project with public network access disabled can't publish from the portal. Of the roughly ten ways to connect them, REST API publishing with `enable_m365_public_endpoint` (Method 2) is Microsoft's documented, GA path for private projects, and the preferred native one. But it leaves no place for APIM in front of the agent, which is where many organizations capture user-level usage for chargeback. This demo proves Method 2 on a private project and measures how well user-level showback and chargeback can be rebuilt without APIM (Fix 1, 2 and 3). The distinction that matters: per-user *tracking* can work without APIM, but per-user *enforcement* (token quotas, throttling) needs a gateway in front of the agent, which means Method 6B. Method 2 removes only that front-door position: an AI gateway on the agent's model calls (C5) or tool calls (C6) still fits, so large organizations can keep central model governance. The comparison of all the methods and the decision guide are in [why-method-2.md](why-method-2.md).

### Goals

| # | Goal | Proof in the demo |
|---|---|---|
| G1 | Foundry runs privately: Standard setup, BYO VNet, public network access (PNA) disabled | `publicNetworkAccess = Disabled` on the Foundry account; no public IP, DNAT or reverse proxy in the VNet |
| G2 | Two agent types | A **prompt agent** (no code) and a **hosted agent** (Python, native Activity protocol) |
| G3 | Method 2 publishing | Both agents published with `enable_m365_public_endpoint` plus a Bot Service authorization scheme, then `POST …/microsoft365/publish` |
| G4 | Telemetry lands in one Log Analytics workspace | C1 (Purview audit), C3 (Foundry server-side traces) and C4 (hosted-agent spans with the user's ID). C2 (Agents usage report) is optional and manual. |
| G5 | Showback and chargeback | A workbook shows tokens and cost by agent and model (showback). It also shows tokens and cost by user and cost center (chargeback), with every row labeled by attribution method and confidence. |
| G6 | Answer the pilot exit criterion | Scripted tests decide whether Fix 1, Fix 2 or Fix 3 delivers per-user attribution, and write the results to a findings report |
| G7 (optional) | Show the tool path without a real Snowflake account | A mock Snowflake MCP server on an internal Container Apps environment in the VNet (M11), optionally behind a private APIM tool gateway that logs each tool call (C6, M12) |

### Non-goals (state these in the README)

- **Per-user token quotas or throttling.** They aren't possible in Method 2, because enforcement needs a gateway in front of the agent. Use Method 6B for agents that need them. Per-user *tracking* (showback and chargeback) doesn't need APIM: hosted agents get it through Fix 2, and prompt agents approximately through Fix 3, or exactly if Fix 1 holds. Method 6B is also the choice when an agent has to stay a prompt agent but needs exact per-user chargeback, or when policy requires a gateway-verified user identity.
- **Any gateway in front of the agent.** That would be Method 4.
- **C5**, the AI gateway on the agent's model calls. The repo carries a disabled feature flag only (Section 6.8). It's out of scope to keep the demo focused on user attribution without a front door, not because Method 2 rules it out: Method 2 removes only the gateway position *in front of* the agent, and a gateway on the agent's model calls (C5) or tool calls (C6) still works. The README and `docs/why-method-2.md` explain the three gateway positions.
- **A real Snowflake account or the customer's real Snowflake path** (Snowflake Cortex MCP over AWS PrivateLink). The demo stands in for it with a mock MCP server that returns synthetic data (M11, optional) and, optionally, a private APIM in front of it (M12).
- **Production hardening:** multi-region, customer-managed keys, private Log Analytics query access, Agent 365 autopilots.

---

## 2. Architecture

```mermaid
flowchart LR
  subgraph M365["Microsoft 365 tenant"]
    U["Test users"] --> CH["Teams / Microsoft 365 Copilot"]
    PV[("Purview audit<br/>C1")]
    AUR["Agents usage report<br/>C2 (manual, optional)"]
  end
  CH -- "Activity Protocol over public HTTPS<br/>source-IP filtered + token validated" --> ROUTE
  subgraph AZ["Azure subscription"]
    subgraph FDY["Foundry account (PNA disabled)"]
      ROUTE["Activity route<br/>enable_m365_public_endpoint"]
      PA["Prompt agent"]
      HA["Hosted agent<br/>native Activity + Fix 2 spans"]
      MD[("Model deployment")]
    end
    subgraph VNET["VNet"]
      PE["Private endpoints"]
      AS["Delegated agent subnet"]
      JB["Jump box (Bastion)"]
      MCP["Mock Snowflake MCP (optional, M11)<br/>internal Container Apps on mcp-subnet"]
      TGW["APIM tool gateway (optional, M12)<br/>internal VNet mode"]
    end
    AI[("Application Insights<br/>local auth disabled")]
    LAW[("Log Analytics<br/>custom tables + KQL functions")]
    FN["Audit collector (Function)<br/>managed identity"]
    WB["Workbook<br/>showback + chargeback"]
  end
  ROUTE --> PA
  ROUTE --> HA
  PA --> MD
  HA --> MD
  PA -. "tool calls (optional)" .-> TGW
  HA -. "tool calls (optional)" .-> TGW
  TGW -. "direct to the mock when M12 is off" .-> MCP
  MCP -. "C6 tool-call spans" .-> AI
  TGW -. "C6 gateway logs" .-> AI
  PA -. "C3 server-side traces" .-> AI
  HA -. "C3 + C4 code spans" .-> AI
  AI --> LAW
  FN -- "Graph audit log query" --> PV
  FN -- "Logs Ingestion API" --> LAW
  JB -- "create / publish via private endpoint" --> PE
  PE --> FDY
  LAW --> WB
```

**One turn, end to end**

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
  C->>P: Graph audit log query (scheduled)
  C->>T: Logs Ingestion API to CopilotAudit_CL
```

Copy `method-02b-observability-chargeback.png` from the companion document into `docs/images/` and reference it from `docs/architecture.md` and the README with this caption: *"Target architecture for a customer, shown as Contoso. This demo builds everything shown except the customer's existing APIM, Snowflake Cortex MCP over AWS PrivateLink and the phase-2 AI gateway. M11 and M12 add an optional mock of the Snowflake tool path."* Without the caption, readers assume the diagram is what gets deployed.

### Capture points in this demo

| # | Source | In the demo? | How it's built |
|---|---|---|---|
| C1 | Purview audit: Copilot interaction records | **Yes** | Audit collector Function, Graph audit log query, `CopilotAudit_CL` |
| C2 | Microsoft 365 admin center Agents usage report | Optional | Manual CSV export, import script, `AgentsUsageReport_CL` |
| C3 | Foundry server-side tracing | **Yes** | Project connection to Application Insights (project managed identity) |
| C4 | Hosted-agent telemetry (Fix 2) | **Yes** | OpenTelemetry span `chargeback.turn` from the hosted agent's code |
| C5 | AI gateway on the agent's model calls (compatible with Method 2) | No (flag only; out of scope) | `enableModelGateway = false` |
| C6 | Tool-call telemetry (at the customer: APIM in front of Snowflake MCP) | Optional | The mock MCP server's own spans (M11), plus APIM gateway logs when `deployToolGateway = true` (M12). No real Snowflake |

---

## 3. Facts the build depends on

The **Status** column says whether a fact is confirmed in Microsoft documentation or needs to be validated during the demo.

| Fact | Source | Status |
|---|---|---|
| With PNA disabled, `enable_m365_public_endpoint` opens a source-IP-filtered public path **only** for the Activity Protocol route. Responses, Invocations, A2A, MCP and the management APIs stay private. | [REST publish](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/publish-copilot-virtual-network) | Confirmed |
| The PATCH **replaces** `protocol_configuration` and `authorization_schemes`, so the script must re-send everything it wants to keep (`responses`, `AzureRbac`). | Same | Confirmed |
| Only one of `BotService`, `BotServiceRbac`, `BotServiceTenant` can be set at a time. For `BotServiceRbac`, **Foundry Agent Consumer** is the least-privilege role for users. | [Endpoint authorization](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/configure-agent-endpoint-authorization) | Confirmed |
| Run the publish REST calls from a client that can reach the project's private endpoint. | REST publish | Confirmed |
| Server-side tracing starts once Application Insights is connected to the project, with no code changes. | [Set up tracing](https://learn.microsoft.com/en-us/azure/foundry/observability/how-to/trace-agent-setup) | Confirmed |
| The Bicep/ARM Application Insights connection must use `category: AppInsights`, `authType: ProjectManagedIdentity`, and the full connection string in `metadata.ApplicationInsightsConnectionString`. The project identity needs **Monitoring Metrics Publisher**. | [Entra trace ingestion](https://learn.microsoft.com/en-us/azure/foundry/observability/how-to/trace-ingestion-entra-authentication) | Confirmed |
| Hosted agents emit traces under **two** identities: the project managed identity (server-side) and the **agent identity** (code). Both need Monitoring Metrics Publisher when local auth is disabled. | Same | Confirmed |
| Foundry injects `APPLICATIONINSIGHTS_CONNECTION_STRING` into hosted-agent containers when project monitoring is configured. It can't be overridden. | [Hosted agent telemetry](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/configure-hosted-agent-telemetry) | Confirmed |
| On container protocol 2.0.0, every request carries `x-agent-user-id`: a "global, per-user identifier for the current caller", generated by the platform from verified identity. It's **opaque**. | [Hosted agent runtime contract](https://learn.microsoft.com/en-us/azure/foundry/agents/concepts/hosted-agent-contract) | Confirmed. For direct `AzureRbac` calls it equaled the caller's Entra object ID (M9 control traffic). For Teams and Copilot traffic: **VERIFY** (test T5) |
| The native Activity adapter for Python (`azure-ai-agentserver-activity`) is GA. Its sample deployment flows create a separate Azure Bot resource; direct publishing doesn't need one. | [Native Activity](https://learn.microsoft.com/en-us/azure/foundry/agents/concepts/native-activity-adapter), [Add a protocol adapter](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/add-protocol-adapter) | Confirmed |
| `activity.from.aadObjectId` is present on Teams and Copilot activities that reach a Foundry hosted agent. | Activity Protocol schema; Agent 365 samples | **VERIFY** (test T4) |
| Foundry trace attributes include conversation ID, response ID, agent name and ID, model, and input and output tokens, but **no documented user field**. | [KQL templates (microsoft/azure-skills)](https://github.com/microsoft/azure-skills/blob/main/skills/microsoft-foundry/foundry-agent/trace/references/kql-templates.md) | Confirmed (not Microsoft Learn). Fix 1: **VERIFY** (test T2) |
| Purview audit covers custom apps built with Copilot Studio and Foundry under Audit Standard. Records carry `AgentId`, `AgentName`, `AgentVersion` and `AppIdentity`. The record type can be `CopilotInteraction` or `ConnectedAIAppInteraction`. | [Audit logs for Copilot and AI apps](https://learn.microsoft.com/en-us/purview/audit-copilot) | Confirmed. Which type Foundry agents use: **VERIFY** (test T1) |
| Graph Audit Log Query API: `/security/auditLog/queries`, application permission `AuditLogsQuery.Read.All`. | [auditLogQuery](https://learn.microsoft.com/en-us/graph/api/resources/security-auditlogquery?view=graph-rest-1.0), [Create (beta)](https://learn.microsoft.com/en-us/graph/api/security-auditcoreroot-post-auditlogqueries?view=graph-rest-beta) | Confirmed |
| For hosted agents, VNet injection must be configured when the Foundry account is **first created**. | [Foundry Agent Service VNet FAQ (microsoft-foundry/build-2026-demos)](https://github.com/microsoft-foundry/build-2026-demos/blob/main/building-agents-with-foundry-agent-service/vnet-faq.md) | Confirmed (FAQ) |
| Template 19 is template 15 plus tools behind the VNet (private MCP, OpenAPI, A2A, Azure Functions, AI Search, Fabric Data Agent). Template 15 doesn't support tools behind the VNet. Template 19 adds a third subnet, `mcp-subnet`, for tool servers. | [Template 19 README](https://github.com/microsoft-foundry/foundry-samples/tree/main/infrastructure/infrastructure-setup-bicep/19-private-network-agent-tools) | Confirmed (GitHub) |
| Private MCP servers run on Azure Container Apps with internal-only ingress on a dedicated MCP subnet delegated to `Microsoft.App/environments`. MCP authentication can be key-based, a Microsoft Entra identity or OAuth identity passthrough, stored in a project connection. | [Connect agents to MCP servers](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/tools/model-context-protocol) | Confirmed |
| Foundry needs MCP servers that implement the Streamable HTTP transport with session management (`mcp-session-id`). The private path also needs a private DNS zone named after the Container Apps environment's default domain, linked to the VNet, with a wildcard A record to the environment's static IP. | [Template 19 testing guide](https://github.com/microsoft-foundry/foundry-samples/blob/main/infrastructure/infrastructure-setup-bicep/19-private-network-agent-tools/tests/TESTING-GUIDE.md) | Confirmed (GitHub) |
| Known issues in the template 19 testing guide: MCP tool calls through an agent can fail intermittently with `TaskCanceledException` (data proxy routing), and retries are the workaround. The new Foundry portal reports "not supported" for network-injected accounts, so test with the SDK. | Template 19 testing guide | Confirmed (GitHub). Still current: **VERIFY** |
| Template 19 also creates a Log Analytics workspace, workspace-based Application Insights and an Azure Monitor Private Link Scope (private-only ingestion, open query) so hosted agents can export telemetry privately. It also creates a private Premium container registry and, optionally, a Key Vault for private CA trust. Purge the account and allow about 20 minutes before reusing its subnets. | Template 19 README | Confirmed (GitHub) |
| The Foundry RBAC roles were renamed: Foundry User, Foundry Owner, Foundry Account Owner and Foundry Project Manager were Azure AI User, Azure AI Owner, Azure AI Account Owner and Azure AI Project Manager. Role IDs are unchanged. | Connect agents to MCP servers | Confirmed |
| Snowflake's own MCP server (Snowflake-managed MCP server) is generally available and serves Cortex Analyst, Cortex Search, Cortex Agents, custom tools and SQL execution. The mock mirrors that tool shape. | [Snowflake-managed MCP server](https://docs.snowflake.com/en/user-guide/snowflake-cortex/cortex-agents-mcp) | Confirmed (Snowflake docs) |
| azd creates a new resource group by default but can deploy into an existing one. That needs `targetScope = 'resourceGroup'` in `main.bicep`, no resource group resource in the Bicep, and `AZURE_RESOURCE_GROUP` set in the azd environment. Resource-group scoped deployment is a **beta** azd feature. | [Resource group scoped deployments (azd)](https://learn.microsoft.com/en-us/azure/developer/azure-developer-cli/resource-group-scoped-deployments) | Confirmed |
| Older azd versions could delete resource groups that azd didn't create during `azd down`. azd now deletes only resource groups it created. The demo's teardown doesn't depend on either behavior (Section 14). | [Azure/azure-dev issue #2916](https://github.com/Azure/azure-dev/issues/2916) | Confirmed (GitHub) |

---

## 4. Repository layout

Follow the APIM-Demo pattern (a root composition plus modules, an `env/` folder for local overrides, scripts, docs and a workbook) and the convbipoc pattern (Python scripts for Foundry data-plane steps, an automated-vs-manual table).

```text
foundry-m365-publish-chargeback-demo/
├── README.md                          # Appendix B outline
├── LICENSE                            # MIT
├── azure.yaml                         # azd project: infra + hosted-agent service
├── .github/
│   ├── copilot-instructions.md        # Appendix A
│   ├── skills/build-demo/SKILL.md     # /build-demo: runs the demo runbook with GitHub Copilot
│   └── workflows/validate.yml         # Bicep build/lint, ruff, pytest (Section 15)
├── docs/
│   ├── BUILD-SPEC.md                  # this file
│   ├── why-method-2.md                # the connectivity options for private Foundry and why Method 2
│   ├── architecture.md                # diagrams, capture points, trust boundaries
│   ├── demo-runbook.md                # Section 12, step by step with screenshots
│   ├── how-to-demo.md                 # presenter's talk track: 5-minute, main track, deep dives
│   ├── telemetry-walkthrough.md       # KQL walkthrough (like APIM-Demo)
│   ├── attribution-findings-template.md
│   └── images/method-02b-observability-chargeback.png
├── env/
│   ├── demo.bicepparam.example        # copy to demo.bicepparam (git-ignored)
│   └── test-users.example.json        # copy to test-users.json (git-ignored)
├── infra/
│   ├── main.bicep                     # composition (Section 6)
│   ├── main.bicepparam
│   ├── foundry/                       # vendored foundry-samples template 19 (MIT), see 6.1
│   └── modules/
│       ├── observability.bicep        # LAW + App Insights (local auth off)
│       ├── foundry-appinsights-connection.bicep
│       ├── custom-tables.bicep
│       ├── dcr.bicep
│       ├── audit-collector.bicep      # Function App (Flex Consumption) + storage
│       ├── graph-permissions.bicep    # Microsoft Graph Bicep extension (optional)
│       ├── kql-functions.bicep        # saved searches with functionAlias
│       ├── workbook.bicep
│       ├── model-deployments.bicep    # extra model deployments (additionalModels, e.g. gpt-6.2-sol)
│       ├── trace-content-filter.bicep # workspace transformation DCR: no prompt/reply text (Section 13)
│       ├── jumpbox.bicep              # Bastion + Linux VM (optional)
│       ├── mock-tools.bicep           # M11: internal Container Apps env + mock MCP app (optional)
│       ├── aca-private-dns.bicep      # M11: private DNS for the Container Apps default domain
│       ├── tool-gateway.bicep         # M12: APIM in internal VNet mode (optional)
│       └── rbac.bicep
├── agents/
│   ├── prompt-agent/
│   │   ├── instructions.md
│   │   └── agent.config.json          # name, model, description
│   └── hosted-agent/                  # adopted from the official Python Activity echo sample
│       ├── agent.yaml
│       ├── Dockerfile
│       ├── requirements.txt
│       └── src/
│           ├── main.py
│           └── chargeback_telemetry.py
├── tools/
│   └── mock-snowflake-mcp/            # M11: Python MCP server (Streamable HTTP), synthetic data only
│       ├── Dockerfile
│       ├── requirements.txt
│       ├── data/                      # synthetic CSVs from a seeded generator script
│       ├── generate_data.py
│       ├── src/server.py
│       └── tests/
├── apim/
│   └── policies/mcp-tool-gateway.xml  # M12: tool-call logging and metric policy
├── collector/                         # Azure Functions (Python)
│   ├── function_app.py
│   ├── audit_client.py
│   ├── ingest.py
│   ├── host.json
│   ├── requirements.txt
│   └── tests/
├── kql/                               # one file per saved function + probes
├── workbooks/chargeback.workbook.json
├── config/
│   ├── model-pricing.json             # values filled in by FinOps; no defaults invented
│   │                                  # (model-pricing.local.json: git-ignored filled-in copy)
│   └── cost-centers.example.json
├── scripts/
│   ├── 00-check-prereqs.ps1           # tools, sign-in, providers, deployment target checks (5.1)
│   ├── 05-grant-graph-permissions.ps1 # fallback if the Graph Bicep extension isn't used
│   ├── 07-protect-trace-content.ps1 # azd postprovision hook: default DCR + protect AppGenAIContent (13)
│   ├── 10-create-prompt-agent.py
│   ├── 15-deploy-mock-tools.ps1       # M11: build and push the mock image on the jump box, update the app
│   ├── 20-deploy-hosted-agent.ps1
│   ├── 25-grant-agent-identity-telemetry.ps1
│   ├── 30-publish-agent.py
│   ├── 40-grant-agent-access.ps1
│   ├── 50-load-reference-data.py      # prices, agent catalog, user directory
│   ├── 51-import-agents-usage-csv.py  # C2, optional
│   ├── 60-direct-control-calls.py     # optional control traffic (AzureRbac)
│   ├── 70-probe-attribution.py        # runs tests T1–T7, writes the findings report
│   ├── 75-probe-tools.py              # M11/M12: tests T8–T9
│   ├── 80-export-chargeback.py        # CSV export for FinOps
│   ├── lib/                           # shared auth + REST helpers
│   └── 99-teardown.ps1                # deletes this environment's tagged resources; never the resource group
└── tests/
    ├── test-plan.csv                  # scripted conversations (Section 12)
    └── kql/                           # sample-data tests for KQL functions
```

---

## 5. Configuration

All parameters live in `infra/main.bicepparam` (with `env/demo.bicepparam` as a local override) and are mirrored into azd environment values for the scripts.

| Parameter | Default | Notes |
|---|---|---|
| `environmentName` | `readEnvironmentVariable('AZURE_ENV_NAME')` | azd environment name. Used in the `azd-env-name` tag and the name suffix |
| `location` | `readEnvironmentVariable('AZURE_LOCATION', 'eastus2')` | Region for every resource. It can differ from the resource group's region, but keeping them the same is tidier. Must be on the allowed list of the vendored Foundry template. **VERIFY** that azd exposes environment values to `.bicepparam` this way; if not, use `main.parameters.json` with `${AZURE_LOCATION}` |
| `namePrefix` | `fmpc` | Short prefix; resources get a deterministic suffix |
| `modelName` / `modelVersion` / `modelSkuName` / `modelCapacity` | `gpt-4.1`, `2025-04-14`, `GlobalStandard`, `30` | Primary deployment, created by the vendored template. The prompt agent uses it |
| `additionalModels` | `[{ name: 'gpt-6.2-sol', version: '2026-11-17', skuName: 'GlobalStandard', capacity: 30 }]` | Extra deployments (`modules/model-deployments.bicep`; azd value `ADDITIONAL_MODELS`, JSON). gpt-6.2-sol is GA with GlobalStandard in the account's model list (`az cognitiveservices account list-models`). Check quota with `az cognitiveservices usage list -l <region>`. Set to `[]` for none |
| `hostedAgentModelDeploymentName` | `gpt-6.2-sol` | Deployment the hosted agent calls (azd value `HOSTED_AGENT_MODEL`, output `FOUNDRY_HOSTED_AGENT_MODEL_DEPLOYMENT_NAME`). Empty means `modelName`. With the defaults, the two agents run on two models, so showback and chargeback show per-model cost |
| `logRetentionDays` | `30` | Log Analytics retention |
| `appInsightsIngestionPublic` | `false` | Template 19 default: private ingestion through the Azure Monitor Private Link Scope. Set to `true` only if validation item V6 shows Foundry server-side traces don't arrive privately |
| `deployJumpbox` | `true` | Set to `false` if you have VPN or ExpressRoute into the VNet |
| `deployCollector` | `true` | Audit collector Function (C1) |
| `useGraphBicepExtension` | `true` | Set to `false` to grant Graph permissions with the script instead |
| `syncUserDirectory` | `false` | Pulls department and cost center for chargeback; adds `User.Read.All` |
| `collectorScheduleCron` | `0 0 * * * *` | Hourly |
| `auditOperations` | `CopilotInteraction,ConnectedAIAppInteraction` | Narrow this after test T1 |
| `enableContainerRegistry` | `true` | Template 19 parameter: private Premium registry for the hosted agent and mock images |
| `developerIpCidr` | `''` | Template 19 parameter. Leave empty and build images on the jump box, which pushes through the registry's private endpoint. Set it to your public IP range only if you must push from a laptop |
| `enableKeyVault` | `false` | Template 19 parameter for private CA trust. Not needed while tools use Container Apps' default certificates (confirmed in M11/M12: the data proxy reached the mock and APIM with their default certificates) |
| `enableModelGateway` | `false` | C5 stub; out of scope |
| `deployMockTools` | `false` | M11: mock Snowflake MCP server on an internal Container Apps environment |
| `mockToolsAuthMode` | `none` | `none` (network isolation only) or `entra` (Foundry calls the mock with a Microsoft Entra token through a project connection; **VERIFY** for private MCP) |
| `mockToolsImage` | `readEnvironmentVariable('MOCK_MCP_IMAGE', '')` | Set by script 15 after the first build. Empty means a placeholder image |
| `deployToolGateway` | `false` | M12: APIM in internal VNet mode in front of the mock. Requires `deployMockTools = true` and `deployJumpbox = true` (APIM sits in the jump box VNet, Section 6.10). Provisioning is slow: APIM took 29 minutes of a 37-minute `azd provision` in this demo (Developer, internal, December 2026) |
| `apimSku` | `Developer` | Demo only (no SLA). Must support internal VNet mode |
| `apimPublisherEmail` | `readEnvironmentVariable('APIM_PUBLISHER_EMAIL', '')` | Required by APIM when `deployToolGateway = true`. Set it in the azd environment, not in the repo |
| `apimSubnetPrefix` | `''` (auto) | New subnet for APIM in the jump box VNet; must not overlap the jump box subnets. Auto: the sixth /27 of `jumpboxVnetPrefix` (10.250.0.160/27 by default) |
| `operatorPrincipalIds` | `[]` | Entra object IDs of the people running the demo |
| `testUserGroupId` | `''` | Entra group of test users, granted Foundry Agent Consumer |

Never commit `env/demo.bicepparam`, `env/test-users.json`, tokens or connection strings. Add them to `.gitignore`.

### 5.1 Deployment target: an existing resource group

The demo deploys into a resource group that already exists. azd reads the target from three environment values. They live in `.azure/<env>/.env` on the operator's machine (git-ignored), never in the repo.

| azd environment value | Example | Notes |
|---|---|---|
| `AZURE_SUBSCRIPTION_ID` | `<subscription GUID>` | The GUID only, not the `/subscriptions/...` resource ID |
| `AZURE_RESOURCE_GROUP` | `<existing resource group name>` | Must exist before `azd provision` |
| `AZURE_LOCATION` | `eastus2` | Feeds the `location` parameter |

Set them once per azd environment:

```powershell
az login
azd auth login
azd env new <env-name>
azd env set AZURE_SUBSCRIPTION_ID <subscription GUID>
azd env set AZURE_RESOURCE_GROUP <existing resource group name>
azd env set AZURE_LOCATION eastus2
az account set --subscription <subscription GUID>
```

**Rules for the build**
- `infra/main.bicep` uses `targetScope = 'resourceGroup'`. It doesn't declare a resource group resource, and no module sets `scope: rg`.
- Build the unique name suffix from the resource group: `var resourceToken = toLower(uniqueString(resourceGroup().id, environmentName, location))`.
- Define `var tags = { 'azd-env-name': environmentName, demo: 'foundry-m365-publish-chargeback' }` and apply it to every resource. Teardown uses the `azd-env-name` tag to find what to delete.
- No file in the repo contains a subscription ID, resource group name or tenant ID. Scripts read them from `azd env get-values`; CI workflows read them from GitHub environment variables.
- Update azd to the latest version before provisioning, because resource-group scoped deployment is a beta azd feature. If it fails, use the fallback in validation item V7.

**Permissions**
- Owner on the resource group, or Contributor plus User Access Administrator, because the Bicep creates role assignments.
- Registering resource providers is a subscription-level action. If a provider isn't registered and you only have resource group rights, ask the subscription owner to register it.

**Deployment-target checks in `00-check-prereqs.ps1`** (in addition to tools, sign-in and providers)
1. `AZURE_SUBSCRIPTION_ID`, `AZURE_RESOURCE_GROUP` and `AZURE_LOCATION` are set, and the subscription ID is a GUID.
2. The resource group exists (`az group show`), and the signed-in user holds Owner, or Contributor plus User Access Administrator, on it.
3. Print the subscription's tenant ID (`az account show --query tenantId`). Confirm each user in `env/test-users.json` resolves in that tenant (`az ad user show --id <object ID>`). Stop if any don't: test users must be in the same Entra tenant as the Foundry resource. If the subscription is in a tenant you don't administer, warn that the Graph permission step (script 05), Tenant-scope approval and tenant policies for custom agents may be blocked, and suggest a demo tenant where the operator is an admin.
4. List the Azure Policy assignments that apply to the resource group, including inherited ones (`az policy assignment list --resource-group <rg> --disable-scope-strict-match`). Highlight any that mention container registry, Application Insights, Log Analytics, storage, Functions, public network access or local authentication. Internal and landing-zone subscriptions often have these. Report them; never try to work around a policy.

---

## 6. Infrastructure (Bicep, deployed with `azd provision`)

`infra/main.bicep` composes the modules below. Every module outputs the resource IDs and names that later modules and scripts need. azd writes outputs to the environment, so scripts read them with `azd env get-values`. `main.bicep` is resource-group scoped and deploys into the existing resource group from Section 5.1. It passes `location` and the shared `tags` object to every module, and every module applies those tags to each resource it creates.

### 6.1 Foundry base: vendor foundry-samples template 19

- Copy `infrastructure/infrastructure-setup-bicep/19-private-network-agent-tools` from [microsoft-foundry/foundry-samples](https://github.com/microsoft-foundry/foundry-samples/tree/main/infrastructure/infrastructure-setup-bicep/19-private-network-agent-tools) into `infra/foundry/`. Vendor `main.bicep`, `main.bicepparam` and `modules-network-secured/`; leave out the sample tool servers and test scripts (link to them in `SOURCE.md`). Keep the license header and record the commit SHA in `infra/foundry/SOURCE.md`.
- **Why template 19, not 15.** Template 19 is template 15 plus tools behind the VNet, with a third subnet (`mcp-subnet`) for tool servers. Template 15 doesn't support tools behind the VNet, and switching templates later means redeploying the Foundry account. Starting on 19 keeps M11 and M12 optional add-ons with no rework.
- Call it as a module from `main.bicep`. Pass `enableContainerRegistry`, `developerIpCidr` and `enableKeyVault` from Section 5. Add outputs to the vendored `main.bicep` only if they're missing: `accountName`, `accountId`, `projectName`, `projectId`, `projectEndpoint`, `projectPrincipalId`, `vnetId`, `vnetName`, `peSubnetId`, `agentSubnetId`, `mcpSubnetId`, `containerRegistryName`, `containerRegistryLoginServer`, `logAnalyticsWorkspaceId`, `appInsightsId`, `appInsightsConnectionString`, `privateLinkScopeId`.
- Keep the template's defaults: PNA **disabled**, BYO VNet with three subnets (`agent-subnet` delegated to `Microsoft.App/environments`, `pe-subnet`, `mcp-subnet`), private DNS zones, and Standard-setup dependencies (Storage, Cosmos DB, AI Search) behind private endpoints.
- Use the API versions the vendored template already uses. Don't upgrade them in this repo.
- The template is designed to deploy into a resource group, which fits the resource-group scoped `main.bicep`. If the vendored `main.bicep` declares a different `targetScope`, stop and flag it (**VERIFY**). If it has no `tags` parameter, add one, pass it to every resource, and record the change in `SOURCE.md`.
- Hosted agents need VNet injection from account creation, which this template provides. **Never** deploy the account first and add networking later.
- `00-check-prereqs.ps1` must confirm these resource providers are registered: `Microsoft.KeyVault`, `Microsoft.CognitiveServices`, `Microsoft.Storage`, `Microsoft.MachineLearningServices`, `Microsoft.Search`, `Microsoft.Network`, `Microsoft.App`, `Microsoft.ContainerService`. This list comes from the Foundry private networking guide. Add `Microsoft.ApiManagement` when `deployToolGateway = true`.

### 6.2 Observability core (`modules/observability.bicep`)

Template 19 already creates a Log Analytics workspace, workspace-based Application Insights and an Azure Monitor Private Link Scope (AMPLS) with private-only ingestion and open query. **Reuse them; don't create a second Application Insights.** `observability.bicep` references them as `existing` resources and makes sure these settings hold. Pass a setting to the template as a parameter where it has one; otherwise change it in the vendored module and record the change in `SOURCE.md`.

| Setting | Value |
|---|---|
| Log Analytics retention | `logRetentionDays`; daily cap optional |
| Application Insights local auth | `DisableLocalAuth: true` (Entra-only ingestion, as the Foundry guidance requires) |
| Ingestion access | Private through AMPLS by default. `appInsightsIngestionPublic = true` turns on public ingestion (still Entra-only) for validation item V6 |
| Query access | Open, so the workbook and laptop queries work |

If the commit you vendor doesn't create these resources (**VERIFY**), create them here with the same settings.

Also enable **diagnostic settings** on the Foundry account (all logs, all metrics) to the same workspace. That gives a resource-level request and metrics view next to the traces.

### 6.3 Foundry project → Application Insights connection (`modules/foundry-appinsights-connection.bicep`)

```bicep
// Use the same API version as the vendored Foundry template for accounts/projects.
resource aiConnection 'Microsoft.CognitiveServices/accounts/projects/connections@<template-api-version>' = {
  parent: project
  name: 'appinsights-tracing'
  properties: {
    category: 'AppInsights'
    target: appInsights.id
    authType: 'ProjectManagedIdentity'           // only ProjectManagedIdentity or ApiKey are accepted
    isSharedToAll: false
    metadata: {
      ApiType: 'Azure'                           // VERIFY: required?
      ResourceId: appInsights.id                 // VERIFY: required?
      ApplicationInsightsConnectionString: appInsights.properties.ConnectionString
    }
  }
}
```

- A project allows **only one** Application Insights connection. Make the module idempotent.
- Check first whether the vendored template already creates this connection or the role assignment (its `application-insights-role-assignment.bicep` module grants the project identity access). Create only what's missing.
- In the same module, assign **Monitoring Metrics Publisher** (role definition ID `3913510d-42f4-4e42-8a64-420c390055eb`) on the Application Insights resource to `projectPrincipalId`.
- The hosted agent's **agent identity** needs the same role. That identity only exists after the hosted agent is deployed, so `scripts/25-grant-agent-identity-telemetry.ps1` assigns it (Section 7.2).

### 6.4 Custom tables and the data collection rule (`custom-tables.bicep`, `dcr.bicep`)

- Create the custom tables in Section 9 as `Microsoft.OperationalInsights/workspaces/tables` with an explicit schema and plan `Analytics`.
- Create one data collection rule (DCR) of kind `Direct`, with a stream per table (`Custom-<Table>`), `transformKql: 'source'`, and a destination of the workspace. Output the DCR's `immutableId` and logs ingestion endpoint.
- **VERIFY** that a `Direct` DCR exposes a logs ingestion endpoint in your region. If it doesn't, add a data collection endpoint (DCE).
- Assign **Monitoring Metrics Publisher** on the DCR to the collector's managed identity and to `operatorPrincipalIds`. The operators load reference data from scripts.

### 6.5 Audit collector, C1 (`modules/audit-collector.bicep`, `collector/`)

**Hosting.** Azure Functions on Flex Consumption, Python 3.11.
- System-assigned managed identity.
- Storage account with shared-key access disabled and identity-based `AzureWebJobsStorage`.
- App settings: `DCR_ENDPOINT`, `DCR_IMMUTABLE_ID`, `AUDIT_OPERATIONS`, `GRAPH_BASE` (`https://graph.microsoft.com/beta` by default; **VERIFY** whether creating audit log queries is available in v1.0), `LOOKBACK_HOURS` (6), `OVERLAP_HOURS` (3).
- The Function sends its own logs to the same Application Insights resource, using managed identity auth.

**Flow.** Audit queries are asynchronous and can take a while, so the collector never waits inside one run.

1. **Timer trigger** (`collectorScheduleCron`). For the window `[now − LOOKBACK_HOURS, now]`, create an audit log query:

   ```http
   POST {GRAPH_BASE}/security/auditLog/queries
   {
     "displayName": "foundry-agents-<yyyyMMddHHmm>",
     "filterStartDateTime": "<start ISO8601>",
     "filterEndDateTime": "<end ISO8601>",
     "operationFilters": ["CopilotInteraction", "ConnectedAIAppInteraction"]
   }
   ```

   Save the query ID as a blob under `pending/` in the Function's storage.
2. **The same trigger** polls every pending query with `GET {GRAPH_BASE}/security/auditLog/queries/{id}`.
   - `succeeded`: page through `GET …/queries/{id}/records` (follow `@odata.nextLink`), map each record (below), upload in batches with `azure-monitor-ingestion` `LogsIngestionClient.upload(rule_id, stream_name="Custom-CopilotAudit_CL", logs=…)`, then move the blob to `done/`.
   - `failed`: log the failure and move the blob to `failed/`.
   - Still running: leave it for the next run.
3. Overlapping windows are expected. The KQL layer de-duplicates on `RecordId` (Section 10).

**Record mapping.** Map these audit record fields:
- Top level: `id` → `RecordId`, `createdDateTime` → `TimeGenerated`, `operation`, `auditLogRecordType`, `userPrincipalName` → `UserUpn`.
- From `auditData` (documented Copilot audit schema: Learn "Audit logs for Copilot and AI applications" and the Management Activity API Copilot schema): `AgentId`, `AgentName`, `AgentVersion`, `AppIdentity` and `ClientRegion` at the top level of `auditData`; `CopilotEventData.AppHost` and `CopilotEventData.ThreadId`.
- **User IDs.** In that schema `UserId` is the user's UPN, and `UserKey` is a GUID for Copilot records (a PUID for SharePoint and Exchange records). Graph's `auditLogRecord.userId` is only documented as "the identifier of the user". So `UserId` (object ID) takes the first **GUID-shaped** value of `auditData.UserKey` and `userId`, and stays empty otherwise. `UserUpn` falls back to `auditData.UserId`, then to `userId` when it contains `@`. Chargeback joins audit users on object ID or UPN, so either works. Test T1 confirms the values on real records.
- Keep the whole `auditData` object in `RawAuditData` so the discovery tests can inspect fields that aren't mapped.

**Permissions.**
- Grant the Function's managed identity the Microsoft Graph application permission **`AuditLogsQuery.Read.All`**, plus **`User.Read.All`** if `syncUserDirectory` is true.
- Preferred: the Microsoft Graph Bicep extension (`Microsoft.Graph/appRoleAssignedTo`) in `graph-permissions.bicep`.
- Fallback: `scripts/05-grant-graph-permissions.ps1`, which posts to `/servicePrincipals/{graphSpId}/appRoleAssignedTo` and resolves the Graph service principal and app role IDs by name, never hard-coded.
- Either path needs a Privileged Role Administrator or Global Administrator. Write that in the README.

**Optional user directory sync** (`syncUserDirectory = true`). A daily timer reads `id`, `userPrincipalName`, `department` and `employeeOrgData/costCenter` for members of `testUserGroupId` (or all users, with paging) and writes them to `UserDirectory_CL`. `employeeOrgData` is often empty: in the demo tenant it was null for every user checked (December 2026), while `department` was usually set. Where it's empty, keep `syncUserDirectory = false` and load `config/cost-centers.json` (a copy of `cost-centers.example.json`) with script 50.

**Alternative path (document it, don't build it).** The Office 365 Management Activity API:
- Content type `Audit.General`, filtered to the same operations.
- The app needs `ActivityFeed.Read`.
- The first content blobs can take up to 12 hours after the subscription starts, and you must wait 15 minutes between start requests.
- Use this path when the customer already streams `Audit.General`, for example through Sentinel.

**Unit tests** (`collector/tests`): the mapper on sample records (including missing fields), paging, pending/done blob handling, and batch splitting under the ingestion size limit.

### 6.6 KQL functions and workbook (`kql-functions.bicep`, `workbook.bicep`)

- Deploy every `kql/fn_*.kql` file as a saved search with a function alias (`Microsoft.OperationalInsights/workspaces/savedSearches`). Load each one with `loadTextContent()` and set `functionAlias` and `functionParameters` from Section 10.
- Deploy `workbooks/chargeback.workbook.json` as `Microsoft.Insights/workbooks`:
  - `kind: 'shared'`, a name generated with `guid()`, and `category: 'workbook'`.
  - `sourceId` set to the workspace ID, and `serializedData` loaded with `loadTextContent()`.

### 6.6a Extra model deployments and the trace content filter (`model-deployments.bicep`, `trace-content-filter.bicep`)

- **Model deployments.** The vendored template deploys only `modelName`. `model-deployments.bicep` adds each entry of `additionalModels` to the same account (`Microsoft.CognitiveServices/accounts/deployments`, the template's API version, `@batchSize(1)` because the account rejects concurrent deployment operations). Outputs: `FOUNDRY_MODEL_DEPLOYMENT_NAMES` (comma-separated) and `FOUNDRY_HOSTED_AGENT_MODEL_DEPLOYMENT_NAME`.
- **Trace content filter.** A workspace transformation DCR (`kind: 'WorkspaceTransforms'`, empty `dataSources`, one Log Analytics destination) with one data flow each for `Microsoft-Table-AppDependencies`, `AppRequests` and `AppTraces`. Each flow runs `source | extend Properties = bag_remove_keys(Properties, …)` to drop `gen_ai.input.messages`, `gen_ai.output.messages`, `gen_ai.system_instructions`, `gen_ai.tool.call.arguments`, `gen_ai.tool.call.result`, `gen_ai.prompt` and `gen_ai.completion` before they're stored. Learn confirms that all three tables support workspace transformations and that transformations support `bag_remove_keys()` (top-level keys only).
- A workspace has one default DCR, set on the workspace itself, and the workspace belongs to the vendored template. `scripts/07-protect-trace-content.ps1` runs as the azd `postprovision` hook and sets it with `az monitor log-analytics workspace update --data-collection-rule`.
- **`AppGenAIContent`.** Application Insights also writes generative AI content (`gen_ai.input.messages`, `gen_ai.output.messages`, system instructions, tool definitions, arguments and results) to the dedicated `AppGenAIContent` table. Learn: "Restrict access to sensitive content in Microsoft Foundry traces" and "Application Insights telemetry data model". That table doesn't support workspace transformations. Script 07 therefore sets its protection level to `Protected` (deny by default; only Privileged Monitoring Data Reader can read it, and nobody in the demo has that role) and cuts its retention to the 4-day minimum. It uses the documented Tables `PATCH` with the latest API version, `2026-03-01`. With `2025-02-01` (the version in the Learn CLI example) the call succeeded but the setting didn't persist. Bicep can't set it: the table type has no `protectionLevel`. The script is idempotent.

### 6.7 Jump box (`modules/jumpbox.bicep`, optional)

- Azure Bastion (Basic SKU) with its own subnet, plus a small Ubuntu VM in a new `jumpbox-subnet`.
- No public IP. System-assigned managed identity.
- cloud-init installs: Azure CLI, Azure Developer CLI with the Foundry agent extension, Python 3.11, git, PowerShell 7 and Docker. Docker builds the hosted agent and mock images, which push through the registry's private endpoint.
- The VM resolves the Foundry private DNS zones through the VNet link.
- Operators run `az login` / `azd auth login` on the VM with their own identity. Don't grant the VM identity Foundry roles.

### 6.8 RBAC summary (`modules/rbac.bicep` plus scripts)

Look up built-in role IDs by name at build time (`az role definition list --name`), except where an ID is given in this spec. Set every role assignment's `description` to `foundry-m365-demo:<environmentName>` so teardown can find them.

| Principal | Role | Scope | Why | Where |
|---|---|---|---|---|
| Foundry project managed identity | Monitoring Metrics Publisher | Application Insights | C3 ingestion with local auth disabled | Bicep (6.3) |
| Hosted agent's agent identity | Monitoring Metrics Publisher | Application Insights | C4 spans from agent code | Script 25 |
| Collector managed identity | Monitoring Metrics Publisher | DCR | Upload `CopilotAudit_CL` | Bicep (6.4) |
| Collector managed identity | Graph `AuditLogsQuery.Read.All` (+ `User.Read.All`) | Tenant | Read Purview audit (and directory) | Bicep Graph extension or script 05 |
| Operators | Foundry User (formerly Azure AI User; role ID unchanged) | Foundry project | Create, deploy and publish agents | Bicep |
| Operators | AcrPush | Container registry | Push the hosted agent and mock images from the jump box | Bicep |
| Operators | Monitoring Metrics Publisher | DCR | Load prices and the agent catalog | Bicep |
| Operators / FinOps viewers | Log Analytics Reader (+ Privileged Monitoring Data Reader if tables are protected) | Workspace | Query traces and use the workbook | Bicep |
| Test users group | Foundry Agent Consumer | Foundry project (or individual agent) | `BotServiceRbac` (Shared scope) channel access | Script 40 |
| Mock MCP app identity (M11) | AcrPull | Container registry | Pull the mock image | Bicep (6.9) |
| Mock MCP app identity (M11) | Monitoring Metrics Publisher | Application Insights | C6 spans from the mock | Bicep (6.9) |
| APIM identity (M12) | Monitoring Metrics Publisher | Application Insights | C6 gateway logs with Entra auth (the logger uses `identityClientId: 'SystemAssigned'`; confirmed on Learn and working in M12) | Bicep (6.10) |
| Operators | Foundry Project Manager | Foundry project | Only if an MCP project connection is created (`mockToolsAuthMode = entra`) | Bicep |

`enableModelGateway` (C5) deploys nothing. The README section "Method 2 removes one gateway position, not the AI gateway" and `docs/architecture.md` ("Gateway positions and C5") point to "Bring your own model to Foundry Agent Service" and "Configure Azure AI Gateway in your Foundry resources", and explain that a model-call gateway is compatible with Method 2 but never sees the user.

### 6.9 Mock Snowflake MCP tool, optional (`modules/mock-tools.bicep`, `tools/mock-snowflake-mcp/`, M11)

Deployed only when `deployMockTools = true`. It stands in for the customer's Snowflake Cortex MCP, so the demo can show tool calls leaving through the VNet and what tool telemetry (C6) can and can't see. It returns **synthetic data only**; say so in its tool descriptions, its responses and the README.

**Infrastructure**

| Resource | Key settings |
|---|---|
| Container Apps environment | Internal only (`vnetConfiguration.internal: true`) on the template's `mcp-subnet`. Workload profiles environment with the Consumption profile (**VERIFY** the minimum subnet size, and that `mcp-subnet` carries the `Microsoft.App/environments` delegation). Logs go to the workspace through diagnostic settings, not shared keys |
| Container app `mock-snowflake-mcp` | Ingress on, open to the environment (which is only reachable inside the VNet because it's internal), target port 8080, HTTP. Min 1, max 2 replicas. User-assigned identity with AcrPull on the template's registry. Environment variables: `APPLICATIONINSIGHTS_CONNECTION_STRING`, `AZURE_CLIENT_ID`, `MOCK_AUTH_MODE`, `LOG_TOOL_ARGS=false` |
| Private DNS (`modules/aca-private-dns.bicep`) | A zone named after the environment's `defaultDomain`, linked to the VNet, with a wildcard `*` A record to the environment's `staticIp`. Put it in a child module that takes both values as parameters, because a resource name can't come from another resource's runtime property in the same template |

**First deployment.** The image doesn't exist when `azd provision` first runs. When `mockToolsImage` is empty, the app runs the Container Apps quickstart image `mcr.microsoft.com/k8se/quickstart:latest` on port 80 (the image Learn's Container Apps quickstarts use). `scripts/15-deploy-mock-tools.ps1` then builds the real image with Docker on the jump box (`--provenance=false`, tagged with a hash of the source) and pushes it through the registry's private endpoint. It then points the app at the registry with its user-assigned identity, switches ingress to port 8080, updates the image, and sets `MOCK_MCP_IMAGE` in the azd environment, so later provisions keep the real image and add the `/healthz` liveness probe. `-SkipUpdate` (jump box) and `-SkipBuild -Image <ref>` (anywhere) split the two halves. `MOCK_MCP_URL` is a Bicep output (Section 6.10 switches it to APIM).

**Network facts checked in M11:** template 19 creates `mcp-subnet` as a /24 delegated to `Microsoft.App/environments`, so the workload profiles environment fits. Container app ingress is `external: true`, which in an internal environment means reachable from the VNet (and peered VNets), and uses HTTPS with the environment's certificate. The DNS zone is linked to the Foundry VNet and the jump box VNet.

**Server** (`tools/mock-snowflake-mcp/src/server.py`)
- Python 3.11 with the official MCP Python SDK **2.x**. FastMCP was renamed `MCPServer` in 2.0 (`from mcp.server.mcpserver import MCPServer`). The app is `MCPServer.streamable_http_app(host="0.0.0.0")`, with stateful sessions (`mcp-session-id`) at `/mcp`, `GET /healthz` added with `custom_route`, and served by uvicorn on port 8080. Binding to `0.0.0.0` keeps the SDK's DNS-rebinding protection off; it only turns on for localhost hosts. Tools read request headers through `Context.headers`.
- At startup, load `data/*.csv` into an in-memory SQLite database. `generate_data.py` creates the CSVs with a fixed random seed: a small synthetic workforce-operations set (regions, daily contact volume, staffing plan, about 90 days by 5 regions). No real customer data, ever.
- Tools, named after Snowflake-managed MCP tool types:

| Tool | Input | Behavior |
|---|---|---|
| `cortex_analyst_query` | `question` | Matches the question to one of six canned intents by keyword (contacts by region, abandonment rate, staffing gap, handle time, busiest day, weekly trend), runs that intent's SQL, and returns `{intent, sql, rows (up to 50), note: "synthetic data"}`. Unknown questions get a list of example questions |
| `sql_execute` | `statement` | Read-only: allows one `SELECT` (or `WITH … SELECT`) statement only, at most 100 rows, 5-second timeout. A text check rejects anything else, and an SQLite authorizer denies every write, `ATTACH` and `PRAGMA` |
| `list_tables` | none | Table and column names |

- Optional `MOCK_LATENCY_MS` to imitate warehouse latency.

**Authentication** (`MOCK_AUTH_MODE`)
- `none` (default): no token. Network isolation is the only control, as in the template 19 testing guide. Acceptable because the data is synthetic.
- `entra`: the server validates a Microsoft Entra bearer token (issuer, audience, signature) and records the caller's `oid` and `appid`. Foundry sends the token through an MCP project connection that uses an Entra identity (**VERIFY** which identities work for private MCP). It needs an app registration for the audience; document that as a manual step.
- OAuth identity passthrough (per-user tokens) is out of scope. The README explains that it's how a real customer tool path would learn the user.

**C6 telemetry from the mock** (always on). Use the Azure Monitor OpenTelemetry distro with the app's managed identity, exporting to the template's Application Insights through the private link scope. One span per tool call, named `chargeback.tool.call`:

| Attribute | Value |
|---|---|
| `mcp.tool.name` | Tool name |
| `chargeback.tool.rows` | Rows returned |
| `chargeback.tool.status` | `ok`, `rejected` or `error` |
| `chargeback.caller.oid`, `chargeback.caller.appid` | From the validated token (`entra` mode only) |
| `chargeback.agent.name` | `x-chargeback-agent` request header, if sent |
| `chargeback.user.aad_object_id` | `x-chargeback-user-oid` request header, if sent (hosted agent only, Section 7.3) |
| `chargeback.conversation.id` | `x-chargeback-conversation-id` request header, if sent |
| `mcp.session.id` | `mcp-session-id` header |
| `chargeback.apim.request_id` | `x-chargeback-apim-request-id` header, set by the APIM policy (M12): the join key to `ApiManagementGatewayLogs` |

Never record SQL text or results unless `LOG_TOOL_ARGS=true`. Header values are hints set by agent code, not authenticated identity. The app's identity has Monitoring Metrics Publisher on Application Insights (local auth is off), and `OTEL_SERVICE_NAME=mock-snowflake-mcp` sets `AppRoleName`. The exporter is configured with `sampling_ratio=1.0`: without it, azure-monitor-opentelemetry 1.8 uses a rate-limited sampler (5 traces per second) and drops tool-call spans during bursts.

**M11 results (December 2026, control traffic from script 60):**
- S4 passes: `initialize` returns HTTP 200 with a session from the jump box, and the connection fails from the laptop.
- V10 is resolved: Foundry forwards MCP tool headers. The prompt agent's static `x-chargeback-agent` arrives (`UserSource = none`), and the hosted agent's per-request `x-chargeback-user-oid` arrives on every call (`UserSource = header`).
- Foundry also traces MCP calls in C3, as `execute_tool mcp_<server_label>.<tool>` spans with `gen_ai.tool.name` and `gen_ai.tool.call.id`. The count matched the mock's spans (9 of 9), so R3 can compare the two.

**Unit tests** (`tools/mock-snowflake-mcp/tests`): the SELECT-only guard (rejects `INSERT`, chained statements, `ATTACH`, `PRAGMA`), the row cap, intent matching, header-to-span mapping, and an `initialize`, `tools/list`, `tools/call` round trip through the SDK's test client.

### 6.10 APIM tool gateway, optional (`modules/tool-gateway.bicep`, `apim/policies/`, M12)

Deployed only when `deployToolGateway = true`, which requires `deployMockTools = true` and `deployJumpbox = true`. It mirrors the customer's existing APIM in front of Snowflake MCP and shows C6 the way the customer captures it today. It sits in front of the **tool**, not the agent, so it doesn't change Method 2.

| Item | Setting |
|---|---|
| APIM | `apimSku` (Developer for the demo), API version `2024-05-01`, system-assigned identity, **internal** VNet mode in `apim-subnet` (`apimSubnetPrefix`; default: the next free /27 of the jump box VNet). It sits in the jump box VNet, not the template's VNet: the template re-applies its own subnet list on every provision, so an extra subnet there wouldn't survive. The jump box VNet is peered with the Foundry VNet, so Foundry's data proxy and the jump box both reach the gateway. The NSG carries the minimum rules from Learn ("internal mode", Configure NSG rules): inbound 3443 from `ApiManagement` and 6390 from `AzureLoadBalancer`; outbound 80 to Internet, 443 to Storage, 1433 to Sql, 443 to AzureKeyVault, and 1886 and 443 to AzureMonitor. No public IP resource: Learn says one isn't needed in internal mode since May 2024. Minimum subnet /29 |
| DNS | A private DNS zone named after the gateway host (`<apim-name>.azure-api.net`), not the whole `azure-api.net` zone (Learn: don't create a zone for the apex). An apex A record to the APIM private IP, linked to the Foundry VNet and the jump box VNet |
| API | HTTP API `mock-snowflake-mcp` at path `/snowflake-mcp`, with POST, GET and DELETE `/*` operations passed through to the mock. No subscription key. `forward-request buffer-response="false"` returns each chunk immediately, which server-sent events need (Learn: forward-request) |
| Policy (`apim/policies/mcp-tool-gateway.xml`) | Inbound: in `entra` mode (named value `mock-auth-mode`), `validate-azure-ad-token` and read `appid`. Read the JSON-RPC body (preserving it) and capture `method` and, for `tools/call`, `params.name`. Read `x-chargeback-agent`, `x-chargeback-user-oid` and `x-chargeback-conversation-id`. Send `x-chargeback-apim-request-id` (`context.RequestId`) to the mock. On `tools/call`: `emit-metric` `chargeback.tool.calls` (namespace `chargeback`) with dimensions agent, tool, caller and userSource, plus a `trace` record with agent, tool, user, caller, conversation and request ID. Learn: at most 5 custom dimensions per policy and 100 unique values per dimension, so the user ID goes in the trace record, not in a metric dimension |
| Logging | Application Insights logger with a connection string and `identityClientId: 'SystemAssigned'` (Learn: the recommended managed identity logger); the APIM identity has Monitoring Metrics Publisher. Service and API diagnostics: 100% sampling, `metrics: true` (needed for `emit-metric`), verbosity information, W3C correlation, 0 body bytes. Gateway logs also go to `ApiManagementGatewayLogs`: that needs the built-in `azuremonitor` logger (`loggerType: 'azureMonitor'`) and an `azuremonitor` diagnostic as well as the resource-specific diagnostic setting. The portal creates the first two when you add a diagnostic setting, but ARM doesn't, and in M12 no gateway rows arrived without them. `ApiManagementGatewayLogs.CorrelationId` equals `context.RequestId`, and its `TraceRecords` column holds the policy's trace record |

With the gateway on, the `MOCK_MCP_URL` output becomes `https://<apim-name>.azure-api.net/snowflake-mcp/mcp`, and `MOCK_MCP_DIRECT_URL` keeps the mock's own URL. Rerun scripts 10 and 20 so both agents use the gateway. Validation item V9 checks that Foundry's data proxy can reach APIM in internal mode. If it can't, turn the gateway off and rely on the mock's own spans.

---

## 7. Agents

### 7.1 Prompt agent (`agents/prompt-agent`, `scripts/10-create-prompt-agent.py`)

- **Name:** `demo-prompt-agent`. **Model:** the template's deployment. **Instructions:** a short "data assistant" persona from `instructions.md`. No tools by default, to keep the core demo focused on telemetry. When `deployMockTools = true`, script 10 adds an MCP tool (Section 7.3).
- Create it with the `azure-ai-projects` SDK (2.0.0 or later): `AIProjectClient(endpoint, DefaultAzureCredential())`, then `project.agents.create_version(...)` with a `PromptAgentDefinition(model=…, instructions=…)`. **VERIFY** the exact signature in the installed SDK.
- The script is idempotent: it creates a new version only when the instructions or model changed, and prints the agent name and version.
- Leave the endpoint's default `AzureRbac` scheme in place. The publish script adds Activity and Bot Service settings later.

### 7.2 Hosted agent with Fix 2 telemetry (`agents/hosted-agent`)

**Why native Activity.** The Activity handler sees the channel activity itself, including `from.aadObjectId`. It also has the platform's `x-agent-user-id`, a trusted but opaque per-user ID. The code can therefore put a real user ID next to the token counts. A Responses-based hosted agent only gets the opaque ID.

**Start from the official sample.** Adopt the Python Activity echo sample, as described in "Add a protocol adapter to your hosted agent" (the `01-echo` sample in `azure-sdk-for-python/sdk/agentserver/azure-ai-agentserver-activity`).
- Keep its `azure.yaml` protocol declaration and entry point.
- Pin `azure-ai-agentserver-activity==1.0.0`, plus `azure-ai-projects` and `azure-identity`.
- Use **container protocol 2.0.0**. The `x-agent-user-id` header exists only on 2.0.0.
- **Remove any Azure Bot Service resource the sample's infrastructure creates.** Method 2 publishes directly, without a Bot resource.

**`agent.yaml` environment variables:** `MODEL_DEPLOYMENT_NAME` (the model deployment; `${FOUNDRY_HOSTED_AGENT_MODEL_DEPLOYMENT_NAME}`, gpt-6.2-sol by default; the platform reserves the `FOUNDRY_` and `AGENT_` prefixes, see M5 in `infra/foundry/SOURCE.md`), `LOG_MESSAGE_CONTENT=false`, `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=false` (Learn: GenAI content capture, default false; set explicitly), and `PYTHONNOUSERSITE=1` (recommended by the runtime contract). Don't set `APPLICATIONINSIGHTS_CONNECTION_STRING`; the platform injects it.

**Handler logic** (`src/main.py`, `src/chargeback_telemetry.py`). Skeleton only; every **VERIFY** item must be confirmed against the installed SDK:

```python
import asyncio, os
from opentelemetry import trace
from azure.identity import DefaultAzureCredential
from azure.ai.projects import AIProjectClient
from azure.ai.agentserver.activity import ActivityAgentServerHost
# VERIFY: import path/name of the request-context helper that exposes x-agent-user-id
# (the runtime contract says Python reads it through get_request_context()).
from azure.ai.agentserver.core import get_request_context  # VERIFY

tracer = trace.get_tracer("chargeback")
MODEL = os.environ["FOUNDRY_MODEL_NAME"]
AGENT_NAME = os.environ.get("FOUNDRY_AGENT_NAME", "")
AGENT_VERSION = os.environ.get("FOUNDRY_AGENT_VERSION", "")
responses = AIProjectClient(
    endpoint=os.environ["FOUNDRY_PROJECT_ENDPOINT"], credential=DefaultAzureCredential()
).get_openai_client().responses

host = ActivityAgentServerHost()
app = host.agent_app

@app.activity("message")
async def on_message(context, state):
    act = context.activity
    sender = getattr(act, "from_property", None)          # VERIFY: Python name for Activity.from
    aad_oid = getattr(sender, "aad_object_id", None)       # VERIFY (test T4)
    platform_user = getattr(get_request_context(), "user_id", None)  # VERIFY attribute name
    with tracer.start_as_current_span("chargeback.turn") as span:
        resp = await asyncio.get_running_loop().run_in_executor(
            None, lambda: responses.create(model=MODEL, input=act.text or "", store=False))
        u = resp.usage
        span.set_attributes({
            "chargeback.user.aad_object_id": aad_oid or "",
            "chargeback.user.platform_id": platform_user or "",
            "chargeback.channel.id": act.channel_id or "",
            "chargeback.channel.conversation_id": (act.conversation.id if act.conversation else "") or "",
            "gen_ai.agent.name": AGENT_NAME,
            "chargeback.agent.version": AGENT_VERSION,
            "gen_ai.response.id": resp.id,
            "gen_ai.response.model": resp.model,
            "gen_ai.usage.input_tokens": u.input_tokens,
            "gen_ai.usage.output_tokens": u.output_tokens,
            "chargeback.usage.cached_input_tokens": getattr(getattr(u, "input_tokens_details", None), "cached_tokens", 0) or 0,
        })
    await context.send_activity(resp.output_text)

host.run()
```

**Rules for this code**
- These identifiers are for **attribution only, never for authorization**. Microsoft's guidance is to use SDK request-context helpers rather than treat channel payload fields as authorization. Foundry has already authorized the caller before the activity arrives.
- Never log message text unless `LOG_MESSAGE_CONTENT=true`. Never log tokens or headers.
- One span per model call. If the handler makes several model calls in one turn, emit one span each, with the same `chargeback.channel.conversation_id`.
- Multi-turn context is optional for the demo. If you add it, store the model's `previous_response_id` in Activity conversation state (the hosted Python default is Foundry-backed storage).

**Deploy** (`scripts/20-deploy-hosted-agent.ps1`, run from the jump box):
- Use `azd deploy` with the Foundry agent extension.
- Registry: template 19's Premium registry, reachable only through its private endpoint. Build the image locally on the jump box and push through the private endpoint (set `docker.remoteBuild: false` for the service in `azure.yaml`; **VERIFY** the setting name). Remote ACR Tasks builds can't reach a registry with public access disabled. The operator needs **AcrPush**. Follow "Deploy a hosted agent with a private Azure Container Registry".
- Print the agent name and version, and the agent identity's object ID.

**Grant the agent identity telemetry rights** (`scripts/25-grant-agent-identity-telemetry.ps1`):
- Read the agent identity's object ID from the agent GET response. **VERIFY** the field name.
- Assign **Monitoring Metrics Publisher** on the Application Insights resource with `az role assignment create --assignee-object-id … --assignee-principal-type ServicePrincipal`.
- Without this role, spans from the agent code fail with `Forbidden` once local auth is disabled.

### 7.3 Tool wiring for the mock (M11, optional)

**Prompt agent.** When `deployMockTools = true`, script 10 adds an MCP tool and tells the agent to answer data questions with it and to say the data is synthetic:

```python
# VERIFY class and field names in the installed azure-ai-projects version
MCPTool(
    server_label="snowflake_mock",
    server_url=os.environ["MOCK_MCP_URL"],        # the mock, or the APIM URL when M12 is on
    require_approval="never",
    allowed_tools=["cortex_analyst_query", "sql_execute", "list_tables"],
    headers={"x-chargeback-agent": "demo-prompt-agent"}, # VERIFY header support (V10)
    # project_connection_id=...                   # only when mockToolsAuthMode = entra
)
```

A prompt agent can only send **static** headers, so neither the mock nor APIM learns the user on prompt-agent calls. That's the point behind C6 in the Method 2 diagram: tool telemetry sees the user only with per-user auth or with code that stamps it.

**Hosted agent.** Pass the same MCP tool in the `responses.create(...)` call, with per-request headers built from the Activity: `x-chargeback-agent`, `x-chargeback-user-oid` (`aadObjectId`, otherwise the platform user ID) and `x-chargeback-conversation-id`. **VERIFY** that Foundry forwards MCP tool headers to the server (validation item V10). If it doesn't, the fallback is for the hosted agent to call the mock itself with an MCP client and give the result to the model; note that this changes where the tool call runs.

**Token impact.** Tool definitions, calls and results go into the model's context, so tool turns use more tokens. C3 and C4 already count them, so the chargeback math doesn't change. The workbook shows the difference (Section 11.1).

**Reliability.** The template 19 testing guide reports intermittent `TaskCanceledException` failures on MCP calls through the data proxy. Add retries to `60-direct-control-calls.py`, expect occasional failures in Teams, and record the rate in test T8.

---

## 8. Method 2 publishing (`scripts/30-publish-agent.py`, run from the jump box)

**Inputs:**

| Argument | Values |
|---|---|
| `--agent` | Agent name |
| `--scope` | `Shared` or `Tenant` |
| `--display-name` | Display name in Teams and Copilot |
| `--app-version` | Semantic version, default `1.0.0` |
| `--cost-center` | Owning cost center, for chargeback of unattributed usage |
| `--owner` | Agent owner |
| `--download-package` | Flag: also save the app package |

**Steps.** Use `DefaultAzureCredential` with the `https://ai.azure.com/.default` scope. The endpoint is `azd env get-value FOUNDRY_PROJECT_ENDPOINT`.

1. `GET {endpoint}/agents/{agent}?api-version=v1`. Save `agent_endpoint.protocol_configuration` and `agent_endpoint.authorization_schemes` to `out/{agent}-before.json`.
2. Build the merged endpoint:
   - Keep every existing protocol (`responses`, or the hosted agent's native `activity` settings) and set `activity.enable_m365_public_endpoint: true`.
   - Keep every non-Bot-Service scheme and make sure `AzureRbac` is present.
   - Drop any existing `BotService*` scheme and add `BotServiceRbac` for Shared, or `BotServiceTenant` for Tenant.
3. Send the PATCH:

   ```http
   PATCH {endpoint}/agents/{agent}?api-version=v1
   Content-Type: application/merge-patch+json

   {
     "agent_endpoint": {
       "protocol_configuration": { "responses": {}, "activity": { "enable_m365_public_endpoint": true } },
       "authorization_schemes": [ { "type": "AzureRbac" }, { "type": "BotServiceRbac" } ]
     }
   }
   ```

4. `GET` the agent again and assert that the Activity protocol, the public-endpoint flag, the Bot Service scheme and `AzureRbac` are all present. Fail loudly if not.
5. If `--download-package` is set, `POST {endpoint}/agents/{agent}/microsoft365/zip?api-version=v1` with the same body as step 6, and save `out/{agent}-appPackage.zip`. Extract `manifest.json` and record `id`, `bots[0].botId` and `webApplicationInfo.id` for the catalog.
6. Publish:

   ```http
   POST {endpoint}/agents/{agent}/microsoft365/publish?api-version=v1
   {
     "agentDisplayName": "<display name>",
     "performBotRegistration": true,
     "publishScope": "Shared",
     "publishAsAutopilot": false,
     "appVersion": "1.0.0",
     "shortDescription": "Demo agent: Method 2 observability",
     "fullDescription": "Foundry agent published to Microsoft 365 from a private project.",
     "developerName": "<org>",
     "developerWebsiteUrl": "<url>",
     "privacyUrl": "<url>",
     "termsOfUseUrl": "<url>"
   }
   ```

   Save the returned `titleId`. If the API reports that the version already exists, tell the user to bump `--app-version`.
7. Write one row to `AgentCatalog_CL` through the Logs Ingestion API (Section 9), and to `out/catalog.json`.
8. Print the next steps:
   - **Tenant scope:** a Microsoft 365 admin approves the request in the admin center, and the agent then appears under *Built by your org*.
   - **Shared scope:** the agent appears under *Your agents*. Run script 40 so test users get Foundry Agent Consumer.

**`scripts/40-grant-agent-access.ps1`.** For Shared scope, assign **Foundry Agent Consumer** to `testUserGroupId` at project scope, or at agent scope if supported (**VERIFY** the agent-scope resource ID format).

---

## 9. Data model in Log Analytics

C3 and C4 land in the standard Application Insights tables. Everything else lands in custom tables created by `custom-tables.bicep` and fed through the DCR (Section 6.4).

### 9.1 Where each capture point lands

| # | Table (Log Analytics name) | Written by | Typical delay |
|---|---|---|---|
| C1 | `CopilotAudit_CL` | Audit collector Function | Hours: audit availability plus the collector schedule. Measure it in test T1 |
| C2 | `AgentsUsageReport_CL` | `51-import-agents-usage-csv.py` (manual export) | Days (report refresh) |
| C3 | `AppDependencies` / `AppRequests` (`Properties` column) | Foundry server-side tracing | Minutes |
| C4 | `AppDependencies` (span `chargeback.turn`) | Hosted agent code | Minutes |
| C6 (optional) | `AppRequests` / `AppDependencies` (span `chargeback.tool.call`, role `mock-snowflake-mcp`). With M12, also `ApiManagementGatewayLogs` and the custom metric `chargeback.tool.calls` | Mock MCP server (M11), APIM (M12) | Minutes |
| Reference | `ModelPricing_CL`, `AgentCatalog_CL`, `UserDirectory_CL` | `50-load-reference-data.py`, publish script, optional directory sync | On demand |

The saved functions run in the **workspace**, so they use the workspace table names (`AppDependencies`, `AppRequests`, `AppTraces`) and the `Properties` column. The azure-skills KQL templates use the Application Insights names (`dependencies`, `customDimensions`). Translate them; don't mix the two.

### 9.2 Custom table schemas

Every table also has `TimeGenerated` (datetime).

**`CopilotAudit_CL`** (C1)

| Column | Type | Notes |
|---|---|---|
| `RecordId` | string | De-duplication key |
| `Operation` | string | `CopilotInteraction` or `ConnectedAIAppInteraction` |
| `RecordType` | string | Audit record type |
| `UserId` | string | Entra object ID: the first GUID-shaped value of `auditData.UserKey` or the record's `userId`, otherwise empty (Section 6.5) |
| `UserUpn` | string | `userPrincipalName`, else `auditData.UserId` (a UPN in the audit schema) |
| `AgentId` | string | Documented as `<category>.<GUID>` (for example `CopilotStudio.CustomEngine.<GUID>`). Which catalog key the GUID matches is reported by test T1 |
| `AgentName` | string | |
| `AgentVersion` | string | |
| `AppIdentity` | string | For example `ConnectedAIApp.AzureAI.<resource>` |
| `AppHost` | string | Teams, Copilot Chat and so on |
| `ThreadId` | string | Used by test T6 |
| `ClientRegion` | string | |
| `RawAuditData` | dynamic | Full `auditData`, kept for discovery |

**`AgentsUsageReport_CL`** (C2, optional). Columns: `ReportRefreshDate`, `ReportPeriod`, `UserUpn`, `AgentName`, `AgentId`, `LastActivityDate`, `ActivityCount`, `RawRow` (dynamic). Source: the **Users and agent details** table of the Microsoft 365 admin center Agents usage report (Reports > Usage > Microsoft Copilot > Agents). Learn documents its columns as Agent ID, Agent name, Creator type, Username, Responses sent to users and Last activity date (UTC). Script 51 maps Username → `UserUpn` and Responses sent to users → `ActivityCount`. The report has no refresh-date or period column: `ReportPeriod` comes from `--report-period` (7 or 30) and `ReportRefreshDate` is the import time. Creator type and any column added later stay in `RawRow`. Usernames are anonymized unless a Global Administrator turns on "Show user details" in the reports settings.

**`ModelPricing_CL`**

| Column | Type | Notes |
|---|---|---|
| `ModelPrefix` | string | Matched against `gen_ai.response.model` with `startswith` (response models carry a version suffix) |
| `DeploymentType` | string | `GlobalStandard`, `DataZoneStandard`, `ProvisionedManaged` and so on |
| `InputPer1M` | real | Price per 1M input tokens |
| `CachedInputPer1M` | real | Price per 1M cached input tokens |
| `OutputPer1M` | real | Price per 1M output tokens |
| `Currency` | string | |
| `EffectiveFrom` | datetime | |
| `Source` | string | For example "EA rate card, 2026-11" |
| `LongContextThreshold` | long | Optional long-context tier. A model call whose input tokens exceed this value uses the `Long*` prices. Empty: the tier isn't applied |
| `LongInputPer1M` / `LongCachedInputPer1M` / `LongOutputPer1M` | real | Long-context prices (gpt-6.x models have short- and long-context meters) |

**`AgentCatalog_CL`**: `FoundryAgentName`, `FoundryAgentVersion`, `DisplayName`, `M365AppId`, `BotId`, `TitleId`, `PublishScope`, `OwnerCostCenter`, `Owner`, `ProjectName`.

**`UserDirectory_CL`**: `UserId` (Entra object ID), `UserUpn`, `Department`, `CostCenter`, `Source` (`graph` or `file`).

### 9.3 Reference data rules

- `config/model-pricing.json` ships with `null` prices. `50-load-reference-data.py` **refuses to load** while any price is `null`. FinOps fills in prices from the customer's rate card or the Azure retail prices for the deployed model and region. The repo never invents a price. Filled-in prices go in the git-ignored `config/model-pricing.local.json`, which the script prefers.
- The file lists one entry per deployed model (`gpt-4.1` and `gpt-6.2-sol` by default). A model priced by context length adds a `longContext` block (`thresholdInputTokens` plus the three long-context prices). Learn defines "context" as the input tokens of one request, using the same threshold as OpenAI. The threshold isn't in the retail prices API (**VERIFY** it on the Azure OpenAI pricing page). With a `null` threshold the tier is loaded but not applied, and script 50 says so.
- Cache-write meters (gpt-6.x "Cache writes", 30 minutes and 12 hours) aren't modeled. The C3 spans carry no cache-write count. The Responses usage object has `input_tokens_details.cache_write_tokens`, but it was 0, and so was every other count, for gpt-6.2-sol in M9. Section 11.4 reconciliation catches the difference.
- For a provisioned (PTU) deployment, set `DeploymentType = ProvisionedManaged` and use the token-share allocation in Section 11.3 instead of per-token prices.
- If `syncUserDirectory` is false, the script loads `UserDirectory_CL` from `config/cost-centers.json` (copied from the example file; git-ignored).

---

## 10. KQL functions and attribution logic

One file per function in `kql/`, deployed as saved functions (Section 6.6). Each file starts with a comment block: purpose, parameters, output columns and the capture points it reads. Tests in `tests/kql/` run each function against small `datatable()` fixtures.

### 10.1 Function list

| Function | Parameters | Returns |
|---|---|---|
| `fn_FoundrySpans()` | none | Every span (C3 and C4) that carries GenAI token usage, with the attributes flattened |
| `fn_ModelUsage(start, end)` | datetime, datetime | One row per model call after de-duplication (10.3) |
| `fn_PricedUsage(start, end)` | datetime, datetime | `fn_ModelUsage` plus estimated cost |
| `fn_AuditInteractions(start, end)` | datetime, datetime | De-duplicated C1 rows mapped to the Foundry agent name through the catalog |
| `fn_PlatformUserMap()` | none | Learned map from `x-agent-user-id` to Entra object ID (10.4) |
| `fn_Fix3Allocation(start, end, windowSec, skewSec)` | datetime, datetime, int, int | Time-window allocation of C3 usage that has no user (10.5) |
| `fn_Showback(start, end)` | datetime, datetime | Tokens and cost by day, agent and model |
| `fn_Chargeback(start, end, windowSec, skewSec)` | datetime, datetime, int, int | Tokens and cost by day, cost center, user, agent and model, with `AttributionMethod` and `Confidence` |
| `fn_AttributionCoverage(start, end, windowSec, skewSec)` | datetime, datetime, int, int | Share of tokens and cost by attribution method and confidence |
| `fn_ToolCalls(start, end)` | datetime, datetime | One row per tool call (C6) from the mock's spans, joined to APIM logs when present: time, agent, tool, status, rows, duration, caller identity, user hint and `UserSource` (`header`, `token`, `none`). Empty when M11 is off |

### 10.2 `fn_FoundrySpans()`

```kql
union isfuzzy=true
  (AppDependencies | extend SpanTable = "AppDependencies"),
  (AppRequests     | extend SpanTable = "AppRequests")
| where isnotempty(Properties["gen_ai.usage.input_tokens"]) or isnotempty(Properties["gen_ai.usage.output_tokens"])
| extend P = Properties
| project TimeGenerated, OperationId, SpanId = Id, Name, AppRoleName, SpanTable,
    Source            = iff(Name == "chargeback.turn", "C4", "C3"),
    OpName            = tostring(P["gen_ai.operation.name"]),
    ResponseId        = tostring(P["gen_ai.response.id"]),
    ConversationId    = coalesce(tostring(P["gen_ai.conversation.id"]), tostring(P["chargeback.channel.conversation_id"])),
    AgentName         = tostring(P["gen_ai.agent.name"]),
    AgentId           = tostring(P["gen_ai.agent.id"]),
    Model             = coalesce(tostring(P["gen_ai.response.model"]), tostring(P["gen_ai.request.model"])),
    InputTokens       = tolong(P["gen_ai.usage.input_tokens"]),
    OutputTokens      = tolong(P["gen_ai.usage.output_tokens"]),
    CachedInputTokens = coalesce(tolong(P["chargeback.usage.cached_input_tokens"]), 0),
    UserOid           = tostring(P["chargeback.user.aad_object_id"]),
    PlatformUserId    = tostring(P["chargeback.user.platform_id"]),
    TraceUserId       = tostring(P["enduser.id"]),   // VERIFY (test T2): the Fix 1 attribute name, if one exists
    ChannelId         = tostring(P["chargeback.channel.id"])
```

### 10.3 `fn_ModelUsage(start, end)`: count every model call once

There are two ways the same tokens could be counted twice:

1. **Nested C3 spans.** Foundry can put usage on both the agent span and the model-call span. Count only one level. A `let TokenSpanOps = dynamic(["chat"]);` at the top of the function sets that level. Validation item V3 confirms which level carries the authoritative totals. **VERIFY**
2. **C3 plus C4 for hosted agents.** The hosted agent's own span (C4) and a Foundry span (C3) may describe the same model call. De-duplicate on `gen_ai.response.id` and keep the C4 row, because it carries the user. Take each token count as the **larger** of the two spans. For gpt-6.2-sol, the Responses API returns `usage` with every count at 0 (seen in M9), so the C4 span records 0 tokens while the C3 `chat` span records the real counts. Prefer the C3 model name (it carries the version), and record the span the counts came from in `TokensFrom`. Raise the zero usage with the Foundry product group.

```kql
let TokenSpanOps = dynamic(["chat"]);   // V3: confirmed in M7
fn_FoundrySpans()
| where TimeGenerated between (start .. end)
| where Source == "C4" or OpName in (TokenSpanOps)
| extend DedupeKey = iff(isnotempty(ResponseId), ResponseId, SpanId),
         Priority  = iff(Source == "C4", 2, 1)
| summarize arg_max(Priority, *), MaxInput = max(InputTokens), MaxOutput = max(OutputTokens),
    MaxCached = max(CachedInputTokens), C3Model = take_anyif(Model, Source == "C3") by DedupeKey
| extend TokensFrom = iff(Source == "C4" and InputTokens == 0 and OutputTokens == 0 and (MaxInput > 0 or MaxOutput > 0), "C3", Source)
| extend InputTokens = MaxInput, OutputTokens = MaxOutput, CachedInputTokens = MaxCached,
         Model = iff(isnotempty(C3Model), C3Model, Model)
| project-away MaxInput, MaxOutput, MaxCached, C3Model
```

Reconciliation check R1 (Section 12.3) proves that hosted-agent turns aren't double-counted.

### 10.4 `fn_PlatformUserMap()`: learn who an opaque ID belongs to

`x-agent-user-id` is opaque. But when a C4 span carries **both** the opaque ID and `aadObjectId`, that pair is a known mapping. Once the map exists, a span that only has the opaque ID can still be attributed with high confidence.

```kql
AppDependencies
| where Name == "chargeback.turn"
| extend PlatformUserId = tostring(Properties["chargeback.user.platform_id"]),
         UserOid        = tostring(Properties["chargeback.user.aad_object_id"])
| where isnotempty(PlatformUserId) and isnotempty(UserOid)
| summarize Pairs = count(), LastSeen = max(TimeGenerated) by PlatformUserId, UserOid
| summarize arg_max(Pairs, UserOid, LastSeen), DistinctOids = dcount(UserOid) by PlatformUserId
| where DistinctOids == 1          // never use an ambiguous mapping
| project PlatformUserId, MappedOid = UserOid, Pairs, LastSeen
```

If test T4 shows `aadObjectId` never arrives, this map stays empty. Opaque-only spans are then reported as `Fix2-platformId-opaque` with medium confidence: they count distinct users correctly but can't name them. An optional extension (off by default) can learn the mapping from co-occurrence with C1 audit rows. Accept a mapping only after the same pair has matched uniquely at least N times (parameter, default 5).

### 10.5 `fn_Fix3Allocation(start, end, windowSec, skewSec)`: approximate join

This applies to C3 usage that has no user ID (prompt agents, and hosted agents if C4 is missing).
- Candidate users are the C1 audit interactions for the **same Foundry agent**, whose audit time minus `skewSec` falls within ± `windowSec` of the span.
- `skewSec` is the median audit-to-span offset measured in test T3. `windowSec` defaults to 120.

| Candidates in the window | Allocation | `AttributionMethod` | `Confidence` |
|---|---|---|---|
| Exactly one user | 100% to that user | `Fix3-window` | `medium` |
| Two or more users | Split evenly across them | `Fix3-window-split` | `low` |
| None | Agent owner's cost center | `Unattributed` | `none` |

Implementation pattern (KQL has no range join, so bucket the times):

```kql
let w = windowSec * 1s;
let usage = fn_PricedUsage(start, end) | where Source == "C3" and isempty(TraceUserId);
let audit = fn_AuditInteractions(start - 1h, end + 1h)
    | extend AdjTime = TimeGenerated - skewSec * 1s
    | extend Bucket = range(bin(AdjTime - w, w), bin(AdjTime + w, w), w)
    | mv-expand Bucket to typeof(datetime)
    | project FoundryAgentName, Bucket, AdjTime, AuditUserId = coalesce(UserId, UserUpn);
let matched = usage
    | extend Bucket = bin(TimeGenerated, w)
    | join kind=inner audit on $left.AgentName == $right.FoundryAgentName, Bucket
    | where abs(datetime_diff('second', TimeGenerated, AdjTime)) <= windowSec
    | summarize Candidates = make_set(AuditUserId) by DedupeKey;
usage
| join kind=leftouter matched on DedupeKey
| extend CandidateCount = coalesce(array_length(Candidates), 0)
| extend Candidates = iff(CandidateCount == 0, dynamic([""]), Candidates)
| mv-expand UserKey = Candidates to typeof(string)
| extend Share = iff(CandidateCount == 0, 1.0, 1.0 / CandidateCount),
         AttributionMethod = case(CandidateCount == 1, "Fix3-window", CandidateCount > 1, "Fix3-window-split", "Unattributed"),
         Confidence        = case(CandidateCount == 1, "medium",      CandidateCount > 1, "low",               "none")
```

`fn_AuditInteractions` maps audit rows to `FoundryAgentName` through `AgentCatalog_CL`. Expand the catalog's candidate keys (`M365AppId`, `BotId`, `TitleId`, `DisplayName`) with `mv-expand` and join on the audit row's `AgentId` or `AgentName`. Which key actually matches is decided by test T1. **VERIFY**

### 10.6 `fn_Chargeback(start, end, windowSec, skewSec)`

The function unions three attribution paths, in priority order:

1. **Fix 2** (C4 rows):
   - `aadObjectId` present: `Fix2-aadObjectId`, high confidence.
   - Opaque ID mapped by `fn_PlatformUserMap`: `Fix2-platformId-mapped`, high.
   - Opaque ID only: `Fix2-platformId-opaque`, medium.
2. **Fix 1** (C3 rows with `TraceUserId`): `Fix1-trace`, high. This path only produces rows if test T2 passes.
3. **Fix 3** (`fn_Fix3Allocation`): medium, low or none, as in 10.5.

Then:
- Join `UserDirectory_CL` on `UserKey` (object ID or UPN) to get `CostCenter`. Fall back to the agent owner's cost center from `AgentCatalog_CL`.
- Multiply tokens and cost by `Share`.
- Summarize by `Day`, `CostCenter`, `UserKey`, `UserUpn`, `AgentName`, `Model`, `AttributionMethod`, `Confidence`.

**Totals invariant:** for the same time range, the sum of allocated cost in `fn_Chargeback` must equal the total cost in `fn_Showback`. Test R2 checks this.

---

## 11. Workbook and cost model

### 11.1 Workbook (`workbooks/chargeback.workbook.json`)

**Global parameters:** `TimeRange`, `Agent` (multi-select), `CostCenter` (multi-select), `MinConfidence` (`high`, `medium`, `low`, `none`), `WindowSec` (default 120), `SkewSec` (default from the findings report).

| Tab | Content |
|---|---|
| Overview | KPI tiles: total tokens, estimated cost, active users (C1), agents, and **attribution coverage %** (share of cost at high or medium confidence). Trend of tokens per day by agent |
| Showback | `fn_Showback`: tokens and cost by agent × model × day; stacked bar chart and grid |
| Chargeback | `fn_Chargeback`: cost center → user → agent grid with `AttributionMethod` and `Confidence` columns. Filtered by `MinConfidence`. "Export to Excel" enabled |
| Attribution quality | `fn_AttributionCoverage`: stacked bar of cost by method and confidence. Fix 3 ambiguity rate (share of `Fix3-window-split`). Histogram of audit-to-span skew (from the T3 probe) |
| Audit activity | C1 interactions per user per agent and host (Teams vs Copilot). C2 rows side by side if loaded |
| Tool calls (M11) | `fn_ToolCalls`: calls per agent and tool, success rate, latency, and the share of calls with a user (`header` or `token`) vs `none`. Tokens per turn with and without tool calls, from C3 and C4. Banner: *"User IDs on tool calls come from agent-set headers, not authentication."* |
| Trace explorer | Pick a conversation; list its spans in time order with tokens. Link to the Application Insights end-to-end transaction view |

Show a text banner at the top of the Chargeback tab: *"Rows labeled medium or low confidence are estimates from a time-window join. Use them for showback, not invoicing, unless FinOps accepts the accuracy measured in test T7."*

### 11.2 Pay-as-you-go cost

Applied in `fn_PricedUsage`, using the longest `ModelPrefix` that matches the response model:

```
Cost = (InputTokens − CachedInputTokens) × InputPer1M / 1,000,000
     + CachedInputTokens × CachedInputPer1M / 1,000,000
     + OutputTokens × OutputPer1M / 1,000,000
```

For a model with a long-context tier (`LongContextThreshold` set), a model call with `InputTokens > LongContextThreshold` uses `LongInputPer1M`, `LongCachedInputPer1M` and `LongOutputPer1M` instead. `fn_PricedUsage` returns the rates it applied and a `LongContext` flag. Price rows loaded before the tier existed still work: the function reads the new columns with `column_ifexists()`.

The demo uses the latest price row per model prefix. Effective-dated pricing is a production follow-up.

### 11.3 Provisioned (PTU) deployments

There's no per-token price. Allocate the deployment's monthly reserved cost (a FinOps input) by each user's **share of tokens**, weighting output tokens as configured in `config/model-pricing.json` (`ptuOutputWeight`). The workbook shows this as `AllocatedPtuCost`.

### 11.4 Reconcile with actual spend

This is a manual step, documented in the runbook. Compare the workbook's estimated cost for a full month with Azure Cost Management actuals for the Foundry account, filtered by resource and meter. Record the variance in the findings report. Differences come from pricing tiers, non-token meters, and calls made outside the published agents (for example the playground).

`scripts/80-export-chargeback.py` runs `fn_Chargeback` for a month with the Azure Monitor Query SDK (`LogsQueryClient`) and writes `out/chargeback-<yyyy-MM>.csv` with the confidence columns.

### 11.5 Tool calls (M11, optional)

Snowflake compute is billed by Snowflake, not as Azure tokens, so the demo doesn't price tool calls by default. `config/model-pricing.json` has an optional `toolCallUnitCost` (`null`). If FinOps sets it, `fn_Chargeback` adds a separate `ToolCost` column: tool calls times the unit cost, allocated to the user when `UserSource` is `header` or `token`, otherwise to the agent owner's cost center with `AttributionMethod = ToolCall-unattributed`. It illustrates allocating warehouse cost; it isn't a Snowflake bill. Check R2 compares token cost only.

The tokens a tool turn adds (tool definitions, calls and results in the model's context) are already in C3 and C4, so they flow through showback and chargeback with no extra logic.

---

## 12. Demo runbook and test plan

### 12.1 Before you start

| Need | Who | Notes |
|---|---|---|
| Owner on the target resource group (or Contributor + User Access Administrator) | Operator | For `azd provision` and role assignments (Section 5.1). Registering resource providers needs subscription-level rights |
| An existing resource group and the azd environment values | Operator | Section 5.1. `00-check-prereqs.ps1` confirms both |
| Subscription and test users in the same Entra tenant | Operator | `00-check-prereqs.ps1` checks this. If you don't administer the subscription's tenant, use a demo tenant where you're an admin |
| Azure Policy review | Operator | `00-check-prereqs.ps1` lists the policy assignments that apply to the resource group |
| Privileged Role Administrator or Global Administrator | Entra admin | Graph application permissions for the collector (one time) |
| Microsoft 365 admin | M365 admin | Approve Tenant-scope publishing (optional step) |
| Purview audit enabled | Compliance admin | Unified audit logging is on by default in most tenants. Check it anyway |
| Three test users | Operator | Teams plus Microsoft 365 Copilot, or Copilot Chat with agents allowed by tenant policy (**VERIFY** policy). Put them in `testUserGroupId` and `env/test-users.json` (object ID and UPN) |
| Teams app policies | Teams admin | Users must be allowed to use shared and custom agents |

### 12.2 Steps

| # | Step | Where | Command or action |
|---|---|---|---|
| 1 | Set the deployment target and check prerequisites | Laptop | `azd env new` and `azd env set` (Section 5.1), then `./scripts/00-check-prereqs.ps1` |
| 2 | Provision | Laptop | `azd provision` (deploys into `AZURE_RESOURCE_GROUP`; the hosted agent deploys in step 6) |
| 3 | Graph permissions (if not done by Bicep) | Laptop (admin) | `./scripts/05-grant-graph-permissions.ps1` |
| 4 | Connect to the jump box | Bastion | Clone the repo, `az login`, `azd auth login`, `azd env new` with the same three values from Section 5.1, then `azd env refresh` |
| 5 | Create the prompt agent | Jump box | `python scripts/10-create-prompt-agent.py` |
| 6 | Deploy the hosted agent and grant its identity | Jump box | `./scripts/20-deploy-hosted-agent.ps1`, then `./scripts/25-grant-agent-identity-telemetry.ps1` |
| 6b | Optional: deploy the mock tool (M11) | Jump box | `./scripts/15-deploy-mock-tools.ps1`, then rerun script 10 and redeploy the hosted agent so both agents get the MCP tool |
| 7 | Smoke tests S1–S3 (and S4 with M11) | Laptop and jump box | Section 12.3 |
| 8 | Publish both agents (Shared) | Jump box | `python scripts/30-publish-agent.py --agent demo-prompt-agent --scope Shared …` and the same for the hosted agent |
| 9 | Grant test users access | Jump box | `./scripts/40-grant-agent-access.ps1` |
| 10 | Load reference data | Laptop | `python scripts/50-load-reference-data.py` |
| 11 | Run the scripted conversations | Teams and Copilot | Testers follow `tests/test-plan.csv` (12.4) |
| 12 | Optional control traffic | Jump box | `python scripts/60-direct-control-calls.py` (calls through `AzureRbac` from inside the VNet, so their traces can be compared with channel traffic). Prompt agents get a Responses call. Hosted agents get one message Activity on channel `control`, carrying the operator's object ID and tenant ID (the endpoint requires the caller's tenant ID and a Bot Framework `serviceUrl`) |
| 13 | Wait for data | | Traces: minutes. Audit: hours (T1 measures it). The collector runs hourly |
| 14 | Run the probes and write the findings | Laptop | `python scripts/70-probe-attribution.py --since <start of step 11>` writes `out/attribution-findings.md` from `docs/attribution-findings-template.md` |
| 14b | Optional: tool probes (M11/M12) | Laptop | `python scripts/75-probe-tools.py --since <start of step 11>` adds tests T8–T9 to the findings report |
| 15 | Show the workbook and export | Portal and laptop | Open the "Foundry M365 chargeback" workbook. `python scripts/80-export-chargeback.py --month <yyyy-MM>` |
| 16 | Optional: Tenant scope and C2 | Jump box and admin center | Republish one agent with `--scope Tenant --app-version 1.0.1`, get admin approval, export the Agents usage report CSV, run `51-import-agents-usage-csv.py` |
| 17 | Tear down | Laptop | `./scripts/99-teardown.ps1 -WhatIf`, review the list, then `./scripts/99-teardown.ps1` (Section 14). The resource group stays |

### 12.3 Smoke and reconciliation checks

| # | Check | Pass when |
|---|---|---|
| S1 | The project endpoint is private | A Responses call to the project endpoint from the laptop (outside the VNet) is refused. The same call from the jump box succeeds |
| S2 | The Activity route works | Each published agent answers in Teams and in Microsoft 365 Copilot |
| S3 | Telemetry arrives | C3 spans for both agents and a C4 span for the hosted agent appear within 15 minutes of a test message |
| S4 | The mock tool is private (M11) | From the laptop, the mock's host name doesn't resolve or connect. From the jump box, an MCP `initialize` and `tools/list` against the mock (and against the APIM URL with M12) succeed |
| R1 | No double counting | For hosted-agent conversations, `fn_ModelUsage` returns one row per model call, and C3 + C4 token totals aren't summed |
| R2 | Totals invariant | Allocated cost in `fn_Chargeback` equals `fn_Showback` for the same range (within rounding) |
| R3 | Tool calls reconcile (M11) | Every `chargeback.tool.call` span from the mock is reported next to Foundry's own MCP spans in C3 (`execute_tool mcp_<label>.<tool>`; reference only, because they also count calls that failed before reaching the mock). With M12, every mock span joins an APIM request on the request ID (`fn_ToolCalls` `ViaGateway`), and APIM's `chargeback.tool.call` trace records are at least as many as the mock spans |

### 12.4 Attribution tests T1–T7, plus tool tests T8–T9 (`scripts/70-probe-attribution.py`, `scripts/75-probe-tools.py`)

**Ground truth.** Each row of `tests/test-plan.csv` has a `slot` (UTC start time), `tester`, `agent`, `host` (Teams or Copilot) and `prompt`.
- Slots are 5 minutes apart, so a single message can be matched to its tester by time.
- Burst slots (`burst=true`) put two or three testers on the same agent within one minute, which is what test T7 needs.
- Testers send exactly one message per slot and record any miss in the `notes` column.
- Rows with `tool=true` ask a data question that needs the mock tool. Include them only when M11 is on.

| # | Question | How the probe answers it | Decision it drives |
|---|---|---|---|
| T1 | Which audit record type and agent IDs do Foundry agents produce, and how long do they take to appear? | Groups `CopilotAudit_CL` by `Operation`, `RecordType` and `AppIdentity`. Lists which `AgentId` values match which catalog key. Measures slot-to-ingestion delay | Narrows `auditOperations`. Sets the catalog join key. Sets the expectation for audit latency |
| T2 | Fix 1: do Foundry traces carry the user? | Searches every C3 span's `Properties` (and `AppTraces`) for each tester's object ID and UPN in the test window. Reports any attribute that holds them | Pass: Fix 1 is the primary path for all agents. Fail: confirm with the Foundry product group (the pilot exit criterion) |
| T3 | What's the audit-to-span time skew? | For non-burst slots, pairs each C1 row with the C3 span for the same agent and slot. Reports median, p95 and max offset | Sets `skewSec` and a minimum `windowSec` |
| T4 | Does `aadObjectId` reach the hosted agent? | Share of C4 spans with a non-empty `chargeback.user.aad_object_id`, split by host, compared with the tester's real object ID | Pass: Fix 2 is high confidence for hosted agents |
| T5 | Is `x-agent-user-id` stable per user? | For each tester, counts distinct platform IDs across hosts and conversations, and checks no two testers share one. Reports whether it equals the object ID | Stable: `fn_PlatformUserMap` is reliable. Equal to the object ID: no map needed |
| T6 | Is there a conversation-level join key? | Compares audit `ThreadId` with C4 `chargeback.channel.conversation_id` and C3 `gen_ai.conversation.id` | A match turns the Fix 3 time join into an exact join for that agent type |
| T7 | How accurate is Fix 3 under concurrency? | Runs `fn_Fix3Allocation` at `windowSec` = 30, 60, 120 and 300 and scores it against the ground truth (and against C4 for the hosted agent). Reports the share of tokens attributed correctly, ambiguously and wrongly | FinOps decides whether Fix 3 is good enough for chargeback or only for showback |
| T8 | Do tool calls reach the private mock from Teams and Copilot? (M11, script 75) | Compares `tool=true` slots with `chargeback.tool.call` spans per agent and host. Reports the failure and retry rate | Confirms the private tool path works for published agents (validation item V8) |
| T9 | What does C6 learn about the user? (M11/M12, script 75) | For each tool call, reports `UserSource`: `header` (hosted agent), `token` (`entra` mode; expect the Foundry identity, not the user) or `none` (prompt agent). Checks header user IDs against ground truth | Shows the customer when tool telemetry can be charged back per user |

**Findings report** (`out/attribution-findings.md`). One section per test with the evidence query and result, then a decision:
- **T2 passes:** use Fix 1 for all agents.
- **T2 fails, T4 or T5 passes:** use Fix 2 for hosted agents. Choose per prompt agent between Fix 3 (if T7 meets the FinOps threshold, parameter `fix3AccuracyThreshold`, default 0.95) and wrapping it as a hosted agent.
- **None pass the threshold:** recommend Method 6B for the agents that need exact per-user chargeback.
- **Always:** agents that need per-user token quotas or throttling need Method 6B whatever the results. The tests decide per-user tracking; only a gateway in front of the agent can enforce limits.
- **Tool path (M11/M12):** record T8 reliability and the T9 `UserSource` mix. If the customer needs per-user chargeback of Snowflake tool calls, the real path needs per-user auth to Snowflake (OAuth identity passthrough) or a hosted agent that stamps the user.

**How script 70 runs the tests** (M9):
- **Ground truth.** The test plan's slots are rebased so the first slot equals `--since`. Testers come from `env/test-users.json`; placeholder entries are ignored. The operator running the script is added as `operator (control)`. Control calls (channel `control`, from script 60) count as evidence, never as a tester result.
- **Results.** Each test gets **PASS**, **FAIL** or **INCONCLUSIVE**. INCONCLUSIVE means the window has no data for that test, for example no audit records or no Teams or Copilot traffic.
- **T2 scope.** T2 counts only C3 (Foundry server-side) spans. Telemetry from a hosted agent's own container (the roles that emit `chargeback.turn`) is listed separately as Fix 2 evidence: the agent server framework stamps `user.id` and `UserId` there.
- **Privacy.** The report names testers by label, and the evidence queries show `<tester and operator IDs>` instead of real IDs. `out/` stays git-ignored.

**M9 run (December 2026, control traffic only; no licensed testers, no audit data):**
- R1 and R2 pass.
- T2: the operator's ID appears in none of the 28 C3 spans from direct calls.
- T4: 8 of 8 control C4 spans carry `aadObjectId`.
- T5: for direct `AzureRbac` calls, `x-agent-user-id` equals the caller's object ID and is stable. Confirm it with channel traffic.
- T1, T3, T6 and T7 need audit records (blocked on the Graph admin grant).
- The decision stays pending until runbook step 11 runs with licensed testers.

---

## 13. Security and privacy

- **User IDs are personal data.** Object IDs, UPNs and cost centers end up in `CopilotAudit_CL`, `UserDirectory_CL` and the C4 spans.
  - Keep the workspace in resource-context access mode.
  - Grant query rights only to operators and FinOps.
  - Use table-level RBAC for `CopilotAudit_CL` and `UserDirectory_CL` if the workspace is shared.
  - For wider audiences, share the cost-center-level export, not the user-level grid.
- **Retention.** Demo default is 30 days. Production retention follows the customer's data retention policy for audit and telemetry data.
- **No message content.**
  - The hosted agent runs with `LOG_MESSAGE_CONTENT=false` and never logs prompts, replies, headers or tokens.
  - Keep message content out of the traces. Foundry has no documented project setting that turns off content in server-side traces (Learn "Tracing and data handling": tracing is on for the whole project once Application Insights is connected). Content arrives in two places:
    - **`gen_ai.input.messages` and `gen_ai.output.messages` on C3 spans** (seen in M7). `trace-content-filter.bicep` (Section 6.6a) removes those attributes at ingestion with a workspace transformation DCR, so they're never stored in `AppDependencies`, `AppRequests` or `AppTraces`.
    - **The dedicated `AppGenAIContent` table.** It can't be transformed, so `07-protect-trace-content.ps1` makes it a protected table with 4-day retention. Only Privileged Monitoring Data Reader can read it, and nobody in the demo gets that role.

    Code-level GenAI instrumentation uses `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT` (default `false`); the hosted agent sets it to `false` explicitly. Spans stored before the filter was linked age out with workspace retention.
  - Purview remains the system of record for interaction content where the customer's compliance policies capture it.
- **Attribution, not authorization.** The user IDs in the spans are for reporting only. Foundry has already authenticated and authorized the caller (Bot Service token validation plus `BotServiceRbac` or `BotServiceTenant`) before the agent runs.
- **The public Activity route is narrow.** With PNA disabled, only the Activity Protocol route is reachable from the Microsoft channel service; it's source-IP filtered and token validated. Responses, management and other protocols stay private. Smoke test S1 shows this in the demo.
- **Mock tool (M11/M12).** The mock serves synthetic data only and has no public endpoint (internal Container Apps environment; APIM in internal mode). `sql_execute` is read-only and row-capped. The `x-chargeback-*` headers are attribution hints set by agent code, never authentication. In a real customer setup, per-user tool attribution needs per-user auth to Snowflake (OAuth identity passthrough) or an agent that stamps the user.
- **The collector is high-privilege.** `AuditLogsQuery.Read.All` reads the whole tenant's audit log.
  - In production, put the collector in its own resource group with tightly scoped Contributor rights. In the demo it shares the demo resource group.
  - Disable basic publishing credentials on the Function App.
  - Deploy it only from this repo's pipeline.
  - If the customer already streams audit data (for example to Sentinel), point the KQL functions at that table and set `deployCollector = false`.
- **No secrets.** Managed identity everywhere. Application Insights local auth is disabled, Function storage uses identity-based connections, and no keys are written to outputs, app settings or the repo.
- **Supply chain.**
  - Pin Python packages and the container base image.
  - Record the vendored template's commit SHA.
  - Enable Dependabot and secret scanning on the repo.

---

## 14. Cost and cleanup

**Cost drivers.** No prices are listed here on purpose; use the Azure pricing calculator for the chosen region.
- Standard setup dependencies (Cosmos DB, AI Search, Storage).
- Model tokens.
- Azure Bastion and the jump box VM.
- Log Analytics ingestion and retention.
- The Function App.
- Container Registry.
- With M11, Container Apps (one always-on replica). With M12, API Management, which bills by the hour whether it's used or not. `99-teardown.ps1 -Component ToolGateway` (or `MockTools`) deletes just those between demos; set `DEPLOY_TOOL_GATEWAY` (or `DEPLOY_MOCK_TOOLS`) to `false` first, or the next `azd provision` recreates them.

Stop the jump box VM when you aren't demoing. Set `deployJumpbox = false` if you have VPN or ExpressRoute.

**`scripts/99-teardown.ps1`**
1. Remove the published agents from Microsoft 365. This is manual:
   - **Tenant scope:** a Microsoft 365 admin removes or blocks the app in the admin center.
   - **Shared scope:** remove access by deleting the Foundry Agent Consumer assignments (script 40 with `-Remove`).
   - Foundry doesn't document an unpublish API (checked on Learn in M10); deleting the account stops the agents from answering. If an API appears, call it here (**VERIFY** in `99-teardown.ps1`).
2. **Never delete the resource group.** The script never calls `az group delete` or `azd down`. The resource group existed before the demo and may hold other resources. Older azd versions could delete resource groups azd didn't create, and the demo shouldn't depend on which version is installed.
3. **Find what to delete.** List every resource in `AZURE_RESOURCE_GROUP` tagged `azd-env-name = <current azd environment>`. Add the untagged resources that Azure creates for them, identified by what they point to: the Application Insights "Failure Anomalies" smart detector rule (its scope is a tagged component) and the Event Grid system topics on the storage accounts (their source is a tagged account). Also list the other resources in the group; the script leaves those alone. Show both lists and ask for confirmation by typing the environment name. Support `-WhatIf` (list only, delete nothing) and `-Force` (skip the prompt, for CI).
4. **Delete the tagged resources in dependency order**, waiting for each step to finish:
   1. Function App and its storage, workbook, saved searches, DCR, then the jump box VM (with its disk and NIC), Bastion and its public IP. With M12, APIM, then purge the soft-deleted service (`az apim deletedservice purge`), and its private DNS zone; the full teardown removes `apim-subnet` and its NSG with the jump box VNet (internal mode needs no public IP resource). With M11, the mock container app, its Container Apps environment, its identity and its private DNS zone.
   2. Foundry project, then the Foundry account. Purge the soft-deleted account (`az cognitiveservices account purge --location <location> --resource-group <rg> --name <account>`) so the name can be reused.
   3. Standard-setup dependencies (Cosmos DB, AI Search, Storage), Container Registry, private endpoints and private DNS zones.
   4. Application Insights, then the Log Analytics workspace with forced deletion so it isn't kept in soft delete (`az monitor log-analytics workspace delete --force`), then the trace content filter DCR (the workspace's default DCR). Purge any soft-deleted key vault if purge protection allows it.
   5. The VNet last. If the delete fails because the agent subnet is still delegated or in use, wait and retry with backoff, and print the vendored template's cleanup guidance. The template README says to purge the account and allow up to about 20 minutes for the capability host to unlink from the subnets.
5. **Remove leftover role assignments.** Role assignments scoped to deleted resources go with them. Remove any that remain at resource group scope with the description `foundry-m365-demo:<environmentName>`. Deleting the collector's managed identity also removes its Graph app role assignments.
6. **Check the result.** Run the tagged-resource list again, report anything left with the reason, and exit non-zero if a tagged resource remains.
7. Delete local `out/` files that contain user IDs.

---

## 15. Continuous integration (`.github/workflows/validate.yml`)

Runs on every pull request. It never deploys.

| Job | Checks |
|---|---|
| bicep | `az bicep build --file infra/main.bicep`; `az bicep lint`; build each module |
| python | `ruff check`, `ruff format --check`, `pytest collector/tests tools/mock-snowflake-mcp/tests` (mapper, paging, batching, publish body merge, SQL guard, MCP round trip) |
| powershell | PSScriptAnalyzer on `scripts/*.ps1` |
| content | Workbook JSON parses; APIM policy XML parses; every `kql/fn_*.kql` has a header comment; no `TODO` without `VERIFY`; gitleaks secret scan |

**Optional `kql-tests.yml`** (`workflow_dispatch`). Signs in with OIDC to a dev workspace and runs each `tests/kql/*.kql` fixture through `LogsQueryClient`. The fixtures use `datatable()` inputs, so they need no real data.

**Deployment from GitHub.** `azd provision` can run from a GitHub-hosted runner with OIDC. Set `AZURE_SUBSCRIPTION_ID`, `AZURE_RESOURCE_GROUP` and `AZURE_LOCATION` as GitHub environment variables, and give the OIDC identity rights on the resource group only. The data-plane steps (scripts 10–40) need a **self-hosted runner inside the VNet**, because the project endpoint is private. Document this; don't build it for the demo.

---

## 16. Milestones with GitHub Copilot prompts

Run each prompt in Copilot Chat **agent mode** with `docs/BUILD-SPEC.md` and `.github/copilot-instructions.md` in the repo. Commit after each milestone once its "done when" check passes.

### M0: Scaffold

```text
Read docs/BUILD-SPEC.md sections 0, 4 and 5 (including 5.1). Create the full folder layout
from section 4 with placeholder files, .gitignore (include env/demo.bicepparam,
env/test-users.json, out/, .azure/), MIT LICENSE, azure.yaml (infra in ./infra, one service
"hosted-agent" pointing at agents/hosted-agent, leave the host type as a VERIFY comment),
infra/main.bicep with targetScope = 'resourceGroup', the environmentName and location
parameters, the resourceToken and tags variables from 5.1 and no resources yet,
infra/main.bicepparam with every parameter from section 5, env/*.example files, and
.github/workflows/validate.yml from section 15. Don't write any resource code yet. Never put
a subscription ID, resource group name or tenant ID in any file.
```

**Done when:** the tree matches Section 4, `main.bicep` is resource-group scoped with no resources, and the `validate` workflow runs green.

### M1: Private Foundry base

```text
Implement BUILD-SPEC section 6.1. Vendor template 19-private-network-agent-tools from
microsoft-foundry/foundry-samples into infra/foundry/ (keep its license header, write
SOURCE.md with the commit SHA). Call it from infra/main.bicep, pass the template parameters
listed in 6.1, and add the outputs listed in 6.1 if missing. Write scripts/00-check-prereqs.ps1 to check tools, sign-in, the resource
provider registrations listed in 6.1, and the deployment-target checks in 5.1.
```

**Done when:** `00-check-prereqs.ps1` passes, `az bicep build` is clean, and after `azd provision` the Foundry account in `AZURE_RESOURCE_GROUP` shows public network access **Disabled**, the project exists, the VNet has `agent-subnet`, `pe-subnet` and `mcp-subnet`, the account has the `gpt-4.1` and `gpt-6.2-sol` deployments (`modelName` plus `additionalModels`, Section 6.6a), and every new resource carries the `azd-env-name` tag.

### M2: Observability and tracing connection

```text
Implement BUILD-SPEC sections 6.2 and 6.3. Reuse the Log Analytics workspace, Application
Insights and private link scope that template 19 creates; don't create a second App
Insights. observability.bicep enforces the settings in 6.2 (DisableLocalAuth, ingestion
mode from appInsightsIngestionPublic, retention) and adds Foundry diagnostic settings.
foundry-appinsights-connection.bicep creates the project connection and the Monitoring
Metrics Publisher role only if the template doesn't already. Mark the metadata keys
flagged VERIFY. Add trace-content-filter.bicep and the postprovision hook
scripts/07-protect-trace-content.ps1 (section 6.6a) so prompt and reply text never
reaches the workspace.
```

**Done when:** a Responses call to a test agent from the jump box produces spans in `AppDependencies` within 15 minutes, with token counts and without `gen_ai.input.messages` or `gen_ai.output.messages`. Use the SDK; the new Foundry portal may not support network-injected accounts. If no spans arrive, run validation item V6.

### M3: Data plumbing, jump box and RBAC

```text
Implement BUILD-SPEC sections 6.4, 6.7 and 6.8 (Bicep parts) and the table schemas in 9.2:
custom-tables.bicep, dcr.bicep (Direct DCR, one stream per table; add a DCE only behind a
parameter), jumpbox.bicep with cloud-init, rbac.bicep. Output DCR immutable ID and
ingestion endpoint. Write scripts/lib/ingest.py with a helper that uploads rows to a stream.
```

**Done when:** all custom tables exist, a sample row uploaded from the laptop appears in its table, and you can sign in to the jump box through Bastion.

### M4: Prompt agent, publishing and access

```text
Implement BUILD-SPEC sections 7.1 and 8: scripts/10-create-prompt-agent.py,
scripts/30-publish-agent.py (GET, merge, PATCH, verify, optional zip, publish, catalog row)
and scripts/40-grant-agent-access.ps1. Put REST and auth helpers in scripts/lib. The merge
logic must be a pure function with unit tests covering: keeps responses, keeps AzureRbac,
replaces any existing BotService* scheme, Shared vs Tenant. Each script checks it can reach
the project endpoint and exits with a clear "run this from inside the VNet" message if not.
```

**Done when:** the unit tests pass, the prompt agent is published at Shared scope, and a test user gets an answer from it in Teams and in Microsoft 365 Copilot (smoke test S2).

### M5: Hosted agent with Fix 2 spans

```text
Implement BUILD-SPEC section 7.2. Start from the official Python Activity echo sample for
azure-ai-agentserver-activity; remove any Azure Bot resource from its infra. Add the model
call and the chargeback.turn span exactly as specified, resolving every VERIFY against
the installed packages (leave a # VERIFY comment where you can't). The hosted agent calls
the hostedAgentModelDeploymentName deployment (gpt-6.2-sol by default). Write
scripts/20-deploy-hosted-agent.ps1 and scripts/25-grant-agent-identity-telemetry.ps1.
```

**Done when:** after publishing the hosted agent, one Teams message produces a `chargeback.turn` span with token counts, the gpt-6.2-sol response model and at least one user attribute populated (smoke test S3).

### M6: Audit collector (C1)

```text
Implement BUILD-SPEC section 6.5: audit-collector.bicep, graph-permissions.bicep (behind
useGraphBicepExtension), scripts/05-grant-graph-permissions.ps1, and collector/
(function_app.py timer, audit_client.py create/poll/list with paging, ingest.py batching,
record mapper keeping RawAuditData). Add pytest tests with sample records, including
missing fields and multi-page results.
```

**Done when:** the tests pass and, after the audit delay, `CopilotAudit_CL` has rows for the test conversations.

### M7: KQL functions

```text
Implement BUILD-SPEC section 10: one kql/fn_*.kql file per function in 10.1 with header
comments, kql-functions.bicep deploying them as saved functions with parameters, and
tests/kql fixtures using datatable() covering: C3+C4 de-duplication, platform ID mapping,
Fix 3 single/multiple/no candidates, and the totals invariant.
```

**Done when:** every function runs in the workspace without errors and the fixture tests pass in the `kql-tests` workflow or a manual run.

### M8: Workbook, reference data and export

```text
Implement BUILD-SPEC sections 9.3, 11 and 6.6: config/model-pricing.json (null prices for
every deployed model, gpt-4.1 and gpt-6.2-sol, with the optional longContext tier;
ptuOutputWeight), scripts/50-load-reference-data.py (refuses null prices),
scripts/51-import-agents-usage-csv.py, workbooks/chargeback.workbook.json with the tabs and
parameters in 11.1, workbook.bicep, and scripts/80-export-chargeback.py.
```

**Done when:** the workbook opens with data on every tab, the export CSV totals match the Showback tab (check R2), and both models appear with non-zero cost.

### M9: Attribution probes and findings report

```text
Implement BUILD-SPEC section 12.4: tests/test-plan.csv (3 testers, 2 agents, 2 hosts,
5-minute slots plus burst slots), scripts/70-probe-attribution.py running T1–T7 plus R1 and
R2 with the Azure Monitor Query SDK, and docs/attribution-findings-template.md. The script
writes out/attribution-findings.md with evidence and the decision rules from 12.4.
```

**Done when:** a full test run produces a findings report with a result for every test.

### M10: Docs, teardown and polish

```text
Write README.md from Appendix B, docs/architecture.md, docs/demo-runbook.md (section 12),
docs/telemetry-walkthrough.md (one KQL query per capture point with expected output), and
scripts/99-teardown.ps1 (section 14: tag-based, -WhatIf and -Force, never deletes the
resource group). Make sure the automated-vs-manual table matches the scripts.
```

**Done when:** someone new to the repo can run the demo end to end from the README alone, and `99-teardown.ps1 -WhatIf` lists only this environment's resources.

### M11: Mock Snowflake MCP tool (optional)

```text
Implement BUILD-SPEC sections 6.9 and 7.3 behind deployMockTools: mock-tools.bicep and
aca-private-dns.bicep (internal Container Apps environment on the template's mcp-subnet,
the mock-snowflake-mcp app with a placeholder image, private DNS for the environment's
default domain), tools/mock-snowflake-mcp/ (Streamable HTTP MCP server with the three tools,
generate_data.py with a fixed seed, SELECT-only SQLite, chargeback.tool.call spans, unit tests),
scripts/15-deploy-mock-tools.ps1 (build on the jump box, push through the private endpoint,
update the app, set MOCK_MCP_IMAGE and MOCK_MCP_URL), the MCP tool wiring in script 10 and
the hosted agent, fn_ToolCalls, the Tool calls workbook tab, checks S4 and R3, tests T8-T9
in scripts/75-probe-tools.py, and the teardown additions. Resolve VERIFY items against the
installed MCP SDK and azure-ai-projects; leave a VERIFY comment where you can't.
```

**Done when:** with `deployMockTools = true`, `initialize` and `tools/list` against the mock succeed from the jump box and fail from the laptop (S4). Both published agents answer a data question in Teams with synthetic results. `chargeback.tool.call` spans carry the user ID for the hosted agent and none for the prompt agent. With `deployMockTools = false`, `azd provision` creates none of it.

**M11 result (December 2026):** S4 passes. Both agents answer data questions through the mock in direct calls (script 60 `--question`). `chargeback.tool.call` spans have `UserSource = header` with the caller's object ID for the hosted agent, and `none` for the prompt agent. Every M11/M12 resource sits behind a module or resource condition on `deployMockTools` or `deployToolGateway` (the APIM subnet and NSG too), so provisioning with both off creates none of it. Teams answers wait for licensed test users (as S2).

### M12: APIM tool gateway (optional)

```text
Implement BUILD-SPEC section 6.10 behind deployToolGateway (requires deployMockTools):
tool-gateway.bicep (APIM in internal VNet mode in its own subnet with the required NSG,
private DNS for the gateway host, the mock-snowflake-mcp API with a non-buffering
pass-through, App Insights logging) and apim/policies/mcp-tool-gateway.xml (tool name from
the JSON-RPC body, agent and user headers, optional token validation, emit-metric and
trace). Point MOCK_MCP_URL at APIM when the gateway is on, extend fn_ToolCalls to join the
APIM logs, and add APIM with purge to the teardown. Leave a VERIFY comment for every APIM
setting you can't confirm on Microsoft Learn.
```

**Done when:** tool calls from both agents go through APIM (V9). APIM logs show the tool name and agent for every call, plus the user for hosted-agent calls. The Tool calls tab shows matching APIM and mock counts (R3).

**M12 result (December 2026):** V9 passes: in the final run, 21 of 21 tool calls from both agents went through APIM with HTTP 200. APIM's trace records (in `ApiManagementGatewayLogs.TraceRecords` and `AppTraces`) and its `chargeback.tool.calls` metric carry the tool and agent for every call, and the user for the hosted agent's calls. Every mock span joins its APIM request on the request ID (`CorrelationId`), and the Tool calls tab's gateway tile shows `Reconciled = true` (R3). Fixed along the way:
- empty trace metadata failed requests (Section 17);
- the `azuremonitor` logger was missing (Section 6.10);
- the mock's exporter needed `sampling_ratio=1.0`: azure-monitor-opentelemetry 1.8 defaults to a rate-limited sampler (5 traces per second), which dropped 2 of 10 tool-call spans.

Deviation: APIM sits in the jump box VNet, not the template's VNet (Section 6.10).

---

## 17. Validation items (V1–V10)

Confirm these during M1–M6 (V8–V10 during M11–M12) and record the results in the findings report.

| # | What to validate | Why it matters | If it fails |
|---|---|---|---|
| V1 | The REST publish flow (`enable_m365_public_endpoint`, `/microsoft365/publish`) works in the chosen region for **both** agent types | Method 2 is the baseline for private projects | Record the error and region; try another supported region; raise it with the Foundry product group |
| V2 | Creating a Graph audit log query works with the application permission and returns Foundry agent records | C1 is the only user-level source for prompt agents unless Fix 1 holds | Use the Office 365 Management Activity API (`Audit.General`) or the customer's existing audit stream |
| V3 | Which C3 span level carries authoritative token counts, and the exact attribute names in `AppDependencies.Properties` | Prevents double counting in `fn_ModelUsage` | Adjust `TokenSpanOps` and the attribute names |
| V4 | Hosted-agent spans export with the agent identity (local auth disabled) using the injected connection string | C4 depends on it | Check the agent identity's role assignment (script 25); review container logs for `Forbidden` |
| V5 | A `Direct` DCR exposes a logs ingestion endpoint for custom tables in the region | The collector and reference loads depend on it. Template 19 may also disable public ingestion on the workspace, which would block uploads from the collector and the laptop (**VERIFY**) | Add a data collection endpoint (parameter in `dcr.bicep`). If public ingestion is blocked, run loads from the jump box and VNet-integrate the collector, or allow Entra-only public ingestion on the workspace and document it |
| V6 | Foundry server-side traces (C3) arrive while Application Insights ingestion is private through the private link scope (template 19 default, `appInsightsIngestionPublic = false`) | Hosted-agent code spans are designed to export through the private link scope. Server-side traces come from the Foundry platform, which may not send through it (**VERIFY**) | Set `appInsightsIngestionPublic = true` (public ingestion, still Entra-only because local auth is disabled), confirm traces arrive, and document it as an accepted exception |
| V7 | `azd provision` deploys into the existing resource group with the installed azd version | Resource-group scoped deployment is a beta azd feature | Deploy the same template with `az deployment group create --resource-group <rg> --template-file infra/main.bicep --parameters infra/main.bicepparam`, then copy the outputs into the azd environment with `azd env set` so the scripts still work |
| V8 | Published agents of both types, invoked from Teams and Copilot, can call an MCP server on an internal Container Apps environment through the data proxy (M11) | The whole tool path depends on it. The template 19 testing guide validated it with SDK calls, not Microsoft 365 channels | Test from the SDK first, then Teams. Check the private DNS wildcard record, the delegation on `mcp-subnet`, and retries for the known data proxy issue |
| V9 | The data proxy can reach APIM in internal VNet mode (M12) | The testing guide confirms internal Container Apps works, and shows that services reached through a private endpoint on a public host name (Function Apps) fail. It doesn't cover APIM internal mode | Turn the gateway off and use the mock's own spans for C6; record the result for the customer |
| V10 | MCP tool headers set in the agent definition (prompt agent) and per request (hosted agent) reach the MCP server | Test T9 depends on them | Drop the prompt agent's static header. For the hosted agent, use the Section 7.3 fallback (call the mock from code) |

**V8–V10 results (December 2026, control traffic from script 60 on the jump box):**
- **V8, partly confirmed.** Both agent types call the private mock through the data proxy when invoked directly (Responses API for the prompt agent, the Activity endpoint for the hosted agent). No transient data proxy errors were seen in about 30 calls. Teams and Copilot invocations wait for licensed test users.
- **V9, confirmed.** The data proxy reaches APIM in internal mode, in the jump box VNet in another region (eastus2) through VNet peering and the private DNS zone. All 21 tool calls in the final run went Foundry → APIM (200) → mock.
- **V10, confirmed.** The prompt agent's static `x-chargeback-agent` header and the hosted agent's per-request `x-chargeback-user-oid` and `x-chargeback-conversation-id` headers reach the mock and APIM.
- **Found in M12:** an APIM `trace` policy fails the whole request (HTTP 500, `ExpressionValueValidationFailure`) when a metadata value is empty. The prompt agent sends no user header, so the policy writes `none` instead.

---

## 18. What's automated vs manual

| Step | Automated | Manual | Notes |
|---|---|---|---|
| Choose the deployment target | | Yes | Existing resource group plus three azd environment values (Section 5.1) |
| Provision network, Foundry, both models, observability, collector, workbook | Yes (`azd provision`) | | From any machine |
| Keep prompt and reply text out of the trace tables | Yes (script 07, postprovision hook) | | Content filter DCR plus protected `AppGenAIContent` (Section 13) |
| Graph application permissions for the collector | Yes (Bicep extension or script 05) | Admin consent role required | One time per tenant |
| Deploy the collector code | Yes (`azd deploy collector`) | | |
| Create prompt agent; deploy hosted agent | Yes (scripts 10, 20) | | Jump box |
| Mock tool image build and deploy (M11) | Yes (script 15) | | Jump box; optional |
| APIM tool gateway (M12) | Yes (`azd provision`) | | Optional; slow to provision |
| Agent identity telemetry role | Yes (script 25) | | Jump box |
| Publish (Shared) | Yes (script 30) | | Jump box |
| Approve Tenant-scope publish | | Yes | Microsoft 365 admin center |
| Grant users Foundry Agent Consumer | Yes (script 40) | | Shared scope only |
| Test conversations | | Yes | Testers follow `tests/test-plan.csv` |
| Control traffic | Yes (script 60) | | Jump box; optional |
| Audit collection (C1) | Yes (Function, hourly) | | |
| Agents usage report (C2) | Import (script 51) | Export the CSV | Optional |
| Model prices and cost centers | Load (script 50) | FinOps enters prices; operator lists cost centers | No defaults |
| Attribution tests and findings | Yes (script 70) | Review and sign-off | |
| Chargeback export | Yes (script 80) | | Checks R2 |
| Reconcile with Cost Management actuals | | Yes | Monthly |
| Teardown | Yes (script 99) | Remove the M365 app | Deletes only this environment's resources (plus the alert rule and Event Grid topics Azure created for them); the resource group stays |

---

## Appendix A. `.github/copilot-instructions.md`

```markdown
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
```

## Appendix B. README outline

1. Title, a short "why" paragraph, a one-paragraph summary and the architecture image, with the caption from Section 2 (target architecture; what this demo builds and what it doesn't)
2. Why this repo exists: the private-network problem, the connectivity method families, why Method 2 is preferred, the chargeback gap it leaves, and what the demo answers. Link to `docs/why-method-2.md` for the full comparison
3. What the demo proves and what it doesn't (Section 1)
4. Prerequisites: roles, tools, licenses, test users (Section 12.1)
5. Quick start: set the deployment target (Section 5.1), `azd provision`, the jump box, scripts 10–40
6. What's automated vs manual (Section 18)
7. Capture points C1–C6, plus the optional tool path (M11 mock Snowflake MCP, M12 APIM tool gateway) and how it differs from the customer's real Snowflake path
8. How attribution works: Fix 1, Fix 2 and Fix 3, and what each confidence label means
9. Running the tests and reading the findings report
10. Workbook tour with screenshots
11. Cost and teardown: what gets deleted and what stays, including the resource group
12. Known limitations and open VERIFY items
13. Related repos ([aionic/APIM-Demo](https://github.com/aionic/APIM-Demo), [jamesbas/convbipoc](https://github.com/jamesbas/convbipoc)) and when to choose Method 6B (private APIM) instead
14. License

## Appendix C. Sources

**Microsoft Learn**
- [Publish agents to Microsoft Copilot and Microsoft Teams](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/publish-copilot?tabs=portal)
- [Publish agents to Microsoft 365 and Teams by using the REST API](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/publish-copilot-virtual-network)
- [Configure agent endpoint authorization](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/configure-agent-endpoint-authorization)
- [Set up tracing for agents](https://learn.microsoft.com/en-us/azure/foundry/observability/how-to/trace-agent-setup)
- [Trace ingestion with Microsoft Entra authentication](https://learn.microsoft.com/en-us/azure/foundry/observability/how-to/trace-ingestion-entra-authentication)
- [Configure hosted agent telemetry](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/configure-hosted-agent-telemetry)
- [Hosted agent runtime contract](https://learn.microsoft.com/en-us/azure/foundry/agents/concepts/hosted-agent-contract)
- [Native Activity adapter](https://learn.microsoft.com/en-us/azure/foundry/agents/concepts/native-activity-adapter)
- [Add a protocol adapter to your hosted agent](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/add-protocol-adapter)
- [Audit logs for Copilot and AI applications](https://learn.microsoft.com/en-us/purview/audit-copilot)
- [Connect agents to Model Context Protocol servers](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/tools/model-context-protocol)
- [auditLogQuery resource type](https://learn.microsoft.com/en-us/graph/api/resources/security-auditlogquery?view=graph-rest-1.0) and [Create auditLogQuery (beta)](https://learn.microsoft.com/en-us/graph/api/security-auditcoreroot-post-auditlogqueries?view=graph-rest-beta)
- [Resource group scoped deployments (Azure Developer CLI)](https://learn.microsoft.com/en-us/azure/developer/azure-developer-cli/resource-group-scoped-deployments)
- Also referenced by title: *Deploy a hosted agent with a private Azure Container Registry*; *Bring your own model to Foundry Agent Service*; *Configure Azure AI Gateway in your Foundry resources*; *Logs Ingestion API in Azure Monitor*; *Office 365 Management Activity API reference*; *Microsoft Graph Bicep extension*; *Azure Functions Flex Consumption plan*

**GitHub**
- [foundry-samples: 19-private-network-agent-tools](https://github.com/microsoft-foundry/foundry-samples/tree/main/infrastructure/infrastructure-setup-bicep/19-private-network-agent-tools) and its [testing guide](https://github.com/microsoft-foundry/foundry-samples/blob/main/infrastructure/infrastructure-setup-bicep/19-private-network-agent-tools/tests/TESTING-GUIDE.md)
- [Snowflake-managed MCP server](https://docs.snowflake.com/en/user-guide/snowflake-cortex/cortex-agents-mcp) (Snowflake documentation; the shape the mock imitates)
- [microsoft/azure-skills: Foundry trace KQL templates](https://github.com/microsoft/azure-skills/blob/main/skills/microsoft-foundry/foundry-agent/trace/references/kql-templates.md)
- [microsoft-foundry/build-2026-demos: Foundry Agent Service VNet FAQ](https://github.com/microsoft-foundry/build-2026-demos/blob/main/building-agents-with-foundry-agent-service/vnet-faq.md)
- [Azure/azure-dev issue #2916: azd down and pre-existing resource groups](https://github.com/Azure/azure-dev/issues/2916)
- [aionic/APIM-Demo](https://github.com/aionic/APIM-Demo) and [jamesbas/convbipoc](https://github.com/jamesbas/convbipoc) (style references)

**Companion document**
- *Publishing Microsoft Foundry agents to Microsoft 365 Copilot and Teams: options for a private Foundry deployment*: "Method 2" and "Method 2: Observability and chargeback without APIM". Public summary: [why-method-2.md](why-method-2.md)
