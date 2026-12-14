---
name: threadlight-evals
description: >-
  Threadlight evals leg: offline batch quality, Foundry Continuous Evaluation
  and champion-challenger gates. Emits `specs/evals-manifest.json` for pillar 6.
  Reuses validated opted-in AgentOps batches without reruns or live-wiring claims.
  USE FOR: Threadlight pilot evals leg, offline eval gate, eval schedule
  for a Threadlight pilot, Foundry evaluation rules, Application Insights eval
  results, eval threshold alert, eval run freshness, eval dataset shape,
  tool_calls tool_outputs, champion challenger, A/B eval gate,
  model/prompt swap gate, judge calibration, LLM-as-judge,
  EVAL-001..006, EVAL-101..105, evals-manifest. DO NOT USE FOR: token-level
  content filtering — use Azure AI Content Safety;
  adversarial scanning — use threadlight-redteam;
  agent-runtime action governance — use threadlight-govern; generic Foundry
  batch or continuous eval, evaluator or dataset authoring outside a
  Threadlight pilot — use microsoft-foundry.
metadata:
  version: "0.6.0"
---

# Threadlight Evals — run continuous evals, then prove they ran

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

The **DISCOVER + GOVERN + IMPROVE** evals leg of `path2production` for AI agents
on Microsoft Foundry. `threadlight-production-ready` pillar 6 scores whether
continuous evals are scheduled, fresh, and alerting; this skill is the executable
leg that owns running and verifying that posture in the pipeline.

```
DESIGN → BUILD/DEPLOY → DISCOVER → PROTECT → [ GOVERN / IMPROVE ] → PRODUCTION-READY
                                            threadlight-evals
```

> **Why this skill exists.** A pilot can have strong unit tests, local smoke
> tests, and a green deployment gate, yet still regress silently after a model,
> prompt, retrieval, or tool-schema change. Previously the chain delegated eval
> work entirely to `microsoft-foundry`, and pillar 6 could only score whether a
> schedule appeared to exist. This skill makes evals a threadlight-owned leg:
> it detects offline datasets, live continuous evaluation wiring, threshold
> alerts, run freshness, and champion-challenger gates; then emits a manifest the
> scorecard can verify.

## What this skill covers

| Feature | Purpose | Output signal |
|---|---|---|
| **F1 Offline batch quality eval** | Thin-wrap the `microsoft-foundry` invoke+score path in the threadlight spine. Heavy evaluator authoring still belongs to `microsoft-foundry`; this leg owns running it and producing evidence. | `eval_scenarios_present`, `eval_datasets_present`, `run_history_present`, `latest_pass_rate_ok` |
| **F2 Online / continuous eval** | Wire Foundry **evaluation rules** (`evaluation_rules.create_or_update`): a continuous rule on response completion for prompt agents, a scheduled trace or dataset rule for hosted agents. Results land in the Foundry Evaluations page and the agent's Monitor tab. | `schedule_present`, `online_eval_wired`, `latest_eval_run_fresh`, `alert_wired` |
| **F3 A/B champion–challenger** | Gate a model/prompt/tool swap by running the same eval dataset against champion and challenger before the swap. | `ab_comparison_present` |

## What this skill does NOT replace

| Concern | Use instead |
|---|---|
| Token-level content filtering, prompt shields, content safety at the model edge | Model guardrail / Azure AI Content Safety |
| Adversarial scanning and jailbreak probe campaigns | `threadlight-redteam` |
| Agent-runtime action policy, tool allow/deny, excessive-agency controls | `threadlight-govern` |
| Deep evaluator authoring, grading rubric design, dataset enrichment work | `microsoft-foundry` |
| Overall production-readiness scorecard | `threadlight-production-ready` |

## The contract — `specs/evals-manifest.json`

`scripts/evals_check.py` walks a pilot repo and emits a manifest whose
capability keys map directly to pillar 6 (`continuous-evals`) IDs:

