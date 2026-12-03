#Requires -Version 7.0
<#
.SYNOPSIS
    Deletes this azd environment's resources from the resource group. Never deletes the resource group.

.DESCRIPTION
    BUILD-SPEC section 14. Runs from anywhere (management plane only).

    1. Prints the manual Microsoft 365 steps (removing the published agents).
    2. Never calls `az group delete` or `azd down`: the resource group existed before the demo.
    3. Lists every resource in AZURE_RESOURCE_GROUP tagged azd-env-name = <environment>, plus the
       untagged resources Azure created for them (the Application Insights "Failure Anomalies"
       smart detector rule and Event Grid system topics on the storage accounts), found by what
       they point to. Everything else in the group is listed as left alone.
    4. Deletes in dependency order: apps and jump box; Foundry project, then account (purged);
       Standard-setup dependencies, private endpoints and DNS; Application Insights and the
       workspace (forced, no soft delete); network last, retrying the VNet with backoff.
    5. Removes role assignments left at resource-group scope with the description
       foundry-m365-demo:<environment>.
    6. Lists the tagged resources again and exits 1 if any remain.
    7. Deletes local out/ files (they can contain user IDs) unless -KeepLocalOutput.

.PARAMETER Component
    All (default), ToolGateway (M12: APIM, purged) or MockTools (M11: Container Apps and its
    private DNS zone). The partial modes delete only those, for example between demos.

.PARAMETER Force
    Skip the confirmation prompt (for CI).

.PARAMETER KeepLocalOutput
    Don't delete the files in out/.

.PARAMETER Environment
    azd environment name. Defaults to the selected azd environment.

.EXAMPLE
    ./scripts/99-teardown.ps1 -WhatIf
    Lists what would be deleted and what stays. Deletes nothing.

.EXAMPLE
    ./scripts/99-teardown.ps1 -Component ToolGateway
#>
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSAvoidUsingWriteHost', '', Justification = 'Interactive script with console output.')]
[CmdletBinding(SupportsShouldProcess, ConfirmImpact = 'High')]
param(
    [ValidateSet('All', 'ToolGateway', 'MockTools')][string]$Component = 'All',
    [switch]$Force,
    [switch]$KeepLocalOutput,
    [string]$Environment
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'lib/FoundryScripts.psm1') -Force

# Deletion order (BUILD-SPEC 14, step 4). Lower stages go first; types not listed go to stage 80,
# just before the network.
$StageByType = @{
    'microsoft.web/sites'                                 = 10
    'microsoft.insights/workbooks'                        = 10
    'microsoft.compute/virtualmachines'                   = 10
    'microsoft.network/bastionhosts'                      = 10
    'microsoft.apimanagement/service'                     = 10
    'microsoft.app/containerapps'                         = 10
    'microsoft.alertsmanagement/smartdetectoralertrules'  = 10
    'microsoft.eventgrid/systemtopics'                    = 10
    'microsoft.web/serverfarms'                           = 15
    'microsoft.compute/disks'                             = 15
    'microsoft.app/managedenvironments'                   = 15
    'microsoft.insights/datacollectionrules'              = 15
    'microsoft.insights/datacollectionendpoints'          = 16
    'microsoft.cognitiveservices/accounts/projects'       = 20
    'microsoft.cognitiveservices/accounts'                = 25
    'microsoft.documentdb/databaseaccounts'               = 30
    'microsoft.search/searchservices'                     = 30
    'microsoft.storage/storageaccounts'                   = 30
    'microsoft.containerregistry/registries'              = 30
    'microsoft.keyvault/vaults'                           = 30
    'microsoft.network/privateendpoints'                  = 32
    'microsoft.insights/privatelinkscopes'                = 34
    'microsoft.network/privatednszones/virtualnetworklinks' = 36
    'microsoft.network/privatednszones'                   = 38
    'microsoft.insights/components'                       = 40
    'microsoft.operationalinsights/workspaces'            = 45
    'microsoft.network/networkinterfaces'                 = 90
    'microsoft.network/virtualnetworks'                   = 92
    'microsoft.network/networksecuritygroups'             = 95
    'microsoft.network/natgateways'                       = 95
    'microsoft.network/publicipaddresses'                 = 96
    'microsoft.network/routetables'                       = 96
}
$StageNames = @{
    10 = 'Apps, jump box and gateways'; 15 = 'App plans, disks and data collection'; 16 = 'Data collection endpoints'
    20 = 'Foundry project'; 25 = 'Foundry account (then purged)'; 30 = 'Standard-setup dependencies and registry'
    32 = 'Private endpoints'; 34 = 'Azure Monitor private link scope'; 36 = 'Private DNS zone links'
    38 = 'Private DNS zones'; 40 = 'Application Insights'; 45 = 'Log Analytics workspace (forced)'
    50 = 'Workspace transformation DCR'; 80 = 'Other'; 90 = 'Network interfaces'
    92 = 'Virtual networks (retried)'; 95 = 'NSGs and NAT gateways'; 96 = 'Public IPs and route tables'
}

