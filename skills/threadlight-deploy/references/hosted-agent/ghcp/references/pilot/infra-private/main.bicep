// =============================================================================
// CANONICAL PRIVATE PILOT INFRA: the same GHCP hosted agent (Foundry) and MCP
// server as `pilot/infra/main.bicep`, with every data plane private.
//
// `generate_only.py --profile private` copies this directory to `infra/`. What
// changes from the Fast-PoC infra (same agent code, MCP server and evals):
//   * Foundry account: public network access Disabled, hosted-agent VNet
//     injection set at FIRST create (it can't be added later), private endpoint.
//     https://learn.microsoft.com/azure/foundry/agents/how-to/virtual-networks
//   * ACR Premium with a private endpoint. Its public endpoint is either off, or
//     (default, for `azd` remote builds) Deny-by-default with only the region's
//     ACR Tasks service-tag prefixes allowed: ACR quick builds can't reach a
//     registry with public access disabled unless they run on a dedicated agent
//     pool, which `azd` remote build doesn't select.
//     https://learn.microsoft.com/azure/container-registry/container-registry-private-endpoints
//   * MCP server in an INTERNAL Container Apps environment on the VNet.
//   * Application Insights ingestion only through an Azure Monitor Private Link
//     Scope (query stays open for the portal and evidence scripts).
//   * Optional model gateway: API Management Standard v2, private inbound and
//     VNet-integrated outbound (`modelGateway: 'apim'`).
//   * In-VNet operator host (jumpbox, Bastion Developer) for data-plane steps.
// Adapted from foundry-samples 11-private-network-basic-vnet (commit 2c5eac99).
// Capability hosts: network injection makes the platform create the ACCOUNT
// host (`<account>@aml_aiagentservice`); this template adds only the PROJECT host
// (no BYO connections), which Learn requires for evaluations in a VNet
// (https://learn.microsoft.com/azure/foundry/concepts/evaluation-virtual-network#evaluation-run-remains-in-progress-until-it-times-out)
// and which the official 11-private-network-basic-vnet template also creates.
// Capability hosts can't be updated in place.
// Role assignments use role-definition GUIDs (display names drift).
// =============================================================================
targetScope = 'resourceGroup'

@description('azd environment name')
param environmentName string

param location string = resourceGroup().location

@description('Extra tags (for example owner, purpose, disposable). Merged with azd-env-name.')
param tags object = {}

@description('More tags as space-separated key=value pairs, from azd env THREADLIGHT_EXTRA_TAGS (for example "project=hr-demo review-by=2027-01-31"). Merged into every resource and the resource group; they win over tags.')
param extraTags string = ''

@description('Deployer principal object ID (azd sets AZURE_PRINCIPAL_ID). Gets Foundry User at project and account scope.')
param principalId string = ''

@allowed([ 'User', 'ServicePrincipal', 'Group' ])
param principalType string = 'User'

@description('Placeholder image for the MCP container app. `azd deploy mcp` replaces it.')
param mcpImage string = 'mcr.microsoft.com/k8se/quickstart:latest'

@description('Optional business Cosmos endpoint read by a design-owned MCP server (governed-write kit). Empty: no data-source settings.')
param returnsCosmosUrl string = ''

@description('MCP container app minimum replicas. 0 (default) scales to zero when idle.')
@minValue(0)
@maxValue(2)
param mcpMinReplicas int = 0

@description('Runtime model configuration, chosen by evidence (threadlight-design model-selection.md). router-subset: a model router deployment routing only to routerSubset, plus an own deployment of every subset model in this account; own deployments serve routed requests first, which avoids the router-managed capacity throttle. fixed: one deployment of modelName. If threadlight-router-bench workload shows 90 % or more of traffic on one model, switch to fixed with that model to drop the routing fee.')
@allowed([ 'router-subset', 'fixed' ])
param modelStrategy string = 'router-subset'

@description('Fixed model: the whole runtime when modelStrategy is fixed, otherwise the cheapest adequate baseline the router is compared against (also deployed).')
param modelName string = 'gpt-6-luna'
param modelVersion string = '2026-09-22'

