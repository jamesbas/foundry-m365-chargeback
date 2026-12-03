// Foundry project -> Application Insights connection for tracing (BUILD-SPEC 6.3).
// Follows "Configure Microsoft Entra authentication for Foundry agent trace ingestion" (Microsoft Learn):
// category AppInsights, authType ProjectManagedIdentity, the full connection string in
// metadata.ApplicationInsightsConnectionString, and Monitoring Metrics Publisher for the project identity.
// A project allows only one AppInsights connection. The template's account-level ApiKey connection
// is switched off (createAppInsightsApiKeyConnection = false), so this is the only one. The connection
// name is fixed, so redeploying updates it in place.
// The template's application-insights-role-assignment.bicep grants the project identity Log Analytics
// Reader and Privileged Monitoring Data Reader; it doesn't grant Monitoring Metrics Publisher, so
// this module adds it.

@description('Name of the Foundry account.')
param foundryAccountName string

@description('Name of the Foundry project.')
param projectName string

@description('Name of the Application Insights component created by the Foundry template.')
param appInsightsName string

@description('Principal (object) ID of the Foundry project managed identity.')
param projectPrincipalId string

@description('azd environment name, used in the role assignment description so teardown can find it.')
param environmentName string

// Monitoring Metrics Publisher (ID given in BUILD-SPEC 6.3; confirmed with az role definition list).
var monitoringMetricsPublisherRoleId = '3913510d-42f4-4e42-8a64-420c390055eb'

resource account 'Microsoft.CognitiveServices/accounts@2025-04-01-preview' existing = {
  name: foundryAccountName
}

resource project 'Microsoft.CognitiveServices/accounts/projects@2025-04-01-preview' existing = {
  parent: account
  name: projectName
}

resource appInsights 'Microsoft.Insights/components@2020-02-02' existing = {
  name: appInsightsName
}

// Same API version as the vendored template's connections.
resource aiConnection 'Microsoft.CognitiveServices/accounts/projects/connections@2025-04-01-preview' = {
  parent: project
  name: 'appinsights-tracing'
  properties: {
    category: 'AppInsights'
    target: appInsights.id
    // Required by the Learn trace-ingestion guide; the Bicep type definitions for this API version
    // don't list ProjectManagedIdentity yet.
    #disable-next-line BCP036
    authType: 'ProjectManagedIdentity' // only ProjectManagedIdentity or ApiKey are accepted
    isSharedToAll: false
    metadata: {
      // ApiType and ResourceId aren't in the Learn list of required fields. They match the template's
      // own AppInsights connection, and the service accepted them (M2 deployment).
      ApiType: 'Azure'
      ResourceId: appInsights.id
      // Not a secret: "The connection string isn't considered a security token or key" (Azure Monitor docs).
      ApplicationInsightsConnectionString: appInsights.properties.ConnectionString
    }
  }
}

resource projectMetricsPublisher 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(appInsights.id, projectPrincipalId, monitoringMetricsPublisherRoleId)
  scope: appInsights
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', monitoringMetricsPublisherRoleId)
    principalId: projectPrincipalId
    principalType: 'ServicePrincipal'
    description: 'foundry-m365-demo:${environmentName}'
  }
}

output connectionName string = aiConnection.name
output connectionId string = aiConnection.id
