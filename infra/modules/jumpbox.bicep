// Jump box (BUILD-SPEC 6.7, optional; deployJumpbox).
// Azure Bastion (Basic) and a small Ubuntu VM without a public IP, in their own VNet that's
// peered to the Foundry VNet. They're kept out of the template's VNet because every provision
// re-applies that VNet with only its three subnets, which would delete or fail on extra subnets.
// The jump box VNet is linked to the Foundry private DNS zones, so the VM resolves the private
// endpoints. The VM gets a system-assigned identity but no Foundry roles: operators run
// `az login` / `azd auth login` on the VM with their own identity.
// Outbound internet (for cloud-init and pip) goes through a NAT gateway, the explicit method
// Microsoft Learn recommends ("Default outbound access in Azure").
// Network API versions match the vendored Foundry template (2024-05-01, DNS links 2024-06-01).

@description('Region for the jump box resources. Can differ from the Foundry region (global VNet peering).')
param location string

@description('Tags applied to every resource in this module.')
param tags object

@description('Short prefix for resource names.')
param namePrefix string

@description('Deterministic suffix for resource names.')
param resourceToken string

@description('Address space of the jump box VNet. Must not overlap the Foundry VNet.')
param vnetAddressPrefix string

@description('VM size.')
param vmSize string

@description('Admin user name on the VM.')
param adminUsername string

@description('SSH public key for the admin user. Password sign-in is disabled.')
param sshPublicKey string

@description('Name of the Foundry VNet (in this resource group) to peer with.')
param foundryVnetName string

@description('Private DNS zones in this resource group to link to the jump box VNet.')
param privateDnsZoneNames array

@description('Add collector-subnet for the audit collector Function (Flex Consumption VNet integration, BUILD-SPEC 6.5).')
param collectorSubnet bool = false

@description('Add apim-subnet for the APIM tool gateway in internal VNet mode (M12, BUILD-SPEC 6.10).')
param apimSubnet bool = false

@description('Address prefix for apim-subnet (/29 or larger). Empty means the next free /27 of this VNet.')
param apimSubnetPrefix string = ''

var bastionSubnetPrefix = cidrSubnet(vnetAddressPrefix, 26, 0)
var jumpboxSubnetPrefix = cidrSubnet(vnetAddressPrefix, 27, 2)
var collectorSubnetPrefix = cidrSubnet(vnetAddressPrefix, 27, 3)
var collectorPeSubnetPrefix = cidrSubnet(vnetAddressPrefix, 28, 8)
var apimPrefix = empty(apimSubnetPrefix) ? cidrSubnet(vnetAddressPrefix, 27, 5) : apimSubnetPrefix
var vnetName = 'vnet-${namePrefix}-jumpbox-${resourceToken}'
var vmName = 'vm-${namePrefix}-jumpbox'

// Installs the tools in BUILD-SPEC 6.7: Azure CLI, Azure Developer CLI with the Foundry agent
// extension, Python 3.11, git, PowerShell 7 and Docker. Docker builds the hosted agent and mock images.
var cloudInit = replace('''#cloud-config
package_update: true
packages:
  - ca-certificates
  - curl
  - git
  - jq
  - unzip
  - docker.io
  - software-properties-common
runcmd:
  - add-apt-repository -y ppa:deadsnakes/ppa
  - apt-get update
  - apt-get install -y python3.11 python3.11-venv python3.11-dev
  - curl -sL https://aka.ms/InstallAzureCLIDeb | bash
  - curl -sSL -o /tmp/packages-microsoft-prod.deb https://packages.microsoft.com/config/ubuntu/24.04/packages-microsoft-prod.deb
  - dpkg -i /tmp/packages-microsoft-prod.deb
  - apt-get update
  - apt-get install -y powershell
  - curl -fsSL https://aka.ms/install-azd.sh | bash
  - usermod -aG docker __ADMIN__
  - sudo -u __ADMIN__ -H bash -lc 'azd extension install azure.ai.agents --no-prompt' || echo "azd extension install failed; run it after sign-in"
  - touch /var/lib/fmpc-jumpbox-ready
''', '__ADMIN__', adminUsername)

