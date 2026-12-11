// Operational alerts for a Full-mode pilot (`enableOpsAlerts`), wired from the
// threadlight-production-ready remediation recipes OBS-105 (action group with a
// notification channel), OBS-104 (alert rules) and COST-101 (budget alert).
// Metric names: https://learn.microsoft.com/azure/azure-monitor/reference/supported-metrics/microsoft-insights-components-metrics
// Budgets: https://learn.microsoft.com/azure/templates/microsoft.consumption/budgets
// Thresholds are pilot starting points: set them from SPEC § 12 (sla) before production.
param token string
param tags object
param appInsightsId string
@description('On-call mailbox (SPEC § 12 incident_owner).')
param alertEmail string
@description('Failed requests in 5 minutes that raise the error alert.')
param failedRequestsThreshold int = 5
@description('Average server response time (ms) over 5 minutes that raises the latency alert.')
param responseTimeThresholdMs int = 30000
@description('Monthly budget for this resource group in the billing currency. 0: no budget.')
param monthlyBudget int = 0
@description('Budget start: the first day of a month. Defaults to the current month.')
param budgetStartDate string = utcNow('yyyy-MM-01')

resource actionGroup 'Microsoft.Insights/actionGroups@2023-01-01' = {
  name: 'ag-${token}'
  location: 'global'
  tags: tags
  properties: {
    groupShortName: 'threadlight'
    enabled: true
    emailReceivers: [ { name: 'on-call', emailAddress: alertEmail, useCommonAlertSchema: true } ]
  }
}

resource failedRequests 'Microsoft.Insights/metricAlerts@2018-03-01' = {
  name: 'alert-failed-requests-${token}'
  location: 'global'
  tags: tags
  properties: {
    description: 'Failed requests (HTTP >= 400 except 401) in the last 5 minutes'
    severity: 1
    enabled: true
    scopes: [ appInsightsId ]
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
        threshold: failedRequestsThreshold
        timeAggregation: 'Count'
      } ]
    }
    actions: [ { actionGroupId: actionGroup.id } ]
  }
}

resource slowRequests 'Microsoft.Insights/metricAlerts@2018-03-01' = {
  name: 'alert-response-time-${token}'
  location: 'global'
  tags: tags
  properties: {
    description: 'Average server response time over 5 minutes'
    severity: 2
    enabled: true
    scopes: [ appInsightsId ]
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
        threshold: responseTimeThresholdMs
        timeAggregation: 'Average'
      } ]
    }
    actions: [ { actionGroupId: actionGroup.id } ]
  }
}

resource budget 'Microsoft.Consumption/budgets@2023-11-01' = if (monthlyBudget > 0) {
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

output actionGroupId string = actionGroup.id