function Get-Stage([object]$Resource) {
    $type = $Resource.type.ToLowerInvariant()
    # The trace content filter is the workspace's default DCR: delete it after the workspace.
    if ($type -eq 'microsoft.insights/datacollectionrules' -and "$($Resource.kind)" -eq 'WorkspaceTransforms') { return 50 }
    if ($StageByType.ContainsKey($type)) { return $StageByType[$type] }
    return 80
}

function Test-ComponentMatch([object]$Resource, [string]$Which) {
    $type = $Resource.type.ToLowerInvariant()
    $name = $Resource.name.ToLowerInvariant()
    switch ($Which) {
        'All' { return $true }
        'ToolGateway' {
            # apim-subnet and its NSG stay in the jump box VNet (the NSG is attached); provision
            # with deployToolGateway = false to drop the subnet, or run the full teardown.
            return $type -eq 'microsoft.apimanagement/service' -or
                ($type -like 'microsoft.network/privatednszones*' -and $name -like '*.azure-api.net*')
        }
        'MockTools' {
            return $type -in 'microsoft.app/containerapps', 'microsoft.app/managedenvironments' -or
                ($type -eq 'microsoft.managedidentity/userassignedidentities' -and $name -like '*-mock-*') -or
                ($type -like 'microsoft.network/privatednszones*' -and $name -like '*azurecontainerapps.io*')
        }
    }
    return $false
}

function Get-EnvironmentResourceSet([string]$ResourceGroup, [string]$EnvName) {
    $all = @(Invoke-Az -ArgumentList @('resource', 'list', '--resource-group', $ResourceGroup, '--output', 'json') | ConvertFrom-Json)
    $tagged = @($all | Where-Object { $_.tags -and $_.tags.PSObject.Properties['azd-env-name'] -and $_.tags.'azd-env-name' -eq $EnvName })
    $taggedIds = @($tagged | ForEach-Object { $_.id.ToLowerInvariant() })
    $dependents = @()
    $others = @()
    foreach ($r in $all | Where-Object { $_.id.ToLowerInvariant() -notin $taggedIds }) {
        $type = $r.type.ToLowerInvariant()
        $linked = $false
        if ($type -in 'microsoft.alertsmanagement/smartdetectoralertrules', 'microsoft.eventgrid/systemtopics') {
            $props = (Invoke-Az -ArgumentList @('resource', 'show', '--ids', $r.id, '--output', 'json') | ConvertFrom-Json).properties
            $targets = if ($type -like '*smartdetector*') { @($props.scope) } else { @($props.source) }
            $linked = @($targets | Where-Object { $_ -and $_.ToLowerInvariant() -in $taggedIds }).Count -gt 0
        }
        if ($linked) { $dependents += $r } else { $others += $r }
    }
    return [pscustomobject]@{ Tagged = $tagged; Dependents = $dependents; Others = $others }
}

