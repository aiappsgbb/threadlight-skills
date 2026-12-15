// =============================================================================
// CANONICAL PILOT INFRA: GHCP hosted agent (Foundry) + mock MCP server (ACA)
//
// Copy to `infra/main.bicep` together with `main.parameters.json`. It is
// complete for a demo-sandbox pilot. Do not hand-add the Foundry account,
// project, model or role assignments: they are already here. It creates no
// capability host (see the note above the model deployment).
// Live-proven shape (westus3, gpt-5.4-mini GlobalStandard, azd 1.35 +
// azure.ai.agents extension, remote ACR builds) while it still created
// capability hosts. They were removed on 2026-11-07 to follow Microsoft Learn;
// that change has not been re-proven live yet.
//
// Every role assignment uses the role-definition GUID, because display names
// drift. "Azure AI User" is now shown as "Foundry User", and
// `az role assignment create --role "Azure AI User"` no longer resolves.
// =============================================================================
targetScope = 'resourceGroup'

@description('azd environment name')
param environmentName string

param location string = resourceGroup().location

@description('Extra tags (for example owner, purpose, disposable). Merged with azd-env-name.')
param tags object = {}

@description('Region of the Container Apps environment (MCP server, workspace) only. Empty: location. hooks/aca-region.sh sets ACA_LOCATION after its capacity and stuck-environment probe, within the SPEC region policy (deploy failure mode F-24; https://learn.microsoft.com/azure/container-apps/troubleshoot-environment-capacity). Foundry, models, ACR and telemetry stay in location.')
param acaLocation string = ''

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

@description('MCP container app minimum replicas. 0 (default) scales to zero when idle: no always-on cost, but the first tool call after idle waits for a cold start. Set 1 (azd env set MCP_MIN_REPLICAS 1) only to keep a warm replica for a live demo, then set it back to 0.')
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

@description('GlobalStandard pay-as-you-go capacity in thousands of TPM (billed per token, not reserved). The GHCP runtime bursts ~10 calls of ~8K tokens per case; 50 or less returned 429 in live runs.')
param modelCapacity int = 300

@description('Guardrail on every model deployment. false: Microsoft.DefaultV2, the default safety policy, declared explicitly. true: a custom policy on DefaultV2 with document attack detection on, for grounded (RAG) pilots; Learn: "Document attack detection is off by default and must be enabled" (https://learn.microsoft.com/azure/foundry/guardrails/default-safety-policies).')
param enableDocumentAttackDetection bool = false

@description('Full mode: action group, App Insights metric alerts and (monthlyBudget > 0) a resource-group budget, from the production-ready recipes OBS-105, OBS-104 and COST-101 (declared below; the private profile uses modules/ops-alerts.bicep).')
param enableOpsAlerts bool = false

@description('enableOpsAlerts: the on-call mailbox (SPEC § 12 incident_owner).')
param alertEmail string = ''

@description('enableOpsAlerts: monthly budget for this resource group in the billing currency. 0: no budget.')
param monthlyBudget int = 0

@description('Budget start: the first day of a month. Defaults to the current month.')
param budgetStartDate string = utcNow('yyyy-MM-01')

var token = uniqueString(subscription().id, resourceGroup().id, environmentName)
var extraTagPairs = filter(split(trim(extraTags), ' '), pair => contains(pair, '=') && !startsWith(pair, '='))
var extraTagObject = toObject(extraTagPairs, pair => split(pair, '=')[0], pair => substring(pair, indexOf(pair, '=') + 1))
var allTags = union(tags, extraTagObject, { 'azd-env-name': environmentName })

// The resource group azd created gets the same tags (its own tags are kept), only when extra tags are set.
resource resourceGroupTags 'Microsoft.Resources/tags@2021-04-01' = if (!empty(extraTagObject)) {
  name: 'default'
  properties: { tags: union(resourceGroup().?tags ?? {}, allTags) }
}

// Role definition GUIDs (pinned)
var roleAcrPull = '7f951dda-4ed3-4680-a7ca-43fe172d538d'
var roleAcrRepositoryReader = 'b93aa761-3e63-49ed-ac28-beffa264f7ac'
var roleFoundryUser = '53ca6127-db72-4b80-b1b0-d745d6d5456d' // formerly "Azure AI User"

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
  properties: { Application_Type: 'web', WorkspaceResourceId: law.id }
}

resource uami 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'id-${token}'
  location: location
  tags: allTags
}

