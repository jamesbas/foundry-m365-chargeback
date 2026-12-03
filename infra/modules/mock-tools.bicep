// Mock Snowflake MCP tool (BUILD-SPEC 6.9, M11). Deployed only when deployMockTools = true.
// - Internal Container Apps environment (workload profiles, Consumption) on the template's
//   mcp-subnet. Template 19 creates that subnet as a /24 delegated to Microsoft.App/environments
//   (checked in M11). Logs go to the workspace through diagnostic settings, not shared keys.
// - Container app mock-snowflake-mcp: ingress open to the VNet (the environment is internal),
//   HTTPS with the environment's certificate, min 1 / max 2 replicas, a user-assigned identity
//   with AcrPull on the template's registry and Monitoring Metrics Publisher on Application
//   Insights (local auth is off, so C6 spans export with this identity).
// - Until scripts/15-deploy-mock-tools.ps1 builds the real image, the app runs the Container
//   Apps quickstart image (mcr.microsoft.com/k8se/quickstart:latest, port 80; Learn quickstart).
// - Private DNS for the environment's default domain (aca-private-dns.bicep).

@description('Region (the Foundry VNet region).')
param location string

@description('Tags applied to every resource.')
param tags object

@description('Short name prefix.')
param namePrefix string

@description('Deterministic suffix.')
param resourceToken string

@description('Resource ID of the template mcp-subnet.')
param mcpSubnetId string

@description('Name of the template container registry.')
param containerRegistryName string

@description('Name of the Application Insights component.')
param appInsightsName string

@description('Resource ID of the Log Analytics workspace (diagnostic settings).')
param logAnalyticsWorkspaceId string

@description('Mock image (<registry>/mock-snowflake-mcp:<tag>). Empty means the placeholder image.')
param image string = ''

@allowed([
  'none'
  'entra'
])
@description('MOCK_AUTH_MODE for the server.')
param authMode string = 'none'

@description('Audience the server accepts in entra mode (app ID URI of the app registration). Manual step.')
param authAudience string = ''

@description('VNets to link the environment DNS zone to (Foundry VNet, jump box VNet).')
param vnetIds string[]

var placeholderImage = 'mcr.microsoft.com/k8se/quickstart:latest'
var usePlaceholder = empty(image)
var targetPort = usePlaceholder ? 80 : 8080
var acrPullRoleId = '7f951dda-4ed3-4680-a7ca-43fe172d538d'
var monitoringMetricsPublisherRoleId = '3913510d-42f4-4e42-8a64-420c390055eb'

resource registry 'Microsoft.ContainerRegistry/registries@2023-07-01' existing = {
  name: containerRegistryName
}

resource appInsights 'Microsoft.Insights/components@2020-02-02' existing = {
  name: appInsightsName
}

resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'id-${namePrefix}-mock-${resourceToken}'
  location: location
  tags: tags
}

resource acrPull 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(registry.id, identity.id, acrPullRoleId)
  scope: registry
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', acrPullRoleId)
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
    description: 'foundry-m365-demo:${tags['azd-env-name']}'
  }
}

resource telemetryPublisher 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(appInsights.id, identity.id, monitoringMetricsPublisherRoleId)
  scope: appInsights
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', monitoringMetricsPublisherRoleId)
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
    description: 'foundry-m365-demo:${tags['azd-env-name']}'
  }
}

resource environment 'Microsoft.App/managedEnvironments@2025-07-01' = {
  name: 'cae-${namePrefix}-mock-${resourceToken}'
  location: location
  tags: tags
  properties: {
    vnetConfiguration: {
      infrastructureSubnetId: mcpSubnetId
      internal: true
    }
    workloadProfiles: [
      {
        name: 'Consumption'
        workloadProfileType: 'Consumption'
      }
    ]
    appLogsConfiguration: {
      destination: 'azure-monitor'
    }
    zoneRedundant: false
  }
}

resource environmentDiagnostics 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: 'foundry-m365-demo-${tags['azd-env-name']}'
  scope: environment
  properties: {
    workspaceId: logAnalyticsWorkspaceId
    logs: [
      {
        categoryGroup: 'allLogs'
        enabled: true
      }
    ]
  }
}

resource app 'Microsoft.App/containerApps@2025-07-01' = {
  name: 'mock-snowflake-mcp'
  location: location
  tags: tags
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${identity.id}': {}
    }
  }
  properties: {
    managedEnvironmentId: environment.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        external: true
        targetPort: targetPort
        transport: 'http'
        allowInsecure: false
      }
      registries: usePlaceholder
        ? []
        : [
            {
              server: registry.properties.loginServer
              identity: identity.id
            }
          ]
    }
    template: {
      containers: [
        {
          name: 'mock-snowflake-mcp'
          image: usePlaceholder ? placeholderImage : image
          resources: {
            cpu: json('0.5')
            memory: '1Gi'
          }
          env: [
            {
              name: 'APPLICATIONINSIGHTS_CONNECTION_STRING'
              value: appInsights.properties.ConnectionString
            }
            {
              name: 'AZURE_CLIENT_ID'
              value: identity.properties.clientId
            }
            {
              name: 'MOCK_AUTH_MODE'
              value: authMode
            }
            {
              name: 'MOCK_AUTH_TENANT_ID'
              value: tenant().tenantId
            }
            {
              name: 'MOCK_AUTH_AUDIENCE'
              value: authAudience
            }
            {
              name: 'LOG_TOOL_ARGS'
              value: 'false'
            }
            {
              name: 'OTEL_SERVICE_NAME'
              value: 'mock-snowflake-mcp'
            }
          ]
          probes: usePlaceholder
            ? []
            : [
                {
                  type: 'Liveness'
                  httpGet: {
                    path: '/healthz'
                    port: 8080
                  }
                  periodSeconds: 30
                }
              ]
        }
      ]
      scale: {
        minReplicas: 1
        maxReplicas: 2
      }
    }
  }
  dependsOn: [
    acrPull
    telemetryPublisher
  ]
}

module dns 'aca-private-dns.bicep' = {
  name: 'aca-private-dns-${resourceToken}'
  params: {
    zoneName: environment.properties.defaultDomain
    staticIp: environment.properties.staticIp
    vnetIds: vnetIds
    tags: tags
  }
}

output containerAppName string = app.name
output environmentName string = environment.name
output identityClientId string = identity.properties.clientId
output identityId string = identity.id
output mcpUrl string = 'https://${app.properties.configuration.ingress.fqdn}/mcp'
output baseUrl string = 'https://${app.properties.configuration.ingress.fqdn}'
output usesPlaceholderImage bool = usePlaceholder
