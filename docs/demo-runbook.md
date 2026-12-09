# Demo runbook

Step-by-step version of [BUILD-SPEC section 12](BUILD-SPEC.md#12-demo-runbook-and-test-plan).
Commands are PowerShell 7 unless marked bash. "Laptop" means any machine with the tools; "jump
box" means inside the VNet (jump box, VPN or ExpressRoute), because the Foundry project endpoint
is private. Every script reads its settings from `azd env get-values` and prints what it changed;
rerunning a script is safe. To have GitHub Copilot run these steps with you, type `/build-demo`
in chat (README, "Build it with GitHub Copilot"). To present the finished demo, see
[how-to-demo.md](how-to-demo.md).

## 1. Before you start

| Need | Who | Notes |
|---|---|---|
| Owner on the target resource group (or Contributor + User Access Administrator) | Operator | Registering resource providers needs subscription rights |
| An existing resource group | Operator | The demo deploys into it and never deletes it |
| Subscription and test users in the same Entra tenant | Operator | `00-check-prereqs.ps1` checks it |
| Privileged Role Administrator or Global Administrator | Entra admin | One time: Graph `AuditLogsQuery.Read.All` for the collector (step 3) |
| Microsoft 365 admin | M365 admin | Only for the optional Tenant-scope publish (step 16) |
| Three test users with Teams and Microsoft 365 Copilot (or Copilot Chat with agents allowed) | Operator | Put them in an Entra group (`TEST_USER_GROUP_ID`) and in `env/test-users.json` |
| Tools on the laptop | Operator | Azure CLI, azd 1.37 or later, PowerShell 7, Python 3.11, Bicep |

Laptop setup (once):

```powershell
python -m venv .venv; ./.venv/Scripts/Activate.ps1      # bash: source .venv/bin/activate
pip install -r scripts/requirements.txt
```

## 2. Steps

### Step 1: Set the deployment target and check prerequisites (laptop)

```powershell
az login; azd auth login
azd env new <env-name>
azd env set AZURE_SUBSCRIPTION_ID <subscription GUID>
azd env set AZURE_RESOURCE_GROUP <existing resource group>
azd env set AZURE_LOCATION eastus          # must be on the template's allowed list
azd env set JUMPBOX_LOCATION eastus2       # optional: a region with VM capacity
azd env set JUMPBOX_SSH_PUBLIC_KEY (Get-Content ~/.ssh/fmpc-jumpbox.pub -Raw)
azd env set OPERATOR_PRINCIPAL_IDS '["<your Entra object ID>"]'
az account set --subscription <subscription GUID>
./scripts/00-check-prereqs.ps1             # must end with "Ready for azd provision"
```

Create the SSH key first if you don't have one: `ssh-keygen -t ed25519 -f ~/.ssh/fmpc-jumpbox`.
If you aren't a directory admin, also run `azd env set USE_GRAPH_BICEP_EXTENSION false` (step 3
then uses the script).

### Step 2: Provision (laptop, about 10 minutes the first time)

```powershell
azd provision
```

This deploys everything in [architecture.md](architecture.md), including both model deployments
(gpt-4.1 and gpt-6.2-sol), the workbook and the KQL functions. The `postprovision` hook runs
`scripts/07-protect-trace-content.ps1`, which links the trace content filter and protects
`AppGenAIContent`. If `azd provision` can't sign in (for example with a conditional access
policy), use `azd config set auth.useAzCliAuth true`, rerun, then
`azd config unset auth.useAzCliAuth`.

Check: `az cognitiveservices account show -g <rg> -n (azd env get-value FOUNDRY_ACCOUNT_NAME) --query properties.publicNetworkAccess -o tsv` prints `Disabled`.

### Step 3: Graph permissions for the collector (laptop, Entra admin)

Skip if `USE_GRAPH_BICEP_EXTENSION` is true and the admin ran step 2. Otherwise an admin runs:

```powershell
./scripts/05-grant-graph-permissions.ps1     # defaults to COLLECTOR_PRINCIPAL_ID from the azd environment
```

Then deploy the collector code: `azd deploy collector`.

### Step 4: Connect to the jump box (Bastion)

