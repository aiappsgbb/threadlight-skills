---
name: threadlight-consumption-iq
description: >-
  Project Azure cost from deployed Bicep + SPEC § 12, compare viable SKUs, and
  emit cost-projection.md + cost-manifest.json after safe-check. Also supports
  no-pilot pre-sales estimates with phased rollout, EA/MCA discount, and a
  one-pager. Owns opt-in read-only actuals and scope-bound reconciliation from
  Cost Management, Monitor, and Log Analytics, publishing
  threadlight-cost-actuals/v1 and threadlight-cost-reconciliation/v1.
  threadlight-production-ready only consumes verified artifacts. Advisory.
  USE FOR: Azure consumption projection, post-deploy cost, SKU diff, PAYG vs
  PTU, load profile, cost manifest, pre-sales estimate, EA/MCA discount, cost
  actuals, forecast vs actual, reconciliation, token economics, cost per
  successful task. DO NOT USE FOR: AOAI-only
  break-even without a pilot (use paygo-ptu-cost-analyzer); subscription bill analysis, budgets or
  rightsizing outside a pilot (use cost-analysis / cost-governance /
  cost-optimization); Bicep mutation (use threadlight-deploy).
metadata:
  version: "0.6.0"
---

# Threadlight Consumption IQ — post-deploy cost projection + SKU diff

> The single skill in the chain that asks "**what should this pilot actually
> cost to run at the customer's real production load, and which SKUs should
> we swap to before they sign off?**" and answers with a structured,
> evidence-backed artefact instead of a guess.
>
> Naming: the `-iq` suffix matches the target Field Outcomes
> view's `ai-foundry-account-iq` / `azure-account-iq` family under
> **Build & Deliver → Drive Consumption**.

## Current evidence contract

This skill owns the cost evidence lifecycle for a pilot:

1. **Forecast** — `docs/cost-projection.md` + `specs/cost-manifest.json`
   project declared load against public pricing.
2. **Read-only actuals collection** — `specs/cost-actuals-manifest.json`
   (`threadlight-cost-actuals/v1`) captures Cost Management / Monitor / Log
   Analytics evidence for a settled window.
3. **Scope-bound reconciliation manifest** —
   `specs/cost-reconciliation-manifest.json`
   (`threadlight-cost-reconciliation/v1`) proves the actuals still match the
   exact forecast, SPEC § 14 policy, and collection scope/window they were
   reconciled against.
4. **Human reconciliation report** — `docs/cost-reconciliation.md` explains the
   variance, coverage, maturity, and unit-economics result.

Production-ready consumes verified artifacts and does not query or recompute.
`threadlight-production-ready`'s cost/readiness findings are downstream
consumers of what this skill publishes:

- `COST-102` = **mature/fresh/scope-bound reconciliation**.
- `COST-103` = **PAYG/PTU recommendation at observed token volume**.
- `KPI-003` = **measured cost per successful interaction joined with eval and
  telemetry evidence**.

### Token levers behind the unit cost

The forecast prices declared tokens; it does not say why a task needs them.
[`references/token-economics/README.md`](references/token-economics/README.md)
(Threadlight-owned port) holds the per-inference cost model (uncached, cached,
cache-write and reasoning tokens), the lever ladder (prompt and tool-output diet,
deferred tool loading, cache-friendly prefixes, output budgets, compaction, model
right-sizing and router fee, service tiers) and which levers the MAF and Copilot
SDK hosted agents actually document. Judge a lever by **cost per correctly
completed business task** before go-live and by `KPI-003` after it; the design
side records the budget in SPEC § 12 `token_budget` (read by advisory `COST-008`).

## Why this skill exists

The `threadlight-*` chain ships a working agent in one session (design →
local-test → deploy → safe-check). `threadlight-production-ready`'s
pillar 10 (cost) then asks *static* questions: is a Budget declared? is
an anomaly alert wired? is `docs/cost-projection.md` present? Those are
yes/no checks. They do not answer **what the pilot will actually cost**
when the customer turns on production traffic.

Meanwhile `paygo-ptu-cost-analyzer` (in `awesome-gbb`) only covers AOAI
PAYG-vs-PTU break-even. Every other deployed resource — ACA, Cosmos,
Storage, APIM, AI Search, Foundry hosted-agent — gets eyeballed.

Without this skill the cost conversation at architecture review goes:

> **Customer FinOps:** "What's this going to cost per month at our actual
> load?"
> **SE:** "Uh, roughly… a few thousand?"

