// APIM tool gateway (BUILD-SPEC 6.10, M12). Deployed only when deployToolGateway = true (requires
// deployMockTools and deployJumpbox). Sits in front of the mock MCP server, not the agent, so
// Method 2 is unchanged. Mirrors a customer's APIM in front of Snowflake MCP and shows C6 the way the customer
// captures it.
// - Developer SKU, system-assigned identity, internal VNet mode in apim-subnet of the jump box VNet
//   (jumpbox.bicep). The vendored template's VNet re-applies its subnet list on every provision,
//   so a subnet added there wouldn't survive; the jump box VNet is peered with the Foundry VNet,
//   so Foundry's data proxy and the jump box both reach the gateway. No public IP resource:
//   Learn ("internal mode"): since May 2024 one isn't needed in internal mode.
// - Private DNS: a zone for the gateway host only (<name>.azure-api.net, never the whole
//   azure-api.net zone; Learn "DNS configuration for internal Virtual Network scenarios"), with an
//   apex A record to the private IP, linked to both VNets.
// - HTTP API /snowflake-mcp passing GET, POST and DELETE through to the mock, no subscription key,
//   policy apim/policies/mcp-tool-gateway.xml.
// - Application Insights logger with the managed identity (connection string plus
//   identityClientId SystemAssigned; Learn "How to integrate Azure API Management with Azure
//   Application Insights"), 100% sampling, custom metrics on, no bodies. Gateway logs also go to
//   ApiManagementGatewayLogs through the azuremonitor logger and diagnostic plus a
//   resource-specific diagnostic setting.

@description('Region (the jump box VNet region).')
param location string

@description('Tags applied to every resource.')
param tags object

@description('Short name prefix.')
param namePrefix string

@description('Deterministic suffix.')
param resourceToken string

@description('APIM SKU (Developer for the demo; must support internal VNet mode).')
param skuName string = 'Developer'

@description('Publisher email, required by APIM.')
param publisherEmail string

@description('Resource ID of apim-subnet.')
param subnetId string

@description('Base URL of the mock (https://<fqdn>), without /mcp.')
param backendUrl string

@description('Name of the Application Insights component.')
param appInsightsName string

@description('Resource ID of the Log Analytics workspace.')
param logAnalyticsWorkspaceId string

@description('VNets to link the gateway host zone to (Foundry VNet, jump box VNet).')
param vnetIds string[]

@allowed([
  'none'
  'entra'
])
@description('Token validation in the policy (named value mock-auth-mode).')
param authMode string = 'none'

@description('Audience accepted in entra mode.')
param authAudience string = ''

var apimName = 'apim-${namePrefix}-${resourceToken}'
var monitoringMetricsPublisherRoleId = '3913510d-42f4-4e42-8a64-420c390055eb'

resource appInsights 'Microsoft.Insights/components@2020-02-02' existing = {
  name: appInsightsName
}

resource apim 'Microsoft.ApiManagement/service@2024-05-01' = {
  name: apimName
  location: location
  tags: tags
  sku: {
    name: skuName
    capacity: 1
  }
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    publisherEmail: publisherEmail
    publisherName: 'Foundry M365 chargeback demo'
    virtualNetworkType: 'Internal'
    virtualNetworkConfiguration: {
      subnetResourceId: subnetId
    }
  }
}

resource telemetryPublisher 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(appInsights.id, apim.id, monitoringMetricsPublisherRoleId)
  scope: appInsights
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', monitoringMetricsPublisherRoleId)
    principalId: apim.identity.principalId
    principalType: 'ServicePrincipal'
    description: 'foundry-m365-demo:${tags['azd-env-name']}'
  }
}

resource logger 'Microsoft.ApiManagement/service/loggers@2024-05-01' = {
  parent: apim
  name: 'appinsights'
  properties: {
    loggerType: 'applicationInsights'
    description: 'Application Insights with the APIM managed identity (local auth is off).'
    resourceId: appInsights.id
    credentials: {
      connectionString: appInsights.properties.ConnectionString
      identityClientId: 'SystemAssigned'
    }
  }
  dependsOn: [
    telemetryPublisher
  ]
}

resource diagnostics 'Microsoft.ApiManagement/service/diagnostics@2024-05-01' = {
  parent: apim
  name: 'applicationinsights'
  properties: {
    loggerId: logger.id
    alwaysLog: 'allErrors'
    httpCorrelationProtocol: 'W3C'
    verbosity: 'information'
    metrics: true
    sampling: {
      samplingType: 'fixed'
      percentage: 100
    }
    frontend: {
      request: { body: { bytes: 0 } }
      response: { body: { bytes: 0 } }
    }
    backend: {
      request: { body: { bytes: 0 } }
      response: { body: { bytes: 0 } }
    }
  }
}

resource namedAuthMode 'Microsoft.ApiManagement/service/namedValues@2024-05-01' = {
  parent: apim
  name: 'mock-auth-mode'
  properties: {
    displayName: 'mock-auth-mode'
    value: authMode
  }
}

