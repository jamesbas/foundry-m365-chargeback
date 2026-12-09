![Method 2: publish privately, see every token, charge back per user](docs/images/banner.jpg)

# Foundry agents published to Microsoft 365 Copilot and Teams (Method 2): observability and chargeback without APIM

**The short version:** if your Microsoft Foundry project sits behind a private network, you
can't publish its agents to Microsoft 365 Copilot and Teams the normal way. Of the roughly ten
ways to connect them, Microsoft's REST API publishing path ("Method 2") is the preferred native
one. It removes every hop where you'd put API Management, though, so it's no longer obvious how
to see **which user** consumed **which agent and model tokens**, or how to charge them for it.
This repo deploys Method 2 end to end and shows how to get that user-level showback and
chargeback anyway, with evidence for how far each technique can be trusted.

**What it deploys.** A private Microsoft Foundry project (public network access disabled) publishes a prompt agent and
a hosted agent to Microsoft 365 Copilot and Teams through the REST API ("Method 2"). The demo
then captures user-level agent and LLM usage in one Log Analytics workspace and turns it into
showback (tokens and cost by agent and model) and chargeback (by user and cost center, every
row labeled with how it was attributed and how confident that is), with no APIM in front of the
agent. Two models are deployed: gpt-4.1 for the prompt agent and gpt-6.2-sol for the hosted agent.

![Method 2: observability and chargeback](docs/images/method-02b-observability-chargeback.png)

*Target architecture for a customer, shown as Contoso. This demo builds everything shown except the customer's existing APIM,
Snowflake Cortex MCP over AWS PrivateLink and the phase-2 AI gateway. M11 and M12 add an optional
mock of the Snowflake tool path.*

The full design is in [docs/BUILD-SPEC.md](docs/BUILD-SPEC.md); the deployed architecture is in
[docs/architecture.md](docs/architecture.md).

## Why this repo exists

**The problem.** Many organizations run Foundry Agent Service in the Standard setup with private
networking: a private endpoint, and public network access (PNA) disabled. Microsoft 365, however,
"requires the agent endpoints it invokes to be routable over the public internet", the channel
adapters can't use your private endpoint, and the Foundry portal doesn't support publishing
from a project with PNA disabled. So there's a design choice to make.

**The options.** There are about ten ways to get a private Foundry agent in front of users,
in five families:

| Family | Methods | Idea |
|---|---|---|
| Foundry-native publishing | 1, **2**, 3 | Foundry builds the Teams and Copilot app and owns the bot registration: publish from the portal (1, not possible with PNA disabled), through the REST API (2), or download the package and distribute it yourself (3) |
| Ingress you own | 4 | Channel traffic enters through your firewall and APIM, which validates the Bot Framework token and forwards over Private Link |
| Copilot Studio as the front door | 5, 6, 6B, 7 | A Copilot Studio agent calls the Foundry agent over public APIM (5), over Power Platform VNet support (6), keeping a private APIM for chargeback (6B), or over A2A (7) |
| Pro-code or Copilot-native | 8, 9 | A custom engine agent on the Microsoft 365 Agents SDK (8), or a declarative agent whose plugin calls Foundry (9) |
| Agent 365 | 10 | A hosted agent published as an autopilot with its own identity |

**Why Method 2.** It's Microsoft's documented, GA path for exactly this setup. One flag,
`enable_m365_public_endpoint`, opens a Foundry-managed route for the Activity Protocol only. That
route is source-IP filtered, fails closed and validates the signed channel token, and the
Responses, A2A and MCP APIs stay private. You add no public IP, DNS, firewall rule or reverse
proxy, there's no Copilot Studio layer or second orchestrator, and Foundry enforces the user's
identity through the Bot Service authorization scheme.

**The catch.** With Method 2 there's nowhere to put APIM in front of the agent, and even a
gateway there wouldn't see token counts (the reply goes back to Teams as a separate call). The
user's identity reaches Foundry, but Microsoft doesn't document saving it with traces. Without
proof of per-user attribution, organizations that charge back AI usage tend to keep APIM-based
patterns (Method 6B) instead. That's only strictly necessary for some requirements, though.

