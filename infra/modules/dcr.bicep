// Data collection rule for the custom tables (BUILD-SPEC 6.4).
// One Direct DCR with a stream per table (Custom-<Table>), transformKql 'source', and the
// workspace as destination. A Direct DCR exposes its own logs ingestion endpoint
// ("Structure of a data collection rule", Microsoft Learn), so no data collection endpoint (DCE)
// is needed for public ingestion from the laptop. Learn: "You only need a DCE when you're
// connecting to a Log Analytics workspace using private link". Set useDataCollectionEndpoint
// (and add the DCE to the private link scope) for uploads from inside the VNet.
// Role assignments on the DCR live in rbac.bicep (operators) and audit-collector.bicep (M6).

@description('Region of the DCR. Must match the workspace region.')
param location string

@description('Tags applied to every resource in this module.')
param tags object

@description('DCR name.')
param dcrName string

@description('Resource ID of the Log Analytics workspace.')
param workspaceId string

@description('Custom tables and their column schemas (output of custom-tables.bicep).')
param tables array

@description('Also create a data collection endpoint and attach it to the DCR (needed for ingestion over private link).')
param useDataCollectionEndpoint bool = false

@description('DCE name, used when useDataCollectionEndpoint is true.')
param dceName string = ''

resource dce 'Microsoft.Insights/dataCollectionEndpoints@2023-03-11' = if (useDataCollectionEndpoint) {
  name: dceName
  location: location
  tags: tags
  properties: {
    networkAcls: {
      publicNetworkAccess: 'Enabled'
    }
  }
}

resource dcr 'Microsoft.Insights/dataCollectionRules@2023-03-11' = {
  name: dcrName
  location: location
  tags: tags
  kind: 'Direct'
  properties: {
    description: 'Logs Ingestion API streams for the Foundry M365 chargeback demo custom tables.'
    dataCollectionEndpointId: useDataCollectionEndpoint ? dce.id : null
    streamDeclarations: toObject(tables, t => 'Custom-${t.name}', t => { columns: t.columns })
    destinations: {
      logAnalytics: [
        {
          name: 'demoWorkspace'
          workspaceResourceId: workspaceId
        }
      ]
    }
    dataFlows: [
      for t in tables: {
        streams: [
          'Custom-${t.name}'
        ]
        destinations: [
          'demoWorkspace'
        ]
        transformKql: 'source'
        outputStream: 'Custom-${t.name}'
      }
    ]
  }
}

output dcrId string = dcr.id
output dcrName string = dcr.name
output dcrImmutableId string = dcr.properties.immutableId
#disable-next-line BCP318
output logsIngestionEndpoint string = useDataCollectionEndpoint ? dce.properties.logsIngestion.endpoint : dcr.properties.endpoints.logsIngestion
output streamNames array = [for t in tables: 'Custom-${t.name}']
