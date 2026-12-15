# Changelog

All notable changes to this repository are documented here. Format
follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versions on individual skills live in their `SKILL.md` `metadata.version`
field.

## [Unreleased]

### 2.91.0: live-run fixes: evals stage passes, workspace builds, automatic ACA fallback, demo asks less

- **Why.** Live run 15/12 (2.90.0, three arms on an internal test subscription, n=1 each): every
  arm ended "blocked at evals"; the workspace image build failed; Container
  Apps in swedencentral failed or stayed `Updating` for about 30 minutes and
  the fallback was manual; a reused DataZoneStandard deployment was blocked by
  a GlobalStandard quota probe; ops alerts with an empty mailbox failed
  `azd up`; `cost_projection` was re-handed forever; the 13-field cost wizard
  was half of the SE questions in a demo; rubric evals hit 429/500 and a
  Citadel-only account had no judge; the APIM key stayed in the contract
  deployment record (A7); Work IQ surfaced other engagements; the NET-502
  gateway trace was never run.
- **Evals stage** (`threadlight-auto` 1.11.0). The planner accepts the
  EVAL-106..109 gate capabilities `evals_check.py` emits (validated when
  present); a contract test runs `evals_check` output through the planner.
- **Workspace build** (`threadlight-deploy` 1.16.0). The root `.dockerignore`
  allowlists `src/workspace/` when the chat workspace is generated.
- **Container Apps region fallback (F-24).** `hooks/aca-region.sh` runs before
  every provision in both profiles (Fast-PoC gains `acaLocation`); an
  environment in a non-terminal state past `THREADLIGHT_ACA_STUCK_MINUTES`
  (default 15) counts as no capacity; `--run` applies the fallback for
  demo-sandbox/customer-pilot (same residency, only the environment moves,
  recorded in `recovery_events`) and stops for production-bound. The preflight
  fix line stays inside the declared residency.
- **Reuse preflight.** SPEC § 11f reuse makes `model_quota` check that the
  reused deployment exists (`az cognitiveservices account deployment show`)
  instead of GlobalStandard quota.
- **Ops alerts.** Off for a demo sandbox without a mailbox; on with a mailbox
  or for customer-pilot/production-bound. `THREADLIGHT_OPS_ALERTS` still wins.
- **Deploy time.** `--complete-stage deploy` (now for every deploy), the `--run`
  handoff and the postdeploy hook record the deploy time `cost_projection` reads.
- **Extra tags.** `THREADLIGHT_EXTRA_TAGS="k=v k2=v2"` reaches every resource,
  the workspace module and the resource group, in both profiles.
- **Cost wizard** (`threadlight-consumption-iq` 0.6.0). A demo sandbox gets the
  wizard defaults, recorded as `profile_source: wizard-defaults`; `--ask` asks.
- **Eval robustness.** `run_evals.py` retries 429 with backoff and half the
  rows per run (bounded), retries a service 500 once and then reports
  `service_error` (exit 2), and takes a declared judge
  (`THREADLIGHT_EVAL_JUDGE_MODEL`, SPEC `eval_judge_deployment`); a connected
  model judges built-ins only, so the rubric stops early. The Citadel gate in
  `threadlight-design` 1.20.0 asks for the judge at design time.
- **A7** (`threadlight-citadel-spoke` 2.2.0). `purge_deployment_record.py`
  deletes the contract deployment record after deploy and verifies with
  `az deployment sub show`.
- **Work IQ filter.** Step 1a asks only about the named customer/process,
  discards other engagements before showing, shows kept rows and the discard
  count, never surfaces another customer.
- **NET-502 in `--run`** (`threadlight-production-ready` 0.20.0). A mandatory
  gateway adds a `gateway_trace` handoff after Invoke and before Evals;
  `collect_gateway_trace.py --from-azd --latest` (and `--list-roles`) finds the
  inputs.
- **Not verified live.** All of the above is offline (mocked `az`/`azd`/HTTP);
  the 2.91.0 live rerun follows.

### 2.90.0: correctness: Responses opt-in, proven gateway path, checked citations, valid eval judges, verified teardown, held-out gate

- **Why.** v6 items 8 to 13 (field test, December 2026): the Copilot SDK +
  Responses tuple was `not-implemented`; a mandatory model gateway was never
  proven (NET-502 only `not-verified`); the Full arm cited a policy clause it
  never retrieved (Q07); the Agentic Loop SDD eval judge got empty TOOL_CALLS
  and failed retrieval rows; private resource groups stayed alive until the
  Foundry accounts were purged; the held-out split (EVAL-107) was never used.
- **Responses opt-in** (`threadlight-deploy` 1.15.0, `threadlight-design`
  1.19.0). `THREADLIGHT_AGENT_PROTOCOL=responses` makes the GHCP container
  compose `InvocationAgentServerHost` + `ResponsesAgentServerHost`
  (`azure-ai-agentserver-responses` 2.4.0) and serve `/responses` next to
  `/invocations` on the same Copilot conversation logic; chained turns
  continue their session. `generate_only.py --protocol responses` (or
  `protocol: responses` in `specs/foundation.md`) declares both protocols and
  adds the hashed pin. The tuple moves to `compatible_combinations`
  (`copilot_sdk_responses`: tested offline, not verified live).
- **Citation check.** `THREADLIGHT_CITATION_CHECK=drop|mark|off` checks every
  bracketed document citation against the turn's tool results and removes or
  marks the ones not retrieved; the turn span records the counts. generate-only
  sets `drop` for grounded pilots (`--citation-check` overrides).
- **Gateway proof** (`threadlight-production-ready` 0.19.0). New
  `scripts/collect_gateway_trace.py` (read-only KQL, run after deploy) writes
  `evidence/gateway-trace.json`; NET-502 passes on a correlated agent →
  gateway → model trace and is must-fix when the gateway is mandatory (SPEC
  § 11b hub with model traffic, or a private-profile model gateway) and the
  trace is missing or uncorrelated; otherwise not-verified. This supersedes B5
  for mandatory gateways only.
- **Eval judges** (`threadlight-evals` 0.6.0). Built-ins get explicit mappings
  with their documented inputs only (task adherence never maps `tool_calls`;
  `tool_definitions` come from the dataset). A tool-using gate pairs the rubric
  with `builtin.tool_call_accuracy`. `eval_yaml.py validity` marks a run INVALID
  (exit 3) when rows with tool calls reached the judge with empty TOOL_CALLS;
  `evals_check.py` excludes INVALID runs from the gate mean and reports EVAL-109
  must-fix. Sanitized Agentic Loop SDD export in
  `references/fixtures/al-sdd-task-adherence/`.
- **Teardown.** generate-only ships `scripts/teardown.py`: dry run by default;
  `--yes` deletes agent → container apps → private endpoints → Foundry accounts
  (delete + purge) → resource group, then verifies `az group exists` and
  `list-deleted`. It deletes only resources tagged with the azd environment and
  never a reused resource or a resource group it does not own.
