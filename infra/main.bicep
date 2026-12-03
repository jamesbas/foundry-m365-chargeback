// Composition root for the Method 2 observability and chargeback demo (BUILD-SPEC section 6).
// Resource-group scoped: deploys into the existing resource group in AZURE_RESOURCE_GROUP
// (BUILD-SPEC section 5.1). Never declare a resource group here.
// One azd environment per resource group: the vendored Foundry template derives its resource
// names from the resource group only and creates fixed-name private DNS zones.
// Parameters for later milestones are declared already, so the linter reports them as unused
// until each one is wired up.
targetScope = 'resourceGroup'

@minLength(1)
@description('azd environment name. Used in the azd-env-name tag and the resource name suffix.')
param environmentName string

@minLength(1)
@description('Region for every resource. Must be on the @allowed list of infra/foundry/main.bicep; scripts/00-check-prereqs.ps1 checks it.')
param location string

@minLength(2)
@maxLength(12)
@description('Short lowercase prefix for resource names (letters and digits only, it becomes part of storage and registry names); resources also get a deterministic suffix.')
param namePrefix string = 'fmpc'

// Model values from the BUILD-SPEC section 5 table. Template 19's own defaults differ
// (gpt-4o-mini, 2024-07-18); this repo always passes these values.
@description('Model to deploy in the Foundry account.')
param modelName string = 'gpt-4.1'

@description('Model version.')
param modelVersion string = '2025-04-14'

@description('Model deployment SKU.')
param modelSkuName string = 'GlobalStandard'

@description('Model deployment capacity (thousands of tokens per minute).')
param modelCapacity int = 30

// gpt-6.2-sol 2026-11-17 GlobalStandard is in the account's model list (az cognitiveservices
// account list-models) in eastus, with GlobalStandard quota.
@description('Extra model deployments next to modelName: [{ name, version, skuName, capacity }]. The deployment name equals the model name.')
param additionalModels array = [
  {
    name: 'gpt-6.2-sol'
    version: '2026-11-17'
    skuName: 'GlobalStandard'
    capacity: 30
  }
]

@description('Model deployment the hosted agent calls. Empty means modelName. Must be modelName or one of additionalModels.')
param hostedAgentModelDeploymentName string = 'gpt-6.2-sol'

@description('Log Analytics retention in days.')
param logRetentionDays int = 30

@description('Application Insights public ingestion. Default false: private ingestion through the Azure Monitor Private Link Scope (template 19 default). Set to true only if validation item V6 shows Foundry server-side traces don\'t arrive privately.')
param appInsightsIngestionPublic bool = false

@description('Deploy Azure Bastion and a jump box VM. Set to false if you have VPN or ExpressRoute into the VNet.')
param deployJumpbox bool = true

// Jump box settings (BUILD-SPEC 6.7). Not in the Section 5 table; added because the jump box runs in
// its own peered VNet and needs a region with VM capacity and an SSH key.
@description('Region for the jump box VNet, Bastion and VM. Empty means location.')
param jumpboxLocation string = ''

@description('Jump box VM size. Must be available to the subscription in jumpboxLocation (scripts/00-check-prereqs.ps1 checks it).')
param jumpboxVmSize string = 'Standard_B2s'

@description('Address space of the jump box VNet (/24 or larger). Must not overlap the Foundry VNet (192.168.0.0/16).')
param jumpboxVnetAddressPrefix string = '10.250.0.0/24'

@description('Admin user name on the jump box VM.')
param jumpboxAdminUsername string = 'azureuser'

@description('SSH public key for the jump box admin user. Required when deployJumpbox is true. The private key stays on the operator\'s machine.')
param jumpboxSshPublicKey string = ''

@description('Create a data collection endpoint for the DCR. Only needed for Logs Ingestion API calls over private link (from inside the VNet).')
param useDataCollectionEndpoint bool = false

@description('Deploy the audit collector Function (C1).')
param deployCollector bool = true

