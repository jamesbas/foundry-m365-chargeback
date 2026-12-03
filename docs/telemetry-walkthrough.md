# Telemetry walkthrough

One query per capture point, with the output it gave in the demo environment (December 2026,
control traffic only: no licensed Teams or Copilot testers and no audit data yet). Run the queries
in the Log Analytics workspace (`LOG_ANALYTICS_WORKSPACE_NAME`), not in Application Insights:
the saved functions use the workspace table names (`AppDependencies`, `AppRequests`,
`AppTraces`) and the `Properties` column (BUILD-SPEC 9.1). Query access to the workspace is
open, so this works from a laptop.

Set the range once and reuse it:

```kusto
let s = datetime(2026-12-01); let e = datetime(2027-01-01);
```

Every function is described in [BUILD-SPEC section 10](BUILD-SPEC.md#10-kql-functions-and-attribution-logic)
and has a fixture test in `tests/kql/`.

## C1: Purview audit (`CopilotAudit_CL`)

Who used which published agent, and when. Written by the audit collector Function every hour.

```kusto
fn_AuditInteractions(s, e)
| summarize Records = count() by Operation, RecordType, AppHost, FoundryAgentName, MatchedOn
```

**Expected:** one row per operation (`CopilotInteraction` or `ConnectedAIAppInteraction`) and
host (Teams, BizChat and so on), with `FoundryAgentName` filled in when the audit `AgentId` (or
the GUID inside it) matches a catalog key, and `MatchedOn` naming that key (test T1).
**Demo result:** no rows. The collector runs, but its Graph `AuditLogsQuery.Read.All`
permission needs a Privileged Role Administrator or Global Administrator, and there's no
licensed Teams or Copilot traffic yet.

## C2: Agents usage report (`AgentsUsageReport_CL`, optional)

Imported by hand with `scripts/51-import-agents-usage-csv.py`.

```kusto
AgentsUsageReport_CL
| summarize Responses = sum(ActivityCount), Users = dcount(UserUpn) by AgentName
```

**Expected:** one row per agent from the report's "Users and agent details" table.
**Demo result:** no rows (needs a Copilot-licensed tenant and an admin export).

## C3: Foundry server-side traces

Spans that Foundry writes for every agent once the project's Application Insights connection
exists. Token counts are on the `chat` spans only (validation item V3).

```kusto
fn_FoundrySpans
| where TimeGenerated between (s .. e) and Source == "C3"
| summarize Spans = count(), InputTokens = sum(InputTokens), OutputTokens = sum(OutputTokens),
    CachedInputTokens = sum(CachedInputTokens) by AgentName, OpName, Model
```

**Demo result:**

| AgentName | OpName | Model | Spans | InputTokens | OutputTokens | CachedInputTokens |
|---|---|---|---|---|---|---|
| demo-hosted-agent | chat | gpt-4.1-2025-04-14 | 4 | 66 | 136 | 0 |
| demo-hosted-agent | chat | gpt-6.2-sol-2026-11-17 | 4 | 68 | 168 | 0 |
| demo-prompt-agent | chat | gpt-4.1-2025-04-14 | 3 | 477 | 89 | 220 |
| m2-trace-test | chat | gpt-4.1-2025-04-14 | 3 | 69 | 18 | 0 |

No C3 attribute carried the caller's ID in these direct calls (test T2).

## C4: Hosted-agent `chargeback.turn` spans (Fix 2)

Written by the hosted agent's own code, with the caller's IDs next to the token counts.

```kusto
fn_FoundrySpans
| where TimeGenerated between (s .. e) and Source == "C4"
| summarize Spans = count(), WithObjectId = countif(isnotempty(UserOid)),
    WithPlatformId = countif(isnotempty(PlatformUserId)), InputTokens = sum(InputTokens),
    OutputTokens = sum(OutputTokens) by AgentName, Model, ChannelId
```

**Demo result:**

| AgentName | Model | ChannelId | Spans | WithObjectId | WithPlatformId | InputTokens | OutputTokens |
|---|---|---|---|---|---|---|---|
| demo-hosted-agent | gpt-4.1 | test | 4 | 4 | 4 | 66 | 136 |
| demo-hosted-agent | gpt-6.2-sol | control | 4 | 4 | 4 | 0 | 0 |

The gpt-6.2-sol spans show 0 tokens because the Responses API returns `usage` with every count
at 0 for that model. The matching C3 `chat` spans have the real counts, and `fn_ModelUsage`
uses them (next query). Channels `test` (M5) and `control` (script 60) are synthetic control
traffic; Teams and Copilot traffic shows `msteams` and the Copilot channel instead.

## R1: every model call counted once (`fn_ModelUsage`)

A hosted-agent call produces both a C3 and a C4 span with the same `gen_ai.response.id`. The
function keeps one row per call: the C4 row (it carries the user) with the larger token counts.

```kusto
fn_ModelUsage(s, e)
| summarize ModelCalls = count(), InputTokens = sum(InputTokens), OutputTokens = sum(OutputTokens)
    by AgentName, Source, TokensFrom
```

**Demo result:**

| AgentName | Source | TokensFrom | ModelCalls | InputTokens | OutputTokens |
|---|---|---|---|---|---|
| demo-hosted-agent | C4 | C4 | 4 | 66 | 136 |
| demo-hosted-agent | C4 | C3 | 4 | 68 | 168 |
| demo-prompt-agent | C3 | C3 | 3 | 477 | 89 |
| m2-trace-test | C3 | C3 | 3 | 69 | 18 |

## C6: tool calls (M11/M12, optional)

```kusto
fn_ToolCalls(s, e)
| summarize Calls = count(), ViaGateway = countif(ViaGateway) by AgentName, Tool, UserSource
```

**Demo result** (control traffic from script 60 through the APIM tool gateway, December 3, 2026):

| AgentName | Tool | UserSource | Calls | ViaGateway |
|---|---|---|---|---|
| demo-hosted-agent | cortex_analyst_query | header | 4 | 4 |
| demo-hosted-agent | list_tables | header | 2 | 2 |
| demo-hosted-agent | sql_execute | header | 3 | 3 |
| demo-prompt-agent | cortex_analyst_query | none | 9 | 9 |
| demo-prompt-agent | list_tables | none | 3 | 3 |

The hosted agent sends the caller's object ID per request (`header`); the prompt agent's MCP
headers are static, so its calls only carry the agent name (`none`). The same calls from APIM's
side (`TraceRecords` holds the gateway policy's trace record):

```kusto
ApiManagementGatewayLogs
| where TimeGenerated between (s .. e) and array_length(TraceRecords) > 0
| extend m = TraceRecords[0].metadata
| summarize Calls = count() by Agent = tostring(m["chargeback.agent.name"]), Tool = tostring(m["mcp.tool.name"]),
    UserSet = tostring(m["chargeback.user.aad_object_id"]) != "none"
```

| Agent | Tool | UserSet | Calls |
|---|---|---|---|
| demo-hosted-agent | cortex_analyst_query | true | 4 |
| demo-hosted-agent | list_tables | true | 2 |
| demo-hosted-agent | sql_execute | true | 3 |
| demo-prompt-agent | cortex_analyst_query | false | 9 |
| demo-prompt-agent | list_tables | false | 3 |

21 tool calls on both sides. Each mock span joins its gateway row on the request ID
(`chargeback.apim.request_id` = `CorrelationId`).

## Showback and chargeback

```kusto
fn_Showback(s, e)
| summarize ModelCalls = sum(ModelCalls), TotalTokens = sum(TotalTokens), Cost = round(sum(Cost), 6)
    by AgentName, Model
```

| AgentName | Model | ModelCalls | TotalTokens | Cost (USD) |
|---|---|---|---|---|
| demo-hosted-agent | gpt-4.1-2025-04-14 | 4 | 202 | 0.00122 |
| demo-hosted-agent | gpt-6.2-sol-2026-11-17 | 4 | 236 | 0.001816 |
| demo-prompt-agent | gpt-4.1-2025-04-14 | 3 | 566 | 0.001336 |
| m2-trace-test | gpt-4.1-2025-04-14 | 3 | 87 | 0.000282 |

Costs use the retail list prices in the git-ignored `config/model-pricing.local.json`
(gpt-4.1: $2.00 input, $0.50 cached, $8.00 output per 1M tokens; gpt-6.2-sol: $2.00, $0.10,
$10.00). Check one by hand: 68 × 2 / 1M + 168 × 10 / 1M = 0.001816.

```kusto
fn_Chargeback(s, e, 120, 0)
| summarize ModelCalls = sum(ModelCalls), TotalTokens = sum(TotalTokens), Cost = round(sum(Cost), 6)
    by CostCenter, AgentName, Model, AttributionMethod, Confidence
```

| CostCenter | AgentName | Model | AttributionMethod | Confidence | ModelCalls | TotalTokens | Cost |
|---|---|---|---|---|---|---|---|
| demo-cc-001 | demo-hosted-agent | gpt-4.1-2025-04-14 | Fix2-aadObjectId | high | 4 | 202 | 0.00122 |
| demo-cc-001 | demo-hosted-agent | gpt-6.2-sol-2026-11-17 | Fix2-aadObjectId | high | 4 | 236 | 0.001816 |
| demo-cc-001 | demo-prompt-agent | gpt-4.1-2025-04-14 | Unattributed | none | 3 | 566 | 0.001336 |
| unassigned | m2-trace-test | gpt-4.1-2025-04-14 | Unattributed | none | 3 | 87 | 0.000282 |

Unattributed rows go to the agent owner's cost center from the catalog (`demo-cc-001`), or to
`unassigned` when the agent isn't in the catalog. The totals equal showback (check R2):
`scripts/80-export-chargeback.py` checks this on every export.

```kusto
fn_AttributionCoverage(s, e, 120, 0)
```

| AttributionMethod | Confidence | Tokens | Cost | TokenShare | CostShare |
|---|---|---|---|---|---|
| Unattributed | none | 653 | 0.001618 | 0.599 | 0.348 |
| Fix2-aadObjectId | high | 438 | 0.003036 | 0.401 | 0.652 |

The prompt agent's share stays unattributed until audit records (C1) arrive for Fix 3, or until
test T2 shows Fix 1 works.

## No message content

Prompt and reply text must never be readable in the trace tables (BUILD-SPEC 13).

```kusto
union AppDependencies, AppRequests, AppTraces
| where TimeGenerated > datetime(2026-12-03)
| summarize Rows = count(), WithMessageText = countif(isnotempty(Properties["gen_ai.input.messages"])
    or isnotempty(Properties["gen_ai.output.messages"]))
```

**Demo result:** 425 rows, 0 with message text (the trace content filter DCR strips them at
ingestion). `AppGenAIContent | count` returns 0 for anyone without Privileged Monitoring Data
Reader, because `scripts/07-protect-trace-content.ps1` makes it a protected table.
