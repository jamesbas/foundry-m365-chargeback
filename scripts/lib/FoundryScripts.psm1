#Requires -Version 7.0
<#
.SYNOPSIS
    Shared helpers for the PowerShell scripts in scripts/ (BUILD-SPEC Appendix A).

.DESCRIPTION
    - Get-AzdEnvironment: reads `azd env get-values` (never hard-code IDs).
    - Assert-AzdValue: fails with a clear message when a required value is missing.
    - Invoke-Az: runs the Azure CLI and throws on failure.
    - Invoke-ProjectRequest: calls the private Foundry project endpoint and exits with the
      "run this from inside the VNet" message when it can't be reached.
#>
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$script:NotInVnetMessage = 'Run this from inside the VNet (jump box, VPN or ExpressRoute)'

function Invoke-Az {
    [CmdletBinding()]
    param([Parameter(Mandatory)][string[]]$ArgumentList)
    $output = & az @ArgumentList --only-show-errors 2>&1
    if ($LASTEXITCODE -ne 0) { throw "az $($ArgumentList[0..2] -join ' ') failed: $($output -join ' ')" }
    return ($output -join "`n")
}

function Get-AzdEnvironment {
    [CmdletBinding()]
    [OutputType([hashtable])]
    param([string]$Environment)
    $envArgs = @('env', 'get-values', '--output', 'json')
    if ($Environment) { $envArgs += @('--environment', $Environment) }
    $envJson = & azd @envArgs 2>&1
    if ($LASTEXITCODE -ne 0) { throw "Couldn't read the azd environment. Run 'azd env select <name>' first. $envJson" }
    return (($envJson -join "`n") | ConvertFrom-Json -AsHashtable)
}

function Assert-AzdValue {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][hashtable]$Values,
        [Parameter(Mandatory)][string[]]$Name
    )
    foreach ($key in $Name) {
        if (-not $Values[$key]) { throw "Missing azd environment value $key. Run 'azd provision' or 'azd env refresh' first." }
    }
}

function Invoke-ProjectRequest {
    <#
    .SYNOPSIS
        GET {endpoint}{Path}?api-version=v1 with a Foundry token. Exits with the VNet message
        when the endpoint can't be reached or reports that public access is disabled.
    #>
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$Endpoint,
        [string]$Path = '/agents'
    )
    $Endpoint = $Endpoint.TrimEnd('/')
    $token = Invoke-Az @('account', 'get-access-token', '--scope', 'https://ai.azure.com/.default', '--query', 'accessToken', '--output', 'tsv')
    $headers = @{ Authorization = "Bearer $token" }
    try {
        $response = Invoke-WebRequest -Uri "$Endpoint$($Path)?api-version=v1" -Headers $headers -TimeoutSec 20 -SkipHttpErrorCheck
    } catch {
        Write-Error "$script:NotInVnetMessage. Couldn't connect to $Endpoint ($($_.Exception.GetType().Name))." -ErrorAction Continue
        exit 1
    } finally {
        Remove-Variable token, headers -ErrorAction SilentlyContinue
    }
    if ($response.StatusCode -eq 403 -and $response.Content -match 'Public access is disabled') {
        Write-Error "$script:NotInVnetMessage. The project endpoint is private." -ErrorAction Continue
        exit 1
    }
    return $response
}

Export-ModuleMember -Function Invoke-Az, Get-AzdEnvironment, Assert-AzdValue, Invoke-ProjectRequest