@description('Grant the collector Graph permissions with the Microsoft Graph Bicep extension. Set to false to use scripts/05-grant-graph-permissions.ps1.')
param useGraphBicepExtension bool = true

@description('Sync department and cost center from Microsoft Graph into UserDirectory_CL (adds User.Read.All).')
param syncUserDirectory bool = false

@description('Audit collector timer schedule (NCRONTAB, six fields). Default is hourly.')
param collectorScheduleCron string = '0 0 * * * *'

@description('Comma-separated Purview audit operations to query. Narrow this after test T1.')
param auditOperations string = 'CopilotInteraction,ConnectedAIAppInteraction'

@description('Foundry template parameter: private Premium container registry for the hosted agent and mock images.')
param enableContainerRegistry bool = true

@description('Foundry template parameter. Leave empty and build images on the jump box, which pushes through the registry\'s private endpoint. Set it to your public IP range only if you must push from a laptop.')
param developerIpCidr string = ''

// Test T8 (M11/M12, December 2026): Foundry's data proxy reached the mock (Container Apps default
// certificate) and APIM (default *.azure-api.net certificate) without a private CA, so false is enough.
@description('Template 19 parameter for private CA trust. Not needed while tools use Container Apps\' default certificates.')
param enableKeyVault bool = false

@description('C5 phase-2 model gateway stub. Out of scope: deploys nothing.')
param enableModelGateway bool = false

@description('M11 (optional): mock Snowflake MCP server on an internal Container Apps environment.')
param deployMockTools bool = false

// VERIFY: whether a Microsoft Entra project connection works for a private MCP server (BUILD-SPEC 6.9).
@allowed([
  'none'
  'entra'
])
@description('M11: none (network isolation only) or entra (Foundry calls the mock with a Microsoft Entra token through a project connection).')
param mockToolsAuthMode string = 'none'

@description('M11: mock MCP image, set by scripts/15-deploy-mock-tools.ps1 after the first build. Empty means a placeholder image.')
param mockToolsImage string = ''

@description('M11: audience the mock accepts when mockToolsAuthMode = entra (app ID URI of a manually created app registration).')
param mockToolsAuthAudience string = ''

@description('M12 (optional): APIM in internal VNet mode in front of the mock. Requires deployMockTools and deployJumpbox. About 30 minutes to provision.')
param deployToolGateway bool = false

@description('M12: APIM SKU. Demo only (no SLA); must support internal VNet mode.')
param apimSku string = 'Developer'

@description('M12: APIM publisher email, required when deployToolGateway = true. Set APIM_PUBLISHER_EMAIL in the azd environment, not in the repo.')
param apimPublisherEmail string = ''

@description('M12: address prefix for the new APIM subnet in the jump box VNet. Empty means the sixth /27 of jumpboxVnetAddressPrefix.')
param apimSubnetPrefix string = ''

@description('Entra object IDs of the people running the demo.')
param operatorPrincipalIds string[] = []

@description('Entra group of test users, granted Foundry Agent Consumer by script 40.')
param testUserGroupId string = ''

var resourceToken = toLower(uniqueString(resourceGroup().id, environmentName, location))
var tags = { 'azd-env-name': environmentName, demo: 'foundry-m365-publish-chargeback' }

