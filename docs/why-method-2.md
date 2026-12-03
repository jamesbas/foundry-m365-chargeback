# Why this demo exists: Microsoft 365 Copilot, Teams and a private Foundry project

This page explains the problem this repo addresses, the ways Microsoft 365 Copilot and Teams can
reach a Microsoft Foundry agent that sits behind a private network, why Method 2 is the
preferred native path, the observability and chargeback gap it leaves, and what it means for
resilience across regions. The chargeback gap is what the demo is built to close.

*Based on publicly available Microsoft documentation as of November 2026. Preview features and
documented behavior can change; validate the open items before you commit to a design.*

## 1. The problem

Many organizations run Foundry Agent Service in the **Standard setup with private networking**:
the Foundry resource sits behind a private endpoint, and public network access (PNA) is disabled.
Then they want those agents in front of users in **Microsoft 365 Copilot and Microsoft Teams**.
These two requirements conflict:

- Microsoft 365 "doesn't support private network connectivity for agents and requires the agent
  endpoints it invokes to be routable over the public internet."
- "When PNA is disabled, the Microsoft channel adapters can't use your project's private
  endpoint."
- The Foundry portal says it directly: "Publishing from the Foundry portal isn't supported for
  projects that disable public network access."

So a private Foundry agent can't simply be "published". There are about ten ways to get it in
front of users, and they differ in where public ingress lives, whether the end user's identity
reaches Foundry, whether Copilot Studio sits in the middle, and how much you have to build and
run. Those differences matter for security review, for user experience, and for **who gets
charged for agent and model usage**.

## 2. Platform facts that apply to every option

| Fact | Why it matters |
|---|---|
| To be used from Microsoft 365 or Teams, an agent needs the Activity Protocol enabled plus a Bot Service authorization scheme (`BotServiceRbac` or `BotServiceTenant`). | Every native channel path (Methods 1–4 and 10) ends at the agent's Activity Protocol endpoint. |
| Publishing compiles a Teams app manifest, submits it to the Copilot and Teams catalogs, enables the Activity Protocol, and sets `BotServiceRbac` (Just you / Shared) or `BotServiceTenant` (People in your organization / Tenant, which needs admin approval). | Scope controls both who can see the agent and who can call it. |
| `enable_m365_public_endpoint` opens a source-IP-filtered public path only for the Activity Protocol route. It "doesn't make the Responses, Invocations, A2A, MCP, or other project APIs public." | This is the Microsoft-supported answer for private projects (Method 2). |
| Published agents "don't support streaming responses or citations." In Microsoft 365 Copilot, file uploads and image generation don't work (they do in Teams). | Applies to Methods 1–3 and probably 4; drives the case for Method 8. |
| Azure Bot "disable public access" and private endpoints only affect Direct Line, not the Teams and Copilot channels. | Rules out "just make the bot private." |
| Every Foundry agent you publish appears in the Agent 365 registry automatically. | Inventory and governance come with Methods 1–4. |
| New agent versions reach Microsoft 365 and Teams without republishing when the publish uses *Always use latest* (the default). Pin a version for production. | Production change control. |

## 3. All methods at a glance

