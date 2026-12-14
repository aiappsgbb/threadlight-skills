// threadlight-workspace-ui `chat` shape: the workspace Container App.
// Its own user-assigned identity: AcrPull on the registry and Foundry User on the
// project (invoke the hosted agent), nothing else. Called from infra/main.bicep.
@description('Resource name suffix (the template token).')
param token string
param location string
param tags object
@description('Container Apps environment resource id.')
param environmentId string
@description('Workload profile name for a workload-profiles environment (private profile: Consumption). Empty: none.')
param workloadProfileName string = ''
param acrName string
param accountName string
param projectName string
param projectEndpoint string
param agentName string
@description('Placeholder image. `azd deploy workspace` replaces it.')
param image string = 'mcr.microsoft.com/k8se/quickstart:latest'
@description('Comma-separated IPv4 CIDRs allowed to reach a public workspace. Empty: ingress stays inside the environment (internal environments are VNet-only anyway).')
param allowedCidrs string = ''
@description('True when the environment is internal (VNet only): no IP restrictions are needed.')
param internalEnvironment bool = false
@description('Grant the workspace identity Foundry User on the project here. false: the caller grants it (a reused project in another resource group, where this module cannot deploy a role assignment).')
param assignProjectRole bool = true

var roleAcrPull = '7f951dda-4ed3-4680-a7ca-43fe172d538d'
var roleFoundryUser = '53ca6127-db72-4b80-b1b0-d745d6d5456d' // formerly "Azure AI User"
var cidrs = empty(allowedCidrs) ? [] : split(replace(allowedCidrs, ' ', ''), ',')
var reachable = internalEnvironment || !empty(cidrs)
var restrictions = [for (cidr, i) in cidrs: { name: 'allow-${i}', action: 'Allow', ipAddressRange: cidr }]

resource acr 'Microsoft.ContainerRegistry/registries@2023-07-01' existing = {
  name: acrName
}

resource account 'Microsoft.CognitiveServices/accounts@2025-04-01-preview' existing = {
  name: accountName
}

resource project 'Microsoft.CognitiveServices/accounts/projects@2025-04-01-preview' existing = {
  parent: account
  name: projectName
}

resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'id-ws-${token}'
  location: location
  tags: tags
}

resource acrPull 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: acr
  name: guid(acr.id, identity.id, roleAcrPull)
  properties: {
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleAcrPull)
  }
}

resource foundryUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (assignProjectRole) {
  scope: project
  name: guid(project.id, identity.id, roleFoundryUser)
  properties: {
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleFoundryUser)
  }
}

resource workspace 'Microsoft.App/containerApps@2024-03-01' = {
  name: 'ca-workspace-${token}' // safe-check matches a channel's service name in the app name
  location: location
  tags: union(tags, { 'azd-service-name': 'workspace' })
  identity: { type: 'UserAssigned', userAssignedIdentities: { '${identity.id}': {} } }
  dependsOn: [ acrPull ]
  properties: {
    managedEnvironmentId: environmentId
    workloadProfileName: empty(workloadProfileName) ? null : workloadProfileName
    configuration: {
      ingress: {
        // Internal environment: "external" means reachable from the VNet only.
        // Public environment: reachable only from allowedCidrs, else not at all.
        external: reachable
        targetPort: 8080
        transport: 'auto'
        ipSecurityRestrictions: internalEnvironment ? [] : restrictions
      }
      registries: [ { server: acr.properties.loginServer, identity: identity.id } ]
    }
    template: {
      containers: [ {
        name: 'workspace'
        image: image
        resources: { cpu: json('0.5'), memory: '1Gi' }
        env: [
          { name: 'FOUNDRY_PROJECT_ENDPOINT', value: projectEndpoint }
          { name: 'AGENT_NAME', value: agentName }
          { name: 'AZURE_CLIENT_ID', value: identity.properties.clientId }
        ]
        probes: [ { type: 'Readiness', httpGet: { path: '/health', port: 8080 }, periodSeconds: 15 } ]
      } ]
      scale: { minReplicas: 0, maxReplicas: 2 }
    }
  }
}

output name string = workspace.name
output fqdn string = workspace.properties.configuration.ingress.fqdn
output principalId string = identity.properties.principalId
