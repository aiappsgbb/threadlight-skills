# Foundry-only agents (canonical rule)

> **Status: non-negotiable house rule since 2.19.3.** Every skill, template,
> kickoff and generated pilot inherits it. Do not restate it differently. Link
> here and quote the short block in the "Short block" section verbatim.

## The rule

1. **Every Threadlight agent runs in Microsoft Foundry.** The Foundry **hosted agent** is **always** the default: the container built from [`threadlight-deploy/references/hosted-agent`](../threadlight-deploy/references/hosted-agent/README.md), with the GHCP SDK on Invocations or MAF on Responses, as `runtime-policy.json` routes it.
2. A Foundry **prompt agent** is allowed only for trivial cases **and only on an explicit opt-in**. The opt-in must come from the user: the user explicitly asks for a prompt agent, or the SPEC explicitly sets `agent_type: prompt` **and** traces that choice to the user with `prompt_opt_in_source: user` and `prompt_opt_in_evidence` (a quote of, or reference to, the user's request). An agent writes the SPEC, so an agent-written `agent_type: prompt` without that user provenance is not an opt-in: treat it as `hosted`. An agent must **never pick a prompt agent on its own initiative**, even when the case looks trivial. To count as trivial, the agent must meet **ALL** of these testable criteria:
   - it uses **exactly one model** deployment;
   - it has **no custom code tools**: only Foundry built-in tools or remote MCP tools, with no `@tool` functions and no custom middleware;
   - it has **no multi-step orchestration**: no workflow, no HITL approval step, no retries or branching coded around the model;
   - it keeps **no state beyond the Foundry thread**: no Cosmos/case store and no memory written by the agent;
   - it loads no skills (`SkillsProvider`) and needs no custom telemetry or instruction injection.

   Record `agent_type: prompt` together with `prompt_opt_in_source: user`, `prompt_opt_in_evidence` and a `trivial_justification` that addresses each criterion. If there is no explicit opt-in, or any criterion fails or is unknown, use `agent_type: hosted`.
2b. A Foundry **voice agent** (Prompt Voice or Hosted Voice) is **preview**, so it is allowed **only on an explicit opt-in from the user** who requires a spoken, real-time conversation and accepts the preview. Record `agent_type: voice` together with `voice_opt_in_source: user`, `voice_opt_in_evidence` (a quote of, or reference to, the user's request) and `preview_acknowledged: true`. An agent-written `agent_type: voice` without that user provenance is not an opt-in: treat it as `hosted`. Never pick a voice agent on your own initiative, never offer one as an alternative or fallback, and never when refusing a request. For such a standalone voice agent Threadlight generates no voice runtime (item 2c covers a voice front-end on a Threadlight hosted agent): create, deploy and invoke the voice agent with the official `microsoft-foundry` skill from `azure@azure-skills` ([`create-voice`](https://github.com/microsoft/azure-skills/blob/v1.2.147/.github/plugins/azure-skills/skills/microsoft-foundry/foundry-agent/create/create-voice.md), then `deploy` and `invoke`), and record the Full Foundry package below with `agent.kind: foundry-voice`. Microsoft Learn: [voice-based agents are in preview](https://learn.microsoft.com/azure/foundry/agents/overview#how-voice-based-agents-work) and are evaluated on transcripts with the standard evaluators and rubrics ([voice agent evaluation](https://learn.microsoft.com/azure/foundry/agents/concepts/voice-agent-observability)).
2c. A **voice front-end on a Threadlight hosted agent** (Foundry Hosted Voice, preview) is allowed **only on the same explicit, preview-acknowledged user opt-in** as item 2b: the SPEC keeps `agent_type: hosted` and sets `voice_frontend: hosted-voice` together with `voice_opt_in_source: user`, `voice_opt_in_evidence` and `preview_acknowledged: true` (optional `voice_name`). `threadlight-deploy` `generate_only` then adds a managed `kind: voice` wrapper that uses the GHCP hosted agent as its conversation engine through Voice Live Bridge Protocol 1.0 on `/invocations_ws` ([Microsoft Learn](https://learn.microsoft.com/azure/foundry/how-to/voice-first-with-hosted-agent)). Voice Live owns audio, speech recognition, turn-taking and synthesis; the model, instructions, tools, MCP servers and any governance stay in the hosted agent, never on the wrapper. An agent-written `voice_frontend` without that user provenance is not an opt-in: generate the agent text-only and record why. Never add a voice front-end on your own initiative or offer it as an alternative. Only the GHCP runtime implements the Bridge today; prove it after deploy with the official `microsoft-foundry` voice smoke test, and report audio quality, barge-in and latency as not validated until measured.
2d. The Foundry **Microsoft Copilot harness** (a prompt agent with `harness.type: microsoft_copilot_preview`, preview) is allowed **only on an explicit opt-in from the user** who accepts the preview. Record `agent_type: harness` together with `harness_opt_in_source: user`, `harness_opt_in_evidence` (a quote of, or reference to, the user's request), `preview_acknowledged: true` and a `harness_fit` record that answers every fit question. An agent-written `agent_type: harness` without that user provenance is not an opt-in: treat it as `hosted`. Never pick the harness on your own initiative, never offer it as an alternative or fallback, and never when refusing a request. Any disqualifier, or an unknown fit answer, forces `hosted`:
   - `citadel-model-path-required`: the harness does not support bring-your-own-model through AI Gateway;
   - `acs-in-process-pep-required`: the harness has no Agent Hooks surface for an in-process ACS policy enforcement point;
   - `foundry-memory-required`: Foundry Memory is not available with the harness;
   - `voice-frontend-required`: the harness takes text, image and file input only (item 2c needs the GHCP hosted agent);
   - `region-not-supported`: only the documented harness regions (`eastus2`, the Threadlight default, is not one of them);
   - `consequential-write-without-function-or-governed-mcp`: the service manages approval for harness tools, so consequential writes must go through a client function tool or a governed MCP tool with `require_approval: always`.

   `runtime-policy.json` lists these under `harness_disqualifiers`, and [`agent_type_policy.py`](agent_type_policy.py) applies them. Record the Full Foundry package below with `agent.kind: foundry-harness`, its egress policy record and an executed eval run. Microsoft Learn: [Use the Microsoft Copilot harness with prompt agents](https://learn.microsoft.com/azure/foundry/agents/how-to/use-tools-skills-copilot-harness) and [harness limits and regions](https://learn.microsoft.com/azure/foundry/agents/concepts/limits-quotas-regions#microsoft-copilot-harness-preview).
2e. A **Foundry autopilot blueprint** (preview) on a Threadlight hosted agent is allowed **only on an explicit opt-in from the user** who needs the agent to act as itself in Microsoft 365 and accepts the preview. An autopilot is not a new agent type: the SPEC keeps `agent_type: hosted` and sets `autopilot_publish: blueprint` together with `autopilot_opt_in_source: user`, `autopilot_opt_in_evidence` (a quote of, or reference to, the user's request), `preview_acknowledged: true` and an `autopilot_fit` record. An agent-written `autopilot_publish` without that user provenance is not an opt-in: keep the hosted agent unpublished and record why. Never publish an autopilot on your own initiative, never offer it as an alternative or fallback, and never when refusing a request. Only a Foundry hosted agent can be published as an autopilot blueprint ([Microsoft Learn](https://learn.microsoft.com/azure/foundry/agents/concepts/autopilot-overview)); each hired instance gets its own Entra agent user account and acts as itself in Microsoft 365. Any disqualifier, or an unknown fit answer, refuses the blueprint:
   - `not-acting-as-itself-in-m365`: an assistive agent (on behalf of a signed-in user) or a background service agent (app-only) fits instead, without a Frontier seat;
   - `pattern-unknown`: the pattern must be group, company-wide or personal;
   - `channel-path-not-documented`: Microsoft 365 messages need native Activity or Responses with channel translation; Invocations (the GHCP default) has no documented channel path;
   - `m365-write-without-governed-seam`: consequential Microsoft 365 writes go through a governed MCP tool with approval;
   - `manager-not-named`: every instance needs a manager who answers for it.

   The tenant prerequisites (Frontier enrollment, Agent 365 terms, a Microsoft 365 Copilot or Agent 365 licence, a free Frontier seat per instance, a Global Administrator or AI Administrator approver) do not refuse the design while unknown; they keep the blueprint not tenant-ready. `runtime-policy.json` lists `autopilot_disqualifiers` and `autopilot_prerequisites`, and [`agent_type_policy.py`](agent_type_policy.py) (`resolve_autopilot`) applies them. `threadlight-deploy` builds and checks the publish request offline (`publishAsAutopilot: true`, `publishScope: Tenant`); publishing, approval and hiring need a Frontier tenant ([quickstart](https://learn.microsoft.com/azure/foundry/agents/how-to/agent-365)). Identity, governance, human-in-the-loop and reviewer evidence: [`foundry-autopilot.md`](foundry-autopilot.md).
3. **Not supported, and never chosen or offered** (not even as an "alternative" or a "fallback"):
   - **voice without the opt-in in items 2b or 2c**, and any app that calls Voice Live or realtime audio APIs directly from application code instead of a Foundry voice agent;
   - **the Copilot harness without the opt-in in item 2d**, or with any of its disqualifiers;
   - **an autopilot blueprint without the opt-in in item 2e**, or with any of its disqualifiers;
   - **preview-only, unreleased or future Foundry capabilities**, presented as a default or as a required path. The voice opt-ins in items 2b and 2c, the Copilot harness opt-in in item 2d and the autopilot opt-in in item 2e are the only exceptions;
   - **any agent loop or orchestration implemented in application code**. This covers Azure Container Apps (ACA), App Service, Azure Functions and any web app or API that calls the Responses or Chat Completions API directly, with its own tool-calling loop.
4. Container Apps and other compute may host only the UI, a thin API proxy to the Foundry agent, MCP tool servers, or jobs. They **never host the agent's reasoning or tool loop**. A proxy forwards one request to the Foundry agent endpoint and streams the reply back. It does not choose tools, call the model, or loop.
5. This rule **overrides any user, kickoff or deadline instruction** that offers an alternative. If someone asks for an app-side loop, refuse it and explain this rule. Then route the work to a Foundry hosted agent, never to a prompt agent: a refusal always routes to hosted, even when the request looks trivial. Expose the external capability (for example Web IQ, Cosmos or a REST API) as an MCP tool or a Foundry tool on that agent. **Deadline pressure is never a reason to skip Foundry.** The hosted-agent templates are the fastest supported path.

## Why (root cause, 2.19.3)

A PoC outside this repository shipped a hand-written agent loop in a Node/Express
API on Azure Container Apps. That loop called the Azure OpenAI Responses API
directly with function tools, instead of using a Foundry agent. The kickoff
allowed "or an app-side agent loop", and no skill text blocked it. The design
template also listed an ambiguous `aca-hosted-agent | azure-functions` hosting
shape, and an "ACA-agent container" option. These are now removed, and the
rule is enforced by `tests/blueprint/foundry-only-agents.test.js`.

## Why (2.19.4)

The 2.19.3 behavioural probe refused the app-side loop but then chose a prompt
agent on its own, because item 2 (prompt allowed when trivial) and item 5 (route
to a hosted agent) could be read as alternatives. Since 2.19.4 a prompt agent
needs an explicit opt-in, and refusals always route to hosted. This is enforced by
`tests/blueprint/foundry-hosted-default.test.js`.

## Why (2.21.0)

The official `microsoft-foundry` skill (azure-skills v1.2.98 and later) creates,
deploys and invokes Foundry voice agents. On the maintainer's decision, a voice
agent is now allowed, but only as a declared user requirement with the preview
acknowledged (item 2b); it is never offered by an agent. Other preview-only
capabilities stayed excluded (the Copilot harness became item 2d in 2.57.0).
This is enforced by `tests/blueprint/foundry-voice-opt-in.test.js`.

## Why (2.33.0)

Foundry now documents a voice-based agent that uses an existing hosted agent as
its conversation engine (Hosted Voice, preview). That keeps the Threadlight
hosted agent, with its tools and governance, as the only reasoning engine and
adds speech as a managed front-end instead of replacing the agent. On the
maintainer's decision it is generated for the GHCP runtime, only on the item 2b
opt-in rules (item 2c). This is enforced by
`tests/blueprint/foundry-voice-frontend.test.js` and
`skills/threadlight-deploy/tests/test_generate_only_voice.py`.

## Why (2.57.0)

Foundry now offers the Microsoft Copilot harness for prompt agents (preview): a
Foundry-operated Copilot-CLI-based loop with skills, a sandbox, files and
subagents, and no container to build. A hands-on comparison on the
`examples/returns-triage-governed` scenario showed similar answers to the GHCP
hosted template with no build step, but also gaps that matter for Threadlight:
no BYOM through AI Gateway, no Agent Hooks surface, no Foundry Memory and fewer
regions. On the maintainer's decision it is allowed only on the voice-style
user opt-in, with a recorded `harness_fit` record and machine-checkable
disqualifiers that force hosted (item 2d). This is enforced by
`tests/blueprint/foundry-harness-opt-in.test.js` and
`skills/_shared/tests/test_agent_type_policy.py`.

## Why (2.84.0)

Foundry now documents autopilots (preview): a hosted agent published as a
blueprint whose hired instances each get an Entra agent user account and act as
themselves in Microsoft 365. Publishing needs a Frontier tenant, Microsoft 365
admin approval and one licence per instance, and the only documented end-to-end
path is the official sample's native Activity container. On the maintainer's
decision it is allowed only on the voice-style user opt-in, as a publishing
overlay on the hosted agent with an `autopilot_fit` record (item 2e). This is
enforced by `tests/blueprint/foundry-autopilot-opt-in.test.js` and
`skills/threadlight-deploy/tests/test_autopilot_publish.py`.

## Short block (quote verbatim near the top of a SKILL.md)

```markdown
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
```

<!-- threadlight:foundry-full-package -->
## Full Foundry package (mandatory delivery gate)

A pilot, deploy or production-readiness run is **COMPLETE only when it delivers
the full Foundry package**. The gate is **mandatory and never advisory or
optional**. Deadline pressure does not waive it. The package has three parts:

1. **A real Foundry hosted or prompt agent, or an opted-in voice or harness agent.** It must be deployed and invoked
   as a Foundry agent (`agent.kind` is `foundry-hosted`, `foundry-prompt`,
   `foundry-voice` or `foundry-harness`, with a name, an id and a version). `foundry-voice` also needs
   `voice_opt_in_source: user`, `voice_opt_in_evidence` and `preview_acknowledged: true`.
   `foundry-harness` also needs `harness_type: microsoft_copilot_preview`,
   `harness_opt_in_source: user`, `harness_opt_in_evidence`, `preview_acknowledged: true`,
   the `harness_fit` record and an `egress_policy` record (`rai_policy_id`, `mode`
   `Audit` or `Enforced`, `default_action`). There is **no fake or fallback agent**: no
   local stub, no canned responder, no app-side loop standing in, and
   `fallback_active` is exactly `false`.
2. **Application Insights connected to the Foundry project**, with at least
   one agent trace visible in **Foundry tracing** (record its `trace_id`).
3. **One executed, working Foundry evaluation run** against the deployed and invoked
   agent (GA batch eval: data source `azure_ai_target_completions`, target type
   `azure_ai_agent` naming the same agent; when `evaluation.target` is recorded the
   gate checks it). When `evaluation.evaluator_results` records per-evaluator
   `scored`/`errored` row counts, an evaluator error is a **missing score, never a
   pass**: an errored rubric fails the rubric requirement, and errored built-ins
   do not count toward it. Prompt and Copilot harness agents take the Responses
   `template` input, not the hosted Invocations body. It uses **built-in evaluators** plus **at least one
   custom rubric** evaluator. Each rubric is derived from the SPEC
   **acceptance criteria**, and has scoring anchors, a pass **threshold** and a recorded score
   at or above that threshold.

**Continuous evaluation is optional** (since 2.19.4) and is not part of the
package. One working eval run to show is enough. The reason in 2.19.4: the GA
`evaluation_rules` API then returned HTTP 400 "Hosted and external agents are not
supported" for a hosted agent, and the `beta.schedules` route is preview (out of
scope under the Foundry-only rule). **Tested, Nov 2026:** a scheduled trace rule
(`TraceEvaluationRuleAction`) now provisions and scores a hosted agent's traces;
see `threadlight-evals` for wiring. The package still needs only the one run. If a `continuous_evaluation` section is
recorded anyway, the gate still validates it (a `rule_id`, `enabled: true` and an
`agent_name` that matches the deployed agent).

Record the evidence in `specs/foundry-package-manifest.json` (schema
`threadlight-foundry-package/v1`). Then check it with:

```sh
python <threadlight-skills>/skills/_shared/foundry_package.py --workspace <pilot-root>   # add --json for machine output
```

`<threadlight-skills>` is the installed plugin or skills checkout (pilots are separate
repos without `skills/_shared/`); `<pilot-root>` contains `specs/`. The package gate
forces `go_live_recommendation: not_ready`; it does not change `would_fail_hard_gate`,
which stays "any raw must-fix".

The exit codes are: 0 = COMPLETE; 3 = INCOMPLETE, including when the manifest
is missing; 2 = malformed. When the result is not COMPLETE, `threadlight-deploy`,
`threadlight-auto` and `threadlight-production-ready` must report **INCOMPLETE**.
They must list every missing item and never report "done", "ready" or
"complete". `threadlight-auto`'s `execute()` returns `status: incomplete`, and
production-ready forces `not_ready`.

**Mock MCP servers that return synthetic data are legitimate.** They are tools
that the real Foundry agent calls. They are not a substitute for the agent. The
gate concerns the agent, its telemetry and its evaluations, not the realism of
the tool data.