// Private Foundry base: vendored foundry-samples template 19 (BUILD-SPEC 6.1, infra/foundry/SOURCE.md).
// Keeps the template defaults: public network access disabled, BYO VNet with agent-subnet,
// pe-subnet and mcp-subnet, private endpoints and DNS zones, Standard-setup dependencies behind
// private endpoints, and the template's Log Analytics, Application Insights and private link scope,
// which observability.bicep (M2) reuses (BUILD-SPEC 6.2).
module foundry 'foundry/main.bicep' = {
  name: 'foundry-base-${resourceToken}'
  params: {
    location: location
    aiServices: namePrefix
    firstProjectName: '${namePrefix}proj'
    displayName: 'Foundry M365 chargeback demo'
    vnetName: 'vnet-${namePrefix}-${resourceToken}'
    modelName: modelName
    modelVersion: modelVersion
    modelSkuName: modelSkuName
    modelCapacity: modelCapacity
    // Private Premium registry behind a private endpoint (BUILD-SPEC 5); push images from the jump box.
    enableContainerRegistry: enableContainerRegistry
    developerIpCidr: developerIpCidr
    enableKeyVault: enableKeyVault
    // BUILD-SPEC 6.2 settings on the template's Application Insights and Log Analytics.
    appInsightsDisablePublicIngestion: !appInsightsIngestionPublic
    appInsightsDisableLocalAuth: true
    logRetentionDays: logRetentionDays
    // Replaced by the ProjectManagedIdentity project connection (foundry-appinsights-connection.bicep).
    createAppInsightsApiKeyConnection: false
    tags: tags
  }
}

// Extra model deployments (BUILD-SPEC 5). Runs after the template's primary deployment.
module modelDeployments 'modules/model-deployments.bicep' = if (!empty(additionalModels)) {
  name: 'model-deployments-${resourceToken}'
  params: {
    foundryAccountName: foundry.outputs.accountName
    tags: tags
    models: additionalModels
  }
}

// Observability core (BUILD-SPEC 6.2): reuses the template's workspace and Application Insights
// and adds Foundry account diagnostic settings.
module observability 'modules/observability.bicep' = {
  name: 'observability-${resourceToken}'
  params: {
    logAnalyticsWorkspaceName: last(split(foundry.outputs.logAnalyticsWorkspaceId, '/'))
    appInsightsName: foundry.outputs.appInsightsName
    foundryAccountName: foundry.outputs.accountName
    environmentName: environmentName
  }
}

// Project tracing connection with project managed identity, plus Monitoring Metrics Publisher (BUILD-SPEC 6.3).
module appInsightsConnection 'modules/foundry-appinsights-connection.bicep' = {
  name: 'appinsights-connection-${resourceToken}'
  params: {
    foundryAccountName: foundry.outputs.accountName
    projectName: foundry.outputs.projectName
    appInsightsName: foundry.outputs.appInsightsName
    projectPrincipalId: foundry.outputs.projectPrincipalId
    environmentName: environmentName
  }
}

// Custom tables and the Direct DCR for the Logs Ingestion API (BUILD-SPEC 6.4, 9.2).
module customTables 'modules/custom-tables.bicep' = {
  name: 'custom-tables-${resourceToken}'
  params: {
    logAnalyticsWorkspaceName: observability.outputs.logAnalyticsWorkspaceName
  }
}

module dcr 'modules/dcr.bicep' = {
  name: 'dcr-${resourceToken}'
  params: {
    location: location
    tags: tags
    dcrName: 'dcr-${namePrefix}-${resourceToken}'
    dceName: 'dce-${namePrefix}-${resourceToken}'
    workspaceId: observability.outputs.logAnalyticsWorkspaceId
    tables: customTables.outputs.tables
    useDataCollectionEndpoint: useDataCollectionEndpoint
  }
}

// Removes prompt and reply text from C3 traces at ingestion (BUILD-SPEC 13). Linked to the
// workspace by scripts/07-protect-trace-content.ps1 (azd postprovision hook).
module traceContentFilter 'modules/trace-content-filter.bicep' = {
  name: 'trace-content-filter-${resourceToken}'
  params: {
    location: location
    tags: tags
    dcrName: 'dcr-${namePrefix}-tracefilter-${resourceToken}'
    workspaceId: observability.outputs.logAnalyticsWorkspaceId
  }
}

