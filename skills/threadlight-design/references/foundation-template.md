# Foundation — Technical Decision Record (`specs/foundation.md`)

Template for the **Step 0 — Foundation** artifact. Locked **before** the SPEC is
written on the **from-scratch path**, so the spec is authored on decided ground
instead of silent defaults back-filled during generation.

> **Single source of truth for the pilot's technical foundations.**
> `threadlight-design` **Step 3 (Generate SpecKit)** reads this file and
> pre-populates SPEC **§ 7b** (model), **§ 11c** (tech stack), **§ 11e**
> (workflow model, i.e. `runtime_shape`), **§ 11f** (deployment posture), and
> **§ 12** (runtime / observability) from it — it does not re-decide.
> **`framework`, `protocol`, and `policy_route` are never pre-populated into a
> SPEC section** — `specs/foundation.md` stays their sole selector authority;
> SPEC only supplies `workflow_model` / capability signals used to confirm the
> resolved `policy_route` still matches. When this file is **absent**
> (older runs, or an operator who skipped Step 0), Step 3 behaves exactly as
> before: it applies documented defaults inline. **Kratos-export projects skip
> Step 0 entirely** — the bundle is already designed.

> **Runtime-policy authority.**
> [`runtime-policy.json`](runtime-policy.json) (sibling of this template) is
> the canonical selector contract for `framework`, `runtime_shape`,
> `protocol`, and `policy_route`. **Record the resolved `schema` +
> `policy_route` in `specs/foundation.md`** (see § 1 below) — do not emit a
> filesystem link back to this skill's `references/` folder into a customer
> project's `specs/foundation.md`; that path does not exist relative to the
> customer project and would be a broken link. This template records the
> chosen route; it does not invent a competing default table.
> Canonical default tuple: `microsoft-copilot-sdk` + `agent` + `invocations` (`policy_route: default-agent`).
> `github-copilot-sdk` (the retired package name) stays an accepted alias of
> `microsoft-copilot-sdk` (`framework_aliases` in `runtime-policy.json`) until
> existing pilots migrate; new specs write `microsoft-copilot-sdk`.