function Remove-EnvironmentResource {
    [CmdletBinding(SupportsShouldProcess)]
    param([object]$Resource, [string]$ResourceGroup)
    $type = $Resource.type.ToLowerInvariant()
    if (-not $PSCmdlet.ShouldProcess("$($Resource.type) $($Resource.name)", 'Delete')) { return }
    switch ($type) {
        'microsoft.operationalinsights/workspaces' {
            # --force deletes without the soft-delete recovery period (az monitor log-analytics workspace delete -h).
            Invoke-Az -ArgumentList @('monitor', 'log-analytics', 'workspace', 'delete', '--resource-group', $ResourceGroup,
                '--workspace-name', $Resource.name, '--force', '--yes') | Out-Null
        }
        'microsoft.network/virtualnetworks' {
            # Template 19 README: after the account is purged, the capability host can take about
            # 20 minutes to unlink from the delegated agent subnet. Retry with backoff.
            $delay = 60
            for ($attempt = 1; ; $attempt++) {
                try { Invoke-Az -ArgumentList @('resource', 'delete', '--ids', $Resource.id) | Out-Null; break }
                catch {
                    if ($attempt -ge 8) { throw }
                    Write-Host "  VNet $($Resource.name) still in use (attempt $attempt): the delegated agent subnet can take ~20 minutes to release after the account is purged. Retrying in $delay s."
                    Start-Sleep -Seconds $delay
                    $delay = [Math]::Min($delay * 2, 300)
                }
            }
        }
        default {
            try { Invoke-Az -ArgumentList @('resource', 'delete', '--ids', $Resource.id) | Out-Null }
            catch {
                # Some resources go with their parent, for example a private endpoint's NIC.
                if ("$($_.Exception.Message)" -match 'NotFound|could not be found') {
                    Write-Host "  $($Resource.type) $($Resource.name) was already gone."
                    return
                }
                throw
            }
        }
    }
    # Purge soft-deleted services so their names can be reused.
    switch ($type) {
        'microsoft.cognitiveservices/accounts' {
            Invoke-Az -ArgumentList @('cognitiveservices', 'account', 'purge', '--location', $Resource.location,
                '--resource-group', $ResourceGroup, '--name', $Resource.name) | Out-Null
            Write-Host "  Purged the soft-deleted Foundry account $($Resource.name)."
        }
        'microsoft.apimanagement/service' {
            Invoke-Az -ArgumentList @('apim', 'deletedservice', 'purge', '--service-name', $Resource.name,
                '--location', $Resource.location) | Out-Null
            Write-Host "  Purged the soft-deleted API Management service $($Resource.name)."
        }
        'microsoft.keyvault/vaults' {
            try {
                Invoke-Az -ArgumentList @('keyvault', 'purge', '--name', $Resource.name, '--location', $Resource.location) | Out-Null
                Write-Host "  Purged the soft-deleted key vault $($Resource.name)."
            }
            catch { Write-Host "  Couldn't purge key vault $($Resource.name) (purge protection?): $($_.Exception.Message)" }
        }
    }
    Write-Host "  Deleted $($Resource.type) $($Resource.name)."
}

function Write-ResourceList([string]$Title, [object[]]$Resources) {
    Write-Host ''
    Write-Host "$Title ($(@($Resources).Count)):"
    if (-not $Resources) { Write-Host '  (none)'; return }
    foreach ($group in $Resources | Group-Object { Get-Stage $_ } | Sort-Object { [int]$_.Name }) {
        Write-Host "  Stage $($group.Name): $($StageNames[[int]$group.Name])"
        foreach ($r in $group.Group | Sort-Object name) { Write-Host "    $($r.type)  $($r.name)" }
    }
}

# ------------------------------------------------------------------------------------------ main

$values = Get-AzdEnvironment -Environment $Environment
Assert-AzdValue -Values $values -Name 'AZURE_ENV_NAME', 'AZURE_SUBSCRIPTION_ID', 'AZURE_RESOURCE_GROUP'
$envName = $values['AZURE_ENV_NAME']
$rg = $values['AZURE_RESOURCE_GROUP']
$scope = "/subscriptions/$($values['AZURE_SUBSCRIPTION_ID'])/resourceGroups/$rg"
$description = "foundry-m365-demo:$envName"