@description('Models the router may use (name + version from the model router 2025-11-18 pool). Subsets do not gain new pool models automatically.')
param routerSubset array = [
  { name: 'gpt-6-luna', version: '2026-09-22' }
  { name: 'gpt-6.1-terra', version: '2026-10-26' }
  { name: 'gpt-6.1-sol', version: '2026-09-29' }
]

@description('Routing mode. Keep balanced; send routing_config.mode=quality per request only for flagged critical steps.')
@allowed([ 'balanced', 'cost', 'quality' ])
param routerMode string = 'balanced'

param routerDeploymentName string = 'model-router'
param routerVersion string = '2025-11-18'

@description('Model router capacity in units (1 unit = 1,000 TPM and 1 RPM), from the subscription model router quota.')
param routerCapacity int = 300

@description('Deployment type for the router and its models. DataZoneStandard keeps processing in the data zone (EU residency); a Data Zone router cannot route to Claude.')
@allowed([ 'GlobalStandard', 'DataZoneStandard' ])
param modelSku string = 'GlobalStandard'

@description('Pay-as-you-go capacity per model deployment, in thousands of TPM (billed per token, not reserved).')
param modelCapacity int = 300

@description('VNet address space (RFC 1918; the Agent Service rejects public and some reserved ranges).')
param vnetAddressPrefix string = '10.42.0.0/16'

@description('Comma-separated IPv4 prefixes allowed on the ACR public endpoint for remote builds (hooks/preprovision.sh fills the regional AzureContainerRegistry service tag). Empty: ACR public network access Disabled.')
param acrBuildAllowedPrefixes string = ''

@description('Model route: none (agent calls the Foundry private endpoint), apim (API Management Standard v2 gateway) or external (the customer\'s own gateway at modelGatewayUrl).')
@allowed([ 'none', 'apim', 'external' ])
param modelGateway string = 'none'

@description('external only: the customer gateway base URL, ending in /openai/v1, that passes /openai/v1/responses (and /openai/v1/chat/completions for a model router) through to this project endpoint.')
param modelGatewayUrl string = ''

@description('Landing zone: an existing (vended) VNet with subnets snet-agent, snet-pe, snet-aca, snet-apim, snet-ops. Empty: this template creates the VNet, NAT and private DNS zones.')
param existingVnetId string = ''

@description('Landing zone: resource group (this subscription) of the central privatelink DNS zones, linked by the platform team to the VNet whose DNS serves the spoke. Empty: zones are created here and linked to the workload VNet (Azure-provided DNS).')
param dnsZonesResourceGroup string = ''

@description('Landing zone: VNet to link the Container Apps environment zone to (the hub with the DNS resolver). Empty: only the workload VNet.')
param dnsZoneLinkVnetId string = ''

@description('Data services selected in SPEC section 11c, provisioned with private endpoints.')
param enableAiSearch bool = false
param enableStorage bool = false
param enableKeyVault bool = false

@description('AI Search region when the VNet region has no capacity (empty: same region).')
param aiSearchLocation string = ''

param apimPublisherEmail string = 'pilot-operator@example.com'

@description('Disable the gateway public network access after its private endpoint exists.')
param apimDisablePublicAccess bool = true

@description('SSH public key for the in-VNet operator host. Empty: no operator host.')
param jumpboxSshPublicKey string = ''

param jumpboxSize string = 'Standard_B2s'

@description('Create the free Azure Bastion Developer host for browser SSH (select regions only).')
param bastionDeveloper bool = true

@description('Region of the internal Container Apps environment (MCP server, workspace) only. Empty: location. Another region creates a peered ACA VNet there (modules/aca-region.bicep) linked to every privatelink zone; Foundry, models, ACR, data and telemetry stay in location. hooks/preprovision.sh sets ACA_LOCATION after its capacity probe, within the SPEC region policy (deploy failure mode F-24). Needs the VNet and zones this template creates (not landing-zone mode).')
param acaLocation string = ''