| Capability key | Pillar ID | Meaning | Severity when missing |
|---|---:|---|---|
| `eval_scenarios_present` | `EVAL-001` | SPEC § 9 lists eval scenarios or `evals/` contains scenario files | must-fix |
| `eval_datasets_present` | `EVAL-002` | Held-out datasets are stored under `evals/` or `specs/evals/` | must-fix |
| `dataset_shape_ok` | `EVAL-003` | At least one JSON/JSONL row includes `tool_calls` and `tool_outputs` | should-fix |
| `thresholds_declared` | `EVAL-004` | Per-scenario `threshold`, `min_score`, or pass-rate threshold is declared | should-fix |
| `schedule_present` | `EVAL-005` | Plan A Foundry CE schedule or Plan B cron/ACA Job eval runner exists | must-fix |
| `run_history_present` | `EVAL-006` | Latest run output is committed under `evals/runs/*.json` or `docs/eval-runs/` | should-fix |
| `online_eval_wired` | `EVAL-101` | `evaluation_rules.create_or_update` with `ContinuousEvaluationRuleAction` / `TraceEvaluationRuleAction` / `DatasetEvaluationRuleAction`, or a rule action declared in `azure.eval.yaml`. Classic `create_agent_evaluation(...)` is reported `legacy` and does not pass unless `--accept-legacy-online-eval` | should-fix; must-fix when Plan A is declared but unwired |
| `latest_eval_run_fresh` | `EVAL-102/103` | Latest scheduled run is within the freshness window (default 7 days) | should-fix if stale; not-verified if no history |
| `alert_wired` | `EVAL-104` | A deployable alert artifact exists for eval threshold breach: an Azure Monitor `Microsoft.Insights/metricAlerts` or `scheduledQueryRules` rule on eval results (Bicep, ARM, Terraform or `az monitor ... create`), or a scheduled eval workflow with an `if: failure()` notification step. Prose in SPEC, docs or references never counts; `.copilot-runtime/` caches are ignored by every check | must-fix |
| `latest_pass_rate_ok` | `EVAL-105` | Latest run pass rate meets the declared minimum | should-fix if below threshold |
| `ab_comparison_present` | `F3` | Champion-challenger comparison config/script exists before swaps | should-fix |
| `rubric_trajectory_mapped` | `EVAL-106` | On a tool-using agent, every custom rubric in a gate eval of `evals/azure.eval.yaml` maps `response` to `{{sample.output_items}}` (azd's default is `sample.output_text`) | should-fix; not-applicable without tools or `azure.eval.yaml` |
| `gate_split_ok` | `EVAL-107` | The gate eval reads a held-out dataset the `*-optimizer-input` eval never sees, over >= 50 golden rows | must-fix; should-fix when no `azure.eval.yaml` gate is declared |
| `gate_evaluator_suitable` | `EVAL-108` | `builtin.task_completion` does not gate a SPEC with refusal/escalation criteria | should-fix |
| `gate_runs_recorded` | `EVAL-109` | `evals/gate-runs.json`: >= 2 runs, mean >= floor and >= baseline - tolerance, tolerance >= measured noise; recorded in `metrics.gate` | must-fix when the gate fails; should-fix when incomplete |

Status taxonomy is exactly: `pass`, `must-fix`, `should-fix`, `not-verified`,
`not-applicable`.

Verdict roll-up:

| Verdict | Meaning |
|---|---|
| `comprehensive` | No `must-fix`, `should-fix`, or `not-verified` findings. Offline, online, alerting, freshness, pass-rate, and A/B gate are all verified. |
| `partial` | No `must-fix`, but one or more advisory or unverified capabilities remain. |
| `offline-only` | Offline basics are present, but at least one hard requirement for continuous/online operation is missing. |
| `none` | Evals are absent or too incomplete to trust. |

The emitted manifest includes:
```json
{
  "schema": "threadlight-evals-manifest/v1",
  "tool_version": "0.1.0",
  "captured_at": "2026-06-22T16:00:00+00:00",
  "freshness_window_days": 7,
  "verdict": "comprehensive",
  "must_fix": [],
  "should_fix": [],
  "not_verified": [],
  "metrics": {
    "pass_rate": 0.91,
    "threshold": 0.8,
    "latest_run": "evals/runs/2026-01-01.json"
  },
  "capabilities": {
    "eval_scenarios_present": {
      "check_id": "EVAL-001",
      "status": "pass",
      "evidence": "specs/spec.md",
      "hint": null
    }
  }
}
```

The top-level `metrics` block surfaces the latest run's `pass_rate`, the
declared `threshold`, and the relative path to the `latest_run`. This is the
join key `threadlight-production-ready` reads (`metrics.pass_rate`) to render
the eval-quality column of its outcome-KPI scorecard — so eval quality flows
into the business-KPI view instead of staying locked inside the evals leg.
`pass_rate`/`latest_run` are `null` when no machine-readable run history exists.

## Usage

```bash
# 1. Assess an existing pilot (read-only) — prints the evals report
python3 scripts/evals_check.py --target ../my-pilot

# 2. Emit the manifest + human report the scorecard consumes
python3 scripts/evals_check.py --target ../my-pilot --emit
#   → writes specs/evals-manifest.json + docs/evals-report.md

# 3. CI gate — exit 2 on any must-fix capability
python3 scripts/evals_check.py --target ../my-pilot --gate

# 4. JSON for automation
python3 scripts/evals_check.py --target ../my-pilot --json

# 5. Override freshness window (pillar default is 7 days)
python3 scripts/evals_check.py --target ../my-pilot --freshness-days 14
```

Flags:

| Flag | Meaning |
|---|---|
| `--target PATH` | Pilot repository root. Defaults to `.`. |
| `--emit` | Writes `specs/evals-manifest.json` and `docs/evals-report.md` under the target. |
| `--gate` | Returns exit code `2` when any capability is `must-fix`. |
| `--json` | Prints the manifest JSON instead of markdown. |
| `--freshness-days N` | Max age for latest eval run. Default: `7`. |

## The leg, end-to-end

### Selective AgentOps consumption

For explicitly opted-in agents, reuse `specs/agentops-manifest.json` only through
the packaged `skills/_shared/agentops.py` validator. Do not rerun the same batch
merely to populate Threadlight evidence. The producer owns native ingestion,
binding, hashes and freshness; this consumer never reads raw `.agentops` payloads
or imports customer-repository helpers.

Fresh, bound summary counts, aggregate metrics and nonempty threshold results
can fill run history, run freshness, declared thresholds and quality checks.
Native `items_pass_rate` is an **execution pass rate**, not a measured per-row
quality pass rate: retain it under per-agent execution metrics, never promote it
to the outcome-KPI `metrics.pass_rate`. Threshold failures and partial row errors
stay negative. Native comparison directions remain descriptive, not automatic
quality policy or A/B approval. Keep every opted-in agent and
the worst status across agents and valid conflicting native evidence.

AgentOps cannot fill scenarios, dataset shape, scheduling, online evaluation,
alerts or champion–challenger/A-B gates. A comparison summary alone is not an
A/B deployment gate. Missing, malformed, stale, future or mismatched summaries
remain unverified; a Doctor `ready` headline is not eval quality proof. Emit
allowlisted aggregates and provenance only, never rows, prompts, effective
configuration or native free-form report text.

The optional `agentops.agents[]` block retains each agent's `domain_status`,
execution metrics, artifact hashes and receipt hash. `represented_blockers`
contains `AOPS-EVAL-QUALITY` only when the verified domain's matching blocker
is actually represented by a canonical must-fix quality finding. Unknown
blockers remain separate AgentOps findings; a verdict alone cannot deduplicate.

This is a **producing** leg. It emits artefacts. It does not silently mutate the
user's repo for findings; remediation is performed by the agent after reviewing
manifest gaps.

1. **Discover offline eval assets.** Confirm SPEC § 9 scenarios, held-out
   datasets, dataset shape (`tool_calls` + `tool_outputs`), thresholds, and run
   history.
2. **Govern continuous wiring.** Confirm Plan A Foundry Continuous Evaluation or
   Plan B scheduled fallback, plus Application Insights result flow and an alert
   for threshold breach.
3. **Improve safely.** Confirm a champion-challenger comparison gate exists so
   prompt/model/tool swaps are evaluated before promotion.
4. **Emit evidence.** Write `specs/evals-manifest.json` and
   `docs/evals-report.md`; the scorecard consumes the manifest.

## Plan A — Foundry evaluation rules

Preferred production wiring uses Foundry evaluation rules
([continuous and scheduled evaluation](https://learn.microsoft.com/azure/foundry/observability/how-to/continuous-scheduled-evaluation)),
`azure-ai-projects` 2.x `project_client.evaluation_rules.create_or_update(...)`:

| Agent | Rule | Cost control |
|---|---|---|
| Hosted | Scheduled trace rule: `TraceEvaluationRuleAction` + `TracesEvalRunDataSource(agent_name=..., max_traces=N)` + `RecurrenceTrigger` | `max_traces`, recurrence |
| Prompt | Continuous rule: `ContinuousEvaluationRuleAction(max_hourly_runs=N)` + `RESPONSE_COMPLETED` + `EvaluationRuleFilter(agent_name=...)` | `max_hourly_runs` (default 100) |
| Any (fixed queries) | Scheduled dataset rule: `DatasetEvaluationRuleAction` | recurrence, dataset size |
| External | Scheduled trace rule with `agent_id` = the agent's `otel_agent_id`; continuous rules do not apply | `max_traces` |

**Tested, Nov 2026** (`azure-ai-projects` 2.11.0): an hourly trace rule on a
hosted agent provisioned `SUCCEEDED` and its first run scored 7 traces. A
continuous rule on a prompt agent produced one run per completed response and
stopped at `max_hourly_runs=20`. The project managed identity needs **Foundry
User** for rules to run (`threadlight-deploy` MAF `postprovision` hook).

**Teardown disables rules:** set `rule.enabled = False` and call
`create_or_update` again. It is applied asynchronously (still `True` on an
immediate read, `False` about 30 s later), so read it back before you report it.
Rules left enabled keep spending judge tokens.

`create_agent_evaluation(thread, run, ...)` is the classic-portal API and is not
in `azure-ai-projects` 2.x. `evals_check.py` reports it as `legacy` (EVAL-101 not
passed); `--accept-legacy-online-eval` keeps old pilots green with the label
still visible. See `references/foundry-ce-wiring.md` for keyless snippets.

Plan A detection accepts rule wiring in code (`evaluation_rules.create_or_update`
with a rule action) or a rule action declared in `azure.eval.yaml`, plus config
under `infra/` / `evals/` that references continuous evaluation and a schedule.

## Plan B — scheduled fallback

Plan B is acceptable when Foundry Continuous Evaluation is not yet available for
the pilot shape. The validator detects:

- `.github/workflows/*.yml` with `cron` and eval runner markers.
- ACA Job / Container Apps job definitions under `infra/` with schedule markers.
- Run outputs committed under `evals/runs/` or `docs/eval-runs/`.

Plan B still needs threshold alerts or workflow failure notifications. No
schedule is a hard fail.

## Eval gate: `azure.eval.yaml` scaffold and gate policy

`scripts/eval_yaml.py split` + `scaffold` writes `evals/azure.eval.yaml` with a
trajectory-mapped `<agent>-gate` eval on held-out rows and an unmapped
`<agent>-optimizer-input` eval for `azd ai agent optimize --eval`. A tool-using
gate pairs the rubric with `builtin.tool_call_accuracy` (it takes `tool_calls`;
`task_adherence` never receives them), and `eval_yaml.py validity` marks a run
whose judge got empty TOOL_CALLS as INVALID, not failed. Read
[`references/gate-policy.md`](references/gate-policy.md) for the gate decision
(two runs, mean, baseline, tolerance), evaluator suitability, the optimizer
candidate checklist and known `azd ai eval` failures with dates and versions.

## Agent Optimizer: optional stage (`optimizer: off|on`)

The default loop is traces → Foundry Insights → human fix → `azd deploy` → held-out
gate. `evals/quality-loop.json` sets `"optimizer": "off"` (the default) or `"on"`.
`scripts/optimizer_stage.py --target .` fails closed (exit 2) for `on` without an
`estimate_optimization_job` receipt, a passing held-out gate, the unmapped
optimizer eval, read-only tools and a named reviewer. See
[`references/optimizer-stage.md`](references/optimizer-stage.md), including known
failures with dates and versions.

## F3 — champion-challenger gate

For an optional lower-cost runtime experiment after prototype validation, use
the [fixed-artifact model checklist](../threadlight-design/references/model-selection.md).
The authoring model is independent; do not regenerate the prototype or change
its prompts to compare runtimes. Predeclare quality, tool/skill-use, structured
output, PII/safety/governance and latency constraints; include failed-case spend
in cost per correctly completed task. No paid comparison or deployment is
authorized merely by this recommendation.

Before changing a model, prompt, tool contract, or retrieval configuration:

1. Run champion and challenger against the same held-out dataset.
2. Compare pass-rate, protected-scenario scores, regression delta, and every
   declared control and latency constraint.
3. Promote only if the challenger meets all declared thresholds and controls;
   otherwise keep the champion. Never relax controls to make it pass.

Place config under `evals/ab/` or include `champion`, `challenger`, and
`baseline_vs` markers in an eval script/config. See `references/ab-comparison.md`.

## Judge calibration — before `pass_rate` becomes evidence

`metrics.pass_rate` does not stop here. Pillar 6 promotes it into the scorecard's
outcome-KPI column, and the EU AI Act evidence pack cites it under Art 15
(accuracy). So the number has to survive the question *"how was it produced?"*

When a model grades the run — which is the common case — four review criteria
apply. None of them is machine-checked; they are reviewer's judgement:

| Criterion | Why |
|---|---|
| Rows carry `expected`, **and the judge prompt receives it** | A reference-free judge grades plausibility, not correctness, and over-credits confident wrong answers. |
| Rubric is binary or few-level with written anchors | A bare 1–5 scale clusters on 3–4, so the threshold becomes arbitrary. |
| Judge–human agreement measured once on a seed set | The only honest answer to "why believe this score?". |
| Judge model + version pinned | Swapping the judge changes the meaning of the whole run history. Treat it as an F3 swap. |

Also: the skill that produces an output must not be the skill that grades it.

Upstream evaluators that emit 1–5 floats are binarized at a declared cut before
aggregation — never gate on the mean. Full recipe, including the mapping table:
`references/judge-calibration.md`.

## Question types — relational eval sets

Rows may carry `question_type` (`lookup`, `multi_hop`, `negation`,
`aggregation`, `thematic`). When the process involves relational questions, at
least 30% of the set must be `multi_hop`, `negation` or `aggregation` with
ground truth, and results are scored per type.
`scripts/question_types.py --dataset <rows> [--results <run>]` checks the mix
and scores per type with the entity rule (every expected entity, no wrong
entity of the same type). Untagged datasets of non-relational processes are
`not-applicable`, so the default path is unchanged. Row shape:
`references/dataset-shape.md`.

## How `production-ready` consumes this

`threadlight-production-ready` pillar 6 reads `specs/evals-manifest.json`.

| Manifest state | Pillar 6 behavior |
|---|---|
| Present, fresh, and `verdict == comprehensive` | Flip EVAL findings to verified with manifest/report evidence. |
| Present and `verdict == partial` | Verify passed capabilities; keep advisory or unverified findings open. |
| Present and `verdict == offline-only` | Treat offline evals as present, but re-open continuous-evals schedule/alert/live gaps. |
| Present and `verdict == none` | Re-open EVAL must-fix findings. |
| Missing or stale manifest | Fall back to legacy scoring and delegate remediation. |

Freshness is determined by the consuming scorecard and by this validator's
`latest_eval_run_fresh` capability. Default window: 7 days.

## Relationship to `microsoft-foundry`

`microsoft-foundry` is the deep upstream skill for evaluator selection, rubric
authoring, dataset expansion, and Foundry eval details. `threadlight-evals` is a
thin threadlight pipeline leg: it makes evals a step that runs in the spine,
checks whether the production posture is wired, and emits the manifest the
scorecard understands.

Use both together:

- Use `microsoft-foundry` to author or repair evaluator definitions and datasets.
- Use `threadlight-evals` to verify the pilot has offline, online, alerting,
  freshness, and A/B gate evidence.

## Files

```
scripts/evals_check.py                 # stdlib validator → evals-manifest.json
scripts/question_types.py              # question-type mix + per-type scoring
references/foundry-ce-wiring.md        # Plan A keyless CE wiring snippet
references/ab-comparison.md            # champion-challenger recipe + gates
references/judge-calibration.md        # LLM-as-judge review criteria + 1-5 mapping
references/dataset-shape.md            # held-out dataset row shape
references/evals-manifest.schema.json  # manifest contract
references/fixtures/sample-scheduled/  # passing scheduled/continuous pilot
references/fixtures/sample-manual/     # manual-only pilot with must-fix gaps
tests/test_evals_check.py              # stdlib unittest (no pytest)
tests/test_question_types.py           # pytest
```

## Tests

```bash
cd skills/threadlight-evals
python3 -m unittest discover -s tests -v
python3 -m pytest tests/test_question_types.py -q
```

Expected coverage:

- Scheduled fixture has no `must-fix` findings and gates with exit code `0`.
- Manual fixture reports schedule/alert `must-fix` and gates with exit code `2`.
- Manifest includes schema, required keys, and all capability keys.

## Common gaps and remediations

| Gap | Why it matters | Remediation |
|---|---|---|
| Evals only run manually | Regressions after swaps are not caught. | Add Plan A CE schedule or Plan B cron/ACA Job. |
| Dataset lacks `tool_calls` / `tool_outputs` | Tool-output graders cannot score grounding correctly. | Enrich held-out dataset rows; see `references/dataset-shape.md`. |
| Thresholds absent | Pass/fail becomes subjective. | Add `threshold`, `min_score`, or `min_pass_rate` per scenario. |
| No alert | Failures sit unnoticed in telemetry. | Add Azure Monitor alert or workflow notification for threshold breach. |
| No run history | Reviewers cannot prove evals ran. | Commit latest run JSON under `evals/runs/`. |
| No A/B gate | Model/prompt swaps can regress protected scenarios. | Add `evals/ab/` champion-challenger config. |
| Judge grades without a reference | Scores plausibility rather than correctness; confident wrong answers pass. | Add `expected` to rows *and* interpolate it in the grader prompt; see `references/judge-calibration.md`. |
| Gate reads the mean of a 1–5 scale | A 4.2 mean hides a failing tail. | Binarize per row at a declared cut, then aggregate. |

## Validator behavior

- stdlib-only; Python 3.10+.
- Graceful degradation: uncheckable capabilities become `not-verified`, never a
  crash.
- Read-only unless `--emit` is provided.
- `--emit` writes only the manifest/report artefacts under the target repo.
- `--gate` returns `2` only for `must-fix`; advisory findings remain non-zero in
  the manifest but do not fail the gate.

## See also — official Azure Skills

Threadlight exists to make Microsoft's own platform **trivial to adopt** — never
to replace it. For first-party depth behind this evals leg, reach for the official
**[Azure Skills](https://github.com/microsoft/azure-skills)** catalog. *Further
reading, not a dependency* — Threadlight's guidance stays the source of truth for
the pilot flow:

- **[`microsoft-foundry`](https://github.com/microsoft/azure-skills/blob/v1.2.147/.github/plugins/azure-skills/skills/microsoft-foundry/SKILL.md)** — first-party **batch eval, continuous evaluation, and tracing / observability** surfaces this leg wires (via `microsoft-foundry` + Foundry Continuous Evaluation).
