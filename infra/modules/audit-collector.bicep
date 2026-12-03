// Audit collector, C1 (BUILD-SPEC 6.5): Azure Functions on Flex Consumption, Python 3.11.
// - System-assigned managed identity for everything: storage (AzureWebJobsStorage and the
//   deployment container), Microsoft Graph, the DCR and Application Insights.
// - Storage account with shared-key access disabled; identity-based AzureWebJobsStorage.
// - Basic (FTP/SCM) publishing credentials disabled (BUILD-SPEC 13).
// - Optional VNet integration (subnetId) so the Function's own logs reach Application Insights,
//   whose ingestion is private-only through the private link scope.
// Shape follows Azure-Samples/functions-quickstart-python-http-azd (infra/app/api.bicep).
// Graph app roles are granted by graph-permissions.bicep or scripts/05-grant-graph-permissions.ps1.

@description('Region of the Function App and its storage. Must match the VNet of subnetId when set.')
param location string

@description('Tags applied to every resource in this module.')
param tags object

@description('Short prefix for resource names.')
param namePrefix string

@description('Deterministic suffix for resource names.')
param resourceToken string

@description('azd environment name, used in the role assignment descriptions.')
param environmentName string

@description('Name of the Application Insights resource (same resource group).')
param appInsightsName string

@description('Name of the data collection rule (same resource group).')
param dcrName string

@description('Logs ingestion endpoint of the DCR.')
param dcrEndpoint string

@description('Immutable ID of the DCR.')
param dcrImmutableId string

@description('Resource ID of a subnet delegated to Microsoft.App/environments. Empty for no VNet integration.')
param subnetId string = ''

@description('Subnet for the storage account blob private endpoint (same VNet as subnetId). Required with subnetId.')
param privateEndpointSubnetId string = ''

@description('Timer schedule (NCRONTAB, six fields).')
param scheduleCron string

@description('Comma-separated audit operations to query.')
param auditOperations string

@description('Register the daily user directory sync timer.')
param syncUserDirectory bool

@description('Entra group whose members the directory sync reads. Empty reads all users.')
param testUserGroupId string

var functionAppName = 'func-${namePrefix}-collector-${resourceToken}'
var storageAccountName = take('st${namePrefix}col${resourceToken}', 24)
var deploymentContainerName = 'app-package-collector'
var stateContainerName = 'audit-queries'
var usePrivateStorage = !empty(privateEndpointSubnetId)
var assignmentDescription = 'foundry-m365-demo:${environmentName}'
var roles = {
  storageBlobDataOwner: 'b7e6dc6d-f1e8-4753-8033-0f276bb0955b'
  monitoringMetricsPublisher: '3913510d-42f4-4e42-8a64-420c390055eb'
}

resource appInsights 'Microsoft.Insights/components@2020-02-02' existing = {
  name: appInsightsName
}

resource dcr 'Microsoft.Insights/dataCollectionRules@2023-03-11' existing = {
  name: dcrName
}

// With VNet integration the storage account is private: the Function reaches it through a blob
// private endpoint in its VNet (pattern from the Flex quickstart's vnetEnabled path). Policy in
// landing-zone subscriptions can also force public access off (seen in M6), which this matches.
resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: storageAccountName
  location: location
  tags: tags
  kind: 'StorageV2'
  sku: { name: 'Standard_LRS' }
  properties: {
    allowSharedKeyAccess: false
    allowBlobPublicAccess: false
    defaultToOAuthAuthentication: true
    minimumTlsVersion: 'TLS1_2'
    supportsHttpsTrafficOnly: true
    publicNetworkAccess: usePrivateStorage ? 'Disabled' : 'Enabled'
    networkAcls: usePrivateStorage
      ? { defaultAction: 'Deny', bypass: 'None' }
      : { defaultAction: 'Allow', bypass: 'AzureServices' }
  }
}

// The template's privatelink.blob zone in this resource group, already linked to the jump box VNet.
resource blobDnsZone 'Microsoft.Network/privateDnsZones@2020-06-01' existing = if (usePrivateStorage) {
  name: 'privatelink.blob.${environment().suffixes.storage}'
}

resource blobPrivateEndpoint 'Microsoft.Network/privateEndpoints@2024-05-01' = if (usePrivateStorage) {
  name: 'pe-${storageAccountName}-blob'
  location: location
  tags: tags
  properties: {
    subnet: { id: privateEndpointSubnetId }
    privateLinkServiceConnections: [
      {
        name: 'blob'
        properties: {
          privateLinkServiceId: storage.id
          groupIds: [ 'blob' ]
        }
      }
    ]
  }
}

resource blobDnsZoneGroup 'Microsoft.Network/privateEndpoints/privateDnsZoneGroups@2024-05-01' = if (usePrivateStorage) {
  parent: blobPrivateEndpoint
  name: 'default'
  properties: {
    privateDnsZoneConfigs: [
      {
        name: 'blob'
        properties: { privateDnsZoneId: blobDnsZone.id }
      }
    ]
  }
}