resource bastionNsg 'Microsoft.Network/networkSecurityGroups@2024-05-01' = {
  name: 'nsg-${namePrefix}-bastion-${resourceToken}'
  location: location
  tags: tags
  properties: {
    // Required rules from "Configure NSG rules for Azure Bastion" (Microsoft Learn).
    securityRules: [
      {
        name: 'AllowHttpsInbound'
        properties: { priority: 120, direction: 'Inbound', access: 'Allow', protocol: 'Tcp', sourceAddressPrefix: 'Internet', sourcePortRange: '*', destinationAddressPrefix: '*', destinationPortRange: '443' }
      }
      {
        name: 'AllowGatewayManagerInbound'
        properties: { priority: 130, direction: 'Inbound', access: 'Allow', protocol: 'Tcp', sourceAddressPrefix: 'GatewayManager', sourcePortRange: '*', destinationAddressPrefix: '*', destinationPortRange: '443' }
      }
      {
        name: 'AllowAzureLoadBalancerInbound'
        properties: { priority: 140, direction: 'Inbound', access: 'Allow', protocol: 'Tcp', sourceAddressPrefix: 'AzureLoadBalancer', sourcePortRange: '*', destinationAddressPrefix: '*', destinationPortRange: '443' }
      }
      {
        name: 'AllowBastionHostCommunication'
        properties: { priority: 150, direction: 'Inbound', access: 'Allow', protocol: '*', sourceAddressPrefix: 'VirtualNetwork', sourcePortRange: '*', destinationAddressPrefix: 'VirtualNetwork', destinationPortRanges: [ '8080', '5701' ] }
      }
      {
        name: 'AllowSshRdpOutbound'
        properties: { priority: 100, direction: 'Outbound', access: 'Allow', protocol: '*', sourceAddressPrefix: '*', sourcePortRange: '*', destinationAddressPrefix: 'VirtualNetwork', destinationPortRanges: [ '22', '3389' ] }
      }
      {
        name: 'AllowAzureCloudOutbound'
        properties: { priority: 110, direction: 'Outbound', access: 'Allow', protocol: 'Tcp', sourceAddressPrefix: '*', sourcePortRange: '*', destinationAddressPrefix: 'AzureCloud', destinationPortRange: '443' }
      }
      {
        name: 'AllowBastionCommunication'
        properties: { priority: 120, direction: 'Outbound', access: 'Allow', protocol: '*', sourceAddressPrefix: 'VirtualNetwork', sourcePortRange: '*', destinationAddressPrefix: 'VirtualNetwork', destinationPortRanges: [ '8080', '5701' ] }
      }
      {
        name: 'AllowHttpOutbound'
        properties: { priority: 130, direction: 'Outbound', access: 'Allow', protocol: '*', sourceAddressPrefix: '*', sourcePortRange: '*', destinationAddressPrefix: 'Internet', destinationPortRange: '80' }
      }
    ]
  }
}

resource jumpboxNsg 'Microsoft.Network/networkSecurityGroups@2024-05-01' = {
  name: 'nsg-${namePrefix}-jumpbox-${resourceToken}'
  location: location
  tags: tags
  properties: {
    securityRules: [
      {
        // Only Bastion may open SSH to the VM (Learn: scope the source to AzureBastionSubnet).
        name: 'AllowSshFromBastion'
        properties: { priority: 100, direction: 'Inbound', access: 'Allow', protocol: 'Tcp', sourceAddressPrefix: bastionSubnetPrefix, sourcePortRange: '*', destinationAddressPrefix: '*', destinationPortRange: '22' }
      }
      {
        name: 'DenyOtherSshInbound'
        properties: { priority: 200, direction: 'Inbound', access: 'Deny', protocol: 'Tcp', sourceAddressPrefix: '*', sourcePortRange: '*', destinationAddressPrefix: '*', destinationPortRange: '22' }
      }
    ]
  }
}

resource natIp 'Microsoft.Network/publicIPAddresses@2024-05-01' = {
  name: 'pip-${namePrefix}-jumpbox-nat-${resourceToken}'
  location: location
  tags: tags
  sku: { name: 'Standard' }
  properties: { publicIPAllocationMethod: 'Static' }
}

resource natGateway 'Microsoft.Network/natGateways@2024-05-01' = {
  name: 'nat-${namePrefix}-jumpbox-${resourceToken}'
  location: location
  tags: tags
  sku: { name: 'Standard' }
  properties: {
    publicIpAddresses: [ { id: natIp.id } ]
    idleTimeoutInMinutes: 4
  }
}

// The audit collector Function joins this VNet so it can send its own logs to Application
// Insights through the private link scope (ingestion is private-only) and egress through the NAT
// gateway to Microsoft Graph and the DCR. Flex Consumption needs the Microsoft.App/environments
// delegation ("Azure Functions Flex Consumption plan hosting", Microsoft Learn).
resource collectorNsg 'Microsoft.Network/networkSecurityGroups@2024-05-01' = if (collectorSubnet) {
  name: 'nsg-${namePrefix}-collector-${resourceToken}'
  location: location
  tags: tags
  properties: { securityRules: [] }
}