| # | Method | Works with PNA disabled? | Public ingress | End user's identity reaches Foundry? | Needs Copilot Studio? | Maturity | Effort | When it fits |
|---|---|---|---|---|---|---|---|---|
| 1 | Foundry portal → Publish to Teams and Microsoft 365 Copilot | No, the portal blocks it | Foundry public endpoint | Yes (Bot Service token) | No | GA | Lowest | Projects that allow public network access |
| **2** | **REST API publish + `enable_m365_public_endpoint`** | **Yes (service-managed exception)** | **Activity route only, IP-filtered and token-validated** | **Yes** | **No** | **GA** | **Low** | **Preferred native path for private projects, once security accepts the route and per-user attribution is proven** |
| 3 | Download the package and distribute it yourself (sideload or admin upload) | Packaging yes; the runtime still needs a reachable Activity endpoint | Same as 1, 2 or 4 | Yes | No | GA | Low | Companion to 2 or 4 for branding and governed rollout |
| 4 | Customer-managed ingress: Azure Bot + firewall + APIM `validate-jwt` → Private Link | Yes | Your own firewall and APIM | Yes | No | Field pattern; validate | Medium–High | Security won't accept a Foundry-managed public route |
| 5 | Copilot Studio → HTTP or connector → public APIM → private Foundry | Yes | Public APIM gateway | Usually no (service credential) | Yes | Common today | Built | A bridge to harden, not a target |
| 6 | Copilot Studio over Power Platform VNet support → private APIM / Foundry | Yes | None | Option A: a shared connection. Option B: per-user OAuth (validate) | Yes | GA building blocks | Medium | No public ingress allowed at all |
| 6B | Method 6 with a private APIM kept in the path for observability and chargeback | Yes | None | Yes, from the signed token at APIM | Yes | GA building blocks | Medium | Agents that need per-user token quotas or throttling, exact per-user chargeback for prompt agents, or a gateway-verified user identity |
| 7 | Copilot Studio connected agent → Foundry agent over A2A | Promising; validate | None, if the VNet path is confirmed | Yes (OAuth 2.0 / on-behalf-of) | Yes (Copilot harness) | New | Medium | Pilot as a standard Copilot Studio ↔ Foundry contract |
| 8 | Custom engine agent (Microsoft 365 Agents SDK) in front of Foundry | Yes | The app's messaging endpoint | Yes (SSO + on-behalf-of) | No | GA SDK, pro-code | High | You need streaming, citations, Adaptive Cards or file handling |
| 9 | Declarative agent in Microsoft 365 Copilot + MCP or API plugin → APIM → Foundry | Yes | Public APIM gateway (MCP or REST) | Yes (Entra SSO → on-behalf-of) | No | GA building blocks | Medium | The Foundry agent should be a skill Copilot calls |
| 10 | Hosted agent published as an Agent 365 autopilot | Not documented; validate | Activity endpoint (as 1 or 2) | No; the autopilot acts as itself | No | Frontier program | Medium–High | Autonomous agents with their own identity |

**What isn't a real option:**
- Making the Azure Bot private (bot private endpoints, Direct Line App Service Extension). These
  only affect Direct Line, not Teams or Microsoft 365 Copilot.
- Copilot Studio's native "Add Foundry agent" connected agent against a private Foundry. It isn't
  documented as working when PNA is disabled. Use Method 6, or pilot Method 7.
- Turning PNA back on for the whole Foundry account. Method 2 exposes only the Activity route.

## 4. Why Method 2 is the preferred native path

Method 2 was built for exactly this setup. Microsoft's REST API publishing article says the
public-endpoint step "is required when your project disables public network access (PNA). It
enables public access only to the agent's Activity Protocol endpoint, which Microsoft Copilot and
Teams use to deliver messages."

**How it works.** From a client that can reach the project's private endpoint (a jump box, or a
workstation on VPN or ExpressRoute):

1. Get a token for `https://ai.azure.com`.
2. `PATCH {endpoint}/agents/{agent}?api-version=v1` with
   `protocol_configuration.activity.enable_m365_public_endpoint: true` and authorization schemes
   `AzureRbac` plus `BotServiceRbac` or `BotServiceTenant`. The request replaces the existing
   protocols and schemes, so include `responses` and `AzureRbac` or you lose them.
3. `POST {endpoint}/agents/{agent}/microsoft365/publish?api-version=v1` with
   `performBotRegistration: true` and `publishScope: Shared | Tenant`.
4. For Tenant scope, a Microsoft 365 admin approves the request.

This repo automates steps 2 and 3 in [`scripts/30-publish-agent.py`](../scripts/30-publish-agent.py).

**Security controls Foundry manages** (useful evidence for a security review):
- **Public routing.** Foundry exposes only the Activity Protocol route. You deploy no public IP,
  public DNS record, DNAT rule, load balancer, reverse proxy or certificate.