@description('Address space of the ACA VNet created when acaLocation is another region. Must not overlap vnetAddressPrefix.')
param acaVnetAddressPrefix string = '10.43.0.0/16'

@description('Guardrail on every model deployment. false: Microsoft.DefaultV2, the default safety policy, declared explicitly. true: a custom policy on DefaultV2 with document attack detection on, for grounded (RAG) pilots; Learn: "Document attack detection is off by default and must be enabled" (https://learn.microsoft.com/azure/foundry/guardrails/default-safety-policies).')
param enableDocumentAttackDetection bool = false

@description('Full mode: action group, App Insights metric alerts and (monthlyBudget > 0) a resource-group budget, from the production-ready recipes OBS-105, OBS-104 and COST-101 (modules/ops-alerts.bicep).')
param enableOpsAlerts bool = false

@description('enableOpsAlerts: the on-call mailbox (SPEC § 12 incident_owner).')
param alertEmail string = ''

@description('enableOpsAlerts: monthly budget for this resource group in the billing currency. 0: no budget.')
param monthlyBudget int = 0

var token = uniqueString(subscription().id, resourceGroup().id, environmentName)
var extraTagPairs = filter(split(trim(extraTags), ' '), pair => contains(pair, '=') && !startsWith(pair, '='))
var extraTagObject = toObject(extraTagPairs, pair => split(pair, '=')[0], pair => substring(pair, indexOf(pair, '=') + 1))
var allTags = union(tags, extraTagObject, { 'azd-env-name': environmentName })

// The resource group azd created gets the same tags (its own tags are kept), only when extra tags are set.
resource resourceGroupTags 'Microsoft.Resources/tags@2021-04-01' = if (!empty(extraTagObject)) {
  name: 'default'
  properties: { tags: union(resourceGroup().?tags ?? {}, allTags) }
}
// Network: created here, or a landing-zone VNet the platform team vended.
var landingZone = !empty(existingVnetId)
var vnetId = landingZone ? existingVnetId : resourceId('Microsoft.Network/virtualNetworks', 'vnet-${token}')
// Literal resource IDs, not module outputs: preflight validation can't resolve outputs.
var agentSubnetId = '${vnetId}/subnets/snet-agent'
var peSubnetId = '${vnetId}/subnets/snet-pe'
var acaSubnetId = '${vnetId}/subnets/snet-aca'
var apimSubnetId = '${vnetId}/subnets/snet-apim'
var opsSubnetId = '${vnetId}/subnets/snet-ops'
var zoneRg = empty(dnsZonesResourceGroup) ? resourceGroup().name : dnsZonesResourceGroup
var coreZones = [
  'privatelink.services.ai.azure.com', 'privatelink.openai.azure.com', 'privatelink.cognitiveservices.azure.com'
  'privatelink.azurecr.io', 'privatelink.azure-api.net', 'privatelink.monitor.azure.com'
  'privatelink.oms.opinsights.azure.com', 'privatelink.ods.opinsights.azure.com'
  'privatelink.agentsvc.azure-automation.net'
]
var zoneId = toObject(coreZones, z => z, z => resourceId(zoneRg, 'Microsoft.Network/privateDnsZones', z))
var acrPrefixes = empty(acrBuildAllowedPrefixes) ? [] : split(acrBuildAllowedPrefixes, ',')
// Container Apps environment in another region (acaLocation). Only with the VNet and zones created here.
var acaCross = !empty(acaLocation) && toLower(acaLocation) != toLower(location) && !landingZone && empty(dnsZonesResourceGroup)
var caeLocation = acaCross ? toLower(acaLocation) : location
var acaVnetId = resourceId('Microsoft.Network/virtualNetworks', 'vnet-aca-${token}')
var dataZones = concat(enableAiSearch ? [ 'privatelink.search.windows.net' ] : [],
  enableStorage ? [ 'privatelink.blob.${environment().suffixes.storage}' ] : [],
  enableKeyVault ? [ 'privatelink.vaultcore.azure.net' ] : [])

