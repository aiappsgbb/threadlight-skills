---
name: threadlight-safe-check
description: >
  Use when a Threadlight pilot needs design, pre-deploy or post-deploy
  completeness checks: manifest drift, missing resources, orphan modules,
  placeholder images, failed jobs, missing telemetry, or selected runtime
  governance requiring deployed enforcement evidence. Not for deployment
  orchestration (threadlight-deploy) or general agent evaluations (microsoft-foundry).
metadata:
  version: "1.4.2"
---

## Presenter-ready consumer gate

An explicit `delivery_profile: presenter-ready` adds the
[presenter-ready contract](../../docs/presenter-ready.md), consumed from a complete
catalog with `skills/_shared`. Design, Deploy and this checker use the same
[`presenter-deployment-pin.json`](../_shared/presenter-deployment-pin.json).
Validate the selected consumer's real manifest location, protocol, environment
list/map and runtime root; reject active competing manifests. This profile's
native layout supersedes the legacy `agent.yaml`/mandatory-Bicep assumptions below,
not existing resource, reachability or selected-governance gates.

Pre-deploy validates the packaged service inventory. Post-deploy retains its live
checks and separately consumes process journey evidence; a green completeness
manifest does not imply script-verified or human-accepted. Use
`python3 -m skills._shared.presenter --root <pilot>` for that read-only assessment.

# Threadlight Safe Check — three lifecycle gates, one CLI

The single mandatory completeness gate for any threadlight pilot. Replaces
ad-hoc Phase 3 / Phase 3.5 checks scattered through `threadlight-deploy`
with one consolidated CLI you invoke at three lifecycle points:

```
post-design  → SPEC <-> manifest.json deployment_manifest contract
pre-deploy   → manifest <-> azure.yaml services <-> infra/main.bicep <-> src/<dir>/
post-deploy  → manifest <-> az resource list <-> channel reachability
```

> **Why this skill exists.** A recent investigation-style PoC
> shipped with **`aca-bot: yes`, `aca-job: yes`, `workspace-ui: yes`**
> in SPEC § 11c — and zero bot resources, zero jobs, zero workspace ACAs
> in the deployed resource group. `azd up` returned 0. Eval scores
> looked plausible. The gap was caught by the user opening the Azure
> Portal and noticing missing tiles. **A consolidated, mandatory gate
> would have caught this in 30 seconds.** That gate is this skill.
>
> **And then it shipped again, differently.** A later pilot
> using the `fetch-container-image` pattern had every resource type
> present in the resource group —
> `safe-check` returned `gaps: []` ✅ — but the MCP container was
> running `mcr.microsoft.com/azuredocs/containerapps-helloworld:latest`
> (Bicep had hard-coded the placeholder; `azd deploy mcp` was never
> run after the provision), and the deadline-watcher cron had
> 13 consecutive `Failed` executions. Structural-only checks aren't
> enough. The post-deploy phase now also runs **behavioural** checks:
> deployed images must NOT match the azuredocs placeholder regex,
> and no scheduled job may have its last 5 executions all `Failed`.

## What this skill does NOT replace

- **Invocation testing** of the agent → use `microsoft-foundry`
- **Authoring** the manifest → use `threadlight-design` (its
  `deployment_manifest{}` JSON block in `specs/manifest.json` is the
  contract this skill consumes)
- **Running `azd up`** → use `threadlight-deploy`. This skill is
  invoked **before** and **after** `azd up`, never instead of.

## When to invoke

| Lifecycle point | Phase | What's checked | Gate result |
|---|---|---|---|
| After SPEC + AGENTS.md drafted | `--phase design` | `specs/manifest.json` contains `deployment_manifest{}`; SPEC § 11c rows match `module_selectors` keys | Drift / fail |
| Before `azd up` | `--phase pre-deploy` | Every `yes` selector → wired in `azure.yaml` + `infra/main.bicep` + has `src/<dir>/Dockerfile`; no orphan Bicep / src folders | Fail-fast |
| After `azd up` returns 0 | `--phase post-deploy` | Every `expected_resource_types` entry in `az resource list`; required ACA roles by name pattern; **every deployed image is the real image (NOT the azuredocs placeholder)**; **no scheduled job has its last 5 executions all `Failed`**; all `channels` reach HTTP/JWT-OK; `scheduled_jobs` cron correct | **The non-negotiable gate.** Empty `gaps[]` = PoC complete |

Each phase emits a JSON manifest under `tests/` so the gate is auditable
and re-readable later (CI, demo prep, postmortem):

- `tests/safe-check-design-manifest.json`
- `tests/safe-check-predeploy-manifest.json`
- `tests/postdeploy-manifest.json` *(name preserved for backwards-compat with
  the prior `threadlight-deploy` Phase 3.5 manifest)*

All three manifests have a top-level `"gaps": []`. **Empty array = pass.**

## Selected runtime governance

The host protocol and enforcement producer are separate selections.
MAF Responses can use the gateway producer for an explicitly generated
gateway-only contract; it must not be treated as a local Agent Hooks producer.
Static checks retain the actual MAF host/helper and staged signed gateway
association. No native-probe assets or native database permissions are inferred
from the framework name. This changes routing, not the proof boundary:
`governance_probe_noop` never proves a business write, OBO or long-lived approval.

When the SPEC selects governance, resource presence alone is insufficient.
Explicit `off` and unselected legacy projects add no governance network calls.
Invalid selected configuration is not off: it fails closed. Legacy v2 evidence
never passes new runtime readiness. This is binding evidence, **not whole-agent**
certification.

- **Pre-deploy:** verify the exact selected adapter, packaged code/configuration,
  bundle integrity, required controls and service bindings. Before an image
  exists, record `pre-image` and explicit unverified image/deployment facts;
  never call a static declaration enforced. Intentionally unbound read tools
  are not missing adapters and must not be auto-selected or removed.
- **Post-deploy:** use the installed collector and the operator's protected
  `.threadlight/governance-probe.json`. A Key Vault verified registry must
  explicitly declare **`probe_safe: true`** for **`governance_probe_noop`**.
  Without it, do not invoke the model or improvise a business operation,
  even with `--force`. Missing setup is an unverified governance gap.
