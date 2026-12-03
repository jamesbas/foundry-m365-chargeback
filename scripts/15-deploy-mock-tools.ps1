#Requires -Version 7.0
<#
.SYNOPSIS
    Builds the mock Snowflake MCP image, pushes it through the registry's private endpoint and
    points the container app at it (BUILD-SPEC 6.9, M11).

.DESCRIPTION
    Build and push run from inside the VNet (jump box, VPN or ExpressRoute): the registry has no
    public access, so `docker push` only works through its private endpoint. The container app
    update is management plane and runs anywhere, so -SkipBuild -Image <ref> can finish from a
    laptop.

    1. Build tools/mock-snowflake-mcp with Docker, tagged with a hash of its files (rebuilding
       unchanged files gives the same tag).
    2. `az acr login --expose-token`, `docker login` with the token, `docker push`.
    3. Point the app at the registry with its user-assigned identity (AcrPull), switch ingress
       to port 8080 and update the image.
    4. `azd env set MOCK_MCP_IMAGE <ref>`, so later `azd provision` runs keep the real image and
       add the /healthz probe.

.PARAMETER SkipBuild
    Don't build or push; use -Image.

.PARAMETER SkipUpdate
    Build and push only (for example on the jump box when the app update runs elsewhere).

.PARAMETER Image
    Image reference to deploy with -SkipBuild.

.EXAMPLE
    ./scripts/15-deploy-mock-tools.ps1
#>
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSAvoidUsingWriteHost', '', Justification = 'Interactive script with console output.')]
[CmdletBinding()]
param(
    [switch]$SkipBuild,
    [switch]$SkipUpdate,
    [string]$Image,
    [string]$Environment
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'lib/FoundryScripts.psm1') -Force

$values = Get-AzdEnvironment -Environment $Environment
Assert-AzdValue -Values $values -Name 'AZURE_RESOURCE_GROUP', 'CONTAINER_REGISTRY_NAME', 'CONTAINER_REGISTRY_LOGIN_SERVER', 'MOCK_MCP_APP_NAME', 'MOCK_MCP_IDENTITY_ID'
$rg = $values['AZURE_RESOURCE_GROUP']
$registry = $values['CONTAINER_REGISTRY_NAME']
$loginServer = $values['CONTAINER_REGISTRY_LOGIN_SERVER']
$app = $values['MOCK_MCP_APP_NAME']
$source = Join-Path (Split-Path $PSScriptRoot -Parent) 'tools/mock-snowflake-mcp'

function Get-SourceHash([string]$Folder) {
    $sha = [Security.Cryptography.SHA256]::Create()
    $files = Get-ChildItem $Folder -Recurse -File | Where-Object { $_.FullName -notmatch '[\\/](tests|__pycache__|\.pytest_cache)[\\/]' } |
        Sort-Object { $_.FullName.Substring($Folder.Length).Replace('\', '/') }
    $bytes = foreach ($f in $files) {
        $rel = $f.FullName.Substring($Folder.Length).Replace('\', '/')
        $text = [IO.File]::ReadAllText($f.FullName) -replace "`r`n", "`n"
        [Text.Encoding]::UTF8.GetBytes("$rel`n$text`n")
    }
    return ([BitConverter]::ToString($sha.ComputeHash([byte[]]$bytes)) -replace '-', '').Substring(0, 12).ToLowerInvariant()
}

if (-not $SkipBuild) {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { throw 'Docker is required (the jump box has it).' }
    $Image = "$loginServer/mock-snowflake-mcp:$(Get-SourceHash (Resolve-Path $source).Path)"
    Write-Host "Building $Image ..."
    docker build --pull --provenance=false -t $Image $source
    if ($LASTEXITCODE -ne 0) { throw 'docker build failed.' }
    $token = (Invoke-Az -ArgumentList @('acr', 'login', '--name', $registry, '--expose-token', '--output', 'json') | ConvertFrom-Json).accessToken
    $token | docker login $loginServer --username 00000000-0000-0000-0000-000000000000 --password-stdin | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "docker login to $loginServer failed. Run this from inside the VNet (jump box, VPN or ExpressRoute)." }
    docker push $Image
    if ($LASTEXITCODE -ne 0) { throw "docker push failed. Run this from inside the VNet (jump box, VPN or ExpressRoute)." }
    Write-Host "Pushed $Image."
}
elseif (-not $Image) {
    throw '-SkipBuild needs -Image <registry>/mock-snowflake-mcp:<tag>.'
}

if (-not $SkipUpdate) {
    $current = Invoke-Az -ArgumentList @('containerapp', 'show', '--name', $app, '--resource-group', $rg, '--output', 'json') | ConvertFrom-Json
    $currentImage = $current.properties.template.containers[0].image
    if ($currentImage -eq $Image -and $current.properties.configuration.ingress.targetPort -eq 8080) {
        Write-Host "$app already runs $Image. Nothing changed."
    }
    else {
        Invoke-Az -ArgumentList @('containerapp', 'registry', 'set', '--name', $app, '--resource-group', $rg,
            '--server', $loginServer, '--identity', $values['MOCK_MCP_IDENTITY_ID'], '--output', 'none') | Out-Null
        Invoke-Az -ArgumentList @('containerapp', 'ingress', 'update', '--name', $app, '--resource-group', $rg,
            '--target-port', '8080', '--output', 'none') | Out-Null
        Invoke-Az -ArgumentList @('containerapp', 'update', '--name', $app, '--resource-group', $rg,
            '--image', $Image, '--output', 'none') | Out-Null
        Write-Host "Updated $app from $currentImage to $Image (port 8080)."
    }
    & azd env set MOCK_MCP_IMAGE $Image @(if ($Environment) { '--environment', $Environment })
    if ($LASTEXITCODE -ne 0) { throw 'azd env set MOCK_MCP_IMAGE failed.' }
    Write-Host "Set MOCK_MCP_IMAGE. MCP endpoint: $($values['MOCK_MCP_URL'])"
    Write-Host 'Next: rerun scripts 10 and 20 so both agents get the MCP tool (BUILD-SPEC 7.3).'
}
else {
    Write-Host "Skipped the app update. Finish anywhere with: ./scripts/15-deploy-mock-tools.ps1 -SkipBuild -Image $Image"
}