// Role definition GUIDs (pinned)
var roleAcrPull = '7f951dda-4ed3-4680-a7ca-43fe172d538d'
var roleAcrRepositoryReader = 'b93aa761-3e63-49ed-ac28-beffa264f7ac'
var roleFoundryUser = '53ca6127-db72-4b80-b1b0-d745d6d5456d' // formerly "Azure AI User"

module network 'modules/network.bicep' = if (empty(existingVnetId)) {
  name: 'network-${token}'
  params: { location: location, token: token, tags: allTags, vnetAddressPrefix: vnetAddressPrefix }
}

// Landing-zone VNet without central zones: create the core zones here (network.bicep is skipped).
module lzZones 'modules/zone.bicep' = [for z in coreZones: if (landingZone && empty(dnsZonesResourceGroup)) {
  name: 'zone-${uniqueString(z)}-${token}'
  params: { zoneName: z, vnetId: vnetId, token: token, tags: allTags }
}]

// ---------------------------------------------------------------- telemetry --
resource law 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: 'log-${token}'
  location: location
  tags: allTags
  properties: { sku: { name: 'PerGB2018' }, retentionInDays: 30 }
}

resource appi 'Microsoft.Insights/components@2020-02-02' = {
  name: 'appi-${token}'
  location: location
  tags: allTags
  kind: 'web'
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: law.id
    publicNetworkAccessForIngestion: 'Disabled'
    publicNetworkAccessForQuery: 'Enabled'
  }
}

resource ampls 'Microsoft.Insights/privateLinkScopes@2021-07-01-preview' = {
  name: 'ampls-${token}'
  location: 'global'
  tags: allTags
  properties: { accessModeSettings: { ingestionAccessMode: 'PrivateOnly', queryAccessMode: 'Open' } }
}

resource amplsAppi 'Microsoft.Insights/privateLinkScopes/scopedResources@2021-07-01-preview' = {
  parent: ampls
  name: 'appi'
  properties: { linkedResourceId: appi.id }
}

resource amplsLaw 'Microsoft.Insights/privateLinkScopes/scopedResources@2021-07-01-preview' = {
  parent: ampls
  name: 'law'
  properties: { linkedResourceId: law.id }
}

module amplsPe 'modules/private-endpoint.bicep' = {
  name: 'pe-ampls-${token}'
  params: {
    name: 'pe-ampls-${token}'
    location: location
    tags: allTags
    subnetId: peSubnetId
    targetId: ampls.id
    groupId: 'azuremonitor'
    zoneIds: [
      zoneId['privatelink.monitor.azure.com']
      zoneId['privatelink.oms.opinsights.azure.com']
      zoneId['privatelink.ods.opinsights.azure.com']
      zoneId['privatelink.agentsvc.azure-automation.net']
    ]
  }
  dependsOn: [ amplsAppi, amplsLaw, network ]
}

// ----------------------------------------------------------------- registry --
resource uami 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'id-${token}'
  location: location
  tags: allTags
}

resource acr 'Microsoft.ContainerRegistry/registries@2025-11-01' = {
  name: 'cr${token}'
  location: location
  tags: allTags
  sku: { name: 'Premium' }
  properties: {
    adminUserEnabled: false
    publicNetworkAccess: empty(acrBuildAllowedPrefixes) ? 'Disabled' : 'Enabled'
    networkRuleBypassOptions: 'AzureServices'
    networkRuleSet: {
      defaultAction: 'Deny'
      ipRules: [for prefix in acrPrefixes: { action: 'Allow', value: trim(prefix) }]
    }
  }
}

module acrPe 'modules/private-endpoint.bicep' = {
  name: 'pe-acr-${token}'
  params: {
    name: 'pe-acr-${token}'
    location: location
    tags: allTags
    subnetId: peSubnetId
    targetId: acr.id
    groupId: 'registry'
    zoneIds: [ zoneId['privatelink.azurecr.io'] ]
  }
  dependsOn: [ network, lzZones ]
}