In the Azure portal, open the VM (`azd env get-value JUMPBOX_VM_NAME`), choose **Connect >
Bastion**, user `azureuser`, authentication **SSH Private Key from Local File**, and pick
`~/.ssh/fmpc-jumpbox`. Then, on the jump box (bash):

```bash
git clone https://github.com/<owner>/foundry-m365-chargeback.git && cd foundry-m365-chargeback
python3.11 -m venv ~/.venv/fmpc && source ~/.venv/fmpc/bin/activate
pip install -r scripts/requirements.txt
az login --use-device-code && azd auth login --use-device-code
azd env new <env-name>
azd env set AZURE_SUBSCRIPTION_ID <subscription GUID>
azd env set AZURE_RESOURCE_GROUP <existing resource group>
azd env set AZURE_LOCATION eastus
azd env refresh
```

The VM's own managed identity has no Foundry roles; the scripts deliberately use your sign-in.

### Step 5: Create the prompt agent (jump box)

```bash
python scripts/10-create-prompt-agent.py
```

### Step 6: Deploy the hosted agent and grant its identity (jump box)

```bash
pwsh ./scripts/20-deploy-hosted-agent.ps1          # source-code version on gpt-6.2-sol; waits until active
pwsh ./scripts/25-grant-agent-identity-telemetry.ps1
```

### Step 6b (optional): mock tool (M11)

Turn on the mock Snowflake MCP server (synthetic data only), provision, build its image, then
recreate both agents so they get the MCP tool:

```powershell
azd env set DEPLOY_MOCK_TOOLS true
azd provision                                         # laptop: Container Apps environment + placeholder app
```

```bash
pwsh ./scripts/15-deploy-mock-tools.ps1               # jump box: builds, pushes, updates the app
python scripts/10-create-prompt-agent.py              # new version with the snowflake_mock MCP tool
pwsh ./scripts/20-deploy-hosted-agent.ps1             # new version that sends x-chargeback-* headers per request
```

Docker on the jump box needs the registry's private endpoint, so the build runs there. If you
can't run `az containerapp` on the jump box, split it: `15-deploy-mock-tools.ps1 -SkipUpdate`
on the jump box, then `15-deploy-mock-tools.ps1 -SkipBuild -Image <printed image>` on the laptop.

### Step 6c (optional): APIM tool gateway (M12, needs step 6b)

```powershell
azd env set DEPLOY_TOOL_GATEWAY true
azd env set APIM_PUBLISHER_EMAIL <your email>         # required by APIM; stays in the azd environment
azd provision                                         # about 40 minutes: APIM takes about 30
```