// Private DNS zones the vendored template creates in this resource group (private-endpoint-and-dns.bicep,
// container-registry.bicep, monitor-private-link-scope.bicep). The jump box VNet links to all of them.
var foundryPrivateDnsZones = concat(
  [
    'privatelink.services.ai.azure.com'
    'privatelink.openai.azure.com'
    'privatelink.cognitiveservices.azure.com'
    'privatelink.search.windows.net'
    'privatelink.blob.${environment().suffixes.storage}'
    'privatelink.documents.azure.com'
    'privatelink.monitor.azure.com'
    'privatelink.oms.opinsights.azure.com'
    'privatelink.ods.opinsights.azure.com'
    'privatelink.agentsvc.azure-automation.net'
  ],
  enableContainerRegistry ? [ 'privatelink.azurecr.io' ] : [],
  enableKeyVault ? [ 'privatelink.vaultcore.azure.net' ] : []
)

// Saved KQL functions for showback, chargeback and attribution (BUILD-SPEC 6.6, 10).
module kqlFunctions 'modules/kql-functions.bicep' = {
  name: 'kql-functions-${resourceToken}'
  params: {
    logAnalyticsWorkspaceName: observability.outputs.logAnalyticsWorkspaceName
    environmentName: environmentName
  }
  dependsOn: [
    customTables
  ]
}

// Chargeback workbook on the workspace (BUILD-SPEC 6.6, 11.1). Its queries call the saved functions.
module workbook 'modules/workbook.bicep' = {
  name: 'workbook-${resourceToken}'
  params: {
    location: location
    tags: tags
    workspaceId: observability.outputs.logAnalyticsWorkspaceId
    environmentName: environmentName
  }
  dependsOn: [
    kqlFunctions
  ]
}

// Jump box (BUILD-SPEC 6.7): Bastion and an Ubuntu VM in a peered VNet.
module jumpbox 'modules/jumpbox.bicep' = if (deployJumpbox) {
  name: 'jumpbox-${resourceToken}'
  params: {
    location: empty(jumpboxLocation) ? location : jumpboxLocation
    tags: tags
    namePrefix: namePrefix
    resourceToken: resourceToken
    vnetAddressPrefix: jumpboxVnetAddressPrefix
    vmSize: jumpboxVmSize
    adminUsername: jumpboxAdminUsername
    sshPublicKey: jumpboxSshPublicKey
    foundryVnetName: foundry.outputs.vnetName
    privateDnsZoneNames: foundryPrivateDnsZones
    collectorSubnet: deployCollector
    apimSubnet: deployToolGateway && deployMockTools
    apimSubnetPrefix: apimSubnetPrefix
  }
}

// Audit collector, C1 (BUILD-SPEC 6.5). With the jump box it runs in the jump box region, joins its
// collector-subnet, and reaches its private storage account through a blob private endpoint, so
// its own logs reach Application Insights privately. Without the jump box it has no VNet
// integration: its storage stays public (unless policy forces it private, which then blocks the
// collector) and its own logs can't reach Application Insights (private-only ingestion).
var jumpboxRegion = empty(jumpboxLocation) ? location : jumpboxLocation

module collector 'modules/audit-collector.bicep' = if (deployCollector) {
  name: 'audit-collector-${resourceToken}'
  params: {
    location: deployJumpbox ? jumpboxRegion : location
    tags: tags
    namePrefix: namePrefix
    resourceToken: resourceToken
    environmentName: environmentName
    appInsightsName: foundry.outputs.appInsightsName
    dcrName: dcr.outputs.dcrName
    dcrEndpoint: dcr.outputs.logsIngestionEndpoint
    dcrImmutableId: dcr.outputs.dcrImmutableId
    subnetId: deployJumpbox ? jumpbox!.outputs.collectorSubnetId : ''
    privateEndpointSubnetId: deployJumpbox ? jumpbox!.outputs.collectorPeSubnetId : ''
    scheduleCron: collectorScheduleCron
    auditOperations: auditOperations
    syncUserDirectory: syncUserDirectory
    testUserGroupId: testUserGroupId
  }
}

