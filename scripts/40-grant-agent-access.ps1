#Requires -Version 7.0
<#
.SYNOPSIS
    Grants the test user group Foundry Agent Consumer so users can reach a Shared-scope agent
    from Teams and Microsoft 365 Copilot (BUILD-SPEC 8, BotServiceRbac).

.DESCRIPTION
    Run from inside the VNet (jump box, VPN or ExpressRoute); the script first checks it can
    reach the project endpoint.

    Assigns Foundry Agent Consumer (role ID eed3b665-ab3a-47b6-8f48-c9382fb1dad6, the
    least-privilege role for agent endpoint access) to TEST_USER_GROUP_ID:
    - at project scope (default), or
    - at agent scope with -Agent. The scope is
      <project resource ID>/agents/<agentName> ("Role-based access control for Microsoft
      Foundry", Microsoft Learn).

    Idempotent: skips an assignment that already exists. -Remove deletes it instead (used by
    teardown). The assignment description is foundry-m365-demo:<environment name>.

.PARAMETER Agent
    Grant at the scope of this agent only. Omit for project scope.

.PARAMETER GroupId
    Entra group object ID. Defaults to TEST_USER_GROUP_ID from the azd environment.

.PARAMETER Remove
    Remove the assignment instead of creating it.

.PARAMETER Environment
    azd environment name. Defaults to the selected azd environment.

.EXAMPLE
    ./scripts/40-grant-agent-access.ps1
    ./scripts/40-grant-agent-access.ps1 -Agent demo-prompt-agent
#>
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSAvoidUsingWriteHost', '', Justification = 'Interactive script with console output.')]
[CmdletBinding()]
param(
    [string]$Agent,
    [string]$GroupId,
    [switch]$Remove,
    [string]$Environment
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'lib/FoundryScripts.psm1') -Force

$FoundryAgentConsumerRoleId = 'eed3b665-ab3a-47b6-8f48-c9382fb1dad6'
$GuidPattern = '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'

# azd environment values (BUILD-SPEC Appendix A: never hard-code IDs).
$values = Get-AzdEnvironment -Environment $Environment
Assert-AzdValue -Values $values -Name 'FOUNDRY_PROJECT_ENDPOINT', 'FOUNDRY_PROJECT_ID', 'AZURE_ENV_NAME'
if (-not $GroupId) { $GroupId = [string]$values['TEST_USER_GROUP_ID'] }
if ($GroupId -notmatch $GuidPattern) {
    throw 'TEST_USER_GROUP_ID is not set to an Entra group object ID. Run: azd env set TEST_USER_GROUP_ID <group object ID>'
}

# Reachability check (and agent check for agent scope) against the private project endpoint.
$path = if ($Agent) { "/agents/$([uri]::EscapeDataString($Agent))" } else { '/agents' }
$response = Invoke-ProjectRequest -Endpoint ([string]$values['FOUNDRY_PROJECT_ENDPOINT']) -Path $path
if ($Agent -and $response.StatusCode -eq 404) { throw "Agent '$Agent' doesn't exist in the project." }
if ($response.StatusCode -ge 400) { throw "Project endpoint check failed with HTTP $($response.StatusCode)." }

$scope = [string]$values['FOUNDRY_PROJECT_ID']
if ($Agent) { $scope = "$scope/agents/$Agent" }
$scopeLabel = if ($Agent) { "agent $Agent" } else { 'the project' }
$description = "foundry-m365-demo:$($values['AZURE_ENV_NAME'])"

$existing = Invoke-Az @('role', 'assignment', 'list', '--scope', $scope, '--assignee', $GroupId, '--role', $FoundryAgentConsumerRoleId, '--query', '[].id', '--output', 'json') | ConvertFrom-Json
$existing = @($existing | Where-Object { $_ })

if ($Remove) {
    if ($existing.Count -eq 0) {
        Write-Host "No change: group $GroupId has no Foundry Agent Consumer assignment on $scopeLabel."
        exit 0
    }
    Invoke-Az (@('role', 'assignment', 'delete', '--ids') + $existing) | Out-Null
    Write-Host "Removed Foundry Agent Consumer for group $GroupId on $scopeLabel."
    exit 0
}

if ($existing.Count -gt 0) {
    Write-Host "No change: group $GroupId already has Foundry Agent Consumer on $scopeLabel."
    exit 0
}
Invoke-Az @('role', 'assignment', 'create', '--assignee-object-id', $GroupId, '--assignee-principal-type', 'Group',
    '--role', $FoundryAgentConsumerRoleId, '--scope', $scope, '--description', $description) | Out-Null
Write-Host "Granted Foundry Agent Consumer to group $GroupId on $scopeLabel. Role assignments can take a few minutes to apply."