resource uamiAcrPull 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: acr
  name: guid(acr.id, uami.id, roleAcrPull)
  properties: {
    principalId: uami.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleAcrPull)
  }
}

// ------------------------------------------------------------ MCP (internal) --
module acaRegion 'modules/aca-region.bicep' = if (acaCross) {
  name: 'aca-region-${token}'
  params: {
    location: caeLocation
    token: token
    tags: allTags
    primaryVnetName: 'vnet-${token}'
    zoneNames: concat(coreZones, dataZones)
    addressPrefix: acaVnetAddressPrefix
  }
  dependsOn: [ network, dataServices ]
}

resource cae 'Microsoft.App/managedEnvironments@2024-03-01' = {
  // A failed environment keeps its name and region: retrying it in another
  // region under the same name fails validation, so a moved one has the region in its name.
  name: acaCross ? 'cae-${caeLocation}-${token}' : 'cae-${token}'
  location: caeLocation
  tags: allTags
  properties: {
    vnetConfiguration: { internal: true, infrastructureSubnetId: acaCross ? '${acaVnetId}/subnets/snet-aca' : acaSubnetId }
    workloadProfiles: [ { name: 'Consumption', workloadProfileType: 'Consumption' } ]
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: { customerId: law.properties.customerId, sharedKey: law.listKeys().primarySharedKey }
    }
  }
  dependsOn: [ network, lzZones, acaRegion ]
}

module caeDns 'modules/aca-dns.bicep' = {
  name: 'dns-cae-${token}'
  params: {
    defaultDomain: cae.properties.defaultDomain
    staticIp: cae.properties.staticIp
    vnetId: vnetId
    extraLinkVnetId: dnsZoneLinkVnetId
    acaVnetId: acaCross ? acaVnetId : ''
    token: token
    tags: allTags
  }
}

resource mcp 'Microsoft.App/containerApps@2024-03-01' = {
  name: 'ca-mcp-${token}'
  location: caeLocation
  tags: union(allTags, { 'azd-service-name': 'mcp' })
  identity: { type: 'UserAssigned', userAssignedIdentities: { '${uami.id}': {} } }
  dependsOn: [ uamiAcrPull, acrPe ]
  properties: {
    managedEnvironmentId: cae.id
    workloadProfileName: 'Consumption'
    configuration: {
      // In an internal environment "external" means reachable from the VNet, never from the internet.
      ingress: { external: true, targetPort: 8080, transport: 'auto' }
      registries: [ { server: acr.properties.loginServer, identity: uami.id } ]
    }
    template: {
      containers: [ {
        name: 'mcp'
        image: mcpImage
        resources: { cpu: json('0.5'), memory: '1Gi' }
        env: concat([ { name: 'APPLICATIONINSIGHTS_CONNECTION_STRING', value: appi.properties.ConnectionString } ],
          empty(returnsCosmosUrl) ? [] : [
            { name: 'AZURE_CLIENT_ID', value: uami.properties.clientId }
            { name: 'RETURNS_COSMOS_URL', value: returnsCosmosUrl }
            { name: 'RETURNS_COSMOS_DATABASE', value: 'returns' }
            { name: 'RETURNS_COSMOS_CONTAINER', value: 'returns-cases' }
          ])
      } ]
      scale: { minReplicas: mcpMinReplicas, maxReplicas: 2 }
    }
  }
}

// ------------------------------------------------------------------ Foundry --
resource account 'Microsoft.CognitiveServices/accounts@2025-04-01-preview' = {
  name: 'ais-${token}'
  location: location
  tags: allTags
  kind: 'AIServices'
  sku: { name: 'S0' }
  identity: { type: 'SystemAssigned' }
  properties: {
    customSubDomainName: 'ais-${token}'
    publicNetworkAccess: 'Disabled'
    networkAcls: { defaultAction: 'Deny', virtualNetworkRules: [], ipRules: [], bypass: 'AzureServices' }
    // Hosted-agent egress through the delegated subnet. Must be present when the
    // account is FIRST created; it can't be added or changed afterwards.
    networkInjections: [
      // A literal resource ID, not the module output: preflight validation can't resolve outputs here.
      { scenario: 'agent', subnetArmId: agentSubnetId, useMicrosoftManagedNetwork: false }
    ]
    disableLocalAuth: true
    allowProjectManagement: true
  }
  dependsOn: [ network, lzZones ]
}