resource namedTenant 'Microsoft.ApiManagement/service/namedValues@2024-05-01' = {
  parent: apim
  name: 'gateway-tenant-id'
  properties: {
    displayName: 'gateway-tenant-id'
    value: tenant().tenantId
  }
}

resource namedAudience 'Microsoft.ApiManagement/service/namedValues@2024-05-01' = {
  parent: apim
  name: 'mock-auth-audience'
  properties: {
    displayName: 'mock-auth-audience'
    value: empty(authAudience) ? 'none' : authAudience
  }
}

resource api 'Microsoft.ApiManagement/service/apis@2024-05-01' = {
  parent: apim
  name: 'mock-snowflake-mcp'
  properties: {
    displayName: 'Mock Snowflake MCP (synthetic data)'
    path: 'snowflake-mcp'
    protocols: [
      'https'
    ]
    serviceUrl: backendUrl
    subscriptionRequired: false
    apiType: 'http'
  }
}

resource operations 'Microsoft.ApiManagement/service/apis/operations@2024-05-01' = [
  for method in [
    'POST'
    'GET'
    'DELETE'
  ]: {
    parent: api
    name: 'mcp-${toLower(method)}'
    properties: {
      displayName: '${method} /*'
      method: method
      urlTemplate: '/*'
    }
  }
]

resource apiPolicy 'Microsoft.ApiManagement/service/apis/policies@2024-05-01' = {
  parent: api
  name: 'policy'
  properties: {
    format: 'rawxml'
    value: loadTextContent('../../apim/policies/mcp-tool-gateway.xml')
  }
  dependsOn: [
    namedAuthMode
    namedTenant
    namedAudience
  ]
}

resource apiDiagnostics 'Microsoft.ApiManagement/service/apis/diagnostics@2024-05-01' = {
  parent: api
  name: 'applicationinsights'
  properties: {
    loggerId: logger.id
    alwaysLog: 'allErrors'
    httpCorrelationProtocol: 'W3C'
    verbosity: 'information'
    metrics: true
    sampling: {
      samplingType: 'fixed'
      percentage: 100
    }
    frontend: {
      request: { body: { bytes: 0 } }
      response: { body: { bytes: 0 } }
    }
    backend: {
      request: { body: { bytes: 0 } }
      response: { body: { bytes: 0 } }
    }
  }
  dependsOn: [
    diagnostics
  ]
}

// Resource logs (ApiManagementGatewayLogs) need the built-in azureMonitor logger and an
// 'azuremonitor' diagnostic as well as the diagnostic setting below. The portal creates both when
// you add a diagnostic setting; ARM doesn't (M12: no gateway rows arrived without them). Learn:
// "Modify API logging settings" (Monitor API Management) and the Az.ApiManagement diagnostic
// examples (DiagnosticId azuremonitor, LoggerId azuremonitor).
resource azureMonitorLogger 'Microsoft.ApiManagement/service/loggers@2024-05-01' = {
  parent: apim
  name: 'azuremonitor'
  properties: {
    loggerType: 'azureMonitor'
    description: 'Resource logs through the diagnostic setting (ApiManagementGatewayLogs).'
  }
}

resource azureMonitorDiagnostics 'Microsoft.ApiManagement/service/diagnostics@2024-05-01' = {
  parent: apim
  name: 'azuremonitor'
  properties: {
    loggerId: azureMonitorLogger.id
    verbosity: 'information'
    logClientIp: true
    sampling: {
      samplingType: 'fixed'
      percentage: 100
    }
    frontend: {
      request: { body: { bytes: 0 } }
      response: { body: { bytes: 0 } }
    }
    backend: {
      request: { body: { bytes: 0 } }
      response: { body: { bytes: 0 } }
    }
  }
}

resource gatewayLogs 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: 'foundry-m365-demo-${tags['azd-env-name']}'
  scope: apim
  properties: {
    workspaceId: logAnalyticsWorkspaceId
    logAnalyticsDestinationType: 'Dedicated'
    logs: [
      {
        category: 'GatewayLogs'
        enabled: true
      }
    ]
  }
}

resource zone 'Microsoft.Network/privateDnsZones@2024-06-01' = {
  name: '${apimName}.azure-api.net'
  location: 'global'
  tags: tags
}

resource apex 'Microsoft.Network/privateDnsZones/A@2024-06-01' = {
  parent: zone
  name: '@'
  properties: {
    ttl: 300
    aRecords: [
      {
        ipv4Address: apim.properties.privateIPAddresses[0]
      }
    ]
  }
}

resource links 'Microsoft.Network/privateDnsZones/virtualNetworkLinks@2024-06-01' = [
  for (vnetId, i) in vnetIds: {
    parent: zone
    name: 'link-${i}-${last(split(vnetId, '/'))}'
    location: 'global'
    tags: tags
    properties: {
      registrationEnabled: false
      virtualNetwork: {
        id: vnetId
      }
    }
  }
]

output apimName string = apim.name
output gatewayUrl string = apim.properties.gatewayUrl
output mcpUrl string = '${apim.properties.gatewayUrl}/snowflake-mcp/mcp'
output privateIp string = apim.properties.privateIPAddresses[0]