> **Fast-PoC mode.** Do not interview the operator. Fill every row with the
> **house default** below, set `source: defaulted-after-skip`, and have Step 3
> surface a one-line callout in SPEC § 12 (_"Foundation not collected; using
> house defaults — override in specs/foundation.md"_). Silent defaults stay
> auditable. **`capability_signals` is the one row that is not a blind
> default**: Fast-PoC may only collapse it straight to all four booleans
> `false` + `unresolved_signals: []` + `source: defaulted-after-skip` **after**
> its basic-scenario complexity triage positively confirms none of the four is
> needed. If that triage cannot confirm absence for even one signal, **escalate
> to Full mode** for that decision instead of silently defaulting it —
> Fast-PoC never guesses a capability signal false merely because it wasn't
> asked about.

> **Authority order** (drift mitigation): `specs/foundation.md` → the SPEC
> sections it pre-populates → `azd env` vars. On rerun, a decision changed in
> the SPEC that disagrees with this file is surfaced as a conflict, not
> silently overwritten.

---

## 0. Decision summary

| # | Decision | Choice | `source` | Pre-populates | Refined by |
|---|----------|--------|----------|---------------|-----------|
| 1 | Framework | `microsoft-copilot-sdk` | provided \| defaulted | selector authority — not duplicated in SPEC | `runtime-policy.json` route resolution |
| 2 | Runtime shape | `agent` | inferred \| defaulted | § 11e, § 12 | Step 2 trait matrix → confirm at Step 4 |
| 3 | Protocol | `invocations` | provided \| defaulted | selector authority — not duplicated in SPEC | `runtime-policy.json` route resolution |
| 4 | Policy route | `default-agent` | inferred \| defaulted | selector authority — not duplicated in SPEC | `runtime-policy.json` route resolution |
| 5 | Capability signals | `requires_toolbox` / `requires_custom_python_tools` / `requires_file_generation` / `latency_sensitive_data_queries` (booleans) + `unresolved_signals` (per-signal unknown marker) | inferred \| defaulted-after-skip \| open-question | § 11e (mirrored verbatim) | Step 2 discovery → `runtime-policy.json` `blocked_when` / `requires_resolved_signals` |
| 6 | Model + capacity | router subset (`gpt-6-luna` baseline) · region · TPM | provided \| defaulted | § 7b | Before go-live (router-bench workload may switch to `fixed`) |
| 7 | Hosting shape | `foundry-hosted-agent` (`agent_type: hosted`, always the default; `prompt` only on an explicit opt-in with `trivial_justification`) | provided \| defaulted | § 11c, § 11e, § 11f | [Foundry-only agents](../../_shared/foundry-only-agents.md) |
| 8 | Tools & data | `mcp` · mock-first | inferred | § 5b, § 6 | Step 2 (tool contracts) |
| 9 | Identity & RBAC | UAMI · least-privilege | defaulted | § 11, § 11c | — |
| 10 | Observability | OTel + App Insights, day one | defaulted | § 12 | — |
| 11 | Data residency | region-pinned · retention | provided \| open-question | § 11f | Step 1.5 posture |

`source` taxonomy (same as SPEC § 13): `provided` (operator stated it) ·
`inferred` (from the brief / trait matrix) · `defaulted` (house default, not
raised) · `defaulted-after-skip` (Fast-PoC) · `open-question` (acknowledged,
unresolved) · `migrated-from-legacy-foundation` (`threadlight-deploy`
backfilled a pre-existing foundation record that predated this contract) ·
`hand-crafted-deploy-inferred` (`threadlight-deploy` inferred and wrote a
minimal foundation record from `specs/SPEC.md § 11e` because none existed).

---

## 1. Framework & runtime shape

> Resolve the tuple from [`runtime-policy.json`](runtime-policy.json) (the
> sibling contract file in this same `references/` folder) and record the
> **schema id + resolved `policy_route`** below — do not paste a filesystem
> path to this skill's `references/` folder into the customer project; that
> path won't exist there and the link would be broken.

```yaml
schema: threadlight.runtime-policy/v1   # runtime-policy contract this record was resolved against
framework: microsoft-copilot-sdk         # resolved via the design skill's runtime-policy route (schema above)
runtime_shape: agent                    # agent (default) | workflow
protocol: invocations                   # invocations (default) | responses
policy_route: default-agent             # explicit-supported-choice | deterministic-workflow | maf-agent-capabilities | default-agent
  # Canonical default tuple: microsoft-copilot-sdk + agent + invocations (policy_route: default-agent).
  # Explicit operator overrides must match a compatible_combinations tuple AND
  # be free of that route's blocked_when capability signals AND have every
  # capability signal resolved (unresolved_signals empty — runtime-policy.json's
  # requires_resolved_signals gate on this route).
  # MAF exceptions: deterministic-workflow →
  # microsoft-agent-framework + workflow + responses;
  # maf-agent-capabilities → microsoft-agent-framework + agent + responses.
  # Source of truth for the agent-vs-workflow shape is the runtime probe /
  # SPEC § 11e. The Step 2 trait matrix auto-suggests `workflow` for
  # deterministic multi-phase processes with persona gates; the operator
  # confirms or overrides at the Step 4 checkpoint. Do NOT re-litigate here —
  # record the current choice and let discovery refine it.
capability_signals:                     # machine-readable booleans + unresolved markers runtime-policy.json keys on
  requires_toolbox: false               # curated multi-tool Foundry Toolbox (web_search, code_interpreter, ...)
  requires_custom_python_tools: false   # bespoke @tool Python functions beyond MCP passthroughs
  requires_file_generation: false       # agent must produce/return files (XLSX/PDF/CSV), not just text/JSON
  latency_sensitive_data_queries: false # sub-second/fast data lookups where MAF agent tooling outperforms
  unresolved_signals:                   # per-signal unknown marker — a listed name means its boolean above is a placeholder, not a decision
    - requires_toolbox
    - requires_custom_python_tools
    - requires_file_generation
    - latency_sensitive_data_queries
  source: open-question                 # provided | inferred | defaulted-after-skip | open-question | migrated-from-legacy-foundation | hand-crafted-deploy-inferred
```

→ **Pre-populates** SPEC § 11e (`workflow_model` from `runtime_shape`, and the
`capability_signals` block verbatim) only. `framework`, `protocol`, and
`policy_route` stay in `specs/foundation.md` — they are **not** emitted into
SPEC § 12 or any other section; SPEC's `workflow_model` / `capability_signals`
are read back only to confirm the resolved `policy_route` still matches, not
to duplicate the selector.

> **Deriving `capability_signals`.** Set each boolean from what Step 0–2
> discovery actually found: `false` only when the requirement or tooling is
> **confirmed absent**, never merely unknown. If discovery cannot determine a
> signal yet, leave its name in `unresolved_signals` (`source: open-question`)
> instead of guessing `false`. As each signal resolves, **remove** its name
> from `unresolved_signals` and set its boolean accurately — an **empty**
> `unresolved_signals` list means all four are resolved. **Refuse** to honor an
> explicit `explicit-supported-choice` GHCP override while `unresolved_signals`
> is non-empty (`runtime-policy.json`'s `requires_resolved_signals` gate on
> that route) — an unresolved signal could still turn out to be the one a
> `blocked_when` route owns.

---

## 2. Model & capacity

These are the business agent's **runtime inference** choices, not the model
authoring the spec or code. A capable authoring model does not require the same
runtime tier. Keep host selection separate; a later approved runtime comparison
must reconcile this record and SPEC § 7b, not silently override either.

```yaml
model:
  default: gpt-6-luna                    # fixed baseline: cheapest adequate model, also a subset member
  version: "2026-09-22"
  routing: router-subset                 # router-subset | fixed — evidence-gated, see model-selection.md
  router:                                # model router 2025-11-18, own deployment of every subset model
    mode: balanced                       # balanced; quality only per request for flagged critical steps
    subset:
      - { name: gpt-6-luna, version: "2026-09-22" }
      - { name: gpt-6.1-terra, version: "2026-10-26" }
      - { name: gpt-6.1-sol, version: "2026-09-29" }
  region: <primary-region>              # e.g. swedencentral, eastus2
  fallback_region: <secondary-region>   # capacity / data-boundary fallback
  capacity_type: GlobalStandard         # GlobalStandard | DataZoneStandard (EU residency) | ProvisionedThroughput (PTU)
  capacity_tpm: 300K                     # per model deployment; GHCP bursts 429 at 50K or less
  data_boundary: none                    # none | eu — EU: DataZoneStandard, never Auto
  reasoning_effort: medium               # minimal | low | medium | high
```

→ **Pre-populates** SPEC § 7b. **`region`, `fallback_region`, `capacity_type`,
and `data_boundary` are net-new** — § 7b captures model + version + TPM but not
the region / boundary / fallback triad, which decides where capacity is
provisioned and whether an EU-resident pilot can even run in the primary region.
`routing: router-subset` deploys a model router restricted to `router.subset` plus an
own deployment of each subset model; before go-live a `threadlight-router-bench`
workload comparison against `default` decides whether to keep the router or switch
to `routing: fixed` (decision rule in `model-selection.md`). Do **not** use the
legacy `GPT-4o` family.

> **How to choose these values** — model tier, reasoning effort, capacity type,
> TPM, region/fallback, and data boundary — see
> [`references/model-selection.md`](model-selection.md), the seven-decision
> procedure that fills this block.

---

## 3. Hosting shape

```yaml
hosting: foundry-hosted-agent           # foundry-hosted-agent (always default) | foundry-prompt-agent (trivial + explicit user opt-in only) | foundry-voice-agent (preview, explicit user opt-in only) | foundry-harness-agent (preview, explicit user opt-in only)
agent_type: hosted  # hosted | prompt | voice | harness
trivial_justification: null             # REQUIRED when agent_type: prompt (one model, no custom code tools,
                                        # no multi-step orchestration, no state beyond the Foundry thread)
prompt_opt_in_source: null              # REQUIRED when agent_type: prompt: must be `user`
prompt_opt_in_evidence: null            # REQUIRED when agent_type: prompt: quote of the user's explicit request
voice_opt_in_source: null               # REQUIRED when agent_type: voice or voice_frontend: hosted-voice: must be `user`
voice_opt_in_evidence: null             # REQUIRED when agent_type: voice or voice_frontend: hosted-voice: quote of the user's spoken-conversation requirement
preview_acknowledged: null              # REQUIRED when agent_type: voice, harness or voice_frontend: hosted-voice: must be `true` (these are preview)
harness_opt_in_source: null              # REQUIRED when agent_type: harness: must be `user` (an agent-written value is not an opt-in)
harness_opt_in_evidence: null            # REQUIRED when agent_type: harness: quote of the user's request for the Foundry Copilot harness (preview)
harness_fit:                            # REQUIRED when agent_type: harness: every answer known; any disqualifier or null forces hosted (runtime-policy.json harness_disqualifiers)
  read_mostly: null                   # advisory only: false means every consequential write needs a seam
  citadel_model_path_required: null   # true disqualifies: the harness has no BYOM through AI Gateway
  acs_in_process_pep_required: null   # true disqualifies: no Agent Hooks surface for an in-process ACS PEP
  foundry_memory_required: null       # true disqualifies: Foundry Memory is not available with the harness
  voice_frontend_required: null       # true disqualifies (also voice_frontend: hosted-voice)
  region: null                        # a documented harness region, e.g. swedencentral (eastus2 is not one)
  consequential_write_seam: null      # none | function-tool | governed-mcp; anything else disqualifies
voice_frontend: none                    # none | hosted-voice. Opt-in voice front-end (Foundry Hosted Voice, preview) on the hosted agent; item 2c
voice_name: null                        # optional with voice_frontend: hosted-voice: Azure voice, e.g. it-IT-IsabellaMultilingualNeural (default en-US-AvaMultilingualNeural; multilingual voices speak the caller language)
voice_hold_text: null                   # optional with voice_frontend: hosted-voice: hold message spoken during slow tool turns, in the voice's language
autopilot_publish: none                 # none | blueprint. Opt-in Foundry autopilot blueprint (preview) published from the hosted agent; item 2e
autopilot_opt_in_source: null           # REQUIRED with autopilot_publish: blueprint: must be `user` (an agent-written value is not an opt-in)
autopilot_opt_in_evidence: null         # REQUIRED with autopilot_publish: blueprint: quote of the user's request for an agent that acts as itself in Microsoft 365
autopilot_fit:                          # REQUIRED with autopilot_publish: blueprint: any disqualifier or null refuses it (runtime-policy.json autopilot_disqualifiers)
  acts_as_itself_in_m365: null          # false disqualifies: an assistive or background service agent fits instead
  pattern: null                         # group | company-wide | personal
  channel_path: null                    # native-activity | responses-channel (not documented for autopilots); invocations disqualifies
  m365_write_seam: null                 # none | governed-mcp; anything else disqualifies
  manager_named: null                   # false disqualifies: every instance needs a manager
  frontier_enrolled: null               # prerequisite: unknown or false keeps the blueprint not tenant-ready
  agent365_terms_accepted: null         # prerequisite
  m365_copilot_or_agent365_license: null  # prerequisite
  frontier_seat_available: null         # prerequisite: one Frontier seat per hired instance
  tenant_admin_approver: null           # prerequisite: global-administrator | ai-administrator
deployment_target: demo-sandbox         # demo-sandbox | customer-pilot | production-bound
```

> **Foundry-only agents.** The agent always runs in Microsoft Foundry, as
> described in [`foundry-only-agents.md`](../../_shared/foundry-only-agents.md).
> `agent_type: hosted` is always the default. Record `prompt` only on an explicit
> opt-in from the user, recorded as `prompt_opt_in_source: user` with
> `prompt_opt_in_evidence` and a `trivial_justification`. An agent-written
> `prompt` value without that user provenance is not an opt-in. Never pick a prompt agent on your own initiative, and
> never when refusing an app-side request: that routes to a hosted agent.
> Record `voice` only when the user explicitly requires a spoken, real-time
> conversation and accepts the preview: `voice_opt_in_source: user`,
> `voice_opt_in_evidence` and `preview_acknowledged: true`. An agent-written
> `agent_type: voice` without that user provenance is not an opt-in. The official
> `microsoft-foundry` skill (create-voice) builds it; Threadlight generates no
> voice runtime. Record `harness` (Foundry Copilot harness, preview) only on the
> same kind of user opt-in: `harness_opt_in_source: user`, `harness_opt_in_evidence`,
> `preview_acknowledged: true` and a complete `harness_fit` record. An agent-written
> `agent_type: harness` without that user provenance is not an opt-in, and any
> disqualifier forces `hosted`. Record `autopilot_publish: blueprint` (Foundry autopilot,
> preview) only when the user needs the agent to act as itself in Microsoft 365, on the
> same kind of opt-in: `autopilot_opt_in_source: user`, `autopilot_opt_in_evidence`,
> `preview_acknowledged: true` and an `autopilot_fit` record; `agent_type` stays `hosted`.
> An agent-written `autopilot_publish` without that user provenance is not an opt-in.
> Never record other preview-only Foundry features or Voice Live
> calls from application code. Never record an agent loop in ACA, App Service, Functions or
> web-app code as a hosting shape. Those are not supported. Functions, ACA jobs and Container Apps are auxiliary compute only:
> the UI, a thin proxy, MCP tool servers or jobs.

→ **Pre-populates** SPEC § 11c (tech stack) and the § 11f `deployment_target`
lever. `deployment_target` chains into `threadlight-deploy` Phase 1.5.

---

## 4. Tools & data

```yaml
tools:
  binding: mcp                          # mcp | native | mixed
  toolbox: <curated tool set>           # versioned alongside skills (see microsoft-foundry)
  mock_first: true                      # inaccessible systems mocked via FastMCP + sample data
```

→ **Pre-populates** SPEC § 5b (External Systems & Mocks) and § 6 (Tool
Contracts). Every PoC ships at least one callable (mock or real) tool.

---

## 5. Identity & RBAC

```yaml
identity:
  principal: user-assigned-managed-identity   # secretless; DefaultAzureCredential end-to-end
  rbac_posture: least-privilege               # scoped role assignments, no wildcards
  secrets: none                                # no API keys in code or env
```

→ **Pre-populates** SPEC § 11 (access control) and § 11c (the always-created
shared UAMI). Managed identity end-to-end is the default; any deviation is a
flag.

---

## 6. Observability baseline

```yaml
observability:
  otel: on                              # OpenTelemetry wired from day one
  sink: application-insights            # traces + metrics + logs
  trace_convention: gen_ai.*            # semantic-convention spans for agent turns / tool calls
```

→ **Pre-populates** SPEC § 12 and the `threadlight-deploy/references/observability` wiring the deploy
leg builds on. Observability is not a post-hoc add — it is a foundation.

---

## 7. Data residency & compliance

```yaml
residency:
  region_pinning: <region>              # pin resources to a compliance region
  retention: 90d                        # 90d | regulated-7y | customer-defined
  deferred_decisions:
    - waf-front-door                    # acknowledged, out of pilot scope
    - dr-runbook
```

→ **Pre-populates** SPEC § 11f overrides (`retention`, networking) and its
`deferred_decisions` list. `threadlight-deploy` surfaces deferred rows as
`<!-- TODO(posture): ... -->` in `main.bicep`.

---

## Rationale (prose, 3–6 lines)

A short paragraph the operator can read in a review: what the pilot is, why the
framework / model / hosting choices fit it, and any decision that deviates from
the house default and why. This is the human-readable audit trail — the YAML
blocks above are the machine contract.