Write-Host "Teardown of azd environment '$envName' ($Component) in resource group '$rg'. The resource group itself is never deleted."
if ($Component -eq 'All') {
    Write-Host ''
    Write-Host 'Step 1 (manual): remove the published agents from Microsoft 365 first.'
    Write-Host '  - Shared scope: from the jump box, ./scripts/40-grant-agent-access.ps1 -Remove removes the Foundry Agent Consumer grants.'
    Write-Host '  - Tenant scope: a Microsoft 365 admin removes or blocks the app in the Microsoft 365 admin center (Agents > All agents).'
    # VERIFY: Foundry doesn't document an unpublish API (checked on Learn in M10). If one appears, call it here.
    Write-Host '  Foundry has no documented unpublish API; deleting the account stops the agents from answering.'
}

$found = Get-EnvironmentResourceSet -ResourceGroup $rg -EnvName $envName
$targets = @(@($found.Tagged) + @($found.Dependents) | Where-Object { Test-ComponentMatch $_ $Component })
$roleAssignments = @()
if ($Component -eq 'All') {
    $roleAssignments = @(Invoke-Az -ArgumentList @('role', 'assignment', 'list', '--scope', $scope, '--output', 'json') |
            ConvertFrom-Json | Where-Object { $_.PSObject.Properties['description'] -and $_.description -eq $description -and $_.scope -eq $scope })
}

Write-ResourceList -Title "To delete: tagged azd-env-name=$envName, plus the resources Azure created for them" -Resources $targets
$leftAlone = @($found.Others) + @(@($found.Tagged) + @($found.Dependents) | Where-Object { -not (Test-ComponentMatch $_ $Component) })
Write-Host ''
Write-Host "Left alone ($(@($leftAlone).Count)):"
if ($leftAlone) { $leftAlone | Sort-Object type, name | ForEach-Object { Write-Host "  $($_.type)  $($_.name)" } } else { Write-Host '  (none)' }
Write-Host ''
Write-Host "Role assignments at resource-group scope with description '$description': $(@($roleAssignments).Count)"
$outDir = Join-Path (Split-Path $PSScriptRoot -Parent) 'out'
$outFiles = @(if ($Component -eq 'All' -and -not $KeepLocalOutput -and (Test-Path $outDir)) { Get-ChildItem $outDir -File -Recurse })
Write-Host "Local files in out/ to delete: $(@($outFiles).Count)"

if ($WhatIfPreference) {
    Write-Host ''
    Write-Host 'WhatIf: nothing was deleted.'
    exit 0
}
if (-not $targets -and -not $roleAssignments) {
    Write-Host 'Nothing to delete.'
}
elseif (-not $Force) {
    $answer = Read-Host "Type the environment name '$envName' to delete $(@($targets).Count) resource(s)"
    if ($answer -ne $envName) { Write-Host 'Cancelled. Nothing was deleted.'; exit 1 }
}

# The confirmation above replaces the per-resource ShouldProcess prompt.
$ConfirmPreference = 'None'
foreach ($group in $targets | Group-Object { Get-Stage $_ } | Sort-Object { [int]$_.Name }) {
    Write-Host ''
    Write-Host "Stage $($group.Name): $($StageNames[[int]$group.Name])"
    foreach ($r in $group.Group) { Remove-EnvironmentResource -Resource $r -ResourceGroup $rg }
}

foreach ($ra in $roleAssignments) {
    if ($PSCmdlet.ShouldProcess($ra.id, 'Delete role assignment')) {
        Invoke-Az -ArgumentList @('role', 'assignment', 'delete', '--ids', $ra.id) | Out-Null
        Write-Host "Deleted role assignment $($ra.roleDefinitionName) for $($ra.principalId)."
    }
}

foreach ($f in $outFiles) {
    if ($PSCmdlet.ShouldProcess($f.FullName, 'Delete local file')) { Remove-Item $f.FullName -Force }
}
if ($outFiles) { Write-Host "Deleted $(@($outFiles).Count) local file(s) in out/." }

$after = Get-EnvironmentResourceSet -ResourceGroup $rg -EnvName $envName
$remaining = @(@($after.Tagged) + @($after.Dependents) | Where-Object { Test-ComponentMatch $_ $Component })
if ($remaining) {
    Write-ResourceList -Title 'Still present' -Resources $remaining
    Write-Host 'Teardown incomplete: rerun the script; for a VNet, wait for the agent subnet to be released first.'
    exit 1
}
Write-Host ''
Write-Host "Teardown complete. Resource group '$rg' was kept."
