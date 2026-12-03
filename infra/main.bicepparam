// Parameters for infra/main.bicep (BUILD-SPEC section 5).
// Every value can be overridden per azd environment with `azd env set <NAME> <value>`; the
// second argument of readEnvironmentVariable() is the spec default.
// azd compiles this file with the azd environment values (.azure/<env>/.env) in the process
// environment, so readEnvironmentVariable() sees them. Confirmed in the azd source
// (cli/azd/pkg/infra/provisioning/bicep/bicep_provider.go: BuildBicepParam(ctx, path, p.env.Environ())).
// For the V7 fallback (az deployment group create), use a copy of env/demo.bicepparam.example.
using './main.bicep'

param environmentName = readEnvironmentVariable('AZURE_ENV_NAME')
param location = readEnvironmentVariable('AZURE_LOCATION', 'eastus2')
param namePrefix = readEnvironmentVariable('NAME_PREFIX', 'fmpc')

param modelName = readEnvironmentVariable('MODEL_NAME', 'gpt-4.1')
param modelVersion = readEnvironmentVariable('MODEL_VERSION', '2025-04-14')
param modelSkuName = readEnvironmentVariable('MODEL_SKU_NAME', 'GlobalStandard')
param modelCapacity = int(readEnvironmentVariable('MODEL_CAPACITY', '30'))
// JSON array; the default (main.bicep) adds gpt-6.2-sol. Set ADDITIONAL_MODELS to '[]' for none.
param additionalModels = json(readEnvironmentVariable('ADDITIONAL_MODELS', '[{"name":"gpt-6.2-sol","version":"2026-11-17","skuName":"GlobalStandard","capacity":30}]'))
param hostedAgentModelDeploymentName = readEnvironmentVariable('HOSTED_AGENT_MODEL', 'gpt-6.2-sol')

param logRetentionDays = int(readEnvironmentVariable('LOG_RETENTION_DAYS', '30'))
param appInsightsIngestionPublic = bool(readEnvironmentVariable('APP_INSIGHTS_INGESTION_PUBLIC', 'false'))

param deployJumpbox = bool(readEnvironmentVariable('DEPLOY_JUMPBOX', 'true'))
// Jump box settings (BUILD-SPEC 6.7). JUMPBOX_SSH_PUBLIC_KEY holds the public key only.
param jumpboxLocation = readEnvironmentVariable('JUMPBOX_LOCATION', '')
param jumpboxVmSize = readEnvironmentVariable('JUMPBOX_VM_SIZE', 'Standard_B2s')
param jumpboxVnetAddressPrefix = readEnvironmentVariable('JUMPBOX_VNET_ADDRESS_PREFIX', '10.250.0.0/24')
param jumpboxAdminUsername = readEnvironmentVariable('JUMPBOX_ADMIN_USERNAME', 'azureuser')
param jumpboxSshPublicKey = readEnvironmentVariable('JUMPBOX_SSH_PUBLIC_KEY', '')
param useDataCollectionEndpoint = bool(readEnvironmentVariable('USE_DATA_COLLECTION_ENDPOINT', 'false'))
param deployCollector = bool(readEnvironmentVariable('DEPLOY_COLLECTOR', 'true'))
param useGraphBicepExtension = bool(readEnvironmentVariable('USE_GRAPH_BICEP_EXTENSION', 'true'))
param syncUserDirectory = bool(readEnvironmentVariable('SYNC_USER_DIRECTORY', 'false'))
param collectorScheduleCron = readEnvironmentVariable('COLLECTOR_SCHEDULE_CRON', '0 0 * * * *')
param auditOperations = readEnvironmentVariable('AUDIT_OPERATIONS', 'CopilotInteraction,ConnectedAIAppInteraction')

param enableContainerRegistry = bool(readEnvironmentVariable('ENABLE_CONTAINER_REGISTRY', 'true'))
param developerIpCidr = readEnvironmentVariable('DEVELOPER_IP_CIDR', '')
param enableKeyVault = bool(readEnvironmentVariable('ENABLE_KEY_VAULT', 'false'))
param enableModelGateway = bool(readEnvironmentVariable('ENABLE_MODEL_GATEWAY', 'false'))

// Optional tool path (M11 mock Snowflake MCP, M12 APIM tool gateway). Both off by default.
param deployMockTools = bool(readEnvironmentVariable('DEPLOY_MOCK_TOOLS', 'false'))
param mockToolsAuthMode = readEnvironmentVariable('MOCK_TOOLS_AUTH_MODE', 'none')
// Set by scripts/15-deploy-mock-tools.ps1 after the first build.
param mockToolsImage = readEnvironmentVariable('MOCK_MCP_IMAGE', '')
param deployToolGateway = bool(readEnvironmentVariable('DEPLOY_TOOL_GATEWAY', 'false'))
param apimSku = readEnvironmentVariable('APIM_SKU', 'Developer')
// Required when DEPLOY_TOOL_GATEWAY is true. Set it in the azd environment, never in the repo.
param apimPublisherEmail = readEnvironmentVariable('APIM_PUBLISHER_EMAIL', '')
param apimSubnetPrefix = readEnvironmentVariable('APIM_SUBNET_PREFIX', '')

// JSON array of Entra object IDs, for example: azd env set OPERATOR_PRINCIPAL_IDS '["<object ID>"]'
param operatorPrincipalIds = json(readEnvironmentVariable('OPERATOR_PRINCIPAL_IDS', '[]'))
param testUserGroupId = readEnvironmentVariable('TEST_USER_GROUP_ID', '')

param mockToolsAuthAudience = readEnvironmentVariable('MOCK_AUTH_AUDIENCE', '')
