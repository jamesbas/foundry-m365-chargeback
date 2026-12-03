#Requires -Version 7.0
<#
.SYNOPSIS
    Checks tools, sign-in, resource provider registrations and the deployment target before
    `azd provision`.

.DESCRIPTION
    Read-only: this script changes nothing in Azure, Microsoft 365 or the azd environment.
    Covers BUILD-SPEC sections 5.1 and 6.1. Run it from anywhere (laptop, CI or the jump box);
    it doesn't call the Foundry project endpoint.

    Reads AZURE_ENV_NAME, AZURE_SUBSCRIPTION_ID, AZURE_RESOURCE_GROUP and AZURE_LOCATION from
    `azd env get-values`. Set them first (BUILD-SPEC 5.1):
        azd env new <env-name>
        azd env set AZURE_SUBSCRIPTION_ID <subscription GUID>
        azd env set AZURE_RESOURCE_GROUP <existing resource group name>
        azd env set AZURE_LOCATION eastus2

    Exit code 0 when every check passes or only warns; 1 when any check fails.

.PARAMETER Environment
    azd environment to check. Defaults to the currently selected azd environment.

.PARAMETER TestUsersFile
    JSON array of test users ({ tester, upn, objectId }). Defaults to env/test-users.json.

.EXAMPLE
    ./scripts/00-check-prereqs.ps1
