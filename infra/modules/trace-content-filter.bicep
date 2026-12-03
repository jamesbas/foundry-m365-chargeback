// Trace content filter (BUILD-SPEC 13, "No message content").
// Foundry server-side traces (C3, AppRoleName "responsesapi") record prompt and reply text in
// gen_ai.input.messages and gen_ai.output.messages, and the project has no documented switch to
// turn that off (Learn: "Tracing and data handling"). This workspace transformation DCR removes
// the message attributes at ingestion, before they're stored. Token counts, IDs and the C4
// chargeback.* attributes are untouched.
// Learn ("Create a transformation in Azure Monitor"): kind WorkspaceTransforms, empty
// dataSources, exactly one Log Analytics destination. AppDependencies, AppRequests and AppTraces
// support workspace transformations, and transformations support bag_remove_keys().
// The workspace belongs to the vendored template, so scripts/07-protect-trace-content.ps1
// (azd postprovision hook) sets it as the workspace's default DCR.

@description('Region of the DCR (the workspace region).')
param location string

@description('Tags applied to the DCR.')
param tags object

@description('Name of the workspace transformation DCR.')
param dcrName string

@description('Resource ID of the Log Analytics workspace.')
param workspaceId string

// Top-level attribute names only: bag_remove_keys() doesn't traverse nested paths.
var contentKeys = [
  'gen_ai.input.messages'
  'gen_ai.output.messages'
  'gen_ai.system_instructions'
  'gen_ai.tool.call.arguments'
  'gen_ai.tool.call.result'
  'gen_ai.prompt'
  'gen_ai.completion'
]
var transformKql = 'source | extend Properties = bag_remove_keys(Properties, parse_json(\'${string(contentKeys)}\'))'
var tables = [
  'AppDependencies'
  'AppRequests'
  'AppTraces'
]

resource dcr 'Microsoft.Insights/dataCollectionRules@2023-03-11' = {
  name: dcrName
  location: location
  tags: tags
  kind: 'WorkspaceTransforms'
  properties: {
    dataSources: {}
    destinations: {
      logAnalytics: [
        {
          name: 'workspace'
          workspaceResourceId: workspaceId
        }
      ]
    }
    dataFlows: [
      for t in tables: {
        streams: [
          'Microsoft-Table-${t}'
        ]
        destinations: [
          'workspace'
        ]
        transformKql: transformKql
      }
    ]
  }
}

output dcrId string = dcr.id
output dcrName string = dcr.name
output removedKeys string[] = contentKeys