### Tracking usage per user vs enforcing limits per user: when you need APIM (Method 6B)

Per-user **enforcement** needs a gateway in front of the agent. Per-user **tracking** doesn't.

| What you need | Method 2 (no APIM) | Method 6B (private APIM) |
|---|---|---|
| Usage and cost by agent and model (showback) | Yes, from Foundry traces (C3) | Yes |
| Usage and cost by project | Yes: traces are per project, and an AI gateway on the agent's model calls (C5, a later phase) can add per-project limits | Yes |
| Per-user tracking, **hosted agents** | Yes (Fix 2): the agent's code stamps the user's ID next to the token counts. Proven in this demo with direct calls; confirm on Teams and Copilot traffic with tests T4 and T5 | Yes |
| Per-user tracking, **prompt agents** (no code) | Approximate only (Fix 3, a time-window join scored by test T7), unless the platform records the user with traces (Fix 1, test T2) | Yes, built in |
| Per-user token **quotas or throttling** | **No.** There's nowhere to put a gateway in front of the agent | **Yes**, `llm-token-limit` keyed on the user's ID |
| User identity checked by a gateway against a signed token | No; with Fix 2, the agent's own code records it | Yes |

**Choose Method 6B** when an agent needs per-user quotas or throttling (a hard requirement only a
gateway can meet). Also choose it when an agent needs exact per-user chargeback but has to stay a
prompt agent and Fix 1 isn't confirmed, or when policy requires a gateway to verify the user's
identity. **Stay on Method 2** when showback is enough, or when the agents that need exact
attribution can run as hosted agents (Fix 2), or when approximate attribution for prompt agents
(Fix 3) is acceptable. Method 6B has its own costs: a Copilot Studio front door, two orchestrators,
Copilot Credits, and a per-user OAuth connector that needs a pilot.

### Method 2 removes one gateway position, not the AI gateway

APIM can sit in three places. Method 2 gives up only the first one:

| Position | What it governs | With Method 2? |
|---|---|---|
| **In front of the agent** (front door) | Calls from users or channels to the agent: per-user quotas and throttling, a gateway-verified user identity, one policy point and edge logging for every agent invocation | **No.** Microsoft 365 channel traffic arrives on a Foundry-managed route, so there's no hop for a gateway. Methods 4 and 6B keep this position. |
| **Behind the agent, on its model calls** (AI gateway, C5) | Every model call the agent makes: token metrics and per-project or per-agent limits, load balancing and failover across deployments, PTU spillover, semantic caching, content safety | **Yes.** Foundry agents can call models through APIM or Azure AI Gateway. This demo leaves it out of scope (`enableModelGateway = false`), but Method 2 doesn't rule it out. |
| **Behind the agent, on its tool calls** (C6) | Calls from the agent to MCP servers and APIs | **Yes.** The demo's optional M12 puts APIM in front of a mock MCP tool. |

A front door wouldn't see everything anyway. It sees one request per agent call, not the model
and tool calls inside the run, and with Microsoft 365 traffic it doesn't see the reply, which goes
back to Teams as a separate call. That detail comes from Foundry's own tracing (C3). A model-call
gateway, for its part, never sees the user (the user's on-behalf-of token goes to tools, not to
the model gateway). Some Foundry features (Foundry IQ, agent memory, guardrails) also don't
support connected models, and the gateway must be reachable from Foundry's managed inference
plane, which is why it's usually a later phase.

**For a large organization:** an AI gateway is still the right call for central model governance,
and it combines with either method:
- **Method 2 + AI gateway on model calls + APIM on tools:** central model and tool governance,
  plus per-user *tracking* through Fix 2 or Fix 3 (this demo), but no per-user *enforcement*.