That's how pilots become lab graveyards.

This skill produces the answer in one command.

## What this skill does NOT replace

| Concern | Use instead |
|---|---|
| AOAI-only PAYG-vs-PTU break-even on a notebook (no deployed pilot) | `paygo-ptu-cost-analyzer` (awesome-gbb) |
| Static cost-pillar checks (Budget declared? anomaly alert? projection present?) | `threadlight-production-ready` pillar 10 |
| Live budget presence / anomaly posture on the target subscription or RG | `threadlight-production-ready` `COST-101` + cost-pillar budget/anomaly checks |
| Assessing the verified reconciliation bundle in a readiness report | `threadlight-production-ready` `COST-102`, `COST-103`, `KPI-003` *(artifact consumers only; no query/recompute)* |
| Bicep mutation from recommendations | `threadlight-deploy` on the next run (this skill is advisory) |
| Real-time anomaly detection | Azure-native budget/anomaly automation; this skill stays evidence-only |
| Demand forecasting / usage time-series | out of scope; threadlight-deploy/references/observability owns the trace side |

## When to invoke

| You start with… | Phase | What's produced |
|---|---|---|
| Green `threadlight-safe-check --phase post-deploy` and an upcoming customer architecture review | `run --all` | `docs/cost-projection.md` + `specs/cost-manifest.json` (+ back-filled SPEC § 12 `load_profile{}` if wizard ran) |
| Pre-deploy spec review and you want to sanity-check the SKU choices in `infra/main.bicep` before you push | `run --all --pre-deploy` | same artefacts, marked `pre_deploy: true` in manifest (no `azd env` walk; Bicep-only) |
| Re-run with `load_profile{}` already populated and recent deploy | `run --all` (wizard auto-skips) | refreshed artefacts |
| You want to check just one resource (e.g. "did we pick the right APIM tier?") | `project --only Microsoft.ApiManagement/service` | partial artefacts, scoped manifest |

> **Rule of thumb.** Run this **after** `safe-check` and **before**
> `production-ready`. `threadlight-auto` will wire it in automatically.

## The chain (where this fits)

```
threadlight-design → threadlight-demo-data-factory → threadlight-local-test →
threadlight-deploy → threadlight-safe-check →
threadlight-consumption-iq      ← THIS SKILL
microsoft-foundry + threadlight-deploy/references/observability →
threadlight-production-ready
```

## Inputs (contracts)

| Input | Source | Required |
|---|---|---|
| `specs/manifest.json → deployment_manifest{}` | `threadlight-design` | yes — **or** derived from the export's `infra/` + `azure.yaml` in Kratos-export mode |
| `infra/main.bicep` + modules | repo | yes |
| `azd env get-values` | live azd env | yes (skip with `--pre-deploy` to read Bicep only) |
| `specs/SPEC.md § 11c` (tech-stack selectors) | `threadlight-design` | yes — not present in a Kratos export; resources come from `infra/` instead |
| `specs/SPEC.md § 12 → load_profile{}` (NEW sub-block) | this skill's wizard OR hand-authored | yes (skill writes it back if absent; in Kratos-export mode it writes to `use-cases/<x>/load-profile.yml` since there's no SPEC) |
| Recent Application Insights / `threadlight-deploy/references/observability` traces | live monitor | optional (fidelity boost post-launch) |

### Kratos-export mode (discover from `infra/`, not from a SPEC)

For a **Kratos-exported project** (`src/hosted-agent/` + `use-cases/<x>/`,
trimmed `infra/` — see [`docs/KRATOS-BRIDGE.md`](../../docs/KRATOS-BRIDGE.md))
there is no `specs/SPEC.md` and no `specs/manifest.json`. Adapt the `discover`
phase:

- **Walk the export's `infra/` (`az bicep build` → ARM JSON) + `azd env
  get-values`** to enumerate deployed resources, instead of reading a
  `deployment_manifest{}`. This is the same ARM-walker path the skill already
  uses — just sourced from the export's own Bicep.
- **Tolerate Kratos resource naming.** The trimmed Kratos infra names Cosmos /
  Foundry / ACA resources differently than a `threadlight-design` deployment.
  Match resources by **ARM type** (e.g. `Microsoft.DocumentDB/databaseAccounts`,
  `Microsoft.App/containerApps`, `Microsoft.CognitiveServices/accounts`) and by
  `azd env` output keys, **not** by hard-coded `threadlight-design` names. The
  trimmed infra has **no APIM** — simply omit the APIM projector rather than
  reporting it missing.
- **`load_profile{}` has no SPEC to write back to.** Run the wizard as usual,
  but persist the result to `use-cases/<x>/load-profile.yml` (and still emit
  `specs/cost-manifest.json` + `docs/cost-projection.md`). Idempotent on re-run.

### NEW: SPEC § 12 `load_profile{}` sub-block

Documented in `references/load-profile-schema.md`. Seven required
fields; the skill **fails fast** (no math, friendly error) if any are
blank after the wizard completes — we never produce a projection on
guessed numbers.

```yaml
load_profile:
  workload_class: chat-agent | batch | scheduled | hybrid
  peak_concurrent_sessions: 50
  avg_requests_per_session: 8
  avg_tokens_per_request: 1500
  peak_requests_per_second: 12
  business_hours_only: true
  cosmos_gb_year_one: 50
  storage_gb_year_one: 100
  ai_search_documents: 50000
  monthly_growth_rate: 0.15
  declared_constraints:
    max_p95_latency_ms: 2500
    min_redundancy: zone-redundant
    pinned_region: eastus2
```

## Outputs (contracts)

| Output | Consumer | Format |
|---|---|---|
| `docs/cost-projection.md` | humans + `threadlight-production-ready` `COST-005` | markdown: per-resource sections, side-by-side SKU tables, top-N recommendations, mermaid cost share donut |
| `specs/cost-manifest.json` | `threadlight-production-ready` `COST-005..007` + `threadlight-auto` resumability + downstream CI | strict v1 schema (see `references/cost-manifest-schema.md`) |
| `specs/cost-actuals-manifest.json` | reconciliation + audit trail | read-only settled-window capture (`threadlight-cost-actuals/v1`) |
| `specs/cost-reconciliation-manifest.json` | `threadlight-production-ready` `COST-102`, `COST-103`, `KPI-003` | strict reconciliation verdict bundle (`threadlight-cost-reconciliation/v1`) |
| `docs/cost-reconciliation.md` | humans + handoff review | markdown summary of scope/window, variance, coverage, unallocated cost, and unit economics |
| `specs/SPEC.md § 12 load_profile{}` | re-runs of this skill, future deploys, `threadlight-design` template | back-filled if wizard ran |

## Resource coverage matrix (v1)

| Azure resource | Compared variants |
|---|---|
| AOAI model deployments | PAYG ↔ PTU (1/4/10/25/50/100 units); region (eastus2 / sweden / etc.); model swap (gpt-4o ↔ gpt-4o-mini) |
| Foundry hosted-agent | tier ↑/↓ |
| Azure Container Apps | Consumption ↔ Dedicated D4/D8/E4/E8; min/max replicas |
| Cosmos DB (NoSQL) | provisioned (1k/4k/10k RU) ↔ serverless ↔ autoscale |
| Storage account | redundancy (LRS/ZRS/GRS); access tier (hot/cool/cold/archive) |
| APIM | Consumption ↔ Basic v2 ↔ Standard v2 ↔ Premium |
| Azure AI Search | Free / Basic / S1 / S2 / S3; replica × partition combos |

**Out of scope for v1:** Reservations / Savings Plans, EA / MCA discounts,
automatic Bicep mutation, multi-region failover cost, spot ACA pricing,
cross-cloud comparison.

## Phases

| Phase | Script | What it does | Resumable from |
|---|---|---|---|
| 1. discover | `discover.py` | Walk Bicep + `azd env` → list of normalized resource selectors | always |
| 2. load-profile | `load_profile_wizard.py` | Read SPEC § 12; if missing, run interactive prompt; write back to SPEC. A demo sandbox (SPEC § 11f `deployment_target: demo-sandbox`) gets the wizard defaults without a question, recorded as `profile_source: wizard-defaults`; `--ask` asks anyway (the SE wants a real cost projection), `--defaults` forces the defaults | always (idempotent) |
| 3. price | `pricing_client.py` | Hit `Azure-pricing` MCP for each SKU + 2–3 alternatives per resource | cache to `.threadlight/cost-cache.json` (TTL 24h) |
| 4. project | `projectors/<resource>.py` | Apply per-resource consumption formulas to load_profile | always |
| 5. compare | `projectors/<resource>.py` | Build per-resource alternative comparisons | always |
| 6. recommend | `recommender.py` | Score alternatives vs `declared_constraints`; rank by $/mo savings | always |
| 7. emit | `emitter.py` | Write `docs/cost-projection.md` + `specs/cost-manifest.json` | always |

## CLI surface

```bash
# Individual phases
scripts/consumption_iq.py discover
scripts/consumption_iq.py load-profile [--non-interactive] [--defaults | --ask]
scripts/consumption_iq.py price
scripts/consumption_iq.py project [--only <resource_kind>]
scripts/consumption_iq.py recommend
scripts/consumption_iq.py emit