resource blobService 'Microsoft.Storage/storageAccounts/blobServices@2023-05-01' = {
  parent: storage
  name: 'default'
}

resource deploymentContainer 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = {
  parent: blobService
  name: deploymentContainerName
}

// pending/, done/ and failed/ audit queries (collector/state.py).
resource stateContainer 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = {
  parent: blobService
  name: stateContainerName
}

resource plan 'Microsoft.Web/serverfarms@2025-03-01' = {
  name: 'plan-${namePrefix}-collector-${resourceToken}'
  location: location
  tags: tags
  kind: 'functionapp'
  sku: { name: 'FC1', tier: 'FlexConsumption' }
  properties: { reserved: true }
}

resource functionApp 'Microsoft.Web/sites@2025-03-01' = {
  name: functionAppName
  location: location
  // azd deploys the collector service to the resource with this tag (azure.yaml).
  tags: union(tags, { 'azd-service-name': 'collector' })
  kind: 'functionapp,linux'
  identity: { type: 'SystemAssigned' }
  properties: {
    serverFarmId: plan.id
    httpsOnly: true
    virtualNetworkSubnetId: empty(subnetId) ? null : subnetId
    functionAppConfig: {
      deployment: {
        storage: {
          type: 'blobContainer'
          value: '${storage.properties.primaryEndpoints.blob}${deploymentContainerName}'
          authentication: { type: 'SystemAssignedIdentity' }
        }
      }
      scaleAndConcurrency: {
        instanceMemoryMB: 2048
        maximumInstanceCount: 40
      }
      runtime: { name: 'python', version: '3.11' }
    }
    siteConfig: {
      minTlsVersion: '1.2'
      ftpsState: 'Disabled'
      appSettings: [
        { name: 'AzureWebJobsStorage__credential', value: 'managedidentity' }
        { name: 'AzureWebJobsStorage__blobServiceUri', value: storage.properties.primaryEndpoints.blob }
        { name: 'APPLICATIONINSIGHTS_CONNECTION_STRING', value: appInsights.properties.ConnectionString }
        // Entra auth with the system-assigned identity; Application Insights has local auth off.
        { name: 'APPLICATIONINSIGHTS_AUTHENTICATION_STRING', value: 'Authorization=AAD' }
        { name: 'COLLECTOR_SCHEDULE', value: scheduleCron }
        { name: 'AUDIT_OPERATIONS', value: auditOperations }
        // Audit log queries are in Graph v1.0 ("Create auditLogQuery", Microsoft Graph v1.0).
        { name: 'GRAPH_BASE', value: 'https://graph.microsoft.com/v1.0' }
        { name: 'LOOKBACK_HOURS', value: '6' }
        { name: 'OVERLAP_HOURS', value: '3' }
        { name: 'DCR_ENDPOINT', value: dcrEndpoint }
        { name: 'DCR_IMMUTABLE_ID', value: dcrImmutableId }
        { name: 'STATE_BLOB_SERVICE_URI', value: storage.properties.primaryEndpoints.blob }
        { name: 'STATE_CONTAINER', value: stateContainerName }
        { name: 'SYNC_USER_DIRECTORY', value: string(syncUserDirectory) }
        { name: 'TEST_USER_GROUP_ID', value: testUserGroupId }
      ]
    }
  }
  dependsOn: [
    deploymentContainer
    blobDnsZoneGroup
  ]
}

resource ftpPolicy 'Microsoft.Web/sites/basicPublishingCredentialsPolicies@2025-03-01' = {
  parent: functionApp
  name: 'ftp'
  properties: { allow: false }
}

resource scmPolicy 'Microsoft.Web/sites/basicPublishingCredentialsPolicies@2025-03-01' = {
  parent: functionApp
  name: 'scm'
  properties: { allow: false }
}

// AzureWebJobsStorage (timer leases), the deployment package and the query state blobs.
resource storageOwner 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(storage.id, functionApp.id, roles.storageBlobDataOwner)
  scope: storage
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.storageBlobDataOwner)
    principalId: functionApp.identity.principalId
    principalType: 'ServicePrincipal'
    description: assignmentDescription
  }
}

// The Function's own logs, with local auth disabled on Application Insights.
resource appInsightsPublisher 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(appInsights.id, functionApp.id, roles.monitoringMetricsPublisher)
  scope: appInsights
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.monitoringMetricsPublisher)
    principalId: functionApp.identity.principalId
    principalType: 'ServicePrincipal'
    description: assignmentDescription
  }
}

// Upload CopilotAudit_CL (and UserDirectory_CL) through the Logs Ingestion API (BUILD-SPEC 6.4, 6.8).
resource dcrPublisher 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(dcr.id, functionApp.id, roles.monitoringMetricsPublisher)
  scope: dcr
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.monitoringMetricsPublisher)
    principalId: functionApp.identity.principalId
    principalType: 'ServicePrincipal'
    description: assignmentDescription
  }
}

output functionAppName string = functionApp.name
output functionAppId string = functionApp.id
output principalId string = functionApp.identity.principalId
output storageAccountName string = storage.name