- **Method 6B (APIM front door), optionally plus the same AI gateway:** adds per-user enforcement
  and a gateway-verified identity, at the cost of a Copilot Studio front door.

To add the model-call gateway, see
[Bring your own model to Foundry Agent Service](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/ai-gateway)
and [Configure Azure AI Gateway in your Foundry resources](https://learn.microsoft.com/en-us/azure/foundry/configuration/enable-ai-api-management-gateway-portal).

### Resilience and multi-region

Without a gateway in front of the agent, Method 2 can't route one entry point to agents in
several regions. But Foundry doesn't offer active-active agents in **any** method:
- "Foundry itself doesn't provide automatic failover or disaster recovery"
  ([High availability and resiliency](https://learn.microsoft.com/en-us/azure/foundry/how-to/high-availability-resiliency)).
- Agent Service "doesn't have any supported method for active-active, multi-region replication"
  ([Agent Service disaster recovery](https://learn.microsoft.com/en-us/azure/foundry/how-to/agent-service-disaster-recovery)).
- Recovery is a **warm standby**: recreate the project in a second region from infrastructure as
  code and redeploy the agents, which get new IDs and no prior conversations
  ([Platform outage recovery](https://learn.microsoft.com/en-us/azure/foundry/how-to/agent-service-platform-disaster-recovery)).

A gateway in front of the agent, which Learn recommends for clients you control, makes that
switch invisible to clients. It doesn't make the agents active-active.

| Need | Method 2 | A front door you own (Methods 4, 8, or 6B with a multi-region APIM) |
|---|---|---|
| Model capacity and model-level failover | Yes: Global deployments route each request to available datacenters (this demo uses Global Standard), and an AI gateway on the model calls (C5) adds cross-region load balancing and failover | Same |
| One entry point routed to agents in several regions | No: the published app is bound to one agent's endpoint | The gateway can route; each conversation still stays in one region |
| Regional disaster recovery | Warm standby, then redeploy **and republish** the agents | Warm standby, then update the gateway's routing; users keep the same app |
| Failover invisible to users | No | Mostly (conversation history is lost in every method) |

Method 2 fits when regional disaster recovery with an RTO of tens of minutes to hours, and lost
conversation history, are acceptable. This repo's Bicep and scripts 10, 20 and 30 can rebuild the
project, agents and publishing in a second region. If you need one entry point across regions,
or a failover users never see, use a front door you own. Whether an existing published app can be
re-pointed to a standby agent isn't documented; ask the Foundry product group. Details are in
[docs/why-method-2.md](docs/why-method-2.md#6-resilience-and-multi-region).

**What this repo answers.** Can Method 2 still deliver showback and per-user chargeback? The demo
captures every available signal (Purview audit, Foundry traces, hosted-agent spans with the
user's ID, and optional tool-call telemetry), attributes each model call through three
techniques (Fix 1, Fix 2, Fix 3), labels every row with its confidence, and runs scripted tests
that say which technique your tenant can rely on: Method 2, Method 2 with a hosted agent, or
Method 6B.

The full comparison of all ten methods, the security controls Foundry manages, and a decision
guide are in [docs/why-method-2.md](docs/why-method-2.md).

## What the demo proves and what it doesn't

| Proves | How |
|---|---|
| Foundry runs privately (Standard setup, BYO VNet, PNA disabled) | `publicNetworkAccess = Disabled`; only the Activity route is public, source-IP filtered and token validated |
| Two agent types | A prompt agent (no code) and a hosted agent (Python, native Activity protocol) |
| Method 2 publishing | Both agents published at Shared scope with `enable_m365_public_endpoint` and `BotServiceRbac` |
| Telemetry in one workspace | C1 Purview audit, C3 Foundry server-side traces, C4 hosted-agent spans with the user's ID; C2 Agents usage report optional |
| Showback and chargeback | A workbook and a monthly CSV export, reconciled against each other (check R2) |
| An answer to the pilot exit criterion | Scripted tests decide whether Fix 1, Fix 2 or Fix 3 gives per-user attribution, and write a findings report |

It doesn't do: per-user token quotas or throttling (they need a gateway in front of the agent, so
use Method 6B; per-user *tracking* doesn't, see
[Tracking vs enforcing](#tracking-usage-per-user-vs-enforcing-limits-per-user-when-you-need-apim-method-6b)), any gateway in front of the
agent (Method 4), the phase-2 model gateway (C5: out of scope here, but compatible with Method 2,
see [three gateway positions](#method-2-removes-one-gateway-position-not-the-ai-gateway)), a real Snowflake account
(M11/M12 use a mock), or production hardening (multi-region, customer-managed keys, private
Log Analytics query access).

## Prerequisites

- **Roles:** Owner on an existing resource group (or Contributor + User Access Administrator).
  One time, a Privileged Role Administrator or Global Administrator grants the audit collector
  `AuditLogsQuery.Read.All` (script 05). A Microsoft 365 admin only for Tenant-scope publishing.
- **Tools:** Azure CLI, Azure Developer CLI 1.37 or later, PowerShell 7, Python 3.11, Bicep.
- **Licenses and test users:** three test users with Teams and Microsoft 365 Copilot (or Copilot
  Chat with agents allowed by tenant policy), in the same Entra tenant as the subscription, in
  one Entra group. Purview audit on (the default in most tenants).
- **Quota:** GlobalStandard capacity for gpt-4.1 and gpt-6.2-sol in the region
  (`az cognitiveservices usage list -l <region>`).

## Quick start

Full steps, checks and troubleshooting: [docs/demo-runbook.md](docs/demo-runbook.md).
Presenting it? [docs/how-to-demo.md](docs/how-to-demo.md) has the talk track: a 5-minute
version, a 20–30 minute main track and optional deep dives.

```powershell
# Laptop: target an existing resource group and provision
az login; azd auth login
azd env new <env-name>
azd env set AZURE_SUBSCRIPTION_ID <subscription GUID>
azd env set AZURE_RESOURCE_GROUP <existing resource group>
azd env set AZURE_LOCATION eastus
azd env set JUMPBOX_SSH_PUBLIC_KEY (Get-Content ~/.ssh/fmpc-jumpbox.pub -Raw)
./scripts/00-check-prereqs.ps1        # ends with "Ready for azd provision"
azd provision                         # also runs scripts/07-protect-trace-content.ps1
./scripts/05-grant-graph-permissions.ps1   # Entra admin, if the Bicep extension wasn't used
azd deploy collector
```

```bash
# Jump box (Bastion), inside the VNet: clone, sign in, `azd env new` with the same three values, `azd env refresh`
python scripts/10-create-prompt-agent.py
pwsh ./scripts/20-deploy-hosted-agent.ps1
pwsh ./scripts/25-grant-agent-identity-telemetry.ps1
python scripts/30-publish-agent.py --agent demo-prompt-agent --scope Shared --display-name "Demo data assistant" --cost-center <cc> --owner "<owner>"
python scripts/30-publish-agent.py --agent demo-hosted-agent --scope Shared --display-name "Demo hosted assistant" --cost-center <cc> --owner "<owner>"
pwsh ./scripts/40-grant-agent-access.ps1
```

```powershell
# Laptop: prices and cost centers, then after the test conversations
python scripts/50-load-reference-data.py
python scripts/70-probe-attribution.py --since <UTC start of the test conversations>
python scripts/80-export-chargeback.py --month <yyyy-MM>
```

Where commands run: **anywhere** for `azd provision`, Bicep, Log Analytics queries and scripts
00, 05, 07, 50, 51, 70, 80 and 99. **Inside the network** (jump box, VPN or ExpressRoute) for
everything that calls the Foundry project endpoint: scripts 10, 15, 20, 25, 30, 40 and 60.

## Build it with GitHub Copilot

Instead of running the quick start by hand, you can let GitHub Copilot run it for you. The repo
includes an agent skill, [.github/skills/build-demo](.github/skills/build-demo/SKILL.md). It
runs the existing scripts and Bicep in the runbook's order, one step at a time; it doesn't write
new infrastructure. It works in VS Code chat (agent mode) and in GitHub Copilot CLI.

1. Meet the [prerequisites](#prerequisites): the roles, licenses, quota and tools are the same
   either way.
2. Open the cloned repo in VS Code or start `copilot` in its folder, and sign in with `az login`
   and `azd auth login`.
3. In chat, type `/build-demo`. Add `status` to see where you are, or a runbook step number to
   run one step.

What Copilot does and doesn't do:

- It confirms the target with you, posts a plan, and stops after each step to show what changed.
- It runs read-only checks (prerequisites, KQL smoke tests, attribution probes, the export) on its
  own, but **asks for your go-ahead before every change** to Azure, Entra, Foundry or Microsoft
  365: `azd provision`, the collector, creating and publishing the agents, granting access,
  loading reference data, control calls and teardown.
- It hands back to you for what only a person can do: sign-ins, the Entra admin's Graph
  permission grant, connecting to the jump box, publisher details, the test conversations, model
  prices and cost centers, and any Microsoft 365 admin approval. It never asks for secrets,
  tokens or your SSH private key in chat.
- **Steps inside the VNet:** Copilot on your laptop can't reach the private Foundry endpoint.
  When a script says "Run this from inside the VNet", Copilot gives you the commands to run on
  the jump box, or you can install Copilot CLI on the jump box and run `/build-demo` there.

## What's automated vs manual

| Step | Automated | Manual | Notes |
|---|---|---|---|
| Choose the deployment target | | Yes | Existing resource group plus three azd environment values |
| Provision network, Foundry, both models, observability, collector, workbook | Yes (`azd provision`) | | From any machine |
| Keep prompt and reply text out of the trace tables | Yes (script 07, postprovision hook) | | Content filter DCR plus protected `AppGenAIContent` |
| Graph application permissions for the collector | Yes (Bicep extension or script 05) | Admin role required | One time per tenant |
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
| Teardown | Yes (script 99) | Remove the M365 app | Deletes only this environment's resources; the resource group stays |

## Capture points

| # | Source | Table | Carries the user? |
|---|---|---|---|
| C1 | Purview audit, Copilot interaction records, collected by a Function through the Graph audit log query API | `CopilotAudit_CL` | Yes: UPN, and the object ID when the record has a GUID |
| C2 | Microsoft 365 admin center Agents usage report (manual CSV, optional) | `AgentsUsageReport_CL` | UPN per agent, no tokens |
| C3 | Foundry server-side tracing through the project's Application Insights connection | `AppDependencies`, `AppRequests` | No documented user field (test T2) |
| C4 | The hosted agent's own `chargeback.turn` span | `AppDependencies` | Yes: `aadObjectId` and `x-agent-user-id` |
| C6 | Optional tool path: the mock Snowflake MCP server's spans (M11) and the APIM tool gateway's request telemetry, trace records, `chargeback.tool.calls` metric and gateway logs (M12) | `AppDependencies`, `AppRequests`, `AppTraces`, `AppMetrics`, `ApiManagementGatewayLogs` | A header hint (hosted agent) or the calling identity |

The optional tool path stands in for the customer's real one (Snowflake Cortex MCP over AWS PrivateLink
behind the customer's APIM). The mock serves synthetic data only, runs on an internal Container Apps
environment in the template's `mcp-subnet`, and is off by default. With M12, an internal-mode
APIM in the jump box VNet sits in front of it: the policy reads the tool name from the JSON-RPC
body and the `x-chargeback-*` headers, and stamps a request ID that the mock records, so each mock span
joins its APIM request in `fn_ToolCalls`. In the demo, the hosted agent's tool calls carry the
user (`UserSource = header`); the prompt agent's can't, because its MCP headers are static
(`UserSource = none`). In a real customer setup, per-user tool attribution needs per-user auth to
Snowflake (OAuth identity passthrough) or a hosted agent that stamps the user.

Query examples with real output: [docs/telemetry-walkthrough.md](docs/telemetry-walkthrough.md).

## How attribution works

Every model call is counted once (`fn_ModelUsage`), priced (`fn_PricedUsage`), then attributed
by the first path that applies:

| Path | When | AttributionMethod | Confidence |
|---|---|---|---|
| Fix 2 | Hosted agent: the C4 span carries the Activity's `from.aadObjectId` | `Fix2-aadObjectId` | high |
| Fix 2 | Only the platform's `x-agent-user-id`, already seen paired with an object ID | `Fix2-platformId-mapped` | high |
| Fix 2 | Only an unmapped `x-agent-user-id` | `Fix2-platformId-opaque` | medium |
| Fix 1 | A C3 span carries the user (only if test T2 passes) | `Fix1-trace` | high |
| Fix 3 | Prompt agent: exactly one C1 audit user of the same agent within `windowSec` (after `skewSec`) | `Fix3-window` | medium |
| Fix 3 | Several candidate users: split evenly | `Fix3-window-split` | low |
| None | No user found: charged to the agent owner's cost center | `Unattributed` | none |

**Confidence labels:** *high* means the user ID came with the call itself; *medium* means a
single time-window match or an ID that can't be resolved to a person; *low* means the cost was
split between candidates; *none* means nobody could be identified. Cost centers come from
`UserDirectory_CL` (object ID or UPN), else the agent owner's cost center in the catalog.

## Running the tests and reading the findings report

`tests/test-plan.csv` is the ground truth: 3 testers × 2 agents × 2 hosts in 5-minute slots, plus
burst slots where all three testers use the same agent within a minute. After the conversations
and the audit delay, `scripts/70-probe-attribution.py --since <start>` runs tests T1–T7 and checks
R1 (no double counting) and R2 (chargeback equals showback), and writes
`out/attribution-findings.md` (git-ignored). Each test shows **PASS**, **FAIL** or
**INCONCLUSIVE** (no data for it yet) with its evidence and query, and the report ends with the
decision from BUILD-SPEC 12.4:

- T2 passes: use Fix 1 for all agents.
- T2 fails, T4 or T5 passes: Fix 2 for hosted agents; for prompt agents, Fix 3 if T7 meets the
  FinOps accuracy threshold (default 95%), otherwise wrap them as hosted agents.
- Nothing passes: Method 6B for the agents that need exact per-user chargeback.

Whatever the result, agents that need per-user token quotas or throttling need Method 6B: the
tests decide per-user tracking, and only a gateway in front of the agent can enforce limits.

## Workbook tour

**Monitor > Workbooks > Foundry M365 chargeback (\<env\>)**, in the demo resource group.
Parameters at the top: time range, Fix 3 `windowSec` and `skewSec`, agent, cost center and
minimum confidence.

| Tab | Shows |
|---|---|
| Overview | KPI tiles (total tokens, estimated cost, active users from C1, agents, attribution coverage) and a tokens trend |
| Showback | Tokens and cost by agent and model, with no user attribution |
| Chargeback | Cost by cost center, user, agent and model with AttributionMethod and Confidence; PTU allocation (`AllocatedPtuCost`); Export to Excel |
| Attribution quality | Coverage by method and confidence, Fix 3 ambiguity, audit-to-span skew |
| Audit activity | C1 records and the C2 report |
| Tool calls | C6 calls and their user source (M11/M12) |
| Trace explorer | Spans for one conversation; open the OperationId in Transaction search |

Screenshots: capture them after the first full test run and add them to `docs/images/` (the
demo environment had no Teams or Copilot traffic yet when this README was written).

## Cost and teardown

Cost drivers (use the pricing calculator for your region): Standard-setup dependencies (Cosmos
DB, AI Search, Storage), model tokens, Bastion and the jump box VM, Log Analytics ingestion,
the Function App and the Premium container registry; with M11 a Container App, with M12 API
Management. Stop the jump box VM between demos.

```powershell
./scripts/99-teardown.ps1 -WhatIf   # lists what would be deleted and what stays
./scripts/99-teardown.ps1           # type the environment name to confirm; -Force for CI
```

Teardown deletes only resources tagged `azd-env-name = <environment>` plus the resources Azure
created for them (the Application Insights smart detector rule and Event Grid system topics),
in dependency order. It purges the Foundry account (and APIM with M12), force-deletes the
workspace, retries the VNet while the agent subnet is released, removes leftover role
assignments and local `out/` files, and exits 1 if anything tagged remains. **It never deletes
the resource group** and never runs `azd down`. Remove the published agents from Microsoft 365
first (script 40 `-Remove`; Tenant scope in the admin center): Foundry has no documented
unpublish API.

## Known limitations and open VERIFY items

- **Fix 1 (test T2):** no Foundry server-side span carried the caller in direct calls. A
  definitive answer needs Teams and Copilot traffic from licensed users.
- **Audit (T1, T3, T6, T7):** which catalog key audit records match, audit latency, a
  conversation-level join key and Fix 3 accuracy all need real audit records.
- **gpt-6.2-sol usage:** the Responses API returns usage 0 for this model; chargeback uses the
  C3 span's counts instead. Raise it with the Foundry product group.
- **gpt-6.2-sol long-context threshold:** not in the retail prices API; until FinOps sets it,
  every call is priced at the short-context rates. Cache-write meters aren't modeled.
- **Tool path (M11/M12):** Foundry's data proxy reached the private mock and the internal-mode
  APIM (V8 for direct calls, V9, V10) with default certificates, so no private CA Key Vault is
  needed. Still open: Teams and Copilot tool calls (licensed users), and `entra` mode (a
  Microsoft Entra project connection to a private MCP server). APIM also has a native MCP log
  table (`ApiManagementGatewayMCPLog`) for APIs created as MCP servers; this demo uses an HTTP
  pass-through API, as the customer does today. `toolCallUnitCost` (BUILD-SPEC 11.5) isn't built yet.
- **No unpublish API:** removing an agent from Microsoft 365 is manual.
- **C4 sampling under load:** the hosted-agent runtime sets up the span exporter. If it uses
  azure-monitor-opentelemetry's default, which is rate-limited to 5 traces per second (that
  default dropped mock tool spans in M12), busy periods could lose `chargeback.turn` spans.
  At demo volume, C4 turns matched the calls. Under load, compare C4 turns with C3 calls for the
  hosted agent; if they diverge, set `OTEL_TRACES_SAMPLER=microsoft.fixed_percentage` and
  `OTEL_TRACES_SAMPLER_ARG=1.0` in `agent.yaml`.

## Related repos

- [aionic/APIM-Demo](https://github.com/aionic/APIM-Demo): APIM-based observability; this repo
  follows its layout.
- [jamesbas/convbipoc](https://github.com/jamesbas/convbipoc): Python scripts for Foundry
  data-plane steps and the automated-vs-manual table pattern.
- Choose **Method 6B** (private APIM in front of the agents) instead when you need per-user
  quotas or throttling, exact per-user chargeback for prompt agents without Fix 1, or a
  gateway-verified user identity. Per-user tracking alone works on Method 2 with a hosted agent
  (see [Tracking vs enforcing](#tracking-usage-per-user-vs-enforcing-limits-per-user-when-you-need-apim-method-6b)).
  [docs/Method6b-Build-Spec.md](docs/Method6b-Build-Spec.md) is the build spec for a companion
  Method 6B repo that discovers and reuses this repo's Azure resources.

## License

Licensed under the [MIT License](LICENSE). The vendored template in `infra/foundry` keeps its own
MIT license header (see `infra/foundry/SOURCE.md`).
