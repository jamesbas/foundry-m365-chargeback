# How to demo Method 2

A presenter's guide to showing this repo: what to set up, what to click and what to say. It
assumes the demo environment is already built ([README quick start](../README.md#quick-start),
or `/build-demo` with GitHub Copilot) and that `out/attribution-findings.md` is up to date.

There are three ways to run it:

| Version | Length | Use it for |
|---|---|---|
| [Short version](#the-5-minute-version) | 5 minutes | A quick look inside a wider meeting |
| [Main track](#the-main-track-2030-minutes) | 20–30 minutes | The standard demo for architects, security and FinOps |
| [Deep dives](#deep-dives-optional) | 5–10 minutes each | Follow-up questions from a technical audience |

In the main track, **Show** is what's on screen and **Say** is a suggested talk track. Put it in
your own words.

This guide assumes what an enterprise rolling out Method 2 will have: test users with **Teams
and Microsoft 365 Copilot licences** (or Copilot Chat with agents allowed by tenant policy), as
listed in the README's [prerequisites](../README.md#prerequisites). Without them, you can still
show part of the story; see [If you don't have licensed Teams users](#if-you-dont-have-licensed-teams-users).

## Before the demo

Do these the day before, then again an hour before.

- [ ] **The environment is healthy.** Run `/build-demo status`, and check that
      `publicNetworkAccess` on the Foundry account is still `Disabled`.
- [ ] **Test users are ready.** Three licensed test users in the test user group, with Foundry
      Agent Consumer on both agents (`40-grant-agent-access.ps1`), listed in
      `env/test-users.json` with their cost centers in `config/cost-centers.json`.
- [ ] **Run the scripted conversations the day before.** Audit records (C1) take hours to arrive
      and the collector runs hourly, so live questions won't reach the audit or Fix 3 views
      during the demo. Have the testers follow `tests/test-plan.csv` (runbook step 11), note the
      UTC start time, and the next morning run:

      ```powershell
      python scripts/70-probe-attribution.py --since <UTC start>
      python scripts/80-export-chargeback.py --month <yyyy-MM>
      ```

      Present those findings. The live questions in the demo aren't in the test plan, so keep them
      out of the probe's window.
- [ ] **Prices and cost centers are loaded** (`python scripts/50-load-reference-data.py`), or the
      chargeback views have no cost.
- [ ] **Two test users, two browser profiles.** Sign user A in to Teams and user B in to Microsoft
      365 Copilot (each in its own profile or InPrivate window), and check that both agents
      answer for each of them.
- [ ] **Open these tabs:**
  1. The architecture diagram ([docs/images/method-02b-observability-chargeback.png](images/method-02b-observability-chargeback.png))
  2. Teams as user A, and Microsoft 365 Copilot as user B
  3. Log Analytics on the workspace, with queries from
     [telemetry-walkthrough.md](telemetry-walkthrough.md) pasted in
  4. The workbook: **Monitor > Workbooks > Foundry M365 chargeback (\<env\>)**
  5. `out/attribution-findings.md` from the day-before run
  6. A terminal on the laptop, in the repo folder
- [ ] **Hide what shouldn't be on screen:** subscription and tenant IDs, the SSH key, and anyone's
      real email if you're not in a demo tenant.

## The 5-minute version

1. **The problem** (1 minute, the diagram). Microsoft 365 Copilot and Teams can only call agent
   endpoints on the public internet, so a private Foundry project can't publish from the portal.
   Method 2 publishes through Foundry's REST API instead, which opens only a narrow, protected
   route for Microsoft 365.
2. **The agent in Teams** (1 minute, Teams as user A). Open the agent from **Your agents** and ask
   it a question.
3. **Who used what** (2 minutes, the workbook's **Chargeback** tab). Cost by cost center, user,
   agent and model from the day-before test run, every row labeled with how it was attributed and
   how confident that is.
4. **The honest part** (1 minute, **Attribution quality** tab). Hosted agents are exact; prompt
   agents are approximate unless the platform records the user. If you need to *enforce*
   per-user limits, that's Method 6B.

## The main track (20–30 minutes)

### 1. The problem and the options (3 minutes)

**Show:** the architecture diagram, then the README's table of
[five families of methods](../README.md#why-this-repo-exists).

**Say:**

> Lots of organizations run Foundry Agent Service privately: a private endpoint, public network
> access disabled. Microsoft 365 needs the agent endpoints it calls to be reachable from the
> public internet, and the Foundry portal can't publish from a project with public access
> disabled. There are about ten ways to bridge that gap, in five families.
>
> Method 2 is Microsoft's documented, GA path for exactly this setup: publish through Foundry's
> REST API. No Copilot Studio layer, no second orchestrator, no reverse proxy. The catch is that
> there's nowhere to put APIM in front of the agent, so it's not obvious how you'd see *which
> user* consumed *which tokens*, or charge them for it. That's what this repo answers.

### 2. Private by design (3 minutes)

**Show:** the terminal on the laptop.

```powershell
az cognitiveservices account show -g <rg> -n (azd env get-value FOUNDRY_ACCOUNT_NAME) --query properties.publicNetworkAccess -o tsv
python scripts/10-create-prompt-agent.py
```

The first prints `Disabled`. The second stops with "Run this from inside the VNet (jump box, VPN
or ExpressRoute)" (smoke test S1).

**Say:**

> The project is private. From this laptop I can't reach it at all. Publishing sets one flag,
> `enable_m365_public_endpoint`, which opens a Foundry-managed route for the **Activity
> Protocol only**: the messages Teams and Copilot send. That route is filtered by source IP,
> fails closed and validates the signed channel token. The Responses, A2A and MCP APIs stay
> private. You don't add a public IP, a DNS record, a firewall rule or a reverse proxy.

### 3. The user experience (5 minutes)

**Show:** Teams as user A. Published at **Shared** scope, both agents appear under **Your
agents**. Ask the prompt agent, "What is the difference between showback and chargeback?", then
ask the hosted agent a question. Switch to Microsoft 365 Copilot as user B and ask the prompt
agent something else.

**Say:**

> Two agents: a prompt agent, which is configuration only, and a hosted agent, which is our own
> Python code running in Foundry. Both were published to Microsoft 365 by the same script, and
> they show up in Teams and Copilot like any other agent. There's no Copilot Studio in between:
> Teams and Copilot talk to Foundry directly over that Activity-only route, Foundry owns the
> conversation, and it enforces the user's identity through the Bot Service authorization
> scheme.

**Note the time.** In the next section the live questions show up in Foundry's traces within a
few minutes; the audit records follow hours later.

### 4. The telemetry (5 minutes)

**Show:** Log Analytics. Use the queries in [telemetry-walkthrough.md](telemetry-walkthrough.md).

| Capture point | Query | What to point at |
|---|---|---|
| C3: Foundry server-side traces | `fn_FoundrySpans` (walkthrough C3) | Every model call with its tokens, for both agents, with no code from us. Your live questions appear here within minutes |
| C4: the hosted agent's own span | `fn_FoundrySpans` filtered to `Source == "C4"` (walkthrough C4) | `chargeback.turn` spans with user A's object ID next to the token counts, and `ChannelId` `msteams` |
| C1: Purview audit | `fn_AuditInteractions` (walkthrough C1) | Who used which published agent, on which host (Teams, Copilot), from the day-before test run |
| R1: counted once | `fn_ModelUsage` (walkthrough R1) | A response with both a C3 and a C4 span is counted once |

**Say:**

> Everything lands in one Log Analytics workspace. Foundry's own traces give us tokens for every
> model call. The hosted agent adds one span per turn with the caller's ID, because its code can
> see who's calling. Purview audit tells us who used which agent on which host. None of this
> captures prompt or reply text.

**Show** the walkthrough's "No message content" query: 0 rows with message text.

### 5. Attribution and chargeback (6 minutes)

**Show:** the workbook, tab by tab, over the day-before test run.

| Tab | What to point at |
|---|---|
| **Overview** | Total tokens, estimated cost, active users (from audit), agents and attribution coverage |
| **Showback** | Tokens and cost by agent and model, with no users: always available |
| **Chargeback** | Cost by cost center, user, agent and model, each row with `AttributionMethod` and `Confidence`; PTU allocation; Export to Excel |
| **Attribution quality** | How much cost is attributed by each method and at what confidence; Fix 3 ambiguity in the burst slots |
| **Audit activity** | The audit records behind Fix 3, by host |
| **Trace explorer** | One conversation's spans |

**Say:**

> Showback is easy: Foundry's traces give us tokens and cost per agent and model. Chargeback
> needs the user, and here's where we're honest about confidence:
>
> - **Hosted agents (Fix 2):** the agent's code stamps the user's ID next to the token counts.
>   High confidence.
> - **Prompt agents (Fix 3):** no code, so we match audit records to traces within a time
>   window. Medium confidence when exactly one user matches, low when we have to split. The test
>   plan's burst slots, where all three testers use the same agent within a minute, are there to
>   show that worst case.
> - **Fix 1:** if Foundry's own traces record the user, every agent becomes exact. Test T2 checks
>   for it on real Teams and Copilot traffic.
> - Anything we can't attribute goes to the agent owner's cost center, labeled `Unattributed`.
>
> Every row says how it was attributed, so FinOps can decide what they'll accept.

Optional, in the terminal: `python scripts/80-export-chargeback.py --month <yyyy-MM>`. It writes
the CSV and fails if chargeback doesn't equal showback (check R2).

### 6. The pilot exit criterion (3 minutes)

**Show:** `out/attribution-findings.md` from the day-before run.

**Say:**

> The question for a pilot is: does Method 2 give us per-user attribution we can trust? The repo
> answers that with scripted tests, T1 to T7, against a known test plan, and ends with a
> decision: Fix 1 for everything, Fix 2 for hosted agents and Fix 3 for prompt agents if it's
> accurate enough, or Method 6B for the agents that need exact per-user chargeback.

Walk through the tests that decide it: T2 (does Foundry record the user, Fix 1), T4 and T5 (is
the hosted agent's user ID present and stable on Teams and Copilot traffic, Fix 2), and T7 (how
accurate Fix 3 is against the FinOps threshold, 95% by default). Then read out the decision at
the bottom. If a test is INCONCLUSIVE, say why (usually the audit delay) and when you'll rerun it.

This is also where your run adds evidence the repo doesn't have yet: the reference run behind the
README had control traffic only, so its T1–T7 results were INCONCLUSIVE. Your findings on real
Teams and Copilot traffic are the answer to the pilot question.

### 7. Wrap-up (2 minutes)

**Show:** the README's
[Tracking vs enforcing](../README.md#tracking-usage-per-user-vs-enforcing-limits-per-user-when-you-need-apim-method-6b)
table.

**Say:**

> Per-user **tracking** doesn't need a gateway; per-user **enforcement** does. Stay on Method 2
> when showback is enough, when the agents that need exact attribution can be hosted agents, or
> when approximate attribution for prompt agents is acceptable. If you need per-user quotas or
> throttling, or a gateway-verified identity, that's Method 6B, which reuses this environment.
> And Method 2 doesn't rule out APIM: it can still sit behind the agent, on its model and tool
> calls.

## Deep dives (optional)

### How the hosted agent stamps the user

**Show:** [agents/hosted-agent/src/chargeback_telemetry.py](../agents/hosted-agent/src/chargeback_telemetry.py).
One model call per message, wrapped in a `chargeback.turn` span that records the Activity's
`aadObjectId` and the platform user ID with the token counts. That's Fix 2.

### No prompt text in the logs

`scripts/07-protect-trace-content.ps1` runs after every provision. A data collection rule strips
message text from the trace tables at ingestion, and `AppGenAIContent` becomes a protected table.
Show the walkthrough's "No message content" query.

### The tool path (M11/M12, optional)

If you deployed it: a mock Snowflake MCP tool (synthetic data only) on an internal Container Apps
environment, behind an internal-mode APIM. Show `fn_ToolCalls` (walkthrough C6) and the workbook's
**Tool calls** tab. The hosted agent's tool calls carry the user (`UserSource = header`); the
prompt agent's can't (`UserSource = none`).

### Tenant scope and the Agents usage report

Republishing at Tenant scope needs a Microsoft 365 admin's approval; the agent then appears under
**Built by your org**. The admin center's Agents usage report (C2) can be imported with
`scripts/51-import-agents-usage-csv.py`. Runbook step 16.

### Building it with GitHub Copilot

Type `/build-demo status` in Copilot chat to show how the repo's agent skill runs the runbook one
step at a time and stops for approvals and manual steps.

## Questions you'll get

**Isn't a public endpoint a risk?** It's a Foundry-managed route for the Activity Protocol only,
source-IP filtered, failing closed and validating the signed channel token. The project's other
APIs stay private. Your security team should review it; the README documents exactly what it
exposes.

**Can we put APIM in front of the agent?** Not with Method 2: Microsoft 365 traffic arrives on the
Foundry-managed route, so there's no hop for a gateway. If you need that, use Method 4 or 6B. APIM
can still govern the agent's model and tool calls behind it.

**Why are prompt agents only approximate?** They have no code to record the user, and Microsoft
doesn't document Foundry saving the user with its traces. Fix 3 matches audit records by time,
and test T7 measures how accurate that is.

**Do you store prompts or answers?** No. Message text is stripped at ingestion and the content
table is protected.

**Why does gpt-6.2-sol show 0 tokens in some spans?** The Responses API returns usage 0 for that
model. Chargeback uses the token counts from Foundry's own `chat` spans instead.

**How do we unpublish?** There's no unpublish API. Remove Shared-scope access with
`40-grant-agent-access.ps1 -Remove`; Tenant-scope apps are removed in the Microsoft 365 admin
center.

## If something goes wrong live

| What happens | What to do |
|---|---|
| A test user can't see the agent | Shared scope: the user needs Foundry Agent Consumer (`40-grant-agent-access.ps1`) and must be in the test user group. Check their licence, or that tenant policy allows agents in Copilot Chat |
| A script says "Run this from inside the VNet" | Expected on the laptop. Run it on the jump box |
| Your live questions aren't in the audit or Fix 3 views | Expected: audit records take hours. Show the day-before run there, and the live questions in C3 and C4 |
| A live question isn't in C3 or C4 yet | Wait a few minutes for ingestion, or point at an earlier question |
| A findings test says INCONCLUSIVE | No data in the window for it. Explain why, and rerun after the audit delay |
| Chargeback shows no cost | Prices aren't loaded: `python scripts/50-load-reference-data.py` |

## If you don't have licensed Teams users

An enterprise rolling out Method 2 will have licensed users, but a lab or partner tenant may not.
Without users who have Teams and Microsoft 365 Copilot (or Copilot Chat with agents allowed),
you can still demo the platform side, with these limits.

**What you can still show:**

- Private by design (section 2): public network access disabled, and the laptop can't reach the
  project.
- Publishing: `30-publish-agent.py` succeeds for both agents at Shared scope.
- Model traffic through **control calls** from the jump box instead of Teams:
  `python scripts/60-direct-control-calls.py --count 2`. They call the same agents and models
  through the Foundry API, not Microsoft 365. The hosted agent's control calls carry the channel
  `control`, not `msteams`.
- C3 traces, C4 spans with the operator's object ID (Fix 2 on control calls), R1 (counted once),
  showback, the chargeback export and R2 (chargeback equals showback), and "no message content".
- The optional tool path (M11/M12).

**What you can't show, and why:**

| Can't show | Why |
|---|---|
| The agents in Teams and Microsoft 365 Copilot | Nobody can open them |
| Purview audit (C1), the **Audit activity** tab, active users | Audit records only come from Microsoft 365 use |
| Fix 3 attribution for prompt agents | It matches audit records, so prompt-agent usage stays `Unattributed` |
| A per-user chargeback across several users | Every call is the operator's |
| A pilot decision | T1–T7 stay INCONCLUSIVE: T2 (Fix 1) and T4/T5 (Fix 2) need Teams and Copilot traffic, and T1, T3, T6 and T7 need audit records |

**Say it plainly:** "I'm using control calls because this tenant has no licensed users. Real Teams
and Copilot traffic is what settles the per-user attribution question." Never present control
traffic as Teams traffic.

## After the demo

- Deallocate the jump box.
- Leave the environment in place, or follow the runbook's teardown (step 17). If a Method 6B
  deployment reuses this environment, tear that down first.
