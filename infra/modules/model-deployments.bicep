// Extra model deployments in the Foundry account (BUILD-SPEC 5). The vendored template deploys
// only the primary model (modelName); this module adds the others without changing infra/foundry.
// Model names, versions and SKUs come from the account's model list
// (az cognitiveservices account list-models), not from memory.

@description('Name of the Foundry account created by the Foundry template.')
param foundryAccountName string

@description('Tags applied to every deployment.')
param tags object

@description('Deployments to add: [{ name, version, skuName, capacity }]. The deployment name equals the model name.')
param models array

resource account 'Microsoft.CognitiveServices/accounts@2025-04-01-preview' existing = {
  name: foundryAccountName
}

// One at a time: the account rejects concurrent deployment operations.
@batchSize(1)
#disable-next-line BCP081
resource deployments 'Microsoft.CognitiveServices/accounts/deployments@2025-04-01-preview' = [
  for m in models: {
    parent: account
    name: m.name
    tags: tags
    sku: {
      name: m.skuName
      capacity: m.capacity
    }
    properties: {
      model: {
        name: m.name
        format: 'OpenAI'
        version: m.version
      }
    }
  }
]

output deploymentNames string[] = [for (m, i) in models: deployments[i].name]