- **Source-IP filtering.** Foundry keeps the Azure Bot Service and Microsoft 365 source ranges
  up to date. It fails closed and ignores client-supplied forwarding headers.
- **Authentication and authorization.** Foundry validates the signed channel token against the
  agent's identity, then applies `BotServiceRbac` (the user must be in the tenant and have Azure
  permissions) or `BotServiceTenant` (the user must be in the tenant).
- **Defense in depth.** "Public network reachability doesn't mean anonymous access." Source
  ranges are shared across tenants, so token validation is what proves a request is meant for
  this agent.
- **Egress is unchanged.** The setting only changes inbound reachability; tool calls keep using
  your private-network egress rules.

**Why it's preferred.** It's supported and GA. It adds no public ingress to your VNet and no
Copilot Studio layer (no second orchestrator, no extra hop, no Copilot Credits for a front-door
agent). The user's identity is enforced at Foundry through the Bot Service authorization scheme.
It has the lowest operational overhead of any private option.

**The trade-offs.** It's still a public route, even though Foundry manages and filters it, and
some security standards forbid any. It has the published-agent UX limits (no streaming or
citations). And it leaves an observability gap, described next.

## 5. The catch: observability and chargeback without APIM

Many organizations put API Management in front of their agents partly to capture **user-level
metrics for agent and LLM usage** and to charge that usage back. Method 2 has no place for APIM in
front of the agent:

- The channel route is "a service-managed exception to the project's private-network
  restrictions." There's no hop where you could insert a gateway. Putting your own gateway in
  front is Method 4.
- Even Method 4's gateway wouldn't see token counts. In the Bot Framework protocol, the agent's
  reply goes back to Teams or Copilot as a separate outbound call, so a gateway in front of the
  agent sees the user and the message, but not the reply or its token usage. In both methods,
  token counts come from Foundry.

**The user's identity does reach Foundry.** Foundry validates the signed channel token and
applies the Bot Service authorization scheme, so it knows who the user is while it handles each
message. **The open question is whether Foundry saves that ID with the run.** The published
query reference for Foundry traces lists conversation ID, response ID, agent name and ID, model,
and input and output token counts, but no user field.

So user-level data has to come from other places. The diagram in the [README](../README.md) names
the capture points:

| # | Source | User? | Tokens? | Notes |
|---|---|---|---|---|
| C1 | Microsoft Purview audit (Copilot interaction records) | Yes | No | Which user used which agent, and when. Foundry apps are in Audit Standard. |
| C2 | Microsoft 365 admin center Agents usage report | Yes | No | Active use per user and per agent; adoption only. |
| C3 | Foundry server-side tracing → Application Insights | Not documented | Yes | Runs, tool calls, model, tokens per call. Turns on when Application Insights is connected. |
| C4 | Hosted-agent telemetry (Fix 2) | Yes | Yes | Agent code stamps the user's ID next to token counts. |
| C5 | AI gateway for the agent's own model calls (a later phase; compatible with Method 2) | No | Yes | The caller is the project identity, not the user. |
| C6 | APIM in front of a tool (for example Snowflake MCP) | Only if the tool runs as the user | No | Stays in Method 2 because it's on the agent's outbound path. |

**Three ways to get per-user token data:**
- **Fix 1: the platform records the user.** If the Teams or Copilot user's Entra object ID is
  saved with each Foundry trace, join on it. Lowest effort, but undocumented.
- **Fix 2: a hosted agent stamps the user.** Agent code handles each message and adds the user's
  ID to its own telemetry next to the token counts. The trade-off is moving from a prompt agent
  to code.
- **Fix 3: an approximate join.** Match Purview audit records (user, agent, time) to Foundry
  traces (agent, time) by time window. Acceptable for showback, but it breaks down when several
  users are active at once.

**What Method 2 can't do with any of these:** per-user token quotas or throttling. Limits exist
only per model deployment, or per project through a gateway (C5). Agents that need per-user
limits belong on Method 6B.