// APIM in internal VNet mode (M12). Minimum rules from Learn ("Deploy your Azure API Management
// instance to a virtual network - internal mode", Configure NSG rules). Client traffic from the
// peered VNets (Foundry data proxy, jump box) is allowed by the default VirtualNetwork rules.
resource apimNsg 'Microsoft.Network/networkSecurityGroups@2024-05-01' = if (apimSubnet) {
  name: 'nsg-${namePrefix}-apim-${resourceToken}'
  location: location
  tags: tags
  properties: {
    securityRules: [
      {
        name: 'AllowApimManagement'
        properties: { priority: 100, direction: 'Inbound', access: 'Allow', protocol: 'Tcp', sourceAddressPrefix: 'ApiManagement', sourcePortRange: '*', destinationAddressPrefix: 'VirtualNetwork', destinationPortRange: '3443' }
      }
      {
        name: 'AllowAzureLoadBalancer'
        properties: { priority: 110, direction: 'Inbound', access: 'Allow', protocol: 'Tcp', sourceAddressPrefix: 'AzureLoadBalancer', sourcePortRange: '*', destinationAddressPrefix: 'VirtualNetwork', destinationPortRange: '6390' }
      }
      {
        name: 'AllowCertificateValidation'
        properties: { priority: 100, direction: 'Outbound', access: 'Allow', protocol: 'Tcp', sourceAddressPrefix: 'VirtualNetwork', sourcePortRange: '*', destinationAddressPrefix: 'Internet', destinationPortRange: '80' }
      }
      {
        name: 'AllowStorage'
        properties: { priority: 110, direction: 'Outbound', access: 'Allow', protocol: 'Tcp', sourceAddressPrefix: 'VirtualNetwork', sourcePortRange: '*', destinationAddressPrefix: 'Storage', destinationPortRange: '443' }
      }
      {
        name: 'AllowSql'
        properties: { priority: 120, direction: 'Outbound', access: 'Allow', protocol: 'Tcp', sourceAddressPrefix: 'VirtualNetwork', sourcePortRange: '*', destinationAddressPrefix: 'Sql', destinationPortRange: '1433' }
      }
      {
        name: 'AllowKeyVault'
        properties: { priority: 130, direction: 'Outbound', access: 'Allow', protocol: 'Tcp', sourceAddressPrefix: 'VirtualNetwork', sourcePortRange: '*', destinationAddressPrefix: 'AzureKeyVault', destinationPortRange: '443' }
      }
      {
        name: 'AllowAzureMonitor'
        properties: { priority: 140, direction: 'Outbound', access: 'Allow', protocol: 'Tcp', sourceAddressPrefix: 'VirtualNetwork', sourcePortRange: '*', destinationAddressPrefix: 'AzureMonitor', destinationPortRanges: [ '1886', '443' ] }
      }
    ]
  }
}

resource vnet 'Microsoft.Network/virtualNetworks@2024-05-01' = {
  name: vnetName
  location: location
  tags: tags
  properties: {
    addressSpace: { addressPrefixes: [ vnetAddressPrefix ] }
    subnets: concat([
      {
        name: 'AzureBastionSubnet'
        properties: {
          addressPrefix: bastionSubnetPrefix
          networkSecurityGroup: { id: bastionNsg.id }
        }
      }
      {
        name: 'jumpbox-subnet'
        properties: {
          addressPrefix: jumpboxSubnetPrefix
          networkSecurityGroup: { id: jumpboxNsg.id }
          natGateway: { id: natGateway.id }
        }
      }
    ], collectorSubnet ? [
      {
        name: 'collector-subnet'
        properties: {
          addressPrefix: collectorSubnetPrefix
          networkSecurityGroup: { id: collectorNsg.id }
          natGateway: { id: natGateway.id }
          delegations: [
            {
              name: 'flex-consumption'
              properties: { serviceName: 'Microsoft.App/environments' }
            }
          ]
        }
      }
      {
        // Private endpoint for the collector's storage account, whose public access is disabled.
        name: 'collector-pe-subnet'
        properties: {
          addressPrefix: collectorPeSubnetPrefix
          networkSecurityGroup: { id: collectorNsg.id }
        }
      }
    ] : [], apimSubnet ? [
      {
        // APIM tool gateway (M12): no delegation, NSG required (Learn: network resource
        // requirements for API Management injection).
        name: 'apim-subnet'
        properties: {
          addressPrefix: apimPrefix
          networkSecurityGroup: { id: apimNsg.id }
        }
      }
    ] : [])
  }
}

resource foundryVnet 'Microsoft.Network/virtualNetworks@2024-05-01' existing = {
  name: foundryVnetName
}