# Chained
scripts/consumption_iq.py run --all
scripts/consumption_iq.py run --all --pre-deploy   # skip azd env walk; Bicep-only

# Opt-in live actuals (read-only; never reached without these commands/flags)
scripts/consumption_iq.py actuals \
  --start 2026-08-01 --end 2026-08-08 \
  --subscription <sub-id> --resource-group <rg> \
  --monitor-resource-id /subscriptions/<sub-id>/resourceGroups/<rg>/providers/Microsoft.CognitiveServices/accounts/<account> \
  --workspace-resource-id /subscriptions/<sub-id>/resourceGroups/<rg>/providers/Microsoft.OperationalInsights/workspaces/<ws>

scripts/consumption_iq.py reconcile          # local documents only, no Azure calls
scripts/consumption_iq.py reconcile --expect-subscription <sub-id> --expect-resource-group <rg>
scripts/consumption_iq.py run --all --with-actuals --start 2026-08-01 --end 2026-08-08

# Opt-in portfolio: cost per use case and per agent across a subscription (read-only)
scripts/consumption_iq.py portfolio --subscription <sub-id> --start 2026-11-01 --end 2026-11-11 \
  --use-case-tag workload --workspace-resource-id <log-analytics-workspace-arm-id>
```

### Live actuals + reconciliation (opt-in)

`run --all` is unchanged and **offline**: it reads Bicep/SPEC and the public
Retail Prices API and never contacts a customer subscription. Live evidence is
reached only by naming `actuals` / `reconcile`, or by adding `--with-actuals`.

| Command | Reads Azure? | Writes |
|---|---|---|
| `actuals` | yes (read-only) | `specs/cost-actuals-manifest.json` |
| `reconcile` | **no** — not one call | `specs/cost-reconciliation-manifest.json`, `docs/cost-reconciliation.md`, `specs/cost-history/` |
| `run --all --with-actuals` | yes (read-only) | forecast artefacts **plus** all of the above |

**What `reconcile` trusts.** `reconcile` re-projects local documents and
issues **no Azure call at all**, so it takes the scope and window recorded in
the actuals manifest you point it at as given. Standalone `reconcile` still has
no `--start`/`--end`, so it does not re-collect or re-verify the window from
Azure, and `actuals_ref.sha256` still pins the exact evidence bytes you chose.
If you want a local scope guardrail, pass `--expect-subscription` and/or
`--expect-resource-group`: the command compares the recorded manifest scope to
those expected values before reconciling and exits `2` on mismatch. It
publishes the chosen subscription, resource group and window under
**Collection scope** either way, so a reviewer can see exactly what the offline
verdict rests on. (Under `run --all --with-actuals` the collection flags do
exist, and a manifest whose scope or window disagrees with them stops the run.)

**Flags.** `--start` / `--end` are `YYYY-MM-DD` (`--end` exclusive, must be
after `--start`). `--subscription` defaults to `AZURE_SUBSCRIPTION_ID`,
`--resource-group` to `AZURE_RESOURCE_GROUP`; if neither is resolvable the
command exits `2` **before** any projection or network call.
`--monitor-resource-id` and `--workspace-resource-id` are full **ARM resource
IDs** — the AI/Cognitive account to read token metrics from, and the Log
Analytics workspace holding traces. They are never a customer/tenant GUID, and
no customer GUID is ever required or recorded. Both are optional: without them
the token and interaction rows degrade to a warning and the cost evidence is
still collected. Sidecar paths: `--actuals-manifest`,
`--reconciliation-manifest`, `--reconciliation-report` (`--report` on
`reconcile`), `--cost-history`. `--pre-deploy` and `--pre-sales` are rejected
with exit `2` alongside `--with-actuals` — there are no actuals before a
deployment exists.

**RBAC.** Grant at the narrowest scope that covers the window, and read-only:

| Role | Why |
|---|---|
| **Cost Management Reader** | `Microsoft.CostManagement/query` on the subscription or resource group |
| **Monitoring Reader** | token metrics on the AI/Cognitive account |
| **Log Analytics Reader** | the interaction/trace query on the workspace |

No write, deploy or Bicep-mutation permission is used or needed — this skill
is advisory and never mutates infrastructure.

**Tenant isolation.** Run under a per-tenant `AZURE_CONFIG_DIR` and assert
`az account show` matches the intended tenant *and* subscription before
invoking `actuals` or `--with-actuals`, so evidence can never be collected
from the wrong customer.

**What the numbers mean.** Cost Management returns **usage pre-tax amortised
cost**, not an invoice: taxes, credits, purchases, marketplace charges and
reservation amortisation policies are out of scope, so an actuals total is a
usage signal to compare against a forecast, never a billing statement. Usage
data refreshes roughly every **4 hours** and daily is the finest useful
granularity, so cadence at most **daily** over a closed window; the CLI issues
each query once and **never polls or retries in a loop**.

**Exit 5** is advisory: the reconciliation is `not-verified`. It is always
returned **after** every artefact has been written — the evidence an operator
needs to close the gap is exactly what an early exit would destroy. It is the
ordinary outcome of `reconcile` and `run --all --with-actuals` on a pilot
that is not yet mature.

`actuals` on its own does not normally return 5. A missing token or
interaction query degrades `usage.interaction_status` /
`usage.model_attribution_status` to `not-verified`, records a warning, and
still emits a top-level `status: pass` manifest — so the command returns `0`.
Evidence that cannot be parsed at all raises instead and surfaces as `3` (or
`2` for bad local input). Exit 5 stays wired to the actuals verdict because
the schema permits a `not-verified` document and a supplied or
extension-produced manifest may carry one.

**Live evidence.** The `cost-actuals-manifest.json` shape above was pinned
against a real, read-only Cost Management / Monitor / Log Analytics probe
run against an isolated personal demo subscription — never a customer or
shared tenant. `references/live-actuals-probe.md` is the exact runbook
(isolation contract, commands, RBAC, `RAW_EVIDENCE_DIR` handling,
sanitization checklist, findings); its sanitized result is
`references/fixtures/sample-cost-actuals/live-shape.json` — synthetic
identifiers and dollar amounts, real shape. No raw evidence, real
identifier, or dollar amount from that probe is retained anywhere in this
repository.

Official references:
- Cost Management Query API — <https://learn.microsoft.com/en-us/rest/api/cost-management/query/usage>
- Understand Cost Management data (refresh cadence, what usage cost includes) — <https://learn.microsoft.com/en-us/azure/cost-management-billing/costs/understand-cost-mgt-data>

### Portfolio: cost per use case and per agent (opt-in, read-only)

`actuals` and `reconcile` answer for one pilot's resource group. When a customer runs
several pilots in one subscription, or several agents on one Foundry account, use:

```bash
scripts/consumption_iq.py portfolio \
  --subscription <sub-id> --start 2026-11-01 --end 2026-11-11 \
  --use-case-tag workload --use-case-tag process \
  --workspace-resource-id /subscriptions/<sub-id>/resourceGroups/<rg>/providers/Microsoft.OperationalInsights/workspaces/<ws>
