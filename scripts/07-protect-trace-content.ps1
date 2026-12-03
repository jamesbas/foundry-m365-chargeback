#Requires -Version 7
<#
.SYNOPSIS
    Keeps prompt and reply text out of readable trace tables (BUILD-SPEC 13, "No message content").

.DESCRIPTION
    Runs as the azd postprovision hook (azure.yaml) and from anywhere (management plane). Idempotent:
    prints what it changed, or that nothing changed.

    1. Links the WorkspaceTransforms DCR from infra/modules/trace-content-filter.bicep as the
       workspace's default DCR, so gen_ai message attributes are removed from AppDependencies,
       AppRequests and AppTraces at ingestion. The workspace belongs to the vendored Foundry
       template, so Bicep can't set this property.
    2. Protects AppGenAIContent, where Application Insights stores generative AI content
       (Learn: "Restrict access to sensitive content in Microsoft Foundry traces"). That table
       doesn't support workspace transformations, so content still arrives there; protection
       level Protected denies it to standard read roles, and the retention is cut to the minimum.
       Nobody in this demo gets Privileged Monitoring Data Reader. Uses the documented Tables
       PATCH with the latest api-version (2026-03-01): with 2025-02-01, the version in the Learn CLI
       example, the PATCH returned success but protectionLevel didn't persist (seen in M9). Bicep
       can't set it: the table type has no protectionLevel.

.PARAMETER ContentRetentionDays
    Retention for AppGenAIContent (4 to 730; default 4, the minimum).

.EXAMPLE
    ./scripts/07-protect-trace-content.ps1
#>
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSAvoidUsingWriteHost', '', Justification = 'Interactive script with console output.')]
[CmdletBinding(SupportsShouldProcess)]
param(
    [ValidateRange(4, 730)][int]$ContentRetentionDays = 4
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

Import-Module (Join-Path $PSScriptRoot 'lib/FoundryScripts.psm1') -Force

$values = Get-AzdEnvironment
Assert-AzdValue -Values $values -Name 'AZURE_SUBSCRIPTION_ID', 'AZURE_RESOURCE_GROUP', 'LOG_ANALYTICS_WORKSPACE_NAME', 'TRACE_CONTENT_FILTER_DCR_ID'
$rg = $values['AZURE_RESOURCE_GROUP']
$workspace = $values['LOG_ANALYTICS_WORKSPACE_NAME']
$dcrId = $values['TRACE_CONTENT_FILTER_DCR_ID']

# 1. Workspace default DCR.
$current = Invoke-Az -ArgumentList @('monitor', 'log-analytics', 'workspace', 'show', '--resource-group', $rg,
    '--workspace-name', $workspace, '--query', 'defaultDataCollectionRuleResourceId', '--output', 'tsv')
if ("$current".Trim() -ieq $dcrId) {
    Write-Host "Trace content filter already linked to $workspace. Nothing changed."
}
else {
    if ($current) { Write-Host "Workspace $workspace has a different default DCR: $current. It will be replaced." }
    if ($PSCmdlet.ShouldProcess($workspace, "Set default DCR to $dcrId")) {
        Invoke-Az -ArgumentList @('monitor', 'log-analytics', 'workspace', 'update', '--resource-group', $rg,
            '--workspace-name', $workspace, '--data-collection-rule', $dcrId, '--output', 'none') | Out-Null
        Write-Host "Linked the trace content filter to $workspace."
    }
}

# 2. AppGenAIContent: protected, minimum retention.
$tableUrl = "https://management.azure.com/subscriptions/$($values['AZURE_SUBSCRIPTION_ID'])/resourceGroups/$rg" +
    "/providers/Microsoft.OperationalInsights/workspaces/$workspace/tables/AppGenAIContent?api-version=2026-03-01"
$table = Invoke-Az -ArgumentList @('rest', '--method', 'get', '--url', $tableUrl, '--output', 'json') | ConvertFrom-Json
$props = $table.properties
$protection = $props.PSObject.Properties['protectionLevel']?.Value
if ($protection -eq 'Protected' -and $props.retentionInDays -eq $ContentRetentionDays -and $props.totalRetentionInDays -eq $ContentRetentionDays) {
    Write-Host "AppGenAIContent is already protected with $ContentRetentionDays-day retention. Nothing changed."
}
elseif ($PSCmdlet.ShouldProcess('AppGenAIContent', "Set protection level Protected and retention $ContentRetentionDays days")) {
    $body = @{ properties = @{ protectionLevel = 'Protected'; retentionInDays = $ContentRetentionDays; totalRetentionInDays = $ContentRetentionDays } } |
        ConvertTo-Json -Compress -Depth 3
    $bodyFile = New-TemporaryFile
    try {
        Set-Content -Path $bodyFile -Value $body -Encoding utf8NoBOM
        Invoke-Az -ArgumentList @('rest', '--method', 'patch', '--url', $tableUrl, '--body', "@$bodyFile", '--output', 'none') | Out-Null
    }
    finally { Remove-Item $bodyFile -ErrorAction SilentlyContinue }
    Write-Host "AppGenAIContent: protection level Protected (was '$protection'), retention $ContentRetentionDays days (was $($props.retentionInDays))."
}