- Register fresh, independent allow/deny UUIDs at both producer and fixture
  before invoking the actual hosted agent. Require terminal producer states,
  an authenticated Task 8 receipt, one allow effect and zero deny effects.
  Ignored prompts, replay, unavailable dependencies, wrong scope or changed
  deployment remain unverified. Model text is never an oracle.
- Dedicated noop proof **cannot certify business bindings** or other lifecycle
  points. Those remain unverified without their own explicit safe live evidence.
  Do not promote local tests, CTK results or packaging into deployed proof.
- Preserve every existing non-governance gap. `governance_health`,
  `governance_probes` and `governance_gaps` supplement—not replace—`gaps`.
  Saved collector JSON is payload-free evidence, **not remote attestation**.

See [collector installation, inputs and limits](references/governance-probe.md)
and the [actual producer contract](references/probe-fixture/README.md).

The collector independently observes ARM/Foundry tenant/subscription/RG,
version/image/principal and closed configuration before and after invocation.
Pin the parent with `--subscription` and `--rg`; constrain tenant through the
deployment manifest and independently checked account context. Never derive
the expected parent from the probe configuration. Every deployment attempt
needs fresh after-deployment proof, not current mtime or a reused nonce.
Readiness rechecks the full signed envelope/key, bundle and current configuration
against previously verified evidence. Changed signatures invalidate it.
Required audit uses remote ACK; local overlay fsync is not hosted durability.

---

## Kratos-export adaptation (manifest still required)

