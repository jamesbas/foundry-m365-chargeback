// Operator role assignments (BUILD-SPEC 6.8, Bicep rows).
// Role IDs were looked up by name with `az role definition list --name` (BUILD-SPEC 6.8):
//   Foundry User (formerly Azure AI User)  53ca6127-db72-4b80-b1b0-d745d6d5456d
//   AcrPush                                8311e382-0749-4cb8-b61a-304f252e45ec
//   Monitoring Metrics Publisher           3913510d-42f4-4e42-8a64-420c390055eb
//   Log Analytics Reader                   73c42c96-874c-492b-b04d-ab87d138a893
//   Privileged Monitoring Data Reader      dbc9c667-e97f-4491-aee6-90b9cf960190
//   Foundry Project Manager                eadc314b-1a2d-4efa-be10-5d325db5065e
// Every assignment's description is foundry-m365-demo:<environmentName> so teardown can find it.
// Rows covered elsewhere: project identity (foundry-appinsights-connection.bicep), collector
// identity (audit-collector.bicep, graph-permissions.bicep or script 05), agent identity
// (script 25), test users (script 40), mock tool and APIM (M11, M12).

@description('Entra object IDs of the operators (users or groups).')
param operatorPrincipalIds string[]

@description('azd environment name, used in the role assignment descriptions.')
param environmentName string

@description('Name of the Foundry account.')
param foundryAccountName string

@description('Name of the Foundry project.')
param projectName string

@description('Name of the private container registry. Empty when the registry is disabled.')
param containerRegistryName string

@description('Name of the data collection rule.')
param dcrName string

@description('Name of the Log Analytics workspace.')
param logAnalyticsWorkspaceName string

@description('Also grant Privileged Monitoring Data Reader on the workspace (only needed if its tables are protected).')
param grantPrivilegedMonitoringDataReader bool = false

@description('Also grant Foundry Project Manager on the project (only when an MCP project connection is created, mockToolsAuthMode = entra).')
param grantFoundryProjectManager bool = false

var roles = {
  foundryUser: '53ca6127-db72-4b80-b1b0-d745d6d5456d'
  acrPush: '8311e382-0749-4cb8-b61a-304f252e45ec'
  monitoringMetricsPublisher: '3913510d-42f4-4e42-8a64-420c390055eb'
  logAnalyticsReader: '73c42c96-874c-492b-b04d-ab87d138a893'
  privilegedMonitoringDataReader: 'dbc9c667-e97f-4491-aee6-90b9cf960190'
  foundryProjectManager: 'eadc314b-1a2d-4efa-be10-5d325db5065e'
}
var assignmentDescription = 'foundry-m365-demo:${environmentName}'

resource account 'Microsoft.CognitiveServices/accounts@2025-04-01-preview' existing = {
  name: foundryAccountName
}

resource project 'Microsoft.CognitiveServices/accounts/projects@2025-04-01-preview' existing = {
  parent: account
  name: projectName
}

resource registry 'Microsoft.ContainerRegistry/registries@2023-07-01' existing = if (!empty(containerRegistryName)) {
  name: containerRegistryName
}

resource dcr 'Microsoft.Insights/dataCollectionRules@2023-03-11' existing = {
  name: dcrName
}

resource workspace 'Microsoft.OperationalInsights/workspaces@2023-09-01' existing = {
  name: logAnalyticsWorkspaceName
}

// Create, deploy and publish agents.
resource foundryUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = [
  for id in operatorPrincipalIds: {
    name: guid(project.id, id, roles.foundryUser)
    scope: project
    properties: {
      roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.foundryUser)
      principalId: id
      description: assignmentDescription
    }
  }
]

// Push the hosted agent and mock images from the jump box.
resource acrPush 'Microsoft.Authorization/roleAssignments@2022-04-01' = [
  for id in (empty(containerRegistryName) ? [] : operatorPrincipalIds): {
    name: guid(registry.id, id, roles.acrPush)
    scope: registry
    properties: {
      roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.acrPush)
      principalId: id
      description: assignmentDescription
    }
  }
]

// Load prices and the agent catalog through the Logs Ingestion API.
resource dcrPublisher 'Microsoft.Authorization/roleAssignments@2022-04-01' = [
  for id in operatorPrincipalIds: {
    name: guid(dcr.id, id, roles.monitoringMetricsPublisher)
    scope: dcr
    properties: {
      roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.monitoringMetricsPublisher)
      principalId: id
      description: assignmentDescription
    }
  }
]

// Query traces and use the workbook.
resource workspaceReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = [
  for id in operatorPrincipalIds: {
    name: guid(workspace.id, id, roles.logAnalyticsReader)
    scope: workspace
    properties: {
      roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.logAnalyticsReader)
      principalId: id
      description: assignmentDescription
    }
  }
]

resource privilegedReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = [
  for id in (grantPrivilegedMonitoringDataReader ? operatorPrincipalIds : []): {
    name: guid(workspace.id, id, roles.privilegedMonitoringDataReader)
    scope: workspace
    properties: {
      roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.privilegedMonitoringDataReader)
      principalId: id
      description: assignmentDescription
    }
  }
]

resource projectManager 'Microsoft.Authorization/roleAssignments@2022-04-01' = [
  for id in (grantFoundryProjectManager ? operatorPrincipalIds : []): {
    name: guid(project.id, id, roles.foundryProjectManager)
    scope: project
    properties: {
      roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.foundryProjectManager)
      principalId: id
      description: assignmentDescription
    }
  }
]