module accountPe 'modules/private-endpoint.bicep' = {
  name: 'pe-ais-${token}'
  params: {
    name: 'pe-ais-${token}'
    location: location
    tags: allTags
    subnetId: peSubnetId
    targetId: account.id
    groupId: 'account'
    zoneIds: [
      zoneId['privatelink.services.ai.azure.com']
      zoneId['privatelink.openai.azure.com']
      zoneId['privatelink.cognitiveservices.azure.com']
    ]
  }
  dependsOn: [ network, lzZones ]
}

resource project 'Microsoft.CognitiveServices/accounts/projects@2025-04-01-preview' = {
  parent: account
  name: 'proj-${token}'
  location: location
  tags: allTags
  identity: { type: 'SystemAssigned' }
  properties: { displayName: environmentName, description: 'Threadlight private pilot' }
  dependsOn: [ accountPe ]
}

resource projectCapabilityHost 'Microsoft.CognitiveServices/accounts/projects/capabilityHosts@2025-04-01-preview' = {
  parent: project
  name: 'caphostproj'
  #disable-next-line BCP037
  properties: { capabilityHostKind: 'Agents' }
}

// Learn sample (custom content filter in Bicep): https://learn.microsoft.com/azure/foundry-classic/foundry-models/how-to/configure-content-filters?pivots=programming-language-bicep
// The DefaultV2 text controls plus document attack detection ('Indirect Attack').
resource groundedPolicy 'Microsoft.CognitiveServices/accounts/raiPolicies@2025-10-01-preview' = if (enableDocumentAttackDetection) {
  parent: account
  name: 'threadlight-grounded'
  properties: {
    mode: 'Blocking'
    basePolicyName: 'Microsoft.DefaultV2'
    contentFilters: [
      { name: 'Hate', severityThreshold: 'Medium', blocking: true, enabled: true, source: 'Prompt' }
      { name: 'Sexual', severityThreshold: 'Medium', blocking: true, enabled: true, source: 'Prompt' }
      { name: 'Violence', severityThreshold: 'Medium', blocking: true, enabled: true, source: 'Prompt' }
      { name: 'Selfharm', severityThreshold: 'Medium', blocking: true, enabled: true, source: 'Prompt' }
      { name: 'Jailbreak', blocking: true, enabled: true, source: 'Prompt' }
      { name: 'Indirect Attack', blocking: true, enabled: true, source: 'Prompt' }
      { name: 'Hate', severityThreshold: 'Medium', blocking: true, enabled: true, source: 'Completion' }
      { name: 'Sexual', severityThreshold: 'Medium', blocking: true, enabled: true, source: 'Completion' }
      { name: 'Violence', severityThreshold: 'Medium', blocking: true, enabled: true, source: 'Completion' }
      { name: 'Selfharm', severityThreshold: 'Medium', blocking: true, enabled: true, source: 'Completion' }
      { name: 'Protected Material Text', blocking: true, enabled: true, source: 'Completion' }
      { name: 'Protected Material Code', blocking: false, enabled: true, source: 'Completion' }
    ]
  }
  dependsOn: [ project ]
}

var raiPolicyName = enableDocumentAttackDetection ? 'threadlight-grounded' : 'Microsoft.DefaultV2'

var useRouter = modelStrategy == 'router-subset'
var fixedModel = { name: modelName, version: modelVersion }
// Dedupe by name: when the fixed baseline is a subset member, the subset entry
// (and its version) is the one deployment of that model.
var ownModels = useRouter
  ? concat(routerSubset, contains(map(routerSubset, m => m.name), modelName) ? [] : [ fixedModel ])
  : [ fixedModel ]

