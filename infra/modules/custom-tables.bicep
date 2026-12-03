// Custom Log Analytics tables (BUILD-SPEC 6.4 and 9.2).
// Each table has an explicit schema and the Analytics plan, and keeps the workspace retention.
// The schemas are also output so dcr.bicep declares one matching stream per table.
// Tables don't take tags; they go with the workspace on teardown.

@description('Name of the Log Analytics workspace created by the Foundry template.')
param logAnalyticsWorkspaceName string

var tables = [
  {
    // C1: Purview audit records from the audit collector (BUILD-SPEC 9.2).
    name: 'CopilotAudit_CL'
    columns: [
      { name: 'TimeGenerated', type: 'datetime' }
      { name: 'RecordId', type: 'string' }
      { name: 'Operation', type: 'string' }
      { name: 'RecordType', type: 'string' }
      { name: 'UserId', type: 'string' } // Entra object ID when the record carries a GUID (collector/mapper.py), else empty
      { name: 'UserUpn', type: 'string' }
      { name: 'AgentId', type: 'string' }
      { name: 'AgentName', type: 'string' }
      { name: 'AgentVersion', type: 'string' }
      { name: 'AppIdentity', type: 'string' }
      { name: 'AppHost', type: 'string' }
      { name: 'ThreadId', type: 'string' }
      { name: 'ClientRegion', type: 'string' }
      { name: 'RawAuditData', type: 'dynamic' }
    ]
  }
  {
    // C2 (optional): Microsoft 365 Agents usage report CSV, "Users and agent details" table
    // (BUILD-SPEC 9.2); scripts/51-import-agents-usage-csv.py maps the documented columns.
    name: 'AgentsUsageReport_CL'
    columns: [
      { name: 'TimeGenerated', type: 'datetime' }
      { name: 'ReportRefreshDate', type: 'datetime' }
      { name: 'ReportPeriod', type: 'string' }
      { name: 'UserUpn', type: 'string' }
      { name: 'AgentName', type: 'string' }
      { name: 'AgentId', type: 'string' }
      { name: 'LastActivityDate', type: 'datetime' }
      { name: 'ActivityCount', type: 'long' }
      { name: 'RawRow', type: 'dynamic' }
    ]
  }
  {
    name: 'ModelPricing_CL'
    columns: [
      { name: 'TimeGenerated', type: 'datetime' }
      { name: 'ModelPrefix', type: 'string' }
      { name: 'DeploymentType', type: 'string' }
      { name: 'InputPer1M', type: 'real' }
      { name: 'CachedInputPer1M', type: 'real' }
      { name: 'OutputPer1M', type: 'real' }
      { name: 'Currency', type: 'string' }
      { name: 'EffectiveFrom', type: 'datetime' }
      { name: 'Source', type: 'string' }
      // Optional long-context tier (BUILD-SPEC 9.2, 11.2): requests whose input tokens exceed
      // LongContextThreshold use the Long* prices. Null threshold: tier not applied.
      { name: 'LongContextThreshold', type: 'long' }
      { name: 'LongInputPer1M', type: 'real' }
      { name: 'LongCachedInputPer1M', type: 'real' }
      { name: 'LongOutputPer1M', type: 'real' }
    ]
  }
  {
    name: 'AgentCatalog_CL'
    columns: [
      { name: 'TimeGenerated', type: 'datetime' }
      { name: 'FoundryAgentName', type: 'string' }
      { name: 'FoundryAgentVersion', type: 'string' }
      { name: 'DisplayName', type: 'string' }
      { name: 'M365AppId', type: 'string' }
      { name: 'BotId', type: 'string' }
      { name: 'TitleId', type: 'string' }
      { name: 'PublishScope', type: 'string' }
      { name: 'OwnerCostCenter', type: 'string' }
      { name: 'Owner', type: 'string' }
      { name: 'ProjectName', type: 'string' }
    ]
  }
  {
    name: 'UserDirectory_CL'
    columns: [
      { name: 'TimeGenerated', type: 'datetime' }
      { name: 'UserId', type: 'string' }
      { name: 'UserUpn', type: 'string' }
      { name: 'Department', type: 'string' }
      { name: 'CostCenter', type: 'string' }
      { name: 'Source', type: 'string' }
    ]
  }
]

resource workspace 'Microsoft.OperationalInsights/workspaces@2023-09-01' existing = {
  name: logAnalyticsWorkspaceName
}

resource customTables 'Microsoft.OperationalInsights/workspaces/tables@2023-09-01' = [
  for t in tables: {
    parent: workspace
    name: t.name
    properties: {
      plan: 'Analytics'
      schema: {
        name: t.name
        columns: t.columns
      }
    }
  }
]

@description('Table names and column schemas, used by dcr.bicep for the stream declarations.')
output tables array = [for (t, i) in tables: { name: customTables[i].name, columns: t.columns }]
