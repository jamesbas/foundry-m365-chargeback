#Requires -Version 7.0
<#
.SYNOPSIS
    Grants the audit collector's managed identity its Microsoft Graph application permissions
    (BUILD-SPEC 6.5; the fallback when USE_GRAPH_BICEP_EXTENSION is false).

.DESCRIPTION
    Run from anywhere, signed in with `az login` as a Privileged Role Administrator or Global
    Administrator of the tenant. It doesn't call the Foundry project endpoint.

    - Reads COLLECTOR_PRINCIPAL_ID, SYNC_USER_DIRECTORY and TEST_USER_GROUP_ID from the azd
      environment.
    - Resolves the Microsoft Graph service principal by name (servicePrincipalNames contains
      https://graph.microsoft.com) and each app role ID by permission name; nothing is hard-coded.
    - Grants AuditLogsQuery.Read.All, plus User.Read.All when SYNC_USER_DIRECTORY is true, plus
      GroupMember.ReadBasic.All when the sync is limited to TEST_USER_GROUP_ID.
      POST /servicePrincipals/{graphSpId}/appRoleAssignedTo.
    - Idempotent: skips permissions that are already granted. -Remove deletes them instead.

.PARAMETER PrincipalId
    Object ID of the collector identity. Defaults to COLLECTOR_PRINCIPAL_ID.

.PARAMETER Remove
    Remove the app role assignments instead of creating them.

.PARAMETER Environment
    azd environment name. Defaults to the selected azd environment.

.EXAMPLE
    ./scripts/05-grant-graph-permissions.ps1
#>
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSAvoidUsingWriteHost', '', Justification = 'Interactive script with console output.')]
[CmdletBinding()]
param(
    [string]$PrincipalId,
    [switch]$Remove,
    [string]$Environment
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'lib/FoundryScripts.psm1') -Force

$Graph = 'https://graph.microsoft.com/v1.0'
$AdminHint = 'Granting Graph application permissions needs Privileged Role Administrator or Global Administrator in this tenant. Ask an admin to run this script.'

function Invoke-Graph {
    param(
        [Parameter(Mandatory)][string]$Method,
        [Parameter(Mandatory)][string]$Url,
        [object]$Body
    )
    $azArgs = @('rest', '--method', $Method, '--url', $Url, '--only-show-errors')
    $bodyFile = $null
    if ($null -ne $Body) {
        $bodyFile = New-TemporaryFile
        $Body | ConvertTo-Json -Depth 5 | Set-Content $bodyFile -Encoding utf8
        $azArgs += @('--body', "@$bodyFile", '--headers', 'Content-Type=application/json')
    }
    try {
        $output = & az @azArgs 2>&1
        if ($LASTEXITCODE -ne 0) {
            $text = $output -join ' '
            if ($text -match 'Forbidden|Authorization_RequestDenied|Insufficient privileges') {
                $account = (& az account show --query '{user:user.name, tenant:tenantId}' --output json 2>$null) -join "`n" | ConvertFrom-Json
                Write-Host "Not changed: Microsoft Graph refused $Method $($Url -replace '\?.*$', '') (403)." -ForegroundColor Red
                Write-Host "Signed in as $($account.user) in tenant $($account.tenant)."
                Write-Host $AdminHint
                Write-Host "Admin command: ./scripts/05-grant-graph-permissions.ps1 -PrincipalId $PrincipalId"
                exit 1
            }
            throw "Graph $Method $($Url -replace '\?.*$', '') failed: $text"
        }
        if (-not $output) { return $null }
        return (($output -join "`n") | ConvertFrom-Json)
    } finally {
        if ($bodyFile) { Remove-Item $bodyFile -ErrorAction SilentlyContinue }
    }
}

$values = Get-AzdEnvironment -Environment $Environment
if (-not $PrincipalId) { $PrincipalId = [string]$values['COLLECTOR_PRINCIPAL_ID'] }
if ($PrincipalId -notmatch '^[0-9a-fA-F]{8}-([0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$') {
    throw 'COLLECTOR_PRINCIPAL_ID is not set. Run azd provision with DEPLOY_COLLECTOR=true first, or pass -PrincipalId.'
}
$syncDirectory = ([string]$values['SYNC_USER_DIRECTORY']).ToLowerInvariant() -eq 'true'
$permissions = @('AuditLogsQuery.Read.All')
if ($syncDirectory) {
    $permissions += 'User.Read.All'
    if ($values['TEST_USER_GROUP_ID']) { $permissions += 'GroupMember.ReadBasic.All' }
}

# Microsoft Graph's service principal, found by name.
$candidates = @((Invoke-Graph -Method GET -Url "$Graph/servicePrincipals?`$filter=displayName eq 'Microsoft Graph'&`$select=id,appRoles,servicePrincipalNames").value |
        Where-Object { $_.servicePrincipalNames -contains 'https://graph.microsoft.com' })
if ($candidates.Count -ne 1) { throw "Expected one Microsoft Graph service principal, found $($candidates.Count)." }
$graphSp = $candidates[0]

$existing = @((Invoke-Graph -Method GET -Url "$Graph/servicePrincipals/$PrincipalId/appRoleAssignments").value |
        Where-Object { $_.resourceId -eq $graphSp.id })

foreach ($permission in $permissions) {
    $role = @($graphSp.appRoles | Where-Object { $_.value -eq $permission -and $_.allowedMemberTypes -contains 'Application' })
    if ($role.Count -ne 1) { throw "Microsoft Graph has no application permission named $permission." }
    $assignment = @($existing | Where-Object { $_.appRoleId -eq $role[0].id })

    if ($Remove) {
        if ($assignment.Count -eq 0) { Write-Host "No change: $permission isn't granted."; continue }
        Invoke-Graph -Method DELETE -Url "$Graph/servicePrincipals/$PrincipalId/appRoleAssignments/$($assignment[0].id)" | Out-Null
        Write-Host "Removed $permission from the collector identity."
        continue
    }
    if ($assignment.Count -gt 0) { Write-Host "No change: $permission is already granted."; continue }
    Invoke-Graph -Method POST -Url "$Graph/servicePrincipals/$($graphSp.id)/appRoleAssignedTo" -Body @{
        principalId = $PrincipalId
        resourceId  = $graphSp.id
        appRoleId   = $role[0].id
    } | Out-Null
    Write-Host "Granted $permission to the collector identity ($PrincipalId)."
}
