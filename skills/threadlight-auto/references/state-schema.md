# `.threadlight/auto-state.json` — schema

## Optional presenter-ready projection

`specs/manifest.json.delivery_profile: presenter-ready` selects the
[process delivery contract](../../../docs/presenter-ready.md).
The planner reads `specs/presenter-contract.json`,
`.threadlight/presenter-evidence.json` and `.threadlight/presenter-target.json`;
it does not migrate or write canonical receipts. Its `presenter_ready` projection
contains five separate states, per-check status/reason, `source_usable`, `owner`,
`next_check`, `ready`, and explicit recorded-not-independently-attested authority.
`presenter_package` precedes deploy; `presenter_ready` is the final handoff.
These stages are opt-in and their fingerprints do not use file mtime.
Per-check `action: refresh-observation` distinguishes expired evidence from a
request to redeploy/replay an operation; blocked evidence requires reconciliation.
Runtime fingerprints also include actual unified-azd service source roots and
ejected infrastructure. Presenter projections do not override governance retry
state or the required current Safe Check proof.
The existing state/cascade behavior below remains the default for other pilots.

`.threadlight/auto-state.json` is owned by the `threadlight-auto` guidance
contract. The Python planner in `references/orchestrator.py` reads this file to
decide what can resume; it does **not** write or migrate
`.threadlight/auto-state.json`. When invoked with `--commit`, `orchestrator.py`
writes `.threadlight/auto-next.json` for the coding agent to consume. With
`--run` it writes the same plan plus a `run` block (`status`
`done | waiting | blocked`, `stage`, `skill`, `do`, `complete_with`, `then`,
`handoff_count`, `executed`, `next_step`, `demo`, `line`, `preflight`, `timing`), and the
preflight report goes to `.threadlight/preflight-probes.json`. `--run` also
keeps `.threadlight/auto-timing.json` (`schema: threadlight-auto-timing/v1`,
`started_at`, `stages.<stage>.{started_at, ended_at, attempts}` from the first
handoff to the first `--run` that finds the stage's evidence passing,
`stages.preflight_probes`, `demo_link_at`, `first_answer.{at, source}` with
`source` `invoke | demo-check`, `finished_at`, `time_to_demo_link_seconds`,
`time_to_first_answer_seconds`). None of these files changes `auto-state.json`. Format:
pretty-printed JSON written by the guidance/agent side.

> **Schema.** Stage names are `preflight / design / deploy / safe_check /
> cost_projection / invoke`; primary artifact paths are `specs/SPEC.md`,
> `tests/postdeploy-manifest.json`, `specs/cost-manifest.json`,
> `docs/invoke-results.md`. `docs/safe-check-post.md` remains optional
> human-readable evidence for `safe_check`.

## Top-level shape

```json
{
  "version": 1,
  "workspace": "/Users/me/Repos/contoso-claim-triage",
  "tenant_alias": "acme",
  "subscription_name": "MCAPS-Subscription-Acme-1",
  "azd_env": "dev",
  "region": "westus3",
  "started_at": "2026-06-01T15:42:11Z",
  "last_updated_at": "2026-06-01T16:21:38Z",
  "preflight":  { "...stage shape (below)..." },
  "design":     { "..." },
  "deploy":     { "..." },
  "safe_check": { "..." },
  "cost_projection": { "...stage shape (below), plus last_deploy_at/passed_at — see § Cost-projection fields..." },
  "invoke":     { "..." },
  "evals":      { "..." },
  "redteam":    { "..." },
  "govern":     { "..." },
  "agentops":   { "..." },
  "recovery_events": [ "...event shape (below)..." ]
}
```

## Per-stage shape

```json
{
  "status": "done",
  "started_at": "2026-06-01T15:42:34Z",
  "ended_at":   "2026-06-01T15:48:55Z",
  "duration_seconds": 381,
  "artifact_hash": "0a7a29be18bb...",
  "artifact_paths": ["specs/SPEC.md"],
  "tool_invocations": [
    {"tool": "threadlight-design", "duration_seconds": 372, "exit_code": 0}
  ],
  "skipped_reason": null,
  "failure_signature": null
}
```

### Per-stage `artifact_hash` semantics

| Stage | Primary artifact hashed | Why |
|---|---|---|
| preflight | `.threadlight/preflight-passed.json` | Marker freshness |
| design | `specs/SPEC.md` | Drives all downstream gates (NEEDS CLARIFICATION scan, hash drift) |
| deploy | `infra/main.bicep` | Bicep authoring is the load-bearing artifact for safe-check |
| safe_check | `tests/postdeploy-manifest.json` | Semantic safe-check proof for resumption-aware invoke (`phase=post-deploy`, `gaps=[]`, fresh RFC3339 `checked_at`). `docs/safe-check-post.md` is optional human-readable evidence only. |
| cost_projection | `specs/cost-manifest.json` | Feeds `orchestrator.py`'s `_check_cost_projection` freshness/resumability check (trusted only when `schema_version` starts with `1.` and `generated_at` is newer than last deploy) |
| invoke | `docs/invoke-results.md` | Demo-scenario evidence; freshness gates re-run after spec change |
| evals | `specs/evals-manifest.json` | Discover leg — offline + online (Foundry CE) + A/B eval evidence consumed by production-ready pillar 6 |
| redteam | `specs/redteam-manifest.json` | Discover leg — AI Red Teaming Agent scan evidence consumed by production-ready pillar 7 (SAFE-1xx) |
| govern | `specs/govern-manifest.json` | Protect leg — AGT runtime-governance artefact consumed by production-ready pillar 2 + pillar 7 (RAI-002/003) |

