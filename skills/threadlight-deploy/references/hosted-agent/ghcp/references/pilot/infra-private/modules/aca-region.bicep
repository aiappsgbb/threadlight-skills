// Container Apps environment network in a second region (`acaLocation`), for
// when the pilot region has no capacity for a new managed environment
// (ManagedEnvironmentCapacityHeavyUsageError, deploy failure mode F-24). Learn
// recommends another region for this error:
// https://learn.microsoft.com/azure/container-apps/troubleshoot-environment-capacity
// Only the internal Container Apps environment (MCP server, workspace) moves.
// Foundry, the model deployments, ACR, data services and telemetry stay in the
// pilot region on their private endpoints: this VNet is globally peered with the
// pilot VNet and linked to every privatelink zone, so the apps reach them
// privately. Adapted from two pilot runs on 2026-12-10 that hit the error in
// swedencentral and moved only the environment (provision, private network
// safe-check and MCP calls passed afterwards).
param location string
param token string
param tags object
@description('Name of the pilot VNet (same resource group) to peer with.')
param primaryVnetName string
@description('privatelink zones in this resource group to link to the ACA VNet.')
param zoneNames array
@description('Must not overlap the pilot VNet address space.')
param addressPrefix string = '10.43.0.0/16'

// New VNets default to private subnets (no default outbound access): the
// environment needs explicit egress, as snet-aca has in network.bicep.
resource natIp 'Microsoft.Network/publicIPAddresses@2024-05-01' = {
  name: 'pip-nat-aca-${token}'
  location: location
  tags: tags
  sku: { name: 'Standard' }
  properties: { publicIPAllocationMethod: 'Static' }
}

resource nat 'Microsoft.Network/natGateways@2024-05-01' = {
  name: 'nat-aca-${token}'
  location: location
  tags: tags
  sku: { name: 'Standard' }
  properties: { publicIpAddresses: [ { id: natIp.id } ], idleTimeoutInMinutes: 10 }
}

resource vnet 'Microsoft.Network/virtualNetworks@2024-05-01' = {
  name: 'vnet-aca-${token}'
  location: location
  tags: tags
  properties: {
    addressSpace: { addressPrefixes: [ addressPrefix ] }
    subnets: [ {
      name: 'snet-aca'
      properties: {
        addressPrefix: cidrSubnet(addressPrefix, 23, 0)
        natGateway: { id: nat.id }
        delegations: [ { name: 'Microsoft.App.environments', properties: { serviceName: 'Microsoft.App/environments' } } ]
      }
    } ]
  }
}

resource primary 'Microsoft.Network/virtualNetworks@2024-05-01' existing = {
  name: primaryVnetName
}

resource toPrimary 'Microsoft.Network/virtualNetworks/virtualNetworkPeerings@2024-05-01' = {
  parent: vnet
  name: 'to-primary'
  properties: { remoteVirtualNetwork: { id: primary.id }, allowVirtualNetworkAccess: true, allowForwardedTraffic: true }
}

resource fromPrimary 'Microsoft.Network/virtualNetworks/virtualNetworkPeerings@2024-05-01' = {
  parent: primary
  name: 'to-aca-${location}'
  properties: { remoteVirtualNetwork: { id: vnet.id }, allowVirtualNetworkAccess: true, allowForwardedTraffic: true }
}

resource zones 'Microsoft.Network/privateDnsZones@2020-06-01' existing = [for z in zoneNames: {
  name: z
}]

resource links 'Microsoft.Network/privateDnsZones/virtualNetworkLinks@2024-06-01' = [for (z, i) in zoneNames: {
  parent: zones[i]
  name: 'link-aca-${token}'
  location: 'global'
  tags: tags
  properties: { virtualNetwork: { id: vnet.id }, registrationEnabled: false }
}]

output vnetId string = vnet.id
output acaSubnetId string = '${vnet.id}/subnets/snet-aca'