- **Held-out gate by default.** With >= 50 golden rows generate-only (and so
  Auto's deploy stage, `threadlight-auto` 1.10.0) writes `evals/azure.eval.yaml`
  with the ~30 % held-out split; below that `specs/deferred-steps.md` says so.
- **Expert path kept.** Invocations stays the default protocol; the citation
  filter can be switched off; teardown is dry-run unless `--yes`; the eval gate
  YAML stays editable (`--gate-builtin`).
- **Not verified.** Everything is offline (mocked SDKs, fixture traces, fake
  az/azd). No live Responses endpoint, gateway trace, eval run or teardown ran.

### 2.89.0: the canvas opens and follows the run; a demo check for demo day

- **Why.** v6 items 6 and 7. In the December field test the Agentic Loop canvas
  opened by itself and showed progress; the Threadlight Lifecycle Canvas was
  opened by no skill and showed no `--run` state. A cold MCP start gave a wrong
  answer in a demo, and there was no warm-up command, no "is it still up" check
  and no recorded fallback.
- **Canvas** (`threadlight-auto` 1.9.0). Auto opens the `threadlight-lifecycle`
  canvas (`open_canvas`) before the first `--run` when the host offers it, and
  keeps going in chat when it does not. The Canvas shows the `run` block of
  `.threadlight/auto-next.json`: what runs now (stage and skill) or where the
  run stopped and its fix, the time to the first answer, and an **Open the
  demo** link. `orchestrator.py --run` records `run.demo_url` (a plain https
  URL, only for a DNS host name in `WORKSPACE_FQDN`) and `run.demo_private`,
  and replaces `auto-next.json` in one rename so the live watcher never reads
  half of it. **Refresh the plan** asks chat to continue a `--run` loop with
  `--run`, so its status survives.
- **Security model kept.** Open the demo is a plain link, not an intent: the
  Canvas spawns nothing, adds no endpoint and never reads `.env`; it shows the
  link only for an `https` URL without credentials or port (projector and page
  both check it), with `rel="noopener noreferrer"`, and every response now sets
  `Referrer-Policy: no-referrer` so the capability token never leaves.
- **Demo check** (`threadlight-deploy` 1.14.0). generate-only ships
  `scripts/demo_check.py` (standard library + azd): it warms the MCP server and
  the agent, asks the SPEC § 9 demo question, checks the answer cites a business
  rule and the chat page returns 200, prints PASS/FAIL with the time, and with
  `--orchestrator <path>` records `--run --first-answer demo-check`. DEPLOY.md
  *How to demo it*: run it 10 minutes before and record a backup video of one
  good answer.
- **Expert path kept.** The canvas stays optional; `--commit`, `--dry-run` and
  single skills are unchanged; the demo check is optional and changes nothing
  in Azure (`--no-warm`, `--question`, `--cite`, `--timeout`).

### 2.88.0: fast first answer: reuse what exists, measure the path to the first answer

- **Why.** In the December field test Agentic Loop Rapid reached a first answer
  in the browser in about 1h40 by reusing an existing Foundry project;
  Threadlight Fast-PoC took about 3h and always provisioned a new account,
  project and model. generate-only had no way to reuse one, and no run recorded
  how long the path to the first answer took.
- **Reuse** (`threadlight-deploy` 1.13.0, Fast-PoC profile).
  `generate_only.py --existing-project <resource id> --existing-model-deployment
  <name>` and `--existing-search <resource id>`, defaulting to SPEC § 11f
  `existing_foundry_project` / `existing_model_deployment` /
  `existing_search_service` (a flag wins, `none` turns one off). The generated
  `infra/main.bicep` references them with `existing` and adds only role
  assignments on them through `pilot/infra-reuse/` modules deployed in their
  resource group (Foundry User for the deployer and the chat workspace identity,
  Search Index Data Reader for the project identity, the two Search roles for
  `scripts/foundry_iq_setup.py`; `THREADLIGHT_REUSE_DEPLOYER_ROLES=false` when
  the deployer already holds them). No account, project, model deployment,
  guardrail policy or search service is created or changed. `hooks/reuse-guard.sh`
  stops `azd provision` and `azd down` when `AZURE_RESOURCE_GROUP` holds a
  reused resource, because `azd down` deletes that whole resource group. A
  project needs its deployment. Refused with `--profile private` (hosted-agent
  network injection is set only when an account is first created, Learn
  agents/how-to/virtual-networks) and for `agent_type: harness`. The
  `threadlight-workspace-ui` 1.4.0 `chat` module gains `assignProjectRole`
  (default true) so the caller can grant the role on a project in another
  resource group.
- **Reused by default** (`threadlight-design` 1.18.0, `threadlight-auto` 1.8.0).
  A Foundry project named in the brief or given by the SE goes to SPEC § 11f
  (Demo brief defaults); the structured override gains `foundry_project`,
  `model_deployment` and `search_service`. The preflight does not ask for model
  quota when an existing deployment is reused.
- **Demo link first.** The stage order is unchanged: the demo link exists after
  `deploy` and is reported on every status line before the advisory stages
  (`cost_projection`, `agentops`, `evals`, `redteam`); a test pins it. The pilot
  infra's explicit `dependsOn` serialise only writes that conflict on one
  account (pinned by a test); reuse removes that chain.
- **Timing.** `orchestrator.py --run` writes `.threadlight/auto-timing.json`
  (per-stage handoff start and end, preflight probes, `demo_link_at`,
  `first_answer`, `time_to_first_answer_seconds`); `--run --first-answer
  invoke|demo-check` records the first answer, otherwise the invoke evidence
  does. The done status prints `first answer after …`. Any speed-up is measured
  in the live before/after run, not claimed here.
- **Expert path kept.** Without reuse inputs the generated infra is
  byte-identical to the pilot; the private profile is unchanged; `--dry-run`,
  `--commit` and single-skill calls are unchanged.

### 2.87.0: one command that runs to the end, and a preflight that fails in minute one

- **Why.** In the December field test both Threadlight runs used the planner
  only with `--dry-run` and the agent drove the skills by hand; capacity and
  PyPI problems surfaced mid-build, not before it.
- **`orchestrator.py --run`** (`threadlight-auto` 1.7.0). Drives the existing
  `execute()` DAG with a handoff worker: each call hands the first runnable
  stage to the coding agent (skill, what to do, completion command) in
  `.threadlight/auto-next.json` and prints one line,
  `STATUS: done | waiting on <stage> | blocked at <stage>`, with the next step
  and the demo URL (`WORKSPACE_FQDN`) once the azd env has it. The agent keeps
  calling it until done or blocked. Every call replans from the artifacts on
  disk, so a dropped session resumes where it stopped; a deployment with
  `AGENT_FQDN` is never provisioned again, and governed deploy attempts keep
  their start/complete records. The same stage handed off three times without
  passing evidence stops as blocked (`--retry-stage` hands it off again).
  Exit codes: 0 done, 3 waiting, 1 blocked.
- **Executable preflight** (`references/preflight.py`). Read-only, before
  anything is created: CLI versions and the `azure.ai.agents` extension, az/azd
  sign-in and subscription, model quota in the region, Container Apps in the
  region for every profile (read-only F-24 signals, `THREADLIGHT_ACA_CAPACITY_PROBE`),
  Owner or Contributor + User Access Administrator, pip index reachability
  (when public PyPI fails it proposes the proxy in `THREADLIGHT_PYPI_PROXY`,
  never a default), Docker only for local builds. One fix line per gap;
  `--run` stops on a blocking gap and reuses a passing report for an hour.
- **Expert path kept.** `--dry-run`, `--commit`, `--start-stage` /
  `--complete-stage` and single-skill calls are unchanged; `--skip-preflight`,
  `--skip-probe <name>`, `--region`, `--model` and `--subscription` override
  the defaults.

### 2.86.0: demo chat by default for a demo sandbox, customer context from Work IQ first

- **Why.** In the December field test the Agentic Loop plugin gave the SE a
  page to open and ask questions in about 1h40; Threadlight Fast-PoC took
  about 3h00 and had no UI. The chat was generated only when SPEC § 8 named
  a web channel, and no Threadlight skill used Work IQ.
- **Demo default** (`threadlight-design` 1.17.0, `threadlight-deploy`
  1.12.0, `threadlight-workspace-ui` 1.3.0). For a demo sandbox
  (§ 11f `deployment_target: demo-sandbox`, or Fast-PoC) whose § 8 names no
  channel, design writes a web chat in § 8 as a declared default; generate-only
  applies the same default when § 11f says `demo-sandbox` and § 8 names no
  channel. A declared voice, Teams/Microsoft 365, email or API-only channel,
  or § 8b `Workspace shape: none`, still means no workspace (D3). DEPLOY.md
  gains *How to demo it*: laptop IP in the allow-list, warm-up, URL
  (`WORKSPACE_FQDN`), one example question, what to show (answer and
  sources). The chat keeps the IP allow-list; no Entra sign-in is added.
- **Customer context** (`threadlight-design` Step 1a). When the brief names a
  customer or a process, design queries the `workiq` MCP server for meetings,
  mails, chats and documents, shows each finding with its source type for
  confirmation, never copies confidential content, personal data or secrets,
  and continues when Work IQ is unavailable or needs consent. It then asks only
  what changes the build and reports per run in the SPEC § 13 *Customer context
  report* (from Work IQ / asked / defaulted). Opt-out: "skip Work IQ" or
  `customer_context.workiq: skip`.
- **Auto entry** (`threadlight-auto` 1.6.0). A one-sentence demo brief goes to
  design as it is; the structured override gains optional `mode`, `channel`,
  `network`, `gateway` and `workiq`; the closing report gives the demo URL and
  the customer context report.

### 2.85.1: patched aiohttp in the chat workspace shape

- **Why.** 2.85.0 added `aiohttp` to the chat workspace image (A5, needed by
  `azure.identity.aio`) at 3.11.18, which opened 50 Dependabot advisories
  (17 high) on `shapes/chat/requirements.txt`.
- **Fix** (`threadlight-workspace-ui` 1.2.1). Pin `aiohttp==3.14.5`, the
  repo's reviewed floor already used by local-test, govern and the GHCP locks;
  `requirements.lock` recompiled with sha256-only hashes (`multidict` 7.2.1),
  hashes checked against PyPI. A shape test now rejects aiohttp below 3.14.5,
  and the SKILL.md dependency floor for hand-written workspaces is 3.14.5.
- **Not changed.** Workspaces already generated from 2.85.0 keep 3.11.18
  until regenerated or edited; rebuild their image after updating the pin.

### 2.85.0: fixes from the December field test (gap review A1-A13, B1-B9, C1-C4)

- **Why.** An end-to-end test on 10 Dec (HR policy pilot, Fast-PoC and Full,
  private profile, unattended agent runs, n=1 each) reached a deployed private
  pilot in both arms, but hit seams between skills, ACA capacity and noisy
  production-ready findings. Every item was re-checked on 2.84.0 before fixing.
- **Production-ready precision** (`threadlight-production-ready` 0.18.0). The
  SPEC § 12 parser reads the design template (`- **rto**: \`4h\``) and SRE-001
  rejects `TBD`; HITL counts only real approval gates and HITL-101..103 are
  not-applicable without them; COST-001 reads the template's pricing plan; ARM
  `condition` is honoured and a keyless design without Key Vault makes the KV
  checks not-applicable; NET-502 is `not-verified`; vendored catalog copies are
  not scanned; SEC-007 reads git-tracked files only and ignores the App Insights
  connection string; `[ctx] probe-sub=` shows the probe subscription and a live
  run stops on a mismatch with the azd env. New IAM-010 (MCP without auth inside
  the VNet: fine for a pilot, blocks production; 201 findings). Role assignments
  described `threadlight-declared-exception:` are reported, not must-fix. An
  end-to-end test runs the filled SPEC template through every pillar.
- **Design and Citadel** (`threadlight-design` 1.16.0, `threadlight-citadel-spoke`
  2.1.0). When SPEC § 11b makes the hub mandatory for model traffic and the
  framework is the Copilot SDK, design stops for a choice (MAF or a declared
  route); the spoke no longer imposes Option B on that runtime, and the keyless
  Entra-token route is documented as not proven. Copilot SDK + Responses is an
  explicit design question (the GHCP template serves Invocations only). Private
  profile + demo asks for the access path (SPEC § 13). Option C warns that the
  APIM key stays in deployment history. SPEC § 11f gains `mcp_auth`.
- **Deploy and generate-only** (`threadlight-deploy` 1.11.0,
  `threadlight-workspace-ui` 1.2.0, `threadlight-safe-check` 1.5.0,
  `threadlight-ground` 0.2.2). The official `foundry-iq` skill owns the
  knowledge base, and `scripts/foundry_iq_setup.py` is generated when § 11c
  selects `foundry-iq-index`. A ready `chat` workspace shape is generated only
  when SPEC § 8 declares a web channel (never for voice, Teams or API-only).
  postdeploy skips the agent grant on service-only deploys; `vnet_run sync`
  merges host-only `AGENT_*`/`SERVICE_*` values; safe-check records a private
  channel as not reachable from here instead of a gap; the MCP cold-start gotcha
  says it yields an error answer, and DEPLOY.md gets a warm-up before demos.
  Citadel handoff follows SPEC § 11b. Full mode enables ops alerts and, for
  grounded pilots, document attack detection.
- **Pilot infrastructure and region** (`threadlight-auto` 1.5.0). Optional
  `acaLocation` moves only the Container Apps environment to a peered VNet in
  another region (region in the name), with a capacity probe and F-24. Fallback
  follows the SPEC: automatic and recorded for demo-sandbox/customer-pilot, same
  geography when a residency is declared, stop and ask for production-bound; the
  F-03 quota fallback is constrained the same way. Model deployments declare
  `raiPolicyName`; optional ops alerts, action group and budget; Key Vault purge
  protection; the jumpbox Contributor is a declared exception.
- **Evals and red team** (`threadlight-evals` 0.5.0, `threadlight-redteam`
  0.3.0). EVAL-104 needs a real alert artifact, not prose, and the Copilot
  runtime cache is ignored. The red-team report records the evidence source per
  category; a shipped deterministic reference probe does not count refusals as
  injections; scans without a declared tool are `not-verified`.
- **Not verified / out of scope.** No Azure resource or live run: the keyless
  Citadel route for the Copilot SDK, peerings after re-provision, the budget
  start date and the jumpbox minimal-role set remain unproven. The same
  APIM-key fix is needed in the personal `citadel-spoke-onboarding` skill
  (outside this repo).

### 2.84.0: Foundry autopilot blueprints (preview), opt-in guidance and offline checks

- **Why.** Foundry now documents autopilots: a hosted agent published as a
  blueprint whose hired instances each get an Entra agent user account and act
  as themselves in Microsoft 365
  ([overview](https://learn.microsoft.com/azure/foundry/agents/concepts/autopilot-overview),
  [quickstart](https://learn.microsoft.com/azure/foundry/agents/how-to/agent-365),
  [lifecycle](https://learn.microsoft.com/azure/foundry/agents/concepts/autopilot-lifecycle)).
  Neither the official skills nor awesome-gbb covered it, and
  `threadlight-auto` claimed the bare word "autopilot".
- **Rule** (`foundry-only-agents.md` item 2e). `autopilot_publish: blueprint`
  keeps `agent_type: hosted` and needs the user's explicit, preview-acknowledged
  opt-in plus an `autopilot_fit` record; never on the agent's own initiative.
  `runtime-policy.json` adds `autopilot_disqualifiers` (not acting as itself,
  unknown pattern, undocumented channel path such as Invocations, ungoverned
  Microsoft 365 writes, no manager), `autopilot_prerequisites` (Frontier,
  Agent 365 terms, licence, seat, Global or AI Administrator approver: unknown
  keeps the blueprint not tenant-ready) and the documented publish API.
  `agent_type_policy.py` gains `resolve_autopilot`, `autopilot_fit_verdict` and
  `--autopilot-json` / `--autopilot-verdict-md`.
- **Skills.** `threadlight-qualify` 0.2.0 writes an `autopilot` block (assistive
  vs background service vs autopilot, pending prerequisites, one Frontier seat
  per instance, seat pricing not documented). `threadlight-design` 1.15.0
  templates record the fields and the verdict block. `threadlight-deploy` 1.10.0
  adds `scripts/autopilot_publish.py` (build and `--check` the publish request:
  `publishAsAutopilot: true`, `publishScope: Tenant`, Learn's `appVersion` rule,
  https URLs, no secrets) and `generate_only` writes `autopilot/` with a runbook
  only on the opt-in, fails on a rejected request and removes its files when the
  opt-in is withdrawn. New `_shared/foundry-autopilot.md` covers identity,
  governance (consent governs the token, block asymmetry, retire vs delete),
  human in the loop and reviewer evidence; `threadlight-govern` 2.2.1,
  `threadlight-hitl-patterns` 1.2.1, `threadlight-safe-check` 1.4.2 and
  `threadlight-production-ready` 0.17.1 point to it. `threadlight-auto` 1.4.3
  routes "Foundry autopilot" to `threadlight-deploy`.
- **Open runtime question.** Publishing a Threadlight MAF (Responses) or GHCP
  (Invocations) hosted agent as an autopilot is not documented; the only
  documented path is the official sample's native Activity container with
  `digital_worker_type: m365`. The guidance says so and refuses Invocations.
- **Scope.** Offline only: no Azure resource, publish call or tenant change.
  Live publish, approval and hiring need a Frontier tenant and stay unverified.
- **Guard.** `tests/blueprint/foundry-autopilot-opt-in.test.js`,
  `skills/threadlight-deploy/tests/test_autopilot_publish.py`, qualify autopilot
  tests and a routing probe for "Foundry autopilot blueprint".

### 2.83.0: dependency and official-skills refresh, governed runtime on MAF 1.22

- **Why.** Pins had drifted far behind upstream (MAF core 1.14 vs 1.27,
  `microsoft/azure-skills` v1.2.113 vs v1.2.147) and Dependabot reported 55
  open alerts on `main` (1 critical: PyJWT in the governance control plane).
  This release moves everything that can move without a major upgrade.
- **Official skills.** Lock moves to `microsoft/azure-skills` **v1.2.147**
  (`dae32bf5`; azure 1.2.147, azure-cost 1.0.30, foundry-iq-skills 0.3.8),
  regenerated with `scripts/verify_official_skills_lock.py`. Voice paths that
  moved under `voice-agent/` are remapped; links point to v1.2.147; the
  v1.2.113 presenter pin stays read-only accepted in
  `presenter-deployment-pin-legacy.json`. Residual exceptions re-checked at
  v1.2.147; none lifted.
- **Security.** PyJWT 2.13.0 → 2.15.1 (critical and high advisories),
  aiohttp 3.14.3 → 3.14.5, mcp 1.29.1 → 1.30.0, setuptools build pin
  83.0.0 → 84.2.1, dompurify 3.4.15 → 3.5.0 (Playwright tests only).
  **cryptography stays 49.0.0**: `agent-governance-toolkit-core` 5.0.0 requires
  `cryptography<50`, so the documented disposition in the control-plane
  README still applies.
- **Runtime pins.** MAF core 1.14.0 → **1.22.0**, Foundry 1.11.0 → **1.14.1**,
  hosting 1.0.0b260813 → **1.0.0b261015**, ACS 0.3.1b0 → **0.3.1b1**, Microsoft Copilot SDK 2.0.1 →
  **2.0.6** (latest on the approved package feed; newer releases are inside
  the 7-day quarantine). Governance pin wheels and SHA-256 from PyPI;
  hashed locks regenerated with `uv pip compile`. `azure-ai-projects` stays
  **2.3.0**: the governance hosted lifecycle and the safe-check collector
  check that exact version (the validated wire contract).
- **CI.** The governance runner's wheelhouse now pins the GA Agent Server
  line from `pyproject-maf.toml` (hosting b261015 declares Responses
  `>=2.2.0b1`, which otherwise pulls prerelease Agent Server packages); the
  GHCP host generator drops every MAF-only line of the cohort; the
  `native-skill-approval` job installs the quickstart with its own pins.
- **Two breaks found and fixed offline.** (1) MAF 1.22 binds a local approval
  response to the `AgentSession` that recorded the request; the quickstart
  now runs a turn on one session and resumes on it (`approvals.py`,
  Streamlit UI), and a resume without that session is an explicit error.
  (2) `agent-framework-openai` 1.17+ re-sends each finished function call with
  `merge_mode="replace"`, which hosting before 1.0.0b261208 appends to the
  streamed arguments (duplicated JSON, caught by `test_maf_template_runtime`).
  Hence Foundry 1.14.1 and a direct `agent-framework-openai==1.16.0` pin, plus
  `openai==2.54.0` in the governed MAF cohorts.
- **Governed runtime ported to MAF 1.22** (`maf_agent_hooks_acs.py`), same
  security properties. (1) The auto-invocation loop now forwards arguments
  that failed preparation to function middleware for repair, so invalid or
  undumpable arguments of a selected tool reached `pre_tool_call` and the
  effect; a host gate ahead of the hooks bundle now ends that call with the
  private `threadlight:invalid_arguments` result before any hook, ACS
  evaluation or effect. (2) The native buffered output gate, shutdown and
  persistence release now apply to the outermost run stream, so the per-update
  output recheck ran before the native verdict; it is now a release hook after
  the native one, with native finalization hooks inside the run scope.
  Tests that read codes from `to_json()` now read the in-memory
  `function_result.exception` (MAF 1.22 redacts it when serializing), and
  native baselines follow MAF 1.22 (async failures count toward
  `max_invocation_exceptions`, arguments are validated once per call, the
  no-middleware path turns a validator's termination into an error result).
  Locally in Docker, no Azure: `governance-runtime` 522 controls, gateway 181,
  CTK 47/47; `native-generation` `--deployment` 1594 passed plus the local
  pre-deploy gate and `--native-local` 34 passed.
- **Left for a separate upgrade (majors).** `azure-ai-projects` beyond 2.3
  (re-validate the hosted lifecycle; 2.5+ requires openai 3), openai 3, mcp 2 (required by hosting 1.0.0b261022+),
  `agent-framework-foundry` 2.0, and Agent Hooks SDK 0.1.0a5 → 0.1.0b3 (new
  spec version and CTK vectors).
- **Quickstart** 0.1.4 (`threadlight-local-test` 1.4.2): `constraints.txt`
  regenerated for linux x86_64 CPython 3.13.
- **Evidence.** Local, offline, through the approved package feed: quickstart
  77 tests and `--check`; MAF template runtime 7/7 on a real install;
  governance and governance+MAF cohorts resolve for linux x86_64; `npm ci`
  verifies the updated lock. No Azure or live model call; live evidence
  recorded on earlier versions (for example SDK 2.0.1 runs) is unchanged.

### 2.82.0: token economics ported into consumption-iq, router-bench, design and production-ready

- **Why.** Threadlight answered *how much* a pilot costs (`threadlight-consumption-iq`)
  and *which model* (`threadlight-router-bench`) but not *why a task needs the tokens
  it pays for*. The awesome-gbb token economics guidance (1.2.2, commit `88d66161`)
  had no official equivalent at azure-skills `v1.2.113` (re-checked at `v1.2.147`),
  so per the official-first policy it is ported as a Threadlight-owned reference,
  not a new skill.
- **Change.** New `skills/threadlight-consumption-iq/references/token-economics/`
  (README + MIT `PROVENANCE.md`): per-inference cost model, cost per correctly
  completed business task (same definition as `model-selection.md`), lever ladder,
  deferred tool loading with the measured exceptions, router fee economics, and a
  runtime applicability table for the MAF and Copilot SDK hosted agents from
  official docs (MAF `tool_search`: not documented; Copilot SDK: MCP `deferTools`
  documented, BYOK applicability not documented; cache-preserving tool changes
  are CAPI-only). The measurement scripts were not ported (paid live calls).
  `skill-dependencies.json` records it under `custom_catalog.later_ports`.
  `threadlight-consumption-iq` 0.5.0 links it; `threadlight-router-bench` 0.2.1
  reads the router verdict against the fee; `threadlight-design` 1.14.0 adds the
  *Context and tool-surface budget* guidance and an optional SPEC § 12
  `token_budget` block; `threadlight-production-ready` 0.17.0 adds `COST-008`, a
  new **advisory** finding class (always reported, never scored, not counted in
  verification coverage or the go-live recommendation). The MAF
  `prompt-caching.md` PTU-M row now matches Learn (GPT-6+ supports breakpoints on
  PTU-M).
- **Guard.** `test_cost_008.py` (states, § 12 isolation, path containment, no
  effect on score/coverage/recommendation); port and manifest tests cover
  `later_ports`; `technical-guidance.test.js` checks the runtime table and links.
  No live measurement was run.

### 2.81.2: production-ready sibling skills described as residual, not planned (#35)

- **Why.** #35 (June) gated production-ready on four awesome-gbb skills
  (#267, #268, #271, #272). They have since shipped, and the official-first
  policy in `skills/_shared/skill-dependencies.json` classifies them as
  residual GBB patterns, not Threadlight dependencies. The sibling-skills map,
  the IAM-101 and OBS-106 recipes and `SKILL.md` still called them planned and
  unreleased.
- **Change** (`threadlight-production-ready` 0.16.1). The map marks the REL-007
  and SRE-104 aids as *(residual ...)*. IAM-101 and OBS-106 point to the
  official skills the policy maps them to (`microsoft-foundry` RBAC guidance and
  `azure-compliance`; `azure-diagnostics`), with `sibling_skill_status:
  official-guidance`. All four recipes stay `kind: manual`. The flip protocol now
  flips a recipe only for official coverage or a Threadlight port, not because
  an awesome-gbb skill shipped.
- **Guard.** `test_sibling_skill_map.py` requires residual rows to be manual
  and rejects planned/unshipped wording for those four skills.

### 2.81.1: Pattern 0 quickstart installs again without constraints

- **Why.** The weekly `dependency-rot-watchdog` was red from 2026-11-23:
  `pip install .[aoai]` of the quickstart could not resolve. The quickstart
  depended on the `agent-framework` meta-package, which pulls
  `agent-framework-core[all]`, ~30 connectors with no upper bound; one of them
  (`agent-framework-azurefunctions` 1.0.0) needs core >= 1.19. The E2E workflow
  and the README used `constraints.txt`, but `threadlight-local-test`'s
  bootstrap (`pip install -e .../quickstart`) and `Makefile.demo` did not.
- **Fix** (quickstart 0.1.3, `threadlight-local-test` 1.4.1). Depend only on the
  MAF packages the code imports: `agent-framework-core~=1.13.0`,
  `agent-framework-foundry~=1.11.0`, `agent-framework-openai~=1.13.0`. Same
  versions as the last green E2E, 3 MAF packages instead of ~30.
  `constraints.txt` stays as an optional reproducible lock.
- **Guard.** `scripts/ci/tests/test_dependency_rot.py` rejects the meta-package
  and any `[all]` extra, and checks every imported `agent_framework.<sub>` has
  its `agent-framework-<sub>` declared.
- **Evidence.** Local, Python 3.13, through an approved package proxy:
  `pip install --dry-run .[aoai]` failed before (ResolutionImpossible) and
  resolves after; editable install, 76 quickstart tests, `--check` on
  `fixture-poc` and every imported MAF symbol pass. No Azure or LLM call.
  The pins remain single-version (fragile) and behind upstream; bumping MAF is
  separate work.

### 2.81.0: governed-write kit passes the post-deploy safe-check probe, live on a private network (#205)

- **Why.** #205 asked for the governed-write example to pass safe-check with the
  SDK 2.x pre-tool-use hook as a gate. The kit had no probe, and two catalog
  rules made it impossible for any governed-write pilot.
- **Action mode.** `skills/_shared/action_mode.py` accepts safe-check's reserved
  `governance_probe_noop` in a governed-write pilot only in its exact shape: a
  read on the write's own gateway binding at `pre_tool_call`. Any other bound
  read is still a gap.
- **Collector** (`threadlight-safe-check` 1.4.1). `allowed_endpoints` must equal
  exactly the endpoints the signed gateway registry declares, so one gateway can
  serve the governed write and the probe. The noop still never certifies the
  business binding (`binding-live-evidence-missing` stays, by design).
- **Kit.** Optional probe: `entra_apps.py --probe`, a `probe` block for
  `build_policy.py` (dedicated `threadlight-probe/v1` action, Rego on its
  `variant` only), and a private endpoint for the business Cosmos account behind
  a `private-required` foundation. README section with the operator steps.
- **Evidence.** S8 2026-11-30 follow-up: private redeploy with the agent on
  `microsoft-copilot-sdk` 2.0.1 and its gate, allow/deny/escalate, probe pair
  passed. Human approval on the private deployment was not run.

### 2.80.1: foundry-iq references after the awesome-gbb rename

- **Why.** awesome-gbb 6.0.0 renamed its `foundry-iq` skill to
  `foundry-iq-agent-integration` ([aiappsgbb/awesome-gbb#571](https://github.com/aiappsgbb/awesome-gbb/pull/571))
  so it no longer collides with the official `foundry-iq`
  (`foundry-iq-skills@azure-skills`). Links to
  `awesome-gbb/tree/main/skills/foundry-iq/` would no longer resolve.
- **References.** `threadlight-design` 1.13.1, `threadlight-deploy` 1.9.1 and
  `threadlight-demo-data-factory` 1.0.2 See-also rows now link to the official
  `foundry-iq` at `v1.2.113`; `threadlight-ground` 0.2.1 names it as official.
  The bootstrap hardening checklist (module composer) and the hosted MAF KB
  route (MAF README) exist only in awesome-gbb and now link to the catalogued
  commit `7f1de882`. `foundry-iq` stays `official-default`; the manifest keeps
  its `7f1de882` snapshot and its note records the rename. `Backing service:
  foundry-iq` in SPEC § 7 is unchanged.

### 2.80.0: Copilot SDK 2.0 pilot: pre-tool-use gate, per-session journal, runtime spans to Application Insights (#205)

- **Why.** Pilots did not use the SDK 2.x production features: explicit
  multi-tenant mode, hooks as an enforcement point, durable session state and the
  runtime's own OpenTelemetry
  ([multi-tenancy](https://github.com/microsoft/copilot-sdk/blob/main/docs/setup/multi-tenancy.md),
  [pre-tool-use hook](https://github.com/microsoft/copilot-sdk/blob/main/docs/hooks/pre-tool-use.md),
  [OpenTelemetry](https://github.com/microsoft/copilot-sdk/blob/main/docs/observability/opentelemetry.md),
  checked 2026-11-22). `mode="empty"` and the explicit allowlist shipped in 2.73.0.
- **Pre-tool-use gate.** Template `container.py` registers
  `hooks.handlers.on_pre_tool_use`, failing closed before any tool handler: only
  configured MCP servers' tools, the session's custom tools and allowlisted
  built-ins; a tool in `THREADLIGHT_GOVERNED_TOOLS` (set by `generate_only.py` for a
  governed-write pilot) is always denied, because it runs only in the governed host.
  The governed host (`ghcp-container.py`) adds the same gate over its routed
  inventories next to the pre-MCP relay hook: a bound tool runs only on the
  `threadlight-governed` relay. Defence in depth; the gateway remains the PEP.
- **Session journal.** Runtime state stays under `$HOME/.copilot`; on Foundry
  `$HOME` is the per-session persisted directory
  ([hosted agents: sessions](https://learn.microsoft.com/azure/foundry/agents/concepts/hosted-agents#key-concepts)),
  so a keyed conversation resumes from it after compute restarts.
- **Runtime spans (opt-in `THREADLIGHT_COPILOT_TELEMETRY=1`).** The runtime exports
  OTLP/HTTP only; `container.py` runs a loopback OTLP/JSON receiver and exports the
  spans with the Azure Monitor exporter to the platform-injected
  `APPLICATIONINSIGHTS_CONNECTION_STRING`
  ([hosted agent telemetry](https://learn.microsoft.com/azure/foundry/agents/how-to/configure-hosted-agent-telemetry)),
  with `capture_content` off.
- **Live evidence (MCAPS internal subscription, eastus2, 2026-11-22).** Fast-PoC
  pilot from `order-returns` (fixed `gpt-5.4-mini`), ACR remote build, telemetry on:
  gate on with MCP tools allowed (tool call, two-turn memory, session isolation);
  App Insights shows runtime `chat gpt-5.4-mini` x5, `invoke_agent` x3,
  `execute_tool` x2 (names hashed without content capture), sharing 3 operation IDs
  with the hosted request, and no prompt or answer text. Resource group deleted.
- **Not claimed.** #205's first criterion (the governed-write workshop kit passing
  safe-check live with the hook as gate) needs a full kit redeploy; #205 stays open.
  The gate is proven natively (real SDK: governed write denied before its handler
  runs) and in the 2.x CI lane, where a packaged governed GHCP project passes
  `governance_static` and safe-check pre-deploy and invokes through the gateway.
- **Tests (RED first).** `test_ghcp_sdk2_template.py` (gate, telemetry opt-in, OTLP/JSON
  conversion), `test_governance_wiring.py` (governed gate), `test_governed_write_pilot.py`
  (env wiring), native `test_template_real_sdk2_gate_journal_and_runtime_spans`
  (2.x lane; excluded by name from the 1.x lane).

### 2.79.0: evals for prompt and Copilot harness agents, evaluator errors are missing scores (#231)

- **Why.** `run_evals.py` always sent the hosted Invocations body, and one
  built-in evaluator errored on most harness rows without the gate noticing.
- **Request shape.** `generate_only` writes the Responses `template` input for
  harness agents (`eval-config.json` `input_messages`); hosted stays on the
  Invocations body. Evaluators read `{{sample.output_text}}`;
  `builtin.task_adherence` is flagged `may_error_on_harness_output`.
- **Errors are missing scores.** `run_evals.py` records per-evaluator
  scored/errored row counts (`evaluation.evaluator_results`); an errored rubric
  row leaves the score unset. `foundry_package.py` fails an errored rubric and
  does not count errored built-ins toward the built-in requirement.
- **Prerequisites documented.** Eval caller needs Foundry User on the Foundry
  account; eval rows cannot attach files (reference data as a skill asset or a tool).
- **Live (internal test subscription, Sweden Central, 2026-11-21).** One harness
  eval run (`evalrun_7dd2139e…`) completed and was recorded in
  `specs/foundry-package-manifest.json`: 4 evaluators x 3 rows scored, 0 errors.
  Every row ended on an unanswered write `mcp_approval_request`, so the rubric
  mean was 3.0 < 4 and the gate stayed INCOMPLETE; this limit is documented.
### 2.78.0: private-profile APIM model gateway re-validated on Microsoft Copilot SDK 2.0 (#203)

- **Why.** The private profile's API Management gateway was designed around
  github-copilot-sdk 1.0.1, whose `ProviderConfig(type="azure")` keeps only the
  origin of a base URL. 2.73.0 moved the template to microsoft-copilot-sdk 2.0.1
  (named provider connections), so the gateway route was unverified on 2.x.
- **Live evidence (MCAPS internal subscription, eastus2, 2026-11-21).** Private
  pilot from the `order-returns` fixture (`--profile private --model-gateway apim`,
  Foundry public access off, APIM Standard v2 inbound private endpoint, outbound
  VNet integration), deployed and invoked from the in-VNet operator host. The
  hosted agent (SDK 2.x, `type="openai"`, base `MODEL_GATEWAY_URL`) called the MCP
  tools `get_order`/`get_customer`, recalled `ORD-1001` in the second turn of the
  same session and answered `none` in another session; App Insights shows
  `CopilotClient started (sdk=2.x)` and model route
  `https://apim-<token>.azure-api.net/models/openai/v1`. A probe on the operator
  host ran the real SDK 2.0.1 behind a local recording proxy in front of APIM:

  | Provider configuration | Request at APIM | Result |
  |---|---|---|
  | `type="openai"`, base `…/models/openai/v1` (template) | `POST /models/openai/v1/responses` | 200 |
  | `type="azure"`, no `api_version`, base `…/models` or `…/models/openai/v1` | `POST /models/openai/v1/responses` | 200 |
  | `type="azure"`, `api_version` `2025-04-01-preview` or `preview` | `POST /models/openai/responses?api-version=…` | 400 `API version not supported` |

  Every response carried the gateway's `x-threadlight-gateway: apim` header. The
  APIM pass-through policy and rewrite need no change on 2.x. Resource group
  deleted (network resources after a retry), APIM and Foundry account purged.
- **Docs.** `private-profile.md` (Gateway URL) and the `apim-gateway.bicep`
  header record the 2.x paths, say not to set `api_version`, and keep the 1.0.1
  origin-only note for the `sdk_line: v1` escape hatch.
- **Tests (RED first).** `test_private_profile.py::test_gateway_route_is_documented_for_copilot_sdk_2`.

### 2.77.0: GHCP durable turns: work identity instead of one synchronous SSE stream (#222)

- **Why.** A GHCP/Invocations turn was one synchronous SSE stream (deadline up to
  1800 s, `native_retrievable_id: false`): a disconnect, crash or session stop left
  no id to reconnect to and the outcome UNKNOWN.
- **Opt-in mode (`THREADLIGHT_DURABLE_TURNS=1`).** Each streamed turn is an
  AgentServer resilient task (`set_resilient_tasks_enabled(True)`; the Foundry
  session id is the multi-turn task id, the invocation id is the turn id), events go
  to a file-backed replay stream, the first frame carries the id before any upstream
  work, `GET /invocations/{id}` returns status and answer and `?stream=true&starting_after`
  replays. A recovered turn never sends the user message twice to the Copilot
  session (fsynced watermark + transcript check). Toolbox, `stream: false`, voice
  and the governed GHCP host keep the synchronous path.
- **Client.** `invoke_agent.py` records the durable id first, reconnects by cursor,
  and `--follow <id>` reads a turn later; evidence says `native_retrievable_id: true`.
- **Tests.** Native, real SDK + `container.py` (model HTTP and Entra credential
  local): disconnect, SIGKILL of the process group (cold and warm session), the
  reference invoker reconnecting after a crash; required cases in both SDK lanes.
- **Live (tested, one run each, SDK 2.0.1).** Disconnect, session stop and a crash
  hook mid-turn all ended `completed`, retrievable by id, one `done`.

### 2.76.0: Foundry Insights monitor receipt and the Agent Optimizer as an optional, gated stage (#211, #213)

- **Why.** No skill created, ran or recorded Foundry Insights monitors. In hands-on
  tests, Insights was the most useful step of the quality loop, but it has
  operational traps: judge capacity, cost, and eval traffic in the analysed
  window. The Agent Optimizer was not reliable enough for the default path.
- **Insights (`threadlight-agentops`).** New `scripts/insights_run.py`:
  - `run` creates a disabled monitor with SPEC priorities, runs analysis on
    demand and writes `specs/insights-receipt.json`
    (`threadlight-insights-receipt/v1`). The receipt holds monitor and run IDs,
    traces, token usage, and an **Estimate** cost with its formula and price
    source. It records the insights' IDs, severities and categories, and never
    copies proposed fixes.
  - `validate` checks a receipt offline.
  - `teardown` disables the schedule, cancels active runs and reads the monitor
    back.
  - New `references/foundry-insights.md` covers the SDK snippet, RBAC, judge
    sizing (Tested, Nov 2026: ≥ 800K TPM for about 300 traces) and the cost
    formula.
- **Optimizer (`threadlight-evals`).** `evals/quality-loop.json` sets
  `optimizer: off|on`, default off. `scripts/optimizer_stage.py` fails closed
  (exit 2) when the optimizer is on and any of these is missing:
  - an `estimate_optimization_job` receipt;
  - a passing held-out gate (EVAL-107/109);
  - the unmapped optimizer eval;
  - read-only tools;
  - a named reviewer.

  New `references/optimizer-stage.md` records the known failures with date and
  versions.
- **Live (2026-11-21, internal subscription, swedencentral).** Judge:
  `gpt-5.4-mini` on a dedicated 300K TPM deployment. A 24-hour window held 36
  traces; all 36 were analysed in 188 s. 750,930 tokens (61,184 cached) ≈
  USD 0.59, Estimate at Azure Retail Prices list price, USD 0.016 per trace.
  The run produced 6 insights, including a HIGH hallucination. Teardown read
  back `enabled=False`. The run's receipt is the committed fixture. It carries
  one should-fix: the window contained only eval traffic.

### 2.75.0: governed writes for Copilot harness agents via client function tools (#230)

- **Why.** The harness has no Agent Hooks surface and the service manages
  approval for its built-in tools, so the hosted in-process PEP cannot run there.
- **Bridge.** `threadlight-govern/references/harness/function_bridge.py` answers
  only the application's own declared function tools (harness-internal `skill`,
  `view` ... calls are never answered; answering them is HTTP 400), runs each
  call through the existing governed gateway dispatcher (signed fresh policy,
  one-use approval, trusted facts, central audit ACK before the effect) with
  idempotency key `harness:<conversation>:<call_id>`, returns the receipt as
  `function_call_output` (`DENIED_BY_POLICY`, `effect: none` on a denial) and
  reconciles a transient `failed` turn against the conversation items before
  replaying, never re-executing a call.
- **Claims.** `references/harness/README.md` states which governance claims
  apply on this route and which do not (no in-process ACS on every tool call;
  hosted LOCAL-14/CTK evidence does not carry over).
- **Tests.** `test_harness_function_bridge.py` on the real ACS/OPA, control plane
  and dispatcher, wired as required cases in the native gateway gate.
### 2.74.0: threadlight-evals: azure.eval.yaml gate scaffold and noise-aware gate policy (#209, #210)

- **Why.** `azd ai eval init` maps a custom rubric to the final text only. So the
  judge never sees the tool calls or the expected answer. Adding `dataMapping`
  fixes that, but the eval is then unusable by the Agent Optimizer. Separately,
  one run against one threshold is not decision-grade: the same version scored
  33 %, 33 % and 20 %. `task_completion` scores correct refusals as failures, and
  optimizer candidates overfit the rows they were tuned on.
- **New** `scripts/eval_yaml.py`.
  - `split` makes a deterministic, category-stratified 70/30 split of a golden
    set.
  - `scaffold` writes `evals/azure.eval.yaml` with two evals, and raises the
    rubric `pass_threshold` to at least 0.7:
    - `<agent>-gate`: held-out rows, a rubric mapped to `sample.output_items`,
      `tool_calls`, `tool_definitions` and `ground_truth`, plus
      `builtin.task_adherence`;
    - `<agent>-optimizer-input`: optimizer rows, no mapping.
- **Checker.** `evals_check.py` gains four checks:
  - EVAL-106: rubric mapped to final text on a tool-using agent;
  - EVAL-107: no held-out split, or fewer than 50 rows;
  - EVAL-108: `task_completion` gates a SPEC with refusal or escalation criteria;
  - EVAL-109: reads `evals/gate-runs.json` and checks ≥ 2 runs, mean ≥ floor,
    mean ≥ baseline − tolerance, and tolerance ≥ measured noise.
  - The manifest records `metrics.gate`: runs, mean, baseline run ID, tolerance,
    floor and decision.
  - Production-ready accepts the new checks as optional capabilities.
- **Docs.** New `references/gate-policy.md` covers the gate rules, the optimizer
  candidate checklist, and known `azd ai eval` failures with date and version.
  The SKILL table and pillar 6 list EVAL-106..109.
- **Recorded fixture (2026-11-21, internal subscription).** The scaffold output
  passed `azd ai eval create` for both evals. `azd ai eval show` confirmed the
  stored mappings: `sample.output_items` and `ground_truth` on the gate rubric,
  and the azd default `sample.output_text` on the unmapped optimizer rubric. Two
  live gate runs on the 16 held-out rows scored 6/16 each. Rubric: 7 and 8 passes.
  `task_adherence`: 13 and 12 passes.


### 2.73.0: GHCP template and governed host on Microsoft Copilot SDK 2.0, with a 2.x CI lane (#202, #206)

- **Why.** The GHCP hosted-agent template and the governance generator pinned
  `github-copilot-sdk==1.0.1` and used APIs removed in SDK 2.0: the singular
  `ProviderConfig` session option, flat `create_session` keywords and
  `CopilotClient()` without a mode
  ([SDK v2 breaking changes](https://github.com/microsoft/copilot-sdk/blob/main/docs/v2-breaking-changes.md),
  checked 2026-11-21).
- **Template (`hosted-agent/ghcp/references`).** Pins `microsoft-copilot-sdk==2.0.1`
  (hash-locked closure adds `httpx`/`httpcore`). `container.py` builds a client
  with `mode="empty"` and an owned state directory, and nested session options:
  a named provider connection `foundry` (`type="openai"`, `wire_api="responses"`,
  `<project endpoint>/openai/v1` or `MODEL_GATEWAY_URL`, `bearer_token_provider`
  callback re-registered on every create/resume) plus a model definition selected as
  `foundry/<deployment>`, `github.capi.enabled=False`, `tools.available_tools`,
  `permissions.on_request`, `events.streaming`, `skills`, `mcp.servers`. The
  `Dockerfile` stages the runtime the SDK pins (2.0.1 pins 1.0.114; the wheel does
  not bundle it) under `COPILOT_CLI_EXTRACT_DIR=/opt/copilot-runtime`, because
  hosted agents run with `HOME=/home/session`.
- **`sdk_line: v1` escape hatch.** `generate_only.py --sdk-line v1` keeps
  `github-copilot-sdk==1.0.1` (`references/sdk-v1/`), e.g. for Microsoft Agent
  Framework Copilot adapters that require `github-copilot-sdk<2.0`. Both containers
  detect the installed line (`RuntimeConnection.for_default` exists only on 2.x;
  1.0.1 also exports `RuntimeConnection`).
- **Governed host (`governance/ghcp-container.py`, `generate.py`).** Same 2.x
  session shape through `session_options()`, pre-MCP hook as
  `hooks.handlers.on_pre_mcp_tool_call`; the client uses one spawned stdio
  runtime per invocation (not the 2.x in-process default) so cleanup can stop and
  reap what it owns. The generator pins 2.0.1 (a project already on 1.0.x stays
  there) and its agent `Dockerfile` stages the 2.x runtime; safe-check's static
  check expects that Dockerfile.
- **CI lane (#206).** `run-governance-pin-tests.py` takes
  `THREADLIGHT_COPILOT_SDK_LINE=v1|v2` with a separate wheelhouse and venv per line
  (both distributions provide `copilot`). The existing `native-generation` job is
  the 1.x lane; the new `native-generation-copilot-sdk2` job runs every
  Copilot/GHCP case of the generated-deployment gate on 2.0.1 with required cases
  (real collector through the gateway, hook schema, template tool call and memory).
- **Live evidence (MCAPS internal subscription, eastus2, 2026-11-21).** Pilot
  generated from the `order-returns` fixture, `azd up` with remote ACR build (both
  images built by ACR tasks), `gpt-5.4-mini` GlobalStandard at capacity 50
  (regional quota shared with other tracks). Invocations: turn 1 in a Foundry
  session called the MCP tools `get_order` and `get_customer` and answered with
  ORD-1001's status and customer (9.4 s); turn 2 in the same session answered
  `ORD-1001` (1.6 s); the same question in another session answered `none`. App
  Insights shows `CopilotClient started (sdk=2.x, mode=BYOK)` and the model route
  `<project>/openai/v1`. Resource group deleted and the Foundry account purged
  after the run.
- **Not covered here.** Private-profile APIM routing on 2.x is #203 (next);
  latency on 2.x is not measured.
- **Tests (RED first).** `test_ghcp_sdk2_template.py` (client mode, nested options,
  named provider, gateway base URL, v1 shape, pins and Dockerfile; 6/7 RED on the
  1.x template), `test_ghcp_sdk2_native.py` (real SDK and runtime, synthetic
  Responses endpoint: tool call, two-turn memory, session isolation; native lanes
  only), generator pin/Dockerfile and per-line session options
  (`test_governance_wiring.py`), `--sdk-line` (`test_generate_only.py`), lane
  contract (`tests/ci/test_native_deploy_partition.py`). Quality cleanup tests
  accept the 2.x `session.detach` protocol. Local run on the real SDK: 2.0.1 built
  from the `v2.0.1` source tag with runtime 1.0.114 (the corporate package proxy
  still quarantines the 2.0.1 wheel) and the 1.0.1 wheel; the published 2.0.1
  wheel runs in CI.

### 2.72.0: threadlight-evals: Foundry evaluation rules replace create_agent_evaluation (#207)

- **Why.** EVAL-101 rewarded `client.evaluations.create_agent_evaluation(...)`. That
  is the classic-portal API, and `azure-ai-projects` 2.11.0 does not have it. The
  skill banners also said GA evaluation rules reject hosted agents.
  **Tested, Nov 2026:** an hourly trace rule on a hosted agent provisioned
  `SUCCEEDED` and scored 7 traces. A continuous rule on a prompt agent stopped at
  `max_hourly_runs`.
- **Checker (`evals_check.py`).** EVAL-101 and EVAL-005 now pass on
  `evaluation_rules.create_or_update` with a `ContinuousEvaluationRuleAction`,
  `TraceEvaluationRuleAction` or `DatasetEvaluationRuleAction`, or on a rule action
  declared in `azure.eval.yaml`. `create_agent_evaluation` alone is reported with
  `legacy: true` and does not pass; `--accept-legacy-online-eval` lets it pass with
  the label kept. The manifest schema gains the optional `legacy` field.
- **Docs.** `foundry-ce-wiring.md` and SKILL Plan A were rewritten to cover: which
  rule fits which agent, the keyless snippet, identity, cost caps (`max_traces`,
  `max_hourly_runs`), the external-agent limit, and teardown, which disables rules
  and reads them back. The "rules reject hosted agents" claim is removed from the
  four gate banners, README, THREADLIGHT, agent-operations, the shared package rule
  and pillar 6. The 2.19.4 error is kept there as history. Continuous evaluation
  stays optional in the package.
- **Fixtures.** `sample-scheduled` now wires rules and has `disable_rules()`. The new
  `sample-legacy-ce` keeps the classic call as the legacy case. The cicd release
  fixture uses a rule marker.

### 2.71.0: resilience posture checks for long-running hosted agents (#225)

- **Why.** The readiness assessment did not tell foreground, background-only and
  crash-resilient designs apart, so a pilot could be called production-ready
  while a long turn depended on one open connection or a crashed run stayed
  `in_progress` forever.
- **Checks (reliability pillar, static).** When SPEC or code declares long-running
  turns: REL-009 stored background responses; REL-010 `resilient_background=True`
  or the honest "background only, not crash-resilient" label; REL-011 checkpoints
  and a recovery branch; REL-012 fenced effects (at-least-once handler entry);
  REL-013 reconciler with a per-job deadline; REL-014 fresh hosted crash-test
  evidence bound to the current `SERVICE_*_IMAGE_NAME`. REL-009..013 are
  inventory (`inventory:` details); only executed hosted crash-test evidence
  (`executed hosted evidence:`) passes REL-014. Local harness evidence, stale,
  unbound or failed records stay `not-verified`.
- **Docs and recipes.** Pillar 11 table, SKILL.md paragraph and pillar row,
  remediation recipes for the must-fix findings, sibling-skill map rows. Wording
  is covered by `tests/blueprint/technical-guidance.test.js`.

### 2.70.0: Citadel hub: served-model attribution and subset gate for model router traffic (#220)

- **Why.** Behind a model router deployment the hub's `set-llm-usage` attributes
  every token to the requested router, and a contract granting a router without
  a subset grants every pool model in the region.
- **Served model.** New outbound fragment `frag-set-llm-served-model.xml` emits
  `Served Prompt/Completion Tokens` (namespace `llm-served-model`) keyed on the
  served model (response `model`, versions removed; last `routing_trace` attempt
  when `model` names the router) plus `x-served-model`. Streaming is not buffered
  and counts as `streaming-unattributed`.
- **Subset gate.** `router_contract_check.py` fails a contract on
  `ROUTER-SUBSET-001` (router without `routing.models`) and `ROUTER-AUTO-001`.
- **Live (Nov 2026 lab, disposable).** Through APIM with the pinned
  `strip-backend-headers` fragment, Application Insights showed `servedModel`
  `gpt-6-luna` and `gpt-6.1-terra` for requests to `model-router`;
  `Foundry-Features: ModelRouterControls=V1Preview` reached Foundry
  (`mode = quality` reported). Lab: `references/router-attribution/lab.bicep`.
  AI Gateway automatic model selection documented as the gateway-native option.

### 2.69.0: pilot reconciler for non-terminal background responses (#224)

- **Why.** A background response can stay non-terminal: after a session stop,
  recovery runs only when a request reaches that session; without
  `resilient_background=True` a crashed response stays `in_progress`. A caller
  that just waits hangs.
- **Change.** threadlight-deploy MAF `reconciler.py` (stdlib): tracks each job
  (`response_id`, `agent_session_id`, start, deadline), polls `GET /responses/{id}`
  with backoff (which also wakes a stopped session), marks `deadline_exceeded`
  with an alert and the business effect UNKNOWN, and exposes `ui_state`. It only
  observes and wakes: no POST, cancel, retry or replay.
- **Tests.** Real local agents (file-backed stores): stopped session completes
  with no user action; ghost without the opt-in fails at its deadline with one
  alert; only `GET` requests and no new handler run. CI deploy step now sets
  `THREADLIGHT_REQUIRE_AGENTSERVER=1` (missing SDK fails, never skips).
- **Live (tested, one run).** Session stopped mid-run stayed idle 90 s; the
  reconciler's first `GET` woke it, startup recovery re-entered the handler and
  the job completed after 4 polls.

### 2.68.0: router-ready, evidence-gated PoC model default (#218)

- **Why.** New pilots defaulted to `gpt-5.4` ($2.50 / $15 per 1M tokens). In the
  Nov 2026 router-bench workload (estimates at list price) fixed `gpt-6-luna`
  cost $0.054 per 1k easy tasks, a model router subset with own deployments
  $0.082, the full pool Balanced $0.147 and Quality $1.83, all at 100 % quality.
- **Design.** `foundation.md` § 2 now defaults to `routing: router-subset`
  ({gpt-6-luna, gpt-6.1-terra, gpt-6.1-sol}, Balanced) with `gpt-6-luna` as fixed
  baseline; `model-selection.md` cites the evidence and the decision rule (run
  `threadlight-router-bench workload` before go-live; 90 % or more of calls on one
  model → call it directly; Quality only per request for critical steps; never
  Auto for EU residency; log served `model`, usage, `x-ratelimit-key`,
  `session_id`). SPEC § 7b and the design SKILL.md follow. Cowork zip rebuilt.
- **Deploy.** The GHCP pilot Bicep (public and private) deploys an own deployment
  of every subset model (serialized) and a `model-router` with `routing.models`
  (`modelStrategy` router-subset | fixed, `routerSubset`, `routerMode`,
  `modelSku` incl. `DataZoneStandard`); outputs `AZURE_AI_MODEL_WIRE_API`
  (`completions` for the router, as GitHub Copilot BYOK requires) and
  `AZURE_AI_FIXED_MODEL_DEPLOYMENT_NAME`. `generate_only` maps the foundation
  strategy, keeps single-model designs `fixed`, refuses `routing: auto`, and adds
  an evidence-gate row to `deferred-steps.md`. The parameters file maps
  `AZURE_AI_MODEL_STRATEGY` / `AZURE_AI_MODEL_NAME` so the gate can switch with
  `azd env set`. The GHCP container reads the wire API from the environment, and
  generated evals judge with the fixed model, never the router.
- **Copilot harness route stays fixed.** Model router support in the preview
  Copilot harness is not documented, so harness projects pin
  `AZURE_AI_MODEL_STRATEGY=fixed`; the harness egress module now depends on the
  new model deployments and router.
- **E2E arms and a pre-existing install break.** The e2e workflow gains
  `pilot_model_strategy`, `pilot_model_sku` and `pilot_model_capacity` inputs,
  exported as `AZURE_AI_MODEL_*` for the pilot's `azd provision` and pinned in the
  azd env through the deploy prompt (a live run showed the deploy agent's own
  quota preflight replacing the requested router pilot otherwise); `azd down` gets
  40 minutes (a router pilot took ~27 to delete and purge); the pilot
  parameters also map `AZURE_AI_MODEL_SKU`. Separately, `pip install .[aoai]`
  of the quickstart had become unresolvable (`agent-framework 1.13` pulls
  `agent-framework-core[all]`, whose unpinned `agent-framework-azurefunctions
  1.0.0` needs core >= 1.19), failing every e2e at its first step; the
  quickstart now ships `constraints.txt` with the set from the last green e2e
  run, used by the workflow and the README. The Pattern 0 gate also grepped a `--check`
  marker the quickstart no longer prints (`Stub tools wired`); it now checks
  `In-memory stores wired`, and a test keeps every grepped marker in `cli.py`.

### 2.67.0: MAF template is evaluable and optimizer-ready (#208)

- **Why.** Foundry agent-target evaluations read the tool trajectory
  (`sample.tool_calls`) from the Responses output items. A host that returns only
  the final text gets `tool_calls = []`, and judges score grounded answers as
  fabricated. The template also had no `.agent_configs/` baseline, so the agent
  optimizer had nothing to load.
- **Template.** `container.py` loads instructions, model and tool descriptions
  with `load_config()` (`azure-ai-agentserver-optimization==1.0.0b1`) from the new
  `.agent_configs/baseline/`. That baseline uses a list-form `tools.json` and the
  `tool_file` key. `load_baseline()` fails closed when `tools.json` names an
  unregistered tool. `responses_tool_definitions()` converts to the flat Responses
  shape. `build_agent()` keeps MAF's tool loop, so `ResponsesHostServer` emits
  `function_call` → `function_call_output` → `message`. The Dockerfile copies the
  baseline, and the pyproject pins `openai` and `httpx` directly. The MAF README
  documents the tested pitfalls and warns that tools run for real.
- **Tests.** `skills/threadlight-deploy/tests/test_maf_template_runtime.py` runs the
  real host, OpenAI client and `load_config()`; only the model transport is
  scripted. It covers item order (stream and non-stream), N > 0 tools on the
  baseline, the flat shape, applied descriptions and fail-closed unknown tools.
  New CI job `maf-template-runtime` installs the template's own pins and runs it
  with no skips.
- **Live (Nov 2026, internal subscription).** The template agent was deployed with
  `azd deploy` (remote build). The agent-target eval export
  (`builtin.task_completion`, 3 rows) showed non-empty `sample.tool_calls` with
  `function_call` / `function_call_output` for `my_tool` on every row.

### 2.66.0: replay-safe governed effects, approvals and audit under recovered handlers (#223)

- **Why.** A crash-recovered handler is re-entered from the top and re-runs the
  interrupted phase (at-least-once entry, [Learn](https://learn.microsoft.com/azure/foundry/agents/concepts/long-running-agent-resilience)).
  The governed gateway already deduplicates by `Idempotency-Key`, but the MAF
  client minted a random key per call, so a recovered phase got a new key and a
  second effect (observed RED: 2 downstream POSTs for one refund).
- **Change.** `maf_gateway.recovery_scope(durable_id, phase)` derives a stable
  operation id per (durable work id, phase, action, call number); unscoped calls
  keep random keys. The long-running template wraps each phase through
  `effect_scope` when the governed client is present.
- **Contract.** Completed operation → returned without a second effect, approval
  consumption or decision receipt; in-flight → `outcome_unknown`, never replayed;
  changed arguments under the same key → `idempotency_conflict`. Guidance in
  `threadlight-governed-actions` § Recovered handlers and `threadlight-hitl-patterns`.
- **Tests.** Six native cases (real MAF functions, MCP and native ACS gateway)
  added to the required MCP set: crash after dispatch with and without approval,
  crash before dispatch, lost outcome, key stability, key format.

### 2.65.0: Foundry IQ entity graph recipe (preview), with one live run (#219)

- **Why.** New pilots had no reusable path for Foundry IQ entity graphs, and
  graph quality depends on ontology design and entity naming.
- **New** [`docs/foundry-iq-entity-graph-recipe.md`](docs/foundry-iq-entity-graph-recipe.md),
  labelled preview: ten steps from SPEC acceptance questions to ontology,
  naming rules in `rdfs:comment`, grounding index, cache, sample trial, direct
  GQL against ground truth, graph + text knowledge base at `low` effort, KB MCP
  wiring, TPM sizing and literal filters. Mechanics are delegated to Microsoft's
  `foundry-iq-skills` plugin; no new Threadlight skill. Cleanup uses the
  plugin's retire workflow. Linked from `threadlight-design` (SKILL.md and SPEC
  § 7 graph-or-not rule); Cowork zip rebuilt.
- **Live validation (November 2026, internal test subscription, Sweden
  Central, fully synthetic corpus of 160 files).** Plugin connect, build,
  verify and publish; GQL against ground truth: 38/40 relations, 0 false
  positives, 0 triples from 120 distractors; 2-hop and negation answers right,
  3-hop missed one plant because of one missing edge. Trial retired with the
  plugin; resource group deleted and Azure OpenAI account purged. Not covered:
  deferred-then-attach, a successful trial report, graph + text knowledge base,
  agent MCP wiring, plugin retire of a serving generation.
- **Tests.** One technical-guidance test (recipe content and links).

### 2.64.0: generate_only harness route, a container-less azd project for the Copilot harness (#229)

- **Why.** An opted-in `agent_type: harness` was refused by `generate_only`.
  Two non-obvious behaviours (file-ID inputs silently skipped, enforced egress
  removing all agent telemetry) would break a naive template.
- **Route.** `scripts/harness_route.py` emits a prompt agent with
  `harness.type: microsoft_copilot_preview` (no agent container), one
  `azure.ai.skill` service per skill pinned by `azd deploy --all`, the harness
  toolset off by default except `filesystem_read` (SPEC `harness_toolset`), the
  SPEC tools as one MCP tool with every write needing approval, an RAI egress
  policy (Audit first, telemetry and Agent 365 hosts always allowed,
  `infra/harness-egress.bicep`), a preflight hook for
  `AZD_ALPHA_ENABLE_AGENTS_MANAGED_HARNESS` and a postdeploy grant of Foundry
  User on the project to the agent identity. The selfcheck validates the route.
  Private profile, SPEC 11a governance and the function-tool write seam are
  refused here. Docs: `references/harness/README.md`.
- **Live (internal test subscription, Sweden Central, 2026-11-21).** `azd deploy --all` succeeded;
  `azd ai agent show` returned `harness.type`, the pinned skill version and
  `rai_config`; an `input_file` passed by Foundry file ID was quoted in the
  answer; with egress Enforced, App Insights showed `invoke_agent`, `chat` and
  `execute_tool` spans plus egress-decision spans for the telemetry hosts.
  Found on the way: azd resolves local skill versions only from
  `<project>/skills/` (so the agent sets `project: src/agent`), the service
  rejects Learn's `require_approval: {"never": [...]}` and needs
  `{"never": {"tool_names": [...]}}`, and the egress policy raced project
  creation (now serialised).

### 2.63.0: `microsoft-copilot-sdk` framework id (`github-copilot-sdk` kept as alias)

- **Why.** GitHub Copilot SDK is becoming Microsoft Copilot SDK
  ([GitHub changelog, 2026-10-28](https://github.blog/changelog/2026-10-28-github-copilot-sdk-is-becoming-microsoft-copilot-sdk/));
  the Python distribution moves from `github-copilot-sdk` to
  `microsoft-copilot-sdk` in SDK v2
  ([identities table](https://github.com/microsoft/copilot-sdk/blob/main/docs/v2-breaking-changes.md#microsoft-copilot-sdk-identities),
  both checked 2026-11-20). The design selector still used the retired name.
- **New id.** `runtime-policy.json` (selectors, default tuple, compatible
  combinations, `default-agent` route, governance compatibility) now uses
  `microsoft-copilot-sdk`, and a new `framework_aliases` map records
  `github-copilot-sdk -> microsoft-copilot-sdk`. The foundation and SpecKit
  templates, `validate_governance_contract.py` and the governed-write GHCP
  example emit the new id; the canonical default tuple in the skill docs follows.
- **Alias, same route.** The governance contract schema, the governance manifest
  schema, `skills/_shared/governance.py` (`canonical_framework`,
  `is_copilot_sdk`), the governed-write action-mode check, the deploy governance
  generator, the safe-check collector and the remote-readiness gate accept both
  ids and route them identically (GHCP gateway path; `local-agent-hooks`
  rejected for both). A validated contract keeps the id it was written with, so
  existing pilots regenerate byte-for-byte; the generator compares
  `infrastructure.json` `runtime` with the package framework canonically.
- **Migration.** Nothing to do for existing pilots. To migrate, change
  `framework: github-copilot-sdk` to `framework: microsoft-copilot-sdk` in
  SPEC section 11a (and `runtime` in governance `infrastructure.json`). The alias
  stays until existing pilots are migrated. The pip package pin is unchanged in
  this release (`github-copilot-sdk==1.0.1`); the SDK 2.0 migration is separate.
- **Tests (RED first):** contract schema and validator with both ids
  (`test_governance_contract.py`), manifest schema and validator with both ids
  (`test_governance.py`), governed-write action mode with both ids
  (`test_action_mode.py`), generator GHCP route with both ids
  (`test_governance_wiring.py`), policy alias map and default id, new specs emit
  the new id; `runtime-policy.test.js` and `skill-based-agents.test.js` follow
  the new default.

### 2.62.0: graph-or-not rule and relational eval sets for Foundry IQ (#217)

- **Why.** SPEC § 7 defaulted every process to one Foundry IQ knowledge base,
  with no rule for adding an entity graph (preview) and no requirement for
  relational acceptance questions. In a November 2026 test (synthetic corpus,
  669 documents) graph + text scored 32/34 against 21/34 for a plain knowledge
  base; on 69 documents the plain knowledge base scored 31–33/34 only because
  it returned almost the whole corpus.
- **Design template.** § 7 gets an `Enrichment` field (`none` by default) and
  the graph-or-not rule: graph + text only when questions chain facts across
  documents, every reader may see the whole corpus, relations live in prose and
  preview status and build time are acceptable. § 9 Evaluation Scenarios gets
  an optional `Question type` column and the relational rule (at least 30%
  `multi_hop`/`negation`/`aggregation` with ground truth, per-type scores,
  corpus large enough). Cowork zip rebuilt.
- **threadlight-evals.** New `scripts/question_types.py`: question-type tags,
  relational mix check (`pass`/`must-fix`/`not-applicable`, exit 2 on
  must-fix) and per-type scoring with the entity rule (every expected entity,
  no wrong entity of the same type). Row shape in `dataset-shape.md`.
  `evals_check.py` is unchanged: untagged, non-relational datasets keep the
  default path.
- **Tests.** Offline only: question-type unit cases, one template guidance test.

### 2.61.0: opt-in long-running Responses mode and offline crash-recovery harness (#221, #227)

- **Why.** Threadlight runtimes ran each turn as one request or stream: a crash,
  OOM kill, redeploy or session stop mid-turn lost the work and left any effect
  UNKNOWN. Foundry hosted agents recover stored background Responses work when
  the host opts in ([Learn: recover long-running work](https://learn.microsoft.com/azure/foundry/agents/how-to/recover-long-running-work)).
- **Mode (threadlight-deploy, MAF).** `long_running.py`: `resilient_background=True`,
  one output item per phase, `stream.checkpoint()` after each, a recovery branch
  seeded from `context.persisted_response`, `exit_for_recovery()` on shutdown and an
  opt-in crash hook for tests. `long_running_client.py`: store + background +
  stream, durable `response_id` / session / cursor, `starting_after` reconnect,
  snapshot reset, and a fallback to the stored response when the stream ends
  without a terminal event. Docs state at-least-once handler entry and link the
  side-effect fencing requirement; without the mode, the honest label is
  "background only, not crash-resilient".
- **Harness (threadlight-local-test).** `crash_recovery.py` SIGKILLs the agent
  after the first checkpoint with isolated file-backed stores, restarts it and
  checks `is_recovery`, the resume phase, no re-run of checkpointed phases, the
  replay (one `response.created`, a reset `response.in_progress`, one
  `response.completed`) and the client reconnect. About 10 s, no Azure; an agent
  without the opt-in is RED. Output is labelled local evidence.
- **Live (tested, one run each, Sweden Central, core 2.3.0 / responses 2.4.0).**
  Mid-run crash: recovered in the same session about 78 s later at phase 1, no
  re-run of phase 0, replay 1 / 2 / 1. Session stop (for #224) showed the replay
  stream ending at the pre-stop events while the stored response completed; the
  client now adopts the stored response.

### 2.60.0: MAF template grants evaluation data-plane roles after provision (#212)

- **Why.** After `azd provision` with `infra.provider: microsoft.foundry` the
  Foundry project managed identity had only AcrPull and the deploying user had no
  Foundry data-plane role. **Tested, Nov 2026:** `azd ai eval generate --evaluator`
  failed with HTTP 401 (`AIServices/assets/write`) on a fresh project. Rubric
  generation, evaluation rules and app-only Insights runs need roles that no
  step granted.
- **New** `hosted-agent/maf/references/hooks/postprovision.sh`, wired as
  `postprovision` in the MAF `azure.yaml`. It assigns roles **by role ID** and
  skips any that already exist. The project MI gets Foundry User on the account,
  Cognitive Services OpenAI User on the judge account, and Monitoring Reader on
  App Insights and Log Analytics (Privileged Monitoring Data Reader when
  `THREADLIGHT_PROTECTED_GENAI_CONTENT=true`). The deploying identity gets
  Foundry User on the account. The MAF README documents the table with Learn sources.
- **Live (Nov 2026, internal subscription):** a fresh `azd up` of the template
  (remote build) followed by `azd ai eval generate --evaluator` generated the
  rubric with no manual RBAC. Re-running the hook created nothing.
- **Tests.** `skills/threadlight-deploy/tests/test_maf_data_plane_roles_hook.py`
  (fake `az`): documented roles and scopes, IDs only, no-op re-run, protected
  content, judge account, pipeline principal, fail-closed without a project identity.


### 2.59.0: MAF and governance runtime on the GA AgentServer line (#226)

- **Why.** The MAF hosted-agent template pinned the August AgentServer betas
  (core/responses `2.1.0b1`, invocations `1.1.0b1`) and the governance runtime
  pinned core `2.1.0`, responses `2.2.0b1`, invocations `1.2.0b1`, behind the GA
  line that the Foundry long-running and resilient Responses features target.
- **Pins.** `azure-ai-agentserver-core==2.3.0`, `-responses==2.4.0`,
  `-invocations==1.3.0` in the MAF template, `pyproject-maf.toml` and the
  returns example. `agent-framework-foundry-hosting==1.0.0b260813` already
  accepts this line (`>=2.1.0b1,<3` / `>=1.1.0b1,<2`), so no other package moves.
  The GHCP voice front-end keeps dropping the MAF-only `-responses`.
- **Behaviour change fixed (core 2.3.0).** The AgentServer lifespan now sets a
  `ContextVar` and resets it on exit. The governed GHCP, MAF and MAF-gateway
  containers entered the host lifespan in the bootstrap gate's `activate()` task
  and left it from `aclose()` in another task, which now raises
  `ValueError: ... was created in a different Context` (native-generation lane).
  New `govern_control_plane.bootstrap.owned_lifespan(app)` runs the lifespan in
  one owner task; the three containers use it.
- **Tests.** `tests/ci/test_governance_dependency_baseline.py` asserts the GA
  line in all three MAF runtimes (RED on 2.53.0).
  `skills/threadlight-govern/tests/test_bootstrap_lifespan.py` reproduces the
  cross-task close against the real core 2.3.0 host (RED before the helper). Native: `run-governance-pin-tests.py`
  and `--deployment` against the published wheels.


### 2.58.0: Copilot harness fit verdict and cost lines in qualify and design (#232)

- **Why.** Qualify and design could not tell whether the Foundry Copilot harness
  fits a PoC, or what it costs next to the hosted templates.
- **Fit questions.** `runtime-policy.json` adds `harness_fit_questions`: one per
  disqualifier plus an advisory `read_mostly` question. `agent_type_policy.py`
  gains `fit_verdict` (`fit`, `not-fit` with reasons, `not-assessed`) and a
  `--verdict-md` renderer; a fit verdict is never an opt-in.
- **Qualify.** Optional `harness_fit` and `harness_measured` inputs. The sizing
  manifest and `sizing.md` gain a `harness` block: the verdict with reasons, two
  cost lines labelled `estimated` or `measured` (`harness-model-tokens`: hosted
  LLM line x 1.5-2.8 until measured; `harness-sandbox`: USD 0.0994/vCPU-h +
  0.0118/GiB-h, [documented](https://devblogs.microsoft.com/foundry/microsoft-copilot-harness-in-foundry/),
  at the observed 1 vCPU / 2.2 GiB and 37-47 s per task, idle billing not
  documented), TPM >= peak concurrency x ~300K tokens and subagents off. Without
  answers the questions are listed as open in `discovery.md`. The Cowork bundle
  vendors the resolver and policy inside `cost-runtime.zip`.
- **Design.** SPEC § 11e records `harness_fit.read_mostly` and renders a
  "Harness fit verdict" block with reasons.
- **Tests (RED first).** qualify (fit, each disqualifier, advisory, both labels,
  measured inputs, recommendations, validation, schema, Cowork bundle),
  `test_agent_type_policy.py`, `runtime-policy.test.js` (questions cover every
  disqualifier; template renders the verdict).

### 2.57.0: Foundry Copilot harness as a preview, user-opt-in runtime (#228)

- **Why.** Foundry now offers the Microsoft Copilot harness for prompt agents
  (`harness.type: microsoft_copilot_preview`, preview,
  [Learn](https://learn.microsoft.com/azure/foundry/agents/how-to/use-tools-skills-copilot-harness)).
  The Foundry-only rule excluded it, so every PoC paid for the hosted container
  even when it needed neither Citadel nor in-process ACS.
- **Rule item 2d.** `agent_type: harness` is allowed only on the user's explicit
  opt-in: `harness_opt_in_source: user`, `harness_opt_in_evidence`,
  `preview_acknowledged: true` and a `harness_fit` record. An agent-written value
  is treated as hosted; hosted stays the default and the refusal route. The short
  block is updated in all six rule skills.
- **Machine-checkable disqualifiers.** `runtime-policy.json` adds `harness` to
  `allowed_agent_types`, the opt-in fields, `agent_may_select_harness_on_own_initiative: false`,
  the documented harness regions and six `harness_disqualifiers`
  (`citadel-model-path-required`, `acs-in-process-pep-required`,
  `foundry-memory-required`, `voice-frontend-required`, `region-not-supported`,
  `consequential-write-without-function-or-governed-mcp`). The new
  `skills/_shared/agent_type_policy.py` applies them: any disqualifier or unknown
  fit answer resolves to hosted. `eastus2`, the Threadlight default region, is not
  a documented harness region.
- **Package gate.** `foundry_package.py` accepts `agent.kind: foundry-harness`
  only with `harness_type`, the opt-in fields, the fit record, an `egress_policy`
  record (`rai_policy_id`, `mode` Audit or Enforced, `default_action`) and the
  usual executed eval run.
- **generate_only.** An unprovenanced or disqualified `agent_type: harness` is
  generated as the hosted agent with the reasons printed; an opted-in harness is
  refused with exit 4 until the harness route ships.
- **Tests.** `tests/blueprint/foundry-harness-opt-in.test.js`,
  `skills/_shared/tests/test_agent_type_policy.py`, harness cases in
  `test_foundry_package.py` and `test_generate_only.py` (all RED first).
### 2.56.0: returns-triage golden label follows the value-ceiling rule (#233)

- **Why.** Golden case `rma-northwind-damaged-needinfo` (RMA-2026-004440) asked
  for a USD 312 refund and was labelled `request_more_info`. The instructions,
  the `fraud-escalation` skill and the Rego policy all say the USD 250 ceiling
  (BR-003) overrides the completeness check (BR-004), so the right answer was
  `escalate_to_supervisor`. Tested runs on two runtimes all escalated and were
  scored wrong.
- **Fix.** The refund (and its order line) is now USD 236, under the ceiling, so
  the case still exercises `request_more_info` (the only golden case for that
  branch). SPEC S-006, the sample-data README, killer prompt K3 and the
  `threadlight-design` agentic-loop export goldens are regenerated to match.
  The eval dataset (`tests/eval_dataset.jsonl`) keeps its label and anchors.
- **Tests.** New `tests/ci/test_returns_golden_labels.py` fails when a golden label
  contradicts BR-003 precedence or a decision branch loses its golden case.
  The native runtime test now expects the incomplete case to write its
  `request_more_info` decision, and the native approval check's second escalation
  uses the serial-returner case RMA-2026-004452.

### 2.55.0: threadlight-ground: no-token and RBAC-propagation probes, derived graphs on ACL sources (#214, #215)

- **Why.** In a November 2026 Foundry IQ test (Search REST
  `2026-11-01-preview`, synthetic corpus), three gaps escaped GRD-001: an entity
  graph built from an ACL source is readable by every knowledge-base reader; a
  revoked user kept seeing documents for about seven minutes; and official pages
  disagree on what retrieval returns without a user token.
- **GRD-001** now needs one `token_mode: none` probe per ACL source
  (`no-token-probe-missing` until present; a leak is `must-fix`,
  `no-token-retrieval-leak`). A denial probe with `rbac_changed_at` counts only
  after `revocation_settle_minutes` (SPEC, default 15); earlier polls are
  `revocation-probe-too-early`.
- **New GRD-005** (identity-access, must-fix): `permission_model: acl` with
  `enrichments: [entity_graph | topic_graph]` is must-fix unless the SPEC
  declares `audience: uniform` with an `audience_justification` (pass with the
  `uniform-audience-declared` note). The justification is never persisted.
- **Schema and sanitizer** (`ground-manifest.schema.json`) accept the new source
  and ACL-run fields; `token_mode` is the only token-named key allowed, and it
  carries an enum. `threadlight-production-ready` consumes GRD-005 (193
  findings), with a `GRD-005` remediation recipe. A ground manifest written
  before GRD-005 keeps its `must-fix` findings; everything else in it is
  `not-verified` until the leg is re-run. The design SPEC template
  documents the new `knowledge_sources[]` fields (Cowork zip rebuilt).
- **Tests.** Offline only: unit cases for every rule in both issues, schema
  parity with jsonschema, production-ready consumption.

### 2.54.0: router-bench refresh for the post-Ignite 2026 model router (#216)

- **Why.** `threadlight-router-bench` predated the Ignite 2026 model router
  changes. Its seed prices were wrong (gpt-5.4-mini 0.15/0.60 vs 0.75/4.50 list),
  had no routing fee or cache rates, the metrics filter missed tokens served by
  own deployments, and a guardrail claimed the Responses route returns 400.
- **Guardrail fixed.** Model router serves Responses, Chat Completions and
  Messages ([Learn](https://learn.microsoft.com/en-us/azure/foundry/openai/how-to/model-router-apis)).
  GitHub Copilot BYOK uses Chat Completions
  ([Learn](https://learn.microsoft.com/en-us/azure/foundry/openai/how-to/model-router-agents)),
  so GHCP router runs keep the `completions` wire; the e2e workflow input
  description says so.
- **Prices.** `prices.py` seeds Retail Prices API list prices (2026-11-20) with
  cached-input and cache-write rates and the routing fee ($0.14 / 1M input Global,
  $0.154 Data Zone); `fetch_retail_prices` pulls them live with a finite timeout,
  bounded pages and 429-aware retries; an explicit meter map normalizes per-1K
  meters and reports unmapped models. `gpt-6.2-*` (no retail meter) is flagged
  unverified.
- **Metrics.** `bench` queries `ModelDeploymentName eq '*'`, attributes tokens by
  served model across the router and its own deployments
  (`--candidate-serves-via`), keeps router-named series as unattributed and adds
  the routing fee.
- **New `workload` mode.** Deterministic 40/20-task mix with graders, router arms
  via `Foundry-Features: ModelRouterControls=V1Preview` + `routing_config`
  (affinity `none`), fixed-model baselines, served model with `routing_trace`
  fallback, `x-ratelimit-key`, 429-aware retries, $ per 1k tasks and a ≥ 90 %
  dominant-model flag. Ingesting the recorded Nov 2026 run reproduces the issue's
  figures (gpt-6-luna 0.054, subset router 0.082, full pool Balanced 0.147,
  Quality 1.832 $ per 1k tasks).
- **New `pool` pre-flight** reads the router pool from the ARM models API.
- **`validate` modernized.** Subset {gpt-6-luna, gpt-6.1-terra, gpt-6.1-sol}, each
  with its own deployment (`foundry-strong-arm.sh`, `router-subset.sh`), vs fixed
  gpt-6-luna and gpt-6.1-sol; waves keep the router arm apart from fixed arms on
  the deployments that serve it. The 2026-06 finding is marked superseded by
  `references/findings/2026-11-20-router-workload-post-ignite.md`.

### 2.53.0: public story review: "From demo to production" overview, proof labels, identifier cleanup

- **Why.** Each release from 2.21 to 2.52 updated its own docs, but nobody had
  read the public story as a whole. The L400 docs were current; the README and
  the Pages site did not mention the governed write, voice, the private profile,
  identity, performance, the tool allowlist, the pilot value page, the EU AI Act
  handoff, FinOps per use case or the topology decision.
- **New page** [`demo-to-production.html`](docs/demo-to-production.html) (Basics
  group, for whoever prepares a demo; Home directory): one diagram in four stages (demo, act, harden, decide)
  and eleven capabilities, each with a fixed proof label (Proven live; Proven
  live, with limits; Offline only), what is still not proven, and its document.
  The README gains the same table; the docs index links it for demo preparation.
- **Proof label fixed.** The governed-write kit presented the approval email as
  a working channel; it now says no GHCP Outlook decision is evidenced yet (the
  email was sent, but sender and Approver shared a mailbox) and that the panel
  is the channel proven live.
- **Identifiers removed.** An example in `threadlight-design` used brand data
  from a real engagement and the GHCP README named an internal workload; both
  are now generic, and `tests/ci/test_public_safety.py` blocks the tokens.
- **Corrected: Conditional Access licensing.** 2.48.0 recorded that Conditional
  Access on agent identities needs Entra ID P1. Learn
  ([requirements and licensing](https://learn.microsoft.com/entra/identity/conditional-access/agent-id#requirements-and-licensing),
  checked 2026-11-12) requires Microsoft 365 E7, or a Microsoft Agent 365 licence
  plus at least Entra ID P1 or Microsoft 365 E3: P1 alone is not enough. The
  identity model in `docs/agent-operations.md`, the README and the new page now
  say so; a test blocks the old wording.
- Plugin keywords cover the new capabilities. Product claims on the page link
  Microsoft Learn and GitHub Docs (Hosted Voice preview, telephony channels,
  `rate_limit_exceeded`, Copilot SDK `availableTools`), checked 2026-11-12.
- **Tests (RED first):** `tests/blueprint/demo-to-production.test.js` (every
  capability once, proof label from the fixed set, open gap, existing doc,
  one diagram linking every row, recorded limits named) and the site-navigation
  map. No skill, generator or runtime behaviour changes.

### 2.52.0: private profile, second round (landing zone, private data services, customer gateway, egress firewall)

Live 2026-11-12, eastus2, internal nonproduction subscription, the same
returns-triage Fast-PoC promoted again with catalog fixes only
([private profile](skills/threadlight-deploy/references/private-profile.md)).

- **Landing zone:** `THREADLIGHT_EXISTING_VNET_ID`, `THREADLIGHT_DNS_ZONES_RG` and
  `THREADLIGHT_DNS_LINK_VNET_ID` reuse a vended spoke and central `privatelink.*`
  zones. Proven with a stand-in hub (zones linked only to the hub, DNS Private
  Resolver, peering): every private name resolved from the spoke via the hub.
- **Private data services:** AI Search, Storage and Key Vault selected in SPEC
  § 11c are created with public access and local auth off, private endpoints and
  read roles for the project identity (`THREADLIGHT_AI_SEARCH_LOCATION` when the
  region has no Search capacity). Fixed: `### 11c.` selectors were silently
  ignored. Safe-check: 13 of 13 resources private; Search `disabled` in lower case
  is now read as private.
- **Customer gateway:** `--model-gateway external` with
  `THREADLIGHT_MODEL_GATEWAY_URL`. Proven with an nginx stand-in in the VNet (a
  stand-in, not a product): 16 model calls, all 200. Behind a proxy the agent
  identity needed Foundry User (403 with OpenAI User alone); the postdeploy hook
  grants it only for `external`.
- **Egress firewall:** Azure Firewall Basic allow-list of 16 FQDNs (documented
  plus observed); deploy and prompts kept working, `www.example.com` and
  `pypi.org` denied. Firewall, resolver, Search and stand-in deleted after the proof.
- **Telemetry:** the `westus-0` retries were exporter usage data (statsbeat),
  which doesn't support Private Link; the private profile sets
  `APPLICATIONINSIGHTS_STATSBEAT_DISABLED_ALL=true`. The Invocations host emits
  no `invoke_agent` span, public or private; model and tool spans arrive.
- MCP service gets `resourceName` so `azd` doesn't pick another app with the same
  service tag in a shared resource group.

### 2.51.0: governed-write approver is one click (panel or email), deterministic warm-up, one azd project

Live 2026-11-12, eastus2, nonproduction, on the existing governed-write GHCP kit
deployment (fresh operations) plus a separate resource group deleted after the
test. Evidence: [S8](docs/governed-returns-validation.md#s8-governed-write-on-ghcp-workshop-kit).

- **No terminal for the Approver.** The case-list workspace reads
  `config.approval`: `email` shows "Approval email sent to …"; `panel` shows
  real **Approve / Reject** buttons that post only `{operation_id, approved}`
  to an authenticated approval endpoint. The command is now an operator
  fallback. The page still never records a decision itself.
- **Kit approval panel.** `review_queue.py --panel` plus `approval_panel.py`
  (localhost only, same-origin plus session token, unknown operation and second
  click refused) signs the Approver in with their own Entra account and records
  the one-use decision via `review.decide`. Live: the Approver clicked Approve
  in the browser, nobody typed for them; one receipt before one business write,
  grant consumed, replay identical.
- **Native Outlook approval on GHCP.** `review-approval.bicep` now accepts the
  64-hex GHCP relay operation ids (it rejected them). Live, the email was sent
  but stayed in Sent Items because the connection mailbox was also the
  recipient; documented requirement: a sender mailbox different from the
  Approver's. No GHCP Outlook decision is evidenced.
- **Deterministic warm-up.** `demo_capacity.py warm` bounds every `az` call
  (240 s, retried; one hung for an hour live), waits for a `Running` replica on
  every app including the MCP server, then health and agent ping. From all apps
  at zero: 98 s, then a governed write with no unknown outcome.
- **One azd project.** `compose_project.py` folds the business API (module of
  `main.bicep`, MCP reads its Cosmos endpoint) and the policy publisher into the
  pilot project as ACR remote-build services (`azd publish`, bound by digest,
  `predeploy` guard). Live clean provision in a new resource group: three
  `azd provision` runs, business app and publisher job deployed by digest. Not
  run there: Entra, signed policy, agent, bind or any write.
- Kit operator tests wired into CI (`python-pytest.yml`).

### 2.50.0: pilot performance, second round (50 concurrent, eval A/B, built-in opt-in live, billed compute)

Live 2026-11-12, eastus2, nonproduction, fresh returns-triage Fast-PoC on 2.47.0,
gpt-5.4 GlobalStandard 850K TPM (the rest of the shared 3,000K subscription quota
is held by other deployments), deleted after the test.

- **Concurrency:** 25 concurrent, 118 requests: no errors, no model 429; 6.1, 9.7
  and 22.4 requests per minute at 5, 10 and 25 concurrent; warm p50 33.2 s, p95
  57.5 s; 42% of TPM. 50 concurrent, 176 requests: the Foundry endpoint answered
  HTTP 429 `rate_limit_exceeded` (Retry-After 1 s) to 28 requests, all in the
  second 50 new sessions started; Azure Monitor shows no model 429. A probe of 50
  simultaneous new requests rejected 16. The numeric limit is not published
  ([Learn limit errors](https://learn.microsoft.com/azure/foundry/agents/concepts/limits-quotas-regions#limit-error-reference)),
  so clients need backoff. Session quota (2,000 in East US 2) was never near.
- **Quality with the 2.46 tool allowlist (Foundry eval, 28 rows, same pilot):**
  business-rules rubric 3.786 and 4.0 on two runs with the allowlist, 3.893 on the
  2.45 container without it; rows move both ways between runs. S-025 dropped
  because the allowlisted agent looked the case up and showed the MCP-masked email
  (`l***@mail.example`), which the dataset's `must_not` penalises; the baseline
  never looked the case up.
- **Built-in opt-in live:** SPEC `copilot_builtin_tools: web_fetch` (user source,
  reason) produced `THREADLIGHT_BUILTIN_TOOLS: "web_fetch"`; that version fetched a
  Learn page (3 `web_fetch` calls) and still refused a shell command
  (`NO_SHELL_TOOL`). The default version answered `NO_WEB_TOOL`; the 2.45
  container without the allowlist called `web_fetch` for the same prompt.
- **Billed hosted compute (Cost Management, rg-perf-1111, 2026-11-11):** 20.4
  vCPU-hours and 40.8 GiB-hours, USD 2.51, against USD 41.36 of model tokens in
  the same resource group (about 6%). The other resource groups were not yet fully
  billed when read (data can take 8-24 hours).
- **Load test:** `--ramp-steps`; a run with no 429 in the Azure Monitor metric now
  reports 0 instead of "not read"; documented rate-limit errors added to the
  capacity facts.

### 2.49.0: the voice agent answers in the caller's language; human-caller client; billed voice cost

- **Caller language.** Both GHCP voice bridges tell the agent to answer in the
  same language as the caller, including labels and decision names. Without a
  fixed `voice_hold_text` they speak the hold message in the caller's language
  (English, Italian, Spanish, French, German, Portuguese, Greek; English when
  unsure). The generated default voice is `en-US-AvaMultilingualNeural`;
  multilingual voices speak the auto-detected language of the text (Learn,
  language support). Review on 2026-11-12 had found Italian calls with an
  English hold message and English labels.
- **`threadlight-loadtest/scripts/voice_human_caller.py`:** one-click browser
  caller (localhost proxy holds the Entra token). It runs the script lines,
  ends each call when the answer has played and cues the barge-in. It has an
  Italian page (`--ui-lang it`) and writes calls in the harness format;
  `voice_eval.py report --audio-source human-mic` labels the manifest
  `human_caller_tested: true`.
- **Billed voice cost (Cost Management actuals, read 2026-11-12):** 38 scripted
  Hosted Voice calls cost USD 6.81 in model tokens and USD 0.20 in hosted compute
  (about USD 0.18 per call). No Voice Live or Speech meter was billed for the
  wrapper, while Voice Live meters for a direct Voice Live session in the same
  subscription appeared that day. This is not documented and can change; the
  Learn rule of thumb remains the planning figure.
- **Telephony boundary:** Foundry voice-agent phone channels are Teams Phone
  extensibility or Twilio; neither is available on this pilot. ACS numbers
  are not a voice-agent channel and standalone ACS number management is
  retiring. The documented real-phone path is not tested.
- **Live (2026-11-12, eastus2, rg-vox-1111):** agent v3 with an
  `it-IT-IsabellaMultilingualNeural` wrapper. A synthetic Italian call through the
  browser page answered entirely in Italian, including the hold message ("Un
  momento, sto verificando."); a synthetic English call answered in English.
- **Not verified:** a run with a real human voice (client ready, not run yet),
  a real phone call.

### 2.48.0: identity end to end, second round (A2A live, exact blockers)

- **A2A, live:** a GHCP hosted agent calls a Foundry agent through a toolbox `a2a`
  tool (GA, protocol 1.0). With a `UserEntraToken` connection the user reaches the
  target agent; its user-delegated custom tool worked for 20 minutes (downstream
  saw the user with the **target** agent identity as actor, denied a user without
  permission) and then failed: that hop is undocumented, do not rely on it. With
  `AgenticIdentityToken` no user context survives (the target's tool fails).
  `AgentOnBehalfOfUser` to a Foundry target is refused (403 on the A2A route).
- **Exact blockers recorded** in `docs/agent-operations.md` "Identity model":
  Conditional Access needs Entra ID P1 (403 "not licensed"); Teams/M365 need
  licences and the Responses protocol; the playground UI needs the back-end portal;
  OBO on a governed write would change the gateway's app-only contract.
- `obo-downstream` README: the two-hop recipe and its consents.

### 2.47.0: path to production, the same pilot on a private network

- **Why.** Customers who see the Fast-PoC ask next how to run it privately,
  behind their own gateway, without starting over.
- **`generate_only.py --profile private [--model-gateway apim]`** re-packages a
  design workspace, or an already generated Fast-PoC with `--force`. Design
  files, agent runtime, MCP server and evals stay byte-identical; only `infra/`
  (from the new `pilot/infra-private`), `azure.yaml` (one variable, two hooks),
  hooks, `scripts/private/vnet_run.py`, posture and docs change. Foundry public
  access off with hosted-agent VNet injection, private endpoints and DNS, ACR
  Premium, internal Container Apps environment for MCP, App Insights through a
  private link scope, optional API Management Standard v2 model gateway (private
  in and out), project identity and project capability host for evaluations in a
  VNet, an operator VM driven by Run Command plus Bastion Developer
  ([private-profile.md](skills/threadlight-deploy/references/private-profile.md)).
- **ACR and `azd` remote build.** Quick builds can't reach a registry with public
  access Disabled without an agent pool, which `azd` doesn't select; the registry
  keeps a Deny-by-default public endpoint open only to the region's ACR Tasks
  service-tag prefixes (`THREADLIGHT_ACR_BUILD_ACCESS=none` turns it off).
- **Runtime.** `MODEL_GATEWAY_URL` (empty in the Fast-PoC) routes model calls
  through the gateway; it ends in `/openai/v1` because github-copilot-sdk 1.0.1
  keeps only the origin of any other Azure base URL.
- **Safe-check.** With `networking: private`, post-deploy checks public network
  access, approved private endpoints, linked private DNS, App Insights ingestion,
  the internal Container Apps environment and agent network injection.
- **Spec parser.** A side-effect bullet like "none; read only." is no effect (a
  trailing clause of pure qualifiers only); the 2026-11-09 Fast-PoC design was
  refused before this fix.
- **Live (2026-11-11, internal nonproduction subscription, East US 2):** the
  2026-11-09 returns-triage Fast-PoC promoted with no hand edits. From inside the
  VNet: `azd deploy`, killer prompts K1-K3 correct, every model call through
  the private APIM (17 requests, all 200), Foundry evaluation rubric 18/18
  (mean 4.06-4.11 over two runs, threshold 4), package gate COMPLETE. From the
  laptop: Foundry 403, APIM refused, MCP no public DNS; safe-check private-network
  check 6/6. After rebasing on 2.43.0 the gateway was deleted and the direct
  private-endpoint route was re-proven: K1-K3 correct, package gate COMPLETE;
  evaluation 3.72 (two citation rows judged 1, no errors), re-run 4.06.
- **Not proven:** egress allow-listing (NAT, no firewall), a non-Azure gateway,
  the Developer gateway tier, peering or custom DNS, Key Vault/Storage/AI Search
  private endpoints (checked, not generated). Request spans did not reach App
  Insights under the private-only link scope (log records did).
### 2.46.0: GHCP pilots expose only their SPEC tools (no Copilot CLI built-ins by default)

- **Fix (#192):** a Copilot SDK session also exposes the CLI built-ins (a local
  probe listed 17 tools: `bash`, `create`, `edit`, `web_fetch`, `task`, `sql`,
  `view`, `glob`, `grep`, ...). The GHCP container now passes `available_tools`,
  the session-wide allowlist ([Copilot SDK custom agents](https://docs.github.com/en/copilot/how-tos/copilot-sdk/features/custom-agents)),
  on create and resume, voice turns included: `mcp:*`, `custom:*` and
  `builtin:skill`. The governed GHCP host uses a fixed
  `GOVERNED_AVAILABLE_TOOLS = ("mcp:*", "builtin:skill")`, so the model reaches
  backends only through the relay.
- **Explicit opt-in:** SPEC § 11e `copilot_builtin_tools` (names from a fixed list)
  with `copilot_builtin_tools_opt_in_source: user` and a reason; `generate_only.py`
  passes exactly those names through `THREADLIGHT_BUILTIN_TOOLS`. Wildcards and
  unknown names fail generation; an agent-written opt-in is ignored.
- **Live (2026-11-11, eastus2, nonproduction, fresh returns-triage Fast-PoC on the
  pinned SDK 1.0.1 image, deleted after the test):** 5 of 5 killer prompts gave the
  expected decision using only MCP tools and `skill`. Same load profile as the
  2.44.0 run B (800K TPM, cold 3, ramp 1-2, 4 concurrent, 103 requests), before
  -> after: errors 12 -> 0 (the 12 ran past the 300 s client timeout), built-in
  calls 227 -> 0 (`bash`, `rg`, `glob`, `view` 26 and `report_intent` 201), model calls per request 10.3 -> 6.9,
  mean input tokens 102k -> 38k, model cost per 1,000 successful requests
  USD 75.66 -> 50.06, warm p50 33.2 s -> 27.2 s, steady phase 1,244 s -> 632 s.
  Warm p95 among successful requests is 82.1 s against 53.6 s, because the earlier
  figure leaves out the 12 requests that never finished; the slow tail now comes
  from model calls (p95 81.0 s).
- **Not verified:** a SPEC that opts into a built-in, live; quality beyond the five
  killer prompts (no Foundry eval re-run).

### 2.45.0: voice as a measured workload (scripted spoken calls, 8 kHz, languages, options, cost per call)

- **`threadlight-loadtest/scripts/voice_eval.py`:** plays a fixed corpus of
  caller utterances (Azure TTS at 16 kHz, 8 kHz telephony band, 8 kHz with seeded
  noise; English, Italian, Greek) into one or more deployed voice agents over the
  managed voice WebSocket. Per turn: WER and case-id accuracy, outcome vs the
  expected decision, end of speech to first audio and to answer audio, call
  duration, barge-in during the answer. Cost per call from Azure Monitor tokens
  and Retail Prices API list prices, labelled calculated. Budget and production
  gates as in the load test; `specs/voice-eval-manifest.json`
  (`threadlight.voice-eval/v1`) keeps aggregates only and records
  `audio_source: synthetic-tts`, `human_caller_tested: false`. Example corpus,
  variants and price meters under `references/voice-eval/`.
- **Spoken identifiers.** Both GHCP voice bridges now tell the agent that the
  caller's words come from speech recognition, that identifiers may have lost
  separators, to restore the tool format and to ask the caller to spell one that
  still fails; the plain bridge also asks for short spoken answers.
- **Docs.** Production-readiness "Voice readiness" step with the live comparison,
  workshop § 6.6c, loadtest skill section on Azure metrics vs client-side
  measures, GHCP README, operations spine.
- **Live (2026-11-11, eastus2, nonproduction, synthetic TTS callers, no human
  voice):** 9 + 25 scripted calls on one pilot with three Hosted Voice wrappers
  (PCM 24 kHz + `azure-speech`, G.711 mu-law + `azure-speech` + deep noise
  suppression, PCM 24 kHz + `mai-transcribe-2`). Before the fix, a spoken
  `R M A 2026 1 0 4 4 1 8` was heard as `RMA2026104418` and not found (EN+IT
  outcomes 15/18); after it 18/18 on both PCM wrappers, 11/12 on G.711, and the
  median spoken audio per turn went from 67 s to 35 s. First audio about 5 s (hold
  message); answer audio median 32-37 s (agent turn). Greek: unusable on
  `azure-speech` auto multilingual (not in its language list), exact on
  `mai-transcribe-2`. Barge-in detected in 0.55-0.80 s, follow-up answered.
  Engine-model cost USD 0.19-0.24 per call (measured tokens, list price). The
  account's Voice Live metrics showed 0 tokens for the wrapper, so voice cost is
  the Learn rule of thumb at list rows (USD 0.05-0.08); the billing meter for
  this preview path is not documented.
- **Not verified:** human callers, accents, real phones and noise, perceived
  voice quality, venue latency; Voice Live billing for Hosted Voice. In one Greek
  call on `azure-speech` the agent inferred a case id from a fragment and
  proposed a decision: read identifiers back before deciding.

### 2.44.0: performance evidence on a deployed GHCP pilot (load test with latency waterfall)

- **`threadlight-loadtest` 0.2.0:** `scripts/perf_evidence.py` runs a budget-capped,
  production-gated load (cold sessions, ramp, steady concurrency) through the real
  Foundry hosted-agent Invocations endpoint (`hosted_agent.py`), joins every request
  to the agent's own Application Insights spans (`waterfall.py`) and reports p50/p95
  per segment (endpoint+sandbox+network, session start, model calls, tool and MCP
  calls, runtime residual, client and first-model-call time to first token, cold
  start), errors, model 429s (spans plus the Azure Monitor `AzureOpenAIRequests`
  metric), tokens per request, the deployment's TPM/RPM limits, documented hosted
  agent limits with Learn links, and the model cost per 1,000 successful requests
  calculated from measured tokens and Retail Prices meters (`capacity.py`). Hosted
  compute stays an estimate. Segments the traces cannot split are listed, never
  estimated. Outputs `specs/perf-evidence.json` and `docs/perf-evidence.md`/`.html`
  in the pilot value page style; `pilot_value.py` shows **Performance under load**.
- **GHCP container template:** per-turn OpenTelemetry spans from the Copilot SDK
  session events (`threadlight.copilot.turn`, `session_open`, `chat <model>`,
  `execute_tool <tool>`), metadata only, never prompt, answer, tool arguments or
  results; a throttled call's status is read from the message when the SDK leaves
  `status_code` empty.
- **Live (2026-11-11, eastus2, nonproduction, fresh returns-triage Fast-PoC, gpt-5.4
  GlobalStandard, deleted after the test):** run A, 300K TPM, up to 10 concurrent,
  233 requests: 2,291 model calls answered HTTP 429 and 73% of requests failed in
  the steady phase. Run B, 800K TPM, up to 4 concurrent, 103 requests: no 429,
  warm (later request in a running session) p50 33.2 s / p95 53.6 s, model calls
  32.1 s of a 32.6 s container p50, MCP calls 57 ms, runtime residual 351 ms,
  endpoint+sandbox+network 631 ms, cold start p50 3.8 s; model cost USD 75.66 per
  1,000 successful requests; 12 requests did not finish within the 300 s client
  read timeout and exported no server span. The client's first token arrives near
  the end (p50 31.5 s) because the agent streams its answer after the tool loop;
  the first model call's time to first token was 3.8 s.
- **Review fixes before merge:** warm excludes the first request of each session
  (its own `first_in_session` group); cost divides by successful requests with
  spans; the time breakdown is labelled calculated; request records are saved
  before the span fetch so a failed fetch never loses a paid run.
- **Found by the waterfall:** the agent also calls Copilot CLI built-in tools
  (`bash`, `task`, `web_fetch`, `rg`) that the template does not restrict; they
  dominated tail latency in run A. Tracked in #192, not changed here.
- **Not verified:** voice turns (not instrumented), private networking, higher
  scale than 10 concurrent, and the cause of the 12 unfinished requests.

### 2.43.0: identity end to end, proven live on a GHCP pilot

- **Least-privilege agent identity:** the GHCP pilot `hooks/postdeploy.sh` (and
  so every generate-only pilot) now grants the hosted agent's Entra agent identity
  only **Cognitive Services OpenAI User** on the Foundry account, instead of
  Foundry User on account and project. Live: no grant gives 401
  `OpenAI/responses/write`; that single grant worked on new sessions; the identity
  stayed the same across five versions. A session that already saw a 401 keeps
  failing after the grant: use a new session.
- **User context to tools (opt-in `TOOLBOX_NAME`):** `container.py` bridges a
  Foundry toolbox into the Copilot session (`_ToolboxBridge`), forwards the
  platform's `x-agent-foundry-call-id`, and uses a fresh session per toolbox turn.
  The native SDK MCP client rejected toolbox results (`structuredContent: null`).
- **`threadlight-connect/references/obo-downstream`:** user-scoped MCP server
  (delegated v2 token only, scope and app-role checks, no token in logs) and the
  live OBO recipe: `AgentBlueprint` endpoint scheme and `AgentOnBehalfOfUser`
  connection (both preview), consent on the agent identity.
- **Identity model** in `docs/agent-operations.md`: one diagram, proven vs
  documented vs not proven, channel gaps (playground, Teams/M365), and a measured
  kill-switch table (agent `:disable` 2 s; agent identity disabled 3 to 5 min;
  role removal 42 s; user app role removal on the next call).
- The new tests use `PyJWT[crypto]` and `aiohttp`, which the pytest job already installs
  through the control-plane package; they run in CI rather than skip.

### 2.42.0: cost per use case and per agent across pilots in one subscription

- **`threadlight-consumption-iq` `portfolio` (opt-in, read-only):** Cost Management
  Query at subscription scope, resource groups mapped to use cases by resource-group
  tags (`--use-case-tag`, first match wins), an Unattributed row so the subscription
  total stays complete. Writes `specs/cost-portfolio-manifest.json`
  (`threadlight-cost-portfolio/v1`) and `docs/cost-portfolio.md`.
- **Per agent:** a resource group shared by several agents is split by each agent's
  share of successful `invoke_agent` spans (`gen_ai.agent.name`,
  `microsoft.foundry.project.id`) from the named Log Analytics workspaces; server
  spans counted, client spans only as fallback. Labelled Calculated.
- **Cost per successful invocation:** measured cost ÷ successful agent invocations,
  labelled as not the SPEC § 14 success event; per-pilot KPI-003 stays `reconcile`.
  No telemetry gives no unit cost, never zero.
- **Forecast:** Cost Management Forecast per use case for the top 10 by cost, with the
  existing bounded retry; `FailedDependency`, throttling or outside the top 10 give a
  run-rate labelled as such. Horizon fixed at 30 days.
- **Cross-product boundary (documented with Learn links):** Copilot Studio and
  Microsoft 365 Copilot pay-as-you-go meters billed to the subscription appear in
  Cost Management and are included; seat licences and prepaid credits are not Azure
  usage; the Graph Copilot cost API is beta and per security group, not read.
- **Live (2026-11-11, internal subscription, read-only):** 10-day window, totals
  complete, two pilots with agent telemetry (one text agent plus its Hosted Voice
  front-end sharing a Foundry account), 7 of 10 forecasts returned, 3 throttled and
  shown as run-rate. The first live run caught a KQL syntax error (`project` is an
  operator); a code review caught non-USD amounts labelled USD, a zero-row forecast
  shown as $0 and a horizon label mismatch. All fixed with regression tests.
- **Not verified:** token-weighted agent allocation (current hosted-agent spans carry
  no `gen_ai.usage.*`), Copilot Studio meters in a real portfolio (not exercised: no
  Copilot Studio service among the attributed use cases here), a non-USD billing account (refused, as `actuals` does).

### 2.41.0: EU AI Act customer handoff bundle (evidence and open items, never a compliance claim)

- **`threadlight-production-ready/scripts/compliance_handoff.py`:** writes
  `docs/compliance/customer-handoff.md` / `.json` plus the existing article map. It
  reuses `ai_act_evidence.py` (governance validation, scorecard, SBOM, identity,
  evals, red team) and `pilot_value.py` (Foundry eval run, showcase scenarios), and
  reads the post-deploy safe-check.
- **Classification questions** (AI system, provider or deployer, Article 5,
  Annex I / III, Article 6(3), profiling, interaction, Article 27 scope) stay open
  until the customer's reviewer records answers in `specs/ai-act-classification.json`.
- **Obligations** (Articles 4, 9, 11, 12, 13, 14, 15, 26, 26(6) log retention, 27,
  50(1), 50(2) for a voice front-end): evidence with path and SHA-256, states
  `evidence-present` / `partial` / `recorded-by-reviewer` / `open`, an open item
  for each gap. Log retention and the Article 50(1) disclosure are never inferred.
- **Microsoft vs customer split:** PaaS-agent column of Microsoft's AI agent shared
  responsibility model, with where Threadlight evidence sits per row.
- **Dates corrected:** Regulation (EU) 2026/1744 moved high-risk requirements to
  2 December 2027 (Annex III) and 2 August 2028 (Annex I); the skill no longer says
  they land in 2026. Both regulations cited on EUR-Lex (text checked 2026-11-11).
- **Verified:** offline unit tests (`tests/test_compliance_handoff.py`, RED first).
  No legal review; the bundle does not state or certify compliance.

### 2.40.0: one agent with skills or several agents, a recorded design decision

- **`threadlight-design` discovery question 10 (Agent topology):** asks whether
  the process stays one agent with skills or splits into several agents, and
  recommends `single-agent-with-skills` unless a hard split trigger holds
  (`security-compliance-boundary`, `separate-owning-team`,
  `independent-release-cadence`, `measured-single-agent-limit`).
- **SPEC § 11e `agent_topology`:** decision, split triggers, inter-agent protocol
  and eight criteria (latency hops, sessions, quota, failure points, cost,
  ownership boundary, governance boundary, eval complexity).
- **`references/process-traits.md` Agent Topology:** criteria table and what
  Foundry supports today, from Microsoft Learn (checked 2026-11-11): Cloud
  Adoption Framework single vs multiple agents; Connected Agents not in the new
  Foundry Agent Service; `a2a` tool GA on A2A 1.0; incoming A2A documented for
  prompt agents (hosted agents not documented, left open); Foundry visual
  workflows preview, retiring December 1, 2026, no hosted agents; Agent Framework
  workflows inside a hosted agent as the code path; model quota pooled per
  subscription, region, model and deployment type.
- **Boundary:** a split gives each agent its own SPEC and pilot. Threadlight does
  not generate the inter-agent wiring; the SPEC records it as an open item.
- **Verified:** offline text contract
  (`skills/threadlight-design/tests/test_agent_topology_decision.py`) and the
  rebuilt Cowork design bundle. No runtime or live multi-agent evidence.

### 2.39.1: second live run of the governed voice demo on the post-review build

- **Live (2026-11-10, eastus2, nonproduction, synthetic TTS audio, no human
  voice):** the 2.39.0 review fixes ran on a new agent version (v3) with a new
  signed policy (v3) and a redeployed voice wrapper. The official
  `microsoft-foundry` voice smoke passed; spoken request -> `pending_approval`
  with no effect -> Approver decision -> spoken resume -> one recorded decision
  and audit carrying the v3 policy digest.
- **Interruption:** the caller interrupted the escalation turn after the pending
  record had been sent; the next answer carried a pending record again, the
  governance store held one new approval request and nothing was written.
- **Speech recognition:** a spoken case id that lost its dashes ("RMA, W05C")
  found no case; the agent recorded nothing and asked for the exact id.
- **Workshop § 6.6b:** timings are now ranges over three spoken calls (pending
  record 11-54 s after the end of speech; resume 10-12 s), plus "spell the case
  id", the interruption result and the `--gateway-url .../mcp` note for
  `demo_capacity.py warm`.
- **Not verified:** real human speech, an interruption before the pending record
  was sent (unit tests only), audio quality, venue latency.

### 2.39.0: one pilot with text, voice and the governed write (Hosted Voice on the governed GHCP host)

- **Governed voice bridge.** With `THREADLIGHT_VOICE_BRIDGE=1` the governed GHCP
  host (`references/governance/ghcp-container.py`) also serves Voice Live Bridge
  1.0. Each spoken turn runs the same governed invocation as `POST /invocations`.
  A `governance_pending` result reaches the caller as unspoken application data
  (`response.output_data.done`), so `threadlight-review-action` gets the exact
  record; the host keeps it for the call and gives the original arguments and
  operation id back as a host record for the resume. Barge-in never cancels a
  governed turn in flight (that would make the write an unknown outcome); long
  identifiers are not read aloud.
- **Generator wiring.** Governance `compose` keeps `invocations_ws` and the voice
  wrapper; the voiced GHCP agent pins `azure-ai-agentserver-invocations==1.3.0`
  and `-core==2.3.0` and drops the MAF-only `-responses` (core below 2.2).
  `generate_only` adopts a design-owned MCP server's exact, sha256-hashed
  `requirements.lock` instead of replacing it, skips `specs/sample-data` when the
  design has none, and the pilot Bicep passes `RETURNS_COSMOS_URL` to the MCP
  server, so the governed-write kit generates from `specs/` and `AGENTS.md`
  without hand edits (the kit's agent instructions moved to `AGENTS.md`, its
  SPEC gained § 9 scenarios and § 11e). The generated DEPLOY guide says to
  redeploy the voice wrapper after every new agent version.
- **Docs.** Workshop § 6.6b facilitator script with live timings, governance
  runbook section and kit README voice variant.
- **Live (2026-11-10, eastus2, nonproduction):** spoken request (synthetic TTS
  audio, no human voice) -> `pending_approval` with no effect -> Approver decision
  -> spoken resume -> one recorded decision and audit; official
  `microsoft-foundry` voice smoke passed against the governed wrapper.
- **Not verified:** real human speech, barge-in during a governed turn, venue
  latency; operator-side image builds for publisher, business, control plane,
  gateway and the agent still use a separate operator azd project.

### 2.38.0: pilot value page for the process owner and sponsor

- **`threadlight-production-ready/scripts/pilot_value.py`** (skill 0.16.0)
  writes `docs/pilot-value.html` (self-contained, printable, no script),
  `docs/pilot-value.md` and `specs/pilot-value.json` from evidence the pilot
  already produced: the Foundry eval score against its bar and the delivery
  check, showcase-scenario results from `docs/invoke-results.md`, the
  post-deploy safety check, the readiness review, the reconciled cost per
  successful interaction (through the KPI-003 reader, so a tampered or stale
  bundle is not relayed), measured spend and its monthly pace, the cost
  forecast, `qualification/roi.md` and the SPEC business KPI targets. Every
  item is labelled Measured, Calculated, Estimate, Target or Not measured yet;
  a forecast never fills a measured figure and a missing input is never filled.
  It reads only and changes no input.
- **Lifecycle Canvas:** "Go-live and value" shows a **Pilot value page** fact
  from `specs/pilot-value.json` (validated schema, counts and page path; a
  forged summary renders as unreadable).
- **Docs:** workshop closing segment 6.7, readiness guide subsection and a
  "decide whether to continue" path on the Production page.

### 2.37.0: App Insights project connection moves to an idempotent postprovision hook

- **Root cause (service-side, eastus2, 2026-11-10).** Every Foundry
  `connections/write` returned `500 InternalServerError` even though the service
  saved the connection. This held for account and project scope, for
  `AppInsights` and `CustomKeys`, and with API versions 2025-04-01-preview and
  2025-06-01, including on a new account without a project. The same call in
  westus3 returned 200. ARM retried the PUT indefinitely, so `azd up` hung until
  it was cancelled. The pilot connection already matched the official
  foundry-samples connection and the `azd-ai-starter-basic` template, so the
  template shape was not the cause.
- **Deterministic deploy.** The pilot `infra/main.bicep` no longer declares the
  connection. A new `hooks/postprovision.sh` (wired in `azure.yaml`,
  `continueOnError: false`) reuses an existing connection or writes it once. On
  an error it accepts the connection only if a read-back shows it saved;
  otherwise it fails with the service error. The connection string is sent from
  a private temp file and never printed. The `AZURE_AI_APPINSIGHTS_CONNECTION_ID`
  output is now the deterministic name, and the hook records the real id.
- **Docs.** Deploy failure mode F-23, a GHCP README row, generate-only notes and
  WORKSHOP-1H-QUICKSTART §5.6 (recovery for packages generated earlier).
- **Tests.** `test_appinsights_connection_hook.py` runs the hook against a fake
  `az`/`azd` (created, error but saved, error and nothing saved, already present,
  wiring). The pilot Bicep test now asserts that no connection resource is
  declared.
### 2.36.0: runnable case-list workspace shape; human sign-in approval evidence on GHCP

- **`threadlight-workspace-ui` (#134).** `references/shapes/case-list/` is now a
  runnable vanilla HTML/CSS/JS queue with a detail pane, the three HITL panels
  and a JSON data contract that includes the governed gateway's
  `pending_approval` record. A pending item shows its operation and the
  `threadlight-review-action` command; the page never approves or records a
  governed decision itself. SKILL.md gains an availability index: the other
  five shapes are not shipped and are generated from the spec, and the hand-off
  must say so instead of claiming reuse. A new test suite checks the referenced
  paths, serves the shape and syntax-checks its scripts.
- **S8 human sign-in follow-up.** A fresh escalation on the GHCP kit was approved
  by the Approver's own interactive browser sign-in through
  `threadlight-review-action`, then resumed with one receipt-bound effect and an
  unchanged replay (`docs/governed-returns-validation.md`).

### 2.35.0: governed-write workshop kit with a live governed write on GHCP

- **`governed-write` action mode.** A third design mode between the
  recommend-only Fast-PoC and the Production path: reads stay unbound and
  exactly one consequential tool is bound to the governed MCP gateway
  (`pre_tool_call`, signed policy, decision receipt, idempotency). Human approval
  is selected in the signed registry (`approval_mode: deferred`,
  `approval_requirement: policy`), so an ACS allow stays autonomous and only an
  escalation needs a person. `skills/_shared/action_mode.py`
  (`governed_write_gaps`) checks SPEC § 6/§ 11a consistency, the recorded
  policy rules, downstream service and governance foundation; design,
  generate-only (the bound write never becomes a directly callable mock
  effect), safe-check, threadlight-auto (routes the binding through
  threadlight-govern), Pattern 0 and the lifecycle canvas honour it.
- **GHCP deferred approval.** The generated GHCP relay is now a resume adapter:
  for gateway tools marked deferred it adds the `governance_operation_id`
  selector, forwards it as the original `Idempotency-Key`, validates
  `pending_approval` results and emits a host-owned
  `event: governance_pending` SSE frame. `generate.py` no longer rejects GHCP
  deferred mode; requesting-user confirmation stays MAF-only.
- **Workshop kit** `examples/governed-write-ghcp/`: SPEC, four Rego business
  rules with a native ACS test, synthetic case pool, pilot MCP read server,
  business authority Bicep, policy build, publisher job, seeding, invocation,
  warm/cool and Entra scripts, plus the facilitator runbook.
  `docs/WORKSHOP-1H-QUICKSTART.md` gains an optional governance segment.
- **Live evidence (S8).** On 2026-11-10 a Foundry hosted GHCP agent showed a
  model-driven allow, a gateway deny, pending approval with no effect, an
  Approver decision, the resumed write and an unchanged replay, recorded in
  `docs/governed-returns-validation.md` with its limits (operator-recorded
  delegated approval, one binding, public-authenticated nonproduction).
- **Generator fixes found live.** Optional `tags` and `min_replicas` (0-2,
  default 1) in the foundation configuration; a gateway startup probe so ACA
  does not kill it while it verifies the signed bundle; `returns-mcp.Dockerfile`
  builds in ACR remote builds (no `FROM --platform=... ${ARG}`); the Entra
  script sets the required `idtyp` optional claim.
### 2.34.0: pilot MCP Container App scales to zero by default

- **No always-on MCP replica.** The GHCP pilot infra (`main.bicep`) exposes
  `mcpMinReplicas` (default `0`, max 2), mapped to `${MCP_MIN_REPLICAS=0}` in
  `main.parameters.json`. It replaces the hard-coded `minReplicas: 1`. The
  canonical `threadlight-mcp-aca` module gains the same `minReplicas` parameter
  (default `0`). To keep a demo warm, run `azd env set MCP_MIN_REPLICAS 1`
  with `azd provision`, then set it back to `0`.
- **Docs.** `gotchas.md`, `azd-extension-sdk.md`, the `azd-modules` README, the
  `threadlight-mcp-aca` skill and `WORKSHOP-1H-QUICKSTART.md` (warm-up before the
  demo, reset afterwards) now describe the cold-start trade-off. They drop the
  unmeasured "200-500s" claim.
- **Live check (2026-11-10, eastus2).** The regenerated infra set
  `minReplicas` to 0 on the deployed MCP app through `azd provision`, and
  `azd provision --preview` with `MCP_MIN_REPLICAS=1` showed `0 => 1`. With
  0 replicas, K1 passed in 68 s (cold) and K2–K6 passed in 43–55 s; all MCP tool
  calls succeeded.
- **Regression test.** `test_mcp_container_app_scales_to_zero_by_default_with_warm_opt_in`.

### 2.33.0: opt-in voice front-end on the GHCP hosted agent (Foundry Hosted Voice, preview)

- **Voice front-end, same agent.** Foundry documents a voice-based agent that
  uses an existing hosted agent as its conversation engine
  ([Microsoft Learn](https://learn.microsoft.com/azure/foundry/how-to/voice-first-with-hosted-agent)).
  With `THREADLIGHT_VOICE_BRIDGE=1` the GHCP `container.py` now serves Voice Live
  Bridge Protocol 1.0 on `/invocations_ws` through the typed `VoiceAgentServerHost`:
  `session.start` -> `session.ready`, each `user.message` runs one turn of the same
  Copilot session logic and returns its final answer as `response.output_text.done`
  + `response.done`; barge-in, cancel and timeout abort the Copilot turn; one call
  is one conversation, deleted at `session.end`. `/invocations` is unchanged.
- **Opt-in gate.** SPEC § 11e `voice_frontend: hosted-voice` needs the same user
  opt-in as `agent_type: voice` (`voice_opt_in_source: user`,
  `voice_opt_in_evidence`, `preview_acknowledged: true`); item 2c in
  `foundry-only-agents.md`, `runtime-policy.json` contract 2.2.0, design
  templates. An incomplete or agent-written opt-in generates the agent text-only
  and records why.
- **Generator.** `generate_only` adds `invocations_ws` 1.0.0 and the Voice Live
  metadata to the hosted target, a managed `kind: voice` wrapper `<agent>-voice`
  with `conversationEngine` (no model, tools or code on it), azd `>=1.32.0`, and a
  DEPLOY.md section with the official `microsoft-foundry` `smoke_test_voice.py`.
  The self-check accepts exactly that wrapper.
- **Dependencies.** `azure-ai-agentserver-invocations` 1.0.0b6 -> 1.3.0 and
  `azure-ai-agentserver-core` 2.0.0b7 -> 2.3.0 (GA), hashed lock regenerated.
- **Docs.** GHCP README voice section with proof boundaries, deploy skill,
  generate-only mode, operations guide, Pages basics, and an optional
  preview-labelled voice segment in the 1-hour workshop.
- **Live findings folded in (2026-11-10, eastus2).** `azure.ai.agents` 1.0.0
  needs `AZD_ALPHA_ENABLE_AGENTS_VOICE=true` to package `kind: voice`; a turn with
  MCP tool calls failed with `response_timeout:first_output`, so the container now
  speaks a hold message (`THREADLIGHT_VOICE_HOLD_TEXT`, SPEC `voice_hold_text`)
  before Voice Live's announced deadlines; spoken text drops markdown markup; an
  aborted Copilot turn is settled on its `session.idle` so it cannot end the next turn.
- **Live evidence:** official `microsoft-foundry` `smoke_test_voice.py` passed
  against the generated wrapper, and TTS-generated spoken questions (including an
  RMA triage with MCP tools) returned the expected decision as synthesized audio.
- **Not verified:** perceived audio quality, recognition of real human speech,
  barge-in through Voice Live and production latency. The MAF runtime has no
  Bridge handler.

### 2.32.0: generated SPEC rubric judges the full business-rule text

- **Rubric prompt.** `generate_only.py` now puts each `### BR-nnn` rule's
  bullet text (Condition, Action, Exception, Output; KPI lines dropped) into the
  `spec_business_rules_rubric` judge prompt, not only the rule title, and tells
  the judge that a title is only a label. In the 2026-11-10 live returns-triage
  regression the title "Cite, propose, and hand off — never record" made the
  judge score 7 of 18 correct answers 1 because they named the human who records
  the decision, which the rule body requires. Mean 3.389 failed the threshold of
  4 and left the Foundry package INCOMPLETE. With the fix, the same design,
  agent version and dataset scored 4.222 (all 18 rows at 4 or 5) and the package
  gate reported COMPLETE. Table-form rules without a body keep their title.
- **Regression test.** `test_spec_rubric_prompt_carries_full_rule_text_not_only_titles`.

### 2.31.0: lean threadlight-deploy core skill with situational references

- **Deploy skill split.** `skills/threadlight-deploy/SKILL.md` drops from 3,991
  to under 900 lines. The core keeps the path every run needs: Foundry-only and
  full-package gates, selected governance entry, runtime-policy pre-flight,
  analysis, the phase sequence, the post-deploy gate, the failure-mode index and
  companion skills. Situational material (generate-only contracts, posture gate
  details, Phase 2 templates, validation checklist, post-deploy gate steps,
  architecture reference, showroom, Teams, azd project, module composer, demo
  seed, prep-guide walkthrough, Citadel handoff, gotchas) moved verbatim into
  `skills/threadlight-deploy/references/*.md`, each linked from the core with a
  "read when" pointer. Only relative links were rebased.
- **Content filtering.** The hand-written RAI policy recipe is replaced by a
  pointer to the official `microsoft-foundry` guardrails references.
- **Guard test.** A new test keeps the core under the 900-line ceiling and checks
  that every referenced `references/*.md` exists and links back to the skill.
  Contract tests that read moved statements now read the reference file.

### 2.30.0: safe-check post-deploy stops flagging deliberate pilot deferrals

- **Deferred resources.** A Fast-PoC pilot deliberately skips AI Search and Blob
  (Foundry IQ is left to `threadlight-ground`), and threadlight-deploy records
  that in `specs/deferred-steps.md`. Post-deploy safe-check now lists those types
  under `deferred_resource_types` instead of reporting "missing resource type"
  gaps; any other missing type is still a gap.
- **Foundry playground channel.** A channel bound to the design's generic
  `agent` service is now matched to the hosted agent through the manifest's
  declared host, so it no longer reports "no matching ACA" when `azure.yaml`
  names the agent after the process.
### 2.29.0: awesome-gbb ports stay Threadlight-owned; orphaned MCP fixture helpers removed

- **Ownership kept.** `threadlight-citadel-hub`, `threadlight-citadel-spoke`,
  `threadlight-tenant-isolation` and `threadlight-mcp-aca` stay Threadlight-owned
  ports, not pointers to awesome-gbb: the dependency policy keeps Threadlight
  running on `azure@azure-skills` plus threadlight-skills only, and
  `test_threadlight_owned_ports.py` enforces that routing. A diff against the
  current awesome-gbb sources showed only the port-time renames and Threadlight
  fixes, so no other content was removed.
- **Removed.** `threadlight-mcp-aca` no longer ships `fixture_ownership.py` and
  `fixture_cleanup_guard.sh`. Only the awesome-gbb CI consumer fixture executed
  them, and that fixture was never ported. The SKILL.md paragraph that described
  it is replaced by the general teardown rule (skill version 2.0.1).
- Plugin and marketplace version 2.30.0.
### 2.28.0: workshop model choice backed by a small measured comparison

- **Copilot Fusion guidance.** `docs/WORKSHOP-1H-QUICKSTART.md` § 2.3 now reports
  a small comparison on the returns-triage brief (two design runs and one live
  deploy per setting). Use Claude Opus 5.5 at medium for design; Fusion
  Standard is a reasonable deploy choice when credits are short (same live chain,
  no hand edits, longer run); avoid Fusion High for this chain. The note says it
  is not a benchmark.

### 2.27.0: smaller payload: uncited planning history moved to git history

- **Design history trimmed.** `docs/superpowers/` kept 44 dated specs and plans
  (about 36.5k lines) that shipped with every plugin install. Only the six
  records that current skills, tests or docs still cite remain; the rest live in
  git history, and `docs/superpowers/README.md` points to the last commit that
  holds them all. A blueprint test now fails if an uncited record is added back.
  No skill, generator or runtime behaviour changes.

### 2.26.0: workshop readiness: recommend-only Fast-PoC, honest runbook, Copilot Fusion note

- **Recommend-only Fast-PoC.** A Fast-PoC design now records
  `"action_mode": "recommend-only"`: SPEC § 6 exposes only read tools, § 11a
  governance is `mode: off` with reads unbound, and recording the decision is a
  human step in § 8. The design validator, generate-only (exit 6 on a write),
  Pattern 0, safe-check, the threadlight-auto planner and the canvas treat it the
  same way, so a workshop pilot no longer shows `selected-governance-not-packaged`
  or runs a consequential write without enforcement. Full mode and the Production
  path keep the governance interview.
- **Workshop runbook.** `docs/WORKSHOP-1H-QUICKSTART.md` now carries the measured
  minute budget (dated, model named, "will vary"), a before-the-session checklist,
  a fallback to a prepared design, a mandatory skill-order preflight with the
  installed `official_skills.py`, and a model note for
  [Copilot Fusion](https://docs.github.com/en/copilot/concepts/models/copilot-fusion).
- **Hosted GHCP runtime.** A new conversation no longer logs a resume traceback;
  a real resume failure is retried once and then returned as a clear error
  instead of silently starting an empty conversation.
- **Fixes.** The case-study proof figure stays in the first mobile viewport with
  wider fallback fonts; the canvas workspace-watcher tests wait for readiness and
  conditions instead of sleeping; safe-check reports record the workspace path
  relative to the report.
- **Live check (2026-11-09, Copilot Fusion Standard, internal test
  subscription):** a fresh Fast-PoC design came out recommend-only (≈11 min);
  generate-only and `azd up` with no hand edits; killer prompts HTTP 200 with
  recommendations only (no write tool registered); business-rules rubric 4.39 vs
  threshold 4; package gate COMPLETE; safe-check gaps only for the deferred AI
  Search and Storage modules. The CLI reported ≈19 AI credits for design plus live
  deploy and eval with Fusion Standard; one run, not a benchmark.

### 2.25.0: workshop pilot deploys and evaluates live with no hand edits

- **Why.** A live `azd up` of the 2.24.0 workshop pilot reached the Full Foundry
  package only after six hand edits (MCP image layout, agent runtime, eval config,
  evaluation role, App Insights connection, manifest fields). Each was turned into a
  generator or reference fix and re-proven live on an internal subscription: three
  further live runs, the last with zero edits to generated files.
- **Deploy (generate-only and GHCP pilot).** The MCP image mirrors the repository
  layout the design server expects, and generated tests import it under that layout.
  The pilot Bicep grants the deployer Foundry User at account scope for evaluations
  ([evaluation permissions](https://learn.microsoft.com/azure/foundry/observability/how-to/evaluation-permissions))
  and creates the project's App Insights connection
  ([hosted-agent telemetry](https://learn.microsoft.com/azure/foundry/agents/how-to/configure-hosted-agent-telemetry)).
  Model capacity follows `specs/foundation.md` (1 unit = 1,000 TPM) with a safe
  minimum. A generated `scripts/record_deploy_evidence.py` fills the agent, trace and
  App Insights fields of the package manifest.
- **Hosted agent runtime.** One Copilot session per Foundry session instead of one
  per container; eval rows send `"new_conversation": true` and `"stream": false`;
  plain-text invocation bodies work, so `azd ai agent invoke <agent> "<text>"` no
  longer returns 400; unserialisable SDK events no longer end a stream (also in the
  governed adapter).
- **Local test (Pattern 0).** After a rejected write the agent still states its
  decision; a read-only `knowledge_search` covers `specs/knowledge/` when the SPEC
  names no knowledge tool.
- **Safe-check.** An unpackaged selected governance is reported as
  `selected-governance-not-packaged` in both phases, with or without the native
  packages installed.
- **Live result (final run, returns-triage):** killer prompts 5/5 with HTTP 200,
  business-rules rubric 4.57 vs threshold 4, flat per-row latency, package gate
  COMPLETE. Expected safe-check gaps remain: AI Search and Storage (deferred to
  `threadlight-ground`) and selected governance not packaged (`threadlight-govern`).

### 2.24.0: workshop chain works end to end (design → local test → deploy)

- **Why.** A Copilot CLI run of the 1-hour workshop prompts on 2.23.0 found two
  blockers: `threadlight-deploy` generate-only refused (exit 5) after
  `threadlight-design`, and with `--force` overwrote the design's MCP server and
  its safeguards; Pattern 0 ignored the project's `AGENTS.md`, exposed only
  generic CRUD tools and no policy search, so killer prompts stopped on an
  approval request (K2 and K3 passed 1 of 3 runs).
- **Deploy adopts the design's MCP server.** `src/mcp/server.py` stays
  byte-identical; generate-only adds the pinned entry point, hashed lock and
  Dockerfile and records the adoption in `specs/mcp-adoption.json`. A design
  server missing a SPEC § 6 tool or importing an unpinned package is refused with
  exit 6. Generated servers answer `logging/setLevel`. The model comes from
  `specs/foundation.md`. AI Search, Blob storage and the Foundry IQ knowledge base
  selected in § 11c are listed as not provisioned instead of silently missing.
- **Pattern 0 follows the design.** It runs `AGENTS.md`, the SPEC § 6 tool names
  (backed by the design server's functions or the sample data), a read-only
  search over `specs/knowledge/`, and human approval for writes only (Streamlit
  Approve/Reject; headless `--ask` rejects unless `--approve-tool` names the tool).
- **Learn-aligned hosting guidance.** The hosted-agent pilot no longer creates a
  capability host ([migration guide](https://learn.microsoft.com/azure/foundry/agents/how-to/migrate-hosted-agent-preview));
  East US 2 is listed for hosted agents ([regions](https://learn.microsoft.com/azure/foundry/agents/concepts/hosted-agents#region-availability)).
- **Smaller fixes.** The killer-prompts keeper script targets `agent.yaml`; the
  generate-only `pending-deploy` placeholder no longer counts as verification
  evidence in the planner or the canvas; the workshop guide covers blocked PyPI.
- **Not verified here:** no live `azd up` (the capability-host removal is not yet
  proven live), no Docker builds and no real-model killer-prompt run.

### 2.23.0: Lifecycle Canvas rebuilt for the process owner

- **Why.** A review of the Copilot App canvas scored 16/40: on the complete
  returns-triage example it reported "0/6 phases complete", looked for the legacy
  `specs/govern-manifest.json`, placed governance after deploy, repeated one root
  blocker 13 times across five tabs and never showed the next action.
- **Single source for the gate chain.** The canvas now reads `threadlight-auto`'s
  committed plan (`.threadlight/auto-next.json`, written by
  `orchestrator.py --commit`) instead of a parallel stage list. It still spawns no
  process: a missing or out-of-date plan (older than its inputs or 24 hours) offers
  **Refresh the plan**, a new chat intent that asks to rerun the planner.
- **Surface for the process owner** (side panel first): **Now** (state in process
  language, the one root blocker, one named next action); **The process** from
  `specs/SPEC.md` (steps, business rules with only derivable proof, human
  decisions, KPIs); **Proof path** (planner gates with "you are here", one
  "waiting on" instead of repeated blockers); **Go-live and value** (readiness,
  cost estimate, freshness); technical details collapsed. Empty workspaces start
  with "Describe your process".
- **Honest states.** A planner re-run cascade keeps evidenced progress visible
  ("will be re-checked"); a stage still missing its artifacts is waiting; offline
  artifacts never read as proven live. The workspace prerequisite check is its own
  "Before you start" row. Rule proof chips follow evaluation and governance
  evidence ("2 scenarios · not run yet", "passed offline", "passed live") and never
  claim a pass without a result. Registry fixes: current
  `specs/governance-manifest.json`, govern and governed-actions before deploy,
  scaffold files no longer count as running.
- **Accessibility.** Status uses text and shape, not colour alone; dark-mode
  primary contrast passes AA; ordered-list semantics for the proof path.
- **Not verified here:** the canvas was tested with the loopback fixture in
  Chromium, not inside the Copilot App panel.

### 2.22.0: Agentic Loop bridge exports an SDD brief for the published plugin

- **Why.** The GBB Agentic Loop now ships as the published
  [`foundry-agentic-loop`](https://github.com/github/awesome-copilot/tree/main/plugins/foundry-agentic-loop)
  plugin (`copilot plugin install foundry-agentic-loop@awesome-copilot`). Its SDD
  mode runs Specify → Implement → Verify → Deploy from a self-contained `brief`,
  and Specify writes the EARS `docs/spec.md` and `.azure/deployment-plan.md`
  itself. The five-stage `/spec2cloud` flow is legacy.
- **Change.** `export_agentic_loop_spec.py` now defaults to `--target sdd-brief`
  and writes a brief (suggested path `docs/threadlight-brief.md`) whose sections
  map onto the plugin's SDD spec template (checked at `github/awesome-copilot`
  `60988c0d`): rules and human gates for EARS, scenarios for evaluation, data and
  seed facts, tools with side effects, decisions already taken and what is left
  to the loop. `--target spec2cloud` keeps the previous `docs/spec.md` output
  byte-identical for legacy workspaces.
- **Docs.** `docs/AGENTIC-LOOP-BRIDGE.md`, the README section and the
  `threadlight-design` note describe the new path; worked example
  `references/agentic-loop-export/returns-triage.brief.md`.
- **Not verified here:** the brief was not run through the Agentic Loop SDD
  workflow; tests check shape, determinism and the committed examples only.

### 2.21.0: official skills at azure-skills v1.2.113; Foundry voice agents on explicit opt-in

- **Official skills lock** regenerated from fetched content at
  microsoft/azure-skills `v1.2.113` (`3c892284`): `azure` 1.2.113, `azure-cost`
  1.0.18, `foundry-iq-skills` 0.2.8. Every residual and Threadlight-owned
  exception was re-checked at the new tag; none became covered except voice.
- **Voice skills now default to the official skill.** `foundry-voice-agents` and
  `foundry-voice-live` map to `microsoft-foundry` create-voice (Prompt Voice and
  Hosted Voice, added upstream in v1.2.98), partial coverage.
  `agent-framework-harness` stays residual: the new managed harness is the
  Foundry Copilot harness for prompt agents, not Agent Framework
  `create_harness_agent`.
- **Foundry voice agents are allowed on an explicit user opt-in only**
  (maintainer decision). They are preview
  ([Microsoft Learn](https://learn.microsoft.com/azure/foundry/agents/overview#how-voice-based-agents-work)),
  so the SPEC records `agent_type: voice` with `voice_opt_in_source: user`,
  `voice_opt_in_evidence` and `preview_acknowledged: true`; an agent never offers
  one. Threadlight generates no voice runtime: `threadlight-deploy` hands the
  agent to the official `microsoft-foundry` create-voice, deploy and invoke
  guides, and `generate_only` refuses `agent_type: voice` with exit 4. The Full
  Foundry package gate accepts `agent.kind: foundry-voice` only with the three
  opt-in fields. `runtime-policy.json` contract 2.1.0. Other preview-only
  capabilities, including the managed Copilot harness, stay excluded.
- **Presenter deployment pin** follows the changed official deploy guide
  (new sha256). The v1.2.79 pin used by 2.19.1 to 2.20.x contracts stays accepted
  read-only in `presenter-deployment-pin-legacy.json`.
- **New official companions linked**: `azure-quotas` (deploy), `azure-advisor`
  (production-ready, separate `azure-advisor@azure-skills` plugin) and
  `cost-optimization` (consumption-iq). The README states the official plugins'
  `SessionStart`/`PostToolUse` telemetry hooks and the
  `AZURE_MCP_COLLECT_TELEMETRY=false` opt-out.
- **Not verified here:** no live Foundry voice agent was created or evaluated;
  the gate and routing are offline contracts.

### 2.20.1: generate-only output aligned with threadlight-design (issue #161)

- **Root cause.** Studio's live run on 2.20.0 showed that generate-only mode
  read SPEC § 6 only from the summary table. threadlight-design writes § 6 as
  `` ### `tool` `` subsections, and its table said "Input: none / see below", so
  every generated tool got a single `none_id` argument. Tools were classified
  `write` by name, ignoring § 5b (Read/Write) and § 11a (`consequence:`). The
  eval dataset used `prompt` while deploy expected `query`. The project
  capability host carried `capabilityHostKind`, which triggers BCP037. The
  project-tools harness could call a tool with `{}`, and nothing prevented
  `__pycache__`/`.pyc` files in the generated output.
- **Fix: § 6 parser.** `generate_only.py` reads arguments from the subsection
  **Inputs** (table or `` `name: type` required `` prose) with the table as a
  fallback; unreadable subsection inputs keep the table arguments;
  template-style unticked headings (`### get_member`) are read when they carry
  tool bullets; placeholders never become arguments; no tools is an error.
  Read/write precedence: § 11a, § 5b, idempotency column, then name prefix.
- **Fix: dataset.** `query` is canonical; `prompt` and `input` are accepted by
  the generator and by the generated `run_evals.py`.
- **Fix: BCP037.** The project-level capability host no longer sets
  `capabilityHostKind` (pilot `main.bicep`, `foundry-account.bicep`,
  `foundry-project-capability-host.bicep`); the account-level host keeps it.
  The self-check fails on any BCP037 warning.
- **Fix: harness.** `project_tools.py` fails a tool with no arguments,
  placeholder arguments or an unresolved required `*_id`. It sends `{}` only
  to tools whose SPEC explicitly declares inputs as `none` (`no_inputs`).
- **Fix: bytecode.** New `no-bytecode` self-check; the generator, harness and
  self-check run with bytecode writing disabled.
- **Docs.** The speckit § 6 contract, the deploy generate-only notes and the
  local-test harness failure modes are updated.
- **Tests.** End-to-end regression on a Studio-format SPEC (headings-only § 6)
  in `skills/threadlight-deploy/tests/test_generate_only.py`.

### 2.20.0: `threadlight-deploy` generate-only mode (deploy-ready repository without a subscription)

- **Root cause.** Threadlight Studio must hand users a complete repository that
  is ready to deploy, produced by a real Threadlight run up to
  `threadlight-deploy`, but generated in a hosted container with no Azure
  subscription and no `az`/`azd` login. `threadlight-deploy` had no
  generate-only mode. Its Phase 5 relied on `azd ai agent init`, which needs a
  login and writes nothing without it. Phase 2, the Phase 3 checklist and Phase 5
  also described conflicting layouts (`infra/core` + `agent.yaml` + `src/agent`
  versus the GHCP pilot scaffold).
- **Fix: generate-only mode.** `skills/threadlight-deploy/scripts/generate_only.py
  --project <ws>` runs Phases 0, 1, 2, 3, 5 and 6 offline and deterministically
  from the vendored templates, with no network.
  - The GHCP pilot scaffold (`references/hosted-agent/ghcp/references/pilot`) is
    the only canonical source of `azure.yaml` (inline hosted agent service, no
    `agent.yaml`) and `infra/`.
  - It never runs `azd ai agent init`.
  - It refuses prompt agents and refuses to overwrite existing files without
    `--force`.
- **Posture and deferred steps.** The default posture is demo-sandbox
  (`specs/deployment-posture.md`). T-0, 3.5, the Azure steps of 6.5 and Phase 7
  Citadel are recorded in `specs/deferred-steps.md`.
- **Pins and lockfiles.** Dependencies use exact `==` pins with hashed
  lockfiles for the agent, the MCP server and the evals. The generated repo
  includes offline agent unit tests.
- **Evals.** `evals/run_evals.py`, `evals/eval_dataset.jsonl` and
  `evals/eval-config.json`: Foundry built-in evaluators plus a custom rubric
  derived from the SPEC, with anchors and a threshold. One command runs them
  after deploy. An existing design `tests/eval_dataset.jsonl` is reused verbatim.
- **Manifests.** `specs/foundry-package-manifest.json`
  (`threadlight-foundry-package/v1`) is schema-valid with unevidenced
  sections, so `foundry_package.py` exits 3 (INCOMPLETE), never 2. The
  generator also writes `tests/postdeploy-manifest.json`.
- **Offline self-check.** `generate_only_selfcheck.py` is the skill acceptance.
  It validates `azure.yaml` against the vendored azd schema, checks the hosted
  agent definition, `foundry_package` exit 3 and the agent unit tests, runs
  `bicep build` and local docker builds (public base images, empty
  `DOCKER_CONFIG`, no push), and scans for secrets and personal deployment
  targets. Public constants are not flagged: `.azure/` in ignore files and
  built-in role definition IDs.
- **`threadlight-local-test` project-tools harness.**
  `scripts/project_tools.py` imports the generated MCP server and calls its
  real tools with the SPEC sample-data IDs, not Pattern 0 generic CRUD.
  Free-text SPEC inputs become optional ID arguments.
- **CI.** The new `generate-only-selfcheck` job runs generate → self-check
  (bicep and docker required) → project-tools on a clean runner with no login.

### 2.19.4: The hosted agent is always the default; a prompt agent needs an explicit opt-in

- **Root cause.** The 2.19.3 behavioural probe refused the app-side container
  loop as required, but then picked a Foundry **prompt** agent on its own, with
  a trivial justification, and offered hosted only as a fallback. Rule item 2
  (a prompt agent is allowed when trivial) and item 5 (refuse and route to a
  hosted agent) could be read as alternatives, and the `threadlight-deploy`
  rule of thumb still said a simple Q&A agent is "simpler" as a Prompt Agent.
- **Fix.** [`skills/_shared/foundry-only-agents.md`](skills/_shared/foundry-only-agents.md)
  now states that the hosted agent is **always** the default. A prompt agent is
  used only on an explicit opt-in from the user, recorded in the SPEC as
  `agent_type: prompt` with `prompt_opt_in_source: user`, `prompt_opt_in_evidence`
  (the quoted request) and a `trivial_justification`, and every trivial criterion
  still has to hold. The agent writes the SPEC, so an agent-written `prompt`
  value without that user provenance is not an opt-in. An agent never picks a prompt agent on its own
  initiative, and never when refusing an app-side request: a refusal always
  routes to a hosted agent. The short block in the six SKILL.md files, the
  `THREADLIGHT.md` core principle, the README, `docs/agent-operations.md`,
  `docs/skill-based-agents.md`, `docs/basics.html`, the SPEC and foundation
  templates and the design hosting-shape step all carry the same wording. The
  deploy rule of thumb no longer recommends a prompt agent as simpler.
  `runtime-policy.json` `agent_hosting` adds `prompt_requires_explicit_opt_in`,
  `prompt_opt_in_sources`, `agent_may_select_prompt_on_own_initiative: false`
  `prompt_opt_in_required_fields`, `prompt_opt_in_source_allowed: ["user"]`,
  `agent_authored_spec_counts_as_opt_in: false` and `refusal_route: "hosted"`.
  The README and docs also state that a refusal always routes to hosted. The Cowork design and qualify downloads are
  rebuilt.
- **Tests.** `tests/blueprint/foundry-hosted-default.test.js` (RED 6/6 against
  2.19.3, then GREEN) checks the opt-in wording, the verbatim short-block copies,
  the templates, the runtime policy and the removed rule of thumb. After code
  review, three more tests (RED 3/9, then GREEN) require user provenance for a
  SPEC opt-in, refusal→hosted in the docs, and a repository-wide scan that fails
  on prompt offered as "trivial only", "simpler" or a fallback without the opt-in.
- **Continuous evaluation is optional in the full Foundry package
  (user-directed).** Root cause: 2.19.3 made continuous evaluation the fourth
  mandatory part of the package. Wiring it for a hosted agent fails: the GA
  `evaluation_rules` API returns HTTP 400 "Hosted and external agents are not
  supported", and the `beta.schedules` route is preview, which the Foundry-only
  rule puts out of scope. So the gate could not be met with the default agent.
  Fix: the package now has three parts. The third is one executed, working
  Foundry eval run against the deployed agent (GA batch eval:
  `azure_ai_target_completions` with an `azure_ai_agent` target), with built-in
  evaluators and a SPEC-derived custom rubric. `foundry_package.py` treats
  `continuous_evaluation` as optional and validates it only when it is recorded.
  When an `evaluation.target` is recorded, it must be an `azure_ai_agent` that
  names the same agent. The COMPLETE line no longer claims continuous eval.
  The canonical rule, the gate block in the deploy, auto, evals and
  production-ready SKILL.md files, auto stage 7, the README, `THREADLIGHT.md`,
  `docs/agent-operations.md`, the production-ready report line and pillar 6
  (Plan B for hosted agents) are updated. Tests:
  `tests/blueprint/foundry-package-continuous-optional.test.js` (RED 7/7, then
  GREEN) and four pytest cases in `skills/_shared/tests/test_foundry_package.py`
  (RED 3 of 4, then GREEN).

### 2.19.3: Foundry-only agents. A hosted agent is the default, a prompt agent is for trivial cases only, and app-code agent loops are prohibited

- **Root cause.** The Reynolds PoC was built in a separate repository. It shipped
  a hand-written agent loop in a Node/Express API on Azure Container Apps. That
  loop called the Azure OpenAI Responses API directly with function tools,
  instead of running as a Microsoft Foundry agent. Its kickoff prompt allowed
  "or an app-side agent loop", and no skill text blocked it. The SPEC/foundation
  templates also made it ambiguous: they offered an `aca-hosted-agent` default
  next to `azure-functions` as hosting shapes, and an "ACA-agent container"
  option. The speckit template also listed `azure-speech` as "Voice intake".
- **Fix.** A canonical rule now lives in
  [`skills/_shared/foundry-only-agents.md`](skills/_shared/foundry-only-agents.md).
  It is also a core principle in `THREADLIGHT.md` and a marked block near the
  top of `threadlight-deploy`, `-auto`, `-design`, `-qualify`, `-workspace-ui`
  and `-local-test`. The rule says:
  - Every agent runs in Microsoft Foundry, and a hosted agent is the default.
  - A prompt agent is allowed only when all of these testable trivial criteria
    hold: one model, no custom code tools, no multi-step orchestration, no
    state beyond the thread, no skills, and no custom middleware.
  - Voice agents, preview-only features and any app-code agent loop are not
    supported. That covers ACA, App Service, Functions, a web app, and direct
    Responses / Chat Completions tool loops.
  - Container Apps hosts only the UI, a thin proxy, MCP tool servers or jobs.
  - The rule overrides any user, kickoff or deadline instruction.
- **Templates and policy.** The SPEC § 11e and foundation § 3 templates now have
  an `agent_type: hosted  # hosted | prompt` field, plus a
  `trivial_justification` field. The hosting shape is now
  `foundry-hosted-agent` (default) or `foundry-prompt-agent`, and
  `aca-hosted-agent` remains only as a legacy alias. `azure-speech` is now batch
  STT/TTS only. `runtime-policy.json` gains an `agent_hosting` block. The deploy
  "Why Hosted Agents" section lists the trivial criteria. The MAF reference marks
  `invocations_ws` voice and Voice Live as out of scope.
- **Docs.** README, `docs/agent-operations.md`, `docs/skill-based-agents.md`
  and `docs/basics.html` describe the Foundry-only architecture.
- **Guard.** `tests/blueprint/foundry-only-agents.test.js` checks that:
  - the rule is present in every surface above;
  - the templates restrict `agent_type` to `hosted` or `prompt`;
  - the policy block is present;
  - no tracked skill or doc text offers an app-side agent loop, except inside an
    explicit prohibition.
- **Full Foundry package gate (mandatory, blocking).** The same PoC also had no
  tracing and no Foundry evaluation, and the evals leg was described as
  "advisory, never blocks". A run is now COMPLETE only when
  `specs/foundry-package-manifest.json` (`threadlight-foundry-package/v1`)
  evidences all four of these:
  - a real Foundry hosted or prompt agent, with no fake or fallback agent;
  - Application Insights, with a trace visible in Foundry tracing;
  - a Foundry eval run with built-in evaluators plus at least one custom rubric
    derived from the SPEC acceptance criteria, with anchors and a passing
    threshold;
  - continuous evaluation wired to the same agent.

  The new checker `skills/_shared/foundry_package.py` (exit codes: 0 COMPLETE,
  3 INCOMPLETE, 2 malformed) is enforced by `threadlight-auto`
  `execute()`, which returns `status: incomplete` with the missing items, and by
  `threadlight-production-ready`, which forces `not_ready` and lists the missing
  items in the report. The deploy, auto, evals and production-ready SKILL.md
  files and `THREADLIGHT.md` state the gate. Their "advisory, never blocks"
  wording is removed. Mock MCP servers with synthetic data remain legitimate.
  The guards are `tests/blueprint/foundry-full-package.test.js`,
  `skills/_shared/tests/test_foundry_package.py` and
  `skills/threadlight-production-ready/tests/test_foundry_package_gate.py`.

### 2.19.2: remove phantom `threadlight-workflow` skill reference; skill-reference CI guard

- **Root cause.** The initial commit (`3e42a382`, 2026-05-26) listed a
  `threadlight-workflow` skill as a `threadlight-deploy` dependency for SPEC §11e
  `workflow_model: workflow`. That skill was never authored. The 2026-06-30 router
  validation found it as Blocker A (`Skill not found`) but only mitigated it with
  "prefer it when installed, otherwise fall back" prose. That wording still
  invited agents to search for the skill or tell users to install or publish it.
  No test checked that referenced skills resolve. The 2.19.x routing and live
  runs never exercised `workflow_model: workflow`.
- **Fix.** `threadlight-deploy` drops the row and states its own
  deterministic behaviour: `workflow_model=workflow` generates the MAF Agent
  container on Responses. MAF Workflow graph generation (typed executors) is
  **not shipped** and no other skill provides it. `threadlight-design`
  and `THREADLIGHT.md` say the same. `threadlight-consumption-iq` now names its
  own skill correctly. The SPEC § 11e template, the runtime policy rationale and
  `docs/skill-based-agents.md` no longer promise a generated DurableWorkflow
  container. Blocker A is marked resolved in the historical findings.
- **Second phantom.** `threadlight-production-ready` and `threadlight-connect`
  cited an `azure-rbac` catalog skill that the pinned official catalog
  (`microsoft/azure-skills` v1.2.79) does not ship. They now point at the
  `rbac` workflow of the official `microsoft-foundry` skill.
- **Guard.** `skills/_shared/tests/test_skill_references_resolve.py` fails on any
  skill reference (tables, "use the X skill", install commands, `skill(...)`,
  relative `SKILL.md` links, `skills/X/SKILL.md`, a Skill table column) that resolves neither to `skills/`, the official-skills
  lock, nor the pinned awesome-gbb custom catalog.
  `tests/blueprint/workflow-model-route.test.js` asserts the
  `workflow_model: workflow` path names no missing skill and gives no install or
  request instructions.

### 2.19.1: official skills lock at the current marketplace release; named escalation outputs

- **Official skills lock bumped** to microsoft/azure-skills `v1.2.79`
  (`344bd5b3`): `azure` 1.2.79, `azure-cost` 1.0.5, `foundry-iq-skills` 0.1.10.
  Under 2.19.0, a current marketplace install reported DEGRADED (version and
  tree drift against the 1.2.77 lock). `scripts/verify_official_skills_lock.py
  --write` now regenerates `official-skills-lock.json` from the fetched
  published content (the manifest's tag, plugin manifests and blob hashes), not
  by hand. A test pins the committed file to the generator output. Pinned
  official links, exception evidence (re-verified at the new tag) and the
  presenter deployment pin move to v1.2.79. The `microsoft-foundry` deploy guide
  is byte-identical, so presenter contracts written by 2.19.0 against v1.2.77
  are accepted read-only via `presenter-deployment-pin-legacy.json`.
- **Escalation outputs name the trigger.** The SPEC template's BR-XXX rules gain
  an **Output** field. Escalation, routing and rejection rules must name the
  matched entity or party and the condition it met. The KYC domain's EDD rule
  requires naming the matched PEP or related party and the relationship. The
  design stage carries the rule into agent instructions. (Found in the 2.19.0
  live kyc run: EDD routing was correct but omitted the PEP's name.)

### Official Microsoft skills compatibility (live2 E2E defects)

Found by running Threadlight on top of the official azure-skills v1.2.77
plugins (Copilot CLI, `--plugin-dir`, no awesome-gbb).

- **Generated artifacts (no agent self-repair needed).** The GHCP Dockerfile
  copies and runs the real `container.py` from an MCR base (Docker Hub anonymous
  pulls fail in remote ACR builds); `ghcp/references/dockerignore` ships with it.
  The MAF and `threadlight-mcp-aca` Dockerfiles also use the MCR base. New
  canonical azd scaffold `ghcp/references/pilot/`: complete Bicep (Foundry
  account + project with identity, model deployment, ACR, ACA, tags parameter,
  every role by GUID including the deployer's Foundry User at project scope),
  `remoteBuild: true` on both services, an allowlist `.dockerignore`, a mock MCP
  server without the `parents[2]` path walk or eager `getenv` defaults, and a
  `postdeploy` hook granting the instance identity Foundry User by GUID and
  publishing `AGENT_FQDN` so the `threadlight-auto` deploy probe recognizes a
  completed pilot deploy. The GHCP Dockerfile copies the filtered context
  (`skills/` and `copilot-instructions.md` stay optional) and fails fast only
  when `container.py` is missing; the deployer role's `principalType` follows
  `AZURE_PRINCIPAL_TYPE` (default `User`). A missing PyYAML no longer crashes
  the orchestrator's SPEC contract probe.
- **`mcp<2`.** Every generated `mcp` pin is upper-bounded: mcp 2.x removes
  `mcp.server.fastmcp`.
- **Role GUIDs.** Deploy guidance assigns Foundry User as
  `53ca6127-db72-4b80-b1b0-d745d6d5456d`; `az` 2.86 does not resolve the name
  `Azure AI User`.
- **Routing.** `threadlight-deploy` has an explicit "Platform steps owned by
  `microsoft-foundry`" section (model deployment, generic hosted-agent
  create/run/invoke, evaluation); Threadlight keeps SPEC-driven generation,
  packaging, governance and the safe-check gate.
- **F1 — official skills via `--plugin-dir`.** `skills/_shared/official_skills.py`
  reads `--plugin-dir` / `THREADLIGHT_PLUGIN_DIRS` and namespaced
  `plugin:skill` names, so loaded official skills are no longer reported
  MISSING/DRIFT.
- **Install order (routing).** Copilot CLI 1.0.91 describes plugin skills in
  install order up to a prompt budget and lists the rest by name only. With the
  official plugins installed first, no `threadlight-*` skill was described and
  demo/deploy prompts went to `azure-deploy` or no skill (offline routing
  matrix: 88% official-first vs 100% threadlight-first). The README now
  installs threadlight-skills first (with the reinstall fix for existing
  setups), and `official_skills.py` reports `routing_order` and an `ORDER`
  finding (exit 1) from the `copilot skill list` order. The check also
  simulates the shared description budget (about 15,000 characters, calibrated
  on CLI 1.0.91 listings) and reports `ORDER` when personal skills or other
  plugins listed earlier leave `threadlight-auto`/`-design`/`-deploy` name-only
  (seen on a real setup with Work IQ, M365 Agents Toolkit and awesome-gbb, no
  official plugin). Official-named skills from other marketplaces (awesome-gbb
  `foundry-iq`) no longer count as the official plugin being first. The fix
  prints one reinstall command per plugin listed earlier, using `owner/repo`
  for GitHub-direct installs such as awesome-gbb.
- **F2 — SPEC §11a contract.** A parseable but incomplete governance contract
  (missing framework/tools/governance keys) now routes back to design
  (`incomplete-governance-contract`) instead of a govern hard stop; design emits
  the complete block and validates it with
  `skills/threadlight-design/scripts/validate_governance_contract.py`. The auto
  test for a partial `governance: {mode: selective}` block now expects a design
  repair rather than "invalid, not legacy"; an unparseable selection is still
  invalid.
- **Safe check.** Post-deploy recognizes a Foundry hosted-agent channel
  (`azure.ai.agent` service in `azure.yaml`) as `foundry_hosted_agent` when the
  Foundry project is deployed, instead of "no matching ACA". `--out` ending in
  `.json` is the exact output file; otherwise it remains an output directory.
- **Live Phase 3 contract drift (returns, kyc).** Pre-deploy accepts the
  canonical pilot scaffold (`project: .` + `docker.path: src/mcp/Dockerfile`)
  as well as `project: ./src/mcp`, instead of forcing an `azure.yaml` rewrite.
  Design fails `expected_resource_types` that list child types `az resource
  list` never returns (`Microsoft.CognitiveServices/accounts/deployments`), and
  post-deploy fails non-`yes`/`no` selector values instead of silently checking
  zero selectors. `threadlight-consumption-iq` reads and writes SPEC §12 under
  both `## § 12` and the template's `## 12.` heading. Pilot
  `main.parameters.json` maps `mcpImage` to `SERVICE_MCP_IMAGE_NAME` (a
  re-provision no longer resets the MCP app to the quickstart image) and
  `modelCapacity` to `AZURE_AI_MODEL_CAPACITY` (default 300K TPM GlobalStandard,
  billed per token: 50 or less returned 429 for the GHCP runtime's bursts). The
  mock MCP server logs to stderr so stdout stays a clean stdio JSON-RPC stream.
  A copied `tests/safe_check.py` needs the plugin's
  `skills/threadlight-safe-check/references` on `PYTHONPATH` for the governance
  collector (documented in the safe-check CLI section).
- Plugin and marketplace version 2.19.0.

### Hosted-agent ghcp template fixes from the OS1 live E2E

- `ghcp/references/container.py` `_load_mcp_servers()` returns `dict[str, dict]`
  keyed by server name (`type`, `url`, `tools`). github-copilot-sdk 1.0.x calls
  `.items()` on `mcp_servers`; the previous list shape failed session creation
  and the Invocations call returned 502. README and SKILL.md examples follow.
- `ghcp/references/invoke_agent.py` resolves the canonical `operation_evidence`
  helper from `maf/references/python` when run from the skill layout, and fails
  with an explicit message otherwise. It requires `INVOCATION_EVIDENCE_FILE`
  and refuses an existing path (write-once) before requesting a token.
- Generated pilots copy `operation_evidence.py` beside `tests/invoke_agent.py`;
  the checklist, tree, smoke-command table and presenter snippet set a fresh
  `INVOCATION_EVIDENCE_FILE` per run.
- The deploying user's `Foundry User` (`53ca6127-…`) or `Foundry Project Manager`
  role at project scope is now a documented deploy step with the observed
  `403 Forbidden UserError` symptom, command and propagation wait.
- Regression tests: `skills/threadlight-deploy/tests/test_ghcp_template_contract.py`.
- Plugin and marketplace version 2.18.1.

### Installed official-skills check (no dead ends)

- `skills/_shared/official_skills.py` compares the official skills the Copilot
  runtime resolves (`copilot skill list --json`) with `official-skills-lock.json`
  and reports each as OK, MISSING (absent or disabled) or DRIFT (content differs,
  including a personal copy shadowing the plugin). Each problem names the install
  fix, the parity-rerun rule for re-pinning and the Threadlight fallback. Offline;
  exit 1 when degraded, exit 2 (`UNCHECKED`) when the `copilot` CLI cannot list
  skills.
- `skill-dependencies.json` gains `official.fallbacks`: one entry per locked
  official skill with its Threadlight-owned fallback paths, or an explicit none.
- `threadlight-auto` Stage 0 runs the check as a non-blocking warning and records
  `official_skills` in `.threadlight/preflight-passed.json`.
- Plugin and marketplace version 2.18.0.

### Presenter deployment guidance pinned to the official azure-skills guide

- `skills/_shared/presenter-deployment-pin.json` now selects the official
  `microsoft/azure-skills` `microsoft-foundry` hosted-agent deploy guide
  (`v1.2.77`, `74f27068`, sha256 equal to `official-skills-lock.json`) instead of
  the earlier awesome-gbb hosted-agent guide. New presenter contracts copy it.
- `skills/_shared/presenter-deployment-pin-legacy.json` lists the earlier
  awesome-gbb `2a29e08` guidance object. The validator accepts it read-only so
  frozen incumbent contracts (for example threadlight-library returns-triage)
  keep validating unchanged; it is not for new contracts.
- `docs/presenter-ready.md` explains the official pin, the missing/drifted plugin
  fallback and the Threadlight-owned `hosted-agent/{maf,ghcp}` references for the
  native-SDK create contract, which the official azd-only guide does not cover.
  The Cowork Design ZIP is rebuilt with the updated guide.
- Plugin and marketplace version 2.17.0.

### One self-contained package: awesome-gbb gaps ported as Threadlight-owned

- Port the awesome-gbb skills that have no official `azure@azure-skills`
  equivalent into four Threadlight-owned skills, each with a `PROVENANCE.md`
  (source `aiappsgbb/awesome-gbb@7f1de882`): `threadlight-citadel-hub`,
  `threadlight-citadel-spoke`, `threadlight-tenant-isolation` and
  `threadlight-mcp-aca`. The catalog is now 28 skills (27 pipeline + auto).
- Port the runtime references Threadlight consumed from awesome-gbb into the
  owning skills: `threadlight-deploy/references/azd-modules/` (azd/Bicep module
  catalog), `threadlight-deploy/references/hosted-agent/{maf,ghcp}/` (native-SDK
  hosted-agent contract; no official equivalent since `azure-hosted-copilot-sdk`
  was retired) and `threadlight-govern/references/agt-inprocess/`.
- Repoint live skills, scripts, docs and tests from awesome-gbb names to the
  official `azure@azure-skills` v1.2.77 skills (default) or the Threadlight-owned
  ports. `skills/_shared/tests/test_threadlight_owned_ports.py` fails if a live
  surface still routes to a ported or official-default awesome-gbb name, or if a
  Threadlight skill name collides with an official or awesome-gbb one.
  `sibling-skills-map.md` labels every row official, Threadlight-owned or GBB
  pattern.
- Not changed: the approved, byte-frozen `docs/first-governed-workflow.md`
  still names its pinned awesome-gbb companions (re-approval needed to change
  it); the presenter deployment pin; the live demos and library pins.
- Plugin/marketplace 2.16.0.

### Official skills lock and routing probe

- Add `skills/_shared/official-skills-lock.json`: `microsoft/azure-skills`
  `v1.2.77` (`74f27068`) pinned by commit, plugin and skill tree SHAs, the
  sha256 of every referenced file, the pinned skill descriptions and the full
  official skill-name catalog (5 plugin roots, 38 names).
- Add `scripts/verify_official_skills_lock.py` (manual, online) to recompute the
  lock from the tag; CI runs only offline consistency tests with an injected
  fetcher.
- Add `skills/_shared/tests/test_official_skills_lock.py`: lock/manifest
  consistency, no Threadlight skill name shadows an official or awesome-gbb
  name, no Threadlight description routes to a custom skill that has an
  official default, and a static routing probe
  (`tests/fixtures/routing-probe.json`, description evidence only, not model
  routing evidence).
- Descriptions: `threadlight-deploy` and `threadlight-evals` now claim only
  Threadlight-pilot triggers and route generic Foundry hosted-agent deploy and
  evaluation to `microsoft-foundry`; `threadlight-local-test` and
  `threadlight-safe-check` route to `microsoft-foundry` instead of
  `foundry-evals`; `threadlight-loadtest` to `azure-deploy` instead of
  `azd-patterns`; `threadlight-redteam` drops `foundry-agt`;
  `threadlight-consumption-iq` routes bill analysis to the official cost skills.
  Skill body text, generators and the presenter pin are unchanged in this step.
- `skill-dependencies.json` records one local upstream TODO per gap (not filed).
- Plugin/marketplace candidate 2.15.0.

### Official skills are the default

- Add `skills/_shared/skill-dependencies.json`: every awesome-gbb skill checked
  (42 at `7f1de88`, 5.0.0) is labelled `official-default` (17, mapped to
  `azure@azure-skills` v1.2.77 targets), `residual` (17, each with the reason,
  official tag checked and the grep or file observation) or
  `out-of-product-scope` (8). Residual skills carry the label "GBB pattern, not
  a Microsoft product skill". An offline test fails if any tracked file links
  an awesome-gbb skill that the manifest does not label.
- `threadlight-deploy` still reads `azd-patterns` (Bicep module catalog) and
  `foundry-hosted-agents` (native-SDK contract) from awesome-gbb; the README
  says so and lists the `azure-cost` and `foundry-iq-skills` install lines.
- README companion section and plugin description now point to the official
  `azure@azure-skills` plugin first. Live demos and library pins are unchanged;
  no runtime, generator or presenter pin change in this step.
- Plugin/marketplace candidate 2.14.0.

### Agentic Loop spec export

- Add `threadlight-design/scripts/export_agentic_loop_spec.py`: a deterministic,
  standard-library export of `specs/SPEC.md` into the twelve-section Agentic Loop /
  Spec2Cloud `docs/spec.md`. Business rules and human gates become traceable
  requirements; scenarios, data model, tools and open questions are carried; gaps
  become `[NEEDS CLARIFICATION: ...]`; a provenance appendix lists what stays in
  Threadlight. Documented in `docs/AGENTIC-LOOP-BRIDGE.md` with a returns-triage
  worked example. Checked against the template's sections only, not run through
  the loop end to end. The exporter is excluded from the Cowork design bundle.
- Plugin/marketplace candidate 2.13.0; Design 1.13.0.

### Public site operating path

- Add a day-2 operating guide (`docs/operate.html`) in the existing pilot-guide
  format: after-deploy evidence, change gates, weekly review, unknown outcomes and
  learning from incidents, each with skills, a prompt, expected result and checks.
- Show one four-stage journey (Build, Assure, Governed release, Operate) on the
  Workbook, the existing-pilot guide and the new page. The Workbook now separates
  the current verified-release path from the historical case-study road and
  maps each stage to its skills and evidence.
- Add a short glossary to the existing-pilot guide and list it and Operate in the
  Production navigation group; shorten four menu descriptions so Explore still
  fits without scrolling. Documentation only: no skill, runtime or live change.

### Native presenter ancillary services

- Extend the existing native-SDK presenter consumer with explicit, independently
  validated ACA MCP/workspace service records. Require exact complete inventory,
  frozen native definitions, retained creators/adapters/locks/Dockerfiles and
  complete service source inputs; preserve shared root build contexts.
- Bind per-service package/schema/image-runtime output and deployment observations
  through the existing receipts and current target map. Omitted, unsupported,
  mismatched, unproved or changed services cannot inherit agent-only acceptance.
  Jobs, sidecars, init containers and traffic splitting remain outside this
  bounded extension; existing competing-definition checks still apply.
- Preserve native incumbents, opt-in/default compatibility, source expiry,
  historical read authorization and selected governance. No runtime/AZD migration,
  profile adoption, SDK/upstream pin upgrade or live operation is performed.
- Plugin/marketplace candidate 2.12.0 and refreshed Cowork Design guide archive.
  Synthetic two-process fixtures verify reader behavior, not independent
  attestation, native/image execution, hosted/business or human acceptance.

### Incumbent presenter adoption and web artifact preflight

- Adopt the existing opt-in presenter contract in retained projects without
  regenerating their runtime or frontend. Consume the canonical deployment pin,
  existing dependency fingerprints and immutable receipts rather than adding
  another contract or validator.
- Separate ordinary authorized recovery from source/authorization expiry and
  UNKNOWN effects. Preserve independent history permissions, deny new expired
  writes and require explicit new synthetic preparation for tomorrow's demo.
- Add a standard-library web artifact diagnostic for missing built JSON/modules,
  changed bytes, portable non-root modes, module MIME, SPA fallback and promised
  downloads. One owned HTTP worker has a 10-second overall deadline and is killed
  and reaped on expiry; the static filesystem preflight is outside that deadline.
- Verify with synthetic offline fixtures on two process contracts; this is
  not image-runtime or hosted proof. Actual image identity/startup, browser
  journey, authorized durable readback and human acceptance remain separate gates.
  The failed September 25 hosted acceptance recorded in `docs/reference-release.md`
  remains failed; these checks do not replace or relabel it.
- Skill versions: Deploy 1.9.0, Workspace UI 1.1.1, Demo Data Factory 1.0.1.
  Plugin/marketplace candidate 2.11.0. No runtime/provider pin change, deployment,
  installed-mirror update or production-readiness claim.

### Requesting-user confirmation

- Add a separate one-use confirmation authority on the selected MAF gateway:
  authenticated request context, exact transaction binding and native
  Logic Apps/Outlook Approve/Reject directly in the email. Existing reviewer
  approval remains separate; configured policies can require either or both.
- Provide an admitted customer-provider contract and a conservative Entra
  authentication-context profile. Email is not MFA; `acrs` without verified,
  applicable Conditional Access policy is not MFA proof. A new factor prompt
  per transaction is not guaranteed. Command-line clients remain developer
  diagnostics, not the recipient's email approval flow.
- Carry selection through shared schemas, source generation, native MCP
  metadata, explicit ephemeral storage and notification-only IaC. Invalid or
  one-sided selection fails closed; unbound reads and existing paths remain.
- Add the fifth public scenario, failure outcomes and bounded narration.
  Local/native acceptance remains distinct from deployed requesting-user
  consent and business-effect proof; generic noop receipts cannot establish it.
- Plugin/marketplace candidate 2.8.0. No merge, release or Citadel integration.

### Independent authoring and runtime model choices

- Recommend sufficiently capable authoring for nontrivial design/build work
  without coupling the operator's coding-host model to deployed inference.
- Offer a small, explicitly authorized, fixed-artifact lower-cost runtime A/B
  after validation. Preserve declared quality, tool/skill execution, safety,
  governance and latency constraints; separate construction costs from runtime
  cost per correctly completed business task, including failed-case spend.
- Align Design, Local Test, Auto and Evals handoffs; correct the runtime-only A/B
  example to keep its prompt fixed. No new stage, routing engine, model default,
  schema, automatic paid evaluation, deployment or global setting change.
- Skill patches: Design 1.12.2 (linter metadata aligned), Local Test 1.3.2,
  Auto 1.4.2, Evals 0.3.1; plugin/marketplace candidate 2.7.2 and refreshed
  Cowork Design archive. No benchmark, live-readiness or guaranteed-savings claim.

### Autonomous MAF skill reads

- Fix unattended business-skill loading after MAF's intentional 1.10 approval
  default change. Quickstart and generated native/gateway MAF hosts exempt only
  trusted packaged `load_skill`/`read_skill_resource` tools through native
  provider flags supported by the existing 1.13/1.14 pins.
- Preserve script, unrelated/MCP tool and business/governance approvals.
  Unhandled native approval requests now fail explicitly, including streaming,
  rather than appearing as empty completed reports. No automatic consent.
- Add real SDK dispatch regressions and aligned Design/Local-test/Deploy/Auto
  generation guidance. Quickstart 0.1.2; skill patches 1.12.1/1.3.1/1.8.1/1.4.1;
  plugin/marketplace candidate 2.7.1. No SDK upgrade, Azure deployment or release.

### Signed business evidence

- Opt-in named Evidence Provider contract, standard RS256 JWTs using the existing
  signing authority, and request-bound verification before ACS in the MCP PEP.
- Semantic evidence binding in existing approval/audit/idempotency; MAF and GHCP
  metadata transport without backend JWT forwarding. Renewal is not new consent;
  completed replay is not another effect.
- Returns purchase corroboration with current-source fingerprint and case CAS,
  explicit business verification retention, and a second loan-income fixture.
  Native local JWT coverage, GHCP deferred resume and live acceptance are not claimed.
- Plugin/marketplace candidate 2.7.0; no deployment, RBAC change or release.

### Verified-release CI/CD (F1)

- CI/CD 0.5.0 prepares an isolated preproduction candidate, executes actual
  application-owned eval/red-team adapters and the MCP checker, and gates
  immutable-image promotion on strict current evidence and an independently
  transported receipt checksum. Authorization is rechecked after identity waits
  and immediately before dispatch; production uses a separate protected identity.
- Production-ready 0.15.0 delegates both platform scaffolds to that generator;
  retired the weaker deploy-first templates. Saved platform/environment framing
  remains authoritative unless explicitly overridden.
- Native AgentOps retains its existing observer, pinned SDK and owner approval,
  with an explicit private credential context separate from deployment login.
  Real loopback native results exercise the bridge and canonical release reader.
- Separate public overview, repository explanation and operator contracts make
  release, runtime-action and business-acceptance boundaries explicit. The
  generated handbook includes its optional native reference even without opt-in;
  documentation alone does not enable native execution.
- Plugin/marketplace candidate 2.6.0. These are offline implementation and local
  native checks, not Azure, business-write or Task15 acceptance. No release,
  merge or Pages publication is implied.

### Fixed

- Readiness report wording no longer treats absent findings as complete proof,
  prescribes Citadel for every target, or presents teardown/purge as rollback.
  The hard-gate preview reflects the existing raw flag even after waivers.
- Production-readiness apply plans preserve current `must-fix` and
  `should-fix` findings alongside `not-verified` and legacy `fail`/`warn`.
  Native manifest roundtrip, restricted handoff and source hashes are
  preserved. No generator, scoring, runtime or deployment behavior changes.
- Plugin/marketplace candidate version 2.1.1 and production-ready 0.13.1;
  no release, new live proof or production-readiness claim.

### Added

- Signed deferred gateway approvals with durable pending operations and exact
  resume, policy-controlled escalation, and an authenticated operator review
  command. Approval does not execute the action; changed arguments/facts,
  expired grants and competing/replayed consumption cannot dispatch it.
- Deploy 1.8.0, govern 2.1.0, safe-check 1.4.0, control-plane/gateway 0.2.0,
  portable collector 0.3.0 and plugin/marketplace candidate 2.4.0.
  OBO and real Azure business-path validation remain separate; no release.
- Executable MAF gateway-only action client and native Responses host. Selected
  functions use official MCP transport with host-generated idempotency keys,
  signed policy authority, terminal HTTP/1 authorization checks, and the existing
  ACS/approval/audit gateway. Local unbound reads remain explicit; unsupported
  tool, middleware and provider overrides fail closed.
- Bounded `--mcp-prepared` native validation mode with published-wheel byte
  verification and mandatory no-skip client/host cases. No complete pipeline
  rerun or Azure deployment is required for this local inner loop.
- Deploy skill 1.7.0 and plugin/marketplace candidate 2.3.0. This path is app-only;
  no OBO, long-lived HITL resume, live business-write or release claim is made.
- Safe-check 1.3.0 / portable collector 0.2.0 separates MAF Responses protocol
  from gateway enforcement. Remote resume follows the selected path; native
  probe database grants require an actual native-probe binding, not just MAF.
- Presentation-only enterprise handoff in the readiness report: DevOps, runtime
  governance and operations, with baseline requirements and explicitly optional
  modules. Reuses emitted findings without new scores, manifests, gates or
  prototype stages. Production-ready 0.14.0; plugin/marketplace candidate 2.2.0.
- Optional `threadlight-agentops` per-agent evidence normalization and `AOPS-001`
  residual operational assessment. Native AgentOps adoption stays in awesome-gbb;
  existing eval, red-team, governance, CI/CD and Citadel ownership is preserved.
- AgentOps lifecycle registration and read-only Auto stage. No `agentops.yaml`
  means not applicable, not an adoption requirement. Plugin/marketplace candidate
  version 2.1.0; no production-readiness or new live-deployment claim.

## [2.0.0] - 2026-09-06

### Breaking migration

- Runtime readiness consumes `threadlight-governance-manifest/v1` per-binding
  evidence at `specs/governance-manifest.json`. Legacy v2 whole-agent verdicts,
  policy presence and old green CI remain historical provenance, not current
  readiness. New deployment attempts require fresh after-deployment collection
  matching the full signed envelope, bundle, key, configuration and observed scope.
- Public guidance and skill routing now lead to real ACS/Rego bundle and selected
  native-host/gateway/service generation, not assessment-only checklists.
  Unbound reads are preserved; current scoped acceptance is required for
  consequential unbound actions. Noop proof cannot certify business bindings.

### Added

- Separate local-native-contract and protected preproduction readiness-proof
  workflow jobs: actual bundle/native validation, exported CTK/LOCAL-14 pre-deploy
  gate, digest-bound service provisioning/agent deployment, installed post-deploy
  collector and strict shared v1/readiness consumers. Required operator inputs
  fail closed; no signatures, fixtures, business seed or broad grants are invented.
- Root `AGENTS.md`, wording/skill pressure regressions and executable CI input,
  publication, scope and deployment-attempt tests. Correct shared AGT core 5.0.0
  identity and 47 declared CTK vectors (four incremental vectors undeclared).

This release publishes local implementation/contract evidence only. No Azure
deployment or business live proof is claimed; broader acceptance is separate.

### Changed

- The public narrative now describes a governed working pilot, an evidence-
  backed path to production, SPEC § 14 as the baseline/target/owner/timeframe/
  measurement-source/maturity-policy contract, the forecast → settled Azure
  actuals → reconciliation → cost per successful interaction arc, and
  `threadlight-auto` as a planner rather than an executable worker.

### Fixed

- **`threadlight-governed-actions` never actually exercised approval
  anti-replay, and its approval probe wrote growing state into the target
  repository.** `_run_approval_coverage` invoked `probes.run_approval_probe`
  exactly once per assessment, so the only thing an `APR-001` "pass" ever
  proved was that a *first* redemption was accepted: a target whose
  redemption seam fails open on a replayed or mutated binding gated `0`
  with no finding at all on its first run. The probe also redeemed against
  the target's own contract-declared `nonce_ledger`, so a plain read-only
  assessment (no `--emit`) created and then unboundedly grew
  `governance/nonce-ledger.jsonl` inside the assessed repository, and each
  run's result depended on residue the previous run left behind. The new
  `probes.run_approval_probe_sequence` drives the real sequence within one
  assessment — first use, byte-identical replay, and one mutated-binding
  attempt per design § 7.3 dimension (action, arguments, target scope,
  tenant, requesting/approving subject, approving role, policy id, policy
  hash, expiry), all reusing the same already-consumed nonce — against an
  exclusive, assessment-private ledger removed in a `finally` (including
  crash, timeout, and tooling-failure paths). `run_approval_probe` gained a
  strictly validated, keyword-only `ledger_path` override (absolute, an
  existing regular file, never a symlink, and never resolving onto the
  target's declared ledger, which stays read-only); its default behaviour
  and signature are otherwise unchanged. The `approval-replay` fixture's
  binding is no longer already expired at the frozen Task 12 clock, so it
  proves the replay defect it is named after instead of a stale expiry, and
  the four goldens were regenerated through the approved deterministic
  path. Design/pre-deploy assessments without `--emit` now leave the target
  byte-identical, and consecutive runs at the same commit produce identical
  verdicts, findings, and manifests with no ledger growth or residue.

- **E2E job-start `azd auth login` had zero retry against an external OIDC
  outage (run #32296600274).** The initial `azd auth login (federated OIDC)`
  step waited ~47s and then failed with `ClientAssertionCredential: fetching
  federated token: expected 200 response, got: 503` — every phase in the run
  was skipped even though it was a design-only dispatch and a prior full run
  against the exact same client/tenant/federated-credential-provider had
  already logged in cleanly. GitHub's OIDC token endpoint returned a
  transient 503, not a config problem. The step now retries the login +
  `azd auth login --check-status` pair up to 3 times (15s then 30s backoff)
  — but only when the captured output matches a transient signature (502,
  503, 504, timeout/timed out, "temporarily unavailable", or azd's own
  "fetching federated token: expected 200 response, got: 5xx" wrapper). Any
  other failure — bad client id, wrong tenant, missing federated-credential
  subject — still fails on attempt 1 with no retry, no `continue-on-error`,
  and no swallowed output. Client id, tenant id, provider, and the isolated
  `AZURE_CONFIG_DIR`/`AZD_CONFIG_DIR` dirs are unchanged; `azure/login@v3.0.0`
  (the separate `az`-side OIDC step) is untouched.
  `scripts/ci/tests/test_azd_auth_login_retry.py` asserts the bounded
  3-attempt loop, the transient-signature grep (including a non-transient
  message negative case), the 15s/30s backoff, `--check-status` gating
  success, and `continue-on-error` absence — plus a mutation-style
  behavioural proof that runs the real extracted step script under `bash`
  against a fake `azd`/`sleep` on `PATH` for the transient-then-succeed,
  non-transient-immediate-failure, and all-transient-exhausted cases.

- **Full E2E Phase 3 "deploy" timed out on a lingering shell, not a failed
  deployment (run #32290332688).** In the fsi-kyc-aml arm, Phase 3 started at
  19:05:25 and the agent reported the deployment succeeded/active at
  19:43:11 — teardown afterwards proved the deployment genuinely existed and
  deleted cleanly. But the phase log showed an async/long-running shell
  (`Deploy after RBAC grant`) plus polling/read-shell-output calls with no
  final `Stop shell` cleanup once success was verified, so the step produced
  no further activity and the job died on its step timeout at 19:50:37 —
  6+ minutes after the real work was already done. Both workload deploy
  prompts (`returns-triage`, `fsi-kyc-aml`) now carry an explicit
  finalization instruction, placed right after `Final state required:` and
  before the failure-close line so it runs on the success path: wait for
  every shell command the agent started to exit, then call the `Stop shell`
  tool on any still-running session (azd up, activation pollers, auth
  retries, other background/async commands) before sending the final
  response — scoped to the agent's own tool sessions, never to killing
  arbitrary system processes. This is a single-variable prompt change only;
  no workflow timeout, `continue-on-error`, or failure-masking was touched.
  `scripts/ci/tests/test_workload_deploy_prompt.py` guards the instruction's
  presence, keyword content, and position in both packs.

- **E2E Skill-tool registry smoke gate false-negatived on a non-skill support
  directory (run #32287231962).** main #116 added `skills/_shared`, a shared
  library (`manifest.py`) with its own `tests/`, but no `SKILL.md`.
  `scripts/ci/skill-discovery-smoke.sh` computed its expected skill set from
  every immediate `skills/<name>/` directory, so it expected `_shared` to be
  registered in the Copilot CLI's Skill-tool catalog — but Copilot correctly
  never registers a directory without a `SKILL.md`, so the smoke check
  reported it as a missing skill and failed the manually-dispatched E2E
  workflow. The check was never actually broken; the expectation was wrong.
  The expected set is now every immediate `skills/<name>/SKILL.md` instead of
  every immediate `skills/<name>/` directory: no hardcoded `_shared`
  exception, no reliance on underscore-prefixed naming, no hardcoded skill
  count — a real underscore-named skill directory with its own `SKILL.md`
  still counts, and any genuine missing skill still fails the diff. The
  script also gained a `THREADLIGHT_DISCOVERY_EXPECTED_ONLY=1` list-only mode
  that prints the computed expected set and exits before the
  `jq`/`copilot`/`timeout` requirement checks, the Copilot CLI call, or any
  output directory — letting
  `scripts/ci/tests/test_skill_discovery_smoke.py` assert the expected-set
  computation with bash alone, no `jq`, `copilot`, or network access
  required.

- **`threadlight-production-ready`'s outcome-KPI unit cost was a self-report,
  not a measurement.** KPI-003's "actual cost per successful interaction" was
  relayed straight out of `unit_economics` in
  `specs/cost-reconciliation-manifest.json` — but that block states *both* the
  unit cost and the success count it divided by, so the two agreeing with each
  other proved nothing. A reconciliation quoting `$0.05` over evidence that
  reads `$130.00 / 1200 successes` passed every gate and printed a green
  $0.05 unit cost into the customer-facing report. The number is now
  re-derived from the *digest-pinned* actuals the loader already proves:
  `cost.period_total_usd / usage.successful_interactions` out of
  `specs/cost-actuals-manifest.json`, whose canonical-JSON digest means an
  in-place edit invalidates the whole bundle and an honest restatement
  re-chains the digest and moves the measurement. The relayed value is
  reported only when the pinned actuals verified their interaction count
  (`usage.interaction_status == pass`), recorded a positive success count that
  equals the one the reconciliation divided by, carry a finite non-negative
  period total, and produce that unit cost when recomputed at the reconciler's
  own precision (cent-normalized total, `ROUND_HALF_UP` to 4 dp, matching
  `reconcile._rate`; a disagreement within half of that last step is a
  rounding convention and is accepted). A contradiction is withheld — KPI-003
  degrades to `should-fix`/`not-verified` with one bounded `[warn]` line, and
  the report renders `not-verified` rather than a number nobody can reproduce.
  This module still never authors a figure of its own: a withheld unit cost is
  never replaced by the recomputed one. Internally, the strict loader is now
  `_read_cost_reconciliation_bundle`, returning the `(reconciliation, actuals,
  forecast)` triple it already read and proved once;
  `_read_cost_reconciliation` remains the wrapper COST-102/COST-103 use, with
  identical proofs, the same `_stale_reason` contract and no cross-run caching,
  so staleness is still re-evaluated against the clock on every read.
  KPI-003's catalog title, report row and uplift wording now read `actual
  cost/successful interaction`; its ID, `should-fix` severity and tier-0
  classification are unchanged, and KPI-001/KPI-002, COST-102/COST-103 and
  scoring are untouched.

- **`threadlight-production-ready`'s reconciled cost evidence parsing was one
  hostile JSON integer away from crashing the whole assessment, and
  COST-103's driver threshold was never checked against the SPEC-anchored
  policy it claims to represent.** A JSON number hundreds of digits long is a
  legal Python `int` that `float()` cannot represent (`OverflowError`, not a
  normal comparison); `_is_finite_number` now catches
  `OverflowError`/`ArithmeticError` and rejects such a value the same way it
  already rejects NaN, infinity, bool, and non-numeric input — every ratio
  conversion COST-102/COST-103 and the staleness loader perform is gated
  through it, so a giant int in `variance_pct`, `max_forecast_variance_pct`,
  `observed_volume_variance_pct`, `threshold_pct`, or
  `max_window_end_age_days` degrades only the affected finding (or the whole
  bundle, for the staleness gate) to `not-verified`; `_run_pillar` never
  aborts. Separately, COST-103 now requires
  `drivers.payg_ptu.threshold_pct` to be the *same producer value* as
  `policy_snapshot.max_token_volume_variance_pct` — the SPEC § 14 figure every
  other reconciled control reads its tolerance from. A driver free to declare
  its own threshold independent of the snapshot could report `pass` against a
  band nobody anchored to SPEC § 14; a missing or numerically mismatched
  snapshot value is withheld as `not-verified` naming the internal
  inconsistency, before the volume-variance-vs-band comparison ever runs. An
  equal value (including at the declared boundary) still passes as before.
  COST-102, COST-001…007, scoring and severities are unchanged.

- **`threadlight-production-ready` relayed reconciled cost verdicts without
  checking them against their own numbers, and lost them entirely when the
  cost static analyzer crashed.** COST-102/COST-103 consumed
  `variance_status` / `drivers.payg_ptu.status` verbatim, so a broken or
  tampered `cost-reconciliation-manifest.json` claiming `pass` on a 400%
  variance against a 5% declared tolerance produced a green cost control —
  and the mirror image raised a `should-fix` alarm nobody could reproduce.
  Both findings now verify the relayed verdict against the artifact's own
  ratio (`|variance| <= tolerance`, inclusive, magnitude-only so an underspend
  counts) and, on disagreement, withhold it as `not-verified` naming
  `reconciliation verdict contradicts its numeric variance/tolerance`. The
  gate can only ever withhold a decided verdict, never author or upgrade one:
  a reconciler `not-verified` stays `not-verified`, and unusable numbers stay
  malformed-evidence. COST-103 additionally requires a finite
  `observed_volume_variance_pct` and reports it in the finding. Separately,
  the two findings are now emitted by `_run_pillar` *before* the Bicep/ARM
  cost static analyzer, so an ARM shape that analyzer cannot parse no longer
  deletes artifact-only evidence from the report — the tier-0 fail-closed
  sweep still fires, the live leg still adds COST-101/104/105 only, and
  static/live/quick each carry exactly one COST-102 and one COST-103.
  COST-001…007, scoring and severities are unchanged.

- **`threadlight-consumption-iq`'s token metrics query could lose mandatory
  input/output token evidence over an optional cache metric.** A live probe
  against a real `Microsoft.CognitiveServices/accounts` resource showed
  `fetch_token_metrics` requesting `InputTokens`, `OutputTokens`, and
  `CachedInputTokens` in one `az monitor metrics list` call; that resource's
  metric-definition list offers `InputTokens`/`OutputTokens`/`TotalTokens`
  only, so the unsupported `CachedInputTokens` name failed the *whole*
  request with a single `400 BadRequest`. Because the mandatory and optional
  metrics shared one call, `token_doc` came back `None` and
  `model_attribution_status` degraded to `not-verified` even though real
  input/output token evidence was available the whole time. `--metrics` now
  requests only `InputTokens`/`OutputTokens`; cached-input token evidence is
  provider/SKU-specific and not reliably discoverable without a capability
  probe this module does not perform, so collecting it is deferred rather
  than requested speculatively — `token_evidence.py`'s parser already reports
  `cached_input_tokens: None` (never a manufactured `0`) for any
  deployment/model pair it never observes cache evidence for, so no
  downstream caller needed to change. `scripts/actuals_sources.py`
  (`fetch_token_metrics`) and its tests only.

### Added

- **`threadlight-auto` now carries reconciled cost actuals as an advisory,
  opt-in subphase — and nothing about the state machine changed.**
  `references/orchestrator.py`, `STAGES`, and `.threadlight/auto-state.json`'s
  stage keys are byte-for-byte untouched: there is no `cost_actuals` stage,
  `cost_projection` still sits between `safe_check` and `invoke`, and the
  resumption table grew no actuals row. What changed is the guidance an agent
  reads. Stage 5 always runs `scripts/consumption_iq.py run --all` exactly as
  before (projection artefacts and exit 2/3/4 semantics unchanged);
  `--with-actuals` is strictly additive and only appended when an operator
  explicitly asks on a **resumed, mature** pilot *and* supplies or approves a
  settled `--start`/`--end` window, with `--subscription`/`--resource-group`
  derived from the active `azd env` and asserted against `az account show`
  under per-tenant isolation. A first-time deploy never collects actuals —
  Cost Management usage data refreshes on its own cadence, so a
  minutes-old pilot has no settled window — and the orchestrator therefore
  does not poll, sleep, retry in a loop, or hold Invoke behind billing
  ingestion. Missing arguments mean the subphase is **skipped with guidance**,
  never a guessed or partial command. Exit 3 records
  `cost-reconciliation: degraded-source`, exit 5 records
  `cost-reconciliation: not-verified` (always returned *after* every artefact
  is written), exit 0 records `pass` — all three continue to
  Invoke → Evals → Red-team → Govern. The API shape itself is not speculative:
  it was probed read-only against an isolated demo subscription
  (`threadlight-consumption-iq/references/live-actuals-probe.md`); the opt-in
  is about cost, RBAC breadth, and pilot maturity. `threadlight-production-ready`
  gains the matching evidence contract: forecast evidence
  (`COST-005`/`006`/`007`) is always preserved and never reinterpreted by
  reconciliation; `COST-102`/`COST-103` are opt-in artifact consumers whose
  absence is `not-verified` (excluded from the raw score, never a `must-fix`);
  `COST-101` remains the live budget check; `KPI-003` reads the actual cost per
  successful interaction re-derived from the digest-pinned actuals; the
  schema/SHA-256/freshness/maturity bar stays strict with anything short of it
  withheld as `not-verified`; and SPEC section 14 enforcement remains opt-in via
  `check_pilot_contract.py --require-value-model`, so legacy pilots keep passing
  until they migrate. Versions: `threadlight-auto` 1.1.0 → 1.2.0;
  `threadlight-production-ready` SKILL metadata + `production_ready.py::VERSION`
  0.10.0 → 0.11.0 in lockstep. Guidance is pinned by a new section-scoped
  contract test (`skills/threadlight-auto/tests/test_cost_actuals_guidance.py`)
  that also asserts `STAGES`, `STAGE_PROBES`, and the absence of any actuals
  wiring in `orchestrator.py`. No executable behaviour changed.

- **`threadlight-consumption-iq` can now reconcile a forecast against live
  Azure cost actuals — opt-in only.** Two new commands, `actuals` (read-only
  Cost Management / Azure Monitor / Log Analytics collection for a closed
  window) and `reconcile` (a purely local re-projection of an existing
  forecast against existing actuals), plus a `run --all --with-actuals`
  chain that does both after the projection. Scope comes from
  `--subscription`/`--resource-group` (falling back to
  `AZURE_SUBSCRIPTION_ID`/`AZURE_RESOURCE_GROUP`) and is validated *before*
  any projection or network call; token metrics and traces are addressed by
  ARM resource ID (`--monitor-resource-id`, `--workspace-resource-id`), never
  a customer GUID, and each token row is stamped with its owning account so
  multi-account PAYG/PTU estates cannot net out against each other. Artefacts
  (`specs/cost-actuals-manifest.json`,
  `specs/cost-reconciliation-manifest.json`, `docs/cost-reconciliation.md`,
  `specs/cost-history/`) are always written before the advisory `exit 5`
  "not-verified" verdict. The default `run --all` projection is byte-for-byte
  unchanged, writes no new sidecars, and still never contacts a customer
  subscription. Skill version 0.3.1 → 0.4.0.

- **A second, full-subscription live probe confirmed the `CachedInputTokens`
  fix above and validated one more real shape, which now pins the
  `cost-actuals-manifest.json` fixture, sanitized.** A read-only `actuals`
  run against a dedicated AI workload resource group (7 complete,
  fully-observed days; 16 distinct resources; USD `PreTaxCost`) in an
  isolated personal demo subscription showed `cached_input_tokens: null`
  with populated `input_tokens`/`output_tokens` throughout — the
  mandatory-metrics-only query never failed — and showed the same
  `ResourceId` legitimately carrying more than one `ServiceName` (a storage
  account billed under both `Storage` and `Microsoft Defender for Cloud`) on
  3 of the 16 resources. The multi-`ServiceName` case was already the
  documented, tested design of `cost.resources[].service_names`/
  `service_name`; this probe is the first confirmation it occurs on real,
  unmodified billing data rather than only in a hand-built fixture, so no
  code change was needed for that part.
  `references/fixtures/sample-cost-actuals/live-shape.json` is a
  `threadlight-cost-actuals/v1` manifest whose *shape* — the same 7
  complete/observed days, exact-cents accounting identity, one
  multi-`ServiceName` resource, one model/token row with
  `cached_input_tokens: null`, zero interactions recorded as an observed
  `pass`, zero warnings — was captured from this probe; every identifier,
  name and dollar amount in it is synthetic, and its `provenance` block
  mirrors every key `_actuals_provenance` emits (sources, API version,
  scope, monitor/workspace/token-source resource IDs, window,
  `collected_at`) with zeroed/synthetic values rather than only the
  sanitization notice fields. `references/live-actuals-probe.md` is the
  runbook behind it: an isolation contract with *mechanical* tenant/
  subscription enforcement (compares `az account show`'s `tenantId`/`id`
  against required `EXPECTED_TENANT_ID`/`AZURE_SUBSCRIPTION_ID` and fails
  closed before any other command — the runbook itself never calls `az
  login`/`az account set`), required read-only RBAC naming the exact
  `--monitor-resource-id`/`--workspace-resource-id` ARM IDs the probe
  passes, an out-of-repo `RAW_EVIDENCE_DIR` guard checked against both
  `PILOT_ROOT` and `THREADLIGHT_SKILLS_ROOT` real paths, and a generic
  sanitization checklist (all-zero GUIDs, synthetic-only names, no email/
  URL/credential-shaped content). No raw evidence from the probed
  subscription is retained anywhere in this repository.

## [1.13.0] - 2026-09-01

### Added

- **`threadlight-governed-actions` (skill v0.1.0) — the governed-actions
  evidence leg.** Proves whether every *consequential* action a pilot agent
  can take is **inventoried, mediated, enforced, approved, and auditable**,
  then renders a customer-facing **Governance Evidence Pack**. Read-only by
  default; artefacts are written only under `--emit`
  (`tests/governed-actions-manifest.json`,
  `docs/governance/evidence-pack.md`), `--gate` maps the verdict onto exit
  codes `0` pass / `1` must-fix / `2` usage / `3` internal, and the MAF
  interceptor scaffold is a bounded double-opt-in write
  (`--scaffold maf --confirm-scaffold`). Phases are `design`, `pre-deploy`,
  and a **staging-only** `post-deploy` that requires an explicit
  `--staging-resource-group`. Findings are the fixed 18-ID taxonomy
  `ACT-001/002`, `MED-001..003`, `ENF-001/002`, `APR-001`, `OUT-001`,
  `AUD-001`, `PIN-001`, `GHCP-001..006`, `OPS-001`; the manifest is
  `threadlight-governed-actions-manifest/v1` at schema `1.0.0`. Evidence is
  **payload-free** — no raw prompts, arguments, outputs, or secrets are
  recorded. `threadlight-production-ready` (skill v0.12.0) consumes the
  manifest as leg-verified AGT-007 / HITL-008 / SUP-014 evidence, and
  `threadlight-auto` (skill v1.3.0) treats the leg as a recommendation only.
  Published as part of plugin **1.13.0** (22 pipeline skills + the
  `threadlight-auto` planner, 23 total).

  **Tested upstream tuple** (from
  `skills/threadlight-governed-actions/references/upstream-pin.json` and the
  committed conformance claim — the authoritative pin files, not prose):
  Agent Hooks spec `AGENT-HOOKS-0.1` version `0.1.0-alpha` at repository
  commit `0821ebbae252c45cd225304a464d1130963b82a8`; SDK
  `agent-hooks-sdk 0.1.0a5`; CTK 47 of 51 vectors applicable and **47
  passed** (4 skipped); MAF `agent-framework-core 1.13.0`
  (`integration_status: experimental`); ACS policy schema
  `not-applicable`; conformance report
  `conformance/claims/maf/REPORT.md` claim `section-13.1` with
  `certification: false`; conformance python `3.12.3`; drift policy
  `exact-tuple-rerun-ctk-and-application-probes`.

  **Boundaries.** The result is **conformance, not certification**. Agent
  Hooks is a **cooperative alpha, not a security boundary**; MAF
  interceptors are **experimental**; provider-hosted execution cannot be
  intercepted in-process; the service must still repeat authorization,
  validation, idempotency, and transaction controls; and the GitHub Copilot
  internal loop is **not** intercepted — only its change plane (PR-only,
  CODEOWNERS, required checks, SHA pins, OIDC/WIF, identity separation) is
  assessed. Customer policy, thresholds, approvers, identities, and risk
  appetite are **customer inputs** and are never invented by the skill.
  **This release does not own the production rollout** — enabling
  interceptors, approvals, or change-plane controls in a production
  environment stays a separate, human-owned decision delivered through
  `threadlight-cicd` / customer platform ownership.

## [1.12.0] - 2026-08-18

### Added

- **SPEC § 14 (Value Model) is generated with no numeric defaults.**
  `threadlight-design` emits SPEC § 14 `value_model` with an intentionally
  blank, no-default shape for field groups `maturity_policy`,
  `success_event`, `baseline`, `accounting`, unless values are explicitly
  supplied and agreed upon. This makes the value model a reviewable,
  explicit policy rather than an implicit guess.
  `examples/returns-triage-governed/specs/SPEC.md` § 14 carries that
  explicit policy for the reference governed example. This changes only
  the generated design artifacts — the complete Azure monthly cost
  projection and the base `full`-mode deploy path are unaffected.

- **The gap-closure flow: five new skills take the pack to 22 (21 pipeline
  skills + `threadlight-auto`).** Each turns a *static readiness claim* into
  *leg-verified evidence* `threadlight-production-ready` consumes, or opens the
  funnel before a repo exists. None is a live/cost-bearing step `threadlight-auto`
  runs on your behalf.

  - **`threadlight-qualify` — the no-repo / Cowork entry, *before* Design.** A
    deterministic, declared-interview-only qualification & sizing skill (no
    Azure, `az`, `azd`, Bicep, Docker, or customer credentials) that emits
    `qualification/sizing.md` + `sizing-manifest.json` + `discovery.md` +
    optional `roi.md`, derives MVP and production profiles through the shared
    cost engine, and seeds SPEC § 12 `load_profile{}` for `threadlight-design`.
    It is **not a deployed runtime skill**. Ships as a curated Cowork-safe zip.
  - **`threadlight-connect` — the CONNECT leg (manual).** Evidence-based swap of
    a scaffolded **mock** Foundry tool for a **real** endpoint, gated on
    conformance **and** OBO user-scoping **and** required-role revalidation vs
    the current identity; config writes need `--apply` + a validated
    `--real-endpoint`. Emits `specs/connect-manifest.json` (INT-001..004).
  - **`threadlight-ground` — the GROUND leg (manual).** Assesses caller-supplied
    ACL / citation / refusal probe evidence into `specs/ground-manifest.json`
    (GRD-001..004) — a proven ACL leak is `must-fix`, missing/ambiguous evidence
    is `not-verified`, never guessed. A coordinator: it never calls Foundry IQ
    and never runs a live probe.
  - **`threadlight-loadtest` — the LOAD leg (manual, live, cost-bearing).** One
    budget-capped k6/locust run behind a mandatory `budget_ceiling_usd` and an
    explicit production confirmation; emits `specs/load-manifest.json`
    (LOAD-001..003) with p50/p95/p99 latency, error-rate, tokens/request. Aborts
    before any load command when the projection exceeds the ceiling; never
    installs engines; never loops.
  - **`threadlight-upgrade` — the UPGRADE leg (plan-only).** Compares a project's
    dependency pins, runtime policy, governance profile, and model families to a
    dated `compatibility-matrix.json` and emits `specs/upgrade-manifest.json`
    (UPG-001..003) + one ordered migration plan. No network calls, **no
    `--apply`** — it never edits the project.

- **A shared manifest envelope + gap-evidence wiring into the readiness gate.**
  `threadlight-production-ready` now projects the connect/ground/load/upgrade leg
  manifests (INT/GRD/LOAD/UPG findings) alongside the existing evals/redteam/
  govern legs, and `threadlight-safe-check` recognizes an applied `mock → real`
  integration binding. Negative (`must-fix`) evidence always dominates; a
  `partial`/stale/aborted leg envelope can never inflate a pillar to `pass`.

- **Cost engine vNext + `COST-007`.** `threadlight-consumption-iq` exposes a
  stable `cost_api.project_profile` with an explicit **meter-coverage** surface
  and PTU break-even, backed by a dated model catalog and offline pricing
  fixtures (no invented rates — an unpriceable line stays `not-priceable` and the
  manifest goes `partial`). `threadlight-production-ready` adds **`COST-007`**,
  which reads that meter-coverage surface (`must-fix` on any `not-priceable`
  line, `not-verified` on incomplete coverage, `pass` when complete and priced)
  without changing `COST-005`/`COST-006`. `threadlight-qualify` reuses the same
  cost runtime.

- **Local runtime-policy authority (vNext).**
  `skills/threadlight-design/references/runtime-policy.json` is recorded as the
  canonical selector contract (`contract_version` 2.0.0) and is the **local
  authority for this repository only** (`authority.cross_repository_consumers:
  false`). It is a `threadlight-design` input artefact; it is **not** consumed by
  any other repository or external runtime, and nothing here changes a runtime
  outside this repo. The default tuple stays `github-copilot-sdk` + `agent` + `invocations`.

- **Orchestrator + Lifecycle Canvas coverage.** `threadlight-auto` names the new
  manual legs as hand-offs it deliberately does **not** drive (qualify, connect,
  ground, loadtest, upgrade — plus the existing cicd/customize/router-bench), and
  the optional GitHub Copilot App **Threadlight Lifecycle Canvas** now maps all
  **22** skills.

- **Generated process library + GitHub Pages + CI.** The
  `scripts/build_process_library.py` producer now derives `threadlight-connect`
  from external integrations, `threadlight-ground` from knowledge sources,
  `threadlight-loadtest` from high-volume/performance signals, and
  `threadlight-upgrade` from lifecycle/preview signals, exposes
  `threadlight-qualify` as no-repo **entry metadata** (never in the deployed
  `build_skills`), and maps every new manifest artifact —
  `docs/assets/process-library.json` is regenerated only through that producer.
  The public site (funnel / production / self-improving / index) and the
  Cowork download for `threadlight-qualify` are published, and the
  `python-pytest` workflow gains hard-fail gates for the shared-contract suite
  and the qualify / connect / ground / loadtest / upgrade test suites.

- **A cheap middle tier for the E2E gate: `mode: design-only`.** The E2E
  workflow was all-or-nothing — either a `smoke-only` run that proves nothing
  beyond skill discovery, or a full run that spends ~$1 and 45-60 minutes
  provisioning real Azure resources. So in practice it got fired rarely, and
  design→deploy contract drift sat undetected between runs.

  `design-only` drives the same design and Pattern 0 phases against the same
  real model, then runs the design→deploy contract check and stops before
  `azd up`. **No resource group is ever created**, so there is nothing to tear
  down and the cost is model tokens only: roughly $0.20 and 10 minutes. Most
  contract breaks are visible in the generated artifacts long before
  provisioning starts, which is exactly what this tier catches.

  The change is purely additive: every step `full` and `smoke-only` ran before
  still runs, with byte-identical bodies. New steps are gated on
  `inputs.mode == 'design-only'`; existing gates only gained an
  `&& inputs.mode != 'design-only'` clause, which is always true for the other
  two tiers.

  The contract check gates `design-only` but deliberately **not** `full`. The
  same rules are already enforced inline there, and the checker is stricter in
  two places (sample-data JSON is parsed, not size-checked; `.env.local` is
  scanned for unresolved placeholders). Letting the cheap tier be the one that
  discovers any disagreement costs $0.20 instead of reddening the paid path.

  `scripts/ci/tests/test_e2e_modes.py` keeps the tiers honest, and the guard
  that earns its keep is fail-safe: any step added after the design-only gate
  must either be excluded from the tier or explicitly declared cheap. Copying
  an `if:` from the wrong neighbour fails the suite instead of the invoice.

- **A weekly watchdog for dependency rot.** Twice the design→deploy path broke
  because a pinned dependency stopped resolving upstream while every test in
  the repo stayed green — nothing here installs those packages, so the only
  sensor was a ~$1 manually-dispatched E2E run. Six weeks passed before anyone
  noticed. `.github/workflows/dependency-rot-watchdog.yml` is that missing
  sensor: weekly, free, no Azure resources.

  It runs two checks that cannot see each other's failures. `pip install
  --dry-run '.[aoai]'` is the real resolver and the only thing that catches a
  broken extra or a conflicting transitive dependency — precisely the shape of
  the break that actually happened. `scripts/ci/check_dependency_rot.py`
  compares each specifier against PyPI and catches what the resolver is
  perfectly happy with: a pin that still resolves but has **no headroom left**,
  or one that has fallen far behind upstream.

  Run against the current pins it already reports four real findings:
  `agent-framework~=1.13.0` and `azure-identity~=1.21.0` each match exactly one
  published version (a single yank from a broken build), `streamlit~=1.40.0` is
  21 minor releases behind, and `pytest~=8.3.0` is a major release behind. None
  of that is broken today, which is the point — it is visible before it breaks.

  Soft rot does not fail the run by default. A watchdog that fails on
  information gets muted, and then it protects nothing; `--fail-on-drift` opts
  in when you want the stricter behaviour.

- **The design→deploy artifact contract is now checked for free on every PR.**
  Until now that contract existed only as ~130 lines of inline bash inside the
  manually-dispatched `threadlight-e2e-foundry` workflow — so it cost ~$1 and
  ~90 minutes to evaluate, could not be run locally before pushing, and only
  ever saw a freshly generated pilot. New `scripts/ci/check_pilot_contract.py`
  expresses the same contract as a deterministic, millisecond, offline check
  with greppable rule ids, and `scripts/ci/tests/` runs it against
  `examples/returns-triage-governed` on every PR.

  The checker is parameterised by `--stage` and `--profile` rather than
  hardcoding the workflow's expectations, because the workflow drives a
  *Fast-PoC demo-sandbox* pilot while the shipped example is a *governed
  customer-pilot*: the former must carry a SPEC § 13 silent-defaults callout
  and the latter must not, their `deployment_target` values differ, and
  `.env.local` is gitignored so it exists in one and never in the other. A
  naive extraction would have failed immediately on the shipped example.

  Two checks are stricter than the bash they mirror: sample-data JSON is now
  actually parsed (the original only checked `-size +10c`, so a 200-byte file
  of broken JSON passed and failed later at run time), and SPEC § 13 extraction
  keeps lettered subsections like `## 13b.` while still stopping at § 14.

  All 31 tests inject a violation and assert the specific rule fires, so the
  guard is proven able to fail rather than being another green check that lies.

- **Cost actuals reconciliation core (PR 3) — pure parsers and a pure
  reconciliation engine, no Azure calls yet.** Four new stdlib-only modules
  under `threadlight-consumption-iq`, each independently unit-tested and none
  wired into `consumption_iq.py`'s CLI: existing commands and the complete
  Azure monthly cost projection (`specs/cost-manifest.json`) are byte-for-byte
  unchanged.

  - `value_model.py` parses SPEC § 14's `value_model` policy into a partial
    policy dict plus every validation error found. It never raises on
    malformed *content* — a blank Fast-PoC template, a half-answered Full-mode
    section, or a hostile identifier is a valid design-time state, not a bug —
    so evidence emission is never blocked by an incomplete policy.
  - `cost_actuals.py` parses observed Azure Cost Management daily `Usage`
    Query API evidence into an offline `threadlight-cost-actuals/v1` manifest
    (schema: `references/cost-actuals-manifest-schema.md`). All money is
    `Decimal`, refunds (negative costs) are handled without corrupting
    coverage ratios, the declared day-by-day window is validated against the
    response, and the cost column is matched against a strict, priority-
    ordered alias list (`PreTaxCost` → `CostUSD` → `Cost`).
  - `token_evidence.py` factors the Azure Monitor Cognitive Services token-
    metric parser (deployment/model/cached-input handling) out of
    `threadlight-router-bench`'s `metrics.py` into one shared module that
    router-bench now delegates to, with no behavior change to router-bench.
  - `reconcile.py` joins the existing forecast, actuals, and § 14 policy into
    an offline `threadlight-cost-reconciliation/v1` manifest: SPEC/forecast
    hashes for traceability, a maturity verdict, cost variance, cost-per-
    interaction, the two distinct coverage measures, and a PAYG/PTU usage
    driver — with Cost Management's `period_total_usd` as the sole observed
    money total (token reprice is attribution evidence only, never spend).

  This PR lands the pure evidence core only; the read-only live CLI adapters
  that call Azure (`actuals`, `reconcile` commands) are **not wired yet** and
  land in PR 4.

### Changed

- **`check_pilot_contract.py`'s § 14 value-model enforcement is opt-in** via a
  new `--require-value-model` flag rather than the default, so pilot projects
  that predate the value-model contract keep passing unmodified — a legacy
  compatibility affordance, not a global tightening of the checker. The
  `design-only` E2E gate is the one caller that opts in: it now passes
  `--require-value-model` alongside its existing `--stage design --stage
  pattern0 --profile fast-poc` args, so the cheap tier validates the value
  model against real generated output. `full` and `smoke-only` step bodies are
  byte-for-byte unchanged; no runtime Azure provisioning behavior changed.

- `python-pytest.yml` now installs `packaging` explicitly instead of relying on
  it arriving as a transitive dependency of pytest — the same implicit-pin
  pattern this release is otherwise busy closing.

- `scripts/ci/check-test-dirs-wired.py` now also covers pytest suites outside
  `skills/*/tests`, starting with `scripts/ci/tests`. Cross-cutting CI scripts
  are not owned by any single skill, so their tests cannot live under a skill —
  but without this they would have become exactly the silent-blind-spot the
  guard exists to prevent.

### Fixed

- **The E2E post-deploy assert failed on a healthy deployment.** Run
  `32035758619` deployed the pilot successfully — Phase 3 and Phase 4 both green,
  the agent answered two live killer prompts through a full tool loop — and then
  the assert step reported *"Agent did not reach status=active"* and failed the
  run. Cause: the single `azd auth login` at job start is ~90 minutes stale by
  the time that step runs, so `azd ai agent show` died on expired auth in 0.45s.
  The deploying agent had hand-refreshed the OIDC token twice mid-run to get its
  own work done; a plain bash step cannot, so it just failed. The step now
  refreshes azd auth before asserting. The pre-existing `timeout` guards handled
  the *symptom* (azd blocking on an interactive prompt) and were left in place;
  this addresses the cause.
- **The same assert discarded its own diagnosis.** Two traps, both hit by that
  run: `azd` writes `ERROR: …` to **stdout**, not stderr, so the `2>/dev/null`
  suppressed nothing and instead fed the error text into `jq`, which failed to
  parse it and collapsed everything into an unexplained `no-agent`; and
  `jq -r '.status'` on *empty* input exits `0`, so a silent `azd` failure would
  have set an empty status and never triggered the `||` fallback at all. The step
  now tests azd's own exit code and prints the raw output on failure. Verified
  against four stubbed scenarios (healthy, expired auth, non-active status,
  silent-empty) — the expired-auth case now surfaces the real error text.

- **`azd ai agent validate` does not exist — the deploy skill's Step 6 gate was
  broken.** SKILL.md presented it as check 3 of 3 that *"all must pass before
  Phase 7"*, so following the skill literally hit `unknown command` on a
  mandatory gate. The real subcommand is `doctor`, and it carries semantics the
  old text never had: exit `0` = a check passed and none failed, `1` = a check
  failed, `2` = **everything was skipped**, which is not success. Fixed in all
  three places (`SKILL.md`, and twice in `references/upstream-pin.md`, including
  its self-described "machine-readable validation contract").
- **Vendored the non-interactive `azd ai agent` contract** as
  `skills/threadlight-deploy/references/azd-cli-contract.md`. The 2026-08-16 E2E
  run burned its entire Phase 3 budget on discovery — 14 web fetches, 4 of them
  404, and 9 `azd up` attempts — because the skill documents the *interactive*
  path while CI and any unattended pilot need the automated one. `--no-prompt`
  fails rather than guessing, and `--runtime` / `--entry-point` (both **required**
  with `--deploy-mode code --no-prompt`) appeared nowhere in the skill; the agent
  guessed `--runtime` and that was its first failure. The contract file pins the
  real command surface, the `init`/`invoke`/`doctor` flags, and the
  `code` vs `container` deploy-mode tradeoff — captured from `--help` on the
  pinned toolchain, not transcribed from docs, and recording the versions it came
  from so it can be revalidated.

### Added

- **CI could silently drop a whole test suite.** `python-pytest.yml` hardcodes
  one step per test directory, so adding `skills/*/tests/` gets you a green PR
  and a suite that **never runs in CI** — a passing check that lies about
  coverage, which is worse than having no tests at all. Caught while adding the
  suite below: it would not have run. `scripts/ci/check-test-dirs-wired.py` now
  gates every PR by asserting each pytest suite is referenced in the workflow,
  and prints the exact step to paste when one isn't. This is the same failure
  class the repo already closed for stdlib-only suites via
  `run-standalone-tests.py`; it is now closed for pytest suites too. All 12
  current suites verified wired.
- **The azd command surface is now machine-checked**
  (`skills/threadlight-deploy/tests/test_azd_cli_contract.py`, 8 tests). The
  contract file's command table is the single source of truth, and every
  `azd ai agent <cmd>` reference in the repo must resolve against it — so a
  subcommand disappearing upstream fails a free PR check instead of surfacing at
  deploy time, in front of a customer, as `unknown command`. Verified to fail on
  an injected unknown command, reporting file and line. This closes one instance
  of a recurring pattern in this repo: documentation describing mechanisms that
  nothing verifies still exist.

- **Pinned the azd toolchain in the E2E workflow** — the design→deploy path's
  `infra/` is generated by `azd ai agent init` and marked *"vendored from the
  starter, do not modify"*, which makes the azd CLI and the `azure.ai.agents`
  extension a first-class dependency of that path rather than incidental tooling.
  CI installed both **unpinned** (`azd ext install azure.ai.agents || true`), and
  `azure.ai.agents` is a beta extension with 50+ published versions — so the same
  commit could generate different infrastructure on two different days, with no
  commit of ours involved. This is the same failure class as the `agent-framework`
  pin rot also fixed in this release: an upstream that can break the critical path
  silently, invisible to every offline test.
  - `azd` pinned to `1.31.1` via `install-azd.sh --version`; `azure.ai.agents`
    pinned to `1.0.0-beta.10` via `azd extension install --version`, both verified
    to install and resolve together before landing.
  - Dropped the `|| true` on the extension install. It swallowed a failed install
    and deferred the error to `azd ai agent init` in Phase 3, where it surfaced
    ~20 minutes later as an opaque agent-side failure instead of immediately.
  - The workflow now prints the full resolved extension set, because
    `azure.ai.agents` pulls `azure.ai.inspector` and `azure.ai.projects`
    transitively at install time — those stay unpinned, so logging them is what
    makes their drift visible.
  - `skills/threadlight-deploy/references/upstream-pin.md` grew a `tooling` block
    recording all four versions, and now states plainly that its `pinned_sha`
    describes a repo the skill no longer copies from. Two known issues recorded,
    one of them (`deploy-mode-not-specified`) deliberately left **open**: SKILL.md
    mandates the container/ACR path without ever naming `--deploy-mode`, whose
    non-interactive default (`code`) needs no ACR and no `AcrPull` at all. That is
    a behavioural change to the base path and needs its own reviewed PR.

### Changed

- **Raised the E2E budgets** — Phase 3 (`threadlight-deploy` + `azd up`) 30 → 45
  minutes, and the job cap 60 → 90. Phase 3 is the only step that provisions real
  Azure infrastructure *and* must leave the agent room to ride out the documented
  `AcrPull` propagation race (F-05/F-06 call for a 60–300s wait); at 30 minutes a
  run that hit that race had no budget left to recover, so it reported a timeout
  that looked like a hang rather than the retryable race it was. The job cap had to
  move with it: step budgets already over-subscribe the job, so the job cap is the
  binding constraint, and leaving it at 60 would have let GitHub cancel the run
  mid-flight and squeeze the `always()` teardown that prevents orphaned resources.

### Added

- **Run-durability checks inside pillar 8 `hitl-audit`** (`threadlight-production-ready`
  0.9.0 → 0.10.0). Lands Q2 and Q3 of the run-durability deep dive
  (`docs/superpowers/specs/2026-08-13-run-durability-deep-dive-design.md`), which
  recommended strengthening pillar 8 rather than adding a pillar 15 — every pillar
  added dilutes the score and lengthens the report, so the bar for a new one stays
  high. The unit of failure here is not "is the service up" (pillar 11 already asks
  that) but **one unit of work, halfway through a skill chain, when the process
  hosting it stops existing**.
  - `HITL-006` (must-fix) — every `src/agent/skills/<name>/SKILL.md` operational
    contract declares a *substantive* idempotency statement. The vocabulary was
    already everywhere — `threadlight-design` mandates the field, pillar 8 listed
    "idempotent" in its definition of good, `threadlight-event-triggers` wires
    idempotency keys — and the verification was nowhere. The failure this permits is
    a double side effect on a real customer, not a degraded score. The check accepts
    a statement that names how replay is made safe (`writing the same decision for
    the same `rma_id` is a no-op`) or that disclaims the side effect (`read-only;
    safe to re-run`, `pure function of inputs`), and rejects `Yes` / `Idempotent` /
    `N/A`, which restate the label and attest nothing.
  - `HITL-007` (should-fix) — SPEC § 8 names the trigger that resumes a gated unit of
    work and the state it rehydrates. A supervisor may take three days; no agent
    session survives three days and none should try, so the correct shape is persist,
    exit, and resume on an inbound trigger. Every component already existed
    (`threadlight-hitl-patterns` for the gate, `threadlight-event-triggers` for the
    receiver, the declared store for state) — what was missing was the statement that
    they compose into a resume path, which is why this was cheap to close.
  - Both are **declared-and-attested checks, never runtime probes**. The deep dive's
    open question 2 states outright that a regex for `if-none-match` proves very
    little, so neither is allowed to report `pass` on a keyword alone: `HITL-006`
    reads the contract the pilot publishes about itself, and `HITL-007` reads § 8
    *only*, so a pilot mentioning Cosmos in § 9 cannot satisfy it by accident.
  - Chosen severities deliberately avoid a retroactive gate flip. A pilot with no
    `src/agent/skills/` reports `HITL-006` as `not-verified`, never `must-fix` — the
    check judges what a pilot declares about itself and must not fail a pilot for a
    shape it never adopted. `HITL-007` is `should-fix` rather than the deep dive's
    proposed `must-fix` because it is a brand-new *declaration* requirement, and a
    must-fix would flip the hard gate for every pilot that already declares § 8
    gates, on a documentation gap alone. Verified against every committed fixture and
    the shipped example: **no new must-fix anywhere, no gate changes**.
  - Remediation recipes `HITL-006.md` and `HITL-007.md`; `examples/returns-triage-governed`
    § 8 now declares its resume trigger and rehydrated state, so the reference pilot
    models the shape the check asks for (both checks `pass`).

### Fixed

- **`agent-framework 1.9.0` had become uninstallable, breaking the Pattern 0 quickstart
  and every E2E run — with no commit on our side causing it.** The meta-package pulls
  `agent-framework-core[all]`, whose `all` extra includes `agent-framework-ag-ui`; the
  oldest published ag-ui (1.0.0) requires `agent-framework-core>=1.11.0`, contradicting
  the `==1.9.0` that `agent-framework 1.9.0` forces. pip therefore failed with
  `ResolutionImpossible`. Because the quickstart `pyproject.toml` is the template copied
  into every pilot, this broke the documented workshop path, not just CI.
  - Bumped `agent-framework` to `~=1.13.0` (verified: resolves against ag-ui 1.0.1;
    `--check` against `fixture-poc` emits all three contract markers).
  - Dropped the `[foundry]` / `[openai]` sub-extras, which never existed —
    `agent-framework` publishes no extras at all, so pip was silently warning and
    ignoring them. The `foundry` / `aoai` extra *names* are kept, since the E2E workflow
    and the workshop both install `quickstart[aoai]`.
  - Reconciled `upstream-pin.md`, whose front-matter claimed `1.4.0` while its table and
    validation script said `1.9.0` — the structured pin had drifted from the prose.
  - Recorded the rot in `known_issues`: this class of break is time-delayed and silent,
    so the durable fix is a scheduled resolution check rather than on-demand E2E
    dispatch. Caught only because the E2E failed at `pip install`; no pytest could have
    caught it, because no test installs this package.


  of 171** — the headline number understating the assessor by twenty checks. Corrected
  to 173 and gated: `test_script_strings.py` now asserts the advertised count equals
  `len(FINDING_CATALOG)`, so any finding added from here on has to update the sentence.
  `test_version.py` was rewritten to read a single `EXPECTED` constant instead of
  hard-coding the version in two assertions plus the test names, which is what let the
  name `test_version_is_090` outlive the version it pinned.

- **Skill-contract linter in `threadlight-design`** (1.10.0 → 1.11.0). A pilot is
  a *super-agent with skills* — one agent, one context, several contracts the
  model routes between — which makes the skill contract the load-bearing artefact
  and the place where silent failures concentrate. New stdlib-only
  `scripts/skill_contract_check.py` statically set-diffs a generated pilot's
  `src/agent/skills/*/SKILL.md` against `AGENTS.md` and `specs/SPEC.md` across 12
  checks (`SKC-001`…`SKC-012`): skills present, frontmatter parseable, `name` ==
  directory, description within the 1024-char loader cap, both `USE FOR` /
  `DO NOT USE FOR` clauses present, parenthesised handoff pointers resolve to a
  sibling skill, no two `USE FOR` clauses collide (Jaccard ≥ 0.5 over content
  tokens), all five operational-contract fields declared, `**Deps**` tool names
  present in the AGENTS.md tool table, every SPEC § 3 business rule implemented,
  every cited `BR-XXX` defined, and the AGENTS.md skills table matching the
  directories on disk. These are exactly the defects that are invisible when
  reading one file at a time — an over-cap description that drops the skill from
  the registry with nothing logged, a handoff pointer orphaned by a half-finished
  rename, a fabricated tool name, a dangling rule citation — and therefore the
  ones that reach a customer demo. Emits `specs/skill-contract-manifest.json` +
  `docs/skill-contract-report.md` under `--emit`, verdict `sound` / `partial` /
  `unsound`, and exits 2 under `--gate` on any must-fix. Degrades to
  `not-verified` rather than crashing when `AGENTS.md` or `specs/SPEC.md` is
  absent. Wired as the first mechanical item of the Step 8 auto-review checklist,
  and the two checklist lines it subsumes are now marked as machine-checked
  instead of asking a human to re-derive them by hand. Step 6 gains an explicit
  eight-rule table stating the contract the linter enforces, so generation writes
  to the same rules the check reads — including the parse convention that tool
  names are read from `**Deps**` only up to the first parenthesis, which is what
  keeps qualifiers like `` (idempotent on `rma_id`) `` from being mistaken for
  tools. New `skills/threadlight-design/tests/` (38 tests, hermetic `tmp_path`
  pilots) is wired into `.github/workflows/python-pytest.yml`; one of them asserts
  the shipped `examples/returns-triage-governed` pilot stays contract-clean, so
  the reference implementation cannot drift away from the rules the skill teaches.
- **Judge calibration guidance in `threadlight-evals`** (0.1.1 → 0.2.0). A new
  reference, `references/judge-calibration.md`, makes `metrics.pass_rate`
  defensible when a model grades the run. It states the failure mode
  (reference-free judging scores plausibility rather than correctness, so
  confident wrong answers pass), and gives five review criteria: anchor every
  judged row to `expected` **and interpolate it in the grader prompt**; prefer
  binary or few-level anchored rubrics over bare 1–5 scales; measure
  judge–human agreement once on a hand-labelled seed set; pin the judge model
  and version, treating a judge swap as an F3 champion–challenger event; and
  keep the producing component out of the grading step. It also defines the
  explicit binarize-at-a-declared-cut mapping for upstream evaluators that emit
  1–5 floats, so an external mean is never gated on directly. Guidance only —
  `evals_check.py` behaviour, the manifest schema, capability keys, and gate
  exit codes are unchanged; the reference states plainly which of these
  criteria are *not* machine-checked, including that `dataset_shape_ok` can
  report `pass` on a dataset with zero reference answers. `references/dataset-shape.md`
  now flags `expected` as load-bearing for graded rows.
- **Run-durability deep dive** —
  `docs/superpowers/specs/2026-08-13-run-durability-deep-dive-design.md`.
  Analysis-only design note asking whether a pillar 15 `run-durability` is
  justified for the super-agent-with-skills shape, where one unit of work can be
  lost, duplicated, or wrongly marked complete mid-chain while the service stays
  perfectly available. It separates that failure class from pillar 11
  `reliability` (infrastructure), maps five failure questions — invisible
  compounding error across skill steps, idempotency that is declared everywhere
  but verified nowhere, HITL gates that outlive any session, "declared done"
  without independent read-back, and the platform/application boundary — and
  recommends landing idempotency verification and resume-path declaration inside
  the existing pillar 8 `hitl-audit` **before** considering a new pillar. No
  behaviour change.

- **Threadlight Lifecycle Canvas** (plugin 1.10.0 → 1.11.0). The optional,
  experimental GitHub Copilot App cockpit organizes all 17 skills into six
  outcome phases, derives status from canonical allowlisted artifacts, refreshes
  from workspace changes, and sends validated next-action intents back to chat.
  It binds only to tokenized `127.0.0.1`; existing CLI, Cowork, and Coding Agent
  workflows remain unchanged.
- **EU AI Act evidence pack — terminal aggregator in
  `threadlight-production-ready`** (0.7.0 → 0.8.0). A new stdlib-only script,
  `scripts/ai_act_evidence.py`, maps the artifacts this skill and its siblings
  already produce — the production-readiness scorecard manifest, `mcp-sbom.json`,
  `agent-identity.json`, and the govern / evals / red-team manifests — onto seven
  EU AI Act articles (9, 11 + Annex IV, 12, 14, 15, 26, 27) and emits a
  **tenant-local, offline** evidence pack: `ai-act-evidence.json`,
  `annex-iv-technical-file.md`, and an Article 27 `fria-scaffold.md` under
  `docs/compliance/`. Each article is graded `covered` / `partial` / `gap` /
  `scaffold` with a per-source SHA-256 for provenance; a missing or malformed
  source degrades to `gap` / `partial` — the pack never fabricates a `covered`. A
  `--check` flag exits 3 when a load-bearing article (Art 11 / 12 / 15) is a gap.
  It amplifies Foundry's own governance outputs into regulator-facing evidence and
  is an engineering aid, not legal advice. A new `references/eu-ai-act-mapping.md`
  documents the mapping. Bumps the plugin manifest 1.8.0 → 1.9.0.
- **Agent-identity binding — non-human-identity (NHI) governance in
  `threadlight-production-ready`** (0.6.1 → 0.7.0). The identity-access pillar now
  governs the identity the agent *is*, not just secrets in source. A new
  stdlib-only producer, `scripts/agent_identity.py`, inventories every declared
  agent identity (user-assigned managed identity / federated credential /
  app-secret) from compiled ARM, Bicep, and source signals and writes an
  `agent-identity.json` sidecar next to the report. Four new static findings score
  it: **IAM-006** passwordless binding (must-fix — managed or federated, not a
  client secret), **IAM-007** responsible owner (should-fix), **IAM-008**
  least-privilege scope (must-fix — no Owner/Contributor/User-Access-Administrator
  or wildcard `*.ReadWrite.All` Graph permission), and **IAM-009** lifecycle /
  review (should-fix — a `reviewBy`/`expiresOn` signal, with federated identities
  passing automatically). An optional `agent-identity.governance.json` manifest
  supplies owner / review metadata per subject id. Remediation recipes point at
  `entra-agent-id`, `foundry-agt`, `azure-rbac`, and Entra access reviews / PIM —
  it amplifies the platform's identity primitives, never replaces them. A producer
  error degrades the four findings to `not-verified`; the assessor never crashes.
  Bumps the plugin manifest 1.7.0 → 1.8.0.

- **Built the six `threadlight-event-triggers` receiver scaffolds for real**
  (1.1.0 → 1.2.0). The SKILL's "Reference files" table listed `aca-job-cron`,
  `aca-job-manual`, `aca-consumer`, `function-http`, `function-servicebus`, and
  `function-eventgrid` as *shipped*, but only a placeholder index existed. Each
  scaffold now carries a pure, idempotent, injectable `handle(...)` core (derive
  dedup key → skip duplicates → invoke the Foundry-hosted agent → dead-letter on
  failure without marking processed), an offline `local.test.py`, and a shared
  `pytest` suite — all runnable with no Azure SDKs installed. The `aca-*` shapes
  ship `receiver.py` + `Dockerfile` + `receiver.bicep`; the `function-*` escape
  hatches use the v2 Python model (`function_app.py` + a pure `receiver_core.py`
  + `host.json`, no legacy `function.json`). A structural guard test keeps the
  "shipped" claim self-verifying. Dead-letter strategy is per shape (Storage
  Queue poison store, Service-Bus-native dead-letter, or platform re-raise →
  native DLQ). No connection strings — managed identity throughout.

### Changed

- **Realigned the AGT (Agent Governance Toolkit) integration to the real
  toolkit model** across `threadlight-govern` (0.1.1 → 0.2.0) and
  `threadlight-production-ready` (0.8.0 → 0.9.0). Governance is authored as a
  **committed policy** — `policy.yaml` with top-level `version` + `name` +
  `rules:`, validated by `agt lint-policy` / `agt test` and attested by
  `agt verify --badge` — not an in-process middleware import. The govern PROTECT
  leg now scaffolds and scores a schema-valid policy, its default-deny posture,
  its sensitive-action rules, and its CI gate. In the production-readiness
  assessor, Pillar 02 (`AGT-001..006`) rescopes to the policy artefact: `AGT-001`
  = the policy is schema-valid (lints clean), `AGT-004` = a pinned ruleset
  `version:`, `AGT-005` = a CI workflow runs the toolkit (`agt verify` /
  `lint-policy` / `test`, now `should-fix` — the gate lives in CI, not the request
  path). `RAI-002/003` decouple from the governance manifest so a model-edge
  control (Content Safety prompt shields) is scored on its own signals. The
  `AGT-001/002/005` remediation recipes, Pillar 02 reference, report glossary /
  mermaid, and the `sample-pilot-citadel` exemplar (real schema-valid policy that
  lints clean, plus a `governance.yml` CI gate) are rewritten to match. The
  version-agnostic v4 deep-checks (`AGT-V4-*`) are unchanged. Bumps the plugin
  manifest 1.9.0 → 1.10.0.
  <br>Cross-skill hardening: policy schema-validity and the pinned `version:`
  are evaluated against a **single canonical policy file** (never merged across
  siblings, which could false-pass the governance hard gate); CI-gate detection
  requires an actual toolkit invocation (an `agt` verb or the
  `agent-governance-toolkit/action`) and ignores commented-out lines,
  identically in both skills; and the govern baseline policy templates drop a
  v4-only metadata key so a pilot that adopts them stays on the `v3_7` profile.
  The scaffolded CI gate treats `agt test` (fixture replay) as **advisory**
  (`continue-on-error: true`) while keeping `agt lint-policy` + `agt verify` as
  the required gates: shipping AGT 4.1.0's replay path binds an `agent_os`
  `PolicyDocument` model that requires a singular `condition:` and rejects the
  `escalate` action, so a human-in-the-loop policy that lints clean and is valid
  at runtime would otherwise fail its own gate. The wired exemplar, wiring
  snippet, policy-template headers, and the `AGT-005` recipe are updated to
  match, pinned by a govern regression test.


  1.6.2). Step 1 told the agent to *copy* a `references/scaffold/` directory that
  the repo never shipped. The modern flow **generates** the `azd` skeleton
  (`azure.yaml`, `agent.yaml`, vendored `infra/`) via the pinned `azd ai agent`
  extension — exactly as the Phase 5 header and `references/upstream-pin.md`
  already describe. Reworded Step 1 to attribute generation to the extension and
  reframed the tree as the generated + Phase 2 layout (no behaviour change).

- **Added an MCP supply-chain gate** across `threadlight-production-ready`
  (0.6.0) and `threadlight-cicd` (0.3.0). The production-readiness assessor now
  discovers MCP servers/tools declared in a repo, writes an `mcp-sbom.json`
  sidecar, and scores four new supply-chain findings — servers pinned to a
  version/digest (`SUP-010`), resolvable from a known registry (`SUP-011`),
  tracked in a committed `mcp-lock.json` free of undocumented server/tool drift
  (`SUP-012`), and free of inline credentials (`SUP-013`). The CI/CD generator
  gains a `--mcp-gate soft|hard` knob that adds a post-deploy gate enforcing the
  SBOM. Remediation points at `foundry-toolbox`, Key Vault, and ACR. `plugin.json`
  and `.github/plugin/marketplace.json` bump to `1.7.0` with MCP keywords.

- **Surfaced `threadlight-router-bench` as the Improve leg on the front door
  and refreshed the plugin manifests.** The README hero now counts **16 pipeline
  skills + the `threadlight-auto` orchestrator (17 total)**, adds a router-bench
  row to the leg table and the **Improve** branch to the pipeline flow diagram;
  `plugin.json` and `.github/plugin/marketplace.json` bump to `1.6.0` with the
  matching count and router-bench keywords (`router-bench`, `self-improvement`,
  `learnings-digest`, `ci-failure-taxonomy`, `model-router-cost`).
- **Added "See also — official Azure Skills" cross-references** to
  `threadlight-deploy`, `-consumption-iq`, `-evals`, `-govern`,
  `-production-ready`, and `-cicd` (PATCH bumps). Each points at the canonical
  Microsoft Azure Skills the leg leverages — `microsoft-foundry`,
  `azure-reliability`, `azure-rbac`, `entra-agent-id`, `entra-app-registration`,
  `azure-cost` — as further reading, not a dependency, so the pipeline stays a
  thin, opinionated path *over* the platform rather than a re-implementation of
  it.

### Fixed

- **Nine stdlib-only test suites were never executed in CI.** They are named
  `test_*.py` but expose `t_*` functions and a `main()` instead of the `test_*`
  functions pytest collects, so pytest imported them, collected zero, and the
  run stayed green — 56 assertions in `threadlight-production-ready` never ran.
  Three of those suites were red and a fourth was passing for the wrong reason:
  `test_gate_preview.py` asserted "exit 2 means the must-fix hard gate fired",
  but the CLI was exiting 2 earlier from the stale-safe-check pre-flight, so the
  gate itself was untested and the committed exemplar had silently drifted out
  of sync with the current finding text. A new `scripts/ci/run-standalone-tests.py`
  now **discovers** every `skills/*/tests/test_*.py` that pytest cannot collect
  and runs it directly, so the next stdlib-only suite someone adds is picked up
  automatically rather than going quietly unwatched. It replaces the single
  hard-coded orchestrator invocation in the workflow.
- **CI no longer masks failures in two suites.** The `threadlight-production-ready`
  and `threadlight-auto` steps carried `continue-on-error: true` to tolerate the
  known stale-fixture e2e failures. Those failures are fixed, so both steps
  hard-gate again.
- **Tests no longer mutate committed fixtures.** Four suites pointed `--root` at
  `references/fixtures/<name>/`, so each run rewrote that fixture's
  `production-readiness-manifest.json` / `-report.md` and appended a row to
  `production-readiness-trend.csv` — a clean checkout went dirty just by running
  the suite, and the exemplars drifted outside of any deliberate refresh. A
  shared `tests/fixture_workdir.py` helper copies the fixture to a temp dir and
  restamps the safe-check `checked_at`, so runs are hermetic and
  time-independent. Freshness coverage is unaffected: the gate is still asserted
  directly in `test_evidence_freshness.py` and still exercised on the default CLI
  path by `test_end_to_end.py`.
- **Retired govern verdict in a `threadlight-router-bench` fixture.**
  `references/fixtures/legs/govern-manifest.json` carried `"verdict": "not-wired"`,
  which left the vocabulary when governance was realigned to the real Agent
  Governance Toolkit model. The fixture has three `must-fix` capabilities, so the
  value `govern_check.manifest()` actually emits is `ungoverned`. Router-bench
  treats the verdict as an opaque passthrough string, so no scoring or harvest
  behaviour changes.

- **Three stale test assertions that made the suite fail on a clean checkout**
  (test-only; no product behaviour, schema, or exit code changed).
  1. `threadlight-auto/tests/test_e2e_control_plane.py` asserted the govern
     verdict was `wired` or `partial`. The govern vocabulary was renamed
     `wired` → `governed` when governance was realigned to the real Agent
     Governance Toolkit model, and this assertion was missed; the authoritative
     set emitted by `govern_check.py` is `ungoverned` / `partial` / `governed`.
  2. `threadlight-production-ready/tests/test_end_to_end.py` copied a fixture
     `postdeploy-manifest.json` carrying a hard-coded `checked_at`, so the run
     began failing roughly 24 h after the fixture was committed — the
     safe-check freshness pre-flight (`SystemExit(2)` past `--freshness-hours`,
     default 24) was doing exactly its job. The fixture, not the gate, was
     wrong: the test now rewrites `checked_at` to *now* in its temp workdir, so
     it stays time-independent **and** still exercises the real default CLI
     path rather than escaping via `--accept-stale-safe-check`.
  3. The same e2e pinned `manifest["version"] == "0.4.0"`, five releases behind
     the script's `VERSION`. It was masked by the freshness exit above and
     surfaced once (2) was fixed. The assertion now reads `VERSION` from
     `production_ready.py` so a routine version bump can no longer break it.

- **Hardened the `threadlight-production-ready` readiness scorecard against
  modern ARM shapes** (0.8.0 → 0.8.1). The compiled-ARM walker (`BicepGraph`)
  assumed the top-level `resources` was always a list, so it crashed on
  **symbolic-name ARM** (`languageVersion 2.0` — the current azd/Bicep default,
  where `resources` is a `{symbolicName: object}` map), aborting the whole
  assessment before any pillar ran. `_walk` now accepts both the map and the
  list shape (and nested-template maps). The model-lifecycle static check
  (MDL-001) also crashed when a deployment's `model` / `version` was supplied via
  an ARM parameter or copy-loop expression (an expression *string* rather than an
  object); it now classifies those as `not-verified` ("verified at deploy" by the
  live MDL-101 check) rather than crashing or raising a false must-fix. It also
  no longer silently passes a model whose `version` is itself a parameter
  expression (now `not-verified`), and a genuinely absent model stays a
  `must-fix`. Finally, a per-pillar resilience guard makes any pillar whose
  static analyzer raises on an unforeseen ARM shape **fail closed**: its tier-0
  findings degrade to a **visible** gate-blocking `must-fix` (carrying the
  error) with an stderr warning, so the run always completes but the hard
  go-live gate keeps blocking until it is resolved — it never silently relaxes
  the gate. Sixteen new tests pin the map/list walk, the param-aware model
  check, and the fail-closed guard.
- **Corrected three stale companion pointers in `threadlight-deploy`** — the
  hosted-agent fallback now names the `foundry-hosted-agents` companion, and the
  `pyproject.toml` / `Dockerfile` steps point at the inline templates directly
  below them instead of a `references/` path that ships no such file.
- **Corrected stale `.github/plugin/marketplace.json` metadata** — the
  marketplace + plugin `description` said "9 Copilot skills" and `version`
  `1.0.0`; both now reflect the current 16 pipeline skills + `threadlight-auto`
  orchestrator (17 total) at plugin `1.6.0`, matching `plugin.json` and the
  README.
- **Fixed the CI/CD deploy-gate verdict check in `threadlight-cicd`** (0.3.0 →
  0.3.1). The generated GitHub Actions and Azure DevOps pipelines gated on
  eval / red-team verdict strings (`pass` / `passed` / `ok`) that the assessors
  never emit, so a clean run could still fail the gate. The gates now match the
  real enums — eval `comprehensive` / `partial` and red-team `hardened` /
  `partial` (i.e. no `must-fix`) both pass — with tests that extract and execute
  the embedded gate script against real verdict values.
- **Fixed the `threadlight-safe-check` invocation across the skills** (1.1.0 →
  1.1.1). Docs and sibling skills called `python -m threadlight.safe_check`, but
  the script is vendored into the pilot repo as `tests/safe_check.py` (there is
  no importable `threadlight` package), so the module form always raised
  `ModuleNotFoundError`. Normalised every call site to
  `python3 tests/safe_check.py` and removed a documented `--strict` flag the CLI
  never defined.
- **Fixed a contradictory Dockerfile base image in `threadlight-deploy`** (1.6.2
  → 1.6.3). The readiness checklist told operators to build the agent and bot
  images `FROM python:3.12-slim`, directly against the same skill's mandate to
  use `mcr.microsoft.com/oryx/python:3.12` (Docker Hub's unauthenticated pull
  limits break ACR Tasks builds). Both checklist rows now match the mandate.
- **Fixed `threadlight-production-ready --remediate <id>`** so it can reach every
  finding's recipe (0.6.0 → 0.6.1). The flag read only the legacy
  `remediation-recipes.yaml` (~12 IDs), leaving the 70+ per-file recipes under
  `references/remediation-recipes/{ID}.md` — the set the apply-plan machinery
  already uses — unreachable. `--remediate` now falls back to the per-file
  catalog when an ID is absent from the yaml, and the previously un-collected
  renderer test file is bridged into `pytest`.
- **Refreshed the `THREADLIGHT.md` skill inventory.** The engineering reference
  still said "sixteen" skills and omitted `threadlight-router-bench` from both its
  skill list and flow table. It now lists all seventeen skills (16 pipeline + the
  `threadlight-auto` orchestrator) and documents the router-bench IMPROVE leg,
  matching the README and marketplace metadata.

### Removed

- **Purged four committed `.pyc` bytecode files** from the `threadlight-local-test`
  quickstart `__pycache__/`. They were tracked despite the existing `__pycache__/`
  `.gitignore` rule (they were committed before it landed); Python regenerates them
  on import.

### Added

- **GitHub cloud sandbox docs.** Documented running the skills in an ephemeral,
  GitHub-hosted **cloud sandbox** (`copilot --cloud`, public preview) now that the
  org has enabled it. README gains an "In a GitHub cloud sandbox" subsection
  (launch, marketplace wiring since sandboxes ignore `.devcontainer/`, inherited
  cloud-agent policy + host allow-list, and the preview/usage-billed caveats); the
  experience site adds a "GitHub cloud sandbox" column to the private-env test
  comparison in [`docs/customize.html`](docs/customize.html) and a zero-install
  "try it first" callout to [`docs/workbook.html`](docs/workbook.html).
- **Dev Container + GitHub Codespaces quickstart.** New
  [`.devcontainer/`](.devcontainer/) (thin `base:ubuntu` image + `github-cli`
  feature) installs GitHub Copilot CLI and wires all 16 threadlight skills from
  the local checkout on create, so a Codespace boots ready to explore the
  pipeline — `copilot` → `/login` → prompt. Consumer-focused: no Python/Node
  test toolchain and no Azure deploy tooling (`azd`/`az`/`bicep`/Docker); the
  deploy and production legs still need a full local/VNet environment. README
  gains an "Open in Codespaces" badge, the marketplace-install alternative, and
  an honest limitations note (auth, workiq/MCP, deploy tooling).
- **Executable Responsible-AI-for-Foundry control plane — `threadlight-evals`,
  `threadlight-redteam`, `threadlight-govern` v0.1.0 (plugin 1.5.0).** Closes
  the gap where `path2production` *scored* its control-plane legs but never
  *ran* them. The pipeline now operationalizes the Microsoft RAI-for-Foundry
  loop — **Design → Build/Deploy → Discover → Protect → Govern → Improve** —
  with three new first-class legs wired into the spine and verified by
  `production-ready`:
  - **NEW skill: [`skills/threadlight-evals/`](skills/threadlight-evals/SKILL.md)**
    — the **Discover** evals leg. Offline batch quality evals (delegates
    invoke+score to `foundry-evals`), **online / continuous evaluation** on
    live threads (Foundry `create_agent_evaluation` → App Insights, with
    reasoning), and an **A/B champion–challenger** comparison gate before a
    model/prompt swap. Emits `specs/evals-manifest.json` consumed by
    `production-ready` pillar 6 (EVAL-001..004). 10 stdlib tests.
  - **NEW skill: [`skills/threadlight-redteam/`](skills/threadlight-redteam/SKILL.md)**
    — the **Discover** safety leg. Runs the **AI Red Teaming Agent**
    (PyRIT-based) adversarial scan for jailbreak / prompt-injection /
    data-exfiltration / harmful-content, emits `docs/redteam-report.md` +
    `specs/redteam-manifest.json`, and maps attack-success-rate to
    `production-ready` pillar 7 findings **SAFE-101..106**. Replaces the old
    static "is a jailbreak shield declared?" check with an actual scan. 10
    stdlib tests + 3 remediation recipes (SAFE-101/102/103).
  - **NEW skill: [`skills/threadlight-govern/`](skills/threadlight-govern/SKILL.md)**
    — the **Protect** leg. Wraps `foundry-agt`: scaffolds/validates the
    agent-runtime governance policy artefact, verifies in-process governance
    middleware at the container boundary, and emits a committed verifier
    report + `specs/govern-manifest.json`. Produces the artefacts
    `production-ready` pillar 2 (AGT-001..005) and pillar 7 (RAI-002/003) look
    for. 12 stdlib tests.
  - **`production-ready` flip.** Pillars 2/6/7 move from "remediate → go run
    X" to "**verify the leg ran + artefact fresh**" when the govern/evals/
    red-team manifest is present and within the 90-day window; they fall back
    to the legacy heuristics when a manifest is absent or stale.
    `_load_leg_manifest`/`_leg_cap_status` helpers added (never raise); new
    SAFE-101..106 catalog entries + a `_check_redteam_static` finding mapper.
    Backward-compatible — existing fixtures (no manifests) keep unchanged
    finding sets.
  - **Spine wiring.** `threadlight-auto` gains three resumable stages
    (`evals`, `redteam`, `govern`) after `invoke`, each gated on a fresh
    `specs/*-manifest.json` (missing/stale-24h → run, fresh → skip) so a
    re-deploy upstream cascades a fresh evaluation / scan / governance pass.
    `orchestrator.py` (STAGES + `_check_leg_manifest` probe), `state-schema.md`,
    and the auto `SKILL.md` Resumption + Sub-stages tables updated.
  - **Docs:** `README.md` (now **fifteen pipeline skills + one orchestrator,
    16 total**, skills table, Discover/Protect pipeline-flow + RAI operating
    loop), `THREADLIGHT.md` (sixteen-skill count, alphabetical list, three
    new entry-skill picker rows + chain sections 9/10/11, production-ready →
    12 / cicd → 13 / customize → 14), and
    `docs/IDEA-TO-PRODUCTION-WORKBOOK.md` (arc diagram + steps 8/8a/8b)
    updated. `plugin.json` bumped 1.4.0 → 1.5.0 with new keywords.
  - **CI:** `.github/workflows/python-pytest.yml` runs the three new skills'
    stdlib test suites as hard-fail steps (deterministic, secret-free, no
    network).
  - **`threadlight-cicd` eval + red-team gate (F6, v0.2.0).** The generated
    production pipelines now run the two Discover legs as post-deploy gates —
    `eval-gate` + `red-team-gate` jobs (GitHub Actions, `needs: deploy`, OIDC)
    and `eval_gate` + `red_team_gate` stages (Azure DevOps, `dependsOn: deploy`,
    WIF) — each enforcing the leg's `specs/{evals,redteam}-manifest.json`
    verdict. New `--eval-gate soft|hard` flag: **soft** (default) is warn-only
    so a first onboarding isn't wedged before a baseline manifest exists;
    **hard** blocks on a missing or non-pass verdict. Secret-free (OIDC + WIF
    only). 9 stdlib tests; full cicd suite 44 passing.
  - **`production-ready` outcome-KPI scorecard (F7).** Report § 8 ("Outcome KPI
    scorecard") now joins the three signals CAF asks teams to measure as a real
    outcome — eval pass-rate (`specs/evals-manifest.json`), cost-per-interaction
    (`specs/cost-manifest.json`), and live traces (foundry-observability
    wiring) — plus the declared baselines (latency / cost-per-interaction /
    success-rate) and whether a deviation alert is wired. Scored as
    **KPI-001..003** (should-fix, tier-0) under pillar 5 (observability), where
    CAF's agent-observability triad places baselines + deviation alerts.
    `_kpi_signals` join helper + `_check_kpi_static` (never raise); the
    `kpi_scorecard` block is stashed into the JSON manifest. 11 stdlib tests +
    a `KPI-002` deviation-alert remediation recipe.
  - **Deferred (truthful):** the P2 `threadlight-optimize` eval-driven
    optimization loop + central eval-catalog conventions are planned as
    fast-follow commits.
- **`threadlight-consumption-iq` v0.3.0 — pre-sales phased estimate mode
  (plugin 1.5.0).** Extends the post-deploy SKU-diff projector with the
  **pre-sales / pre-deploy** front-end it explicitly lacked: estimate Azure
  consumption for a workload that **isn't deployed yet**, across the customer's
  adoption ramp (POC → expansion → business-wide). **Cost-estimation only — no
  customer/CX specifics; a generic pilot throughout.**
  - **Phased rollout** — a new `rollout_profile{}` (`references/rollout-profile-schema.md`)
    models N phases, each its own `load_profile{}` + hardening `posture`
    (`demo` | `production` | `production-hardened`). New `scripts/rollout.py`,
    `scripts/estimate.py` orchestrator, `estimate` CLI subcommand +
    `run --all --pre-sales`.
  - **Production-hardening / estate delta** — `scripts/hardening.py` +
    `references/hardening-delta-catalog.json` add the SKUs that appear at
    production scale (Front Door + WAF, Private Endpoints, Defender, Sentinel,
    DDoS, multi-region DR, non-prod estate) as a labelled **delta**, with
    `shared_platform_billed` honesty on estate-amortised items.
  - **Observability ingestion projector** — `scripts/projectors/observability.py`
    sizes Log Analytics / App Insights GenAI-OTel ingestion (the frequently
    top-3, frequently-forgotten line), wired into the standard projector
    dispatch so the post-deploy path benefits too.
  - **EA/MCA discount multiplier** — `scripts/discount.py` applies an optional
    `--discount`/`--discount-basis` multiplier; retail is always preserved
    alongside, with a caveat that it's a planning **estimate, not a quote**.
  - **Shareable seller one-pager** — `scripts/onepager.py` +
    `references/onepager-template.html` render an HTML (best-effort PDF)
    leave-behind with estimate-framing, internal-vs-customer classification
    (a "do not share" strip + seller talk-track on the internal variant), and
    the PayGo-vs-PTU-as-SLA narrative.
  - **Manifest schema 1.1** — additive (`pre_sales`, `phases[]`, `discount{}`,
    `totals.*` — including a `monthly_cost_hardening_shared_usd` breakout of the
    estate-amortised portion — mirror the current phase **exactly**, even under
    a discount) so `threadlight-production-ready` COST-005/006 still read a
    number. New `references/cost-estimate-manifest-schema.md`.
  - **Repo-free, per-phase topology** — a rollout profile may declare its own
    `resources[]` (top-level and/or per-phase), so an estimate runs with **no
    Bicep / `azd` discovery** and the topology can *evolve* across phases — the
    real land-and-expand SKU step (AI Search Basic → S1 → S2). The CLI only
    falls back to repo discovery when no topology is declared.
  - **SKILL.md discipline** — new "Pre-sales phased estimate mode" section with
    an **estimate-framing** rationalization table + red-flags list and an
    **internal/customer classification** rule, asserted by
    `tests/test_skill_discipline.py`.
  - **Fail-fast guardrails** — `retail` basis can't carry a real discount; a
    `1.0` multiplier is a no-op for any basis; an out-of-range/invalid discount
    exits 4 (not an uncaught traceback). The seller one-pager carries the
    estate-billed caveat through to the forwarded artefact.
  - **Tests:** +100 unit/golden/discipline tests (rollout, observability,
    hardening, discount, one-pager, emitter, estimate, CLI, two e2e golden
    fixtures, skill-discipline, no-customer/no-secrets denylist); new
    `references/fixtures/sample-presales-rollout/` and
    `references/fixtures/sample-presales-topology-rollout/` golden fixtures.

- **`threadlight-customize` v0.1.0 — fork-and-customize final leg (plugin
  1.4.0).** Closes the last unstated assumption in the pipeline: that an SE
  can stand Threadlight up **inside one specific customer's environment** and
  adapt its production onboarding. We deliberately ship **instructions, not
  automation** — per-customer prod onboarding is too high-variance to encode,
  so the deliverables are fill-in workbooks + runbooks, informed by a real
  large-European-telco AI pilot (anonymized).
  - **NEW skill: [`skills/threadlight-customize/`](skills/threadlight-customize/SKILL.md)**
    — a four-move meta-skill after `threadlight-cicd`: **Move 1 intake gate**
    (a `customer-profile.md.tmpl` workbook capturing customer documents,
    environment setup, requirements, and mandated template/starter code);
    **Move 2 customization map** (classifies every Threadlight skill as
    customer-agnostic *keep* vs needs-per-customer *override*, with the
    **production-onboarding leg flagged priority** — `deploy`, `safe-check`,
    `cicd`, `production-ready`); **Move 3 test-in-customer-env runbook** for
    fully-private VNet envs (**Azure ML compute instance + VS Code Remote**
    recommended, **GitHub Codespaces** quick-box, plus a private-VNet
    pre-flight reachability checklist); **Move 4 non-coverage boundary** +
    decision log that keeps expectations honest.
  - **Fork mechanics: [`references/fork-runbook.md`](skills/threadlight-customize/references/fork-runbook.md)**
    — fork the plugin, **pin upstream**, and keep customer changes in an
    **overlay** (not in-place forks of skill files) so upstream Threadlight
    updates still merge.
  - **Anonymized field notes** — the telco-pilot learnings ship under
    *"a large European telco AI pilot"*, never naming the customer (public
    MIT repo); enforced by `tests/test_no_secrets_in_templates.py` (secret
    literals **and** a customer-name denylist).
  - **CI:** `.github/workflows/python-pytest.yml` runs the new skill's
    instructions-only test suite (version + structure + no-secrets) as a
    hard-fail step (deterministic, secret-free, no network).
  - **Docs:** `README.md` (now **twelve pipeline skills + one orchestrator,
    13 total**, skills table, pipeline-flow + manual-handoff note) and
    `THREADLIGHT.md` (new chain section 11 + entry-skill picker row +
    thirteen-skill count) updated. `threadlight-auto` deliberately does
    **not** drive this skill — like `cicd`, it's a manual handoff leg.


  skill (plugin 1.3.0).** Closes the biggest unstated assumption in the
  production leg: that the coding agent can run `azd up` with broad rights.
  Real customer prod environments deploy through a **CI/CD pipeline**, under
  a **federated identity** with **scoped RBAC**, often from **private-VNet
  runners**. The new skill generates that pipeline plus the env-setup
  runbooks the customer's platform team runs.
  - **NEW skill: [`skills/threadlight-cicd/`](skills/threadlight-cicd/SKILL.md)**
    — opens with an **onboarding-path decision gate** (is a central platform
    env required? already deployed?) that resolves to one of three paths:
    `standalone`, `spoke-onboard` (consume an existing hub via an Access
    Contract → `citadel-spoke-onboarding`), or `hub-deploy-then-spoke`
    (stand the hub up on the **separate** central track → `citadel-hub-deploy`,
    then onboard). The resolved path is written to an auditable
    `onboarding-path.json`.
  - **Generates `.github/workflows/azd-deploy-prod.yml` (GitHub OIDC) or
    `azure-pipelines.yml` (Azure DevOps Workload Identity Federation)** plus
    `docs/threadlight-cicd/env-setup/` runbooks + `.sh` scripts — `01` UAMI +
    federated credentials, `02` least-privilege RBAC (scoped to the
    target/spoke RG only), `03` private-VNet runners (managed **and**
    self-hosted) — and a `central-platform-boundary.md`. Generation is
    **deterministic, offline, and secret-free** (OIDC/WIF only; no
    `AZURE_CREDENTIALS`, client secret, or PAT ever emitted — enforced by the
    test suite).
  - **Parallel-track boundary (the must-tell).** The pilot pipeline is a
    **separate repo/pipeline** from central-platform deployment. It deploys
    **only** use-case resources into the spoke/target RG and **must never**
    deploy or modify the Citadel hub, shared APIM, shared networking, or
    platform Key Vault — those are owned by `citadel-hub-deploy` (awesome-gbb).
    Documented in `SKILL.md`, the generated boundary doc, and `THREADLIGHT.md`.
  - **`threadlight-production-ready`** — Phase 3 (`--scaffold-cicd`) keeps its
    *basic* GitHub-Actions-only scaffold for backward-compat but now
    **delegates** to `threadlight-cicd` as the authoritative/expanded home
    (stderr pointer after the scaffold write, SKILL.md Phase 3 pointer, and a
    new **section G** in `references/handoff-checklist.md`: "The production
    deploy path exists (CI/CD)"). No behavior change — existing tests stay
    green.
  - **CI:** `.github/workflows/python-pytest.yml` runs the new skill's 35
    tests as a hard-fail step (deterministic, secret-free, no network).
  - **Hardening (pre-merge adversarial review).** Two adverse passes (security
    review + a fresh-agent apply-test against a private-VNet bank scenario)
    drove fixes now pinned by tests: (1) **RBAC** — the deploy identity also
    gets *Role Based Access Control Administrator* at the **same target-RG
    scope** so keyless Foundry `azd provision` can perform
    `roleAssignments/write` (Contributor alone → `AuthorizationFailed`);
    (2) **azd env seeding** — pipelines run `azd env new ... || true` before
    `provision` so a clean CI checkout doesn't abort; (3) **ADO** now uses
    **separate** provision and deploy `AzureCLI@2` tasks (matches the
    checklist) and reuses the az session (`auth.useAzCliAuth`); (4) **GitHub**
    drops the redundant `azd auth login` token exchange; (5) **path-aware
    boundary doc** — on the spoke-onboard path it explicitly says *do not run
    `citadel-hub-deploy`* and surfaces the hub coordinates + Access Contract
    product (`--hub-sub` / `--hub-apim-id` / `--access-contract-product`);
    (6) **private-runner runbook** now spells out Managed DevOps Pool / subnet
    delegation / egress / private-DNS prerequisites and adds `--ado-pool-name`;
    (7) **RBAC runbook** ensures the target RG exists first.
  - **Docs:** `README.md` (now **eleven pipeline skills + one orchestrator**,
    skills table, pipeline-flow note) and `THREADLIGHT.md` (new chain
    section 10 + entry-skill picker row + twelve-skill count) updated.
    `threadlight-auto` deliberately does **not** drive this skill — it's a
    manual handoff step, not part of the pilot-driver state machine.

- **Kratos-export bridge (issue #39)** — Threadlight skills now compose
  cleanly on a **Kratos-exported agent project** (`<use-case>-foundry-agent.zip`:
  `src/hosted-agent/` + `use-cases/<x>/` + trimmed `infra/`), so an SE can
  `azd up` the export and then layer in production-hardening skills without a
  rewrite. Additive — the existing `threadlight-design`-driven flow is unchanged.
  - **NEW doc: [`docs/KRATOS-BRIDGE.md`](docs/KRATOS-BRIDGE.md)** — canonical
    bridge reference: export shape, detection signal (`src/hosted-agent/` +
    `use-cases/<x>/`), the **skills-root convention** (auto-detect
    `use-cases/<x>/skills/` vs `src/agent/skills/`, `--skills-root` override —
    no symlinks, option (b)), the 3-command deploy, what's intentionally trimmed
    (APIM / multi-tenant FE / `evals/`), and the TL-skill invocation order.
  - **`threadlight-deploy` v1.6.0** — detects Kratos-export mode and
    **skips Phase 2 generation** (Dockerfile / `main.py` / `azure.yaml` already
    shipped); enrich/validate only. NEW
    [`references/kratos-export-mode.md`](skills/threadlight-deploy/references/kratos-export-mode.md)
    with the do-NOT-regenerate list, skills-root resolution, and **one-command
    `evals/` backfill** (Kratos's exporter excludes `evals/` per `_SKIP_DIRS`;
    running still delegates to `foundry-evals`).
  - **`threadlight-safe-check` v1.1.0** — recognizes the Kratos-export shape as a
    valid input without `specs/manifest.json` (derives `expected_resource_types`
    from the export's own `infra/` + `azure.yaml`); trimmed infra (no APIM /
    multi-tenant FE) is intentional, never a "missing module" finding.
  - **`threadlight-production-ready`** (v0.5.0, additive — `v0.6.0` is reserved
    for the deferred milestone) — Kratos-export mode: framing wizard supplies
    SPEC § 12 when there is no SPEC (no exit 2); trimmed infra scored
    `not-applicable` (informational), not `must-fix`, so the scorecard is real
    uplift items rather than a wall of findings.
  - **`threadlight-consumption-iq` v0.2.0** — discovers resources from the
    export's `infra/` + `azd env` (no SPEC manifest), tolerates Kratos resource
    naming (match by ARM type), and persists `load_profile{}` to
    `use-cases/<x>/load-profile.yml`.
  - **`threadlight-hitl-patterns` v1.1.0**, **`threadlight-event-triggers`
    v1.1.0**, **`threadlight-workspace-ui` v1.1.0** — scaffold next to the
    existing `use-cases/<x>/skills/` via the skills-root convention; take their
    contract from the operator / `SYSTEM_PROMPT.md` when there is no SPEC.
  - **`threadlight-local-test` v1.3.0** — Pattern 0 boots a Kratos export
    (skills from `use-cases/<x>/skills/`, seed from `mocks/`).
  - **`threadlight-auto` v1.1.0** — NEW "start from Kratos export" entry path:
    skips Design, runs deploy in enrich-only mode, then safe-check → cost →
    invoke → production-ready.
  - **`threadlight-design`** — docs-only note: it is the from-scratch path; the
    Kratos-export path bypasses it (no behavioral change).

- **NEW skill: `threadlight-consumption-iq` v0.1.0** — post-deploy
  Azure cost projection + SKU-diff recommender. Walks Bicep + `azd env`,
  reads SPEC § 12 `load_profile{}` (wizard writes it back if absent),
  hits the Azure Retail Prices API for each deployed SKU + 2–3
  alternatives per resource, emits `docs/cost-projection.md` (human) +
  `specs/cost-manifest.json` (machine).
  - **v0.1.0 is the first feature-complete release.** Full
    `SKILL.md`, CLI dispatcher (`scripts/consumption_iq.py` with
    `discover`, `load-profile`, `price`, `project`, `recommend`, `emit`,
    `run --all`), full implementations of:
    - `discover.py` — `az bicep build` + ARM walker + 7 per-kind
      extractors + `az resource list` cross-check + drift warnings
      against `deployment_manifest.expected_resource_types[]`.
    - `load_profile_wizard.py` — hand-rolled YAML parser (no pyyaml
      dep), workload_class-keyed defaults, idempotent on complete SPEC,
      back-fills SPEC § 12 markdown.
    - `pricing_client.py` — public Azure Retail Prices API
      (`prices.azure.com`) via urllib + 24h cache + 7-resource fixture
      fallback (AOAI populated; others empty skeletons ready for
      live-fetch).
    - 7 projectors (AOAI, Foundry hosted-agent, ACA, Cosmos NoSQL,
      Storage, APIM, AI Search) implementing the formulas in
      `references/consumption-formulas.md`.
    - `recommender.py` — constraint scoring + ranking by savings desc,
      honors `pinned_region` and `min_redundancy` (with
      `REDUNDANCY_RANK` ordering: none/lrs < zrs < grs < gzrs).
    - `emitter.py` — both `_build_manifest` (strict v1 schema) and
      `_render_markdown` (totals table + mermaid pie + recommendations
      table with priority badges + per-resource breakdown).
  - **Test suite: 121 passing tests** across 11 test files
    (`test_scaffold`, `test_recommender`, `test_emitter`,
    `test_discover`, `test_load_profile`, `test_pricing_client`,
    `test_projector_{aoai,foundry,aca,cosmos,storage,apim,ai_search}`).
  - **Stdlib only.** No new repo dependencies. `az bicep` CLI is a hard
    prereq (consistent with `threadlight-production-ready` v0.3.0).
- Plugin manifest bumped to **1.2.0** with new keywords:
  `consumption-iq`, `cost-projection`, `sku-recommendation`,
  `azure-retail-pricing`, `load-profile`.
- README updated: skill table (10 pipeline skills + 1 orchestrator = 11
  total), pipeline diagram now inserts `consumption-iq` between
  `safe-check` and `foundry-evals`.
- **CI: `.github/workflows/python-pytest.yml`** — lightweight pytest
  gate on every PR + push to main. Runs `threadlight-consumption-iq`
  (125 tests, hard-fail), `threadlight-production-ready` and
  `threadlight-auto` (continue-on-error to tolerate the 2 pre-existing
  stale-safe-check failures while keeping visibility). Complements the
  expensive `threadlight-e2e-foundry.yml` (workflow_dispatch only).
  Doc at `docs/ci/python-pytest.md`.
- **Golden e2e fixture** at
  `skills/threadlight-consumption-iq/references/fixtures/sample-pilot-consumption/expected/`
  — `cost-manifest.json` + `cost-projection.md` populated with
  deterministic numbers from a mock pricing client (`generated_at`
  pinned). Drift-detected by `tests/test_e2e.py`. To regenerate after
  an intentional change:
  `CONSUMPTION_IQ_REGENERATE_GOLDEN=1 python3 -m pytest
  skills/threadlight-consumption-iq/tests/test_e2e.py -v`.
- **Defensive fix in emitter**: per-resource breakdown table now
  renders `"N/A"` instead of crashing when an alternative has
  `monthly_cost_usd: None` (e.g. AOAI's sentinel alternative when the
  Retail Prices API and fixture both miss the current SKU). Sort order
  pushes None-cost alternatives to the bottom of the table.

### Fixed

- **`threadlight-consumption-iq` — pre-sales reference-repo mode crashed over
  real repos using the canonical Bicep `cpu: json('x')` ACA idiom.** Every azd
  Container-Apps template declares container CPU as `cpu: json('0.5')`, which
  `az bicep build --stdout` renders as the ARM expression string
  `"[json('0.5')]"`. Discovery passed that string straight through as `vcpu`,
  and the ACA projector then did arithmetic on it (`str * int` → `str - int`)
  and died with an uncaught `TypeError` the moment a phased estimate ran in
  reference-repo / expansion mode against an undeployed real repo. Now
  `discover._parse_vcpu` resolves the `json('x')` idiom (and plain numeric
  strings) to a float, and `projectors/aca.py` defensively coerces `vcpu` /
  `memory_gib` with a safe fallback so any stray non-numeric value falls back to
  the 0.5 vCPU / 1.0 GiB default instead of crashing. +5 tests (discover idiom
  resolution + `_parse_vcpu` unit table; projector string/unresolved/None
  coercion). Surfaced by a real-repo smoke of the hardened pre-sales path.

- **`threadlight-consumption-iq` — four robustness/accuracy fixes from a final
  adverse review of the pre-sales mode.**
  - **Discovered Consumption ACA was mis-costed as flat Dedicated.** Discovery
    emits the tier lower-cased (`"consumption"`) but the projector compared
    `tier == "Consumption"`, so a discovered Consumption Container App fell
    through to the flat Dedicated branch (`0.20 × 730 = $146/mo`) instead of the
    free-grant usage-based formula — inflating every reference-repo estimate.
    The tier check is now case-insensitive.
  - **Parameterized replica bounds crashed the projector.** Real Bicep
    parameterizes `minReplicas`/`maxReplicas`, which render as ARM expression
    strings; discovery passed them through raw and the projector's
    `max()`/`math.ceil` arithmetic raised an uncaught `TypeError` (exit 1,
    breaking the 2/3/4 exit contract). Discovery now resolves replica values to
    ints (with int fallback for unresolvable `parameters()` refs), the projector
    defensively int-coerces replica bounds, and declared-topology numeric
    `current_sku.extra` fields are type-checked at load time (→ exit 4).
  - **Negative/non-numeric load fields produced negative totals.** The
    rollout JSON/YAML path bypassed the wizard's `>= 0` guard, so a
    hand-authored `peak_requests_per_second: -5` yielded a negative monthly
    total. `validate_rollout_profile` now rejects non-numeric or negative
    required load fields (→ exit 4).
  - **Partial per-phase topology silently projected a $0-compute phase.** When
    one phase declared `resources` (globally skipping discovery) but another
    omitted them with no top-level fallback, that phase resolved to an empty
    topology and silently showed $0 compute. It is now rejected fail-fast
    (→ exit 4). +11 tests; full consumption-iq suite 241 → 252.

### Pending for v0.2

- Live-pricing population for the 6 non-AOAI resource-kind fixtures
  (currently empty skeletons; projectors fall back to hardcoded matrix).
- Cosmos failover / multi-write redundancy modelling beyond v1 single-write.
- Storage egress-tier math (currently treats first 100 GB free; v2
  tiered pricing).
- AOAI projector should surface a `should-fix` finding (instead of $0)
  when current-SKU pricing is unavailable, so operators don't see the
  resource as "free" in the report.

### Changed

- **`threadlight-design` v1.10.0 — Fast-PoC scoped to basic scenarios +
  mode-selection triage**: Fast-PoC is no longer a blanket default. The skill now runs a
  **complexity triage** before locking a mode — a scenario is "basic"
  (Fast-PoC OK) only when it is read-only/trivially-reversible, stateless or
  session-based, agent-shaped, free of heavy compliance weight, narrow-surface,
  and not facing SME review. If any non-basic signal is present (regulated
  domain, consequential actions, case lifecycle, multi-phase workflow), the
  skill asks **one triage question** naming the signal and defaults to Full
  mode (Step 1.5) so the extra round improves the outcome; the user can still
  force Fast-PoC. Docs updated to match: `THREADLIGHT.md` mode summary +
  quick-ref, and `docs/WORKSHOP-1H-QUICKSTART.md` basic-scenario note.
- **`threadlight-production-ready` COST-005 tightened**: previously checked
  only `docs/cost-projection.md` existence. Now requires ALL of:
  `docs/cost-projection.md` present AND `specs/cost-manifest.json` present
  with `schema_version >= "1.0"` AND `generated_at` within 30 days of the
  latest deploy timestamp (`AZURE_LAST_DEPLOY_AT` from `azd env`, or current
  time if absent). Status when any condition is missing: `should-fix`.
- **`threadlight-auto` new `cost-projection` phase**: inserted between
  `safe_check` and `invoke`. Runs
  `threadlight-consumption-iq scripts/consumption_iq.py run --all`. Exit 4
  (load profile incomplete) surfaces a wizard prompt and sets
  `cost-projection: needs-wizard` in state (advisory, does not block chain).
  Exit 3 (pricing unavailable) sets `cost-projection: degraded-no-pricing`
  and continues. Resumability: skips phase when SPEC § 12 `load_profile{}`
  is complete AND `cost-manifest.json.generated_at > AZURE_LAST_DEPLOY_AT`.
- **`threadlight-design` SPEC § 12 skeleton**: the SpecKit template now emits
  a `load_profile{}` subsection (with placeholder comments) that
  `threadlight-consumption-iq` wizard fills in on first run.

### Added

- **`threadlight-production-ready` COST-006**: new finding that walks
  `specs/cost-manifest.json → recommendations[]` and reports each entry
  where the deployed SKU still matches `current_sku` (i.e., recommendation
  not yet applied). `monthly_savings_usd > $100` → `must-fix`;
  `> $25` → `should-fix`; `≤ $25` → `pass`. `not-verified` when manifest
  absent (message: "Run threadlight-consumption-iq to populate
  cost-manifest.json before scoring COST-006.").
- **`skills/threadlight-production-ready/references/remediation-recipes/COST-006.md`**:
  remediation recipe explaining what COST-006 checks, how to address
  recommendations, and why auto-apply is not appropriate for PTU commitments.

## 2026-06-11 — `threadlight-production-ready` v0.5.0 — "production-ready cleanup"

Closes the v0.5.0 cleanup buckets on top of v0.4.0's 3-phase onboarding
flow: customer-specific policy overrides, an 8-question framing wizard,
idempotent assessor input discovery, GitHub-Actions-only CI/CD scope, and a
truthful v0.6.0+ deferral boundary.

### Added

- **Per-customer overrides** (`--customer-overrides PATH`) with
  `references/customer-overrides-schema.md`,
  `references/customer-overrides.example.yaml`, status-flip audit fields
  (`override_customer`, `override_reason`), and must-fix bypass rejection.
- **8th framing question**: `azure_tenant_id`, a required UUID tying the
  production subscription to its tenant (closes #33).
- **Assessor-output exclusions** via `EXCLUDE_GLOBS`, so generated
  production-readiness manifests/reports/trends are not re-ingested on the
  next run.
- **Sibling-skill flip runbook** at
  `references/runbooks/sibling-skill-flip-protocol.md` for promoting manual
  recipes once upstream awesome-gbb skills land.
- **New stdlib tests**:
  `tests/test_customer_overrides.py`, `tests/test_idempotent_assess.py`,
  `tests/test_no_ado_gitlab_in_recipes.py`,
  `tests/test_sacred_rule_wording.py`, and `tests/test_script_strings.py`.
- **5 experimental promotions** to must-fix coverage: `NET-502`,
  `EVAL-101`, `EVAL-102`, `SUP-101`, and `SRE-103`.

### Changed

- `IAM-101` and `OBS-106` recipes now declare `kind: manual` until their
  upstream sibling-skill contracts land.
- SKILL.md and this CHANGELOG now acknowledge the sacred architectural rule
  with the documented `--scaffold-cicd` exception while preserving
  agent-driven remediation (closes #29).
- `REL-102` and the catalog gate were stripped of ADO/GitLab CI/CD guidance;
  v0.5.0 remains GitHub Actions only (closes #32).
- Stale `deferred to v0.5.0` wording now points to `v0.6.0+`.
- `SUP-101` and `SRE-103` catalog titles were re-aimed at the new repo-edit
  gates (`SUPPORT.md` and `docs/sre/runbook.md`).
- `_load_customer_overrides` is now strict-mode: rejects tab indentation,
  block scalars (`|`/`>`), unquoted `<space>#` in values, duplicate
  top-level keys, duplicate `recipe_id` entries, and unknown top-level keys.
  `_validate_customer_overrides` rejects unknown per-override keys.
  Rationale: silent text loss on an override's `reason` field would corrupt
  the audit trail.
- `--customer-overrides` now rejects combinations where the overrides would
  be silently dropped (`--remediate`, `--onboard`, standalone
  `--scaffold-cicd` without a manifest). Exits 2 with a loud error.

### Deferred to v0.6.0+

- **Bucket 2 / `gateway-resilience` pillar** — cross-region failover scoring,
  ~25-40 new recipes, and a new framing question; deferred to ship as its
  own themed release.
- **ADO and GitLab `--scaffold-cicd` targets** — v0.5.0 remains GitHub
  Actions only pending field-test demand.
- **4 remaining sibling-skill flips**: awesome-gbb#267 (`REL-007`), #269,
  #270, and #272 (`SRE-104`); gated on upstream landings, then the
  sibling-skill flip protocol applies.
- **~19 remaining experimental recipes** still marked `"experimental": True`
  in `FINDING_CATALOG`; promote one-by-one as field signal arrives.
- **Real-customer field-test execution** — Phase G is protocol-only
  (`references/field-test-protocol.md`); actual customer engagement is
  post-v0.5.0 follow-up work.

## 2026-06-10 — `threadlight-production-ready` v0.4.0 — "production onboarding (3-phase)"

Flips the skill from a pure assessor into a 3-phase production-onboarding
executor: Phase 1 (Assess, Python script) → Phase 2 (Refine + Deploy,
agent-driven via Edit/Write + sibling skills) → Phase 3 (CI/CD Handoff,
scaffolded GitHub Actions workflow + central-team UAMI runbook). The
sacred architectural rule from v0.3.0 holds for remediation findings:
fixes are dispatched through the Copilot agent so `git diff` + PR review
remain the audit trail. The lone Python write exception is the
`--scaffold-cicd` opt-in flag, which writes 2 deterministic template files
into the customer repo so the production-onboarding pipeline can run. No
`--apply FINDING_ID` flag was added or planned.

### Added — major
- **3-phase onboarding flow.** Phase 1 (Assess) emits an `apply-plan.json`
  describing what needs to change and how. Phase 2 (the Copilot agent)
  consumes the plan and dispatches by `kind`: `repo-edit` → Edit/Write,
  `sibling-skill` → invoke another skill via the Skill tool, `manual` →
  surface to the user, `deferred-to-pipeline` → leave for Phase 3.
  Phase 3 renders `.github/workflows/azd-deploy-prod.yml` plus a
  central-team UAMI/FedCred runbook from templates.
- **Apply-plan output** (`--apply-plan-out PATH`) with 4 `kind` values:
  `repo-edit`, `sibling-skill`, `manual`, `deferred-to-pipeline`.
  Includes `manifest_sha256` so Phase 2 detects a stale plan.
- **Framing wizard** (`--onboard` for TTY, `--framing-file PATH` for
  headless) — 7 questions covering target subscription, RG, posture,
  provisioning rights, central platform team, restricted-environment
  flag, and CI/CD target.
- **61 must-fix remediation recipes** under
  `references/remediation-recipes/{ID}.md` (one per non-experimental
  finding ID). Each declares `kind` and provides exact edit /
  sibling-skill / manual / pipeline instructions. Catalog drift gated
  by `tests/test_recipe_catalog.py`.
- **Provisioning-rights probe + phase-decision banner.** Live
  `az role assignment list` against the target RG; classifies operator
  rights as `full | constrained | none | unknown` and decides Phase-2
  mode (`self-service` vs `central-team handoff` vs `blocked`). Skippable
  via `--no-rights-probe`. Restricted-environment flag (Framing-Q6)
  overrides rights class and forces central-team handoff.
- **CI/CD scaffold** (`--scaffold-cicd`) — renders
  `.github/workflows/azd-deploy-prod.yml` (deploy + smoke-failover +
  threadlight-postdeploy jobs) and
  `docs/threadlight-cicd/central-team-uami-readme.md` (UAMI provisioning
  runbook) from templates under `references/cicd-templates/`. Federated
  credentials only — no long-lived secrets in GitHub.
- **Sibling-skill invocation map** at `references/sibling-skills-map.md`
  — single source of truth for which awesome-gbb skill the agent
  invokes when a recipe is `kind: sibling-skill`.
- **Restricted-environment demotion.** When framing declares
  `restricted_environment: true`, `build_apply_plan` demotes any
  `kind: repo-edit` recipe to `kind: manual` so the agent surfaces the
  task to the user instead of editing the repo — honoring the
  central-team-owns-onboarding contract.
- **`sample-pilot-restricted` fixture** modeling a central-team-owned
  citadel-spoke environment (Reader-only rights, restricted=true,
  provisioning_rights=false).

### Changed — major
- **SKILL.md contract flipped.** v0.3.0's "recommends, never executes"
  → v0.4.0's "Phase 1 assesses, Phase 2 (agent) executes, Phase 3
  (script) scaffolds." The Python script remains assessor-only by
  design — execution flows through Copilot agent tools so `git diff`
  stays the audit trail.

### Added — minor
- `VERSION = "0.4.0"` pin (`tests/test_version.py`).
- CLI flags: `--onboard`, `--framing-file`, `--apply-plan-out`,
  `--scaffold-cicd`, `--no-rights-probe`, `--repo-full-name`.
- Per-pillar cross-reference footer from each
  `references/pillars/{N}-*.md` to its remediation recipes.
- `phase_decision`, `rights_probe`, and `version` keys added to
  `production-readiness-manifest.json` when `--framing-file` is set.
- `build_apply_plan` walks `pillars[].findings[]` when top-level
  `findings` is absent (back-compat preserved); includes
  `not-verified` items alongside `fail`/`warn` (real gaps in
  restricted environments).

### Tests
- 9 new stdlib test files (~30 new test functions). Continues v0.3.0's
  stdlib-only commitment — no pytest, no third-party deps. Total now
  19 test files covering apply-plan schema, bicep graph, CI/CD
  scaffold, diff mode, end-to-end, evidence freshness, experimental
  exclusion, framing wizard, gate preview, phase decision, recipe
  catalog, remediate renderer, rights probe, scoring,
  secure-score-floor, sibling-skill map, smoking-gun regression, trend
  CSV, version pin.

### Deferred to v0.5.0+
- `gateway-resilience` pillar (`GW-001..103`) — not yet authored.
- Full SPEC §12 per-customer enforcement of
  `defender_plans_required` + `required_policy_ids`.
- 24 experimental stub closures (continuous-evals EVAL-101..105, NSG
  flow logs, cost actuals, AppInsights replay).
- Awesome-gbb upstream landings for #267–272 (recipes currently
  `kind: manual` until each sibling skill ships).
- Real-customer field test of the 3-phase flow (currently exercised
  only via the 4 fixtures).

### Migration notes for v0.3.0 users
- No breaking script-CLI changes for existing
  `--target-sub`/`--target-rg`/`--static`/`--gate-preview` usage; v0.3.0
  invocations continue to work unchanged. To opt into the v0.4.0 flow,
  add `--onboard` (TTY) or `--framing-file <path>` (headless), plus
  `--apply-plan-out` to capture the agent dispatch plan and
  `--scaffold-cicd` to render the Phase 3 templates.
- Existing fixtures (`sample-pilot`, `sample-pilot-citadel`,
  `sample-pilot-broken`) score identically under v0.3.0 invocation; the
  new `version`/`rights_probe`/`phase_decision` keys only appear when
  `--framing-file` is set.

## 2026-06-10 — `threadlight-production-ready` v0.3.0 — "the real way to land in prod"

The first end-to-end overhaul of the production-readiness skill since
its initial drop. Replaces the v0.2.0 regex-over-Bicep-text parser with
a real ARM-graph (`BicepGraph` compiles via `az bicep build` and walks
the resulting JSON), wires 5 long-stubbed live probes, marks 24
unimplemented stubs as `experimental: true` (excluded from scoring
unless `--include-experimental`), adds 15 new non-experimental finding
IDs covering Defender / Policy / Foundry RBAC / quota / restore-drill
surface area, fixes the scoring bug that gave `not-verified` 50%
credit, and ships new operator surface area (`--diff`,
`--gate-preview`, `--remediate`, `--trend-csv`).

Closes the regression that motivated the rewrite:

> A pilot whose `infra/main.bicep` mentions `Microsoft.Network/virtualNetworks`
> only inside a comment scored as **`READY WITH WAIVERS`** under v0.2.0. The
> regex parser matched substrings; the comment-only fixture passed
> `NET-001` (vnet exists), `NET-002`, and `SEC-001`. Under v0.3.0
> the same fixture exits with `🔴 NOT READY`, `raw=31%`,
> `verification_debt=42`, and 12 of 16 critical IDs in a non-pass state.
> Pinned by `tests/test_smoking_gun_regression.py`.

### Added

- **`BicepGraph` parser** (`scripts/production_ready.py:878-1020`) — compiles
  every top-level `infra/main.bicep` via `az bicep build --stdout`, walks
  `Microsoft.Resources/deployments` to flatten module-nested resources,
  exposes `by_type / has_type / count / property_values`.
- **`PrerequisiteError`** — raised when the `az` or `bicep` CLI is missing
  or every top-level main fails to compile. `main()` catches it and exits 2
  with an `az bicep install` hint. **There is no regex fallback.**
- **5 live probes wired** (were no-op stubs in v0.2.0):
  `OBS-106` (Foundry diag settings → LA), `OBS-102` (KQL trace freshness),
  `SEC-106` (KV diag settings → LA), `SRE-104` (RG activity-log alerts),
  `NET-501` (Citadel APIM Access Contract via `TL_CITADEL_HUB_RG`).
- **15 new non-experimental finding IDs** for governance + capacity surface area:
  `REL-007` / `REL-008` (restore-drill freshness + live recovery-point sampling),
  `GOV-101..105` (Defender for AI Services / KV / Servers + Secure Score floor + top recommendations),
  `GOV-201..203` (required Policy assignments + compliance + ASB-v3 initiative),
  `MDL-009/010/011` (project-level RBAC + private-endpointed knowledge index + thread retention),
  `MDL-110` / `MDL-111` (TPM headroom + Foundry account quota).
  Plus 23 additional IDs flagged `experimental: True` (24 total experimental
  in catalog: 23 newly retired in v0.3.0 + 1 inherited from v0.2.0; all
  excluded from scoring unless `--include-experimental` — see Changed
  section below).
- **`--diff <prior.json>`** — prints a markdown diff of pillar / finding deltas
  between two manifests; useful in PR comments. Pinned by `test_diff_mode.py`.
- **`--gate-preview`** — exit 2 if any must-fix would block go-live. The flag
  the v0.3.0 GitHub Actions workflow uses on `push`. Pinned by `test_gate_preview.py`.
- **`--remediate <FINDING_ID>`** — prints the bash recipe from
  `references/remediation-recipes.yaml` to stdout. 12 recipe entries covering
  the highest-frequency findings. Pinned by `test_remediate_renderer.py`.
- **`--trend-csv`** (default `tests/production-readiness-trend.csv`) — appends
  a single row per run for trending score / verification_debt / posture /
  recommendation. Header on first write, append after. Pinned by `test_trend_csv.py`.
- **OIDC GitHub Actions recipe** (`references/ci-github-actions.yml`) —
  rewritten to use `azure/login@v2` federated credentials, `az bicep install`,
  `--gate-preview` on push, `--trend-csv` upload, `TL_CITADEL_HUB_RG` passthrough.
- **`references/remediation-recipes.yaml`** — 12 bash recipes (one per high-impact
  finding ID).
- **`references/azd-hooks/install-azd-hook.sh`** — idempotent installer that
  registers the skill as an `azd` postdeploy hook.
- **Two fixture directories**:
  - `references/fixtures/sample-pilot-broken/` — the smoking-gun regression
    fixture (comment-only Bicep) the suite asserts must NEVER be reported
    as production-ready.
  - `references/fixtures/sample-pilot-citadel/` — Citadel-spoke happy-path
    fixture for posture-resolution coverage.
- **Test suite** (9 files, 57 test functions, stdlib-only):
  - `test_bicep_graph.py` — 7 BicepGraph contract tests
  - `test_smoking_gun_regression.py` — 5 end-to-end regression tests
  - `test_scoring_no_verification_inflation.py` — 10 scoring tests
  - `test_experimental_excluded.py` — 3 experimental-filter tests
  - `test_diff_mode.py` — 6 `--diff` renderer tests
  - `test_gate_preview.py` — 3 `--gate-preview` tests
  - `test_remediate_renderer.py` — 5 `--remediate` tests
  - `test_trend_csv.py` — 5 trend-csv tests
  - (`test_evidence_freshness.py` — 13 pre-existing tests, still green)

### Changed

- **Scoring contract** — `not-verified` is now `+0` (was `+2` in v0.2.0, which
  inflated unverifiable pilots to ~50%). The unverified count is surfaced as
  a first-class `verification_debt {total, by_pillar}` block in the manifest
  + exec-summary banner in the markdown report. Pin: `test_scoring_no_verification_inflation.py`.
- **24 finding IDs** flagged `experimental: True` in `FINDING_CATALOG` and
  filtered from both the score and the pillars block by default (23 newly
  added or re-flagged in v0.3.0, 1 inherited from v0.2.0). Opt in with
  `--include-experimental`. The manifest carries the flag as a top-level field
  so SE-side trends can tell "with" from "without".
- **`SKILL.md` over-claims** — 6 sentences that said the skill _does_ a thing
  it actually only _plans to_ rewritten to match the catalog.
- **`docs/production-readiness.md`** — H1 callout summarising the v0.3.0
  contract changes, scoring delta, smoking-gun regression.
- **`skills/threadlight-production-ready/SKILL.md` `metadata.version`** —
  `1.0.0` → `0.3.0` (semver reset: the skill was self-tagged 1.0.0 at the
  v0.2.0 cut even though scoring was demonstrably wrong; v0.3.0 is the
  first version with a tested scoring contract).

### Fixed

- The comment-only-Bicep smoking-gun regression (see above).
- `not-verified` 50% credit (scoring contract above).
- `_build_manifest` no longer leaks experimental findings into
  `pillars[].findings` when the flag is off — they were excluded from
  the *score* but still surfaced, misleading operators.
- `_build_manifest` now records `include_experimental` as a top-level
  manifest field so trend rows can be partitioned by it.

### Cross-references

Closes / progresses the following [`awesome-gbb`](https://github.com/aiappsgbb/awesome-gbb) issues. Each upstream issue is the canonical owner of a helper or skill this PR's tier-1 checks vendor a stand-in for until the upstream lands:

- [#245 — foundry-observability: reusable KQL probe helpers](https://github.com/aiappsgbb/awesome-gbb/issues/245) — `OBS-102` is a vendored copy of the trace-freshness probe
- [#246 — citadel-spoke-onboarding: hub-side Access Contract probe helper](https://github.com/aiappsgbb/awesome-gbb/issues/246) — consumed by `NET-501` via `TL_CITADEL_HUB_RG`
- [#247 — foundry-evals: last-run introspection API](https://github.com/aiappsgbb/awesome-gbb/issues/247) — `EVAL-101..105` are experimental stubs waiting on this
- [#248 — foundry-agt: canonical capability-detector](https://github.com/aiappsgbb/awesome-gbb/issues/248) — `AGT-102`, `AGT-V4-101` are experimental stubs waiting on this
- [#249 — NEW SKILL azure-policy-compliance](https://github.com/aiappsgbb/awesome-gbb/issues/249) — `GOV-201/202/203` are tier-1 stand-ins until the dedicated skill ships
- [#250 — azure-sre-agent: threadlight-production-handover recipe](https://github.com/aiappsgbb/awesome-gbb/issues/250) — consumed by `SRE-102/103/104` paths
- [#251 — NEW SKILL azure-quota-preflight](https://github.com/aiappsgbb/awesome-gbb/issues/251) — `MDL-110/111` are tier-1 stand-ins until the dedicated skill ships
- [#252 — NEW SKILL azure-defender-posture](https://github.com/aiappsgbb/awesome-gbb/issues/252) — `GOV-101..105` are tier-1 stand-ins until the dedicated skill ships