`MOCK_MCP_URL` now points at `https://<apim>.azure-api.net/snowflake-mcp/mcp`. Rerun scripts 10
and 20 on the jump box (step 6b's last two commands) so both agents call the tool through APIM.
APIM Developer bills by the hour: `99-teardown.ps1 -Component ToolGateway` removes it between demos.

### Step 7: Smoke tests

| # | How | Pass when |
|---|---|---|
| S1 | From the laptop: `python scripts/10-create-prompt-agent.py`. From the jump box: the same | The laptop gets "Run this from inside the VNet"; the jump box succeeds |
| S2 | After steps 8 and 9, a test user asks each agent a question in Teams and in Microsoft 365 Copilot | Both agents answer on both hosts |
| S3 | `python tests/kql/run_kql_tests.py --smoke` from the laptop, 15 minutes after a test message | C3 spans for both agents and a C4 span for the hosted agent (see [telemetry-walkthrough.md](telemetry-walkthrough.md)) |
| S4 (M11/M12) | `python scripts/75-probe-tools.py --since <now> --check-network` from the laptop and from the jump box | The laptop prints "not reachable"; the jump box prints "reachable (HTTP 200, session yes)" for `MOCK_MCP_URL` (the mock, or APIM with M12) |

### Step 8: Publish both agents at Shared scope (jump box)

```bash
python scripts/30-publish-agent.py --agent demo-prompt-agent --scope Shared \
  --display-name "Demo data assistant" --cost-center <cost center> --owner "<owner>"
python scripts/30-publish-agent.py --agent demo-hosted-agent --scope Shared \
  --display-name "Demo hosted assistant" --cost-center <cost center> --owner "<owner>"
```

Set the publisher values once first (`azd env set PUBLISH_DEVELOPER_NAME …`,
`PUBLISH_DEVELOPER_URL`, `PUBLISH_PRIVACY_URL`, `PUBLISH_TERMS_URL`). The script also uploads
an `AgentCatalog_CL` row with the cost center, which chargeback uses for unattributed usage.

### Step 9: Grant test users access (jump box)

```bash
azd env set TEST_USER_GROUP_ID <Entra group object ID>
pwsh ./scripts/40-grant-agent-access.ps1
```

### Step 10: Load reference data (laptop)

1. Prices: copy `config/model-pricing.json` to `config/model-pricing.local.json` (git-ignored)
   and fill in every price for `gpt-4.1` and `gpt-6.2-sol` from your rate card or the Azure
   retail prices for your region. For gpt-6.2-sol, also set `longContext.thresholdInputTokens`
   from the Azure OpenAI pricing page; until then every call is priced at the short-context rates.
2. Cost centers: copy `config/cost-centers.example.json` to `config/cost-centers.json` and list
   the test users (object ID and UPN) with their cost centers.
3. Testers: copy `env/test-users.example.json` to `env/test-users.json` with the three testers.

```powershell
python scripts/50-load-reference-data.py
```

It refuses to load while any price is null.

### Step 11: Run the scripted conversations (Teams and Copilot)

Note the UTC start time. Testers follow [tests/test-plan.csv](../tests/test-plan.csv): one
message per row, at the row's slot relative to the first slot (5 minutes apart). In burst slots,
all three testers send within the same minute. Rows with `tool=true` only apply with M11.
Testers write any missed slot in the `notes` column.

### Step 12 (optional): control traffic (jump box)

```bash
python scripts/60-direct-control-calls.py --count 2
```

Sends direct calls through `AzureRbac`: Responses to the prompt agent and one message Activity
(channel `control`) to the hosted agent. Use them to compare traces with channel traffic, or to
generate usage on both models without licensed users.

### Step 13: Wait for data

Traces arrive in minutes. Audit records take hours (test T1 measures it); the collector runs
hourly.

### Step 14: Run the probes and write the findings (laptop)

```powershell
python scripts/70-probe-attribution.py --since <UTC start from step 11>
```

Writes `out/attribution-findings.md`: a result for T1–T7, R1 and R2 and the decision from
BUILD-SPEC 12.4. INCONCLUSIVE means the window had no data for that test; rerun after the audit
delay. Use the `skewSec` and `windowSec` that T3 suggests in step 15.

### Step 14b (optional): tool probes (M11/M12)

```powershell
python scripts/75-probe-tools.py --since <UTC start from step 11>
```

Adds T8 (tool slots vs `chargeback.tool.call` spans), T9 (the `UserSource` mix: `header` for the hosted
agent, `none` for the prompt agent) and R3 (with M12: every mock call matched to an APIM request,
and an APIM trace record per call) to the findings report. Without licensed testers, generate
tool traffic with step 12 and a data question:
`python scripts/60-direct-control-calls.py --count 2 --question "Using the snowflake_mock tool, which region had the most contacts?"`.

### Step 15: Show the workbook and export (portal and laptop)

Open **Monitor > Workbooks > Foundry M365 chargeback (<env-name>)** in the resource group. Tabs:
Overview, Showback, Chargeback (with PTU allocation and Export to Excel), Attribution quality,
Audit activity, Tool calls, Trace explorer. Then export a month for FinOps:

```powershell
python scripts/80-export-chargeback.py --month 2026-12 --window-sec 120 --skew-sec 0
```

It writes `out/chargeback-2026-12.csv` and exits 1 if the export doesn't match showback (check
R2).

### Step 16 (optional): Tenant scope and C2

From the jump box, republish one agent at Tenant scope with a new app version:

```bash
python scripts/30-publish-agent.py --agent demo-prompt-agent --scope Tenant --app-version 1.0.1 \
  --display-name "Demo data assistant" --cost-center <cost center> --owner "<owner>"
```

