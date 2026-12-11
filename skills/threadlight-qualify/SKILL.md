---
name: threadlight-qualify
description: >-
  Cowork-safe pre-sales qualification and sizing for Threadlight / Azure AI
  agent pilots. Turns a declared interview (no Azure, Bicep, az, azd, Docker, or
  customer credentials) into a deterministic sizing package — sizing.md,
  sizing-manifest.json, discovery.md, and an optional roi.md. Derives monthly
  volumes, builds MVP and production profiles, and projects both through the
  shared cost engine with explicit meter coverage and PTU break-even; Citadel
  hub sizing stays separate from per-application sizing, and every assumption
  carries a provenance. USE FOR: qualify a pilot, size an agent workload,
  pre-sales sizing, sizing manifest, cost per transaction, MVP vs production
  sizing, ROI estimate, Citadel hub sizing, discovery notes, seed SPEC section
  12. DO NOT USE FOR: post-deploy cost projection from a live deployment (use
  threadlight-consumption-iq); production-readiness gating (use
  threadlight-production-ready); Bicep/infra changes or deployment (use
  threadlight-deploy).
metadata:
  version: "0.2.0"
---

# threadlight-qualify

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

Deterministic, **no-discovery** qualification & sizing for an Azure AI agent
pilot. It runs from a declared interview only — it never touches Azure, Bicep,
`az`, `azd`, Docker, or customer credentials, so it is safe to run in Microsoft
Copilot Cowork.

## When to use

Reach for this at the **pre-sales / qualification** stage, before any repo or
deployment exists, to answer: *what will this cost, at what volume, and is the
ROI there?* The output seeds SPEC § 12 for `threadlight-design`.

## Inputs (the interview)

Collect these required fields into a profile object (see
`references/fixtures/sample-qualification/profile.json`):

- `customer_brief`, `workload_class`
- `annual_transaction_volume`, `transaction_unit`
- `pages_per_transaction`, `document_origin`
- `turns_per_conversation`, `tokens_per_turn_estimate`
- `peak_concurrency`, `business_hours_only`
- `sites_or_entities`, `data_residency`, `pinned_region`

Optional (both required to unlock `roi.md`):
`current_annual_cost_usd`, `current_handling_minutes_per_transaction`.

Optional, only when the customer asks about the **Foundry Copilot harness**
(preview): `harness_fit` answers (`read_mostly`, `citadel_model_path_required`,
`acs_in_process_pep_required`, `consequential_write_seam` none | function-tool |
governed-mcp, `region` defaulting to `pinned_region`, `foundry_memory_required`,
`voice_frontend_required`) and, once measured on real tasks, `harness_measured`
(`model_tokens_usd_per_task`, `sandbox_active_seconds_per_task`). The questions
and disqualifiers come from `runtime-policy.json` (`harness_fit_questions`,
`harness_disqualifiers`); a `fit` verdict is never an opt-in, the user still
decides (`agent_type: harness`, rule item 2d).

Optional, only when the customer needs an agent that acts as itself in
Microsoft 365 (a **Foundry autopilot**, preview): `autopilot_fit` answers
(`acts_as_itself_in_m365`, `pattern` group | company-wide | personal,
`channel_path`, `m365_write_seam`, `manager_named`, and the tenant
prerequisites `frontier_enrolled`, `agent365_terms_accepted`,
`m365_copilot_or_agent365_license`, `frontier_seat_available`,
`tenant_admin_approver`). The manifest gets an `autopilot` block: verdict,
pending prerequisites and the assistive vs background service vs autopilot
choice; one Frontier seat per instance, seat pricing not documented. A `fit`
verdict is never an opt-in (rule item 2e,
[`../_shared/foundry-autopilot.md`](../_shared/foundry-autopilot.md)).

## How to run

Call the Python entry point (no shell tooling, no infrastructure required):

```
python3 scripts/qualify.py \
  --profile <profile.json> \
  --output-dir <dir> \
  --generated-at 2026-06-12T12:00:00+00:00   # pin for deterministic bytes
```

Or import it:

```python
from qualify import run_qualification
run_qualification(profile, output_dir=Path("out"), generated_at="2026-06-12T12:00:00+00:00")
```

## Outputs

Written under `<output-dir>/qualification/`:

| File | When | Contents |
| --- | --- | --- |
| `sizing.md` | always | Human-readable MVP + production sizing, hub sizing, assumptions |
| `sizing-manifest.json` | always | Normalized load profile, per-stage cost manifests, assumptions ledger |
| `discovery.md` | always | Declared inputs + open questions (no live probe was run) |
| `roi.md` | only when both current-cost inputs are supplied | Labor + solution-cost ROI |

`sizing-manifest.json` and `sizing.md` also carry a `harness` block: the fit
verdict (`fit`, `not-fit` with one reason per disqualifier, or `not-assessed`
with the questions listed as open in `discovery.md`), two cost lines labelled
`estimated` or `measured` (`harness-model-tokens`: hosted LLM line x 1.5-2.8 until
measured; `harness-sandbox`: USD 0.0994/vCPU-h + 0.0118/GiB-h at the observed
1 vCPU / 2.2 GiB, idle billing undocumented), TPM >= peak concurrency x ~300K
tokens and subagents off.

## Contracts

- **Validation first.** A missing/invalid required field raises
  `QualificationError` and writes **nothing**.
- **Incomplete totals never lie.** A not-priceable or unverified line makes the
  cost manifest `partial`, `totals.complete=false`, and suppresses
  cost-per-transaction. No unknown is summed as zero.
- **Provenance everywhere.** Every assumption is `user-supplied`, `derived`,
  `fixture`, or `live`.
- **Hub ≠ app.** Citadel hub sizing (`kind: citadel-hub`, estate-billed) is kept
  separate from application sizing (`kind: threadlight-application`).
- **Deterministic.** A pinned `generated_at` produces byte-identical
  `sizing-manifest.json`.

## Seeding SPEC § 12

`threadlight-design` reads `qualification/sizing-manifest.json` and seeds SPEC
§ 12 `load_profile{}` from its normalized load profile instead of re-running the
interview.