resource peerToFoundry 'Microsoft.Network/virtualNetworks/virtualNetworkPeerings@2024-05-01' = {
  parent: vnet
  name: 'to-${foundryVnetName}'
  properties: {
    remoteVirtualNetwork: { id: foundryVnet.id }
    allowVirtualNetworkAccess: true
    allowForwardedTraffic: false
    allowGatewayTransit: false
    useRemoteGateways: false
  }
}

// Created as a child of the template's VNet. The template's VNet PUT lists subnets but not
// peerings, so redeploys keep this peering (checked after the M3 provision).
resource peerFromFoundry 'Microsoft.Network/virtualNetworks/virtualNetworkPeerings@2024-05-01' = {
  parent: foundryVnet
  name: 'to-${vnetName}'
  properties: {
    remoteVirtualNetwork: { id: vnet.id }
    allowVirtualNetworkAccess: true
    allowForwardedTraffic: false
    allowGatewayTransit: false
    useRemoteGateways: false
  }
  dependsOn: [
    peerToFoundry
  ]
}

resource zones 'Microsoft.Network/privateDnsZones@2020-06-01' existing = [for z in privateDnsZoneNames: {
  name: z
}]

resource zoneLinks 'Microsoft.Network/privateDnsZones/virtualNetworkLinks@2024-06-01' = [for (z, i) in privateDnsZoneNames: {
  parent: zones[i]
  name: 'jumpbox-${resourceToken}-link'
  location: 'global'
  tags: tags
  properties: {
    virtualNetwork: { id: vnet.id }
    registrationEnabled: false
  }
}]

resource bastionIp 'Microsoft.Network/publicIPAddresses@2024-05-01' = {
  name: 'pip-${namePrefix}-bastion-${resourceToken}'
  location: location
  tags: tags
  sku: { name: 'Standard' }
  properties: { publicIPAllocationMethod: 'Static' }
}

resource bastion 'Microsoft.Network/bastionHosts@2024-05-01' = {
  name: 'bas-${namePrefix}-${resourceToken}'
  location: location
  tags: tags
  sku: { name: 'Basic' }
  properties: {
    ipConfigurations: [
      {
        name: 'bastion-ipconfig'
        properties: {
          subnet: { id: '${vnet.id}/subnets/AzureBastionSubnet' }
          publicIPAddress: { id: bastionIp.id }
        }
      }
    ]
  }
}

resource nic 'Microsoft.Network/networkInterfaces@2024-05-01' = {
  name: 'nic-${vmName}'
  location: location
  tags: tags
  properties: {
    ipConfigurations: [
      {
        name: 'ipconfig1'
        properties: {
          subnet: { id: '${vnet.id}/subnets/jumpbox-subnet' }
          privateIPAllocationMethod: 'Dynamic'
        }
      }
    ]
  }
}

resource vm 'Microsoft.Compute/virtualMachines@2024-07-01' = {
  name: vmName
  location: location
  tags: tags
  identity: { type: 'SystemAssigned' }
  properties: {
    hardwareProfile: { vmSize: vmSize }
    securityProfile: {
      securityType: 'TrustedLaunch'
      uefiSettings: { secureBootEnabled: true, vTpmEnabled: true }
    }
    storageProfile: {
      imageReference: {
        publisher: 'Canonical'
        offer: 'ubuntu-24_04-lts'
        sku: 'server'
        version: 'latest'
      }
      osDisk: {
        name: 'osdisk-${vmName}'
        createOption: 'FromImage'
        deleteOption: 'Delete'
        managedDisk: { storageAccountType: 'StandardSSD_LRS' }
      }
    }
    osProfile: {
      computerName: vmName
      adminUsername: adminUsername
      customData: base64(cloudInit)
      linuxConfiguration: {
        disablePasswordAuthentication: true
        ssh: {
          publicKeys: [
            {
              path: '/home/${adminUsername}/.ssh/authorized_keys'
              keyData: sshPublicKey
            }
          ]
        }
      }
    }
    networkProfile: {
      networkInterfaces: [
        { id: nic.id, properties: { deleteOption: 'Delete' } }
      ]
    }
    diagnosticsProfile: { bootDiagnostics: { enabled: true } }
  }
}

output vmName string = vm.name
output vmId string = vm.id
output vmPrincipalId string = vm.identity.principalId
output bastionName string = bastion.name
output jumpboxVnetId string = vnet.id
output collectorSubnetId string = collectorSubnet ? '${vnet.id}/subnets/collector-subnet' : ''
output collectorPeSubnetId string = collectorSubnet ? '${vnet.id}/subnets/collector-pe-subnet' : ''
output apimSubnetId string = apimSubnet ? '${vnet.id}/subnets/apim-subnet' : ''
output adminUsername string = adminUsername
