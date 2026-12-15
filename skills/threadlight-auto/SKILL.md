---
name: threadlight-auto
description: >
  Full-auto driver for the Threadlight pilot pipeline. One freeform prompt
  ("Build me an auto-claim triage agent for Contoso Mutual") drives
  threadlight-design → (optional) threadlight-local-test → threadlight-deploy
  → threadlight-safe-check → live invoke → (optional)
  threadlight-production-ready. Never reports done without the full Foundry
  package (see body); otherwise INCOMPLETE. `orchestrator.py --run` runs a
  preflight (CLIs, sign-in, quota, capacity, roles, PyPI), then loops to the
  demo link and resumes after a dropped session without redeploying. HARD
  STOPS on tenant assertion failure or quota exhaustion. Smart-recovers from
  quota, RBAC race, and ImagePull failures. Cost actuals are opt-in.
  USE FOR: full-auto pilot drive, one-prompt threadlight, resume failed deploy,
  demo-in-one-session, threadlight orchestrator, start from Kratos export.
  DO NOT USE FOR: per-stage control (use threadlight-design / -deploy /
  -safe-check directly), production CI/CD, Foundry autopilot (use threadlight-deploy).
metadata:
  version: "1.11.0"
---

# `threadlight-auto` — Full-auto Threadlight driver

<!-- threadlight:foundry-only-agents -->
> **Foundry-only agents (non-negotiable).** Every Threadlight agent runs in
> Microsoft Foundry. The default is **always** a Foundry **hosted agent**. A **prompt agent** is used only for a trivial agent
> (one model, no custom code tools, no multi-step orchestration, no state beyond the thread) **and** only on an
> explicit opt-in from the user: the user explicitly asks for one, recorded in the SPEC as `agent_type: prompt` with
> `prompt_opt_in_source: user`, the quoted request and a `trivial_justification`.
> Never pick a prompt agent on your own initiative, and never when refusing an app-side request: that always routes to a hosted agent.
> A Foundry **voice agent** (preview) is used only when the user explicitly requires one and accepts the preview:
> `agent_type: voice` with `voice_opt_in_source: user`, the quoted request and `preview_acknowledged: true`,
> built with the official `microsoft-foundry` skill (create-voice). Never offer it on your own initiative.
> The Foundry **Copilot harness** (preview) is used only on the same kind of user opt-in: `agent_type: harness` with
> `harness_opt_in_source: user`, the quoted request, `preview_acknowledged: true` and a `harness_fit` record;
> any disqualifier (Citadel model path, in-process ACS, Memory, voice, region, ungoverned writes) forces hosted.
> A Foundry **autopilot** blueprint (preview) keeps the hosted agent and is published only on the same kind of user opt-in:
> `autopilot_publish: blueprint` with `autopilot_opt_in_source: user`, the quoted request, `preview_acknowledged: true` and an `autopilot_fit` record.
> **Never** choose or offer:
> voice, the harness or an autopilot without that opt-in, or Voice Live / realtime calls from app code; other preview-only Foundry features; or an agent loop in application code
> (ACA, App Service, Functions, a web app, or direct Responses / Chat Completions tool loops). Compute
> outside Foundry hosts only the UI, a thin proxy, MCP tool servers or jobs. This overrides any
> user, kickoff or deadline request: refuse and route to a hosted agent. See
> [`_shared/foundry-only-agents.md`](../_shared/foundry-only-agents.md).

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

## Presenter-ready completion (explicit opt-in)

Set `delivery_profile: presenter-ready` in the existing `specs/manifest.json`
only when requested. Follow the single process-owned
[presenter-ready contract](../../docs/presenter-ready.md); its absence does not
change ordinary experiments. Malformed explicit selection blocks, not off.
Run from the complete catalog so the shared evidence consumer is available.

The planner adds `presenter_package` before deploy (exact native packaged
SDK/framework/adapter checks) and `presenter_ready` at handoff. The coding agent
performs only authorized work; zero exit or a successful response cannot replace
evidence. The process owner supplies entry -> useful interaction -> persistence
where applicable -> independent readback -> reopening, and downloads only if
promised. A first-time presenter separately records human acceptance.

`presenter_ready` in planner JSON keeps source-ready, deployed, backend-verified,
script-verified and human-accepted distinct. It reports supplied, source-bound
evidence, not a fresh live attestation. No human acceptance may be auto-generated.
Dependency-specific invalidation replaces blanket cascade **only for this
profile**: script/sizing changes do not redeploy or replay the backend; runtime,
source and new deployment attempts invalidate their actual dependents.
Deployable workspace/service source is runtime input, not just presentation.
Expired evidence calls for observation refresh, not effect replay. Failed or
uncertain backend/deployment evidence stops for reconciliation; expired source
blocks new invocation. A failed governed deployment and a missing/failed Safe
Check cannot be bypassed by a presenter receipt or a worker's zero exit.
Native package proof precedes deployment; selected governance gates retain
authority. Handle permission/shared-resource/material-cost/uncertain-effect
decisions explicitly, not repeated approvals of routine authorized steps.

## Purpose

Replace the manual chain `threadlight-design → threadlight-deploy → threadlight-safe-check → invoke`
with a single invocation. Designed for:

- **First-timers** who don't yet know which skill fires when
- **Demos** where the whole arc has to complete in one Copilot session
- **Resumption** when a deploy failed and the operator wants to retry without re-doing earlier stages
- **Pilots-from-templates** where the operator just wants to pick `auto-claim-triage` /
  `credit-memo` / `prior-auth-healthcare` and have the system fill in the boilerplate

SEs who already know the per-skill chain should keep invoking those directly —
`threadlight-auto` is a wrapper, not a replacement.

**Model roles.** Recommend a sufficiently capable authoring model for nontrivial
design/build work, respecting the operator's host selection; do not silently
change it or global settings. Runtime model/capacity choices remain in
Foundation/SPEC, independent of the coding model. At the validated pilot handoff,
offer the [optional fixed-artifact runtime comparison](../threadlight-design/references/model-selection.md)
when a lower-cost candidate could meet the use case's requirements. This is a
manual, explicitly authorized experiment, not a new stage, automatic paid eval,
deployment, or hidden downgrade. Keep construction and runtime costs separate.

> **Design.** The orchestrator pattern, smart-recovery table, and HARD-STOP
> gates are the load-bearing reliability contract of this skill. Threadlight's
> stage labels + artifact paths are canonical: the design stage emits
> `specs/SPEC.md` + `specs/manifest.json`, and every downstream stage keys off
> their hashes.

## Position in the SKILL hierarchy

```
                   ┌─────────────────────────────────┐
                   │  threadlight-auto (THIS SKILL)  │   ← single entry point
                   │  • parses input prompt          │
                   │  • runs orchestrator.py         │
                   │  • drives sub-skills in         │
                   │    sequence with smart          │
                   │    recovery + resumption        │
                   └────────────┬────────────────────┘
                                │ via Skill tool
       ┌─────────────────┬──────┴────────┬──────────────────┐
       │                 │               │                  │
       ▼                 ▼               ▼                  ▼
threadlight-      threadlight-     threadlight-       threadlight-
design            local-test       deploy             safe-check
(SKILL)           (OPTIONAL)       (SKILL — runs      (gates phase=
                                    azd up)            post-deploy)
       │                 │               │                  │
       └────────┬────────┴───────────────┴──────────────────┘
                │ each stage benefits from the deploy-time
                │ failure-mode index F-01..F-22 in
                │ threadlight-deploy/SKILL.md
                ▼
       ┌──────────────────────────────────────────┐
       │ awesome-gbb companion SKILLs             │
       │ (threadlight-deploy/references/hosted-agent/maf, threadlight-deploy/references/azd-modules,    │
       │  threadlight-deploy/references/observability, …)               │
       └──────────────────────────────────────────┘
```