### Optional AgentOps evidence

The `agentops` stage after invoke and before evals reads `specs/agentops-manifest.json` for roots
that contain `agentops.yaml`. It uses the packaged shared validator for exact
schema, current roots, binding, source hashes and freshness. A valid nonpassing
verdict is evidence, not permission to rerun a native evaluation or Doctor.
No opt-in skips even when earlier stages cascade; malformed opt-in remains
visible. The selected-governance gates and deployment-attempt checkpoints below
remain authoritative and run before AgentOps.

### Cost-projection fields

`orchestrator.py::_check_cost_projection` uses the stage's `last_deploy_at` (fallback: `azd env`'s `AZURE_LAST_DEPLOY_AT`) together with `specs/cost-manifest.json.generated_at` to decide whether the existing forecast can be reused instead of re-running `scripts/consumption_iq.py run --all`. The planner trusts the manifest's `generated_at` vs the deploy marker for this decision. The `cost_projection.passed_at` entry is recorded by guidance for auditing/echoing only and is not consulted by `_check_cost_projection` to decide skip/run.

The stage entry may also carry a `cost-reconciliation` status
(`pass` / `degraded-source` / `not-verified`) when the optional actuals
subphase has run. That key is written by agent guidance, not read by
`_check_cost_projection` or any other orchestrator code path, so it is
intentionally left out of a fixed shape here — see `SKILL.md` § "Cost-projection
stage — optional reconciled-actuals subphase" for its informal contract.

### Selected-governance checkpoints

The orchestrator separately writes `.threadlight/governance-gate-state.json`
and `.threadlight/governance-execution-state.json`. The gate binds declared
inputs; the execution record binds a successful deployment and its fresh probe.
Neither stores environment values or secrets, only fingerprints.

The gate projects `.azure/<env>/.env` through the local dotenv-value parser,
without shell evaluation or variable expansion. Environment/default selection,
tenant, subscription, resource group, region, static azd configuration, and all
unrecognized variables remain inputs. Only these deployment output names are
excluded from authorization and instead bound by the deployment fingerprint:
`AGENT_FQDN`, `AZURE_LAST_DEPLOY_AT`, `GOV_CONTROL_PLANE_URL`,
`GOVERNED_TOOL_GATEWAY_URL`, `TL_GOV_FOUNDATION`, `TL_GOV_AGENT_IMAGE`, and
`TL_GOV_IMAGE_DIGEST`. Foundation/build names follow the shipped Task10 contracts;
there is no `GOV_`/`TL_GOV_` prefix exemption. Explicit runtime expected-image and
policy pins in configuration remain protected.

A missing dotenv file and a file containing only generated outputs in the same
selected environment have the same input projection. Environment directory names
are bound even before `.env` exists; select the target environment before the gate.
Formatting, comments, and assignment order do not change the input projection.
Changing/removing recorded deployment observations invalidates existing proof;
reset the checkpoint before redeploying and collecting fresh evidence.

Service and probe-input paths are canonicalized to workspace-relative identities
before exclusion or deduplication. `.`, `./`, and `src/agent/../..` address the
same root when the intermediate directories exist; the host configuration itself
is still bound. Every lexical parent is checked before collapsing `..`.
Symlinks and workspace escapes produce an explicit unverified gate, never an
outside read. Root scans omit raw `.azure` bytes only because the separate
projection binds its relevant inputs.

## `recovery_events` shape

Every auto-recovery action `threadlight-auto` fires is appended to this list.

```json
{
  "recovery_events": [
    {
      "stage": "deploy",
      "fired_at": "2026-06-01T16:08:42Z",
      "signature": "InsufficientQuota for 'gpt-5.4-mini' in swedencentral (F-03)",
      "action": "switched AZURE_LOCATION → germanywestcentral",
      "rationale": "region fallback policy: deployment_target demo-sandbox, residency EU; az cognitiveservices usage list --location germanywestcentral reported 0/1000 headroom",
      "retry_succeeded": true
    }
  ]
}
```

Recovery events are also rendered into `docs/auto-run.md` (operator-facing
markdown log) so the operator can review what auto-magic happened during
their run without parsing JSON.

## Migrations

There are no planner-side migrations. If guidance bumps `version`, the
guidance/agent that owns `.threadlight/auto-state.json` must write the new
shape before the planner reads it. `orchestrator.py` treats the file as
read-only state input.

## What this file is NOT

- Not a backup of every tool's stdout/stderr — that's in `docs/auto-run.md`
- Not a substitute for `azd env get-values` or `azd ai agent show` — both queried live during Deploy
- Not a security boundary — contains no secrets (only resource names + hashes)