resource acr 'Microsoft.ContainerRegistry/registries@2023-07-01' = {
  name: 'cr${token}'
  location: location
  tags: allTags
  sku: { name: 'Basic' }
  properties: { adminUserEnabled: false }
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

var caeLocation = empty(acaLocation) ? location : toLower(acaLocation)
var acaMoved = caeLocation != toLower(location)

resource cae 'Microsoft.App/managedEnvironments@2024-03-01' = {
  // A failed or stuck environment keeps its name and region: a moved one has the region in its name.
  name: acaMoved ? 'cae-${caeLocation}-${token}' : 'cae-${token}'
  location: caeLocation
  tags: allTags
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: { customerId: law.properties.customerId, sharedKey: law.listKeys().primarySharedKey }
    }
  }
}

resource mcp 'Microsoft.App/containerApps@2024-03-01' = {
  name: 'ca-mcp-${token}'
  location: caeLocation
  tags: union(allTags, { 'azd-service-name': 'mcp' })
  identity: { type: 'UserAssigned', userAssignedIdentities: { '${uami.id}': {} } }
  dependsOn: [ uamiAcrPull ]
  properties: {
    managedEnvironmentId: cae.id
    configuration: {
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

resource account 'Microsoft.CognitiveServices/accounts@2025-04-01-preview' = {
  name: 'ais-${token}'
  location: location
  tags: allTags
  kind: 'AIServices'
  sku: { name: 'S0' }
  identity: { type: 'SystemAssigned' }
  properties: {
    customSubDomainName: 'ais-${token}'
    publicNetworkAccess: 'Enabled'
    disableLocalAuth: true
    allowProjectManagement: true
  }
}

resource project 'Microsoft.CognitiveServices/accounts/projects@2025-04-01-preview' = {
  parent: account
  name: 'proj-${token}'
  location: location
  tags: allTags
  identity: { type: 'SystemAssigned' }
  properties: { displayName: environmentName, description: 'Threadlight pilot' }
}

// No capability hosts: the current hosted-agent backend provisions its own
// infrastructure, and Microsoft Learn says to remove capability host creation
// from provisioning scripts
// (https://learn.microsoft.com/azure/foundry/agents/how-to/migrate-hosted-agent-preview).
// Create capability hosts only for a bring-your-own-resources (standard) setup.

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

// ------------------------------------------------------------ alerts (Full) --
// Same resources as the private profile's modules/ops-alerts.bicep (recipes OBS-105,
// OBS-104, COST-101). Metric names: https://learn.microsoft.com/azure/azure-monitor/reference/supported-metrics/microsoft-insights-components-metrics
// Thresholds are pilot starting points: set them from SPEC § 12 (sla) before production.
resource actionGroup 'Microsoft.Insights/actionGroups@2023-01-01' = if (enableOpsAlerts) {
  name: 'ag-${token}'
  location: 'global'
  tags: allTags
  properties: {
    groupShortName: 'threadlight'
    enabled: true
    emailReceivers: [ { name: 'on-call', emailAddress: alertEmail, useCommonAlertSchema: true } ]
  }
}

resource failedRequests 'Microsoft.Insights/metricAlerts@2018-03-01' = if (enableOpsAlerts) {
  name: 'alert-failed-requests-${token}'
  location: 'global'
  tags: allTags
  properties: {
    description: 'Failed requests (HTTP >= 400 except 401) in the last 5 minutes'
    severity: 1
    enabled: true
    scopes: [ appi.id ]
    evaluationFrequency: 'PT5M'
    windowSize: 'PT5M'
    criteria: {
      'odata.type': 'Microsoft.Azure.Monitor.SingleResourceMultipleMetricCriteria'
      allOf: [ {
        criterionType: 'StaticThresholdCriterion'
        name: 'failed'
        metricNamespace: 'microsoft.insights/components'
        metricName: 'requests/failed'
        operator: 'GreaterThanOrEqual'
        threshold: 5
        timeAggregation: 'Count'
      } ]
    }
    actions: [ { actionGroupId: actionGroup.id } ]
  }
}

resource slowRequests 'Microsoft.Insights/metricAlerts@2018-03-01' = if (enableOpsAlerts) {
  name: 'alert-response-time-${token}'
  location: 'global'
  tags: allTags
  properties: {
    description: 'Average server response time over 5 minutes'
    severity: 2
    enabled: true
    scopes: [ appi.id ]
    evaluationFrequency: 'PT5M'
    windowSize: 'PT5M'
    criteria: {
      'odata.type': 'Microsoft.Azure.Monitor.SingleResourceMultipleMetricCriteria'
      allOf: [ {
        criterionType: 'StaticThresholdCriterion'
        name: 'duration'
        metricNamespace: 'microsoft.insights/components'
        metricName: 'requests/duration'
        operator: 'GreaterThan'
        threshold: 30000
        timeAggregation: 'Average'
      } ]
    }
    actions: [ { actionGroupId: actionGroup.id } ]
  }
}

resource budget 'Microsoft.Consumption/budgets@2023-11-01' = if (enableOpsAlerts && monthlyBudget > 0) {
  name: 'budget-${token}'
  properties: {
    category: 'Cost'
    amount: monthlyBudget
    timeGrain: 'Monthly'
    timePeriod: { startDate: budgetStartDate }
    notifications: {
      actual80: {
        enabled: true
        operator: 'GreaterThanOrEqualTo'
        threshold: 80
        thresholdType: 'Actual'
        contactEmails: [ alertEmail ]
        contactGroups: [ actionGroup.id ]
      }
      forecast100: {
        enabled: true
        operator: 'GreaterThanOrEqualTo'
        threshold: 100
        thresholdType: 'Forecasted'
        contactEmails: [ alertEmail ]
        contactGroups: [ actionGroup.id ]
      }
    }
  }
}

// F-06: the project identity pulls the hosted-agent image from ACR.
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

// The deployer needs a Foundry data-plane role at project scope before
// `azd deploy` creates the hosted agent. Subscription Owner alone returns 403.
resource deployerFoundryUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(principalId)) {
  scope: project
  name: guid(project.id, principalId, roleFoundryUser)
  properties: {
    principalId: principalId
    principalType: principalType
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleFoundryUser)
  }
}

// Foundry evaluations (`python evals/run_evals.py`) invoke the judge model
// deployment on the ACCOUNT endpoint (POST /openai/evals). A project-only
// grant returned 401 "lacks ... OpenAI/evals/write" in the 2026-11-07 live run.
// Learn: "If an evaluation invokes a model deployment, assign Foundry User at
// the Foundry account scope" and "Run agent evaluations with the Azure
// Developer CLI: your identity, Foundry User, the Foundry resource"
// (https://learn.microsoft.com/azure/foundry/observability/how-to/evaluation-permissions).
resource deployerFoundryUserAccount 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(principalId)) {
  scope: account
  name: guid(account.id, principalId, roleFoundryUser)
  properties: {
    principalId: principalId
    principalType: principalType
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleFoundryUser)
  }
}