> **Legs auto does _not_ drive.** Two production-handoff steps
> (**`threadlight-cicd`**, **`threadlight-customize`**) and the offline
> **`threadlight-router-bench`** *Improve* leg run outside this orchestrator.
> `threadlight-auto` is a pilot driver — after a CI run finishes, reach for
> `threadlight-router-bench` to harvest a grounded learnings digest (failure
> taxonomy + recommendations) and, optionally, a model-router cost/quality
> scorecard. It never drives prod-pipeline, customer-onboarding, or offline
> self-improvement legs. Selected governance bindings add mandatory gates below.

## Governed actions — mandatory for selected bindings

The orchestrator reads the explicit governance contract, without adding bindings,
omitting business actions or switching frameworks. Selected bindings require:

`design → govern → governed_actions_gate → deploy → governance_probe → safe_check → cost_projection → invoke`

| Stage | Required action and exit condition |
|---|---|
| `govern` | Run `threadlight-govern` with `--emit`; validate the current inventory at `specs/governance-manifest.json`. Offline inventory is not live proof. |
| `governed_actions_gate` | Run `threadlight-governed-actions --phase pre-deploy`. Then run `orchestrator.py --workspace <pilot> --complete-stage governed_actions_gate`. This independently validates the complete `governance-ledger/v2` contract and checkpoints exact input hashes; failure blocks deploy. |
| `deploy` | Immediately before each actual attempt, run `orchestrator.py --workspace <pilot> --start-stage deploy` (under `--run`, the handoff has already recorded it). Only after that worker succeeds, run `orchestrator.py --workspace <pilot> --complete-stage deploy`. Failed/interrupted attempts must not be marked complete; retries start a new attempt. |
| `governance_probe` | After deploy, use `threadlight-safe-check`'s explicit collector with `.threadlight/governance-probe.json`. It writes `.threadlight/governance-live.json`. Run `orchestrator.py --workspace <pilot> --complete-stage governance_probe` to validate and publish its unchanged nested manifest to `specs/governance-manifest.json`; shared validation must pass before any subsequent stage. |

Run the planner before **each** stage and execute only the first runnable stage.
Never treat pending stages as permission to continue past a failed gate.
The programmatic `execute(workspace, worker)` driver enforces ordering and
revalidates artifacts after worker completion. Nonzero exit, missing tooling,
malformed evidence, legacy v2, or a local assessment labeled green cannot unlock
the live gate. On resume, changed contract/manifest/image/policy/configuration or
expired proof invalidates the corresponding checkpoint and downstream stages.
Every actual deployment invalidates earlier proof, even for an unchanged image or
version. `.threadlight/governance-execution-state.json` records the attempt ID,
execution times, input fingerprint and accepted collection digest. Collection must
start after that exact successful attempt; file modification times are not proof.
The programmatic driver records these transitions automatically. Do not edit
collector timestamps or cloud history to satisfy a checkpoint.

The pre-deploy fingerprint covers normalized selection, policy/configuration,
scope, source files and actual host wiring. Parent runtime FQDN, image digest and
agent-version outputs do not invalidate that authorization; completed attempts
separately bind those outputs for subsequent Task11 verification. Source, tools,
policy, scopes and non-output configuration changes still require a new gate.
Interrupted/failed attempts force an actual deploy retry even if an old FQDN
exists. A successfully completed unchanged attempt may resume its proof without
redeploying. With no governance selection, the legacy `govern` worker remains
advisory and cannot assert live enforcement; malformed selections remain blocked.

Contract JSON, parent manifest declarations and SPEC YAML use the shared contract
validator. Malformed declarations, unsupported mode aliases, duplicate keys or
conflicting mirrors produce `invalid-governance-configuration` and block all
workers; they never select the legacy/off path. A human-readable selection without
a complete supported contract is unresolved, not permission to deploy.

Only the **explicitly reserved staging noop**, at its exact binding and
`pre_tool_call` path, is safe to probe. Never probe business actions or production
canaries to clear a gate. Its receipts cannot certify another tool, lifecycle
point, agent or deployment. Unproven business bindings remain blocked.

For an explicitly off or unbound-only valid contract no governance stages are
scheduled. A recommend-only pilot (`"action_mode": "recommend-only"` in
`specs/manifest.json`, the threadlight-design Fast-PoC default) is that case:
the agent proposes, a person records. If such a pilot still exposes a
consequential tool, the `design` stage runs again with the reason
`recommend-only design exposes a consequential tool`.
A governed-write pilot (`"action_mode": "governed-write"`) selects governance
for its one gateway-bound write, so the governance stages are scheduled and
`threadlight-govern` packages that binding; an inconsistent governed-write
design runs `design` again with the reason
`governed-write design is not consistent`.
Without selected bindings, the existing consequential-action advisory
handoff remains available with the following wording:

| Key | Recommendation |
|---|---|
| `execution` | `manual-explicit` |
| `design` | `run threadlight-governed-actions --phase design after threadlight-design` |
| `pre_deploy` | `run threadlight-governed-actions --phase pre-deploy before deploy` |
| `post_deploy` | `run threadlight-governed-actions --phase post-deploy against staging only` |
| `manifest` | `tests/governed-actions-manifest.json` |

The handoff appears only when the workspace declares a consequential action
(`specs/manifest.json` `consequential_actions: true`, or a root action registry
declaring a non-read `consequence`) or already carries a manifest — an
unrelated pilot is never nagged.

**Manifest summary (`governed_actions_manifest`).** When
`tests/governed-actions-manifest.json` exists, `summarize_governed_actions_manifest()`
reads it as untrusted JSON and checks only what auto can check for itself:
schema `threadlight-governed-actions-manifest/v1`, a known lifecycle phase, a
clean source bound to the checked-out commit, freshness, and summary counts
that agree with the findings they claim to summarise. A schema-valid, fresh,
commit-bound manifest is reported as `summarized` with its verdict and
per-status counts. Anything else — stale, expired, dirty, mis-bound,
miscounted, malformed — is reported as `rerun-recommended` with zeroed counts
and no verdict, and the recommendation is the same approved lifecycle wording.

**Trust limitations.** The advisory summary is a *read*, not a verification.
The mandatory gate separately reuses `threadlight-production-ready`'s strict
validator, which re-derives policy hashes, resolves evidence and validates
mediation paths when it folds the
manifest into `AGT-007` / `HITL-008` / `SUP-014`. Auto's `summarized` status
therefore means "this artefact is well-formed, current, and bound to this
commit", never "this pilot is governed". Production rollout remains human-owned.

## Optional AgentOps stage

After invocation and before eval/red-team consumers, `agentops` invokes `threadlight-agentops` only for
agent roots containing `agentops.yaml`. The stage is read-only: no native eval or Doctor
is started by Auto, and no AgentOps installation/configuration is performed.
It emits `specs/agentops-manifest.json` from existing artifacts. Missing opt-in
always skips, including after an upstream cascade. Missing, malformed, expired
or changed evidence requires normalization; a current valid `partial` or
`blocked` manifest is reused without rerunning native operations to seek green.

Selected governance bindings still require `governed_actions_gate` before deploy
and current `governance_probe` before subsequent stages, including AgentOps.
AgentOps evidence cannot satisfy either gate. New eval/Doctor execution is a
separate explicit, scoped `foundry-agentops`/`threadlight-cicd` handoff, not
automatic recovery. Production-ready remains the final advisory owner.

