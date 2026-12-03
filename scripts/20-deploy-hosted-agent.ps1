#Requires -Version 7.0
<#
.SYNOPSIS
    Deploys the hosted agent as a source-code version (BUILD-SPEC 7.2).

.DESCRIPTION
    Run from inside the VNet (jump box, VPN or ExpressRoute): the project endpoint is private.
    Needs Python 3.11 with scripts/requirements.txt.

    1. Checks it can reach the project endpoint.
    2. Runs scripts/lib/hosted_agent.py, which zips agents/hosted-agent/src and requirements.txt
       deterministically and creates a version with the azure-ai-projects SDK
       (create_version_from_code; the service installs the dependencies) only when the code or
       agent.yaml changed. It waits for the version to become active, opens and closes a test
       session to prove it starts, and prints the agent name, version and agent identity object
       ID.

    Deviations from BUILD-SPEC 7.2, approved in M5 (see infra/foundry/SOURCE.md):
    - Not `azd deploy`: the azure.ai.agents extension creates an Azure Bot and Teams channel for
      every Activity-protocol agent, and Method 2 publishing doesn't use one.
    - Source code, not a Docker image in the private registry: image versions pulled from
      template 19's private registry never started a session (agent_version_failed). The
      Dockerfile in agents/hosted-agent is kept for local runs only.

    Next: scripts/25-grant-agent-identity-telemetry.ps1, then scripts/30-publish-agent.py.

.PARAMETER Python
    Python executable. Defaults to python3, then python.

.PARAMETER Environment
    azd environment name. Defaults to the selected azd environment.

.EXAMPLE
    ./scripts/20-deploy-hosted-agent.ps1
#>
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSAvoidUsingWriteHost', '', Justification = 'Interactive script with console output.')]
[CmdletBinding()]
param(
    [string]$Python,
    [string]$Environment
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'lib/FoundryScripts.psm1') -Force

$values = Get-AzdEnvironment -Environment $Environment
Assert-AzdValue -Values $values -Name 'FOUNDRY_PROJECT_ENDPOINT', 'FOUNDRY_HOSTED_AGENT_MODEL_DEPLOYMENT_NAME'
$response = Invoke-ProjectRequest -Endpoint ([string]$values['FOUNDRY_PROJECT_ENDPOINT'])
if ($response.StatusCode -ge 400) { throw "Project endpoint check failed with HTTP $($response.StatusCode)." }

if (-not $Python) {
    $Python = @('python3', 'python') | Where-Object { Get-Command $_ -ErrorAction SilentlyContinue } | Select-Object -First 1
    if (-not $Python) { throw 'Python 3.11 is required. Install it, then: pip install -r scripts/requirements.txt' }
}

$pyArgs = @(Join-Path $PSScriptRoot 'lib/hosted_agent.py')
if ($Environment) { $pyArgs += @('--environment', $Environment) }
& $Python @pyArgs
if ($LASTEXITCODE -ne 0) { throw "Deploying the hosted agent failed (exit code $LASTEXITCODE)." }
Write-Host 'Next: ./scripts/25-grant-agent-identity-telemetry.ps1, then publish with scripts/30-publish-agent.py.'
