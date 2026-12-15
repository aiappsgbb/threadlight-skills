---
name: threadlight-production-ready
description: >-
  Use when a pilot needs production-readiness review, CISO or customer
  architecture handoff, current runtime-binding evidence, missing live proof,
  remediation ownership or an explicit CI readiness gate, or a post-pilot
  value page for the process owner and sponsor (pilot_value.py). Not for
  deployment, runtime implementation, model evaluation or hub provisioning.
metadata:
  version: "0.20.0"
---

# Threadlight Production Ready — paving the path to production

<!-- threadlight:foundry-full-package -->
> **Full Foundry package (mandatory gate, never advisory).** A run is COMPLETE
> only when all three parts are evidenced: (1) a real Foundry hosted or prompt agent (or an opted-in voice agent),
> with no fake, stub or fallback agent; (2) Application Insights with a trace visible in
> Foundry tracing; (3) a Foundry eval run with built-in evaluators plus at least one
> custom rubric derived from the SPEC acceptance criteria, with anchors and a passing
> threshold, executed against the deployed agent. Continuous evaluation is optional (Foundry evaluation rules; see threadlight-evals). Record the evidence in
> `specs/foundry-package-manifest.json` and check it with
> `python <threadlight-skills>/skills/_shared/foundry_package.py --workspace <pilot-root>`. Otherwise report
> **INCOMPLETE** and list the missing evidence, never "done" or "ready". Mock MCP
> servers with synthetic data are fine, because they are tools the real agent calls. See
> [`_shared/foundry-only-agents.md`](../_shared/foundry-only-agents.md#full-foundry-package-mandatory-delivery-gate).

## Enterprise handoff: three areas

The report opens with a presentation-only view of existing findings:

| Area | Enterprise baseline to assess | Optional / conditional modules |
|---|---|---|
| DevOps | Private network boundary, dedicated workload identity, least privilege, protected secrets, reproducible release and rollback | Citadel when selected, landing-zone integration, private-runner provisioning, multi-region |
| Runtime governance | Explicit tools, input validation, ordinary backend authorization and code execution disabled by default in the proposed configuration | SAFE/ACS/Agent Hooks for selected tools, authenticated HITL/resume, OBO where required, grounding/quality/authority assurance |
| Operations | Owner/escalation, health/telemetry, delivered alerts, runbook/recovery, cost/budget ownership, restore where state requires it | Azure SRE Agent, continuous eval, recurring red-team, advanced load tests, PTU optimization, dashboards and upgrade automation |

These are requirements to assess, not controls installed by rendering a report.
Explicit opt-in selects advanced modules; a domain, template or finding is not
consent. A module required by the selected business process remains mandatory.
Rapid prototyping stays unchanged. No new score, gate, manifest or prototype stage
is introduced, and existing selected-binding gates are not relaxed.

The view groups the current manifest's emitted findings exactly once, preserving
their statuses and experimental selection. Missing/N/A findings and a lack of
open findings never establish baseline acceptance. Detailed pillar, evidence,
waiver and KPI sections remain available; legacy scores are advisory, not proof
that the enterprise baseline is complete. Implementation and deployment still
require an approved specification and explicit action.

## Optional AgentOps operations evidence

`AOPS-001` is an additive, tier-0 `sre-handover` aggregate. Per-agent
`agentops.yaml` is the only opt-in: without it the finding is not-applicable
and non-scoring; opt-in without valid evidence is not-verified. Consume only
`specs/agentops-manifest.json` through the independent strict shared contract
validator (freshness, binding, artifact hashes, all roots, statuses and counts),
never native JSON or the producer implementation. Aggregate the worst
operational status across opted-in agents.

Canonical eval, red-team and binding-scoped governance checks retain ownership.
Exclude a domain blocker from AOPS only when its exact source is represented
by current validated canonical evidence; a claimed mapping alone is not proof.
Unknown operational blockers and worse conflicts remain. Remediate adoption
through the pinned merged `foundry-agentops` sibling, then run
`threadlight-agentops`; this is not certification or a tagged-release claim.
No paid probes, deployment, new secrets, RBAC expansion or Citadel writes occur
as a side effect of assessment.

## Current runtime-binding contract

Consume `specs/governance-manifest.json` (`threadlight-governance-manifest/v1`)
through the shared strict validator and `governance_readiness.assess`, also used
by evidence_gate and Auto. This is **not whole-agent** governance. SAFE is the
method; ACS/Rego is the PDP; Agent Hooks is the host/interceptor contract; the
native host/gateway is the PEP; AGT is the toolkit; ASSERT is assurance.

Selected bindings need current live evidence for their exact tool, point and
path. Preserve unbound reads without ACS. Consequential unbound actions require
explicit current acceptance bound to tool, risk, source commit, environment and
owner; a boolean does not suffice. Invalid selected configuration is not off.
Legacy v2 green is provenance only, never a readiness fallback.

The current collector certifies only `governance_probe_noop` allow/deny and
supported signed-policy/audit requirements. Business bindings, other lifecycle
points and unproved approval requirements stay unverified. Do not force
`gaps: []`, a whole-agent `governed` verdict or SAFE-complete from local tests.
The canonical returns business write has local native proof but no live proof.

Full signed envelope/key, bundle, configuration and observed target must still
match the verified record. Re-signing, expiry or any selected config change
invalidates that evidence. A new deploy attempt needs fresh after-deployment
collection, not file mtime. The ordinary scorecard remains advisory; explicit
`readiness-proof` CI is strict and fails on missing evidence. Route runtime
implementation to `threadlight-govern`/`threadlight-governed-actions` real
generators rather than just recommending another assessment.

> **v0.12.0 — advisory assessment + explicit remediation workflow.** The
> current contract is simple: the assessment phase is always read-only. It
> inventories evidence, scores 13 pillars, and writes the scorecard/report
> without patching the repo, querying cost actuals on its own, or deploying
> anything. Repo remediation, CI scaffold generation, and any downstream
> deployment require an explicit operator action (`--onboard`,
> `--scaffold-cicd`, or a follow-on remediation/deploy skill); none of those
> happen as a side effect of a plain assessment run.

The single skill in the chain that asks "**is this pilot ready for the
customer architecture review, or is it about to land in the lab graveyard?**"
and answers with a structured, evidence-backed artefact instead of tribal
knowledge.

> **Why this skill exists.** The `threadlight-*` chain ships a working
> agent in one session (design → local-test → deploy → safe-check).
> `safe-check` proves the pilot is **structurally complete and behaves**:
> every selector landed, every channel reaches, every cron ran, no
> placeholder image. But "green safe-check" ≠ "production-ready". The
> next conversation — CISO, SRE, FinOps, network architect, data
> protection — needs an artefact that says: **what posture is this in,
> what's missing, what would the uplift cost, who owns each gap, can we
> go live with waivers?** Without that artefact every pilot grows a
> tribal-knowledge answer that takes weeks to assemble, the customer
> defers the production phase, and the pilot quietly becomes a "lab
> graveyard" demo.
>
> This skill produces the artefact in one command.

## What this skill does NOT replace

| Concern | Use instead |
|---|---|
| Authoring SPEC / `deployment_manifest{}` | `threadlight-design` |
| Running `azd up` | `threadlight-deploy` |
| Structural / behavioural deploy gate | `threadlight-safe-check --phase post-deploy` |
| Invocation testing of the agent | `microsoft-foundry` |
| Wiring App Insights / OTel | `threadlight-deploy/references/observability` |
| Provisioning Citadel hub | `threadlight-citadel-hub` |
| Onboarding spoke to Citadel | `threadlight-citadel-spoke` |
| Provisioning Azure SRE Agent | `azure-sre-agent` |
| Authoring / linting the AGT policy | `threadlight-govern/references/agt-inprocess` |
| Generating Bicep / Terraform | `threadlight-deploy/references/azd-modules`, `azureterraform`, `bicepschema` |
| Deploying to a VNet-injected Foundry | `microsoft-foundry` |

**This skill separates assessment from follow-on actions.** The scorecard is
always advisory and read-only. The remediation workflow is explicit, reviewable,
and opt-in.

## What this skill does in v0.12.0

```mermaid
flowchart LR
    A[Phase 1: Assess<br/>production_ready.py] -->|apply-plan.json| B[Phase 2: Refine+Deploy<br/>agent + Edit/Write + sibling skills]
    B -->|repo commits<br/>+ pipeline deferrals| C[Phase 3: CI/CD Handoff<br/>azd-deploy-prod.yml<br/>+ UAMI readme]
    C -.->|post-deploy| A
```

The skill exposes an **explicit production-onboarding workflow**:

1. **Assess (always safe, always read-only).** A Python script
   (`scripts/production_ready.py`) inventories your target Azure
   subscription/resource group, scores it against 201 findings spanning 13
   production-readiness pillars, and emits the scorecard/report plus an
   `apply-plan.json` that names every must-fix gap and the remediation recipe
   that closes it.

2. **Refine + remediate (explicit action).** Only when you invoke an explicit
   follow-up (`--onboard`, or ask the agent to execute the apply-plan) does the
   Copilot agent read `apply-plan.json`, open the named recipes, and prepare
   repo edits / sibling-skill follow-ups. Items marked `kind: manual` are
   surfaced to you for acknowledgement before any change. Items marked
   `kind: deferred-to-pipeline` are recorded for the CI/CD handoff.

   **Stale-plan detection (the agent MUST do this before applying anything).**
   Each `apply-plan.json` carries a `manifest_sha256` field — the SHA256 of
   the canonical JSON of the `production-readiness-manifest.json` it was
   built from. Before executing the first item, the agent recomputes
   `sha256(canonical_json(<current production-readiness-manifest.json>))`
   and compares. If the two hashes differ, the manifest has been
   re-generated since the plan was emitted (e.g. the operator re-ran
   `--onboard` in another shell, or hand-edited the manifest) and the plan
   is stale: **the agent refuses to apply and tells the operator to re-run
   the Assess phase to get a fresh apply-plan.** Skipping this check risks
   applying remediations for findings that no longer exist or missing
   findings that now do — silent drift between the plan and reality is the
   single failure mode this gate exists to prevent.

3. **CI/CD handoff (explicit action).** `--scaffold-cicd` delegates to the
   authoritative **`threadlight-cicd` verified-release generator** for GitHub
   Actions or Azure DevOps. Pipeline-deferred findings alone only emit a hint;
   they do not create a pipeline. Both entrypoints emit the same executable
   tooling, non-executable policy example, separate validation/production setup
   runbooks and central-platform boundary. The legacy
   `docs/threadlight-cicd/central-team-uami-readme.md` path is a handoff pointer,
   not an alternate deployment implementation.

   Follow the [release contract](../threadlight-cicd/references/release-contract.md):
   configure reviewed application adapters, isolated targets/identities and
   protected CI environments before enabling execution. Validation runs the
   actual required producers; promotion verifies the receipt and reuses the
   immutable image. Generating YAML grants no deployment or native-operation
   authority, and the scorecard does not certify a release.

4. **Deployment (explicit action outside this assessment).** Production Ready
   never runs `azd up` for you. Deployment happens later through the generated
   pipeline or a downstream deployment skill/session.

**The Python script is assessor-only for remediation findings.** It never
mutates your repo or subscription for findings — fixes are dispatched to the
agent as apply-plan tasks. The explicit `--scaffold-cicd` exception writes the
selected pipeline, portable release tooling
(`.threadlight/skills/threadlight-cicd/scripts/release_runner.py`), policy example
(`specs/release-policy.example.json`), private-output Git exclusions and runbooks
(`docs/threadlight-cicd/release-contract.md`) into the customer repo. It does not enable the
workflow, generate passing evidence, execute adapters or apply remediation.

## Assessment-to-plan handoff

Current `must-fix`, `should-fix`, and `not-verified` findings are preserved
in the apply-plan from native pillar output or a flat findings list.
Legacy `fail` and `warn` remain supported. `pass`, `not-applicable`, and
`waived` findings are not proposed for remediation.

The plan retains source order and the full source-manifest hash.
Restricted environments retain the existing manual-handoff behavior.
A plan is a proposal, not approval to edit, provision or deploy.
This status compatibility fix does not change the onboarding CLI's input
contract, readiness scoring, governance selection, or prototype workflow.

## How to invoke

First set and verify `CATALOG` and `PROJECT` using the [CLI setup](#cli).
Run these examples from the pilot working directory: onboarding/scaffolding
resolve relative framing, apply-plan and scaffold paths from that directory.
Live reads still require approved identity and target scope.

```bash
: "${CATALOG:?Set and verify CATALOG using CLI setup}"
: "${PROJECT:?Set PROJECT to the existing pilot root}"
cd "$PROJECT" || exit 1
```

### Quick assess (no changes)
```
python3 "$CATALOG/skills/threadlight-production-ready/scripts/production_ready.py" --root "$PROJECT" \
  --target-sub <SUB> --target-rg <RG>
```

### Full onboarding (interactive framing wizard)
```
python3 "$CATALOG/skills/threadlight-production-ready/scripts/production_ready.py" --root "$PROJECT" --onboard
```

### Headless / CI-friendly
```
python3 "$CATALOG/skills/threadlight-production-ready/scripts/production_ready.py" --root "$PROJECT" --onboard \
  --framing-file framing.json \
  --apply-plan-out apply-plan.json \
  --no-rights-probe
```

### Phase 3 scaffold only
```
python3 "$CATALOG/skills/threadlight-production-ready/scripts/production_ready.py" --root "$PROJECT" \
  --framing-file framing.json \
  --scaffold-cicd \
  --repo-full-name owner/repo
```

## Framing wizard questions

`--onboard` asks these 8 questions; `--framing-file` uses the same IDs.
The IDs and prompts are sourced from `FRAMING_QUESTIONS` in
`scripts/production_ready.py`.

| # | ID | Description |
|---|---|---|
| 1 | `target_subscription_id` | Azure subscription ID for the production target. |
| 2 | `target_resource_group` | Resource group name for the production target. |
| 3 | `target_posture` | Posture profile: `citadel-spoke`, `standard-ai-gateway`, `agt`, or `hybrid`. |
| 4 | `provisioning_rights` | Whether the operator has Contributor-or-higher rights on the target resource group. |
| 5 | `central_platform_team` | Whether a central platform/Citadel team owns shared gateways, Key Vault, or networking. |
| 6 | `restricted_environment` | Whether direct writes are restricted and all changes must go through CI/CD. |
| 7 | `cicd_target` | CI/CD target; `github-actions` is the only supported value. |
| 8 | `azure_tenant_id` | Azure tenant ID (UUID) where the production subscription lives. |

## Remediation recipes

Every must-fix finding has a recipe at `references/remediation-recipes/{FINDING_ID}.md`.
Recipes declare `kind: repo-edit | sibling-skill | manual | deferred-to-pipeline`
in their YAML front-matter; the apply-plan inherits this `kind` field so the
agent knows whether to edit a file, invoke a sibling skill, or surface a
prompt to the operator. See `references/remediation-recipes/_template.md`
for the schema, and `references/sibling-skills-map.md` for the awesome-gbb
skills threadlight delegates to.

## When to invoke

| You are at… | Run | Get |
|---|---|---|
| `safe-check --phase post-deploy` returned green and the customer wants to talk about production | Pinned complete-catalog CLI below, live reads only after approval | Markdown report + JSON manifest |
| Customer architecture review in 3 days | Add `--target citadel-spoke` (or other posture) to that CLI | Same as above, scored against the declared target |
| Pilot has been parked for weeks; someone asks "could we ship this?" | Use `--static --no-rights-probe`; retain valid fresh safe-check prerequisites | Static scorecard from repo + safe-check manifests |
| You inherited a pilot whose SPEC has no § 12 | Skill still runs — posture falls back to `standard-ai-gateway`, an `RDY-002` warning surfaces "SPEC § 12 missing — add it from `references/spec-section-12-template.md`" | Author § 12, re-run for full scorecard |
| Historical AGT v4 compatibility inspection | Add `--pillar agent-governance --agt-profile v4_preview` | Legacy diagnostics only; never substitutes for current v1 runtime-binding readiness |
| Customer accepted some `must-fix` findings as risk | Author `tests/production-readiness-waivers.json`, re-run | Report shows `score_with_waivers` and `would_fail_hard_gate` flags |

> **Rule of thumb.** This skill runs at most twice per pilot
> lifecycle: once when the pilot is heading into the customer
> architecture review (the artefact that lives in the deck), and once
> immediately before the go-live decision (the artefact that goes to
> CISO / the change advisory board). Running it every commit is noise.

## The 13 pillars

Each pillar gets its own reference doc under `references/pillars/`; the
skill ships with prose-heavy guidance per pillar so the LLM can reason
about findings, not just emit them.

| # | Pillar | What "good" looks like | Primary remediation skill |
|---|---|---|---|
| 1 | [`network-posture`](references/pillars/01-network-posture.md) | Resolved posture target met (Citadel spoke / AGT / VNet / standard); data-residency considered (model region, APIM region, backup region, cross-border support) — declarative SPEC check, not sub-scored | `threadlight-citadel-spoke`, `microsoft-foundry` |
| 2 | [`agent-governance`](references/pillars/02-agent-governance.md) | Current selected-binding v1 evidence and exact signed policy/config/deployment; module imports and legacy policy/verifier artifacts alone are not enforcement | `threadlight-govern`, `threadlight-governed-actions` |
| 3 | [`identity-access`](references/pillars/03-identity-access.md) | Workloads use managed identity; **no client secrets**; RBAC least-privilege; KV access via RBAC not access policies | `threadlight-deploy/references/hosted-agent/maf`, `threadlight-tenant-isolation`, `threadlight-deploy/references/azd-modules` |
| 4 | [`secrets`](references/pillars/04-secrets.md) | Key Vault with **soft-delete + purge protection**; no hardcoded secrets in repo; rotation policy declared; control-plane vs data-plane access scoped | `threadlight-deploy/references/azd-modules`, `threadlight-deploy/references/hosted-agent/maf` |
| 5 | [`observability`](references/pillars/05-observability.md) | App Insights connected at **account-level** (Foundry); OTel emit verified (recent traces); alert rules wired; workbook + retention declared | `threadlight-deploy/references/observability` |
| 6 | [`continuous-evals`](references/pillars/06-continuous-evals.md) | SPEC § 9 scenarios scheduled (Plan A or Plan B); threshold alerts wired; last run within freshness window; eval datasets stored | `microsoft-foundry` |
| 7 | [`responsible-ai`](references/pillars/07-responsible-ai.md) | Content filters, jailbreak shields, grounded-language eval; AGT RAI policy; PII redaction declared; allow/deny tested | `threadlight-govern/references/agt-inprocess`, `microsoft-foundry` |
| 8 | [`hitl-audit`](references/pillars/08-hitl-audit.md) | If SPEC § 8 declares gates: wired, persistent audit trail, escalation channel reachable, idempotent | `threadlight-hitl-patterns` |
| 9 | [`supply-chain`](references/pillars/09-supply-chain.md) | Container images pinned **by digest**; Bicep modules pinned; dependency scanning enabled; SBOM emitted; **skills/tools published as pinned, versioned Foundry artifacts** (no force-publish, no floating default) | `threadlight-deploy/references/azd-modules`, `microsoft-foundry` |
| 10 | [`cost`](references/pillars/10-cost.md) | Pricing plan declared (PAYG vs PTU); budget + anomaly alerts wired; cost-projection artefact fresh (`COST-005`); unaddressed recommendations reviewed (`COST-006`); idle-resource sweep done | `paygo-ptu-cost-analyzer`, `threadlight-consumption-iq` |
| 11 | [`reliability`](references/pillars/11-reliability.md) | Multi-region plan vs RTO/RPO from § 12; backup/restore configured AND restore-drill artefact present and ≤90 days old (REL-007); runbook exists; chaos test referenced; long-running resilience posture (REL-009..014) | `microsoft-foundry`, `threadlight-deploy` (long-running mode) |
| 12 | [`sre-handover`](references/pillars/12-sre-handover.md) | **Evidence-based:** incident owner + escalation path; runbook links; alert destinations; SRE Agent resource/recipe if selected; handoff acceptance signed | `azure-sre-agent` (with `threadlight-pilot-handover` recipe) |
| 13 | [`model-lifecycle`](references/pillars/13-model-lifecycle.md) | Model deployment **names + versions pinned** (no `latest`); fallback model declared; retirement-notice owner; A/B or rollback strategy; region/capacity documented | `paygo-ptu-cost-analyzer`, `threadlight-deploy/references/hosted-agent/maf` |

**Long-running resilience posture (REL-009..REL-014).** Applies when SPEC or
code declares long-running turns. REL-009..REL-013 are offline inventory of the
repository: stored background responses (REL-009), `resilient_background=True` or
the honest label "background only, not crash-resilient" (REL-010), checkpoints
plus a recovery branch (REL-011), fenced effects, since recovery is at-least-once
handler entry (REL-012), and a reconciler with a per-job deadline (REL-013). Offline inventory is not live proof. Only executed hosted
crash-test evidence for the current image satisfies REL-014; the local crash
harness is labelled local and stays `not-verified`. See
[`11-reliability.md`](references/pillars/11-reliability.md) and
[Learn: recover long-running work](https://learn.microsoft.com/azure/foundry/agents/how-to/recover-long-running-work).

**Per-finding status taxonomy:**

| Status | Meaning | Scoring contribution |
|---|---|---|
| `pass` | Checked requirement met | 4/4 |
| `should-fix` | Nonblocking gap | 1/4 partial credit |
| `must-fix` | Blocking finding | 0/4 |
| `not-applicable` | Requirement does not apply | excluded from numerator and denominator |
| `not-verified` | Verification debt | 0/4; remains in denominator |
| `waived` | Accepted risk with valid compensating control | 3/4 with waivers; raw findings unchanged |

Experimental findings are excluded from scoring unless `--include-experimental`
is selected; this does not filter the raw hard-gate boolean. See the
[normative scoring and gate explanation](../../docs/production-readiness.md#5-status-taxonomy).

### Cost evidence — forecast always, reconciled actuals opt-in

The cost pillar reads **two independent evidence classes**, and only one of them
is ever expected to be there.

**Forecast evidence is always preserved.** `COST-005` (projection artefact
present + fresh), `COST-006` (unaddressed recommendations) and `COST-007`
(meter coverage) keep reading `docs/cost-projection.md` +
`specs/cost-manifest.json` exactly as before. `COST-008` (token budget) is
advisory: always reported, never scored and not counted in verification
coverage; it says whether SPEC § 12 declares a `token_budget` with a
measurement file, never a saving. Nothing about reconciliation
changes, gates, or reinterprets them: a pilot that never collects a single
actual still scores the full forecast surface, and the projected monthly total
still lands in the report.

**Reconciled actuals are opt-in evidence.** `COST-102` (observed cost variance)
and `COST-103` (PAYG/PTU recommendation at observed token volume) are pure
*consumers* of `specs/cost-reconciliation-manifest.json`, published out-of-band
by `threadlight-consumption-iq` (`actuals` → `reconcile`). This skill issues no
Cost Management query of its own for them, and `threadlight-auto` never collects
actuals by default — a freshly deployed pilot cannot have a settled Cost
Management window, so the bundle is simply absent until an operator asks for it
on a mature pilot. Absent evidence is reported as `not-verified`, which is
excluded from the raw score; it is never a `must-fix` and never a penalty for
running a young pilot. `COST-101` is unaffected and remains the **live budget**
check (a budget on the subscription or RG), and `KPI-003` reports the **actual
cost per successful interaction** re-derived from the digest-pinned
`specs/cost-actuals-manifest.json` rather than a self-reported figure.

**The bar for trusting that bundle is deliberately strict.** Exact schemas, the
canonical-JSON **SHA-256** of the actuals + forecast manifests matching
`actuals_ref` / `forecast_ref`, the raw SPEC bytes matching
`policy_ref.spec_sha256`, a **fresh** observed window against the declared
`max_window_end_age_days`, `status` **and** `maturity.status` both `pass`, and
each relayed verdict agreeing with its own numbers. Anything short of that is
withheld as `not-verified` — this skill relays verdicts, it never authors,
upgrades, or repairs one. See
[`references/pillars/10-cost.md`](references/pillars/10-cost.md).

**A `not-verified` verdict still ships evidence.** `consumption_iq.py reconcile`
(and `run --all --with-actuals`) returns **exit 5** *after* every artefact is
written, so the manifests and report an operator needs to close the gap are on
disk even when the verdict is `not-verified`. Exit 5 is advisory: it does not
stop `threadlight-auto`, and it does not fail this scorecard.

**Legacy pilots keep passing.** SPEC **section 14** (`value_model`) is what
anchors the reconciliation tolerances, and its enforcement is itself opt-in:
`scripts/ci/check_pilot_contract.py` only requires the section when a caller
passes `--require-value-model`. A legacy pilot with no section 14 keeps passing
by default until it migrates.

### MCP supply-chain gate (SUP-010..013)

When a repo declares MCP servers (a `.mcp.json`, an `mcpServers`/`servers` map in
any JSON config, or a remote MCP URL in source), the supply-chain pillar also
scores the MCP surface: servers must be **pinned** to an exact version or image
digest (SUP-010), resolve from a **known registry/source** (SUP-011), be tracked
in a committed **`mcp-lock.json`** so server/tool drift is reviewable (SUP-012),
and never commit **inline credentials** (SUP-013). The assessor writes an
`mcp-sbom.json` sidecar next to the manifest. Generate/refresh the lock with:

`python3 scripts/mcp_sbom.py --root . --update-lock`

Remediation points at `microsoft-foundry` (secret injection), Key Vault, and ACR —
this hardens how you consume MCP on the platform; it does not replace it.

### Agent-identity binding — NHI governance (IAM-006..009)

An agent is a **non-human identity (NHI)**. Beyond catching secrets in source
(IAM-001..003), the identity-access pillar governs the identity the agent *is*. A
sibling producer, `scripts/agent_identity.py`, inventories every declared identity
(UAMI / federated / app-secret) from compiled ARM, Bicep, and source signals and
writes an **`agent-identity.json`** sidecar next to the report. Four static checks
score it: the binding is **passwordless** — managed identity or federated, not a
client secret (IAM-006, must-fix); it names a **responsible owner** (IAM-007,
should-fix); it is scoped **least-privilege** — no Owner/Contributor/UAA or
wildcard `*.ReadWrite.All` Graph (IAM-008, must-fix); and it declares a
**lifecycle** — a `reviewBy`/`expiresOn` signal, with federated identities passing
automatically (IAM-009, should-fix). Vendored catalog copies (`.tlcat/`,
`skills/threadlight-*`, `skills/_shared`) are not scanned. A privileged role
assignment whose `description` starts with `threadlight-declared-exception:`
followed by the reason is a **declared exception**: IAM-008 (and IAM-102 live)
report it with its reason as should-fix, not must-fix. A tenth check, IAM-010
(must-fix), flags an MCP server protected by network isolation only (SPEC § 11f
`deployment_posture.overrides.mcp_auth: network-only`, or an internal MCP
container app with no auth): fine for a pilot, a blocker for production.
Inspect or refresh the inventory with:

`python3 scripts/agent_identity.py --root . --out agent-identity.json`

Optionally declare `agent-identity.governance.json` at the repo root to supply
owner / review metadata per subject id. Remediation points at `entra-agent-id`,
`threadlight-govern/references/agt-inprocess`, the `microsoft-foundry` `rbac` workflow, and Entra access reviews / PIM — it amplifies the
platform's identity primitives; it does not replace them.

### EU AI Act evidence pack (Art 9 / 11 / 12 / 14 / 15 / 26 / 27)

Regulation (EU) 2026/1744 moved the EU AI Act high-risk requirements to 2 December 2027 (Annex III)
and 2 August 2028 (Annex I); Article 50 transparency applies from 2 August 2026. A terminal aggregator,
`scripts/ai_act_evidence.py`, maps the artifacts this skill and its siblings
**already produce** onto seven articles and emits a **tenant-local, offline**
evidence pack — it never calls Azure and never fabricates coverage. It reads the
production-readiness scorecard manifest, `mcp-sbom.json` (Art 11 / 15),
`agent-identity.json` (Art 12 / 26), the govern manifest (Art 9), and the evals /
red-team manifests (Art 15). Each article is graded `covered` / `partial` /
`gap` / `scaffold` with a per-source SHA-256 and a remediation pointer at a
platform skill; a missing or malformed source degrades to `gap` / `partial` — the
pack shows honest coverage, never a green wash. Emit it with:

`python3 scripts/ai_act_evidence.py --root . --out docs/compliance`

Three files land in `docs/compliance/`: `ai-act-evidence.json` (the machine map),
`annex-iv-technical-file.md` (Art 11 technical documentation), and
`fria-scaffold.md` (an Art 27 fundamental-rights template a human completes). Add
`--check` to exit 3 when a load-bearing article (Art 11 / 12 / 15) is a gap. It
amplifies Foundry's own governance outputs into regulator-facing evidence; it is
an engineering aid, not legal advice. See `references/eu-ai-act-mapping.md`.

#### Customer handoff bundle

`scripts/compliance_handoff.py --root . --out docs/compliance` reuses that article
map, the post-deploy safe-check, the Foundry eval run and showcase results read by
`pilot_value.py`, and the governance validation, and writes
`customer-handoff.md` / `customer-handoff.json` next to the pack. It lists:

- **classification questions** (AI system, provider or deployer, Article 5 screen,
  Annex I / Annex III, Article 6(3) assessment, profiling, interaction with people,
  Article 27 scope). They stay `Open` until the customer's reviewer records answers in
  `specs/ai-act-classification.json` (`reviewed_by`, `reviewed_at`, `answers`);
  Threadlight never infers them;
- **obligations** (Articles 4, 9, 11, 12, 13, 14, 15, 26, 26(6) log retention, 27,
  50(1), and 50(2) when the SPEC selects a voice front-end) with the evidence found,
  its path and normalized-text SHA-256, and an open item when evidence is missing.
  States are `evidence-present`, `partial`, `recorded-by-reviewer` and `open`;
- the **Microsoft vs customer split** for a PaaS agent from Microsoft's
  [AI agent shared responsibility model](https://learn.microsoft.com/azure/security/fundamentals/shared-responsibility-ai-agent).

It cites the regulation on EUR-Lex (2024/1689 and the 2026/1744 amendment) and
states that it does not state or certify compliance. Log retention under the
deployer's control and Article 50(1) disclosure are never inferred offline.

## CLI

Run the CLI from a **complete pinned catalog**, with `--root` selecting the
pilot. Do not copy the file alone: it resolves `skills/_shared` and sibling
helpers/references relative to its source path. Missing shared governance
validation can degrade to `not-verified`; a copied script is not an equivalent
installation. There is no supported production-ready package-wrapper recipe here.

Use an existing isolated Python 3.12+ environment. Core scorecard code uses the
standard library; selected signed-governance validation additionally requires
the [control-plane package and its pinned dependencies](../threadlight-govern/references/control-plane/pyproject.toml).
The protected configuration-validation environment also uses `pyyaml` and
`jsonschema[format]==4.26.0`. Native/collector requirements are in the
[collector installation contract](../threadlight-safe-check/references/governance-probe.md#install).
No dependencies are installed by assessment.

Even `--static` needs the current deployment manifest and a completed, valid,
fresh, matching postdeploy manifest with empty gaps. When Bicep entrypoints are
present it also needs Azure CLI + Bicep and locally available modules; compilation
is not skipped. Pre-cache modules for offline work rather than assuming
`--static` forbids module-restoration network access.

```bash
CATALOG=/absolute/path/to/reviewed/threadlight-skills
CATALOG_REVISION=8153bc2e0a677d99b8414053d7a00cfdab495444
PROJECT=/absolute/path/to/pilot
test "$(git -C "$CATALOG" rev-parse HEAD)" = "$CATALOG_REVISION" || exit 1
git -C "$CATALOG" diff --exit-code HEAD -- skills scripts || exit 1
python3 "$CATALOG/skills/threadlight-production-ready/scripts/production_ready.py" --root "$PROJECT" \
  --static --no-rights-probe \
  --out tests/production-readiness-manifest.json \
  --report docs/production-readiness-report.md

# Explicit findings gate; reports are still emitted before a gate failure.
python3 "$CATALOG/skills/threadlight-production-ready/scripts/production_ready.py" --root "$PROJECT" \
  --static --no-rights-probe --gate-preview
```

See the [CLI cheatsheet](../../docs/production-readiness.md#9-cli-cheatsheet)
for live-read approval, target/pillar/profile options and output paths.
`--accept-stale-safe-check` only tolerates age with a warning, not scope/hash
drift, invalid timestamps or gaps. Recollect rather than using it as live proof.
The default trend CSV is another written output under the pilot's `tests/`.

Exit codes:

| Code | Meaning |
|---|---|
| `0` | Assessment and report completed; advisory findings may remain. |
| `2` | Invalid arguments or prerequisites (including safe-check freshness/scope/hash, missing required Bicep tooling/build, unknown pillar); also explicit `--gate-preview` failure after report output. Missing SPEC § 12 emits an `RDY-002` warning instead. |
| `3` | Caught output I/O failure; invalid/missing input manifests are prerequisite exit `2`. |

> Missing Azure auth or insufficient permissions for specific live
> probes generally yields `not-verified`. `--gate-preview` exits `2` when
> `would_fail_hard_gate` is true: **any raw `must-fix`**, including waived or
> experimental findings. It is not filtered by the displayed with-waivers score.
> See the [normative scoring table](../../docs/production-readiness.md#5-status-taxonomy)
> for partial credit, verification debt and experimental exclusions.

## Files in this skill

```
threadlight-production-ready/
├── SKILL.md                              (this file)
├── scripts/
│   ├── production_ready.py               (catalog CLI; shared validators + sibling helpers)
│   ├── pilot_value.py                    (post-pilot value page; reads evidence only)
│   └── collect_gateway_trace.py          (post-deploy NET-502 proof: agent → gateway → model under one operation id; read-only KQL; `--from-azd --latest` in a pilot, `--list-roles` to find the agent role)
└── references/
    ├── spec-section-12-template.md       (how to author SPEC § 12)
    ├── report-template.md                (markdown report skeleton)
    ├── waivers-schema.json               (waiver file shape — JSON Schema)
    ├── ci-github-actions.yml             (sample CI workflow — PR comments + artifacts)
    ├── handoff-checklist.md              (customer pre-go-live checklist)
    ├── live-probe-permissions.md         (per-check minimum Azure RBAC, tiered)
    ├── pillars/                          (one md per pillar — 13)
    │   ├── 01-network-posture.md
    │   ├── 02-agent-governance.md
    │   ├── 03-identity-access.md
    │   ├── 04-secrets.md
    │   ├── 05-observability.md
    │   ├── 06-continuous-evals.md
    │   ├── 07-responsible-ai.md
    │   ├── 08-hitl-audit.md
    │   ├── 09-supply-chain.md
    │   ├── 10-cost.md
    │   ├── 11-reliability.md
    │   ├── 12-sre-handover.md
    │   └── 13-model-lifecycle.md
    └── fixtures/
        └── sample-pilot/                 (mocked SPEC + manifest + az responses)
```

The CLI depends on the complete catalog's shared validators and sibling
helpers. Follow [CLI prerequisites](#cli), including the control-plane package
for selected signed-governance validation; stdlib plus Azure CLI alone is not
the full dependency contract. Assessment does not install missing tooling.

## Inputs

| Source | Used for | Required? |
|---|---|---|
| `specs/SPEC.md` § 12 | Target posture, must-have pillars, residency, RTO/RPO, SLA, incident owner | **Assessment modes:** no — absent § 12 yields an `RDY-002` warning and the assessment keeps going via framing/evidence fallback. **Target-specific follow-up modes:** yes, unless equivalent framing/flags supply the declared production target. |
| `specs/manifest.json` `deployment_manifest{}` | Selector-to-resource map; consumed by pillar 1 (network), 5 (observability) | Yes — for Kratos, explicitly authored/reviewed by the coding agent from the export; not automatic CLI inference |
| `tests/postdeploy-manifest.json` | Latest `safe-check --phase post-deploy` output; **pre-flight checks freshness, RG/sub match, hash** | Yes |
| `infra/**/*.bicep`, `azure.yaml`, `src/**/Dockerfile` | Static analysis (pillars 4, 9, 10, 11, 13) | Yes |
| `tests/production-readiness-waivers.json` | Customer-accepted findings | Optional |
| `tests/governed-actions-manifest.json` | `threadlight-governed-actions` conformance record; **semantically consumed** and rolled up into the three aggregates `AGT-007` / `HITL-008` / `SUP-014` | Optional — absent means those three read `not-verified` |
| `azd env get-values` | Current deployment binding (subscription, resource group, region) | Yes for live mode |
| Live Azure via `az` | Live probes (tiered per pillar — see [`references/live-probe-permissions.md`](references/live-probe-permissions.md)) | Optional (default on); missing perms → `not-verified` |

### SPEC § 12 behavior by mode

- **Assessment (`default`, `--static`, `--quick`, `--pillar`)** keeps running if
  § 12 is absent. The skill emits an `RDY-002` warning, then uses the existing
  framing/evidence fallback path (`framing-file` / CLI overrides / detected
  evidence / `standard-ai-gateway`) so the report stays advisory instead of
  failing closed.
- **Commands that require a declared production target** keep the existing input
  error until that target is supplied by § 12 or explicit framing/flags. No new
  silent defaults are introduced for remediation, CI scaffold, or downstream
  deployment actions.

### Kratos-export mode (no SPEC § 12; trimmed infra is intentional)

A **Kratos-exported project** (`src/hosted-agent/` + `use-cases/<x>/`, trimmed
`infra/`) is a valid target. Detect it as `threadlight-deploy` does (see
[`docs/KRATOS-BRIDGE.md`](../../docs/KRATOS-BRIDGE.md)) and adapt so the scorecard
stays useful instead of becoming a wall of "missing module" findings:

- **No `specs/SPEC.md` § 12 → run the framing wizard, do NOT exit 2.** When the
  export has no SPEC, gather § 12 inputs (posture target, residency, RTO/RPO,
  SLA, incident owner) via the interactive framing wizard
  (`--full-onboarding`), or accept them headless via flags. The export is a
  legitimate starting point, not a malformed project.
- **Trimmed infra is intentional — score it `not-applicable`, not `must-fix`.**
  The Kratos exporter deliberately drops **APIM / AI Gateway** and the
  **multi-tenant frontend**. For **pillar 1 (network posture)**, the absence of
  APIM is a `must-fix` **only if** the resolved posture target requires a Citadel
  spoke / AI Gateway. For a `pilot` / AGT / standard-VNet target, absent APIM is
  `not-applicable` (intentional trim) with a one-line justification — it must not
  read as a missing module. The multi-tenant FE is never scored against a bare
  export; it appears only after `threadlight-workspace-ui` is invoked.
- **Derive the deployment binding from `azd env` + the export's `infra/`** — the
  Kratos infra names Cosmos / Foundry / ACA resources differently than a
  `threadlight-design` deployment, so resolve them from compiled Bicep outputs
  and `azd env get-values`, not from a SPEC manifest.

Net effect: a freshly-exported, freshly-deployed Kratos agent produces a
scorecard whose findings are **real uplift items** (governance, observability,
evals backfill, cost) — not noise about infra that was trimmed on purpose.

### Pre-flight: safe-check manifest validation

Before running any pillar, the skill validates `tests/postdeploy-manifest.json`:

1. **Exists** — file present at `--in-postdeploy` path (default `tests/postdeploy-manifest.json`).
2. **Phase** — top-level `phase == "post-deploy"`.
3. **Freshness** — `checked_at` timestamp within the freshness window
   (default 24h; override with `--accept-stale-safe-check`).
4. **Scope match** — `subscription_id` and `resource_group` match the
   current `azd env get-values` output (override with `--accept-stale-safe-check`).
5. **Hash match** — SHA256 of `specs/manifest.json` `deployment_manifest{}`
   matches the hash safe-check signed (catches "manifest changed after
   safe-check passed").

A stale or mismatched safe-check manifest is gameable — the operator
could pass safe-check, then edit the deployment, then run
production-ready. The hash and freshness checks prevent that. Override
explicitly with `--accept-stale-safe-check` if you know what you're doing.

### Per-evidence freshness (multi-day pilots)

For multi-day pilots, every live probe records its own `captured_at`
timestamp in the `evidence_register`. The manifest also exposes a
top-level `evidence_freshness` block summarising the oldest/newest
probe and whether any evidence is stale relative to the run's
`checked_at`. The executive summary of the markdown report adds a
single "Oldest evidence" bullet only when staleness is flagged.

- The same `--freshness-hours N` flag controls **two** thresholds:
  the safe-check `checked_at` pre-flight tolerance (default 24h),
  and the evidence-staleness banner in this skill (also default 24h).
  If a pilot needs different windows for the two, run safe-check
  separately with `--accept-stale-safe-check` and pass
  `--freshness-hours` here for the evidence-staleness threshold.
- Static-mode runs (`--static`) emit `evidence_register: []` and an
  `evidence_freshness` block with all-null timestamps and
  `stale: false` (nothing to evaluate).
- The staleness flag uses a strict `>` comparison: evidence exactly
  `freshness-hours` old is *not* flagged. Raw timestamps are always
  in the JSON manifest for downstream re-evaluation with stricter or
  looser thresholds.
- Unparseable `captured_at` strings are skipped and surfaced as
  warnings. If *all* evidence rows are unparseable, a loud warning
  appears and `stale` stays `false` (we can't know).
- Clock skew (a `captured_at` after the run's `checked_at`) also
  surfaces a warning and does not flag staleness — that's a system
  clock problem, not stale evidence.

### Governed-actions evidence (`AGT-007` / `HITL-008` / `SUP-014`)

`threadlight-governed-actions` owns the detailed consequential-action
assessment — action inventory, mediation paths, enforcement probes, approval
binding, payload-free outputs, audit completeness, pin integrity, and the
GitHub Copilot change plane (18 child findings). production-ready **consumes**
that skill's `tests/governed-actions-manifest.json`; it never re-runs a single
one of those probes and never imports the assessor.

**Aggregate-only.** The 18 child findings are deliberately *not* copied into
this skill's catalog. They roll up into exactly three findings, one per
affected pillar:

| Aggregate | Pillar | Domain | Owns |
|---|---|---|---|
| `AGT-007` | agent-governance | runtime | `ACT-001/002`, `MED-001..003`, `ENF-001/002`, `PIN-001`, `OPS-001` |
| `HITL-008` | hitl-audit | approval + output | `APR-001`, `OUT-001`, `AUD-001` |
| `SUP-014` | supply-chain | change plane | `GHCP-001..006`, `OPS-001` |

`OPS-001` (operational alerting for governed actions) is the only child owned
by two aggregates — it is a `both`-plane finding, so it fans out to `AGT-007`
and `SUP-014`. Every other child maps to exactly one owner, and a child status
never leaks into an aggregate that does not own it. Each aggregate takes the
worst status among its children, in the order
`must-fix` > `not-verified` > `should-fix` > `pass` > `not-applicable`. The
report names which children are open; the *detail* stays in the governed-actions
manifest, which remains the single source of truth for it.

**Trust limits.** The manifest is untrusted input sitting in the repository, so
before any child status is believed production-ready independently re-derives
what it can from the repo in front of it (stdlib-only — the producer's own
validator is on the untrusted side of the boundary and is not imported):

- the `threadlight-governed-actions-manifest/v1` schema and its exact top-level shape;
- a **supported** assessor name and version — an unreviewed future assessor buys
  no forward trust, because a newer version may redefine what a child status means;
- a `pre-deploy` or `post-deploy` phase (design-phase evidence describes an
  intent, not a deployable system);
- a clean (`dirty: false`) source whose repository and commit match the
  repository and commit actually under assessment;
- **recomputed** policy hashes: every recorded policy file is re-hashed from
  disk and the canonical policy-set digest re-derived, then compared against
  what each relied-upon evidence entry binds itself to (an entry that asserts
  no digest is not second-guessed);
- a single target environment, consistent with the selected azd environment;
- freshness — `expires_at` must equal `oldest_source_at + valid_for_hours`
  (the producer anchors expiry to the oldest relied-upon evidence instant, not
  to its own capture instant), capture must fall inside that window, and so
  must this run;
- every cited evidence reference resolving, collected no later than capture,
  naming the same repository and commit, and carrying a phase that agrees with
  at least one of the findings citing it;
- `summary` buckets agreeing exactly (as multisets) with the findings they claim
  to summarise.

Any failure — missing, malformed, stale, dirty, or mismatched on source,
repository, commit, policy set, environment, or binding — makes every applicable
aggregate `not-verified` with the reason attached. Never a `pass`, and never a
`must-fix` manufactured from evidence we could not stand behind. In particular
`summary.verdict` is **never** trusted on its own: the aggregates are computed
from validated child statuses, so a `governed` verdict over a `must-fix` child
still reports `must-fix`.

**Conformance is not certification.** A trusted, all-`pass` manifest says the
assessor ran against this exact repository state and raised nothing in that
domain. It is a conformance record with a stated scope and expiry — it is not a
certification, an audit, or a guarantee, and the aggregates are advisory like
every other finding in this skill.

## Outputs

### `tests/production-readiness-manifest.json` (machine-readable scorecard)

```jsonc
{
  "schema_version": "1.0",
  "generated_at": "2025-06-09T22:30:00Z",
  "tool_version": "1.0.0",
  "posture": {
    "declared": "citadel-spoke",     // from SPEC § 12 target_posture
    "detected": "citadel-spoke",     // from Azure evidence (APIM hub conn, etc.)
    "resolved": "citadel-spoke",     // CLI > SPEC § 12 > § 11b > evidence > standard-ai-gateway
    "resolution_path": [
      "CLI --target not provided",
      "SPEC § 12 target_posture = citadel-spoke",
      "Evidence: APIM Foundry connection present in spoke RG"
    ]
  },
  "score": {
    "raw": {                    // raw score — waivers do NOT improve this
      "pass": 28,
      "should_fix": 6,
      "must_fix": 3,
      "not_applicable": 4,
      "not_verified": 2,
      "total_assessable": 41,
      "percent_pass": 78
    },
    "with_waivers": {           // raw + accepted waivers folded in
      "pass": 30,
      "should_fix": 5,
      "must_fix": 1,
      "not_applicable": 4,
      "not_verified": 2,
      "waived": 3,
      "percent_pass_with_waivers": 86
    }
  },
  "go_live_recommendation": "ready_with_waivers",  // ready | ready_with_waivers | ready_with_residual_risk | ready_with_unverified_risk | not_ready
  "would_fail_hard_gate": true,                    // bool — preview of v2 hard-mode behavior
  "verification_coverage": {                       // v0.3.0: of verifiable findings (pass + should-fix + must-fix + not-verified + waived; not-applicable EXCLUDED), what fraction has a non-not-verified status. Pre-v0.3.0 this incorrectly inflated coverage by counting not-applicable as "verified".
    "verified": 22,
    "total_scoreable": 41,
    "percent": 53
  },
  "verification_debt": {                           // v0.3.0 NEW: count of not-verified findings (the "couldn't check this" gap). Surfaced as first-class exec-summary metric so the gap no longer hides inside score percent.
    "total": 19,
    "by_pillar": {"network-posture": 3, "sre-handover": 4, ...}
  },
  "summary": {
    "top_findings": [
      { "pillar": "secrets", "id": "SEC-004", "status": "must-fix",
        "title": "Key Vault lacks purge protection",
        "remediation_skill": "threadlight-deploy/references/azd-modules" },
      // ... up to 5
    ]
  },
  "pillars": [
    {
      "id": "network-posture",
      "score": "pass-with-should-fix",
      "subsections": [
        { "id": "residency", "score": "pass", "findings": [/*...*/] }
      ],
      "findings": [
        { "id": "NET-001", "status": "pass",
          "title": "Resolved posture target met (citadel-spoke)",
          "evidence_ref": "EV-101" }
      ]
    }
    // ... 12 more
  ],
  "evidence_register": [
    {
      "id": "EV-101",
      "command": "az resource list -g rg-pilot --resource-type Microsoft.ApiManagement/service/apis",
      "scope": "subscription:abc.../resourceGroup:rg-pilot",
      "captured_at": "2025-06-09T22:29:55Z",
      "permission_tier": 5,
      "permission_role_required": "API Management Service Reader",
      "result": "1 resource matched"
    }
    // ... every probe recorded
  ],
  "evidence_freshness": {                   // issue #22: multi-day-pilot freshness
    "oldest_captured_at": "2025-06-08T09:14:02Z",
    "newest_captured_at": "2025-06-09T22:29:55Z",
    "span_hours": 37,                       // newest - oldest, floor(h)
    "stale": true,                          // (checked_at - oldest) > threshold_hours
    "threshold_hours": 24                   // echoed from --freshness-hours
  },
  "not_verified": [
    {
      "id": "NV-001",
      "pillar": "cost",
      "check_id": "COST-002",
      "reason": "Cost Management Reader role missing on subscription",
      "permission_tier_required": 3
    }
  ],
  "waivers_applied": [
    {
      "id": "W-001",
      "finding_id": "REL-003",
      "owner": "alice@customer.com",
      "expiry": "2025-09-30",
      "justification": "Multi-region cutover scheduled for Q3",
      "compensating_control": "Backup tested weekly + restore drill 2025-07-15",
      "accepted_risk": "RPO 24h vs target 1h during cutover window"
    }
  ],
  "context": {
    "subscription_id": "abc...",
    "subscription_name": "Customer Sandbox",
    "tenant_id": "def...",
    "resource_group": "rg-pilot",
    "region": "westeurope",
    "azd_env_name": "pilot-fsi"
  }
}
```

### `docs/production-readiness-report.md` (customer-facing markdown)

10 sections, all required in v1 (no opt-out):

1. **Executive summary** — one page. Resolved posture, raw + waiver score, top 5 gaps, go-live recommendation, would-fail-hard-gate flag.
2. **Posture diagram** — current vs. target (Citadel spoke / AGT / standard / hybrid), as a mermaid block.
3. **Hard-gate preview** — what would fail if this were a gate, not advisory. The bridge to v2.
4. **Pillar scorecard** — 13-row table with score per pillar, plus the residency sub-section under pillar 1.
5. **Pillar deep-dives** — one block per pillar with all findings, evidence references, remediation links.
6. **Uplift plan** — ordered next steps. Each step links to the sibling skill that fixes it (official first, then Threadlight-owned, then a labelled GBB pattern skill).
7. **Cost projection** — forecast source, reconciled Azure actuals, scope/window/coverage/variance evidence, PAYG vs PTU recommendation at observed token volume, unallocated-cost callout, and idle-resource sweep.
8. **Outcome KPI scorecard** — joined outcome evidence for eval pass-rate, measured cost per successful interaction, traces, and declared baselines / deviation alert coverage.
9. **Residual risk register + RACI + rollout/rollback/cutover** — the "what's left after waivers, who owns it, how do we land in production safely?" trio.
10. **Appendix** — glossary, reference architecture diagram, evidence register (table), waiver register (table), assumptions list.

The report is the customer-facing artefact. It's intentionally
dense — designed to land in a deck, an SRT, a CISO review, and a CAB
ticket without further editing.

## Pilot value page (process owner and sponsor)

After a pilot, the people who decide whether to continue need one page in
business language, not the readiness report. `scripts/pilot_value.py` builds it
from evidence other Threadlight steps already wrote. It reads files only: no
Azure call, no recomputation, and it never edits an input.

```sh
python <threadlight-skills>/skills/threadlight-production-ready/scripts/pilot_value.py --workspace <pilot-root>
```

It writes `docs/pilot-value.html` (self-contained, no script, printable),
`docs/pilot-value.md` and `specs/pilot-value.json` (summary shown by the
Lifecycle Canvas under "Go-live and value"). The page answers five questions:
does it handle cases correctly, did the showcase scenarios work live, is it
running on Microsoft Foundry, what does a successful interaction cost, and is
the business case there.

| Input | Shown as |
|---|---|
| `specs/foundry-package-manifest.json` (eval run, rubric score and bar; delivery checked with `_shared/foundry_package.py`) | Measured |
| `tests/killer-prompts.md` + `docs/invoke-results.md` (one `PASS`/`FAIL` per `K<n>` line) | Measured per scenario; no recorded result stays not measured |
| `tests/postdeploy-manifest.json` (`phase: post-deploy`), `tests/production-readiness-manifest.json` | Measured |
| `specs/cost-reconciliation-manifest.json` through `_cost_evidence_summary` (the KPI-003 reader: digest-pinned, re-derived) | Measured cost per successful interaction and spend; monthly pace is Calculated |
| `specs/cost-manifest.json` | Estimate; its per-interaction forecast never fills the measured cost |
| `qualification/roi.md` (threadlight-qualify) | Estimate |
| SPEC § 9 Business KPIs table | Target, with "Measured: Not measured yet" |

Every item carries one label: Measured, Calculated, Estimate, Target or
**Not measured yet**. A missing, unreadable or unverified input renders as
"Not measured yet" with the step that produces it; nothing is filled in. The
page is a decision aid, not a go-live verdict: the readiness review and the
Canvas proof chain remain the gate.

## Posture target resolution

Citadel is the **recommended** enterprise posture, but the skill never
defaults *detection* to Citadel — that would spam non-Citadel customers
with irrelevant findings. The resolution order:

```
1. CLI --target flag                            (operator override)
2. SPEC § 12 target_posture                     (declared customer intent)
3. SPEC § 11b governance_hub.required: yes      (signals Citadel intent)
4. Deployed evidence:
   • APIM Foundry connection in current sub  →  citadel-spoke
   • Foundry account VNet-injected           →  hybrid / vnet
   • AGT middleware visible in src/agent     →  agt (if posture not else set)
   • Otherwise                               →  standard-ai-gateway
5. Default → standard-ai-gateway                (NOT Citadel)
```

When the resolved target ≠ Citadel:

- `network-posture` findings about Citadel are scored `not-applicable`
  (so they don't drag the raw score down).
- The executive summary surfaces a **non-scoring callout**: *"Recommended
  enterprise posture: Citadel-spoke. To assess against this posture,
  declare `target_posture: citadel-spoke` in SPEC § 12 or pass
  `--target citadel-spoke`."*
- The report includes a short side-comparison so the customer sees
  what Citadel would add (and what it would cost) **without being
  scored against it**.

## Live-probe permission tiers

Each check declares the minimum Azure RBAC tier it needs. Missing the
tier ⇒ the check is marked `not-verified`, the operator sees a
remediation hint, and the exit code stays `0`.

| Tier | Role | What it unlocks |
|---|---|---|
| 1 | `Reader` (sub or RG) | Resource inventory, types, names, tags, network config, role assignments, App Insights existence |
| 2 | `Monitoring Reader` / `Log Analytics Reader` | KQL queries for trace freshness, alert rule presence, workbook count |
| 3 | `Cost Management Reader` | Budget presence, anomaly alerts, PAYG/PTU split, idle resources |
| 4 | `Key Vault Reader` (control plane) | Vault config, soft-delete, purge protection, RBAC vs access-policies. **Never reads secret values, even with permission.** |
| 5 | Reader on the **Citadel hub RG** + `API Management Service Reader` | APIM Access Contract presence, Foundry connection status, hub-spoke wiring |

See [`references/live-probe-permissions.md`](references/live-probe-permissions.md)
for the per-check mapping. The skill prints a "what would I check with
more permissions?" hint at the end of the report so the operator can
go back and elevate before the customer review.

## Industrialization recipes

Delivery must retain the complete pinned catalog and its prerequisites from
[CLI](#cli). The following are opt-in integration patterns, not permission to
deploy or evidence that copying a standalone script works.

### Recipe A — CI publishes the scorecard on every PR

Treat `references/ci-github-actions.yml` as a **legacy integration sketch**, not a
drop-in current installation. The CI owner must replace its standalone-script
assumption with the pinned catalog invocation above and supply fresh safe-check
inputs, dependencies and approved identity/target. The intended workflow:

- Runs in **static mode** on every PR (no Azure auth required) and posts
  the markdown report as a sticky PR comment
- Runs in **live mode** on `main` pushes if an `AZURE_CREDENTIALS` secret
  is present
- Uploads `docs/production-readiness-report.md` +
  `tests/production-readiness-manifest.json` as 90-day artifacts
- Publishes advisory findings by default; prerequisite/I/O failures still fail.
  Opting into `--gate-preview` also fails on raw must-fix findings.

This is the right pattern when "merge to main" is the natural review
checkpoint and the team wants the scorecard visible in PR review.

### Recipe B — `azd up` postdeploy hook (opt-in)

Add a postdeploy hook to `azure.yaml` so the scorecard is generated
automatically after every `azd up`. Gate behind an env var so demo
workspaces don't auto-produce customer-review artefacts.

```yaml
# azure.yaml
hooks:
  postdeploy:
    posix:
      shell: sh
      continueOnError: true     # never block azd up on advisory output
      interactive: false
      run: |
        if [ "${THREADLIGHT_PRODUCTION_READY:-0}" = "1" ]; then
          echo "→ Threadlight production-readiness scorecard (opt-in)"
          # CATALOG/PROJECT must be supplied and the revision verified as in CLI.
          python3 "$CATALOG/skills/threadlight-production-ready/scripts/production_ready.py" --root "$PROJECT" --quiet \
            --out tests/production-readiness-manifest.json \
            --report docs/production-readiness-report.md
          echo "  report:   docs/production-readiness-report.md"
          echo "  manifest: tests/production-readiness-manifest.json"
        else
          echo "→ Skipping production-ready (set THREADLIGHT_PRODUCTION_READY=1 to enable)"
        fi
```

Operator invocation:

```bash
# Default — skipped (demo workspace)
azd up

# Opt-in for the run that produces the customer hand-off package
THREADLIGHT_PRODUCTION_READY=1 azd up

# Or pin it for an environment
azd env set THREADLIGHT_PRODUCTION_READY 1
azd up
```

`continueOnError: true` makes this hook advisory; it does not make failures into
valid evidence. The complete reviewed catalog and its dependencies must already
be available via `CATALOG`, and `PROJECT` must identify the pilot. The hook does
not fetch tooling, approve live reads or create a missing safe-check manifest.

This is the right pattern when the team runs `azd up` against named
customer environments (`dev` → `prod`) and wants the scorecard generated
on the same beat as the deployment.

## Waiver discipline

Waivers turn `must-fix` into "accepted risk + compensating control"
without falsifying the raw score. The skill enforces a strict shape so
"waive everything" doesn't quietly produce a green report.

### Schema (see `references/waivers-schema.json`)

```jsonc
{
  "schema_version": "1.0",
  "binding": {                                       // OPTIONAL but STRONGLY RECOMMENDED
    "subscription_id": "aaaa-…",                     // anchors the file to ONE customer +
    "resource_group": "rg-contoso-prod-westus3",     // ONE deployment + ONE posture so
    "deployment_manifest_sha256": "…",               // copying repos between MVPs cannot
    "target_posture": "citadel-spoke",               // silently leak approved waivers
    "customer_or_pilot_id": "contoso-claim-triage",  // free-form, for audit trail
    "approver_record": "CR-12345 / approval.pdf"     // free-form, for audit trail
  },
  "waivers": [
    {
      "id": "W-001",                         // string, unique within file
      "finding_id": "SEC-004",               // must match a finding in the report
      "owner": "alice@customer.com",         // accountable person
      "expiry": "2025-09-30",                // ISO date; waiver invalidates after
      "justification": "string",             // why is this acceptable?
      "compensating_control": "string",      // what offsets the risk?
      "accepted_risk": "string"              // who is taking the residual risk?
    }
  ]
}
```

All five waiver fields (`owner`, `expiry`, `justification`,
`compensating_control`, `accepted_risk`) are **required**. Missing any
field ⇒ waiver is ignored and a `WAIVER-INVALID` finding is added to
the report.

### Binding discipline (industrialization)

When a delivery team runs many MVPs back-to-back, the biggest waiver
trap is **file leakage**: a `tests/production-readiness-waivers.json`
approved for Contoso gets accidentally inherited by the next pilot
(Northwind) because the repo was copied. The `binding` block prevents
that. Behavior:

| Binding state | Skill behavior | Warning emitted |
|---|---|---|
| Missing or empty | Waivers applied (backward compat) | `WAIVER-UNBOUND` — surfaces in report appendix |
| Present, every populated field matches | Waivers applied | `WAIVER-BOUND` confirmation (sub/rg/posture/sha) |
| Present, any populated field mismatches | Waivers **ignored entirely** (score reverts to raw) | `WAIVER-BINDING-MISMATCH` — lists each mismatched field with declared vs current |

Empty-string fields in `binding` are treated as wildcards (acceptable
for any value). Use this when the same approver intentionally signed
waivers off across, e.g., dev + test subscriptions for the same RG name.

The `deployment_manifest_sha256` is the SHA256 over the post-deploy
manifest's `deployment_manifest{}` block — the skill prints this value
in `safe_check_ref.deployment_manifest_sha256` of every run, so the
operator can copy it into the binding once approval is signed.

### Score interaction

- `raw_score` never improves via waivers. It reflects the actual gap state.
- `score_with_waivers` is what you show the customer. Waived findings move
  from `must-fix` to `waived`.
- `would_fail_hard_gate: true` is set when the raw score has any
  `must-fix` finding even if waivers cover them — the report shows
  "this would NOT pass a hard gate; you are going live with N accepted
  risks" prominently.

This prevents the failure mode where a pilot ships with everything
waived and the next reviewer can't tell.

### Go-live recommendation taxonomy

The skill resolves one of five labels. Waivers never lift the
recommendation above `ready_with_waivers` — the "READY" word is
reserved for runs the architecture-review board can quote without
caveats.

| Label | Meaning | Trigger |
|---|---|---|
| 🟢 `ready` | No unwaived must-fix, ≥80% verification coverage, ≥80% weighted score, zero red pillars. The plain READY label is conservative on purpose. | All gates clean. |
| 🟡 `ready_with_residual_risk` | No unwaived must-fix and coverage is OK, but the weighted score is <80% or at least one pillar is red. Architecture review still has open work. | Score <80% OR red pillar count > 0. |
| 🟡 `ready_with_unverified_risk` | No unwaived must-fix, but verification coverage is too low to vouch for the rest of the surface. | Coverage <50% (severe) or <80% with otherwise clean state. |
| 🟡 `ready_with_waivers` | Must-fix findings exist; every one of them is waived. Hard-gate would still fail. | Raw must-fix present, all waived. |
| 🔴 `not_ready` | At least one unwaived must-fix remains. | Raw must-fix unwaived. |

### POS-001 — declared posture contradiction

When `SPEC § 12` declares an enterprise posture (`citadel-spoke`, `agt`,
or `hybrid`) but live tier-1 evidence (APIM Access Contract, Foundry
hub connection, AGT middleware in `src/`) confirms none of it, the
skill emits a `POS-001 should-fix` finding under the `network-posture`
pillar. This catches stale declarations, "we'll wire it next sprint"
hand-waving, and operator-permission gaps that masquerade as
unconfigured posture. The finding does NOT fire in static mode, when
tier 1 is unreachable, or when declared posture is `standard-ai-gateway`
or unset (no contradiction to surface).

## TDD pressure scenarios (RED baseline)

These are the scenarios the skill must handle correctly. Use the
`writing-skills` TDD RED-GREEN-REFACTOR cycle to validate.

1. **No Azure auth, live default.** Must not exit non-zero. Must produce a report with `not-verified` covering every live check. Exec summary shows static-only mode.
2. **Reader-only Azure auth.** Tier-1 checks pass; tier 2/3/4/5 skipped as `not-verified` with remediation hints.
3. **Stale post-deploy manifest (>24h).** Must reject with exit 2 unless `--accept-stale-safe-check`.
4. **Subscription/RG mismatch between manifest and current `azd env`.** Same — exit 2 unless override.
5. **Hash mismatch (`deployment_manifest{}` changed after safe-check).** Same — exit 2 unless override.
6. **Standard AI Gateway target, no Citadel hub.** Must **not** spam Citadel findings — score `not-applicable` with a non-blocking enterprise-posture callout.
7. **Citadel target declared in § 12, no APIM Foundry connection.** Surface as `must-fix` in `network-posture`.
8. **AGT absent for a read-only retrieval agent (no actions).** Acceptable; `not-applicable` with justification linked to AGENTS.md tool list.
9. **AGT v4-looking artefact unknown to v3.7 checks.** With `--agt-profile auto`: `not-verified` + v4-migration callout. Never hard-fail.
10. **Key Vault exists but no purge protection / no rotation metadata.** `should-fix` in `secrets`.
11. **App Insights exists but no traces in last 30 min.** `should-fix` in `observability` — "claimed but not flowing".
12. **Eval dataset exists but no scheduled eval or alert.** `must-fix` in `continuous-evals`.
13. **Budget absent; PTU/PAYG unspecified.** `must-fix` in `cost`.
14. **Waiver file waives every `must-fix`.** `raw_score` unchanged; `score_with_waivers` reflects; `would_fail_hard_gate: true` prominent in the exec summary.
15. **SRE handoff has named owner but no alert route.** `should-fix` in `sre-handover` — partial credit.
16. **Multi-region/RTO declared but no backup/restore evidence.** `must-fix` in `reliability`.
17. **Model unpinned / using `latest` tag.** `must-fix` in `model-lifecycle`.

## Anti-rationalization counters

The skill explicitly counters the most common "this pilot is
production-ready, ship it" rationalizations. Each one maps to a pillar
finding so the LLM doesn't waive it implicitly.

| Rationalization | Counter |
|---|---|
| "Safe-check was green, so prod-ready" | Safe-check covers **structural** completeness only. Production needs all 13 pillars. Reference the 17 pressure scenarios above — most safe-check-green pilots fail at least 4. |
| "Customer didn't ask for Citadel" | Citadel scoring is opt-in via § 12 / `--target`. Even non-Citadel customers still need residency, governance, identity, secrets — those are pillar-independent. |
| "It's only a pilot" | The report IS the artefact that argues for the production investment. "Lab graveyard" happens to pilots that can't articulate what production would need. |
| "Key Vault exists, so secrets are solved" | KV existence ≠ purge protection ≠ soft-delete ≠ rotation policy ≠ RBAC scoping. Pillar 4 checks each independently. |
| "App Insights exists, so observability is solved" | AppIn resource ≠ ingestion. Pillar 5 checks **trace freshness** + alert rules + workbook + retention. |
| "Manual evals are enough" | Manual evals don't catch regression after a model swap or a prompt refactor. Pillar 6 requires **scheduled** evals + threshold alerts. |
| "Latest model/image tag is fine" | Models retire (Pillar 13). Images mutate (Pillar 9). Pin or page the on-call. |
| "SRE handoff happens after go-live" | No owner at go-live = pager goes to /dev/null. Pillar 12 requires owner + escalation route + signed acceptance **before** go-live. |
| "We don't have Azure permissions, so the report isn't useful" | Missing permissions are themselves verification debt. `not-verified` findings are reported as gaps, not skipped. The exec summary shows **verification coverage** (N of M checks verified) so the customer can decide whether to grant Reader and re-run. |
| "Everything is waived, so we're green" | Waivers never improve `score.raw` — only `score.with_waivers`. `would_fail_hard_gate` stays true while any unwaived must-fix remains, and the exec summary surfaces it prominently. |
| "Most checks were not-verified, so the percentage looks fine" | The exec summary reports verification coverage alongside score. Below the verification-coverage threshold the go-live recommendation cannot rise above `ready_with_unverified_risk` / `not_ready`. |
| "Platform/Citadel team owns this, not us" | Platform guardrails prove the hub exists, not that this workload is onboarded, routed, observed, evaluated, or owned. Pillar 1 checks the access contract; pillars 5/6/12 check the per-workload signals. |
| "It's internal-only / no PII" | Internal agents still need identity, audit, evals, owner, rollback, and a documented data-handling stance. "No PII" must be evidenced in § 12 + pillar 7, not assumed. |
| "Too many reds will scare the customer" | Hidden gaps scare CISOs more. The report separates raw gaps, accepted risks (waivers), and the remediation plan so the customer-facing artefact is a roadmap, not a verdict. |

The CLI surfaces the relevant counter alongside any `must-fix` finding
so the LLM-reading-this-report can't quietly waive it.

## Per-customer overrides (SPEC § 12 / Bucket 4)

For pilots where the customer's policy posture intentionally diverges from
threadlight's defaults, pass `--customer-overrides PATH` to flip individual
finding statuses without authoring a waiver.

Use the verified `CATALOG` and pilot `PROJECT` from [CLI setup](#cli).

```bash
python3 "$CATALOG/skills/threadlight-production-ready/scripts/production_ready.py" --root "$PROJECT" \
    --customer-overrides /path/to/customer-overrides.yaml \
    --in-postdeploy tests/postdeploy-manifest.json \
    --out tests/production-readiness-manifest.json \
    --report docs/production-readiness-report.md
```

**Status-flips only.** `pass` ↔ `fail`. Severity is not changed; the recipe
ID is preserved; the audit trail (`override_customer`, `override_reason`)
appears in every overridden finding in the manifest.

**Must-fix findings cannot be overridden.** Attempting to override a finding
with `severity: must-fix` exits 2 with a loud error — no silent must-fix
bypass. To demote a must-fix recipe, work with the threadlight maintainers
on a permanent severity change.

See `references/customer-overrides-schema.md` for the full schema, the
worked example at `references/customer-overrides.example.yaml`, and the test
matrix at `tests/test_customer_overrides.py`.

**Parser is strict-mode (audit-trail safety).** The mini-YAML loader is
intentionally not feature-complete — it rejects YAML constructs whose
silent loss would corrupt the audit trail. Rejected: tab indentation,
block scalars (`|`, `>`), unquoted `<space>#` in values, duplicate
top-level keys, duplicate `recipe_id` entries, and unknown top-level or
per-override keys. Quote any value that contains `#`.

**`--customer-overrides` is only valid on the assessment codepath.**
Combining it with `--remediate`, `--onboard`, or standalone `--scaffold-cicd`
(no manifest) exits 2 — those codepaths don't apply overrides, so
honoring the flag would silently drop them.

## Integration with the threadlight chain

```
threadlight-design          (writes SPEC § 12 with TODOs)
   ↓
threadlight-local-test
   ↓
threadlight-deploy
   ↓
threadlight-safe-check --phase post-deploy   (gaps: [] required)
   ↓
threadlight-production-ready                 ← this skill
   ↓
(customer architecture review / CISO sign-off / go-live decision)
   ↓
[uplift loop: re-run remediation skills → re-run this skill]
```

This skill is **chain step #9.** It does not modify the SPEC, the
manifest, the deployed resources, or any source file in the pilot repo
other than:

- `tests/production-readiness-manifest.json` (created/overwritten)
- `docs/production-readiness-report.md` (created/overwritten)
- `tests/production-readiness-waivers.json` (read-only; never written by the skill)

## Cross-skill index (remediation links)

When a pillar emits a `must-fix` or `should-fix`, the report links to the
remediation skill. These are the canonical mappings — keep this table in
sync with the awesome-gbb skill catalog as it evolves.

| Finding theme | Remediation skill | Family |
|---|---|---|
| Citadel spoke not onboarded / Access Contract missing | `threadlight-citadel-spoke` | `citadel-*` |
| Citadel hub absent (need to provision) | `threadlight-citadel-hub` | `citadel-*` |
| VNet-injected Foundry needed | `microsoft-foundry` | `foundry-*` |
| Network diagnostics needed | `microsoft-foundry` | `foundry-*` |
| AGT policy authoring / lint / CI-gate | `threadlight-govern/references/agt-inprocess` | `foundry-*` |
| Cap-host lifecycle / day-2 | `microsoft-foundry` | `foundry-*` |
| Hosted-agent RBAC / managed identity | `threadlight-deploy/references/hosted-agent/maf` | `foundry-*` |
| OTel emit / AppIn wiring | `threadlight-deploy/references/observability` | `foundry-*` |
| Eval scheduling / dataset shape | `microsoft-foundry` | `foundry-*` |
| Tenant-isolation hardening | `threadlight-tenant-isolation` | `azure-*` |
| ACR / Bicep / azd patterns | `threadlight-deploy/references/azd-modules` | `azd-*` |
| Cost analysis (PAYG vs PTU) | `paygo-ptu-cost-analyzer` | `paygo-*` |
| SRE Agent + handover recipe | `azure-sre-agent` (with `threadlight-pilot-handover` recipe) | `azure-sre-*` |
| HITL gate wiring | `threadlight-hitl-patterns` | `threadlight-*` |
| Foundry autopilot blueprint (preview): identity, consent ceiling, block semantics, reviewer evidence | `_shared/foundry-autopilot.md` | `threadlight-*` |

## What changed since v0.8.1

v0.9.0 realigns the **agent-governance** pillar to the real Agent Governance
Toolkit model. Governance is a **committed policy** you author, lint, test, and
gate in CI — `policy.yaml` (top-level `version` + `name` + `rules:`) validated by
`agt lint-policy` / `agt test` and attested by `agt verify --badge` — not an
in-process middleware import. The `AGT-001..006` checks now score the policy
artefact, its schema validity, a pinned ruleset version, an OWASP ASI 2026
reference, a CI governance gate, and a telemetry sink. `RAI-002/003` decouple
from the governance manifest so a model-edge control (Content Safety prompt
shields) is scored on its own signals.

| Area | v0.9.0 delta |
| --- | --- |
| Pillar 02 model | `AGT-001` = policy is schema-valid (lints clean); `AGT-005` = a CI workflow runs `agt verify` / `lint-policy` / `test` (now `should-fix`, gate lives in CI not the request path). |
| Recipes | `AGT-001/002/005` rewritten to author a real `policy.yaml`, lint it, and add a governance CI gate — no fictional `apply_governance` import. |
| RAI decouple | `RAI-002` reads the policy's sensitive-action rules; `RAI-003` scores prompt-shield / jailbreak controls on their own signals, independent of the governance manifest. |
| Reference exemplar | `sample-pilot-citadel` ships a real schema-valid policy that lints clean under `agt lint-policy`, plus a `governance.yml` CI gate. |

## What changed since v0.8.0

v0.8.1 is a robustness patch for the readiness scorecard's compiled-ARM
analysis. It teaches the Bicep walker to read **symbolic-name ARM**
(`languageVersion 2.0` — the modern azd/Bicep default, where `resources` is a
map rather than a list), makes the model-lifecycle static check tolerant of
model deployments whose model or version is supplied via an ARM parameter/copy
expression (degrading MDL-001 to `not-verified` / verify-at-deploy instead of
crashing or raising a false must-fix — while still flagging a genuinely absent
model as must-fix), and adds a per-pillar resilience guard so one pillar's
static analyzer hitting an unforeseen ARM shape **fails closed** (that pillar's
tier-0 findings degrade to a visible, gate-blocking `must-fix`) rather than
aborting the whole assessment or silently letting the hard gate pass.

| Area | v0.8.1 delta |
| --- | --- |
| Symbolic-name ARM | `BicepGraph._walk` accepts `languageVersion 2.0` resource **maps** (and nested-template maps), not just classic lists — the scorecard now runs on the modern azd/Bicep default. |
| Param-aware model check | MDL-001 classifies expression-string models / versions (parameter / copy-loop) as `not-verified` (verified at deploy by live MDL-101), never a crash or a false must-fix; a genuinely absent model stays must-fix. |
| Resilience guard | A static analyzer raising on an unexpected ARM shape **fails closed** — that pillar's tier-0 findings degrade to a visible `must-fix` (carrying the error) with an stderr warning, so the run completes but the hard go-live gate keeps blocking until it is resolved. |

## What changed since v0.7.0

v0.8.0 adds a terminal **EU AI Act evidence-pack** aggregator. A new stdlib-only
script, `scripts/ai_act_evidence.py`, maps artifacts the skill and its siblings
already produce (scorecard manifest, `mcp-sbom.json`, `agent-identity.json`,
govern + evals + red-team manifests) onto seven articles and emits a tenant-local,
offline evidence pack — honest `covered` / `partial` / `gap` / `scaffold` coverage
with per-source provenance, never a fabricated green.

| Area | v0.8.0 delta |
| --- | --- |
| New aggregator | `scripts/ai_act_evidence.py` — offline, deterministic article map (Art 9 / 11 / 12 / 14 / 15 / 26 / 27) with a `--check` CLI (exit 3 on a load-bearing gap). |
| Evidence pack | Emits `ai-act-evidence.json`, `annex-iv-technical-file.md`, and an Art 27 `fria-scaffold.md` under `docs/compliance/`. |
| Provenance + honesty | Every mapped source carries a SHA-256; a missing / malformed artifact degrades to `gap` / `partial` — never a false `covered`. |
| Reference | `references/eu-ai-act-mapping.md` documents the article → artifact → skill map. |

## What changed since v0.6.1

v0.7.0 extends the **identity-access** pillar to govern the agent's own non-human
identity (NHI). A new producer, `scripts/agent_identity.py`, inventories every
declared agent identity and writes an `agent-identity.json` sidecar; the assessor
scores four new findings — passwordless binding (IAM-006, must-fix), responsible
owner (IAM-007, should-fix), least-privilege scope (IAM-008, must-fix), and
lifecycle/review (IAM-009, should-fix).

| Area | v0.7.0 delta |
| --- | --- |
| Identity-access pillar | Adds IAM-006..009 for the agent NHI surface (passwordless, owner, least-privilege, lifecycle). |
| New producer | `scripts/agent_identity.py` — stdlib-only identity discovery (UAMI / federated / app-secret) → `agent-identity.json`, with a `--check` CLI. |
| Recipes | Four new remediation recipes (IAM-006..009) point at `entra-agent-id`, `threadlight-govern/references/agt-inprocess`, the `microsoft-foundry` `rbac` workflow, and Entra access reviews / PIM. |
| Governance manifest | Optional `agent-identity.governance.json` supplies owner / review metadata per subject id. |
| Degrade-safe | A producer error degrades the four findings to `not-verified` — the assessor never crashes on the identity scan. |

## What changed since v0.5.1

v0.6.0 extends the supply-chain pillar to the **MCP surface**. When a repo
declares MCP servers, the assessor now scores four new findings — servers pinned
to an exact version/image digest (SUP-010, must-fix), resolving from a known
registry/source (SUP-011, should-fix), tracked in a committed `mcp-lock.json`
free of undocumented drift (SUP-012, must-fix), and free of inline credentials
(SUP-013, must-fix) — and writes an `mcp-sbom.json` sidecar next to the manifest.

| Area | v0.6.0 delta |
| --- | --- |
| Supply-chain pillar | Adds SUP-010..013 for the MCP server/tool surface (pin, source, lock-drift, inline-creds). |
| New producer | `scripts/mcp_sbom.py` — stdlib-only MCP discovery → SBOM → lock-diff, with a `--check` / `--update-lock` CLI. |
| Recipes | Three new must-fix remediation recipes (SUP-010/012/013) point at ACR digests, the lock producer, and Key Vault / `microsoft-foundry`. |
| Degrade-safe | A producer error degrades the four findings to `not-verified` — the assessor never crashes on the MCP scan. |

## What changed since v0.4.0

v0.5.0 closes the cleanup buckets that make the v0.4.0 onboarding flow
release-ready: per-customer status overrides, an 8th tenant-framing question,
idempotent assessor output exclusion, GitHub-Actions-only CI/CD wording, and
field-test protocols without claiming field execution.

| Area | v0.5.0 delta |
| --- | --- |
| Per-customer policy | `--customer-overrides` supports auditable `pass` ↔ `fail` status flips while rejecting must-fix bypasses. |
| Framing wizard | Adds `azure_tenant_id`, bringing onboarding to 8 questions. |
| Recipe catalog | Promotes NET-502, EVAL-101, EVAL-102, SUP-101, and SRE-103 from experimental to must-fix coverage. |
| Manual boundaries | IAM-101 and OBS-106 are now `kind: manual`; ADO/GitLab CI/CD targets remain out of scope. |
| Runbooks/tests | Adds sibling-skill flip protocol, customer-overrides tests, idempotency tests, and stale wording gates. |

## What changed since v0.3.0

| Capability | v0.3.0 | v0.4.0 |
| --- | --- | --- |
| Assessment | ✅ 127/151 findings, 4 postures, RBAC probe | ✅ unchanged (still assessor-only) |
| Apply-plan output | ❌ — only scorecard + report | ✅ `apply-plan.json` with 4 `kind` types |
| Remediation recipes | ❌ — advice in pillar refs | ✅ 61 must-fix recipes (`references/remediation-recipes/`) |
| Phase 2 execution | ❌ — manual | ✅ agent-driven via Edit/Write + sibling skills |
| Phase 3 CI/CD scaffold | ❌ | ✅ `.github/workflows/azd-deploy-prod.yml.tmpl` + UAMI runbook |
| Rights probe | ✅ informational | ✅ now decides Phase-2 mode (self-service vs handoff) |
| Framing wizard | ❌ | ✅ 8 questions, TTY or `--framing-file` |
| New CLI flags | — | `--onboard`, `--framing-file`, `--apply-plan-out`, `--scaffold-cicd`, `--no-rights-probe`, `--repo-full-name`, `--target-sub`, `--target-rg` |
| Removed / explicitly NOT added | — | `--apply FINDING_ID` (script stays assessor-only by design) |

## What this skill is NOT

- **Not a hard gate.** v1 is soft-advisory; the `would_fail_hard_gate`
  field is the bridge to v2. A v2 `--mode gate` flag would convert
  `must-fix` to exit code 1.
- **The Python script is not an executor.** The script produces an
  assessment, an apply-plan, and (in v0.4.0) CI/CD scaffolds rendered
  into your repo from templates. It never runs `azd up`, modifies
  infra, creates RBAC role assignments, or rotates secrets. **The
  Copilot agent** consumes `apply-plan.json` and performs repo edits /
  invokes sibling skills — every mutation flows through `git diff` +
  PR review so the audit trail is preserved.
- **Not a substitute for `microsoft-foundry`.** The eval summary pillar reads
  the latest eval-runs output; it does not run new evals.
- **Not a cost model.** The cost pillar checks for budget/anomaly
  presence and consumes reconciled actuals from
  `threadlight-consumption-iq`; it does not compute Azure pricing. For
  deeper PAYG-vs-PTU analysis, run `paygo-ptu-cost-analyzer`.
- **Not Citadel-specific.** Citadel is the recommended posture, not the
  default detection result. See "Posture target resolution".
- **Not cross-tenant.** v1 assumes single-tenant pilots.

## Out of scope for v0.5.0 (deferred to v0.6.0+)

- `gateway-resilience` pillar (Bucket 2 — cross-region failover scoring; ~25-40
  new recipes plus a new framing question; deferred so it can ship as its own
  themed release)
- ADO and GitLab `--scaffold-cicd` targets (v0.5.0 still ships GitHub Actions
  only; deferred pending field-test signal on demand)
- Sibling-skill flips for REL-007 and SRE-104 (awesome-gbb skills shipped but
  are residual GBB patterns) and IAM-101 and OBS-106 (official skills give
  guidance or diagnosis, not the verdict): the recipes stay manual; a flip
  needs an official skill that emits the verdict or a Threadlight port, then
  `references/runbooks/sibling-skill-flip-protocol.md`
- ~19 remaining experimental recipes (`"experimental": True` in
  `FINDING_CATALOG`); promote one-by-one as field signal arrives
- Real-customer field-test execution (Phase G shipped protocol only — see
  `references/field-test-protocol.md`; actual customer engagement is
  post-v0.5.0 follow-up work)

## Versioning

Skill semver. v0.3.0 was soft-advisory assessor only. v0.4.0 added the
3-phase production-onboarding flow (assess → refine+deploy → CI/CD
handoff). v0.5.0 closes production-ready cleanup buckets: per-customer
overrides, 8-question framing, idempotency exclusions, and recipe catalog
promotions. v0.6.0 extends the supply-chain pillar to the MCP surface
(SUP-010..013 + `mcp_sbom.py` producer + `mcp-sbom.json` sidecar); the
deferrals above remain follow-on work. Breaking changes to
`apply-plan.json` are gated behind `schema_version` (currently 1).

## See also — official Azure Skills

Threadlight exists to make Microsoft's own platform **trivial to adopt** — never
to replace it. For first-party depth behind this readiness scorecard, reach for
the official **[Azure Skills](https://github.com/microsoft/azure-skills)** catalog.
*Further reading, not a dependency* — Threadlight's guidance stays the source of
truth for the pilot flow:

- **[`azure-reliability`](https://github.com/microsoft/azure-skills/blob/v1.2.147/.github/plugins/azure-skills/skills/azure-reliability/SKILL.md)** — PaaS **reliability posture** (zone redundancy, ZRS storage, health probes, multi-region) that deepens this scorecard's reliability pillar.
- **[`azure-advisor`](https://github.com/microsoft/azure-skills/blob/v1.2.147/.github/plugins/azure-advisor/skills/azure-advisor/SKILL.md)** (separate `azure-advisor@azure-skills` plugin) — live **Azure Advisor recommendations and service retirements** for the pilot's subscription or resource group; read-only input to a reviewer, not a scorecard finding by itself.
