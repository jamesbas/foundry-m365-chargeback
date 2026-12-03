// Chargeback workbook (BUILD-SPEC 6.6, 11.1): workbooks/chargeback.workbook.json as a shared
// Azure Monitor workbook on the Log Analytics workspace. Its queries call the saved functions
// from kql-functions.bicep. The JSON's fallbackResourceIds placeholder becomes the workspace ID.

@description('Region of the workbook (the workspace region).')
param location string

@description('Tags applied to the workbook.')
param tags object

@description('Resource ID of the Log Analytics workspace.')
param workspaceId string

@description('azd environment name, used for the workbook name and display name.')
param environmentName string

var serializedData = replace(loadTextContent('../../workbooks/chargeback.workbook.json'), '__WORKSPACE_ID__', workspaceId)

resource workbook 'Microsoft.Insights/workbooks@2023-06-01' = {
  name: guid(resourceGroup().id, environmentName, 'chargeback-workbook')
  location: location
  tags: tags
  kind: 'shared'
  properties: {
    displayName: 'Foundry M365 chargeback (${environmentName})'
    category: 'workbook'
    sourceId: workspaceId
    serializedData: serializedData
    version: '1.0'
  }
}

output workbookId string = workbook.id
output workbookName string = workbook.name