### Method 2 vs Method 6B for observability and chargeback

The key distinction: per-user **enforcement** (quotas, throttling) needs a gateway in front of the
agent, so it needs Method 6B. Per-user **tracking** (showback and chargeback) doesn't. Method 2
can track per user with a hosted agent (Fix 2), and approximately for prompt agents (Fix 3).

| Requirement | Method 2 (no APIM) | Method 6B (private APIM) |
|---|---|---|
| Who used which agent | Yes (C1, C2) | Yes |
| Tokens and cost per agent and model | Yes (C3) | Yes |
| Tokens and cost per project | Yes (C3 is per project); a gateway on the agent's model calls (C5) adds per-project limits | Yes |
| Tokens per user, hosted agents | Yes, with Fix 2 (the agent's code stamps the user's ID) | Yes, built in (the user from the signed token joined to the token log) |
| Tokens per user, prompt agents | Approximate (Fix 3), or exact if the platform records the user (Fix 1, undocumented) | Yes, built in |
| Per-user token quotas or throttling | No | Yes (`llm-token-limit` keyed on the user ID) |
| User identity verified by a gateway against a signed token | No (with Fix 2, the agent's code records it) | Yes |
| Prompt and response audit | Foundry traces and Purview | APIM language-model log, Foundry traces and Purview |
| Effort | Low, plus a platform answer or hosted-agent code | Low if APIM already exists, plus a Copilot Studio front door (two orchestrators, Copilot Credits) and a per-user OAuth connector to pilot |

**The resulting guidance:** Method 2 gives the best native experience, and showback works today.
Make per-user chargeback a **pilot exit criterion**: prove Fix 2 for hosted agents (or Fix 1 for
all agents), or confirm that Fix 3's accuracy is good enough for prompt agents, before Method 2
becomes the default. Use Method 6B for agents that need:
- per-user quotas or throttling;
- exact per-user chargeback, where the agent has to stay a prompt agent and Fix 1 isn't
  confirmed; or
- a user identity verified by a gateway rather than recorded by agent code.

### Method 2 removes one gateway position, not the AI gateway

It's easy to read "Method 2 has no place for APIM" as "Method 2 means no AI gateway". It doesn't.
APIM can sit in three places, and Method 2 gives up only the first:

| Position | What it governs | Sees the user? | With Method 2? |
|---|---|---|---|
| **In front of the agent** (front door) | Calls from users or channels to the agent: per-user quotas and throttling, a gateway-verified identity, one policy point and edge logging for every agent invocation | Yes, from the signed token | **No.** Channel traffic arrives on a Foundry-managed route. Methods 4 and 6B keep this position. |
| **Behind the agent, on its model calls** (AI gateway, C5) | Every model call the agent makes: token metrics, per-project or per-agent token limits, load balancing and failover across deployments, PTU spillover, semantic caching, content safety | No. "The user's OBO token goes to the approved tool destination, not to the connected model or model gateway." | **Yes** ("Bring your own model to Foundry Agent Service", or Azure AI Gateway configured on the Foundry resource) |
| **Behind the agent, on its tool calls** (C6) | Calls from the agent to MCP servers and APIs | Only if the tool call carries the user (per-user auth, or headers a hosted agent sets) | **Yes**; it's on the agent's outbound path |

**What a front door wouldn't give you anyway:**
- Token counts inside a run. It sees one request per agent call, not the model and tool calls
  the agent makes.
- With Microsoft 365 traffic, the reply and its tokens. The reply goes back to Teams or Copilot
  as a separate outbound call.

In every method, per-call detail comes from Foundry's own tracing (C3).

**Why the model-call gateway is usually a later phase:**
- No user identity at that hop.
- Some features "don't support connected models or BYOM", including Foundry IQ (Azure AI Search),
  agent memory and guardrails.
- Harder networking: "Connected-model inference originates from the managed Agent Service
  inference plane, not the delegated agent subnet. The gateway must be reachable from that
  managed inference plane."

**For a large organization:** an AI gateway for central model governance is still recommended,
and it combines with either method:
- **Method 2 + AI gateway on model calls + APIM on tools:** central model and tool governance,
  plus per-user *tracking* through Fix 2 or Fix 3, but no per-user *enforcement*.
- **Method 6B (APIM front door), optionally plus the same AI gateway on model calls:** adds
  per-user enforcement and a gateway-verified identity, at the cost of a Copilot Studio front
  door, two orchestrators and Copilot Credits.

## 6. Resilience and multi-region

A gateway in front of the agent is also how many organizations route one endpoint to agents in
several regions. Method 2 doesn't have that hop, so it's worth separating what you lose from what
Foundry doesn't offer in any method.

**What Microsoft documents about Foundry resilience:**
- "Foundry itself doesn't provide automatic failover or disaster recovery."
  ([High availability and resiliency](https://learn.microsoft.com/en-us/azure/foundry/how-to/high-availability-resiliency))
- Agent Service "doesn't have any supported method for active-active, multi-region
  replication." It doesn't replicate state, and one project can't use another project's data.
  ([Agent Service disaster recovery](https://learn.microsoft.com/en-us/azure/foundry/how-to/agent-service-disaster-recovery))
- The recommended pattern is a **warm standby**: a networked Foundry account in a second region
  that hosts no projects. To fail over, you recreate the project and its dependencies (Cosmos DB,
  Foundry IQ, Storage) from infrastructure as code and redeploy the agents. "They're new agents
  with new IDs and have no access to prior threads or files." Expect 30 minutes or more per
  project, and conversations created in the standby region are lost at failback. Multi-region
  Cosmos DB writes don't improve this, because agent state is keyed to each project instance.
  ([Platform outage recovery](https://learn.microsoft.com/en-us/azure/foundry/how-to/agent-service-platform-disaster-recovery))
- For clients you control, Learn recommends the
  [Gateway Routing pattern](https://learn.microsoft.com/en-us/azure/architecture/patterns/gateway-routing)
  through a [multi-region API Management](https://learn.microsoft.com/en-us/azure/api-management/api-management-howto-deploy-multi-region).
  Clients keep the gateway's hostname, and only the gateway's routing changes at failover.

**So a gateway in front of the agent makes failover transparent; it doesn't make agents
active-active.** Every method has the same state limits. What differs is how much the users
notice when you switch regions:

| Need | Method 2 | A front door you own (Methods 4, 8, or 6B with a multi-region APIM) |
|---|---|---|
| Model capacity and model-level failover | **Yes.** Global deployments "use Azure's global infrastructure to dynamically route traffic to available datacenters" ([deployment types](https://learn.microsoft.com/en-us/azure/foundry/foundry-models/concepts/deployment-types)); this demo uses Global Standard. An AI gateway on the agent's model calls (C5) adds load balancing and failover across regional deployments and PTU spillover | Same |
| Agent runtime scale within a region | Operated by Microsoft (Agent Service is jointly managed: Microsoft runs the control plane and runtime, you run the state resources) | Same |
| One entry point routed to agents in several regions (active-active) | **No.** A published Teams and Copilot app is bound to one agent's Activity endpoint, and there's no hop to route from | The gateway can route, but agent state isn't shared, so each conversation must stay in one region |
| Regional disaster recovery | Warm standby, then redeploy **and republish** the agents in the standby region (admin approval again for Tenant scope) | Warm standby, then update the gateway's routing; users keep the same app |
| Failover invisible to users | No; users may see a different app until failback | Mostly; history is still lost in every method |

**Open question for the Foundry product group:** can an existing published Teams and Copilot app
be re-pointed to an agent in a standby project, so users keep the same app? Microsoft doesn't
document it, and the answer decides how disruptive a Method 2 failover is.

**In practice:**
- If the requirement is regional disaster recovery with an RTO of tens of minutes to hours, and
  users can tolerate losing conversation history, Method 2 works. Use a warm standby, Global (or
  Data Zone) deployments, and optionally an AI gateway on the model calls. Global deployments can
  process prompts in any geography; choose Data Zone if data must stay within a zone. This repo's
  Bicep and scripts can rebuild the project, the agents (scripts 10 and 20) and the publishing
  (script 30) in a second region.
- If the requirement is a single entry point routed across regions, or a failover users never
  see, use a front door you own: Method 4 or 8, or Method 6B with a multi-region APIM. Even then,
  conversations don't follow users between regions.

## 7. What this repo does about it

This repo is that pilot, packaged so anyone can run it:

- **It proves Method 2 works privately.** A Foundry project with PNA disabled (template 19,
  Standard setup, BYO VNet) publishes both a prompt agent and a hosted agent to Microsoft 365
  Copilot and Teams through the REST API, from a jump box inside the VNet.
- **It captures every available signal in one Log Analytics workspace:** Purview audit (C1),
  the optional Agents usage report (C2), Foundry server-side traces (C3), and hosted-agent spans
  with the user's ID (C4). Optionally, it also captures tool calls through a mock Snowflake MCP
  server and a private APIM tool gateway (C6).
- **It turns that into showback and chargeback.** KQL functions count every model call once,
  price it, and attribute it to a user through Fix 2, Fix 1 or Fix 3. Every chargeback row says
  how it was attributed and how confident that is. A workbook and a monthly CSV export present
  it.
- **It answers the pilot exit criterion with evidence.** Scripted tests T1–T9 run against
  ground-truth conversations and write a findings report that says which fix works and what to
  do next:
  - T2 passes: use Fix 1 for all agents.
  - T2 fails but T4 or T5 passes: use Fix 2 for hosted agents, and Fix 3 for prompt agents if
    its measured accuracy is good enough.
  - Nothing passes: use Method 6B for the agents that need exact per-user chargeback.
  - Whatever the result, agents that need per-user quotas or throttling need Method 6B: the tests
    decide per-user tracking, not enforcement.

Start with the [README](../README.md), deploy with the [runbook](demo-runbook.md), and see real
query output in the [telemetry walkthrough](telemetry-walkthrough.md).

## 8. Decision guide

- Can your security team accept a Foundry-managed, IP-filtered, token-authorized public route
  for the Activity Protocol only? **Yes → Method 2** (with Method 3 for branding and a governed
  rollout).
- Does the agent need per-user token quotas or throttling? **Yes → Method 6B** for that agent.
  Only a gateway in front of the agent can enforce them.
- Does the agent need exact per-user chargeback (tracking, not enforcement)? Run it as a hosted
  agent on Method 2 (Fix 2), or accept Fix 3's approximation for a prompt agent if the demo's
  accuracy test meets your threshold. If it has to stay a prompt agent and that isn't good
  enough (and Fix 1 isn't confirmed), **→ Method 6B** for that agent.
- Do you need central governance of model calls (token limits per project or agent, routing,
  failover, caching, content safety)? Add an **AI gateway on the agent's model calls** with any
  method, Method 2 included. It sits behind the agent, so it doesn't conflict with the
  Foundry-managed channel route.
- Do you need one entry point routed across regions, or a regional failover users never see?
  **→ a front door you own** (Method 4 or 8, or Method 6B with a multi-region APIM). Method 2's
  disaster recovery is a warm standby plus a republish; agent state is never active-active in
  any method.
- If Method 2 is rejected, will they accept an ingress you own and inspect (firewall + APIM
  `validate-jwt`)? **Yes → Method 4.**
- Is no public ingress at all mandatory? **→ Method 6**, and pilot Method 7.
- Does the experience need streaming, citations, Adaptive Cards or charts in Microsoft 365
  Copilot? **→ Method 8.**
- Should the Foundry agent be a skill Microsoft 365 Copilot calls, rather than a standalone
  agent? **→ Method 9.**
- Is it an autonomous agent with its own identity? **→ Method 10.**

## 9. The other methods in brief

- **Method 1, portal publish.** One click, and Foundry registers the bot. Not supported when PNA
  is disabled.
- **Method 3, download the package.** `POST …/agents/{agent}/microsoft365/zip` returns the same
  validated package as publishing. Customize only the user-facing metadata and icons, then upload
  it through Teams or the Microsoft 365 admin center. This is distribution, not networking: the
  Activity endpoint still has to be reachable through Method 1, 2 or 4.
- **Method 4, customer-managed ingress.** An Azure Bot messaging endpoint points at your own
  hostname (for example `agent.contoso.com`). Your firewall forwards port 443 to APIM, which
  terminates TLS, validates the Bot Framework token with `validate-jwt`, and forwards to the agent
  over Private Link. Application Gateway can't validate Bot Service tokens. You own DNS, the
  certificate, firewall rules and IP-range upkeep, and outbound access to
  `smba.trafficmanager.net` for replies. Confirm with the Foundry product group how to bind a
  Foundry agent to your own bot endpoint.
- **Method 5, Copilot Studio front door with public APIM.** A thin Copilot Studio agent calls
  APIM over the public internet, and APIM reaches the private agent through outbound VNet
  integration. It works, but it has public APIM ingress and two orchestrators (latency and
  Copilot Credits), usually loses the user's identity at the HTTP hop, and has to carry
  conversation state across the boundary.
- **Method 6, Copilot Studio over Power Platform VNet support.** A Power Platform enterprise
  policy injects connector and flow calls into your delegated subnets, which removes public
  ingress. Option A calls Foundry with a shared connection, so "Foundry sees that connection
  user, not automatically the person chatting." Option B keeps APIM, made private, with per-user
  OAuth.
- **Method 6B, private APIM for chargeback.** Method 6 with APIM kept in the path: APIM validates
  the user's token, logs it with a `trace` policy, logs token usage with language-model logging,
  and enforces per-user limits with `llm-token-limit`. It's the choice when you need per-user
  enforcement, or gateway-verified per-user attribution, rather than per-user tracking alone. Don't put user IDs in metric dimensions:
  APIM limits each dimension to 100 unique values and silently discards the rest.
- **Method 7, A2A connected agent.** Enable incoming A2A on the Foundry agent and add it to a
  Copilot Studio agent with OAuth 2.0. It may give a private, per-user path over a standard
  protocol. Prove the private path in a pilot.
- **Method 8, custom engine agent.** A small Microsoft 365 Agents SDK host calls the private
  Foundry agent with SSO and on-behalf-of. It gives full control of the experience, at the cost
  of pro-code ownership and a public messaging endpoint you own.
- **Method 9, declarative agent with an MCP or API plugin.** APIM exposes one operation that
  invokes the Foundry agent. It lives inside Microsoft 365 Copilot's own experience, but Copilot's
  orchestrator, not the Foundry agent, owns the conversation, and the plugin endpoint must be
  public HTTPS.
- **Method 10, Agent 365 autopilot.** Hosted agents published with `publishAsAutopilot`. Built for
  agents that act as themselves, not per-user chat assistants. Private-network handling isn't
  documented.

## Sources

**Foundry**
- [Publish agents to Microsoft Copilot and Microsoft Teams (portal)](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/publish-copilot?tabs=portal)
- [Publish agents to Microsoft 365 and Teams by using the REST API](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/publish-copilot-virtual-network)
- [Troubleshoot publishing agents to Microsoft Copilot and Microsoft Teams](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/troubleshoot-publish-copilot)
- [Configure and share your Microsoft Foundry agent](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/configure-agent)
- [Configure agent endpoint authorization](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/configure-agent-endpoint-authorization)
- [Enable incoming A2A on a Foundry agent](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/enable-agent-to-agent-endpoint)
- [Set up private networking for Foundry Agent Service](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/virtual-networks)
- [Microsoft Agent 365 integration with Foundry](https://learn.microsoft.com/en-us/azure/foundry/agents/concepts/agent-365-integration)

**Resilience**
- [High availability and resiliency for Microsoft Foundry projects and Agent Services](https://learn.microsoft.com/en-us/azure/foundry/how-to/high-availability-resiliency)
- [Foundry Agent Service disaster recovery](https://learn.microsoft.com/en-us/azure/foundry/how-to/agent-service-disaster-recovery)
- [Foundry Agent Service platform outage recovery](https://learn.microsoft.com/en-us/azure/foundry/how-to/agent-service-platform-disaster-recovery)
- [Foundry Agent Service resource and data loss recovery](https://learn.microsoft.com/en-us/azure/foundry/how-to/agent-service-operator-disaster-recovery)
- [Deployment types for Microsoft Foundry Models](https://learn.microsoft.com/en-us/azure/foundry/foundry-models/concepts/deployment-types)
- [Gateway Routing pattern](https://learn.microsoft.com/en-us/azure/architecture/patterns/gateway-routing)
- [Deploy an API Management instance to multiple Azure regions](https://learn.microsoft.com/en-us/azure/api-management/api-management-howto-deploy-multi-region)

**Copilot Studio and Power Platform**
- [Add an Agent2Agent (A2A) agent as a connected agent](https://learn.microsoft.com/en-us/microsoft-copilot-studio/agents-experience/add-agent-to-agent)
- [Use Virtual Network support for agent calls to private endpoints](https://learn.microsoft.com/en-us/microsoft-copilot-studio/admin-network-isolation-vnet)
- [Microsoft Azure Virtual Network support for Power Platform](https://learn.microsoft.com/en-us/power-platform/admin/vnet-support-overview)

**Observability and chargeback**
- [Audit logs for Copilot and AI applications (Microsoft Purview)](https://learn.microsoft.com/en-us/purview/audit-copilot)
- [Set up tracing in Microsoft Foundry](https://learn.microsoft.com/en-us/azure/foundry/observability/how-to/trace-agent-setup)
- [Foundry tracing and data handling](https://learn.microsoft.com/en-us/azure/foundry/observability/concepts/trace-data)
- [KQL templates for Foundry agent traces (microsoft/azure-skills)](https://github.com/microsoft/azure-skills/blob/main/skills/microsoft-foundry/foundry-agent/trace/references/kql-templates.md)
- [Microsoft Copilot Agents usage report](https://learn.microsoft.com/en-us/microsoft-365/admin/activity-reports/microsoft-365-copilot-agents-new?view=o365-worldwide)
- [AI gateway capabilities in Azure API Management](https://learn.microsoft.com/en-us/azure/api-management/genai-gateway-capabilities)
- [Log token usage, prompts, and completions for language model APIs](https://learn.microsoft.com/en-us/azure/api-management/api-management-howto-llm-logs)
- [Bring your own model to Foundry Agent Service](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/ai-gateway)
- [Configure Azure AI Gateway in your Foundry resources](https://learn.microsoft.com/en-us/azure/foundry/configuration/enable-ai-api-management-gateway-portal)
- [Enforce token limits for models (Foundry)](https://learn.microsoft.com/en-us/azure/foundry/control-plane/how-to-enforce-limits-models)

**Microsoft 365 extensibility and field guidance**
- [Create and deploy a custom engine agent with the Microsoft 365 Agents SDK](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/create-deploy-agents-sdk)
- [Configure remote MCP servers for Microsoft 365 Copilot plugins](https://learn.microsoft.com/en-us/plugins/configure-plugin-mcp-servers)
- [Foundry agents and custom engine agents through the corporate firewall (Microsoft Tech Community)](https://techcommunity.microsoft.com/blog/azure-ai-foundry-blog/foundry-agents-and-custom-engine-agents-through-the-corporate-firewall/4502218)
- [Azure AI Landing Zones: connect Copilot Studio to a private Foundry agent](https://github.com/Azure/AI-Landing-Zones/blob/main/docs/agent-landing-zone/connect-copilot-studio.md)
