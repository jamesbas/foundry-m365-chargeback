// Observability core (BUILD-SPEC 6.2).
// Reuses the Log Analytics workspace, Application Insights and Azure Monitor Private Link Scope
// that the vendored template 19 creates; it doesn't create a second Application Insights.
// The 6.2 settings (DisableLocalAuth, ingestion mode, retention) are applied in the vendored
// module through template parameters (infra/foundry/SOURCE.md). This module adds the Foundry
// account diagnostic settings and outputs the values later modules and scripts need.

@description('Name of the Log Analytics workspace created by the Foundry template.')
param logAnalyticsWorkspaceName string

@description('Name of the Application Insights component created by the Foundry template.')
param appInsightsName string

@description('Name of the Foundry account.')
param foundryAccountName string

@description('azd environment name, used in the diagnostic setting name.')
param environmentName string

resource logAnalytics 'Microsoft.OperationalInsights/workspaces@2023-09-01' existing = {
  name: logAnalyticsWorkspaceName
}

resource appInsights 'Microsoft.Insights/components@2020-02-02' existing = {
  name: appInsightsName
}

resource foundryAccount 'Microsoft.CognitiveServices/accounts@2025-04-01-preview' existing = {
  name: foundryAccountName
}

// All logs and all metrics from the Foundry account to the demo workspace, next to the traces.
// Diagnostic settings don't take tags; teardown removes them with the account.
// The RequestResponse category (part of allLogs) carries request metadata, not prompt or reply
// text: after the M2 test calls, no AzureDiagnostics row from the account contained the prompt.
resource foundryDiagnostics 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: 'foundry-m365-demo-${environmentName}'
  scope: foundryAccount
  properties: {
    workspaceId: logAnalytics.id
    logs: [
      {
        categoryGroup: 'allLogs'
        enabled: true
      }
    ]
    metrics: [
      {
        category: 'AllMetrics'
        enabled: true
      }
    ]
  }
}

output logAnalyticsWorkspaceId string = logAnalytics.id
output logAnalyticsWorkspaceName string = logAnalytics.name
output logAnalyticsCustomerId string = logAnalytics.properties.customerId
output appInsightsId string = appInsights.id
output appInsightsName string = appInsights.name
output foundryDiagnosticSettingName string = foundryDiagnostics.name