```

It writes `specs/cost-portfolio-manifest.json` (`threadlight-cost-portfolio/v1`) and
`docs/cost-portfolio.md`:

| Figure | Label | Source |
|---|---|---|
| Cost per use case | Measured | Cost Management Query at subscription scope, daily, grouped by `ResourceGroupName` and `ServiceName`; resource groups map to a use case through the first matching resource-group tag (`--use-case-tag`, repeatable). Untagged groups stay in an **Unattributed** row so the subscription total stays complete. |
| Cost per agent | Calculated | A resource group serving several agents (for example a text agent and its voice front-end on one Foundry account) is split by each agent's share of successful `invoke_agent` spans (`gen_ai.agent.name`, `microsoft.foundry.project.id`) from the named Log Analytics workspaces. Server spans (`AppRequests`) are counted; client spans only when an agent has none. Token-weighted allocation needs `gen_ai.usage.*` on the spans, which current hosted-agent spans did not carry in our test. |
| Cost per successful invocation | Calculated | Measured cost ÷ successful agent invocations. It is **not** the SPEC § 14 success event: the verified per-pilot KPI-003 still comes from `reconcile`. No telemetry means no unit cost, never zero. |
| Next 30 days | Forecast | [Cost Management Forecast](https://learn.microsoft.com/rest/api/cost-management/forecast/usage) per use case (resource-group filter) for the `--forecast-top` most costly use cases (default 10). Throttling (429) is retried with the bounded back-off; a use case with too little history answers `FailedDependency` ([documented](https://learn.microsoft.com/azure/cost-management-billing/costs/cost-management-error-codes)). Either way, or outside the top N, it gets a **run-rate** (actual × 30 ÷ window days) labelled as such, never shown as a forecast. |

Same guardrails as `actuals`: `AZURE_CONFIG_DIR` required, `az account show` must
match `--subscription`, argv lists only, read-only calls (`az group list`, Cost
Management Query and Forecast POST-shaped reads, Log Analytics query). Non-USD or
mixed currencies (USD-only, like `actuals`), malformed rows or rows outside the
window fail closed (exit `3`); so does a Cost Management query still throttled after
the bounded retries.
RBAC: **Cost Management Reader** and **Reader** on the subscription, **Log
Analytics Reader** on each workspace.

**Cross-product boundary.** Copilot Studio and Microsoft 365 Copilot pay-as-you-go
meters are billed to the Azure subscription linked to their billing plan and appear
in Azure Cost Management ([Power Platform pay-as-you-go usage and billing](https://learn.microsoft.com/power-platform/admin/pay-as-you-go-usage-costs)),
so they show up here under the resource group of their Power Platform account.
Seat licences, capacity packs and prepaid Copilot Credits are not Azure usage rows.
Microsoft Graph exposes Copilot Credit consumption per security group only as a
[beta API](https://learn.microsoft.com/microsoft-365/copilot/extensibility/api/admin-settings/cost-management/costmanagementgroupusagerecord-list),
not per agent and not supported for production; the portfolio does not read it.

**Live run (2026-11-11, internal subscription, read-only).** Ten-day window over a
subscription with a few dozen pilot and demo resource groups: totals complete
(attributed + unattributed = subscription total), use cases resolved from
`workload` / `process` / `purpose` / `azd-env-name` tags, two agents sharing one
Foundry account (text agent and its Hosted Voice front-end) split by invocation
share, a single-agent pilot with its own workspace, 7 of the top 10 forecasts
returned by Cost Management and 3 throttled after retries (shown as run-rate). The
first live run also caught a KQL syntax error (`project` is an operator), now
covered by a regression test. No identifiers or amounts from that run are kept in
this repository.

### Exit codes

| Code | Meaning |
|---|---|
| 0 | Artefacts produced |
| 2 | Missing prerequisite (no SPEC § 12, stale `safe-check`, unresolved `--subscription`/`--resource-group`, unreadable or invalid local JSON) |
| 3 | I/O failure, `Azure-pricing` MCP unavailable AND no fixture fallback for at least one required SKU, or a mandatory cost source could not be collected/published |
| 4 | `load_profile{}` incomplete after wizard (interactive mode required) |
| 5 | Advisory: the reconciliation is `not-verified` (returned **after** every artefact is written). `actuals` reaches it only for a `not-verified` manifest, which its own collection path does not normally produce |

Single-file design where possible; stdlib only; `Azure-pricing` MCP via
subprocess + JSON. Mirrors the dependency posture of
`threadlight-safe-check` and `threadlight-production-ready`.

## Downstream wiring

### `threadlight-production-ready` cost pillar updates

| Check | Update |
|---|---|
| `COST-005` (projection artefact present) | now passes only if **both** `docs/cost-projection.md` and `specs/cost-manifest.json` exist **and** `generated_at` is within 30 days of the latest deploy |
| **NEW `COST-006`** (recommendations addressed) | reads `recommendations[]`; flags `must-fix` if any rec with `monthly_savings_usd > $100/mo` is unaddressed (i.e., `current_sku` still matches deployed selectors); flags `should-fix` for recs ≥ $25/mo |
| `COST-102` | relays **mature/fresh/scope-bound reconciliation** from `specs/cost-reconciliation-manifest.json`; production-ready consumes the verdict and does not query or recompute |
| `COST-103` | relays the **PAYG/PTU recommendation at observed token volume** from `drivers.payg_ptu`; production-ready does not author new break-even math |
| `KPI-003` | reports **measured cost per successful interaction** only when the reconciled actuals can be joined with eval evidence and telemetry/traces; otherwise it stays `not-verified` |

### `threadlight-auto` orchestrator updates

- Insert phase between `safe-check` (post-deploy gate) and
  `production-ready`. Smart-recovery: skip phase 2 (wizard) on a re-run
  if SPEC § 12 `load_profile{}` is filled **and** `cost-manifest.json`
  is newer than the last deploy.

### `threadlight-design` updates

- Generated `specs/SPEC.md § 12` now emits an empty `load_profile:`
  skeleton with comments pointing at this skill — so the wizard always
  has something to fill in rather than a missing section.

## Pre-sales phased estimate mode

The default mode above answers *"what does this deployed pilot cost?"*. The
**pre-sales mode** answers the question that comes **before** a pilot exists:
*"what will this cost as the customer adopts it — POC, then expansion, then
business-wide?"* — without a deployed repo, an `azd env`, or a SPEC § 12 block.

```
# from a rollout profile (.json or .yaml), no deploy required
scripts/consumption_iq.py estimate --rollout rollout.json \
  --onepager docs/estimate-onepager.html