// Graph application permissions for the collector (BUILD-SPEC 6.5). Needs a Privileged Role
// Administrator or Global Administrator; otherwise use scripts/05-grant-graph-permissions.ps1.
module graphPermissions 'modules/graph-permissions.bicep' = if (deployCollector && useGraphBicepExtension) {
  name: 'graph-permissions-${resourceToken}'
  params: {
    principalId: collector!.outputs.principalId
    grantUserRead: syncUserDirectory
    grantGroupMemberRead: syncUserDirectory && !empty(testUserGroupId)
  }
}

// Mock Snowflake MCP tool (BUILD-SPEC 6.9, M11). Nothing is created unless deployMockTools is true.
module mockTools 'modules/mock-tools.bicep' = if (deployMockTools) {
  name: 'mock-tools-${resourceToken}'
  params: {
    location: location
    tags: tags
    namePrefix: namePrefix
    resourceToken: resourceToken
    mcpSubnetId: foundry.outputs.mcpSubnetId
    containerRegistryName: foundry.outputs.containerRegistryName
    appInsightsName: foundry.outputs.appInsightsName
    logAnalyticsWorkspaceId: observability.outputs.logAnalyticsWorkspaceId
    image: mockToolsImage
    authMode: mockToolsAuthMode
    authAudience: mockToolsAuthAudience
    vnetIds: concat([foundry.outputs.vnetId], deployJumpbox ? [jumpbox!.outputs.jumpboxVnetId] : [])
  }
}

// APIM tool gateway (BUILD-SPEC 6.10, M12) in front of the mock, in the jump box VNet's
// apim-subnet. Needs the mock (M11) and the jump box VNet; nothing is created otherwise.
var deployGateway = deployToolGateway && deployMockTools && deployJumpbox

module toolGateway 'modules/tool-gateway.bicep' = if (deployGateway) {
  name: 'tool-gateway-${resourceToken}'
  params: {
    location: jumpboxRegion
    tags: tags
    namePrefix: namePrefix
    resourceToken: resourceToken
    skuName: apimSku
    publisherEmail: apimPublisherEmail
    subnetId: jumpbox!.outputs.apimSubnetId
    backendUrl: mockTools!.outputs.baseUrl
    appInsightsName: foundry.outputs.appInsightsName
    logAnalyticsWorkspaceId: observability.outputs.logAnalyticsWorkspaceId
    vnetIds: [foundry.outputs.vnetId, jumpbox!.outputs.jumpboxVnetId]
    authMode: mockToolsAuthMode
    authAudience: mockToolsAuthAudience
  }
}

// Operator role assignments (BUILD-SPEC 6.8).
module rbac 'modules/rbac.bicep' = {
  name: 'rbac-${resourceToken}'
  params: {
    operatorPrincipalIds: operatorPrincipalIds
    environmentName: environmentName
    foundryAccountName: foundry.outputs.accountName
    projectName: foundry.outputs.projectName
    containerRegistryName: foundry.outputs.containerRegistryName
    dcrName: dcr.outputs.dcrName
    logAnalyticsWorkspaceName: observability.outputs.logAnalyticsWorkspaceName
    grantFoundryProjectManager: deployMockTools && mockToolsAuthMode == 'entra'
  }
}