// One deployment per model, serialized: parallel deployment writes on one
// account conflict. With the router, these are the "own deployments" that
// serve routed requests first (Learn: model-router-quotas).
@batchSize(1)
resource modelDeployments 'Microsoft.CognitiveServices/accounts/deployments@2025-10-01-preview' = [for m in ownModels: {
  parent: account
  name: m.name
  sku: { name: modelSku, capacity: modelCapacity }
  properties: { model: { format: 'OpenAI', name: m.name, version: m.version }, raiPolicyName: raiPolicyName }
  dependsOn: [ project, groundedPolicy ]
}]

// Learn: https://learn.microsoft.com/azure/foundry/openai/how-to/model-router-configure
resource router 'Microsoft.CognitiveServices/accounts/deployments@2025-10-01-preview' = if (useRouter) {
  parent: account
  name: routerDeploymentName
  sku: { name: modelSku, capacity: routerCapacity }
  properties: {
    model: { format: 'OpenAI', name: 'model-router', version: routerVersion }
    // The router's guardrail applies to all traffic it routes (Learn: model-router-configure).
    raiPolicyName: raiPolicyName
    routing: {
      mode: routerMode
      models: [for m in routerSubset: { format: 'OpenAI', name: m.name, version: m.version }]
    }
  }
  dependsOn: [ modelDeployments ]
}

// The project identity pulls the hosted-agent image from the private ACR
// (supported for projects created after 2026-06-25, per the Learn limitation).
resource projectAcrPull 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: acr
  name: guid(acr.id, project.id, roleAcrPull)
  properties: {
    principalId: project.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleAcrPull)
  }
}

resource projectRepositoryReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: acr
  name: guid(acr.id, project.id, roleAcrRepositoryReader)
  properties: {
    principalId: project.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleAcrRepositoryReader)
  }
}

// With network injection, evaluation runs use the PROJECT managed identity for
// their dataset uploads: Learn says to give it Foundry User at the Foundry
// resource scope during setup, or evaluation runs fail (401 assets/write, seen
// live 2026-11-11). https://learn.microsoft.com/azure/foundry/concepts/evaluation-virtual-network
resource projectFoundryUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: account
  name: guid(account.id, project.id, roleFoundryUser)
  properties: {
    principalId: project.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleFoundryUser)
  }
}

resource deployerFoundryUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(principalId)) {
  scope: project
  name: guid(project.id, principalId, roleFoundryUser)
  properties: {
    principalId: principalId
    principalType: principalType
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleFoundryUser)
  }
}

resource deployerFoundryUserAccount 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(principalId)) {
  scope: account
  name: guid(account.id, principalId, roleFoundryUser)
  properties: {
    principalId: principalId
    principalType: principalType
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleFoundryUser)
  }
}

module dataServices 'modules/data-services.bicep' = if (enableAiSearch || enableStorage || enableKeyVault) {
  name: 'data-${token}'
  params: {
    location: location
    token: token
    tags: allTags
    peSubnetId: peSubnetId
    vnetId: vnetId
    dnsZonesResourceGroup: dnsZonesResourceGroup
    enableAiSearch: enableAiSearch
    searchLocation: empty(aiSearchLocation) ? location : aiSearchLocation
    enableStorage: enableStorage
    enableKeyVault: enableKeyVault
    readerPrincipalId: project.identity.principalId
  }
  dependsOn: [ network, lzZones ]
}

var projectEndpoint = 'https://${account.properties.customSubDomainName}.services.ai.azure.com/api/projects/${project.name}'

// ------------------------------------------------------------ model gateway --
module gateway 'modules/apim-gateway.bicep' = if (modelGateway == 'apim') {
  name: 'apim-${token}'
  params: {
    location: location
    token: token
    tags: allTags
    apimSubnetId: apimSubnetId
    peSubnetId: peSubnetId
    apimZoneId: zoneId['privatelink.azure-api.net']
    projectEndpoint: projectEndpoint
    foundryAccountName: account.name
    publisherEmail: apimPublisherEmail
    disablePublicAccess: apimDisablePublicAccess
  }
  dependsOn: [ accountPe, modelDeployments, router ]
}