// Foundry injects APPLICATIONINSIGHTS_CONNECTION_STRING into hosted agents only
// when monitoring is configured on the project
// (https://learn.microsoft.com/azure/foundry/agents/how-to/configure-hosted-agent-telemetry).
// The AppInsights project connection (one per project) is created by
// hooks/postprovision.sh, not here: on 2026-11-10 in eastus2 every connection
// write returned 500 although the service saved it, and ARM retried the PUT
// until the deployment was cancelled. The hook writes once and checks a read-back.

var projectEndpoint = 'https://${account.properties.customSubDomainName}.services.ai.azure.com/api/projects/${project.name}'
output AZURE_RESOURCE_GROUP string = resourceGroup().name
output FOUNDRY_PROJECT_ENDPOINT string = projectEndpoint
output AZURE_AI_PROJECT_ENDPOINT string = projectEndpoint
output AZURE_AI_PROJECT_ID string = project.id
output AZURE_AI_ACCOUNT_ID string = account.id
output AZURE_AI_ACCOUNT_NAME string = account.name
output AZURE_AI_PROJECT_NAME string = project.name
output AZURE_AI_MODEL_DEPLOYMENT_NAME string = useRouter ? router.name : modelName
// GitHub Copilot BYOK reaches model router over Chat Completions (Learn: model-router-agents).
output AZURE_AI_MODEL_WIRE_API string = useRouter ? 'completions' : 'responses'
output AZURE_AI_FIXED_MODEL_DEPLOYMENT_NAME string = modelName
output AZURE_AI_MODEL_STRATEGY string = modelStrategy
output AZURE_CONTAINER_REGISTRY_NAME string = acr.name
output AZURE_CONTAINER_REGISTRY_ENDPOINT string = acr.properties.loginServer
output MCP_SERVER_FQDN string = mcp.properties.configuration.ingress.fqdn
output MCP_IDENTITY_PRINCIPAL_ID string = uami.properties.principalId
output APPLICATIONINSIGHTS_CONNECTION_STRING string = appi.properties.ConnectionString
// Read by scripts/record_deploy_evidence.py (telemetry evidence for the Foundry package gate).
output APPLICATIONINSIGHTS_RESOURCE_ID string = appi.id
// The hook records the actual connection id; this is the name it creates.
output AZURE_AI_APPINSIGHTS_CONNECTION_ID string = '${project.id}/connections/${appi.name}'
