// Private DNS for the internal Container Apps environment (BUILD-SPEC 6.9, M11).
// A zone named after the environment's default domain, linked to the VNets, with a wildcard A
// record to the environment's static IP (template 19 testing guide). A separate module because a
// resource name can't come from another resource's runtime property in the same template.

@description('The Container Apps environment default domain (the zone name).')
param zoneName string

@description('The environment static IP (internal load balancer).')
param staticIp string

@description('VNet resource IDs to link the zone to (Foundry VNet, jump box VNet).')
param vnetIds string[]

@description('Tags applied to the zone and links.')
param tags object

resource zone 'Microsoft.Network/privateDnsZones@2024-06-01' = {
  name: zoneName
  location: 'global'
  tags: tags
}

resource wildcard 'Microsoft.Network/privateDnsZones/A@2024-06-01' = {
  parent: zone
  name: '*'
  properties: {
    ttl: 300
    aRecords: [
      {
        ipv4Address: staticIp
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

output zoneName string = zone.name
