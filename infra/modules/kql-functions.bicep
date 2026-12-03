// Saved KQL functions (BUILD-SPEC 6.6 and 10): every kql/fn_*.kql file as a workspace saved search
// with a function alias and the parameters from kql/functions.json.
// loadTextContent() needs a compile-time constant path, so each file is listed below; a pytest
// check (tests/kql/test_kql_manifest.py) keeps this list, the manifest and the files in step.

@description('Name of the Log Analytics workspace.')
param logAnalyticsWorkspaceName string

@description('azd environment name, used in the saved search tags.')
param environmentName string

var manifest = loadJsonContent('../../kql/functions.json')
var queries = {
  fn_FoundrySpans: loadTextContent('../../kql/fn_FoundrySpans.kql')
  fn_ModelUsage: loadTextContent('../../kql/fn_ModelUsage.kql')
  fn_PricedUsage: loadTextContent('../../kql/fn_PricedUsage.kql')
  fn_AuditInteractions: loadTextContent('../../kql/fn_AuditInteractions.kql')
  fn_PlatformUserMap: loadTextContent('../../kql/fn_PlatformUserMap.kql')
  fn_Fix3Allocation: loadTextContent('../../kql/fn_Fix3Allocation.kql')
  fn_Showback: loadTextContent('../../kql/fn_Showback.kql')
  fn_Chargeback: loadTextContent('../../kql/fn_Chargeback.kql')
  fn_AttributionCoverage: loadTextContent('../../kql/fn_AttributionCoverage.kql')
  fn_ToolCalls: loadTextContent('../../kql/fn_ToolCalls.kql')
}

resource workspace 'Microsoft.OperationalInsights/workspaces@2023-09-01' existing = {
  name: logAnalyticsWorkspaceName
}

resource functions 'Microsoft.OperationalInsights/workspaces/savedSearches@2023-09-01' = [
  for f in manifest.functions: {
    parent: workspace
    name: f.name
    properties: {
      category: 'Foundry M365 chargeback'
      displayName: f.name
      functionAlias: f.name
      functionParameters: empty(f.parameters) ? null : f.parameters
      query: queries[f.name]
      version: 2
      tags: [
        { name: 'azd-env-name', value: environmentName }
      ]
    }
  }
]

output functionNames array = [for f in manifest.functions: f.name]
