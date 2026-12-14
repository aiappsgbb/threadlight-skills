// =============================================================================
// REUSE (v6 item 5): role assignments on an EXISTING Foundry account and project.
//
// `generate_only.py --existing-project ... --existing-model-deployment ...`
// copies this file to `infra/modules/` and deploys it in the resource group of
// the existing account (a module scope: a role assignment must be deployed at
// the scope of the resource it is assigned on). It creates role assignments
// only; the account, project and model deployment are never created or changed.
// Role assignments use the role-definition GUID ("Azure AI User" is now shown as
// "Foundry User", and display names drift).
// =============================================================================
targetScope = 'resourceGroup'

param accountName string
param projectName string

@description('Principal that gets Foundry User on the project.')
param principalId string

@allowed([ 'User', 'ServicePrincipal', 'Group' ])
param principalType string = 'ServicePrincipal'

@description('Also Foundry User on the ACCOUNT: Foundry evaluations call the judge deployment on the account endpoint (https://learn.microsoft.com/azure/foundry/observability/how-to/evaluation-permissions).')
param accountScope bool = false

var roleFoundryUser = '53ca6127-db72-4b80-b1b0-d745d6d5456d' // formerly "Azure AI User"

resource account 'Microsoft.CognitiveServices/accounts@2025-04-01-preview' existing = {
  name: accountName
}

resource project 'Microsoft.CognitiveServices/accounts/projects@2025-04-01-preview' existing = {
  parent: account
  name: projectName
}

resource projectFoundryUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: project
  name: guid(project.id, principalId, roleFoundryUser)
  properties: {
    principalId: principalId
    principalType: principalType
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleFoundryUser)
  }
}

resource accountFoundryUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (accountScope) {
  scope: account
  name: guid(account.id, principalId, roleFoundryUser)
  properties: {
    principalId: principalId
    principalType: principalType
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleFoundryUser)
  }
}