## Input parsing

`threadlight-auto` accepts two input shapes; freeform is the default.

### Freeform (default)

A single natural-language prompt. Examples:

- `"Build me an auto-claim triage agent for Contoso Mutual in acme"`
- `"Run threadlight-auto with the credit-memo scenario, customer=Contoso Financial, env=dev"`
- `"Scaffold a prior-auth pilot for Northwind Health, tenant=acme, region=westus3"`

Parsing rules:
- **Scenario template** — look for `with the <name> scenario` or `scenario=<name>` (default: `auto-claim-triage`)
- **Customer name** — look for `for <Name>` or `customer=<Name>` (default: derived from scenario)
- **Tenant alias** — look for `tenant=<alias>` or `in <alias>`, default to `~/.azure-tenants/index.json` `default_alias`
- **AZD env** — look for `env=<name>`, default `dev`
- **Region** — look for `region=<name>` or `in <region>`, default `westus3`. On a quota failure the F-03 fallback follows the [region fallback policy](#region-fallback-policy): never outside a declared SPEC § 12 residency, never automatic for a production-bound pilot
- **Workspace dir** — derived from `<customer-slug>-<scenario>`, written to `~/Repos/<slug>/` if not specified

**A demo brief needs no skill names, flags or profiles.** For example: *"Tomorrow
I'm showing HR an assistant on our 5 policies; I want to open it from my laptop
and see the sources."* Pass the sentence to `threadlight-design` as it is:

- Design Step 1a gathers the customer context from Work IQ (the `workiq` MCP
  server) when the brief names a customer or a process, asks only what is still
  missing and records the rest as defaults. "skip Work IQ" in the brief, or
  `workiq: skip` below, turns it off.
- Design applies its *Demo brief defaults*: `deployment_target: demo-sandbox`,
  a web chat declared in SPEC § 8 as a default, synthetic data, no gateway.
  Deploy keeps its default `--profile fast-poc` (public endpoints; the chat
  page is reachable from the IP allow-list set to the SE's laptop IP).
- Use `--profile private`, an API-only, voice, Teams or email channel, or
  Citadel only when the brief asks for them (or the structured fields below
  set them).
- An existing Foundry project named in the brief or given by the SE (and its
  model deployment, and an AI Search service) is reused by default: design
  writes it to SPEC § 11f `existing_foundry_project` / `existing_model_deployment`
  / `existing_search_service` and deploy references it instead of creating one
  (Fast-PoC profile only).

### Structured (power-user override)

```
Use threadlight-auto with:
  scenario: auto-claim-triage
  customer: Contoso Mutual
  tenant: acme
  env: dev
  region: westus3
  workspace: ~/Repos/contoso-claim-triage
  # Optional; each one overrides a design default (omit to keep it):
  mode: full                     # full | fast-poc
  channel: teams                 # web | voice | teams | email | api-only | none
  network: private-required      # public | private-required  (deploy --profile private)
  foundry_project: /subscriptions/<id>/resourceGroups/<rg>/providers/Microsoft.CognitiveServices/accounts/<account>/projects/<project>
                                 # reuse it (SPEC § 11f existing_foundry_project); none: a new project
  model_deployment: gpt-6-luna   # its deployment to use (existing_model_deployment; needed with foundry_project)
  search_service: /subscriptions/<id>/resourceGroups/<rg>/providers/Microsoft.Search/searchServices/<name>
  gateway: citadel               # none | citadel
  workiq: skip                   # auto (default) | skip
```

The optional fields are passed to `threadlight-design` as provided answers
(source `provided` in SPEC § 13); they are never asked again.

### Kratos-export entry path (start from an exported bundle)

`threadlight-auto` has a **second entry path** alongside the freeform/structured
"from-scratch" flow above: starting from a **Kratos-exported project**. It is
selected automatically when the workspace already contains a Kratos export
(`src/hosted-agent/` **and** `use-cases/<x>/` — see
[`docs/KRATOS-BRIDGE.md`](../../docs/KRATOS-BRIDGE.md)), or explicitly:

```
Use threadlight-auto with:
  mode: kratos-export
  workspace: ~/Repos/wealth-management-agent   # unzipped <use-case>-foundry-agent.zip
  tenant: acme
  env: wealth-management-prod
```

In this mode the orchestrator **does not run Design (stage 1)** and **does not
regenerate runtime files in Deploy (stage 3)** — Kratos already shipped a
deployable project. The chain becomes:

```
Stage 0 Preflight
  → (deploy: enrich/validate only + backfill evals/ — threadlight-deploy Kratos-export mode)
  → azd up (if not already deployed)
  → Safe-check (post-deploy, accepts trimmed infra)
  → Cost-projection (discover from export infra/)
  → Invoke
  → Production-ready (advisory; trimmed infra = informational)
```

The skills root resolves to `use-cases/<x>/skills/` for every stage. Optional
extension skills (`threadlight-hitl-patterns`, `threadlight-event-triggers`,
`threadlight-workspace-ui`, `threadlight-citadel-spoke`) run on demand, writing
next to the existing use-case skills.

## Stage 0 — Preflight

**Always runs** as the bootstrap preflight. Checks:

1. Tenant + subscription match `~/.azure-tenants/index.json` for the alias (threadlight-tenant-isolation rule 4a)
2. Tool versions: `az ≥ 2.86`, `azd ≥ 1.25.4`, `bicep ≥ 0.43`, `uv ≥ 0.7`, `node ≥ 22`, `python ≥ 3.12`
3. `azd ai agent` extension installed in the alias's `AZD_CONFIG_DIR`
4. The `../threadlight-design/references/runtime-policy.json` dependency must
   **always be readable**. If `threadlight-design` is not installed/enabled,
   **HARD STOP** and tell the operator to install or enable it — never fall
   back to a remembered default. Selector validation then depends on the input
   path:
   - **Resume / hand-crafted path (complete foundation):** when `specs/foundation.md` exists,
     validate the record using the **same complete-foundation rules as Deploy
     Runtime-policy pre-flight step 5**. The tuple must be compatible; a
     concrete `policy_route` must exactly match its declared selectors and be
     the first matching route for the current signals; and
     `explicit-supported-choice` requires operator provenance
     `source: provided`, no active `blocked_when` signals, and an empty
     `unresolved_signals` list (`requires_resolved_signals`). If Foundation
     exists but SPEC § 11e is **not yet present** because Design stopped between
     those writes, **do not hard-stop or reject** the resume: validate the
     Foundation internally using `runtime_shape` plus its capability signals,
     and **defer only the mirror cross-check** until Design resumes or Deploy
     runs after SPEC exists. A **legacy
     foundation.md** that is missing `protocol`,
     `policy_route`, or `capability_signals` is not complete: do not reject or
     default it in Stage 0; **defer migration and final validation to Stage 3
     Deploy** (Runtime-policy pre-flight steps 2–3).
   - **Greenfield path:** `specs/foundation.md` does not exist yet; Stage 1
     Design creates it. Do not hard-stop in Stage 0. **Defer** selector
     resolution to Design and enforce validation again at Stage 3 Deploy.
   - **Kratos-export mode:** **skip foundation/selector validation** because
     the exported runtime is preserved verbatim and deploy Phase 2 is skipped;
     only the unconditional policy-dependency readability check above applies.
   `threadlight-auto` owns **no separate framework or protocol default**.
5. Official companion skills: run `python3 ../_shared/official_skills.py`
   (offline; it reads `copilot skill list --json`). If this session loads
   plugins with `copilot --plugin-dir DIR`, forward the same directories
   (`--plugin-dir DIR`, repeatable, or `THREADLIGHT_PLUGIN_DIRS`); without them
   the listing omits those plugins and reports false MISSING/DRIFT. It compares the installed
   official skills with the pinned `azure@azure-skills` release. This check
   **does not stop** the pilot: show each MISSING, DRIFT or ORDER line verbatim,
   including its fix and Threadlight fallback, and continue. ORDER means the
   official plugins, or personal skills and other plugins listed earlier,
   use Copilot's skill-description budget, so threadlight-* skills are not
   described to the model; tell the user to reinstall the named plugins after
   threadlight-skills (or disable unused ones). The presenter
   deploy handoff still stops on drift as `docs/presenter-ready.md` describes.
   Exit 0 records `official_skills: "ok"` and exit 1 records `"degraded"`. If
   the `copilot` CLI is unavailable or cannot list skills, the check exits 2
   with an `UNCHECKED:` line: record `official_skills: "unchecked"`.
6. Writes `.threadlight/preflight-passed.json` with
   `foundation_sha256: <sha256>` when Foundation exists, or
   `foundation_sha256: null` before it exists, plus
   `official_skills: "ok" | "degraded" | "unchecked"`. The marker has 24h maximum
   validity, but Foundation creation, editing, or removal invalidates it
   immediately.

**Executable probes, before anything is created.** `references/preflight.py`
(run by `--run` while the deployment does not exist yet, or on its own with
`python3 references/preflight.py --workspace <pilot> --region <region>`) is
read-only and prints one fix line per gap; any blocking gap stops `--run`:

| Probe | Checks | Fix line, for example |
|---|---|---|
| `cli` | the tool versions of item 2 and the `azure.ai.agents` azd extension | `az upgrade`, `azd extension install azure.ai.agents` |
| `signin` | `az account show`, `azd auth login --check-status`, the expected subscription (`--subscription` or azd env) | `az login --tenant <id>`, `az account set --subscription <id>` |
| `model_quota` | free quota for the model and SKU in the region (`az cognitiveservices usage list`) against `AZURE_AI_MODEL_CAPACITY` | another region within the [region fallback policy](#region-fallback-policy), or a lower capacity |
| `aca_capacity` | the region offers Container Apps and no earlier deployment in the resource group failed with `ManagedEnvironmentCapacityHeavyUsageError` (F-24), for every profile; `THREADLIGHT_ACA_CAPACITY_PROBE=off` skips it (`create` stays in the private profile's preprovision hook) | `--region <region>`, or `azd env set ACA_LOCATION <region>` where the template supports it |
| `roles` | Owner, or Contributor plus User Access Administrator (or Role Based Access Control Administrator), on the subscription | the `az role assignment create` an Owner runs |
| `packages` | the configured pip index (`PIP_INDEX_URL`, `UV_DEFAULT_INDEX`, `UV_INDEX_URL`, pip config, else public PyPI) answers | when public PyPI fails, `export PIP_INDEX_URL=… UV_DEFAULT_INDEX=…` with the proxy in `THREADLIGHT_PYPI_PROXY` (checked, never used as a default) |
| `docker` | only when `azure.yaml` builds an image locally; the default `remoteBuild: true` needs no Docker | start Docker, or set `remoteBuild: true` |

A region or model not known yet is reported as `?` (not checked), not as a gap.
Results go to `.threadlight/preflight-probes.json`; a passing report is reused for
an hour while its inputs (region, model, subscription, skips, probe variables)
are unchanged.

> **🛑 HARD STOP #1 — Tenant assertion failure.** If tenant verification fails (wrong
> tenant or wrong subscription active), `threadlight-auto` STOPS IMMEDIATELY. No
> auto-recovery. Money is about to be spent in the wrong place — operator must
> fix isolation before retrying.

> **Runtime-policy contract.** `threadlight-design` and `threadlight-deploy`
> both inherit `../threadlight-design/references/runtime-policy.json`.
> `threadlight-auto` never invents a competing default. A missing/unavailable
> `threadlight-design` dependency is a Stage-0 hard stop; greenfield selector
> validation begins after Design creates the foundation, Kratos-export mode
> preserves its supplied runtime, and Deploy remains the final policy gate.
> Canonical default tuple: `microsoft-copilot-sdk` + `agent` + `invocations` (`policy_route: default-agent`).

## Open the Lifecycle Canvas (bootstrap)

When the host offers the plugin's `threadlight-lifecycle` canvas (GitHub
Copilot App with Canvas/extensions enabled), open it once, before the first
`--run`: call `open_canvas` with `canvasId: "threadlight-lifecycle"` (for
example `instanceId: "threadlight-lifecycle"`, no input). It reads only the
workspace artifacts and `.threadlight/auto-next.json`, follows every `--run`
call live (no refresh needed) and shows what runs now, the one blocker, the time
to the first answer and an **Open the demo** link once the azd env has
`WORKSPACE_FQDN`. It never runs anything: its buttons send a request to chat,
which you confirm as usual. If the host has no such canvas, or opening it fails,
keep going in chat: the STATUS line carries the same facts. Do not retry, and
never block the run on it.

## Run to the end — `orchestrator.py --run`

One command drives design → deploy → check → demo link. Stages are skills you
run, so `--run` hands you one stage at a time and you **keep calling it until it
says `STATUS: done` or `blocked at`**:

```
python3 <threadlight-skills>/skills/threadlight-auto/references/orchestrator.py \
  --workspace <pilot> --run --region <region>
```

Every call prints exactly one status line (the preflight lines come first when
probes ran) and writes the plan plus a `run` block to
`.threadlight/auto-next.json`:

| Status line | Exit | What you do |
|---|---|---|
| `STATUS: waiting on <stage> \| next step: <skill>: <what> ; then …` | 3 | Run that skill (`run.skill`, `run.do`). When `run.complete_with` is set (`deploy`, `governed_actions_gate`, `governance_probe`), run it after the skill succeeds, for example `orchestrator.py --complete-stage deploy --run`: for `deploy` it records the deploy time `cost_projection` compares with (`cost_projection.last_deploy_at` in `.threadlight/auto-state.json`; the generated postdeploy hook also sets `AZURE_LAST_DEPLOY_AT`), and when governed the attempt record. Then call `--run` again (`run.then` is the exact command). |
| `STATUS: blocked at <stage> \| next step: <fix>` | 1 | Show the fix line to the SE, apply it, call `--run` again. A preflight gap prints one `✗ <probe>: … → fix: …` line per gap. |
| `STATUS: done \| demo: https://<WORKSPACE_FQDN>/` | 0 | Give the closing report below. |

`| demo: <url>` is appended to every status line as soon as the azd env has
`WORKSPACE_FQDN`, so the SE can open the chat while checks still run. The demo
link comes right after `deploy` (and `safe_check`), before the advisory stages
(`cost_projection`, `agentops`, `evals`, `redteam`).

- **Fast first answer.** Deploy reuses the Foundry project, model deployment
  and AI Search the brief names or the SE gives (SPEC § 11f `existing_*`,
  threadlight-deploy generate-only), so `azd up` does not create a new account,
  project or model. Right after `azd up`, ask one demo question
  (`azd ai agent invoke <agent> "<question>"`, the warm-up) and record it:
  `orchestrator.py --workspace <pilot> --run --first-answer invoke` (or
  `--first-answer demo-check` for an answer seen in the chat page;
  `python scripts/demo_check.py --orchestrator <threadlight-skills>/skills/threadlight-auto/references/orchestrator.py`
  in the generated pilot records it itself when its check passes).
- **Timing.** Every `--run` updates `.threadlight/auto-timing.json`: when the
  run started, each handed-off stage's `started_at` (first handoff) and
  `ended_at` (the first `--run` that finds its evidence passing), the preflight
  probes, `demo_link_at`, `first_answer` (the first `--first-answer`, otherwise
  the invoke evidence) and `time_to_first_answer_seconds`. The done status adds
  `| first answer after <m>m <s>s`. It is the before/after measure of a live
  run; it does not prove a speed-up by itself.

- **Resume.** A dropped session needs nothing special: call `--run` again. Each
  call replans from the artifacts on disk (`.threadlight/auto-state.json`, the
  preflight marker, SPEC hashes, azd env, manifests). A deployment whose azd env
  has `AGENT_FQDN` is skipped, so nothing is provisioned again; the preflight
  probes are not re-run once the deployment exists. An interrupted deploy is
  retried with `azd up` in the **same** azd env. With selected governance
  bindings, `--run` records the attempt start itself (do not also call
  `--start-stage deploy`), and an interrupted attempt is retried as the gates
  require.
- **No progress.** When the same stage has been handed off
  `MAX_HANDOFFS` (3) times and its evidence still does not pass, the status is
  `blocked at <stage>` with the reason; fix it and call
  `--run --retry-stage <stage>`.
- **Expert path kept.** `--dry-run`, `--commit`, `--start-stage` /
  `--complete-stage` and calling single skills directly work as before.
  `--skip-preflight` skips every probe and `--skip-probe <name>` (repeatable)
  one of them; `--region`, `--model` and `--subscription` override what the
  preflight reads from the azd env and `infra/main.parameters.json`.

## Resumption — read `.threadlight/auto-state.json` first

`.threadlight/auto-state.json` is owned by the `threadlight-auto` guidance
contract. The Python planner (`references/orchestrator.py`) reads it (if
present) to compute which stages are already done; it does **not** write or
migrate that file. With `--commit`, the planner writes
`.threadlight/auto-next.json` for the coding agent instead. Stages are skipped
when ALL conditions hold:

| Stage | Skip when |
|---|---|
| Preflight | `.threadlight/preflight-passed.json` exists AND is `< 24 h` old AND its `foundation_sha256` matches the current Foundation (including `null` while absent) |
| Design | `specs/SPEC.md` exists AND `sha256(SPEC.md) == auto-state.json[design].artifact_hash` AND no `[NEEDS CLARIFICATION:` markers |
| Local-test | `specs/SPEC.md` exists AND `src/agent/container.py` runs locally (optional stage; skipped on freshness if SPEC unchanged) |
| Deploy | `azure.yaml` + `infra/main.bicep` exist AND `azd env get-values \| grep -q AGENT_FQDN` AND first-listed agent `status: active` via `azd ai agent show` |
| Safe-check | `tests/postdeploy-manifest.json` has a fresh RFC3339 `checked_at` (`< 24 h` old) and valid JSON with `phase=post-deploy` and `gaps=[]`; `docs/safe-check-post.md` is optional human-readable evidence only |
| Cost-projection | SPEC § 12 `load_profile{}` is complete (all required keys filled, no `TBD` placeholders) AND `specs/cost-manifest.json.schema_version` starts with `1.` AND `generated_at > AZURE_LAST_DEPLOY_AT` (the planner trusts `specs/cost-manifest.json.generated_at` vs `AZURE_LAST_DEPLOY_AT`; `.threadlight/auto-state.json[cost_projection].passed_at` is recorded for audit/echo only and is not used as a skip gate). The deploy time comes from `cost_projection.last_deploy_at` (written by `--complete-stage deploy`, or by `--run` when the deploy handoff comes back done) or `AZURE_LAST_DEPLOY_AT` (set by the generated postdeploy hook). A demo sandbox's `load_profile{}` gets the wizard defaults without a question (`profile_source: wizard-defaults` in SPEC § 12); the questions are asked only for `customer-pilot`/`production-bound`, or when the SE asks for a cost projection (`--ask`) |
| Gateway trace (NET-502, only with a mandatory model gateway: SPEC § 11b hub with model traffic, or a private-profile `model_gateway`) | Runs after Invoke, before Evals. `evidence/gateway-trace.json` (`threadlight-gateway-trace/v1`) captured after the last deploy. The handoff runs `threadlight-production-ready` `scripts/collect_gateway_trace.py --from-azd --latest` (inputs: `APPLICATIONINSIGHTS_RESOURCE_ID`, `THREADLIGHT_GATEWAY_APPINSIGHTS` = the hub's App Insights, `THREADLIGHT_AGENT_ROLE` from `--list-roles`). A collected but uncorrelated trace does not stall the run: it is the NET-502 must-fix finding |
| Evals (Discover) | `specs/evals-manifest.json` has schema `threadlight-evals-manifest/v1`, a parseable `captured_at`, and a known verdict (`comprehensive` / `partial` / `offline-only` / `none`) captured `< 24 h` ago (re-runs when a fresh deploy/invoke cascades) |
| Red-team (Discover) | `specs/redteam-manifest.json` has schema `threadlight-redteam-manifest/v1`, a parseable `captured_at`, and a known verdict (`hardened` / `partial` / `vulnerable`) captured `< 24 h` ago |
| Govern (before deploy when selected) | `specs/governance-manifest.json` validates against the shared binding schema and exact current contract/source hashes |
| Governed-actions gate | Strict current `governance-ledger/v2` passes, and `.threadlight/governance-gate-state.json` matches the current manifest/package/deployment/ledger hashes |
| Governance probe (after deploy) | All selected bindings are enforce-mode/enforced with fresh exact-target receipts, zero unverified/bypassable coverage and no gaps |
| Sell (optional) | `docs/{seller-prep.md,demo-rehearsal.md}` exist |

If a stage's freshness check fails, that stage AND all downstream stages re-run
(Design change invalidates Deploy; Deploy change invalidates Safe-check; etc.).

The orchestrator's `--dry-run` mode prints the full skip/run decision tree without
invoking sub-skills.

## Sub-stages — what each one calls

Each stage invocation goes through the `Skill` tool. `threadlight-auto` reads each
sub-skill's closing report; if a report indicates failure, the smart-recovery table fires.

For MAF business runtimes, Local-test/Deploy/Invoke must carry the
[autonomous skill-read contract](../_shared/maf-skill-approval.md).
`approval_required` is an incomplete run, not success or malformed JSON to retry
blindly. Verify a real skill body/resource reached the model; catalog names,
business-tool success and a running host do not establish consumption.
Preserve scripts, business HITL and existing Kratos-export ownership.

| # | Stage | Invokes via Skill tool | Closing report we parse |
|---|---|---|---|
| 1 | Design | `threadlight-design` | `specs/SPEC.md` + `specs/manifest.json` + `AGENTS.md` + `skills/*` + `docs/{demo-deck,prep-guide}` — **skipped in Kratos-export mode** (the bundle is already designed) |
| 2 | Local-test (OPTIONAL) | `threadlight-local-test` | `src/agent/container.py` runs via Pattern 0; smoke test passes |
| 3 | Deploy | `threadlight-deploy` | `infra/main.bicep` + `azure.yaml` + `src/agent/{container.py,Dockerfile,pyproject.toml,.dockerignore}` + `.azure/<env>/` + `azd up` exits 0 + agent `status: active`. **In Kratos-export mode** `threadlight-deploy` runs enrich/validate only (no regen) + backfills `use-cases/<x>/evals/` |
| 4 | Safe-check (post-deploy) | `threadlight-safe-check` `phase=post-deploy` | `tests/postdeploy-manifest.json` (`checked_at`, `phase=post-deploy`, `gaps=[]`) + behavioral gates green; `docs/safe-check-post.md` is optional human-readable evidence |
| 5 | Cost-projection (**new**, advisory) | `threadlight-consumption-iq` (`scripts/consumption_iq.py run --all`) | `docs/cost-projection.md` + `specs/cost-manifest.json`. Exit 4 (load profile incomplete) → sets `cost-projection: needs-wizard` in state, surfaces wizard prompt to operator; does NOT block chain. Exit 3 (pricing unavailable, no fixture) → sets `cost-projection: degraded-no-pricing`, warns, continues. Exit 2 (missing prereq, e.g. no SPEC) → same as other missing-prereq cases. Reconciled actuals are an opt-in subphase of this stage — see [§ Reconciled actuals](#cost-projection-stage--optional-reconciled-actuals-subphase-opt-in). |
| 6 | Invoke | direct `azd ai agent invoke` ×2 | Both demo scenarios from `specs/SPEC.md § Demo Scenarios` succeed |
| 7 | Evals — Discover (blocking package gate) | `threadlight-evals` (`scripts/evals_check.py`) | `specs/evals-manifest.json` — offline batch (delegates to `microsoft-foundry`), Foundry Continuous Evaluation wiring on live threads, + A/B champion–challenger gate. Consumed by production-ready pillar 6 (EVAL-001..004). One executed Foundry eval run with a custom rubric is part of the mandatory full Foundry package: without it the run ends INCOMPLETE and blocks completion. Continuous evaluation is optional (Foundry evaluation rules are an extra). Optional extras (A/B gate, judge calibration) may still degrade to `not-verified`. The deploy stage already wrote `evals/azure.eval.yaml` with the held-out gate when the golden set has >= 50 rows (EVAL-107; fewer rows: `specs/deferred-steps.md` says so); a gate run whose judge got empty TOOL_CALLS is INVALID (`eval_yaml.py validity`), not failed. |
| 8 | Red-team — Discover (advisory) | `threadlight-redteam` (`scripts/redteam_check.py`) | `docs/redteam-report.md` + `specs/redteam-manifest.json` — AI Red Teaming Agent adversarial scan (jailbreak / prompt-injection / exfiltration / harmful-content). Mapped to production-ready pillar 7 (SAFE-101..106). Advisory — never blocks. |
| before 3 | Govern + mandatory governed-actions gate (when selected) | `threadlight-govern`, `threadlight-governed-actions` | Current binding inventory + strictly validated pre-deploy ledger. Blocks deploy until satisfied. |
| after 3 | Governance probe (when selected) | `threadlight-safe-check` explicit collector | Current exact binding evidence at `specs/governance-manifest.json`. Blocks all subsequent stages until satisfied; no business-action probing. |
| 10 | Production-ready (OPTIONAL, advisory) | `threadlight-production-ready` (file-path CLI) | `docs/production-readiness-report.md` + `tests/production-readiness-manifest.json` — its scorecard never blocks, but it forces `not_ready` when the full Foundry package is INCOMPLETE. Run when the customer asked for a paved-path / architecture-review artifact alongside the demo. Skip for pure throwaway demos. |
| 11 | Sell (OPTIONAL) | `threadlight-design` regenerates seller-prep | `docs/{seller-prep.md,demo-rehearsal.md}` |

### Cost-projection stage — optional reconciled-actuals subphase (opt-in)

`threadlight-consumption-iq` can also reconcile the **forecast** against
**observed Azure cost actuals** (`actuals` → `reconcile`, or the combined
`run --all --with-actuals`). In `threadlight-auto` that capability is an
**optional subphase of the existing `cost_projection` stage** — it is
**not a new stage**. `STAGES`, `.threadlight/auto-state.json`'s stage keys, and
the resumption table are unchanged; there is no `cost_actuals` stage to resume
from, and nothing about resumability keys off actuals.

**1 — Projection runs unchanged; a malformed actuals request cannot silently
take it down with it.** When the operator has not asked for actuals, Stage 5
always executes exactly `scripts/consumption_iq.py run --all` as it does
today, and always produces `docs/cost-projection.md` +
`specs/cost-manifest.json`; the projection's own exit semantics (2 / 3 / 4
above) are untouched. `consumption_iq.py`'s `_resolve_scope_or_exit` validates
every `--with-actuals` precondition — the `--pre-deploy` / `--pre-sales`
conflicts, `--start` / `--end`, `--subscription`, `--resource-group` —
**before it runs the projection at all**, so one malformed combined
invocation produces exit 2 for the whole process and writes no cost-projection artefacts
on that call. `threadlight-auto` never claims `--with-actuals`
simply "can't defer" the projection: it prevalidates every precondition
itself first (rule 3, below) so it never hands the CLI a combined command it
expects to fail; if a combined invocation still produces exit 2 despite that,
`threadlight-auto` immediately re-issues the plain `run --all` (no
`--with-actuals`) so the pilot is never left without a projection because of
an actuals-argument problem.

**2 — The default run never collects actuals.** On a **first-time** deploy —
and on every run where the operator did not ask for actuals — `threadlight-auto`
runs projection only. This is not caution for its own sake: Azure **Cost
Management** usage data refreshes on its own cadence (roughly every 4 hours,
daily granularity, and a window only settles after the fact), so a pilot
deployed minutes ago cannot have a mature window to reconcile against. The rule
is therefore mechanical: **do not poll**, do not sleep, do not retry in a
loop, and never hold Invoke behind billing ingestion. If numbers are not there
yet, the operator re-runs the subphase later — the chain moves on now.

**3 — Actuals run only on an explicit, scoped request, prevalidated before the
flag is ever appended.** Append `--with-actuals` only when **all** of these
hold on a **resumed, mature** pilot:

| Precondition | How it is satisfied |
|---|---|
| The operator explicitly asked for reconciled actuals on this run | Stated in the prompt (e.g. "reconcile last month's actuals"); never inferred from a deploy |
| A **settled** cost window | Operator supplies or approves `--start` / `--end` (`YYYY-MM-DD`, `--end` exclusive) over a closed period. **Never guess** dates and never widen a window on the operator's behalf |
| Scope | `--subscription` / `--resource-group` derived from the active `azd env` (`azd env get-values`) and asserted against `az account show` before the first query |
| Tenant isolation | Per-tenant `AZURE_CONFIG_DIR` / `AZD_CONFIG_DIR` active and the tenant + subscription assertion green (Stage 0 rules apply — a mismatch is the usual HARD STOP, not an actuals warning) |
| Optional evidence | `--monitor-resource-id` / `--workspace-resource-id` (full ARM resource IDs) only when the operator supplied them; absent, token/interaction rows degrade to `not-verified` and the run still proceeds |

`threadlight-auto` runs this table's checks **before** ever writing
`--with-actuals` onto the command line — this is the CLI-side prevalidation
rule 1 depends on. If any required argument is missing or unverifiable,
**skip the subphase** and issue the plain `run --all` for this run instead,
telling the operator exactly what to supply. Never assemble a partial or
guessed command; a malformed invocation both spends RBAC and money against the
wrong scope and, per rule 1, would block that call's own projection.

Read-only throughout — `Cost Management Reader`, `Monitoring Reader`,
`Log Analytics Reader`. Nothing is provisioned, mutated, or torn down.

**4 — An explicit actuals request still runs the subphase when the
projection stage itself is skipped.** The Resumption table's Cost-projection
skip rule decides only whether Stage 5 needs to **re-run**
`scripts/consumption_iq.py run --all` to refresh a stale
`specs/cost-manifest.json` — it says nothing about the actuals subphase, and
it must never be read as one. On a **resumed** run where `specs/cost-manifest.json.generated_at > AZURE_LAST_DEPLOY_AT` makes the orchestrator's `_check_cost_projection` return `skip`. `.threadlight/auto-state.json[cost_projection].passed_at` is recorded for auditing/echo purposes only and is not consulted by the planner to decide skip/run. If the operator has explicitly asked for actuals under rule 3, `threadlight-auto` still runs the actuals subphase as described below,
`threadlight-auto` still runs the subphase — it just does so with
`scripts/consumption_iq.py actuals ...` followed by
`scripts/consumption_iq.py reconcile` (both read-only, reusing the existing,
already-fresh `specs/cost-manifest.json` as `reconcile`'s default
`--forecast`) instead of `run --all --with-actuals`, because there is
nothing left to re-project. A skipped projection is never a reason to skip an
explicitly requested reconciliation, and an explicit reconciliation request
is never a reason to force a fresh forecast nobody asked for.

**5 — Exit semantics of the subphase (all advisory).** Every outcome is recorded
inside the existing `cost_projection` stage entry of
`.threadlight/auto-state.json` — no new stage key is introduced, and none of
these values change a skip/run decision on a later resume.

| Exit | Meaning | What `threadlight-auto` records | Chain |
|---|---|---|---|
| **exit 0** | Reconciliation verified | `cost-reconciliation: pass` | continue |
| **exit 3** | A cost source could not be collected/published | `cost-reconciliation: degraded-source` + the warning verbatim | continue |
| **exit 5** | Reconciliation is `not-verified` (typically an immature window) | `cost-reconciliation: not-verified` | continue |

Exit 5 is **advisory** and is always returned **after** every artefact is
**already written** (`specs/cost-actuals-manifest.json`,
`specs/cost-reconciliation-manifest.json`, the reconciliation report), so the
evidence needed to close the gap is on disk regardless of the verdict. In every
case the orchestrator continues to **Invoke → Evals → Red-team → Govern** and
the closing report carries the recorded status. A degraded or `not-verified`
reconciliation is a fact to report, never a reason to stop, retry, or wait.

**Exit 3 must be disambiguated by the exact stderr prefix, never assumed from
the exit code alone.** `run --all --with-actuals` is one process: an exit 3 it
returns can come from the **projection** step or from the **actuals /
reconcile** step, and the two are never conflated into the same state:

| stderr prefix (verbatim) | Step | State recorded |
|---|---|---|
| `pricing unavailable: ...` | Projection — Azure-pricing MCP unreachable, no fixture | `cost-projection: degraded-no-pricing` (Sub-stages row 5) |
| `cost evidence unavailable: ...` | Actuals — a mandatory Cost Management / Monitor / Log Analytics source could not be collected | `cost-reconciliation: degraded-source` |
| `cost evidence unusable: ...` | Actuals — evidence was collected but failed shape/consistency checks | `cost-reconciliation: degraded-source` |
| `token evidence unusable: ...` | Actuals — token/interaction metrics were collected but unusable | `cost-reconciliation: degraded-source` |
| `cost history conflict: ...` | Reconcile — the local cost-history snapshot disagrees with a newly observed value | `cost-reconciliation: degraded-source` |
| `artefact rejected before publication: ...` | Emit — an artefact failed validation before it was written | `cost-reconciliation: degraded-source` |
| `I/O failure: ...` | Either step | Read the surrounding output to tell which step failed; never default it to one bucket |

Every row except the first is a reconciliation-side failure and is recorded
under `cost-reconciliation`, never under `cost-projection` — by the time any
of them can fire, the projection has already succeeded and its own artefacts
are already on disk. The first row is the reverse: it is a projection-side
failure and is never recorded as a reconciliation status, even though it can
surface inside the same `run --all --with-actuals` invocation.

**6 — The API shape is proven, the run is still opt-in.** The Cost Management /
Monitor / Log Analytics parsing was probed read-only against a real isolated
demo subscription (`../threadlight-consumption-iq/references/live-actuals-probe.md`,
sanitized result in
`../threadlight-consumption-iq/references/fixtures/sample-cost-actuals/live-shape.json`),
so this path is not speculative. It stays opt-in for the reasons above — cost,
RBAC breadth, and pilot maturity — not because the shape is in doubt.

### Per-stage HARD STOPs (in addition to global tenant + quota)

| Stage | HARD STOP signature | Why no auto-recover |
|---|---|---|
| Preflight | `../threadlight-design/references/runtime-policy.json` unreadable (`threadlight-design` not installed/enabled) | Cross-skill contract missing — install/enable `threadlight-design`, never fall back to a remembered default |
| Design | `[NEEDS CLARIFICATION:` markers remain in `specs/SPEC.md` after design | Spec is ambiguous; agent should not guess on operator's behalf |
| Deploy | `az bicep build` exits non-zero with a real syntax error (not just warnings) | Bicep malformed; would fail in ARM validate anyway |
| Deploy | `az deployment sub validate` returns `ValidationError` other than `InsufficientQuota` | Resource shape / RBAC scope / API version error — needs operator review |

## Smart-recovery table — auto-retry these failures

These are the 3 most common deploy failures we see in from-scratch runs (also
covered in [`threadlight-deploy` § Deploy-time failure-mode index](../threadlight-deploy/SKILL.md#deploy-time-failure-mode-index-signature--action)).
`threadlight-auto` retries each ONCE, then HARD STOPs if recovery fails.

| Signature | Recovery | Retry limit | Logged to |
|---|---|---|---|
| `azd provision` → `InsufficientQuota for "gpt-5.4-mini"` (F-03) | Read the [region fallback policy](#region-fallback-policy) first: `deployment_target` `production-bound` or undeclared → HARD STOP and ask; `residency` declared in SPEC § 12 → probe only that geography's regions; `demo-sandbox` / `customer-pilot` without residency → probe `westus3`, `eastus2`, `northcentralus`. Probe via `az cognitiveservices usage list`. Pick first with `currentValue < limit - 30`; none → HARD STOP. Async-delete partial RG (`az group delete --no-wait`). Re-write `specs/SPEC.md § Region`. Set `azd env set AZURE_LOCATION <new>`. Record a `recovery_events` entry with the policy inputs. Retry `azd provision`. | 1 | `docs/auto-run.md` |
| `azd provision` → `[ImageError]` on ACA app first revision (F-05) | Wait 90 s (RBAC propagation). Verify ACA UAMI has AcrPull on ACR via `az role assignment list`. Retry `azd provision`. | 1 | `docs/auto-run.md` |
| `azd deploy <agent>` → `[ImageError] Failed to pull container image` (Foundry project MI side, F-06) | Pull project MI principal_id from Foundry account. Verify `AcrPull` on ACR. If missing, `az role assignment create`. Wait 60 s. Retry `azd deploy <agent>`. | 1 | `docs/auto-run.md` |

### Region fallback policy

A region change is proportionate to the project, never the same for all of them
(F-03 here; the Container Apps environment fallback, deploy failure mode F-24,
uses the same rule in the generated `hooks/aca-region.sh`, which runs before every
provision in both profiles and moves only the environment through `ACA_LOCATION`).
F-24 has two signals: the create fails with `ManagedEnvironmentCapacityHeavyUsageError`
([Learn](https://learn.microsoft.com/azure/container-apps/troubleshoot-environment-capacity):
"Try another supported region" when residency allows, or retry later), or the
create is accepted and the environment stays in a non-terminal state such as
`Updating` past `THREADLIGHT_ACA_STUCK_MINUTES` (default 15; observed in the
2026-12-15 live run, not documented). The preflight `aca_capacity` probe reports
both, and `--run` applies the fallback automatically for `demo-sandbox` and
`customer-pilot` (it runs `hooks/aca-region.sh` and re-hands deploy), and stops
with the question for `production-bound` or an undeclared target. The fix line
stays inside the declared residency. Expert path unchanged:
`THREADLIGHT_ACA_CAPACITY_PROBE=off`, or `azd env set ACA_LOCATION <region>` yourself.

| Input (authority order) | Value | Fallback |
|---|---|---|
| `deployment_target`: SPEC § 11f, else `specs/deployment-posture.md` | `demo-sandbox`, `customer-pilot` | automatic; recorded, not asked |
| | `production-bound`, or not declared | HARD STOP: ask the operator which region, or to wait and retry |
| `residency`: SPEC § 12 | `EU` | only EU/EFTA regions (the [EU Data Boundary](https://learn.microsoft.com/privacy/eudb/eu-data-boundary-learn) covers EU and EFTA countries): `swedencentral`, `germanywestcentral`, `francecentral`, `italynorth`, `polandcentral`, `spaincentral`, `northeurope`, `westeurope`, `norwayeast`, `switzerlandnorth` |
| | `UK` / `US` / `India` | only that country's regions (`uksouth`, `ukwest` / `westus3`, `eastus2`, `northcentralus`, … / `centralindia`, `southindia`) |
| | `multi-region` | only the regions SPEC § 12 names |
| | not declared | the default order `westus3` → `eastus2` → `northcentralus` |

Each automatic move appends a `recovery_events` entry (signature, old and new
region, `deployment_target`, `residency`) to `.threadlight/auto-state.json` and
`docs/auto-run.md`. Quota and model availability differ per region: the probe
decides, the table only limits where it looks.

### Signatures we surface as HARD STOPs (no auto-fix attempt)

| Signature | Why no auto-recover | Pointer |
|---|---|---|
| `azd deploy <agent>` 404 with double-slash URL (F-16) | The Bicep `foundry-account.bicep` is outputting the bare account endpoint instead of project-scoped form. `threadlight-auto` can't safely auto-patch operator infra. | [threadlight-deploy § F-16](../threadlight-deploy/SKILL.md#deploy-time-failure-mode-index-signature--action) |
| Agent invoke returns `session_not_ready` after 60 s, `status=active` (F-21) | `main.py` uses sync `DefaultAzureCredential`. `threadlight-auto` can't safely auto-edit operator code. | [threadlight-deploy § F-21](../threadlight-deploy/SKILL.md#deploy-time-failure-mode-index-signature--action) |
| Foundry `403 preview_feature_required` on agent invoke (F-23 — new from threadlight CI run #1) | Region / SKU now requires `Foundry-Features: HostedAgents=V1Preview` header on session-create. Operator-side header injection needed. | [threadlight-deploy § F-23](../threadlight-deploy/SKILL.md#deploy-time-failure-mode-index-signature--action) |

## Closing report

After Invoke completes (or after early termination), `threadlight-auto` emits a one-shot summary:

When a chat workspace was generated, the summary gives its URL (`https://` +
`azd env get-value WORKSPACE_FQDN`) and points to DEPLOY.md *How to demo it*;
otherwise it names the declared channel. It always repeats the SPEC § 13
Customer context report: Work IQ status, facts taken from Work IQ, questions
asked and defaults applied.

For a validated pilot, include the optional runtime-comparison offer above if it
has not already been addressed in Local Test. State whether it was not run,
blocked, or evaluated; never imply that smoke success approved a cheaper model.
Early termination is a blocker handoff, not an optimization result.

```
✅ threadlight-auto complete — Contoso Mutual auto-claim triage pilot

Workspace:    ~/Repos/contoso-claim-triage
Tenant:       acme (<tenant-guid>)
Subscription: MCAPS-Subscription-Acme-1 (<sub-guid>)
RG:           rg-contoso-claim-triage-dev-westus3
Agent:        contoso-claim-triage-agent v1 (status: active)
Endpoint:     https://aif-xxx.services.ai.azure.com/api/projects/proj-xxx
Demo:         https://<WORKSPACE_FQDN>/  (DEPLOY.md "How to demo it": allow-list, warm-up, question, sources)

Customer context (SPEC § 13):
  Work IQ: used, 4 facts confirmed (2 document, 1 meeting, 1 mail)
  asked: 2 questions   defaulted: channel, network, data, model path

Stage wallclock:
  Stage 0 preflight       0m 32s
  Design                  6m 12s   (SPEC.md + manifest.json + AGENTS.md)
  Deploy                 18m 41s   (azd up; 1 region-fallback retry)
  Safe-check post-deploy  1m 17s   (all gates green)
  Invoke                  1m 28s   (2/2 demo scenarios passed)
  TOTAL                 ~28 min

Demo scenarios run:
  1. Rear-end FNOL    ✅ in-force, low fraud, $3.9k estimate
  2. Parked-vehicle   ✅ in-force, PII masked, $2.3k estimate

Production-ready scorecard:
  ⚠️  Not run (skip flag set / opt-in only).
  To run: cp ../threadlight-skills/skills/threadlight-production-ready/scripts/production_ready.py tests/
          python tests/production_ready.py
  Output: docs/production-readiness-report.md + tests/production-readiness-manifest.json
  Soft-advisory only — never blocks the pilot; produces the customer-review
  artifact that turns a demo into a hand-off package.

Auto-recovery events:
  [1] InsufficientQuota in swedencentral → switched to germanywestcentral (demo-sandbox, residency EU)
  (full log in docs/auto-run.md)

Next steps:
  - Tear down: python scripts/teardown.py (dry run), then --yes (ordered, purges, verifies); azd down -e dev --purge --force still works
  - Iterate: edit specs/SPEC.md and re-run threadlight-auto (will skip fresh stages)
```

## When to use vs. NOT use

| Use threadlight-auto | DO NOT use threadlight-auto |
|---|---|
| First-time SE; doesn't yet know the per-skill chain | You want fine-grained control over each stage (use `threadlight-*` directly) |
| Demo: working pilot end-to-end in one Copilot session | You're iterating on a single stage (just call that skill directly) |
| Resuming a failed deploy and want to skip earlier stages | Production CI/CD — this is a pilot driver, not a production pipeline orchestrator |
| Customer demo where the operator just picks a scenario template | You need a skill that isn't on the orchestrator's list (e.g. `threadlight-hitl-patterns`) |

## References

- `references/orchestrator.py` — Python state machine (`--run` to drive the pipeline to the end, `--dry-run` for the decision tree, `--state-file <path>` to override default)
- `references/preflight.py` — executable Stage 0 probes with one fix line per gap (`--skip-probe <name>`)
- `references/state-schema.md` — `.threadlight/auto-state.json` shape
- `references/scenarios/auto-claim-triage.md` — canned template (3-tool insurance triage)
- `references/scenarios/credit-memo.md` — canned template (multi-business-SKILL credit memo)
- `references/scenarios/prior-auth-healthcare.md` — canned template (healthcare prior-auth)
- Cross-refs:
  - `threadlight-deploy` SKILL § Deploy-time failure-mode index F-01..F-22 (smart-recovery table cribs from here)
  - `threadlight-safe-check` SKILL `phase=post-deploy` (invoked at Safe-check stage)
  - `threadlight-tenant-isolation` SKILL (Stage 0 HARD STOP enforcer)