A **Kratos-exported project** (`src/hosted-agent/` + `use-cases/<x>/`, trimmed
`infra/`) can be adapted by the **coding agent**. The Python gate still requires
a manifest; recognizing the directory shape does not bypass `_load_manifest`.
See [`docs/KRATOS-BRIDGE.md`](../../docs/KRATOS-BRIDGE.md#adapt-before-safe-check).

- **Author the deployment contract explicitly.** Inspect compiled Bicep,
  `azure.yaml` and use-case sources. Use the
  [`threadlight-design` manifest schema/example](../threadlight-design/SKILL.md#5-specsmanifestjson)
  to create `specs/manifest.json` with a `deployment_manifest` object and reviewed
  resource types, selectors, services/roles, integrations, jobs and channels.
  Run `threadlight-safe-check --phase design --manifest specs/manifest.json`
  from the export root after installing the supported package.
- **There is no `--from-infra` flag.** Missing/invalid manifest or missing
  `deployment_manifest` still means **exit code 2**. Do not fabricate empty
  manifests or postdeploy proof.
- **Trimmed infra is intentional, not automatically passing.** Do not add
  APIM/frontend expectations merely because another template has them; retain
  any actually selected customer network/governance requirement. Derive
  `required_aca_roles` from deployed Container App resources, not from the
  presence of a hosted-agent source directory.
- **`evals/` absence is expected** pre-backfill (Kratos `_SKIP_DIRS`); it is not
  a deploy defect. `threadlight-deploy` Kratos-export mode backfills it.

After adaptation, run postdeploy with `--manifest specs/manifest.json`, explicit
approved `--subscription` / `--rg`, and review `tests/postdeploy-manifest.json`.
The gate still fails genuine contract gaps; omission from the export does not
waive readiness obligations.

---

## CLI

```bash
# From repo root
python3 tests/safe_check.py --phase design        # after threadlight-design Phase 1-3
python3 tests/safe_check.py --phase pre-deploy    # immediately before azd up
python3 tests/safe_check.py --phase post-deploy   # immediately after azd up returns 0
```

A copied `tests/safe_check.py` cannot find the governance collector next to
itself. Put the plugin's `skills/threadlight-safe-check/references` directory
on `PYTHONPATH` (or install the collector package) before running it.
Otherwise a selected governance binding reports
`governance: install the governance safe-check collector package`.

A recommend-only pilot (`"action_mode": "recommend-only"` in
`specs/manifest.json`, the threadlight-design Fast-PoC default) records
governance as not selected, so it has no `governance:` gap. Pre-deploy and
post-deploy report `action-mode: ...` instead when such a pilot still exposes a
consequential tool in SPEC § 6 or § 11a (it would run unbound).

A governed-write pilot (`"action_mode": "governed-write"`, the workshop
governed write) selects governance for exactly one write bound to the governed
tool gateway. It keeps the usual `governance:` gaps until the governance
package and binding exist (selected configuration is never treated as off),
and reports `action-mode: governed-write ...` when the design is not
consistent: an unbound or second write, a bound read, missing gateway
requirements, or missing policy rules, downstream service or foundation record.

Exit codes:

| Code | Meaning |
|---|---|
| `0` | Gate passed (gaps empty) |
| `1` | Gate failed (gaps non-empty); manifest written with details |
| `2` | Missing prerequisite (no `specs/manifest.json`, no `deployment_manifest{}` block, env vars missing) |
| `3` | Tooling error (Azure auth, `az` not on PATH, etc.) |

Optional flags:

```bash
--rg <name>           # override AZURE_RESOURCE_GROUP env var (post-deploy)
--subscription <id-or-name> # post-deploy account; defaults to current CLI account
--manifest <path>     # override default specs/manifest.json
--out <dir|file.json> # output dir (default tests/); a value ending in .json is the exact output file
--quiet               # only print final OK / FAIL line + exit code
```

---

## Files in this skill

```
threadlight-safe-check/
├── SKILL.md                       (this file)
├── scripts/
│   └── safe_check.py              (single-file Python module — the CLI)
└── tests/
    └── test_safe_check.py         (integration_binding_gaps + example parity)
```

The legacy CLI remains a copyable file. Selected governance additionally
requires the portable `threadlight-governance-safe-check` package; copying
only the CLI never silently skips a selected governance gate.

Run the shipped tests standalone (no pytest required):

```bash
python3 skills/threadlight-safe-check/tests/test_safe_check.py
# or, with pytest:
python3 -m pytest skills/threadlight-safe-check/tests/ -q
```

`test_safe_check.py` also asserts the example copy shipped as
`examples/returns-triage-governed/tests/safe_check.py` stays **byte-for-byte**
identical to `scripts/safe_check.py`, so the two never drift.

---

## Phase 1 — `--phase design` (post-design check)

**Inputs:** `specs/SPEC.md`, `specs/manifest.json`

**Asserts:**

1. `specs/manifest.json` exists and parses as JSON.
2. Top-level `deployment_manifest{}` block present (added by
   `threadlight-design` Phase 3 — see `threadlight-design/SKILL.md`
   §3 for the schema).
3. `deployment_manifest.module_selectors` is a `dict[str, "yes"|"no"]`
   covering every selector named in SPEC § 11c table.
4. `deployment_manifest.services[]` lists every service that needs a
   container image; every entry has `name`, `host`, `src`.
5. `deployment_manifest.scheduled_jobs[]` listed iff `aca-job: yes`.
6. `deployment_manifest.channels[]` lists every Human Interaction
   channel from SPEC § 8.
7. `deployment_manifest.expected_resource_types[]` non-empty and
   contains the canonical `Microsoft.*` type for every `yes` selector
   per the table in **Selector → resource type map** below.

**Common gaps caught:**

- SPEC § 11c says `aca-bot: yes` but `module_selectors` doesn't list it
  (drift between SPEC text and manifest contract)
- `services[]` references `src/workspace` but SPEC § 8 has no UI
  channel (orphan service)
- `expected_resource_types[]` missing `Microsoft.BotService/botServices`
  even though `aca-bot: yes` (selector mapping incomplete)

---

## Phase 2 — `--phase pre-deploy` (pre-`azd up` check)

**Inputs:** `specs/manifest.json`, `azure.yaml`, `infra/main.bicep`,
`infra/**/*.bicep`, `src/**/Dockerfile`

**Asserts:** Three-column matrix per `yes` selector — every column
populated:

| Selector | `azure.yaml` services | `infra/main.bicep` module ref | `src/<dir>/` Dockerfile |
|---|---|---|---|
| `aca-mcp` | `name: mcp`, `host: containerapp`, `project: ./src/mcp` | `module mcpApp '...container-app.bicep'` with `serviceName: 'mcp'` | `src/mcp/Dockerfile` + `server.py` |
| `aca-bot` | `name: bot`, `host: containerapp`, `project: ./src/bot` | `module botApp '...container-app.bicep'` with `serviceName: 'bot'` **AND** `module botService 'bot/bot-service.bicep'` | `src/bot/Dockerfile` + `bot.py` + `app.py` + `teams_package/manifest.json` |
| `aca-job` | `name: <job>`, `host: containerapp`, `project: ./src/jobs/<job>` | `module job 'jobs/aca-job.bicep'` (or equivalent under `infra/jobs/`) | `src/jobs/<job>/Dockerfile` + `main.py` (cron entrypoint) |
| `workspace-ui` | `name: workspace`, `host: containerapp`, `project: ./src/workspace` | `module workspaceApp '...container-app.bicep'` with `serviceName: 'workspace'` | `src/workspace/Dockerfile` + ACA-served HTML/SPA. **NOT a static `index.html` only.** |
| `foundry-iq-index` | n/a (provisioned by hook) | `module knowledge 'modules/ai-search.bicep'` (the index) | `scripts/postprovision.py` calls `provision_knowledge_base()` |

Plus **two orphan checks** (caught orphan
`infra/bot/aca.bicep` files left for an entire deploy cycle):

1. **Bicep-module orphan check.** Every `infra/<dir>/*.bicep` (excluding
   `core/`, `modules/`) must be referenced from `infra/main.bicep` via
   `module ... '<path>'`. Otherwise → orphan; either wire or delete.
2. **`src/`-folder orphan check.** Every `src/<dir>/` must map to a
   declared `azure.yaml` service (or be `src/agent/` which has its own
   host). Otherwise → orphan; either wire or delete.

**Common gaps caught:**

- `aca-bot: yes` but `azure.yaml` has no `bot` service → silent partial
  PoC
- `infra/bot/aca.bicep` exists but no `module botApp` line in
  `main.bicep` → ghost module that looks deployed in `infra/` listing
  but never lands in Azure
- `src/workspace/index.html` exists but no `src/workspace/Dockerfile`
  → static page treated as "deployed" with nowhere to run

---

## Phase 3 — `--phase post-deploy` (post-`azd up` gate, MANDATORY)

> This is the gate that catches "azd reported success but half the
> SPEC didn't ship".

**Inputs:** `specs/manifest.json`, `AZURE_RESOURCE_GROUP` (env var or
`--rg`), live Azure subscription via `az`/`AzureCliCredential`.

### Step 1 — capture deployed state

```bash
RG="${AZURE_RESOURCE_GROUP:-$(azd env get-value AZURE_RESOURCE_GROUP)}"

az resource list -g "$RG" \
   --query "[].{type:type, name:name}" -o json > tests/deployed-resources.json

az containerapp list -g "$RG" \
   --query "[].{name:name, fqdn:properties.configuration.ingress.fqdn, state:properties.runningStatus}" \
   -o json > tests/deployed-containerapps.json

az containerapp job list -g "$RG" \
   --query "[].{name:name, schedule:properties.configuration.scheduleTriggerConfig.cronExpression}" \
   -o json > tests/deployed-jobs.json

# IMPORTANT: `az bot list` does NOT exist. Use the generic resource API:
az resource list -g "$RG" \
   --resource-type Microsoft.BotService/botServices \
   -o json > tests/deployed-bots.json
```

### Step 2 — diff against `expected_resource_types`

```python
expected_types = set(manifest["deployment_manifest"]["expected_resource_types"])
deployed_types = {r["type"] for r in deployed_resources}
missing_types = expected_types - deployed_types
```

> **Kratos-export mode.** When there is no `specs/manifest.json` but the project
> is a recognized Kratos export, derive `expected_types` from the export's own
> compiled `infra/` + `azure.yaml` services instead (see § Kratos-export mode).
> Do **not** add APIM / multi-tenant-FE to `expected_types` — they are
> intentionally trimmed, so their absence must not surface in `missing_types`.

### Step 3 — required-role check (catches "right type wrong name")

For each ACA, assert at least one matches each required role pattern.
This catches "we deployed *some* ACA but it's the MCP again, not the
bot".

```python
required_aca_roles = {"mcp", "bot", "workspace"}   # subset of services per manifest
present_roles = set()
for aca in deployed_acas:
    for role in required_aca_roles:
        if role in aca["name"].lower():
            present_roles.add(role)
unmet = required_aca_roles - present_roles
```

### Step 3.5 — image-probe (catches placeholder-image leak)

> **Behavioural check.** Type/name/role can all match while the actual
> code running is Microsoft's `containerapps-helloworld` sample —
> typically because Bicep hard-coded the placeholder image and nobody
> ran `azd deploy <service>` after provision (or the
> `fetch-container-image` pattern was missing for that ACA module).
> `azd up` reports SUCCESS. The agent's `tool_selection` evals collapse.
> The deadline-watcher 404s. The structural gate is silent.

For every entry in `deployed_acas + deployed_jobs`, query
`properties.template.containers[0].image` and FAIL if it matches
`PLACEHOLDER_IMAGE_REGEX = ^mcr\.microsoft\.com/azuredocs/.*`:

```python
PLACEHOLDER_IMAGE_REGEX = re.compile(r"^mcr\.microsoft\.com/azuredocs/.*", re.IGNORECASE)

for resource in deployed_acas + deployed_jobs:
    image = resource.get("image", "")
    if not image:
        gaps.append(f"image-probe {resource['name']!r}: az returned no image string")
    elif PLACEHOLDER_IMAGE_REGEX.match(image):
        gaps.append(
            f"image-probe {resource['name']!r} is running the azuredocs helloworld "
            f"placeholder. Run `azd deploy <service>` and apply the fetch-container-image "
            f"pattern in infra/ (see threadlight-deploy Gotchas)."
        )
```

The probe records every checked resource under `image_probe[]` in
`postdeploy-manifest.json` so a non-placeholder image is auditable
later (you can grep "PLACEHOLDER" across past gates).

A missing `expected_resource_types` entry is a gap, except when
`specs/deferred-steps.md` has the row threadlight-deploy writes for it
(`| SPEC § 11c modules … | not provisioned | …`). Those types are listed under
`deferred_resource_types` instead: the pilot did not provision them on purpose
(for example AI Search and Blob for Foundry IQ, left to `threadlight-ground`),
and the knowledge tools still use the local stand-in. This is not grounding evidence.

### Step 4 — channel reachability

For every entry in `deployment_manifest.channels[]`:

| Channel `type` | Probe |
|---|---|
| `web` (workspace) | `GET https://<fqdn>/` returns HTTP 200 (and optionally `/health` returns "ok") |
| `teams` (bot) | `POST https://<fqdn>/api/messages` with empty body → expect HTTP 401 with `Authorization header not found` (= JWT middleware live) |
| `email` / `webhook` | n/a (deferred — only logs presence) |

A channel whose `service` is an `azure.ai.agent` service in `azure.yaml`, or in the manifest's own `deployment_manifest.services[]` when `azure.yaml` names the agent after the process (Foundry hosted agent, e.g. the Foundry playground), has no ACA ingress. It is recorded as `foundry_hosted_agent` when a `Microsoft.CognitiveServices/accounts/projects` resource is deployed; otherwise it is a gap. This is a presence check, not a conversational probe — prove the business case separately with `azd ai agent invoke` and the MCP server logs.

Private profile (`networking: private` in `specs/deployment-posture.md`): a `web` or
`teams` channel on the internal Container Apps environment resolves only inside the
VNet. When the probe gets no HTTP answer at all (name resolution or connection
failure), the channel is recorded as `not_reachable_from_here` with a note, not as a
gap, and it is **not verified**: check it from the operator host, for example
`python scripts/private/vnet_run.py run 'curl -fsS "https://$(azd env get-value WORKSPACE_FQDN)/health"'`.
Any HTTP answer is judged as above. Run the rest of the check from the laptop; no
catalog copy on the operator host is needed.

### Step 5 — scheduled-job cron correctness

For every entry in `deployment_manifest.scheduled_jobs[]`:

```python
for job in manifest_jobs:
    matched = next((j for j in deployed_jobs if job["name"] in j["name"]), None)
    if not matched:
        gaps.append(f"missing scheduled job: {job['name']}")
    elif matched["schedule"] != job["schedule"]:
        gaps.append(f"job {job['name']} cron drift: deployed={matched['schedule']} expected={job['schedule']}")
```

### Step 5.5 — job execution-success (catches silent cron rot)

> **Behavioural check.** A job can be deployed with the right name,
> right cron, right image — and crash on every single tick. ACA Jobs
> don't surface the failure in `azd up` output, the schedule continues
> firing on time, and the only signal is execution-history showing
> nothing but red. We saw 13 consecutive `Failed` executions over 3.5
> hours before catching it manually.

For every deployed ACA Job, fetch the last `JOB_EXECUTION_WINDOW = 5`
executions (sorted by `startTime`); if all 5 are `status=Failed`, the
cron is dead and the gate trips:

```python
for job in deployed_jobs:
    execs = az(
        "containerapp", "job", "execution", "list", "-n", job["name"], "-g", rg,
        "--query", "sort_by([], &properties.startTime)[-5:]"
                   ".{name:name,status:properties.status}",
        "-o", "json",
    )
    statuses = [e["status"] for e in execs]
    if statuses and all(s == "Failed" for s in statuses):
        gaps.append(
            f"job-success {job['name']!r}: last {len(execs)} executions ALL Failed. "
            f"Cron is dead even though deploy succeeded — investigate replica logs "
            f"and image entrypoint."
        )
```

If a job has zero executions yet (just deployed, schedule hasn't fired
yet), `job_health[].status` records `no_executions_yet` and **does NOT**
trip the gate (false-positive avoidance). It will trip on the next
post-deploy run if the job stays red.

### Step 5.6 — App Insights existence (catches silent observability gap)

The biggest "azd up returned 0 but the demo is dark" failure mode caught
in Phase 25: deployed PoC ships with no telemetry at all because the
`app-insights.bicep` module was never composed into `infra/main.bicep`.
Hosted agent runs, MCP serves tools, cron ticks — but App Insights stays
empty. The smoke probe `first-trace-probe.kql` returns 0 rows and nobody
notices until a customer asks "where are the traces?".

If `module_selectors.app-insights == "yes"` (or `expected_resource_types`
includes `Microsoft.Insights/components`), the gate runs:

```python
appin_resources = az resource list -g <rg> \
    --resource-type Microsoft.Insights/components -o json
if not appin_resources:
    gaps.append("appin-existence: SPEC declared app-insights but NO ...")
```

The probe records every checked resource under `appin_health[]`. If SPEC
did NOT declare AppIn, the check is a no-op and records
`{"status":"not_required_by_spec","note":"…"}` so the auditor sees it
was considered.

> **Threadlight default:** `app-insights` should always be in
> `module_selectors`. Add `Microsoft.Insights/components` to
> `expected_resource_types`. See the threadlight-deploy observability reference (`references/observability`) for the
> drop-in `app-insights.bicep` + `log-analytics.bicep` modules and the
> postprovision script that connects the Foundry account to AppIn so
> hosted-agent traces flow.

### Step 5.7 — Bot AUTHTYPE (catches silent UAMI auth misconfig)

> **Behavioural check.** A bot can be deployed with the right Bot
> Service registration (`appType: UserAssignedMSI`, `msaAppId =
> UAMI clientId`), the right ACA running, the right JWT middleware
> alive (Step 4 channel probe returns `OK_jwt_alive`) — and STILL
> return HTTP 500 with `AADSTS7000216` on **every real Teams message**.
>
> Why? Because the `microsoft-agents-*` SDK reads
> `CONNECTIONS__SERVICE_CONNECTION__SETTINGS__AUTHTYPE` at startup to
> decide which MSAL flow to use. **If missing**, it defaults to
> `ConfidentialClient`, which demands a `client_secret` the keyless
> deploy never provisioned. Step 4's synthetic JWT probe doesn't catch
> this because the JWT middleware fires BEFORE the outbound token
> acquisition path. So the channel is "reachable" but every real
> message fails.
>
> Origin: recent pilot retrospective — 4 hours of bot-can't-talk-to-Teams.

For every Bot Service in the RG with `appType=UserAssignedMSI`, the
gate locates the matching ACA (name pattern `*bot*`), reads its env
block, and asserts the `AUTHTYPE` env var is present with the literal
string `UserManagedIdentity`:

```python
for bot_svc in deployed_bots:
    props = az("bot", "show", "-g", rg, "-n", bot_svc["name"], ...)
    if props["appType"] != "UserAssignedMSI":
        continue   # not UAMI-mode, skip
    bot_aca = next((a for a in deployed_acas if "bot" in a["name"].lower()), None)
    env = az("containerapp", "show", "-g", rg, "-n", bot_aca["name"],
             "--query", "properties.template.containers[0].env[]", ...)
    authtype = next((v for v in env if v["name"] ==
                     "CONNECTIONS__SERVICE_CONNECTION__SETTINGS__AUTHTYPE"),
                    {}).get("value", "")
    if authtype != "UserManagedIdentity":
        gaps.append(
            f"bot-authtype {bot_aca['name']!r}: appType=UserAssignedMSI "
            f"but AUTHTYPE={authtype!r} (expected 'UserManagedIdentity'). "
            f"MSAL will fall back to ConfidentialClient → AADSTS7000216 "
            f"on every Teams message."
        )
```

The probe records every checked bot under `bot_auth_health[]`. If the
SPEC did NOT declare `aca-bot`, the check is skipped silently. If
`Bot Service.appType != UserAssignedMSI` (e.g. multi-tenant w/ secret
explicitly chosen), the check is also skipped — this only enforces the
contract the threadlight pattern actually uses.

> **Quick fix when caught:**
> ```bash
> az containerapp update -g <rg> -n <bot-aca> \
>   --set-env-vars CONNECTIONS__SERVICE_CONNECTION__SETTINGS__AUTHTYPE=UserManagedIdentity
> ```
> AND patch `infra/main.bicep` (or whichever Bicep wires the bot ACA env
> block) so the next `azd provision` doesn't drop it again. See
> `foundry-teams-bot` skill § Bicep snippet — all FOUR
> `CONNECTIONS__SERVICE_CONNECTION__SETTINGS__*` vars are mandatory.

### Step 5.8 — Cosmos data realism (catches "deployed empty, agent says not found")

> **Behavioural check.** A Cosmos-backed pilot can deploy cleanly
> (`azd up` returns 0, all containers exist, MCP server reachable) and
> STILL have the agent reply "case not found" / "no records" on every
> realistic prompt — because **the containers are empty**. The eval
> dataset writes a handful of synthetic IDs as a side-effect of probe
> traffic, but the realistic golden cases that live in
> `specs/sample-data/*.json` are never loaded unless `Phase 6.5` of
> `threadlight-deploy` ran the seed step.
>
> Origin: recent pilot retrospective — document containers shipped with
> **0 documents**; case containers had only eval-probe IDs
> (`CASE-S001`, `CASE-S-007`, etc.) instead of realistic golden cases
> (`CASE-<id>`, `<example-customer>`, etc.) declared in
> `specs/sample-data/`. User
> typed realistic IDs; agent honestly reported "not found"; demo
> looked broken.

For every Cosmos container declared in SPEC § 5b with
`seed_from: sample-data` (or matching a `kyc-*`, `case-*`, `dispute-*`,
`order-*`, etc. pattern indicating it MUST hold demo data), the gate
counts documents and asserts non-zero:

```python
# Pseudocode — actual implementation in safe_check/cosmos_data_check.py
expected_seeded = [
    {"container": c["name"], "min_docs": c.get("min_docs", 1)}
    for c in spec_section_5b
    if c.get("seed_from") == "sample-data"
]

cosmos = CosmosClient(endpoint, credential=AzureCliCredential())
db = cosmos.get_database_client(spec_database_name)
for spec in expected_seeded:
    cont = db.get_container_client(spec["container"])
    # NOTE: enable_cross_partition_query was dropped in azure-cosmos>=4.15 async.
    # Cross-partition is now inferred when partition_key is omitted.
    # See threadlight-mcp-aca SKILL.md "azure-cosmos>=4.15" callout.
    count = list(cont.query_items(
        query="SELECT VALUE COUNT(1) FROM c",
    ))[0]
    if count < spec["min_docs"]:
        gaps.append(
            f"cosmos-data-realism {spec['container']!r}: {count} docs "
            f"(expected ≥{spec['min_docs']} from sample-data). "
            f"Run scripts/seed_data.py — see threadlight-deploy Phase 6.5."
        )
```

The probe records every checked container under `cosmos_data_health[]`
with `count`, `min_docs`, `pass`. Gate fails (exit 1) if ANY container
is below its declared minimum.

> **Quick fix when caught:**
> ```bash
> # Grant data-plane RBAC if not already (one-time):
> az cosmosdb sql role assignment create -g $RG -a $COSMOS \
>   --role-definition-id "00000000-0000-0000-0000-000000000002" \
>   --principal-id "$(az ad signed-in-user show --query id -o tsv)" \
>   --scope "$(az cosmosdb show -g $RG -n $COSMOS --query id -o tsv)"
> sleep 30
>
> # Run the seed:
> uv run scripts/seed_data.py
> ```
> AND patch `azure.yaml` `hooks.postdeploy` to invoke the seed
> automatically on every `azd up` (see `threadlight-deploy` SKILL.md
> § Phase 6.5 Step 3).

### Step 5.9 — Cosmos firewall pilot-posture (catches "PNA drifted to Disabled")

> **Behavioural check.** A Cosmos-backed pilot can deploy cleanly
> (`azd up` returns 0, the Cosmos account exists, the Bicep declared
> `publicNetworkAccess: Enabled`) and STILL fail at the seed step
> because some upstream actor flipped PNA back to `Disabled` —
> commonly an Azure Policy enforcement, a stray `az cosmosdb update`,
> or a Bicep that never set the property explicitly so it defaulted to
> `Disabled` on the first provision.
>
> When PNA is `Disabled`, **`ipRules` is IGNORED**. Even allowlisted
> operator workstations get HTTP 403 `Forbidden — Request originated
> from IP X.X.X.X through public internet`. The postdeploy seed
> crashes; data-realism gate (Step 5.8) then fails with empty
> containers; the agent honestly reports "case not found" on every
> realistic prompt; the demo looks broken.
>
> Origin: pilot retrospective — Bicep declared `Enabled` but the
> deployed account showed `Disabled`. ACA-MCP could still reach
> Cosmos (Azure backbone), so the agent appeared "live" — but
> nobody could ever seed it. 90 minutes lost diagnosing.

For every Cosmos account in the RG (when SPEC § 11c selects
`cosmos-db: yes`), the gate asserts `publicNetworkAccess: Enabled`:

```python
for acct in az("cosmosdb", "list", "-g", rg, ...):
    if acct["publicNetworkAccess"] == "Disabled":
        gaps.append(
            f"cosmos-firewall {acct['name']!r}: PNA=Disabled. Seed "
            f"scripts and operator workstations CANNOT reach Cosmos. "
            f"Pilot fix: az cosmosdb update --public-network-access "
            f"Enabled. Permanent fix: Bicep cosmos-db.bicep with "
            f"pilotPosture=true."
        )
```

The probe records every checked Cosmos account under
`cosmos_firewall_health[]` with `publicNetworkAccess`,
`networkAclBypass`, `ipRules`, and `status`. If the SPEC did NOT
declare `cosmos-db`, the check is skipped silently.

> **Quick fix when caught:**
> ```bash
> az cosmosdb update -g <rg> -n <cosmos-account> \
>   --public-network-access Enabled
> ```
> AND patch `infra/<your-cosmos>.bicep` to follow the `threadlight-deploy/references/azd-modules`
> pilot-posture pattern: `pilotPosture: bool = true` param defaulting
> `publicNetworkAccess: 'Enabled'` + `networkAclBypass: 'AzureServices'`
> + `ipAllowlist` (driven by `COSMOS_IP_ALLOWLIST` azd env var). See
> `threadlight-deploy/references/azd-modules` README.md § "Cosmos firewall — pilot-grade defaults"
> and `threadlight-mcp-aca` SKILL.md § "Cosmos firewall + ACA egress".

### Step 5.10 — Integration binding (catches "declared real, still wired to the mock")

> **Binding check (file-only, no `az`).** A pilot can flip a system
> integration from `mock` to `real` in SPEC § 5 / the `deployment_manifest`
> and still ship pointing at the scaffolded mock MCP endpoint — because the
> `mcp-config.json` server url/host was never re-pointed at the real backend.
> The agent then answers happily against fake data while the customer believes
> it is live. `threadlight-connect` is the leg that performs the evidence-based
> swap; this gate is the last structural backstop that the swap actually landed.

The gate reads the deployment snapshot's `deployment_manifest.integrations[]`
(each `{ "id": ..., "availability": "real" | "mock" | ... }`) and the effective
`mcp-config.json` (first of `infra/mcp-config.json`, `src/agent/mcp-config.json`,
or `mcp-config.json`). It emits **exactly one** kind of gap, and only on a
certain contradiction:

```python
integration_binding_gaps(
    integrations=[{"id": "erp", "availability": "real"}],
    mcp_config={"servers": {"erp": {"url": "https://mock.example/mcp"}}},
)
# -> ["integration erp is declared real but runtime endpoint is still mock"]
```

The helper (`integration_binding_gaps`) is deliberately conservative:

- `mock` + mock endpoint → **allowed** (the swap has not started yet).
- `real` + endpoint whose `url` / `host` / `name` carries an explicit `mock`
  marker → **gap**.
- `real` + **missing** server, or a server with **no** endpoint metadata →
  **no gap** — absence of config is never invented into a mock, and unrelated
  drift is never flagged.

The probe records `integration_binding` in the manifest
(`integrations_declared`, `mcp_config_present`, `gaps`). A snapshot that
declares no integrations, or only mock ones, contributes nothing.

### Step 6 — write `tests/postdeploy-manifest.json`

```json
{
  "phase": "post-deploy",
  "deployed_at": "2026-05-10T22:30:00Z",
  "rg": "rg-<your-process>-poc",
  "checked_selectors": ["foundry-account", "cosmos-db", "ai-search", "aca-mcp", "aca-bot", "aca-job", "workspace-ui", "app-insights"],
  "deployed_resource_types": ["Microsoft.CognitiveServices/accounts", "Microsoft.Insights/components", "..."],
  "image_probe": [
    { "name": "ca-mcp-...", "kind": "containerapp", "image": "cr...azurecr.io/.../mcp:azd-deploy-1778483950", "status": "OK" },
    { "name": "ca-job-deadline-...", "kind": "containerapp-job", "image": "cr...azurecr.io/.../deadline-watcher:azd-deploy-1778484248", "status": "OK" }
  ],
  "job_health": [
    { "name": "ca-job-deadline-...", "executions_checked": 5, "statuses": ["Succeeded","Succeeded","Succeeded","Succeeded","Succeeded"], "status": "OK" }
  ],
  "appin_health": [
    { "name": "<your-appin>", "kind": "web", "status": "OK" }
  ],
  "bot_auth_health": [
    { "bot_service": "<your-bot>", "aca": "ca-bot-<slug>", "appType": "UserAssignedMSI", "authtype": "UserManagedIdentity", "status": "OK" }
  ],
  "cosmos_firewall_health": [
    { "name": "<your-cosmos>", "publicNetworkAccess": "Enabled", "networkAclBypass": "AzureServices", "ipRules": ["1.2.3.4"], "status": "OK" }
  ],
  "integration_binding": {
    "integrations_declared": 3,
    "mcp_config_present": true,
    "gaps": []
  },
  "channels": [
    { "name": "Analyst Workspace", "type": "web", "fqdn": "ca-workspace-...azurecontainerapps.io", "status": "OK" },
    { "name": "Teams adaptive card", "type": "teams", "fqdn": "ca-bot-...azurecontainerapps.io", "status": "OK_jwt_alive" }
  ],
  "scheduled_jobs": [
    { "name": "deadline-watcher", "schedule": "*/15 * * * *", "status": "OK" }
  ],
  "gaps": []
}
```

> **`gaps` MUST be empty.** Anything else means: either fix the gap
> (preferred), or update SPEC § 11c **and** the `deployment_manifest`
> in lock-step to flip the selector to `no` with a documented
> rationale ("scheduled job deferred to v2"). **Silently shipping
> with gaps is the failure mode this whole gate exists to prevent.**

### Why both structural AND behavioural checks

The first three steps (resource types, role keywords, channel reach)
are **structural** — they answer *"is the right shape of resource
present?"*. Recent pilots failed on these and the gate caught
it.

Steps 3.5, 5.5, 5.6, and 5.7 are **behavioural** — they answer *"is the right
code running, is it not crashing, is telemetry actually landing, and can the
bot actually talk back to Teams?"*.
Recent pilots passed all structural checks but had MCP running
the helloworld placeholder, the cron failing every 15 min, and zero
traces in AppIn (because the AppIn resource was never even provisioned).
Recent pilots passed all structural checks AND the JWT-alive channel probe,
but the bot returned HTTP 500 on every real Teams message because the
`AUTHTYPE` env var was missing. Structural checks alone weren't enough;
the behavioural checks close that loop.

Step 5.10 is a **binding** check — it answers *"is a system integration we
declared `real` actually wired to a real endpoint, or still pointing at the
mock?"*. A pilot can pass every structural and behavioural check and still be
answering against fake data because the `mcp-config.json` was never re-pointed
after the mock→real swap. It only fires on the certain contradiction (declared
real + provably-mock endpoint), so it adds no noise.

Both layers are cheap (single `az` call per resource) and run on the
same schedule (post-deploy hook). There's no scenario where you want
one but not the other — the gate fails fast on either.

---

## Selector → resource type map (canonical)

The `deployment_manifest.expected_resource_types[]` list a
`threadlight-design` author writes is mechanically derived from this
table. Safe-check uses the same table for the post-deploy diff.

| Selector | Expected `Microsoft.*` resource types |
|---|---|
| `foundry-account` | `Microsoft.CognitiveServices/accounts` |
| `cosmos-db` | `Microsoft.DocumentDB/databaseAccounts` |
| `ai-search` | `Microsoft.Search/searchServices` |
| `app-insights` | `Microsoft.Insights/components` + `Microsoft.OperationalInsights/workspaces` |
| `acr` | `Microsoft.ContainerRegistry/registries` |
| `uami` | `Microsoft.ManagedIdentity/userAssignedIdentities` |
| `aca-environment` | `Microsoft.App/managedEnvironments` |
| `aca-mcp` | `Microsoft.App/containerApps` (1+ named `*mcp*`) |
| `aca-bot` | `Microsoft.App/containerApps` (1+ named `*bot*`) **AND** `Microsoft.BotService/botServices` |
| `aca-job` | `Microsoft.App/jobs` (1 per cron entry) |
| `workspace-ui` | `Microsoft.App/containerApps` (1+ named `*workspace*` or `*ui*`) |
| `event-grid` | `Microsoft.EventGrid/topics` (or `systemTopics`) |
| `service-bus` | `Microsoft.ServiceBus/namespaces` |
| `key-vault` | `Microsoft.KeyVault/vaults` (only if explicitly `yes` — keyless-by-default) |
| `storage-blob` | `Microsoft.Storage/storageAccounts` |
| `foundry-iq-index` | `Microsoft.Search/searchServices` (typically same as `ai-search`) |

---

## Windows-specific quirks (BAKED IN)

These are **must-handle** on Windows shells running Azure CLI; they
silently break naive `subprocess.run(["az", ...])` calls. The shipped
`safe_check.py` includes all three workarounds.

### 1. `az` is `az.cmd`, not `az.exe` — needs `shell=True`

`subprocess.run(["az", "resource", "list", ...])` on Windows fails with
`[WinError 2] The system cannot find the file specified` because Python
won't traverse `PATHEXT` for a non-`.exe`. Use:

```python
subprocess.run(["az", "resource", "list", ...], shell=True, capture_output=True, text=True, check=True)
```

`shell=True` lets cmd.exe resolve `az.cmd` from `PATHEXT`. Yes,
shell=True is normally an injection risk — here all args are
hard-coded or come from `azd env get-value` (not user input).

### 2. `az bot list` does NOT exist

The Bot Service CLI exposes `az bot show -n <name> -g <rg>` per
resource, not a list. To enumerate bots in a RG, use the generic
resource API:

```bash
az resource list -g <rg> --resource-type Microsoft.BotService/botServices -o json
```

### 3. `az` honors `AZURE_CONFIG_DIR` only if env vars set in *parent*

The Python process inherits parent env vars, but if `AZURE_CONFIG_DIR`
isn't set in the shell that launches `python3 tests/safe_check.py`,
`az` falls back to `~/.azure` and reads the wrong tenant. Per
`threadlight-tenant-isolation`: set both `AZURE_CONFIG_DIR` and
`AZD_CONFIG_DIR` in the shell before invoking this gate.

The CLI resolves and logs the selected account's canonical tenant + subscription,
then pins all parent resource reads to that subscription without changing the
global account. Missing/invalid account context is a gap (exit `1`), not a
fallback to collector declarations. Governance registration/invocation requires
the independently observed target to match the full parent tenant/subscription/RG.
See [the exact scope contract](references/governance-probe.md#exact-target-and-configuration-contract).

---

## Bot health-check semantics

A bot ACA returning HTTP 401 with body `{"error": "Authorization header
not found"}` from `POST /api/messages` is the **healthy "alive and
rejecting" state**. The microsoft-agents SDK's
`jwt_authorization_middleware` is correctly enforcing Bot Framework
token validation. `safe_check.py` records this as `"status":
"OK_jwt_alive"`, NOT a gap.

To smoke-test the bot end-to-end, use either:

- the Bot Framework Emulator (local, manual), or
- a Teams sideload via the generated `teams_package/manifest.json`

Both are out of scope for this gate (covered by `foundry-teams-bot`).

---

## Hooking into `azd up`

Add to `azure.yaml`:

```yaml
hooks:
    predeploy:
        shell: pwsh
        run: python3 tests/safe_check.py --phase pre-deploy
    postdeploy:
        shell: pwsh
        run: |
            cd scripts
            uv sync --frozen --quiet
            uv run postdeploy.py     # existing seed script
            cd ..
            python3 tests/safe_check.py --phase post-deploy
```

`predeploy` exits 1 → `azd deploy` aborts before the `docker build`,
saving 5+ minutes of wasted ACR push when a service is missing.

`postdeploy` runs after `azd up` reports success — but before the human
declares "PoC complete". A non-zero exit here is the **single most
important signal** in the threadlight toolchain: it means SPEC said one
thing and Azure shipped another. Don't dismiss it.

---

## Anti-pattern: "the agent runs in the portal so we're done"

The PoC is **NOT done** when:

- Only the hosted agent + 1 MCP ACA are deployed but SPEC § 11c
  declared more (`aca-bot`, `aca-job`, `workspace-ui`).
- The smoke probe / eval invokes the agent successfully but the
  agent's deployed surface area doesn't match SPEC § 8 channels.
- Bicep modules are present in `infra/` but not wired into
  `main.bicep` (orphans).
- Source folders exist under `src/` but aren't declared in
  `azure.yaml` services.
- `tests/postdeploy-manifest.json` doesn't exist or has non-empty
  `gaps[]`.

If any of the above is true, the PoC is **partial**. Communicate that
honestly to the user (with the gap list from `safe-check`) instead of
declaring victory.

> **What comes after a green safe-check.** A green `--phase post-deploy`
> manifest is the **entry condition** for `threadlight-production-ready`
> — the advisory production-readiness gate that walks 13 cross-cutting
> pillars (network, AGT, IAM, secrets, observability, evals, RAI, HITL,
> supply-chain, cost, reliability, SRE handover, model lifecycle) and
> produces a customer-facing hand-off report. If the pilot is heading
> into customer architecture review, run
> `python skills/threadlight-production-ready/scripts/production_ready.py`
> next. **Recommended ordering: green safe-check → `microsoft-foundry` (so
> the continuous-evals pillar scores `pass` from real eval evidence) →
> `threadlight-production-ready`.** Production-readiness will still run
> without recent evals — those checks simply degrade to `not-verified`.
> The skill also reads `tests/postdeploy-manifest.json` and refuses to
> run if it's stale (>24h) or hash-mismatched with the current
> deployment.

---

## See Also

| Skill | Use When |
|-------|----------|
| [`threadlight-design`](../threadlight-design/) | Authors the `deployment_manifest{}` block in `specs/manifest.json` that this skill consumes |
| [`threadlight-deploy`](../threadlight-deploy/) | Invokes this skill at `predeploy` and `postdeploy` hooks; the canonical implementation of its Phase 3 / Phase 3.5 gates |
| [`threadlight-production-ready`](../threadlight-production-ready/) | **Runs after a green `--phase post-deploy`.** Advisory production-readiness scorecard + uplift plan + customer-facing hand-off package (Citadel spoke / AGT v4 / AI gateway / 13 cross-cutting pillars). Reads `tests/postdeploy-manifest.json` as a pre-flight binding |
| [`threadlight-demo-data-factory`](../threadlight-demo-data-factory/) | Produces seed JSON / database fixtures whose presence safe-check verifies in the post-deploy phase |
| [`threadlight-event-triggers`](../threadlight-event-triggers/) | Produces ACA Job / Function / consumer receivers whose deployment status (last 5 executions) safe-check probes |
| [`threadlight-hitl-patterns`](../threadlight-hitl-patterns/) | Produces the bot + audit trail that safe-check verifies for channel reachability (SPEC § 8) |
| [`threadlight-workspace-ui`](../threadlight-workspace-ui/) | Produces the operator workspace whose static-site / Easy Auth wiring safe-check probes |
| [`microsoft-foundry`](https://github.com/microsoft/azure-skills/tree/v1.2.147/.github/plugins/azure-skills/skills/microsoft-foundry) | Runs *after* safe-check passes — quality/behavioural eval is meaningless on a half-deployed surface |
| [`threadlight-tenant-isolation`](../threadlight-tenant-isolation/SKILL.md) | `AZURE_CONFIG_DIR` setup that `safe_check.py` relies on for correct-tenant `az` calls |
| [`threadlight-deploy/references/azd-modules`](../threadlight-deploy/references/azd-modules/README.md) | Module library and canonical Bicep selector vocabulary the pre-deploy check uses |

## References

- [`../_shared/foundry-autopilot.md`](../_shared/foundry-autopilot.md) — evidence a reviewer should expect for a Foundry autopilot blueprint (preview): offline items this repo checks, live items that need a Frontier tenant
- `scripts/safe_check.py` — the single-file CLI implementation