// ----------------------------------------------------------- operator host --
module operator 'modules/jumpbox.bicep' = if (!empty(jumpboxSshPublicKey)) {
  name: 'ops-${token}'
  params: {
    location: location
    token: token
    tags: allTags
    subnetId: opsSubnetId
    vnetId: vnetId
    sshPublicKey: jumpboxSshPublicKey
    foundryAccountName: account.name
    vmSize: jumpboxSize
    bastionDeveloper: bastionDeveloper
  }
  dependsOn: [ project ]
}

// ------------------------------------------------------------ alerts (Full) --
module opsAlerts 'modules/ops-alerts.bicep' = if (enableOpsAlerts) {
  name: 'alerts-${token}'
  params: {
    token: token
    tags: allTags
    appInsightsId: appi.id
    alertEmail: alertEmail
    monthlyBudget: monthlyBudget
  }
}

// The App Insights and container-registry project connections are created by
// hooks (postprovision.sh, acr-connection.sh), not here: in eastus2 every
// Foundry connection write returned 500 although the service saved it, and
// ARM retried the PUT until the deployment was cancelled (2026-11-10).

output AZURE_RESOURCE_GROUP string = resourceGroup().name
output FOUNDRY_PROJECT_ENDPOINT string = projectEndpoint
output AZURE_AI_PROJECT_ENDPOINT string = projectEndpoint
output AZURE_AI_PROJECT_ID string = project.id
output AZURE_AI_ACCOUNT_ID string = account.id
output AZURE_AI_ACCOUNT_NAME string = account.name
output AZURE_AI_PROJECT_NAME string = project.name
output AZURE_AI_PROJECT_PRINCIPAL_ID string = project.identity.principalId
output AZURE_AI_MODEL_DEPLOYMENT_NAME string = useRouter ? router.name : modelName
// GitHub Copilot BYOK reaches model router over Chat Completions (Learn: model-router-agents).
output AZURE_AI_MODEL_WIRE_API string = useRouter ? 'completions' : 'responses'
output AZURE_AI_FIXED_MODEL_DEPLOYMENT_NAME string = modelName
output AZURE_AI_MODEL_STRATEGY string = modelStrategy
output AZURE_CONTAINER_REGISTRY_NAME string = acr.name
output AZURE_CONTAINER_REGISTRY_ENDPOINT string = acr.properties.loginServer
output AZURE_CONTAINER_REGISTRY_RESOURCE_ID string = acr.id
output MCP_SERVER_FQDN string = mcp.properties.configuration.ingress.fqdn
output MCP_CONTAINER_APP_NAME string = mcp.name
output MCP_LOCATION string = caeLocation
output MCP_IDENTITY_PRINCIPAL_ID string = uami.properties.principalId
output APPLICATIONINSIGHTS_CONNECTION_STRING string = appi.properties.ConnectionString
output APPLICATIONINSIGHTS_RESOURCE_ID string = appi.id
output AZURE_AI_APPINSIGHTS_CONNECTION_ID string = '${project.id}/connections/${appi.name}'
output THREADLIGHT_NETWORK_PROFILE string = 'private'
output VNET_ID string = vnetId
output NAT_PUBLIC_IP string = landingZone ? '' : network!.outputs.natPublicIp
output THREADLIGHT_LANDING_ZONE bool = landingZone
output MODEL_GATEWAY_URL string = modelGateway == 'apim' ? gateway!.outputs.gatewayUrl : (modelGateway == 'external' ? modelGatewayUrl : '')
output JUMPBOX_VM_NAME string = empty(jumpboxSshPublicKey) ? '' : operator!.outputs.vmName
output AZURE_AI_SEARCH_ENDPOINT string = enableAiSearch ? dataServices!.outputs.searchEndpoint : ''
output AZURE_STORAGE_BLOB_ENDPOINT string = enableStorage ? dataServices!.outputs.storageBlobEndpoint : ''
output AZURE_KEY_VAULT_URI string = enableKeyVault ? dataServices!.outputs.keyVaultUri : ''