# or fold into the run wrapper (writes the post-deploy manifest path the
# production-ready COST gates read — see "outputs" below)
scripts/consumption_iq.py run --all --pre-sales --rollout rollout.json
```

A **rollout profile** declares N adoption phases; each phase carries its own
`load_profile{}` (same schema as SPEC § 12) and a hardening `posture`
(`demo` | `production` | `production-hardened`). The profile is **repo-optional**:
declare the resource topology directly on it — a top-level `resources[]` and/or a
per-phase `resources[]` override — and the estimate runs with no Bicep / `azd`
walk at all. A per-phase override is what expresses the real land-and-expand SKU
step (e.g. AI Search **Basic** in the POC → **S2/S3** once it's business-wide).
Only when a rollout declares **no** topology does the CLI fall back to repo
discovery. Per phase the orchestrator:

1. projects **every** resource at that phase's load (reusing the per-resource
   projectors — the Log Analytics workspace included, so GenAI OTel ingestion
   is sized explicitly, not forgotten);
2. appends the **production-hardening / estate delta** for that posture — the
   SKUs that appear when a workload leaves "pilot" and enters regulated
   production (Front Door + WAF, Private Endpoints, Defender, Sentinel, DDoS,
   multi-region DR, the non-prod estate copy), each tagged
   `shared_platform_billed` so estate-amortised items are honest;
3. scores SKU recommendations on the **current** phase only.

Optional `--discount 0.85 --discount-basis ea` applies a flat EA/MCA multiplier
(only `ea`/`mca` may carry a sub-1.0 multiplier; `retail` + a real discount, or
any out-of-range multiplier, fail fast with exit 4). The retail number is always
preserved alongside the discounted one. Outputs:
`docs/cost-estimate.md`, `specs/cost-estimate-manifest.json` (schema 1.1,
`pre_sales: true`, top-level `totals.*` mirror the current phase so the
`production-ready` COST gates still read a number), and the seller one-pager.
The standalone `estimate` subcommand writes those dedicated `cost-estimate*`
paths; `run --all --pre-sales` instead writes the phased manifest to the
**post-deploy** paths (`docs/cost-projection.md` / `specs/cost-manifest.json`) on
purpose, so the `production-ready` COST-005/006 gates consume one manifest
regardless of which mode produced it.

### Estimate-framing discipline (non-negotiable)

**A pre-sales number is dangerous because it looks authoritative.** Every figure
this mode emits is a planning **ESTIMATE at public list prices for one generic
pilot — not a quote.** Violating the letter of this rule violates its spirit.

| Rationalization | Reality |
|---|---|
| "The customer just wants one number." | One bare number is the failure mode. Show the phased ramp + the word *estimate*. |
| "It's basically a quote, I'll call it that." | It is **not** a quote. Real pricing depends on the customer's agreement, region, and commitment. Say "estimate". |
| "Discounted figure = their EA price." | The multiplier is **your assumption**, not a contractual rate. Keep retail visible; caveat the discount. |
| "Hardening is overkill for the demo." | Demo posture *has* no hardening. The delta only appears at `production`/`production-hardened` — and it's a deliberate, labelled choice. |
| "Logs are cheap, skip them." | GenAI OTel ingests on every span. The observability line is frequently top-3 — size it. |

**Red flags — STOP if you catch yourself:**

- About to present a single $/mo figure with no "estimate" framing.
- About to call any figure a "quote" or "price".
- About to share an `audience: internal` one-pager (the "do not share" / seller
  talk-track variant) with the customer.
- About to present a discounted number without the EA-assumption caveat.

### Classification discipline (internal vs customer)

The one-pager renders for one of two audiences:

| Audience | Classification strip | Seller talk-track ("how to open") | Use |
|---|---|---|---|
| `internal` (default) | **"Microsoft internal · do not share with the customer"** | included | sales enablement — peers start the conversation |
| `customer` | omitted | omitted | a customer-safe leave-behind |

`--audience` overrides; otherwise the one-pager inherits the **current phase's**
audience. Never hand the internal variant to a customer.

## Pricing source

- **Primary:** `Azure-pricing` MCP tool (live Azure Retail Prices API).
- **Fallback:** `references/pricing-fixtures/<resource>.json` (versioned
  snapshots, refreshed quarterly by a CI job).
- Every emitted `monthly_cost_usd` is tagged with
  `price_source: live | fixture | fallback` so reviewers can see what's
  stale.

## Reference index

- `references/load-profile-schema.md` — SPEC § 12 `load_profile{}` schema
- `references/cost-manifest-schema.md` — `specs/cost-manifest.json` v1 schema
- `references/rollout-profile-schema.md` — pre-sales phased `rollout_profile{}` schema
- `references/cost-estimate-manifest-schema.md` — phased estimate manifest (schema 1.1)
- `references/hardening-delta-catalog.json` — per-posture production-hardening / estate delta
- `references/onepager-template.html` — seller one-pager template (HTML, best-effort PDF)
- `references/consumption-formulas.md` — per-resource math + citations
- `references/token-economics/README.md` — token levers, cost per correctly
  completed task, runtime applicability (Threadlight-owned port, see its `PROVENANCE.md`)
- `references/pricing-fixtures/*.json` — fallback price snapshots
- `references/fixtures/sample-pilot-consumption/` — end-to-end fixture
  with filled SPEC + manifest + expected golden artefacts (used by the
  emitter golden-file test and CI e2e)
- `references/fixtures/sample-presales-rollout/` — end-to-end pre-sales
  fixture (3-phase rollout + expected golden estimate + one-pager)
- `references/cost-actuals-manifest-schema.md` — `specs/cost-actuals-manifest.json`
  (`threadlight-cost-actuals/v1`) schema
- `references/cost-reconciliation-manifest-schema.md` — `specs/cost-reconciliation-manifest.json`
  (`threadlight-cost-reconciliation/v1`) schema
- `references/live-actuals-probe.md` — the read-only live-shape probe
  runbook (isolation contract, exact commands, required RBAC,
  `RAW_EVIDENCE_DIR` handling, sanitization checklist, findings); the
  procedure behind `references/fixtures/sample-cost-actuals/live-shape.json`
- `references/fixtures/sample-cost-actuals/` — Cost Management / Log
  Analytics parser fixtures, including `live-shape.json` (a sanitized
  `threadlight-cost-actuals/v1` manifest whose shape — not its identifiers
  or dollar amounts, all synthetic — was pinned from a real read-only probe;
  see `live-actuals-probe.md`)

## See also — official Azure Skills

Threadlight exists to make Microsoft's own platform **trivial to adopt** — never
to replace it. For first-party depth behind this cost projection, reach for the
official **[Azure Skills](https://github.com/microsoft/azure-skills)** catalog.
*Further reading, not a dependency* — Threadlight's guidance stays the source of
truth for the pilot flow:

- **[`microsoft-foundry`](https://github.com/microsoft/azure-skills/blob/v1.2.147/.github/plugins/azure-skills/skills/microsoft-foundry/SKILL.md)** — model **quota / capacity** (TPM, PTU) planning that this projection reasons about per resource.
- **[`azure-cost`](https://github.com/microsoft/azure-skills/tree/v1.2.147/.github/plugins/azure-cost/skills/cost-analysis)** (`azure-cost` plugin: cost-analysis, cost-estimation, cost-optimization) — subscription-wide **cost query, forecast, and optimization**; the platform-native companion to this skill's per-pilot projection.
- **[`cost-optimization`](https://github.com/microsoft/azure-skills/blob/v1.2.147/.github/plugins/azure-cost/skills/cost-optimization/SKILL.md)** — **idle or orphaned resources, Reservation and Savings Plan coverage** once the pilot runs; it does not model PAYG-to-PTU break-even.
