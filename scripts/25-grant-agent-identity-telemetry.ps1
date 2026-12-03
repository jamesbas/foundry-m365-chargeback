#Requires -Version 7.0
<#
.SYNOPSIS
    Grants the hosted agent's identity Monitoring Metrics Publisher on Application Insights
    (BUILD-SPEC 6.3 and 7.2).

.DESCRIPTION
    Run from inside the VNet (jump box, VPN or ExpressRoute); the script reads the agent from the
    private project endpoint.

    Spans from the agent's own code (chargeback.turn) are exported with the agent identity.
    Application Insights has local auth disabled, so without this role they fail with Forbidden
    ("Configure Microsoft Entra authentication for Foundry Agent trace ingestion", Microsoft
    Learn).

    Reads the agent identity's object ID from the agent GET response
    (instance_identity.principal_id) and assigns Monitoring Metrics Publisher (role ID
    3913510d-42f4-4e42-8a64-420c390055eb) on APPLICATIONINSIGHTS_ID. Idempotent; -Remove deletes
    the assignment (used by teardown). The description is foundry-m365-demo:<environment name>.

.PARAMETER Agent
    Agent name. Defaults to the name in agents/hosted-agent/agent.yaml.

.PARAMETER Remove
    Remove the assignment instead of creating it.

.PARAMETER Environment
    azd environment name. Defaults to the selected azd environment.

.EXAMPLE
    ./scripts/25-grant-agent-identity-telemetry.ps1
#>
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSAvoidUsingWriteHost', '', Justification = 'Interactive script with console output.')]
[CmdletBinding()]
param(
    [string]$Agent,
    [switch]$Remove,
    [string]$Environment
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'lib/FoundryScripts.psm1') -Force

$MonitoringMetricsPublisherRoleId = '3913510d-42f4-4e42-8a64-420c390055eb'

$values = Get-AzdEnvironment -Environment $Environment
Assert-AzdValue -Values $values -Name 'FOUNDRY_PROJECT_ENDPOINT', 'APPLICATIONINSIGHTS_ID', 'AZURE_ENV_NAME'
if (-not $Agent) {
    $definition = Join-Path (Split-Path $PSScriptRoot -Parent) 'agents/hosted-agent/agent.yaml'
    $Agent = (Select-String -Path $definition -Pattern '^name:\s*(\S+)').Matches[0].Groups[1].Value
}

$response = Invoke-ProjectRequest -Endpoint ([string]$values['FOUNDRY_PROJECT_ENDPOINT']) -Path "/agents/$([uri]::EscapeDataString($Agent))"
if ($response.StatusCode -eq 404) { throw "Agent '$Agent' doesn't exist. Run ./scripts/20-deploy-hosted-agent.ps1 first." }
if ($response.StatusCode -ge 400) { throw "Reading agent '$Agent' failed with HTTP $($response.StatusCode)." }
$identity = ($response.Content | ConvertFrom-Json -AsHashtable)['instance_identity']
$principalId = if ($identity) { [string]$identity['principal_id'] } else { '' }
if (-not $principalId) { throw "Agent '$Agent' has no instance_identity.principal_id yet. Wait for the version to become active and retry." }

$scope = [string]$values['APPLICATIONINSIGHTS_ID']
$description = "foundry-m365-demo:$($values['AZURE_ENV_NAME'])"
$existing = Invoke-Az @('role', 'assignment', 'list', '--scope', $scope, '--assignee', $principalId, '--role', $MonitoringMetricsPublisherRoleId, '--query', '[].id', '--output', 'json') | ConvertFrom-Json
$existing = @($existing | Where-Object { $_ })

if ($Remove) {
    if ($existing.Count -eq 0) {
        Write-Host "No change: the identity of $Agent ($principalId) has no Monitoring Metrics Publisher assignment."
        exit 0
    }
    Invoke-Az (@('role', 'assignment', 'delete', '--ids') + $existing) | Out-Null
    Write-Host "Removed Monitoring Metrics Publisher for the identity of $Agent ($principalId)."
    exit 0
}

if ($existing.Count -gt 0) {
    Write-Host "No change: the identity of $Agent ($principalId) already has Monitoring Metrics Publisher on Application Insights."
    exit 0
}
Invoke-Az @('role', 'assignment', 'create', '--assignee-object-id', $principalId, '--assignee-principal-type', 'ServicePrincipal',
    '--role', $MonitoringMetricsPublisherRoleId, '--scope', $scope, '--description', $description) | Out-Null
Write-Host "Granted Monitoring Metrics Publisher on Application Insights to the identity of $Agent ($principalId). Role assignments can take a few minutes to apply."
