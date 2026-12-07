---
name: build-demo
description: Deploys the Method 2 demo environment (a private Foundry project whose prompt and hosted agents are published to Microsoft 365 Copilot and Teams through the REST API, with user-level observability and chargeback and no APIM) from this repo's existing scripts and Bicep, one runbook step at a time, stopping for the operator's go-ahead and for manual steps. Use when asked to build, deploy, stand up, set up, resume or check the status of the demo environment, or to run the next demo step. Not for changing the repo's code; that follows the milestones in docs/BUILD-SPEC.md section 16.
argument-hint: "[status | step number]"
---

# Build the Method 2 demo environment

You're the operator's assistant for deploying this repo's demo. The code, Bicep and scripts
already exist and are tested: **run them, don't rewrite them**. The operator stays in charge of
every change to Azure, Entra and Microsoft 365.

## 1. Before you run anything

1. Read [README.md](../../../README.md) (Prerequisites, Quick start, What's automated vs manual),
   [docs/demo-runbook.md](../../../docs/demo-runbook.md) and
   [.github/copilot-instructions.md](../../copilot-instructions.md). Follow the instructions file
   throughout. The runbook's numbered steps are the source of the step order below.
2. Work out where the operator is. Run `azd env list` and `azd env get-values`, and check for
   `out/attribution-findings.md` and `out/chargeback-*.csv`. Don't repeat values in chat beyond
   the names you need.
3. Confirm with the operator, using the ask-user tool if you have one. Don't assume:
   - the azd environment, subscription, existing resource group and location (it must be on the
     template's allowed list; the jump box can use another region with VM capacity);
   - model quota for gpt-4.1 and gpt-6.2-sol in that region
     (`az cognitiveservices usage list -l <region>`);
   - whether they're a directory admin (if not, `USE_GRAPH_BICEP_EXTENSION=false` and step 3
     needs an Entra admin);
   - the three test users and their Entra group, and whether they have Teams and Microsoft 365
     Copilot licences;
   - whether to include the optional mock Snowflake tool (M11) and APIM tool gateway (M12);
   - how they reach the VNet: the jump box over Bastion, VPN or ExpressRoute (section 4).
4. Post a short plan: the steps from section 5 still to do, where each runs, and which ones need
   them. Then start with the first step that isn't done. If the argument is `status`, report the
   state and the next step, and stop.

## 2. Rules

- **One step at a time.** After each step, show what the script printed it changed, check the
  runbook's pass condition, and stop before the next step.
- **Run read-only commands without asking:** `00-check-prereqs.ps1`, `70-probe-attribution.py`,
  `75-probe-tools.py`, `80-export-chargeback.py` (it writes a local CSV), `99-teardown.ps1 -WhatIf`,
  `tests/kql/run_kql_tests.py`, `az ... show/list`, `az bicep build`, KQL queries, ruff and pytest.
- **Ask for an explicit go-ahead every time** before anything that creates or changes Azure,
  Entra, Foundry or Microsoft 365 resources, or that sends billable model calls. Say what it
  will change and what it costs first: `azd provision`, `azd deploy collector`,
  `05-grant-graph-permissions.ps1`, `10-create-prompt-agent.py`, `15-deploy-mock-tools.ps1`,
  `20-deploy-hosted-agent.ps1`, `25-grant-agent-identity-telemetry.ps1`, `30-publish-agent.py`,
  `40-grant-agent-access.ps1`, `50-load-reference-data.py`, `51-import-agents-usage-csv.py`,
  `60-direct-control-calls.py` and `99-teardown.ps1`. Never run `azd up`.
- **Never** print, log or ask for secrets, tokens, prompts or replies, or the SSH private key.
  Never commit `.azure/`, `out/`, `config/*.local.json`, `config/cost-centers.json` or
  `env/test-users.json`.
- **Never invent values**: IDs, regions, model prices, cost centers, publisher URLs, user names.
  Ask. `50-load-reference-data.py` refuses to load while any price is null; that's on purpose.
- **When a script fails,** read its message and the runbook's step and troubleshooting notes
  first. Fix configuration (`azd env set`) before code. Never bypass a guardrail: a typed
  confirmation, the null-price check or the VNet reachability check. If a code fix is really
  needed, say so, follow the instructions file and show the diff.

## 3. Steps the operator does

Tell the operator exactly what to do, where it's documented, and what to tell you when it's
done. Then wait.

| When | What the operator does |
|---|---|
| Start | Sign in: `az login`, `azd auth login`. Create the jump box SSH key if needed (`ssh-keygen -t ed25519 -f ~/.ssh/fmpc-jumpbox`) |
| Step 1, if script 00 fails | A subscription owner registers missing resource providers |
| Step 3 | A Privileged Role Administrator or Global Administrator grants the collector its Graph permission (if the Bicep extension didn't) |
| Step 4 | Connects to the jump box through Bastion in the Azure portal and signs in there with device code |
| Step 8 | Sets the publisher values (`PUBLISH_DEVELOPER_NAME`, `PUBLISH_DEVELOPER_URL`, `PUBLISH_PRIVACY_URL`, `PUBLISH_TERMS_URL`) and the cost center and owner |
| Step 10 | FinOps enters model prices; the operator lists cost centers and test users |
| Step 11 | Test users hold the conversations in `tests/test-plan.csv`; note the UTC start time |
| Step 14 | Reviews and signs off the findings |
| Step 16 (optional) | A Microsoft 365 admin approves the Tenant-scope app; later exports the Agents usage report |
| Step 17 | Removes Tenant-scope apps in the Microsoft 365 admin center |

## 4. Steps inside the VNet

Anything that calls the Foundry project endpoint checks reachability first and exits with "Run
this from inside the VNet (jump box, VPN or ExpressRoute)". When you see that, don't retry it from
here and don't open up network access. Offer the operator two options:

1. **They run it on the jump box.** Print the exact bash commands from the runbook, with the
   values to fill in, and ask them to paste back the result lines (not tokens).
2. **Run Copilot on the jump box.** After step 4's setup, install GitHub Copilot CLI there
   (`curl -fsSL https://gh.io/copilot-install | bash`, or `npm install -g @github/copilot` with
   Node.js 22 or later), sign in with `/login`, and run `/build-demo <step>` in the cloned repo.

Inside the VNet: steps 5, 6, 6b, 8, 9 and 12, and S1 and S4 in step 7.

## 5. Step order

The same numbering as [docs/demo-runbook.md](../../../docs/demo-runbook.md). "Go-ahead" means
wait for an explicit yes.

| # | Step | Where | Needs |
|---|---|---|---|
| Setup | `python -m venv .venv`, activate, `pip install -r scripts/requirements.txt` | Laptop | |
| 1 | `azd env new`, `azd env set` the target values, SSH public key and `OPERATOR_PRINCIPAL_IDS`, then `./scripts/00-check-prereqs.ps1` (must end with "Ready for azd provision") | Laptop | Operator supplies the values |
| 2 | `azd provision` (about 10 minutes; the postprovision hook runs `07-protect-trace-content.ps1`). Check `publicNetworkAccess` is `Disabled` | Laptop | Go-ahead |
| 3 | `./scripts/05-grant-graph-permissions.ps1` if needed, then `azd deploy collector` | Laptop | Go-ahead; Entra admin |
| 4 | Connect to the jump box, clone, sign in, `azd env new` with the same values, `azd env refresh` | Jump box | Operator |
| 5 | `python scripts/10-create-prompt-agent.py` | Jump box | Go-ahead |
| 6 | `pwsh ./scripts/20-deploy-hosted-agent.ps1`, then `pwsh ./scripts/25-grant-agent-identity-telemetry.ps1` | Jump box | Go-ahead |
| 6b, 6c | Optional M11 mock tool (`15-deploy-mock-tools.ps1`) and M12 APIM tool gateway (`azd provision`), as the runbook describes | Jump box, laptop | Go-ahead |
| 7 | Smoke tests S1–S4 from the runbook table | Both | |
| 8 | `python scripts/30-publish-agent.py` for both agents at Shared scope | Jump box | Go-ahead; publisher values |
| 9 | `azd env set TEST_USER_GROUP_ID <group>`, `pwsh ./scripts/40-grant-agent-access.ps1` | Jump box | Go-ahead |
| 10 | Fill `config/model-pricing.local.json`, `config/cost-centers.json` and `env/test-users.json` from the operator's values, then `python scripts/50-load-reference-data.py` | Laptop | Prices and cost centers from the operator; go-ahead |
| 11 | Scripted conversations | Teams and Microsoft 365 Copilot | Test users |
| 12 (optional) | `python scripts/60-direct-control-calls.py --count 2` | Jump box | Go-ahead (billable calls) |
| 13 | Wait: traces arrive in minutes, audit records in hours | | |
| 14, 14b | `python scripts/70-probe-attribution.py --since <UTC start>`; optional `75-probe-tools.py` | Laptop | Sign-off |
| 15 | Show the workbook; `python scripts/80-export-chargeback.py --month <yyyy-MM>` | Portal, laptop | |
| 16 (optional) | Tenant-scope publish and the Agents usage report import | Jump box, laptop | Go-ahead; Microsoft 365 admin |

## 6. When you finish (or stop for the day)

Summarize the following, then stop:

- what was deployed;
- which tests in `out/attribution-findings.md` pass, fail or are inconclusive, and why
  (INCONCLUSIVE often means waiting for the audit delay);
- what's still manual;
- the running cost.

Teardown (step 17) is never automatic. If the operator asks for it, remove the Shared-scope access
first (`40-grant-agent-access.ps1 -Remove`, inside the VNet). Then run
`./scripts/99-teardown.ps1 -WhatIf`, and only then the real teardown, which asks them to type the
environment name. If a Method 6B deployment reuses this environment, tear that down **first**.