#>
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSAvoidUsingWriteHost', '', Justification = 'Interactive check script with colored console output.')]
[CmdletBinding()]
param(
    [string]$Environment,
    [string]$TestUsersFile
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$RepoRoot = Split-Path -Parent $PSScriptRoot
if (-not $TestUsersFile) { $TestUsersFile = Join-Path $RepoRoot 'env/test-users.json' }
$GuidPattern = '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'

# BUILD-SPEC 6.1 (from the Foundry private networking guide).
$SpecProviders = @(
    'Microsoft.KeyVault', 'Microsoft.CognitiveServices', 'Microsoft.Storage',
    'Microsoft.MachineLearningServices', 'Microsoft.Search', 'Microsoft.Network',
    'Microsoft.App', 'Microsoft.ContainerService'
)
# Also deployed by this repo: Cosmos DB (template 15), the registry, observability, DCR and
# workbook, the collector Function App and the jump box VM.
$RepoProviders = @(
    'Microsoft.DocumentDB', 'Microsoft.ContainerRegistry', 'Microsoft.OperationalInsights',
    'Microsoft.Insights', 'Microsoft.Web', 'Microsoft.Compute'
)
# BUILD-SPEC 5.1 item 4: policy topics to highlight.
$PolicyKeywords = 'container\s*registr|registry|\bacr\b|application\s*insights|app\s*insights|log\s*analytics|storage|function|public\s*network|publicnetwork|local\s*auth|localauth|disablelocalauth'

$script:Results = [System.Collections.Generic.List[object]]::new()

function Add-CheckResult {
    param(
        [Parameter(Mandatory)][ValidateSet('PASS', 'WARN', 'FAIL', 'INFO')][string]$Status,
        [Parameter(Mandatory)][string]$Check,
        [string]$Detail = ''
    )
    $script:Results.Add([pscustomobject]@{ Status = $Status; Check = $Check; Detail = $Detail })
    $color = @{ PASS = 'Green'; WARN = 'Yellow'; FAIL = 'Red'; INFO = 'Gray' }[$Status]
    Write-Host ("[{0}] {1}" -f $Status, $Check) -ForegroundColor $color
    if ($Detail) {
        foreach ($line in ($Detail -split "`n")) { Write-Host "       $line" }
    }
}

function Write-Section([string]$Title) {
    Write-Host ''
    Write-Host "== $Title" -ForegroundColor Cyan
}

# Runs a native command without throwing. Returns exit code, stdout and stderr.
function Invoke-Tool {
    param(
        [Parameter(Mandatory)][string]$FilePath,
        [string[]]$ArgumentList = @()
    )
    if (-not (Get-Command $FilePath -ErrorAction SilentlyContinue)) {
        return [pscustomobject]@{ Found = $false; ExitCode = -1; StdOut = ''; StdErr = "$FilePath not found" }
    }
    $ErrorActionPreference = 'Continue'
    $PSNativeCommandUseErrorActionPreference = $false
    $stdout = [System.Collections.Generic.List[string]]::new()
    $stderr = [System.Collections.Generic.List[string]]::new()
    & $FilePath @ArgumentList 2>&1 | ForEach-Object {
        if ($_ -is [System.Management.Automation.ErrorRecord]) { $stderr.Add($_.ToString()) } else { $stdout.Add([string]$_) }
    }
    [pscustomobject]@{
        Found    = $true
        ExitCode = $LASTEXITCODE
        StdOut   = ($stdout -join "`n").Trim()
        StdErr   = ($stderr -join "`n").Trim()
    }
}

# Runs an az command that returns JSON. Returns $null on failure.
function Get-AzJson {
    param([Parameter(Mandatory)][string[]]$ArgumentList)
    $r = Invoke-Tool -FilePath 'az' -ArgumentList ($ArgumentList + @('--output', 'json', '--only-show-errors'))
    if ($r.ExitCode -ne 0 -or -not $r.StdOut) { return $null }
    # -NoEnumerate keeps JSON arrays (including empty ones) as arrays; the leading comma stops
    # PowerShell from unrolling them on return.
    try { return , ($r.StdOut | ConvertFrom-Json -Depth 50 -NoEnumerate) } catch { return $null }
}

function Get-FirstLine([string]$Text) {
    if (-not $Text) { return '' }
    return ($Text -split "`n" | Where-Object { $_.Trim() } | Select-Object -First 1).Trim()
}

function Test-HasTag($Resource, [string]$Name) {
    return ($null -ne $Resource.tags) -and ($null -ne $Resource.tags.PSObject.Properties[$Name])
}

# ---------------------------------------------------------------------------------------------
Write-Section 'Tools'

$az = Invoke-Tool -FilePath 'az' -ArgumentList @('version', '--output', 'json')
if ($az.ExitCode -eq 0) {
    $azVersion = ($az.StdOut | ConvertFrom-Json).'azure-cli'
    Add-CheckResult PASS "Azure CLI $azVersion"
} else {
    Add-CheckResult FAIL 'Azure CLI' 'Install it: https://learn.microsoft.com/cli/azure/install-azure-cli'
}

$bicep = Invoke-Tool -FilePath 'az' -ArgumentList @('bicep', 'version')
if ($bicep.ExitCode -eq 0 -and "$($bicep.StdOut)`n$($bicep.StdErr)" -match 'Bicep CLI version (\S+)') {
    Add-CheckResult PASS "Bicep CLI $($Matches[1])"
} else {
    Add-CheckResult WARN 'Bicep CLI' 'Run: az bicep install (needed for local builds and the V7 fallback; azd uses its own copy).'
}

$azd = Invoke-Tool -FilePath 'azd' -ArgumentList @('version')
if ($azd.ExitCode -eq 0) {
    Add-CheckResult PASS (Get-FirstLine $azd.StdOut)
    $azdAll = "$($azd.StdOut)`n$($azd.StdErr)"
    if ($azdAll -match 'Update available[^\n]*') {
        Add-CheckResult WARN 'azd update available' "$($Matches[0].Trim())`nResource-group scoped deployment is a beta azd feature; update before provisioning (BUILD-SPEC 5.1)."
    }
} else {
    Add-CheckResult FAIL 'Azure Developer CLI (azd)' 'Install it: https://aka.ms/azd-install'
}

$pythonFound = $null
$pythonCandidates = @(
    @{ Exe = 'py'; Args = @('-3.11', '--version') },
    @{ Exe = 'python3.11'; Args = @('--version') },
    @{ Exe = 'python3'; Args = @('--version') },
    @{ Exe = 'python'; Args = @('--version') }
)
foreach ($c in $pythonCandidates) {
    $p = Invoke-Tool -FilePath $c.Exe -ArgumentList $c.Args
    if ($p.ExitCode -eq 0 -and "$($p.StdOut)$($p.StdErr)" -match 'Python (3\.11\.\d+)') {
        $pythonFound = "$($Matches[1]) ($($c.Exe) $($c.Args -join ' '))"
        break
    }
}
if ($pythonFound) {
    Add-CheckResult PASS "Python $pythonFound"
} else {
    Add-CheckResult WARN 'Python 3.11' 'Not found. The Python scripts (10, 30, 50-80) and the collector target Python 3.11.'
}

$git = Invoke-Tool -FilePath 'git' -ArgumentList @('--version')
if ($git.ExitCode -eq 0) { Add-CheckResult PASS (Get-FirstLine $git.StdOut) } else { Add-CheckResult WARN 'git' 'Not found.' }

$docker = Invoke-Tool -FilePath 'docker' -ArgumentList @('--version')
if ($docker.ExitCode -eq 0) {
    Add-CheckResult INFO (Get-FirstLine $docker.StdOut) 'Optional: only needed for local container builds.'
} else {
    Add-CheckResult INFO 'Docker not found' 'Optional: only needed for local container builds.'
}

# ---------------------------------------------------------------------------------------------
Write-Section 'Sign-in'

$account = Get-AzJson @('account', 'show')
if ($account) {
    Add-CheckResult PASS "Azure CLI signed in as $($account.user.name) ($($account.user.type))"
} else {
    Add-CheckResult FAIL 'Azure CLI sign-in' 'Run: az login'
}

$azdAuth = Invoke-Tool -FilePath 'azd' -ArgumentList @('auth', 'login', '--check-status')
if ($azdAuth.ExitCode -eq 0) {
    Add-CheckResult PASS 'azd signed in' (Get-FirstLine $azdAuth.StdOut)
} elseif ($azdAuth.Found) {
    Add-CheckResult FAIL 'azd sign-in' 'Run: azd auth login'
}

# ---------------------------------------------------------------------------------------------
Write-Section 'azd environment (BUILD-SPEC 5.1)'

# Look the environment up first: `azd env get-values` with no environment silently creates one
# named after the folder, and this script must not change anything.
$envValues = $null
$envResult = $null
$selectedEnv = $null
$envList = Invoke-Tool -FilePath 'azd' -ArgumentList @('env', 'list', '--output', 'json')
$knownEnvs = @()
if ($envList.ExitCode -eq 0 -and $envList.StdOut) {
    try { $knownEnvs = @($envList.StdOut | ConvertFrom-Json) } catch { $knownEnvs = @() }
}
if ($Environment) {
    $selectedEnv = $knownEnvs | Where-Object { $_.Name -eq $Environment } | Select-Object -First 1
} else {
    $selectedEnv = $knownEnvs | Where-Object { $_.IsDefault } | Select-Object -First 1
}
if ($selectedEnv) {
    $envResult = Invoke-Tool -FilePath 'azd' -ArgumentList @('env', 'get-values', '--output', 'json', '--environment', $selectedEnv.Name)
    if ($envResult.ExitCode -eq 0 -and $envResult.StdOut) {
        try { $envValues = $envResult.StdOut | ConvertFrom-Json -AsHashtable } catch { $envValues = $null }
    }
}

$envName = $null; $subscriptionId = $null; $resourceGroup = $null; $location = $null
if (-not $selectedEnv) {
    $which = if ($Environment) { "azd environment '$Environment' doesn't exist" } else { 'No default azd environment' }
    Add-CheckResult FAIL $which "Run 'azd env new <env-name>' and the 'azd env set' commands in BUILD-SPEC 5.1."
} elseif (-not $envValues) {
    Add-CheckResult FAIL "Couldn't read azd environment '$($selectedEnv.Name)'" (Get-FirstLine "$($envResult.StdErr)`n$($envResult.StdOut)")
} else {
    $envName = $envValues['AZURE_ENV_NAME']
    $subscriptionId = $envValues['AZURE_SUBSCRIPTION_ID']
    $resourceGroup = $envValues['AZURE_RESOURCE_GROUP']
    $location = $envValues['AZURE_LOCATION']

    if ($envName) { Add-CheckResult PASS "AZURE_ENV_NAME = $envName" } else { Add-CheckResult FAIL 'AZURE_ENV_NAME is not set' }

    if (-not $subscriptionId) {
        Add-CheckResult FAIL 'AZURE_SUBSCRIPTION_ID is not set' 'Run: azd env set AZURE_SUBSCRIPTION_ID <subscription GUID>'
    } elseif ($subscriptionId -notmatch $GuidPattern) {
        Add-CheckResult FAIL 'AZURE_SUBSCRIPTION_ID is not a GUID' 'Use the subscription GUID only, not the /subscriptions/... resource ID.'
        $subscriptionId = $null
    } else {
        Add-CheckResult PASS 'AZURE_SUBSCRIPTION_ID is set and is a GUID'
    }

    if ($resourceGroup) {
        Add-CheckResult PASS "AZURE_RESOURCE_GROUP = $resourceGroup"
    } else {
        Add-CheckResult FAIL 'AZURE_RESOURCE_GROUP is not set' 'Run: azd env set AZURE_RESOURCE_GROUP <existing resource group name>'
    }

    if (-not $location) {
        Add-CheckResult FAIL 'AZURE_LOCATION is not set' 'Run: azd env set AZURE_LOCATION eastus2'
    } else {
        $templatePath = Join-Path $RepoRoot 'infra/foundry/main.bicep'
        $templateText = Get-Content -Raw $templatePath
        $allowedMatch = [regex]::Match($templateText, "(?s)@allowed\(\[(.*?)\]\)\s*param location string")
        if ($allowedMatch.Success) {
            $allowed = @([regex]::Matches($allowedMatch.Groups[1].Value, "'([^']+)'") | ForEach-Object { $_.Groups[1].Value })
            if ($allowed -contains $location) {
                Add-CheckResult PASS "AZURE_LOCATION = $location (allowed by the Foundry template)"
            } else {
                Add-CheckResult FAIL "AZURE_LOCATION = $location isn't allowed by the Foundry template" "Allowed: $($allowed -join ', ')"
            }
        } else {
            Add-CheckResult WARN "AZURE_LOCATION = $location" "Couldn't read the allowed regions from $templatePath."
        }
    }
}

$tenantId = $null
if ($subscriptionId -and $account) {
    $subAccount = Get-AzJson @('account', 'show', '--subscription', $subscriptionId)
    if (-not $subAccount) {
        Add-CheckResult FAIL 'Subscription access' "The signed-in Azure CLI account can't see subscription $subscriptionId."
        $subscriptionId = $null
    } else {
        $tenantId = $subAccount.tenantId
        Add-CheckResult INFO "Subscription '$($subAccount.name)' is in tenant $tenantId"
        if ($account.id -ne $subscriptionId) {
            Add-CheckResult FAIL 'Azure CLI default subscription' "The Azure CLI default is $($account.id), not AZURE_SUBSCRIPTION_ID. Run: az account set --subscription $subscriptionId"
        } else {
            Add-CheckResult PASS 'Azure CLI default subscription matches AZURE_SUBSCRIPTION_ID'
        }
    }
}

# ---------------------------------------------------------------------------------------------
Write-Section 'Resource providers (BUILD-SPEC 6.1)'

if ($subscriptionId) {
    $providers = Get-AzJson @('provider', 'list', '--subscription', $subscriptionId, '--query', '[].{ns:namespace, state:registrationState}')
    if (-not $providers) {
        Add-CheckResult FAIL 'Resource providers' "Couldn't list resource providers."
    } else {
        $stateByNs = @{}
        foreach ($p in $providers) { $stateByNs[$p.ns.ToLowerInvariant()] = $p.state }
        $requiredProviders = $SpecProviders + $RepoProviders
        # BUILD-SPEC 6.1: also needed when the optional APIM tool gateway (M12) is on.
        $toolGateway = $envValues -and $envValues['DEPLOY_TOOL_GATEWAY'] -and ([string]$envValues['DEPLOY_TOOL_GATEWAY']).ToLowerInvariant() -eq 'true'
        if ($toolGateway) { $requiredProviders += 'Microsoft.ApiManagement' }
        foreach ($ns in $requiredProviders) {
            $state = $stateByNs[$ns.ToLowerInvariant()]
            if ($state -eq 'Registered') {
                Add-CheckResult PASS "$ns registered"
            } else {
                $shown = if ($state) { $state } else { 'not found' }
                Add-CheckResult FAIL "$ns is $shown" "Registering a provider is a subscription-level action. Ask the subscription owner to run: az provider register --namespace $ns --subscription $subscriptionId"
            }
        }
    }
} else {
    Add-CheckResult FAIL 'Resource providers' 'Skipped: no usable subscription.'
}

# ---------------------------------------------------------------------------------------------
Write-Section 'Jump box (BUILD-SPEC 6.7)'

$deployJumpbox = -not ($envValues -and $envValues['DEPLOY_JUMPBOX'] -and ([string]$envValues['DEPLOY_JUMPBOX']).ToLowerInvariant() -eq 'false')
if (-not $deployJumpbox) {
    Add-CheckResult INFO 'DEPLOY_JUMPBOX is false: no jump box checks'
} elseif ($envValues) {
    $sshKey = [string]$envValues['JUMPBOX_SSH_PUBLIC_KEY']
    if ($sshKey -match '^(ssh-ed25519|ssh-rsa|ecdsa-sha2-\S+) \S+') {
        Add-CheckResult PASS 'JUMPBOX_SSH_PUBLIC_KEY is set (public key only)'
    } else {
        Add-CheckResult FAIL 'JUMPBOX_SSH_PUBLIC_KEY is missing or not an SSH public key' "Create a key pair and store the public key, for example:`n  ssh-keygen -t ed25519 -f ~/.ssh/fmpc-jumpbox`n  azd env set JUMPBOX_SSH_PUBLIC_KEY (Get-Content ~/.ssh/fmpc-jumpbox.pub -Raw).Trim()"
    }
    $jbLocation = if ($envValues['JUMPBOX_LOCATION']) { $envValues['JUMPBOX_LOCATION'] } else { $location }
    $jbSize = if ($envValues['JUMPBOX_VM_SIZE']) { $envValues['JUMPBOX_VM_SIZE'] } else { 'Standard_B2s' }
    if ($subscriptionId -and $jbLocation) {
        $skus = Get-AzJson @('vm', 'list-skus', '--location', $jbLocation, '--size', $jbSize, '--all', '--resource-type', 'virtualMachines', '--subscription', $subscriptionId)
        $sku = @($skus | Where-Object { $_.name -eq $jbSize }) | Select-Object -First 1
        if (-not $sku) {
            Add-CheckResult FAIL "VM size $jbSize isn't offered in $jbLocation" 'Set JUMPBOX_VM_SIZE or JUMPBOX_LOCATION to a size and region the subscription can use.'
        } elseif (@($sku.restrictions | Where-Object { $_.type -eq 'Location' }).Count -gt 0) {
            Add-CheckResult FAIL "VM size $jbSize is restricted for this subscription in $jbLocation" "Reason: $((@($sku.restrictions)[0]).reasonCode). Set JUMPBOX_LOCATION (for example eastus2) or JUMPBOX_VM_SIZE."
        } else {
            Add-CheckResult PASS "VM size $jbSize is available in $jbLocation"
        }
    }
}

# ---------------------------------------------------------------------------------------------
Write-Section 'Resource group and permissions (BUILD-SPEC 5.1)'

$rg = $null
if ($subscriptionId -and $resourceGroup) {
    $rg = Get-AzJson @('group', 'show', '--name', $resourceGroup, '--subscription', $subscriptionId)
    if (-not $rg) {
        Add-CheckResult FAIL "Resource group '$resourceGroup' not found" 'The demo deploys into an existing resource group; it never creates one.'
    } else {
        Add-CheckResult PASS "Resource group '$resourceGroup' exists ($($rg.location))"
        if ($location -and $rg.location -ne $location) {
            Add-CheckResult WARN 'Resource group region differs from AZURE_LOCATION' "Resource group: $($rg.location); AZURE_LOCATION: $location. Allowed, but keeping them the same is tidier."
        }
    }
} else {
    Add-CheckResult FAIL 'Resource group' 'Skipped: subscription or AZURE_RESOURCE_GROUP missing.'
}

$principalObjectId = $null
if ($account) {
    if ($account.user.type -eq 'user') {
        $me = Get-AzJson @('ad', 'signed-in-user', 'show', '--query', '{id:id}')
        if ($me) { $principalObjectId = $me.id }
    } else {
        $sp = Get-AzJson @('ad', 'sp', 'show', '--id', $account.user.name, '--query', '{id:id}')
        if ($sp) { $principalObjectId = $sp.id }
    }
}

if ($rg) {
    if (-not $principalObjectId) {
        Add-CheckResult WARN 'Role check' "Couldn't resolve the signed-in principal's object ID, so roles weren't checked. You need Owner, or Contributor plus User Access Administrator, on the resource group."
    } else {
        $assignments = Get-AzJson @('role', 'assignment', 'list', '--assignee', $principalObjectId, '--scope', $rg.id,
            '--include-inherited', '--include-groups', '--subscription', $subscriptionId, '--query', '[].roleDefinitionName')
        $roles = @($assignments | Where-Object { $_ } | Sort-Object -Unique)
        $hasOwner = $roles -contains 'Owner'
        $hasContributorAndUaa = ($roles -contains 'Contributor') -and ($roles -contains 'User Access Administrator')
        if ($hasOwner -or $hasContributorAndUaa) {
            Add-CheckResult PASS 'Signed-in principal can deploy and create role assignments' "Active roles at or above the resource group: $($roles -join ', ')"
        } else {
            $found = if ($roles) { $roles -join ', ' } else { 'none' }
            Add-CheckResult FAIL 'Signed-in principal lacks the required roles' "Need Owner, or Contributor plus User Access Administrator, on the resource group (the Bicep creates role assignments).`nActive roles found: $found. PIM-eligible roles must be activated first."
        }
    }
}

# ---------------------------------------------------------------------------------------------
Write-Section 'Tenant and test users (BUILD-SPEC 5.1)'

if ($tenantId) {
    Add-CheckResult INFO "Foundry resources will live in tenant $tenantId" 'Test users must be in this same Entra tenant.'
}

if (-not (Test-Path $TestUsersFile)) {
    Add-CheckResult WARN "Test users file not found: $TestUsersFile" 'Copy env/test-users.example.json to env/test-users.json and fill in the object IDs and UPNs (needed before publishing, milestone M4).'
} elseif ($account) {
    $testUsers = @()
    try {
        $testUsers = @(Get-Content -Raw $TestUsersFile | ConvertFrom-Json)
    } catch {
        Add-CheckResult FAIL "Test users file isn't valid JSON: $TestUsersFile"
    }
    foreach ($u in $testUsers) {
        $label = if ($u.PSObject.Properties['tester']) { $u.tester } else { '(no tester name)' }
        $oid = if ($u.PSObject.Properties['objectId']) { [string]$u.objectId } else { '' }
        if ($oid -notmatch $GuidPattern) {
            Add-CheckResult FAIL "Test user $label has no valid objectId" 'Fill in the Entra object ID.'
            continue
        }
        $user = Get-AzJson @('ad', 'user', 'show', '--id', $oid, '--query', '{id:id, upn:userPrincipalName}')
        if (-not $user) {
            Add-CheckResult FAIL "Test user $label ($oid) doesn't resolve in the signed-in tenant" 'Test users must be in the same Entra tenant as the Foundry resource.'
        } else {
            $fileUpn = if ($u.PSObject.Properties['upn']) { [string]$u.upn } else { '' }
            if ($fileUpn -and $fileUpn -ne $user.upn) {
                Add-CheckResult WARN "Test user $label resolves, but the UPN differs" "File: $fileUpn; directory: $($user.upn)"
            } else {
                Add-CheckResult PASS "Test user $label resolves ($($user.upn))"
            }
        }
    }
}

if ($account -and $account.user.type -eq 'user') {
    $adminRoles = @('Global Administrator', 'Privileged Role Administrator')
    $roleResult = Get-AzJson @('rest', '--method', 'get', '--url', 'https://graph.microsoft.com/v1.0/me/memberOf/microsoft.graph.directoryRole?$select=displayName')
    $guestResult = Get-AzJson @('rest', '--method', 'get', '--url', 'https://graph.microsoft.com/v1.0/me?$select=userType')
    $isGuest = ($null -ne $guestResult) -and ($guestResult.userType -eq 'Guest')
    if (-not $roleResult) {
        Add-CheckResult WARN "Couldn't read your Entra directory roles" 'Graph permissions (script 05), Tenant-scope approval and tenant policies for custom agents need an admin in this tenant.'
    } else {
        $myAdminRoles = @($roleResult.value | ForEach-Object { $_.displayName } | Where-Object { $adminRoles -contains $_ })
        if ($myAdminRoles.Count -gt 0 -and -not $isGuest) {
            Add-CheckResult PASS "You hold an admin role in this tenant ($($myAdminRoles -join ', '))"
        } else {
            $guestNote = if ($isGuest) { ' (you are a guest)' } else { '' }
            Add-CheckResult WARN "You don't appear to administer this tenant$guestNote" "The Graph permission step (script 05), Tenant-scope approval and tenant policies for custom agents may be blocked.`nConsider a demo tenant where you're an admin. Only active roles are visible here; activate PIM-eligible roles first."
        }
    }
}

# ---------------------------------------------------------------------------------------------
Write-Section 'Azure Policy assignments on the resource group (BUILD-SPEC 5.1)'

if ($rg) {
    $policies = Get-AzJson @('policy', 'assignment', 'list', '--resource-group', $resourceGroup, '--disable-scope-strict-match', '--subscription', $subscriptionId)
    if ($null -eq $policies) {
        Add-CheckResult WARN "Couldn't list policy assignments"
    } else {
        $policies = @($policies)
        Add-CheckResult INFO "$($policies.Count) policy assignment(s) apply to the resource group (including inherited)"
        $highlighted = 0
        foreach ($pa in $policies) {
            $text = "$($pa.name) $($pa.displayName) $($pa.description) $($pa.policyDefinitionId)"
            $reasons = [System.Collections.Generic.List[string]]::new()
            if ($text -match $PolicyKeywords) { $reasons.Add("Assignment mentions '$($Matches[0])'") }
            # For initiatives, also match the reference IDs of the policies they contain.
            if ($pa.policyDefinitionId -match '/policySetDefinitions/') {
                $set = Get-AzJson @('rest', '--method', 'get', '--url', "https://management.azure.com$($pa.policyDefinitionId)?api-version=2021-06-01")
                if ($set) {
                    $refs = @($set.properties.policyDefinitions | ForEach-Object { $_.policyDefinitionReferenceId } | Where-Object { $_ -match $PolicyKeywords })
                    if ($refs.Count -gt 0) {
                        $reasons.Add("Initiative contains $($refs.Count) matching policies, for example: $(($refs | Select-Object -First 5) -join ', ')")
                    }
                }
            }
            if ($reasons.Count -gt 0) {
                $highlighted++
                $name = if ($pa.displayName) { $pa.displayName } else { $pa.name }
                Add-CheckResult WARN "Policy: $name (enforcement: $($pa.enforcementMode))" "Scope: $($pa.scope)`n$($reasons -join "`n")"
            }
        }
        if ($highlighted -eq 0) {
            Add-CheckResult PASS 'No policy assignment mentions the topics in BUILD-SPEC 5.1'
        } else {
            Add-CheckResult INFO "$highlighted assignment(s) highlighted" 'Review them before provisioning. Report conflicts to the policy owner; never work around a policy.'
        }
    }
}

# ---------------------------------------------------------------------------------------------
Write-Section 'One azd environment per resource group'

if ($rg -and $envName) {
    $resources = Get-AzJson @('resource', 'list', '--resource-group', $resourceGroup, '--subscription', $subscriptionId, '--query', '[].{name:name, type:type, tags:tags}')
    if ($null -eq $resources) {
        Add-CheckResult WARN "Couldn't list resources in the resource group"
    } else {
        $resources = @($resources)
        $otherEnv = @($resources | Where-Object { (Test-HasTag $_ 'azd-env-name') -and $_.tags.'azd-env-name' -ne $envName })
        if ($otherEnv.Count -gt 0) {
            $envs = ($otherEnv | ForEach-Object { $_.tags.'azd-env-name' } | Sort-Object -Unique) -join ', '
            $sample = ($otherEnv | Select-Object -First 5 | ForEach-Object { "$($_.type)/$($_.name)" }) -join "`n"
            Add-CheckResult FAIL "The resource group holds resources from another azd environment ($envs)" "The Foundry template names resources from the resource group alone and creates fixed-name private DNS zones, so use one azd environment per resource group.`n$sample"
        } else {
            Add-CheckResult PASS "No resources from another azd environment ($($resources.Count) resource(s) in the group)"
        }

        $zones = @($resources | Where-Object {
                $_.type -eq 'Microsoft.Network/privateDnsZones' -and $_.name -like 'privatelink.*' -and
                -not ((Test-HasTag $_ 'azd-env-name') -and $_.tags.'azd-env-name' -eq $envName)
            })
        if ($zones.Count -gt 0) {
            Add-CheckResult FAIL 'The resource group already holds private DNS zones this demo would create' "The template would take over and tag these zones, and teardown would then delete them:`n$(($zones | ForEach-Object { $_.name }) -join "`n")`nUse a resource group without them."
        } else {
            Add-CheckResult PASS 'No pre-existing privatelink.* DNS zones that the template would take over'
        }
    }
}

# ---------------------------------------------------------------------------------------------
Write-Section 'Summary'

$fails = @($script:Results | Where-Object Status -EQ 'FAIL').Count
$warns = @($script:Results | Where-Object Status -EQ 'WARN').Count
$passes = @($script:Results | Where-Object Status -EQ 'PASS').Count
Write-Host "$passes passed, $warns warning(s), $fails failed. No changes were made (read-only checks)."
if ($fails -gt 0) {
    Write-Host 'Fix the failed checks, then run this script again before azd provision.' -ForegroundColor Red
    exit 1
}
Write-Host 'Ready for azd provision.' -ForegroundColor Green
exit 0