Then a Microsoft 365 admin approves it. After a few days, export the Agents usage report
(**Reports > Usage > Microsoft Copilot > Agents**, "Users and agent details" table) and import it:

```powershell
python scripts/51-import-agents-usage-csv.py --file <export>.csv --report-period 30
```

### Step 17: Tear down (laptop)

1. Remove the published agents from Microsoft 365: Shared scope with
   `pwsh ./scripts/40-grant-agent-access.ps1 -Remove` (jump box); Tenant scope in the admin center.
2. Review, then delete:

```powershell
./scripts/99-teardown.ps1 -WhatIf     # lists what goes and what stays; deletes nothing
./scripts/99-teardown.ps1             # asks you to type the environment name
```

It deletes only resources tagged with this azd environment (plus the alert rule and Event Grid
topics Azure created for them), purges the Foundry account, force-deletes the workspace, retries
the VNet while the agent subnet is released (up to about 20 minutes), and deletes `out/`. The
resource group stays. Between demos, `-Component ToolGateway` or `-Component MockTools` deletes
just the M12 or M11 resources. Set `DEPLOY_TOOL_GATEWAY` or `DEPLOY_MOCK_TOOLS` to `false` first
(and rerun scripts 10 and 20), or the next `azd provision` recreates them.

## 3. Troubleshooting seen while building the demo

| Symptom | Cause | Fix |
|---|---|---|
| A script on the laptop exits with "Run this from inside the VNet" | The project endpoint is private | Run it on the jump box |
| 403 from the project on the jump box | `DefaultAzureCredential` picked the VM's managed identity | The scripts exclude it; sign in with `az login` |
| Script 05 fails with "needs Privileged Role Administrator" | Not a directory admin | Ask an Entra admin to run it |
| Hosted agent control call returns 403 "Activity serviceUrl is not allowed" or "requires a valid Entra tenant id" | Synthetic Activity without a Bot Framework `serviceUrl` or tenant ID | Use script 60, which sets both |
| Hosted agent control call returns 500 `internal_error`, but a `chargeback.turn` span appears | The container was cold-starting; the turn still ran | Nothing to do. Script 60 doesn't retry hosted calls, because a retry would run and charge a second turn |
| gpt-6.2-sol C4 spans show 0 tokens | The Responses API returns usage 0 for that model | Nothing to do: `fn_ModelUsage` takes the counts from the C3 span |
| Hosted agent image version never starts (`agent_version_failed`) | Image from the private registry | Script 20 deploys source code instead |
| A provision fails on a policy | Subscription policy (for example storage public access) | `00-check-prereqs.ps1` lists the assignments; the templates already keep storage private |
| Prompt agent control call returns 400 `tool_user_error` with M12 | APIM returned 500: a `trace` policy metadata value was empty (`ExpressionValueValidationFailure` in `AppExceptions`) | Fixed in `apim/policies/mcp-tool-gateway.xml` (missing values become `none`); provision again to apply it |
| Script 15 can't push from the laptop | The registry only has a private endpoint | Build on the jump box (`-SkipUpdate`), update from the laptop (`-SkipBuild -Image`) |
| `ApiManagementGatewayLogs` stays empty with M12 | The diagnostic setting alone isn't enough: APIM also needs the `azuremonitor` logger and diagnostic, which the portal creates but ARM doesn't | `tool-gateway.bicep` creates both; `fn_ToolCalls` also matches APIM's Application Insights request telemetry |
| `azd provision` fails with `ServiceLocked` ("API Service … is transitioning") | APIM is busy with a platform update (for example scheduled maintenance on a new instance; the activity log shows `SCHEDULEDMAINTENANCE/ACTION`) | Wait until `az apim show --query provisioningState` is `Succeeded` and the management API answers, then provision again |
| The mock goes back to an older image after a provision | `MOCK_MCP_IMAGE` was set while another `azd provision` was running; azd saved its own copy of the environment when it finished | Don't change the azd environment during a provision. Rerun `15-deploy-mock-tools.ps1 -SkipBuild -Image <image>` |
