// =============================================================================
// REUSE (v6 item 5): role assignments on an EXISTING Azure AI Search service.
//
// `generate_only.py --existing-search ...` copies this file to `infra/modules/`
// and deploys it in the resource group of the search service. It creates role
// assignments only; the service, its indexes and its keys are never changed.
// Roles (https://learn.microsoft.com/azure/search/search-security-rbac):
//   * the Foundry project identity reads the index (Search Index Data Reader),
//     as the private profile grants it on the search service it creates;
//   * the deployer builds the Foundry IQ knowledge base with
//     scripts/foundry_iq_setup.py: Search Service Contributor (index, knowledge
//     source, knowledge base) and Search Index Data Contributor (document upload).
// =============================================================================
targetScope = 'resourceGroup'

param searchName string

@description('Foundry project managed identity: Search Index Data Reader.')
param readerPrincipalId string

@description('Deployer principal for scripts/foundry_iq_setup.py. Empty: no deployer roles (it already holds them).')
param deployerPrincipalId string = ''

@allowed([ 'User', 'ServicePrincipal', 'Group' ])
param deployerPrincipalType string = 'User'

var roleSearchIndexDataReader = '1407120a-92aa-4202-b7e9-c0e197c71c8f'
var roleSearchServiceContributor = '7ca78c08-252a-4471-8644-bb5ff32d4ba0'
var roleSearchIndexDataContributor = '8ebe5a00-799e-43f5-93ac-243d3dce84a7'

resource search 'Microsoft.Search/searchServices@2024-06-01-preview' existing = {
  name: searchName
}

resource projectReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: search
  name: guid(search.id, readerPrincipalId, roleSearchIndexDataReader)
  properties: {
    principalId: readerPrincipalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleSearchIndexDataReader)
  }
}

resource deployerServiceContributor 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(deployerPrincipalId)) {
  scope: search
  name: guid(search.id, deployerPrincipalId, roleSearchServiceContributor)
  properties: {
    principalId: deployerPrincipalId
    principalType: deployerPrincipalType
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleSearchServiceContributor)
  }
}

resource deployerIndexDataContributor 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(deployerPrincipalId)) {
  scope: search
  name: guid(search.id, deployerPrincipalId, roleSearchIndexDataContributor)
  properties: {
    principalId: deployerPrincipalId
    principalType: deployerPrincipalType
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleSearchIndexDataContributor)
  }
}