// azd writes these outputs to the environment; scripts read them with `azd env get-values`.
output FOUNDRY_ACCOUNT_NAME string = foundry.outputs.accountName
output FOUNDRY_ACCOUNT_ID string = foundry.outputs.accountId
output FOUNDRY_PROJECT_NAME string = foundry.outputs.projectName
output FOUNDRY_PROJECT_ID string = foundry.outputs.projectId
output FOUNDRY_PROJECT_ENDPOINT string = foundry.outputs.projectEndpoint
output FOUNDRY_PROJECT_PRINCIPAL_ID string = foundry.outputs.projectPrincipalId
output FOUNDRY_MODEL_DEPLOYMENT_NAME string = foundry.outputs.modelDeploymentName
output FOUNDRY_MODEL_DEPLOYMENT_NAMES string = join(concat([foundry.outputs.modelDeploymentName], map(additionalModels, m => string(m.name))), ',')
output FOUNDRY_HOSTED_AGENT_MODEL_DEPLOYMENT_NAME string = empty(hostedAgentModelDeploymentName) ? foundry.outputs.modelDeploymentName : hostedAgentModelDeploymentName
output VNET_ID string = foundry.outputs.vnetId
output VNET_NAME string = foundry.outputs.vnetName
output PE_SUBNET_ID string = foundry.outputs.peSubnetId
output AGENT_SUBNET_ID string = foundry.outputs.agentSubnetId
output MCP_SUBNET_ID string = foundry.outputs.mcpSubnetId
output CONTAINER_REGISTRY_NAME string = foundry.outputs.containerRegistryName
output CONTAINER_REGISTRY_LOGIN_SERVER string = foundry.outputs.containerRegistryLoginServer
output LOG_ANALYTICS_WORKSPACE_ID string = foundry.outputs.logAnalyticsWorkspaceId
output APPLICATIONINSIGHTS_ID string = foundry.outputs.appInsightsId
output APPLICATIONINSIGHTS_NAME string = foundry.outputs.appInsightsName
// Not a secret: "The connection string isn't considered a security token or key" (Azure Monitor docs).
output APPLICATIONINSIGHTS_CONNECTION_STRING string = foundry.outputs.appInsightsConnectionString
output PRIVATE_LINK_SCOPE_ID string = foundry.outputs.privateLinkScopeId
output LOG_ANALYTICS_WORKSPACE_NAME string = observability.outputs.logAnalyticsWorkspaceName
output LOG_ANALYTICS_WORKSPACE_CUSTOMER_ID string = observability.outputs.logAnalyticsCustomerId
output APPINSIGHTS_CONNECTION_NAME string = appInsightsConnection.outputs.connectionName
// Names match the collector app settings in BUILD-SPEC 6.5.
output DCR_ID string = dcr.outputs.dcrId
output DCR_NAME string = dcr.outputs.dcrName
output DCR_IMMUTABLE_ID string = dcr.outputs.dcrImmutableId
output DCR_ENDPOINT string = dcr.outputs.logsIngestionEndpoint
output TRACE_CONTENT_FILTER_DCR_ID string = traceContentFilter.outputs.dcrId
output JUMPBOX_VM_NAME string = deployJumpbox ? jumpbox!.outputs.vmName : ''
output JUMPBOX_ADMIN_USERNAME string = deployJumpbox ? jumpbox!.outputs.adminUsername : ''
output BASTION_NAME string = deployJumpbox ? jumpbox!.outputs.bastionName : ''
output JUMPBOX_VNET_ID string = deployJumpbox ? jumpbox!.outputs.jumpboxVnetId : ''
output COLLECTOR_FUNCTION_NAME string = deployCollector ? collector!.outputs.functionAppName : ''
output COLLECTOR_PRINCIPAL_ID string = deployCollector ? collector!.outputs.principalId : ''
output COLLECTOR_STORAGE_ACCOUNT_NAME string = deployCollector ? collector!.outputs.storageAccountName : ''
// M11: the mock's MCP endpoint (agents call it through the Foundry data proxy) and its app.
// With M12 the agents call the mock through APIM; MOCK_MCP_DIRECT_URL is the mock itself.
output MOCK_MCP_URL string = deployGateway ? toolGateway!.outputs.mcpUrl : (deployMockTools ? mockTools!.outputs.mcpUrl : '')
output APIM_NAME string = deployGateway ? toolGateway!.outputs.apimName : ''
output MOCK_MCP_APP_NAME string = deployMockTools ? mockTools!.outputs.containerAppName : ''
output MOCK_MCP_DIRECT_URL string = deployMockTools ? mockTools!.outputs.mcpUrl : ''
output MOCK_MCP_IDENTITY_ID string = deployMockTools ? mockTools!.outputs.identityId : ''
