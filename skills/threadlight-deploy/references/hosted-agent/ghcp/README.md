> **Threadlight-owned reference.** Threadlight-owned GitHub Copilot SDK (GHCP) hosted-agent template. The official `azure-hosted-copilot-sdk` skill was retired; the official [microsoft-foundry deploy guidance](https://github.com/microsoft/azure-skills/blob/v1.2.147/.github/plugins/azure-skills/skills/microsoft-foundry/foundry-agent/deploy/deploy.md) remains the authority for `azd` deploy. This reference keeps only the GHCP Invocations container template.
>
> Provenance: ported from `aiappsgbb/awesome-gbb@7f1de882` `skills/ghcp-hosted-agents/SKILL.md (+ references/)` (MIT License, Copyright (c) 2026 AI Global Black Belts — Microsoft). See [PROVENANCE.md](PROVENANCE.md). Sibling-skill names were rewritten to Threadlight or official `azure-skills` equivalents; skills without a mapping remain residual awesome-gbb names (see `skills/_shared/skill-dependencies.json`).

# GHCP SDK Hosted Agents on Foundry

Deploy Foundry hosted agents using the **GitHub Copilot SDK** with BYOK
(Bring Your Own Key) authentication. No `GITHUB_TOKEN` required. Uses the
**Invocations protocol** (GA, version `2.0.0`) with SSE streaming for
unlimited tool-loop duration.

> **GA migration (v2.0.0).** This skill now uses the unified single-file
> `azure.yaml` deploy shape shared with `threadlight-deploy/references/hosted-agent/maf` — the old
> two-file `agent.yaml` + separately-wired `azure.yaml` contract, the
> remote-build/manual `services:` wiring, and the tenant-ID-env deploy hook
> are all retired.
> See § "azure.yaml (unified GA deployment)" and § "Identity & RBAC for
> hosted agents" below.
>
> **Identity correction (2026-11-11, live).** The hosted agent runs as an
> Entra **agent identity** (`instance_identity` in `azd ai agent show`), which
> stayed the same across agent versions. Model inference needs only
> **Cognitive Services OpenAI User** on the Foundry **account**; the earlier
> "Foundry User at BOTH scopes" contract (v2.0.9) was broader than needed. A
> session that already received a 401 keeps failing after the grant, which
> likely explains the earlier single-scope failures; use a new session. See
> § "Identity & RBAC for hosted agents".

## When to Use GHCP SDK Instead of MAF

**Shared deployment, distinct runtime.** Select/review the consumer against
the [hosted contract](../maf/references/hosted-contract.json).
The MAF private BASIC evidence does not certify this GHCP/Invocations variant.
Keep its BYOK identities and permissions; do not copy the MAF implicit-access
assumption to a different account-level call.

The optional Python invoker now requires a durable `record` callback, or
`INVOCATION_EVIDENCE_FILE` for the CLI. Package the canonical
[operation evidence helper](../maf/references/python/operation_evidence.py)
beside it. It retains intent/HTTP metadata, rejects truncated or malformed SSE,
and treats the template runtime's `invocation_id` as a custom ID, not proof of
a retrievable Foundry response. Reconcile an uncertain effect; never repeat it
merely to recover output. See the [recovery contract](../maf/references/operation-recovery.md).

| Consideration | MAF | GHCP SDK |
|---------------|-----|----------|
| **Auth** | `DefaultAzureCredential` → `FoundryChatClient` | BYOK: `DefaultAzureCredential` → bearer token |
| **Protocol** | Responses API (request/response) | Invocations (SSE streaming) |
| **Tool loop limit** | ~120s (Foundry gateway timeout) | ♾️ (SSE keeps connection alive) |
| **Per-query overhead** | Low (1-3 internal turns) | High (20-34 internal tool calls per query) |
| **Skill discovery** | `SkillsProvider.from_paths()` (recommended) **OR** inline concat (legacy) | `SkillsProvider` (default) |
| **Custom tools** | `@tool` decorator | Not supported (use MCP servers instead) |
| **Toolbox** | `MCPStreamableHTTPTool` (was `client.get_toolbox()`, removed 1.3.0) | Not directly available |
| **Maturity** | Production-proven | Validated (identical eval scores) |

**Use GHCP SDK when:**
- Slow tools mask the per-query overhead: web scraping, long-running tools, or multi-site scans.
- You need streaming progress events to the caller for workflows that run beyond the ~120s Responses gateway limit.
- The workload is a browser-automation scraper: Playwright/tool calls take 30-60s each, so GHCP SDK orchestration overhead is acceptable.

**Use MAF when:**
- Tools are fast: data queries, MCP retrieval, or single-shot tools where orchestration overhead dominates latency.
- You need the faster runtime path; field measurements show MAF at **~19s** vs GHCP SDK at **>220s** for the same fast-MCP workload (~10x faster).
- Agent needs custom `@tool` functions, Foundry Toolbox (`web_search`, `code_interpreter`), or simpler deployment.

---

## ⚠️ Performance Caveat: Per-Query Overhead

Each `CopilotClient` query generates **20-34 internal tool calls** for planning,
skill discovery, tool selection, and related orchestration.
That happens regardless of how many user-facing tool calls the agent actually makes.
The overhead lives in `CopilotClient` itself; `SkillsProvider` is **NOT** the cause.
Removing `SkillsProvider` does not eliminate the extra internal turns.
Field measurement on an identical agent (`gpt-5.4`, same MCP tool set, same query)
ran in **~19s on MAF** but **>220s on GHCP SDK** when MCP tools were fast.
The overhead is masked when tools are slow: browser-automation Playwright calls take
30-60s each, so 20 internal calls vanish in the noise.
Decision rule: if your slowest tool is <2s, you almost certainly want MAF.
If your slowest tool is >30s and you need streaming progress events to the caller,
GHCP SDK is the better fit.

> **Note on `SkillsProvider` cost (both runtimes).** `SkillsProvider` is
> **not** GHCP-only — MAF supports it equally well via
> `context_providers=[skills_provider]` (see `threadlight-deploy/references/hosted-agent/maf`
> § Skill Loading). On both runtimes, `SkillsProvider` itself adds only
> **+1 `load_skill` round-trip per skill the agent activates per query**
> (typically 1-3 per query). The 20-34-call overhead above is the
> `CopilotClient` runtime, an entirely separate concern.

---

## Runtime Pattern (GHCP SDK + Invocations)

**Copy the reference template** at `references/container.py` into the project root.
Then adapt `_load_mcp_servers()` for your MCP server configuration.

The template provides:
1. `_init_byok()` / `_get_provider()` — BYOK auth with `DefaultAzureCredential`
2. `_conversation()` — one `CopilotClient` per container and one Copilot session per
   Foundry `agent_session_id` (same id continues the conversation, a different id
   never sees it); without an id each invocation gets a fresh session that is
   disconnected and then deleted from disk (`client.delete_session`). Keyed
   sessions use the Foundry id as the Copilot session id, so
   `resume_session(id)` restores the conversation after LRU eviction
   (`COPILOT_MAX_SESSIONS`, default 16) or the 45-minute reopen (fresh BYOK
   token); those only disconnect and keep the transcript on disk, at most
   `COPILOT_MAX_DORMANT_SESSIONS` (default 4x the cache) of them, oldest deleted
   first. Turns are serialised per session. The
   container-wide `FOUNDRY_AGENT_SESSION_ID` is not a conversation key: sharing one
   session made every eval row join one conversation in the 2026-11-07 live run.
   A body with `"new_conversation": true` (what `evals/run_evals.py` sends per
   row) always gets a fresh session and leaves the caller's session untouched.
   Opening a keyed session first asks `client.get_session_metadata(id)` (O(1)
   lookup in `github-copilot-sdk` 1.0.x): no stored session means a plain
   `create_session` with one INFO line, so a new Foundry session no longer
   triggers a failing `resume_session` and its SDK "Session not found"
   traceback. A stored session that fails to resume is retried once (WARNING
   with the error class); if it still fails the turn returns a clear
   `Could not resume conversation ...` error (SSE `error` event, or `Error: ...`
   text with `"stream": false`) and the history stays on disk. It is never
   silently replaced by an empty conversation; the next turn tries again
3. `_stream_response()` — Subscribes to session events, yields SSE. An event
   whose SDK `to_dict()` fails (github-copilot-sdk 1.0.x usage fields) is
   skipped or reduced to its text by `_event_payload()` instead of ending the stream
4. `_final_answer_response()` — `{"input": "...", "stream": false}` returns only
   the final answer as `text/plain` (newline heartbeats while the agent works).
   Foundry evaluations use it: the full SSE stream is 200-300 KB per case
5. `handle_invoke()` — `@app.invoke_handler` that returns `StreamingResponse`

```
container.py → CopilotClient + InvocationAgentServerHost → port 8088
  ├── BYOK auth (ai.azure.com scope)
  ├── Skills via skill_directories parameter
  ├── MCP servers via mcp_servers parameter
  └── SSE streaming (no timeout on long tool loops)
```

**Key points:**
- `FOUNDRY_PROJECT_ENDPOINT` is **injected by the platform** — never declare it
  under the `azure.yaml` agent service's `environmentVariables` list (see
  § "azure.yaml (unified GA deployment)")
- BYOK scope is `https://ai.azure.com/.default` — NOT `cognitiveservices.azure.com`
- Token is static per session — `_get_provider()` mints fresh token each session creation
- `working_directory` should be `$HOME` (hosted agents sandbox filesystem at home dir)
- `system_message` requires dict format: `{"mode": "replace", "content": "..."}`
- `PermissionHandler.approve_all` auto-approves tool calls (required for unattended agents)

---

## Why Invocations Protocol (Not Responses)

The GHCP SDK can also run behind `ResponsesHostServer` using `GitHubCopilotAgent`:

```python
# ⚠️ This pattern DOES NOT WORK for long tool loops on Foundry
from agent_framework_foundry_hosting import ResponsesHostServer
from agent_framework.github import GitHubCopilotAgent

agent = GitHubCopilotAgent(...)
server = ResponsesHostServer(agent)
server.run()
```

**Why it fails:** `GitHubCopilotAgent.send_and_wait()` blocks until the full response
completes. Default timeout is 60s (configurable). But **Foundry's gateway has a ~120s
hard timeout** on non-streaming responses. Any tool-heavy workflow (web scraping,
multi-site scanning) taking >120s returns a gateway timeout.

**Invocations protocol solves this:** SSE events stream continuously, keeping the
connection alive. A query using 50+ tool calls over 5 minutes works perfectly because
events flow throughout.

| Approach | Max Duration | Why |
|----------|-------------|-----|
| ResponsesHostServer + send_and_wait | ~120s | Foundry gateway timeout on non-streaming |
| InvocationAgentServerHost + SSE | Unlimited | Events stream continuously |

**Critical:** the `azure.yaml` agent service must declare `protocol: invocations`
only — do **not** add a `responses` protocol entry. `InvocationAgentServerHost`
only serves `/invocations`; the `/responses` path returns 404 even if declared.
See the troubleshooting row **"responses protocol not declared" (bot 400)** —
dual protocols don't work. **WHY:** `InvocationAgentServerHost` is the only
server type the GHCP SDK runtime ships with; serving Responses requires
switching to the MAF runtime (`ResponsesHostServer`) entirely. External
callers (bot, eval scripts) must POST to the Invocations SSE endpoint
directly, or use `azd ai agent invoke --protocol invocations`. If you need
`oai.responses.create()` for a Teams bot, use MAF runtime instead.

---

## pyproject.toml

**Copy** `references/pyproject.toml` into your project root and update `name` and `version`.

**Notes:**
- `microsoft-copilot-sdk` (2.x) provides `CopilotClient`, session management, event types; `--sdk-line v1` swaps it for `github-copilot-sdk==1.0.1`
- `azure-ai-agentserver-invocations` provides `InvocationAgentServerHost`
- `azure-ai-agentserver-invocations==1.3.0` provides `InvocationAgentServerHost` and, for the opt-in voice front-end, `VoiceAgentServerHost`
- `azure-ai-agentserver-core` pinned EXACT (`==2.3.0`) — a transitive dep of `-invocations` (`>=2.3.0,<3.0.0`); the exact pin stops a core minor release from silently changing fresh container builds
- `azure-identity` pinned to avoid pulling beta versions
- `prerelease = "if-necessary-or-explicit"` needed for beta agentserver package

---

## Dockerfile

**Copy** `references/Dockerfile` and `references/requirements.lock` into your
project root, with `references/dockerignore` as `.dockerignore`. The Dockerfile
installs the hashed lock with `--require-hashes`, so the build fails if
`requirements.lock` is missing. No other changes needed for most agents.
The image uses an MCR base (remote ACR Tasks builds hit Docker Hub anonymous pull
limits) and its `COPY`/`CMD` name the entrypoint `container.py`; keep that name.

## Canonical pilot scaffold

`references/pilot/` is the complete azd project for a Threadlight pilot: GHCP
hosted agent on Foundry plus the mock MCP server on Azure Container Apps.

| File | Contract |
|---|---|
| `azure.yaml` | `azure.ai.agent` + `containerapp` services, both `remoteBuild: true`; `postdeploy` hook |
| `infra/main.bicep` | Foundry account + project (system identity), model deployment, ACR, ACA, Log Analytics; every role assigned by GUID, including the deployer's Foundry User (`53ca6127-db72-4b80-b1b0-d745d6d5456d`) at project scope and at account scope (Foundry evaluations call the judge model on the account endpoint); the App Insights project connection (category `AppInsights`) that makes Foundry inject `APPLICATIONINSIGHTS_CONNECTION_STRING` into the hosted agent; `tags` parameter |
| `infra/main.parameters.json` | tags from `THREADLIGHT_OWNER`, `THREADLIGHT_PURPOSE`, `THREADLIGHT_DISPOSABLE` azd env values, plus `THREADLIGHT_EXTRA_TAGS` (`"k=v k2=v2"`, merged into every resource and the resource group) |
| `mcp/Dockerfile`, `mcp/server.py`, `mcp/requirements.lock` | MCR base, exact hashed `mcp==1.30.0` (`--require-hashes`; mcp 2.x removes `mcp.server.fastmcp`), `SAMPLE_DATA_DIR` env (no path walk), `tool=` log lines for server-side proof |
| `dockerignore` | allowlist root `.dockerignore` (repo-root build context exceeds the ACR tar limit otherwise) |
| `hooks/postdeploy.sh` | grants the agent identity Cognitive Services OpenAI User by GUID on the Foundry account (least privilege for inference) |

Replace `__PROJECT_NAME__`, `__AGENT_NAME__` and `__AGENT_DESCRIPTION__`. Copy
`mcp/` to `src/mcp/`, the agent files to `src/agent/` and `dockerignore` to
`.dockerignore`. No local Docker daemon or registry login is needed.

---

## Optional voice front-end (Foundry Hosted Voice, preview)

[Microsoft Learn: use a hosted agent as the conversation engine in a voice-based agent](https://learn.microsoft.com/azure/foundry/how-to/voice-first-with-hosted-agent).
A managed `kind: voice` wrapper (Voice Live) owns microphone audio, speech
recognition, turn detection, synthesis and playback interruption. It talks to
this hosted agent through **Voice Live Bridge Protocol 1.0** on `/invocations_ws`
and sends the caller's finalised text as `user.message`. The agent answers with
the final message of one turn of the **same** Copilot session logic as
`/invocations`, so the model, instructions, skills, MCP tools and any
governance stay here; the wrapper carries none of them.

It is generated only on an explicit, preview-acknowledged user opt-in (SPEC § 11e
`voice_frontend: hosted-voice` with `voice_opt_in_source: user`,
`voice_opt_in_evidence`, `preview_acknowledged: true`; item 2c of
[`foundry-only-agents.md`](../../../../_shared/foundry-only-agents.md)).
`generate_only.py` then emits:

- on the hosted target: a second protocol `invocations_ws` `1.0.0`, metadata
  `voiceLiveCompatible: "true"` and `bridgeProtocolVersion: "1.0"`, and
  `THREADLIGHT_VOICE_BRIDGE=1`, which makes `container.py` serve the Bridge with
  the typed `VoiceAgentServerHost` from `azure-ai-agentserver-invocations==1.3.0`
  (it still serves `/invocations` for text);
- a `<agent>-voice` service: `kind: voice`, `uses: [ai-project, <agent>]`,
  `conversationEngine: {type: hosted_agent, name: <agent>}`, 24 kHz PCM audio,
  server VAD, `azure-speech` transcription and the SPEC `voice_name`, default
  `en-US-AvaMultilingualNeural` (`references/pilot/voice.azure.yaml`). Multilingual
  voices speak the auto-detected language of the text
  ([Learn](https://learn.microsoft.com/azure/ai-services/speech-service/language-support#text-to-speech-voices));
  for a mainly Italian line choose one whose primary locale is Italian, such as
  `it-IT-IsabellaMultilingualNeural`. A monolingual voice reads every language
  with its own pronunciation;
- `requiredVersions` azd `>=1.32.0` and `azure.ai.agents` `>=1.0.0-beta.13`;
- with SPEC `voice_hold_text`, `THREADLIGHT_VOICE_HOLD_TEXT` (one fixed hold
  message). Without it the container picks the hold message in the caller's
  language from the recognised words (English, Italian, Spanish, French, German,
  Portuguese, Greek; English when unsure).

`azure.ai.agents` 1.0.0 refuses to package the wrapper with
`preview feature "agents.voice" is disabled` unless
`AZD_ALPHA_ENABLE_AGENTS_VOICE=true` is exported before `azd deploy` (observed
2026-11-10; Learn states that public-preview voice options need no private-preview
variable, so this extension gate is not documented there).

Bridge behaviour in `container.py`:

| Bridge event | Container behaviour |
|---|---|
| `session.start` (`protocol_version` `1.0`) | `session.ready`; another version gets `session.rejected` `protocol_mismatch`; no Copilot client gets `startup_failed` |
| `user.message` | `response.created`, then one Copilot turn; while it runs, a hold message (`THREADLIGHT_VOICE_HOLD_TEXT`, or localized) as its own `response.output_text.done` item before each Voice Live deadline; then the final assistant message, markdown markup removed, and `response.done` |
| empty or oversized text, too many queued turns | `response.none` (`empty_input`, `input_too_large`, `capacity_exceeded`) |
| failed turn | `error` with the `response_id` (`generation_failed` or `empty_answer`) |
| `user.barge_in`, `response.cancelled`, `response.timeout` | cancel the active turn and `abort()` the Copilot turn; no further output for that response |
| `session.end`, disconnect | cancel turns, close the call's Copilot session and delete its transcript |

One voice call is one Copilot conversation keyed per WebSocket (never the
container-wide `FOUNDRY_AGENT_SESSION_ID`); a reconnect starts a new conversation.
`heard_text` from a barge-in is not written back into the Copilot transcript.
Each spoken turn reaches Copilot as a short host note followed by `Caller: <text>`.
The note asks the agent to answer in the same language as the caller, every word
including labels and decision names (review on 2026-11-12: Italian calls had an English hold
message and English labels). It also says the words
come from speech recognition, that identifiers may have
lost their separators or spacing (the 2026-11-11 voice evaluation heard a spoken
`R M A 2026 1 0 4 4 1 8` as `RMA2026104418`, and the agent's lookup found nothing),
that the agent restores the format its tools expect and asks the caller to spell
the identifier if a lookup still fails, and that spoken answers stay short.
Voice Live fails a response with `response_timeout:first_output` when no output
arrives before the `first_output_ms` / `idle_ms` deadlines it announces in
`session.start` (30 s each in the live run). A returns-triage turn with MCP tool
calls hit exactly that on 2026-11-10, so the container speaks the hold message
after `THREADLIGHT_VOICE_HOLD_SECONDS` (default 4 s, at most half of
`first_output_ms`) and again before each `idle_ms` deadline. `max_duration_ms`
(120 s announced) still caps a turn.

Proof boundaries:

- `skills/threadlight-deploy/tests/test_ghcp_voice_bridge.py` drives the real
  Voice host with a fake Copilot client: local Bridge handling only.
- After deploy, run the official `microsoft-foundry` managed-voice smoke test
  (`foundry-agent/create/scripts/smoke_test_voice.py`, see
  [voice-agent-smoke-test.md](https://github.com/microsoft/azure-skills/blob/v1.2.147/.github/plugins/azure-skills/skills/microsoft-foundry/foundry-agent/create/references/voice-agent/prompt-and-hosted-voice-smoke-test.md)) against `<agent>-voice`. It proves the
  wrapper-to-agent path and a completed response with transcript and audio.
- Speech recognition, outcome correctness, latency, barge-in and cost per call
  on scripted synthetic callers (16 kHz, 8 kHz telephony band, noise; English,
  Italian, Greek) are measured by the voice harness
  [`threadlight-loadtest/scripts/voice_eval.py`](../../../../threadlight-loadtest/SKILL.md#voice-workload-harness-scripted-spoken-calls).
- Real microphones and phones, human voices, accents, perceived voice quality
  and venue latency are **not validated** by any of these; test with human
  callers before claiming them.
- The MAF runtime has no Bridge handler: a voice front-end on MAF is not
  generated. Voice agents are preview and region-limited
  ([supported regions](https://learn.microsoft.com/azure/foundry/agents/concepts/limits-quotas-regions#supported-regions)).

## BYOK Authentication Deep Dive

BYOK (Bring Your Own Key) lets `CopilotClient` use your Foundry model deployment
instead of GitHub's hosted models. No `GITHUB_TOKEN` needed.

### How It Works

```
CopilotClient.create_session(provider={...})
  └── Routes LLM calls to your Foundry project endpoint
      └── Uses bearer token from DefaultAzureCredential
          └── Scope: https://ai.azure.com/.default
```

### Provider Configuration

The template targets **Microsoft Copilot SDK 2.x** (`microsoft-copilot-sdk==2.0.6`,
formerly `github-copilot-sdk`). SDK 2.x no longer accepts the singular
`provider` session option: a model is a **named provider connection** plus a
**model definition** under `inference`, selected as `<provider>/<id>`
([Named provider connections and model definitions](https://github.com/microsoft/copilot-sdk/blob/main/docs/v2-breaking-changes.md#named-provider-connections-and-model-definitions)).

```python
inference = {
    "providers": [{
        "name": "foundry", "type": "openai", "wire_api": "responses",
        "base_url": f"{FOUNDRY_ENDPOINT}/openai/v1",       # or MODEL_GATEWAY_URL (private profile)
        "bearer_token_provider": get_token,               # raw Entra token, scope https://ai.azure.com/.default
    }],
    "models": [{"provider": "foundry", "id": MODEL, "model_id": MODEL, "wire_model": MODEL}],
}
session = await client.create_session(model=f"foundry/{MODEL}", inference=inference,
                                      github={"capi": {"enabled": False}}, ...)
```

- `bearer_token_provider` is called before each outbound model request, so a
  long-lived keyed session never sends an expired token; it is re-registered on
  every `create_session`/`resume_session` ([Provider routing on resume](https://github.com/microsoft/copilot-sdk/blob/main/docs/v2-breaking-changes.md#provider-routing-on-resume)).
- `github.capi.enabled=False` keeps the catalog BYOK-only.
- Tested locally (Nov 2026) with the real SDK 2.0.1 and runtime 1.0.114 against a
  synthetic Responses endpoint: every model call goes to `<base_url>/responses`
  with the Entra bearer (`tests/test_ghcp_sdk2_native.py`). Latency on 2.x is not
  yet measured; the table below is the 1.0.x line.

**`sdk_line: v1` escape hatch.** `generate_only.py --sdk-line v1` keeps
`github-copilot-sdk==1.0.1` (`references/sdk-v1/requirements.lock` and
`Dockerfile`) for pilots that need it, for example the Microsoft Agent Framework
Copilot adapters, which require `github-copilot-sdk<2.0`
([agent-framework-github-copilot](https://pypi.org/project/agent-framework-github-copilot/)).
`container.py` detects the installed line and uses the 1.0.x shape there:
`ProviderConfig(type="azure", base_url=<bare project endpoint>, wire_api="responses", bearer_token=...)`.

### Provider shape decision matrix (1.0.x line)

Measured against `gpt-5.4-mini` on a live Foundry project (May 2026), `github-copilot-sdk` 1.0.x:

| `type` | `base_url` suffix | Result | Latency |
|--------|-------------------|--------|---------|
| `"azure"` | bare endpoint | ✅ **Recommended on 1.0.x** | ~2.6s |
| `"azure"` | `/openai/v1/` | ✅ Works | ~7.9s |
| `"openai"` | `/openai/v1/` | ✅ Legacy compat | ~6.9s |
| `"openai"` | bare endpoint | ❌ `400 Missing api-version` | n/a |

### Common BYOK Mistakes

| Mistake | Symptom | Fix |
|---------|---------|-----|
| Wrong scope | 401 Unauthorized | Use `ai.azure.com` not `cognitiveservices.azure.com` |
| `type="openai"` + bare endpoint | `400 Missing api-version` | Either switch to `type="azure"` + bare, or append `/openai/v1/` |
| Token not refreshed | 401 after ~1h | 2.x: use `bearer_token_provider` (called per request); 1.0.x: mint a fresh token per session in `_get_provider()` |
| Permission error during deploy or invoke | 403 / `PermissionDenied` | Hard FAIL except the exact immediate-post-active readiness envelope documented under § "Invoking the Agent". That narrow case retries the same path; all others require root-cause investigation. The two required instance grants (account + project) are a documented prerequisite, not an invoke-time workaround - do not add further grants to route around a failure |

---

## CopilotClient Session Parameters

```python
# SDK 2.x: the client mode is mandatory. mode="empty" disables ambient shell and
# host-file tools; each session opts in through tools.available_tools
# (Explicit client mode; docs/setup/multi-tenancy.md#mode-empty upstream).
client = CopilotClient(mode="empty",
                       runtime=RuntimeConnection.for_default(base_directory=STATE_DIR),
                       github={"use_logged_in_user": False})
await client.start()

session = await client.create_session(
    model=f"foundry/{MODEL}",              # <provider>/<model id>
    inference=inference,                   # see "Provider Configuration"
    github={"capi": {"enabled": False}},
    system_message={"mode": "replace", "content": "You are a helpful assistant."},
    skills={"enabled": True, "directories": ["/app/skills"]},
    mcp={"servers": {"playwright": {"type": "http", "url": "https://my-mcp.azurecontainerapps.io/mcp",
                                    "tools": ["*"]}}},   # dict keyed by server name
    tools={"available_tools": ["mcp:*", "custom:*", "builtin:skill"]},
    working_directory=str(Path.home()),    # Must be $HOME for hosted agents
    events={"streaming": True},
    permissions={"on_request": PermissionHandler.approve_all},
)
```

The 2.x wheel does not bundle the native runtime. The `Dockerfile` stages the
release the installed SDK pins at build time (`python -m copilot download-runtime
--in-process`, checked against the release SHA256SUMS) under
`COPILOT_CLI_EXTRACT_DIR=/opt/copilot-runtime`, because hosted agents run with
`HOME=/home/session` and a build-time `~/.cache` would not be found; it then sets
`COPILOT_SKIP_CLI_DOWNLOAD=1`. The plain template hosts the runtime in process
(the 2.x default); the governed host uses one spawned stdio runtime per
invocation so cleanup can stop and reap what it owns.

### Session Event Types

| Event Type | Meaning | Action |
|------------|---------|--------|
| `SESSION_IDLE` | Response complete | Stop streaming, yield `done` event |
| `SESSION_ERROR` | Agent error | Yield error event, stop |
| `assistant.message` | Final assistant response | Contains full response text |
| `assistant.message_delta` | Streaming content chunk | Accumulate for progressive display |
| `assistant.streaming_delta` | Raw streaming delta | Lower-level than message_delta |
| `assistant.reasoning` | Reasoning trace | Full reasoning block |
| `assistant.reasoning_delta` | Reasoning chunk | Streaming reasoning |
| `tool.execution_start` | Tool call started | Log for debugging |
| `tool.execution_complete` | Tool call finished | Log for debugging |
| `assistant.turn_start` | New turn | Track turn count |
| `assistant.turn_end` | Turn complete | May have more turns |
| `assistant.usage` | One model call finished | Duration, time to first token, tokens → `chat <model>` span |
| `model.call_failure` | One model call failed | HTTP status (429 = throttled) → failed `chat <model>` span |

### Tool allowlist (no Copilot CLI built-ins by default)

A Copilot SDK session otherwise also exposes the CLI built-ins (`bash`,
`create`, `edit`, `web_fetch`, `task`, `sql`, `view`, `glob`, `grep`, ...): a
local probe listed 17 tools for a session with one MCP tool, and in the
2026-11-11 load test a recommend-only pilot ran `bash` 359 times (up to 260 s)
and `web_fetch` (#192). `container.py` therefore passes `available_tools`, the
session-wide allowlist ("only these tools exist for anyone",
[Copilot SDK custom agents](https://docs.github.com/en/copilot/how-tos/copilot-sdk/features/custom-agents)),
on create and resume: `mcp:*`, `custom:*` (toolbox tools) and `builtin:skill`.
A built-in is added only by name through `THREADLIGHT_BUILTIN_TOOLS`, which
`generate_only.py` sets from an explicit SPEC § 11e `copilot_builtin_tools`
user opt-in with a reason. The governed host (`references/governance/ghcp-container.py`)
uses a fixed `GOVERNED_AVAILABLE_TOOLS = ("mcp:*", "builtin:skill")` with no
opt-in, so the model reaches backends only through the relay. Voice turns use
the same session options.

### Pre-tool-use gate (SDK 2.x)

The client runs in `mode="empty"` (no ambient shell or host-file tools,
[multi-tenancy](https://github.com/microsoft/copilot-sdk/blob/main/docs/setup/multi-tenancy.md#mode-empty)),
and every session also registers `hooks.handlers.on_pre_tool_use`
([pre-tool-use hook](https://github.com/microsoft/copilot-sdk/blob/main/docs/hooks/pre-tool-use.md)).
The gate runs before any tool handler and fails closed: it allows only tools of
the configured MCP servers (`<server>-<tool>`), the session's custom (toolbox)
tools and the allowlisted built-ins, and it always denies a tool listed in
`THREADLIGHT_GOVERNED_TOOLS` (set by `generate_only.py` for a governed-write
pilot): that write runs only in the governed host, through the authenticated
tool gateway. The governed host (`ghcp-container.py`) registers the same kind of
gate over its routed inventories: a bound tool is allowed only on the
`threadlight-governed` relay. The gate is defence in depth next to
`tools.available_tools`; the gateway remains the policy enforcement point. The
1.0.x line (`sdk_line: v1`) has no gate.

### Session journal

The runtime keeps each Copilot session's transcript under `$HOME/.copilot`
(`COPILOT_HOME` overrides it). On Foundry, `$HOME` is the per-session directory
the platform persists across turns and idle periods
([hosted agents: sessions](https://learn.microsoft.com/azure/foundry/agents/concepts/hosted-agents#key-concepts)),
so a keyed conversation resumes from that journal after compute restarts.
`resume_session` re-supplies the provider (with its token callback), tools,
hooks and permissions every time; they are not persisted.

### Copilot runtime spans (opt-in)

`azd env set THREADLIGHT_COPILOT_TELEMETRY 1` (and redeploy) turns on the
runtime's own GenAI semantic-convention spans (`invoke_agent`, `chat <model>`,
`execute_tool ...`; [OpenTelemetry](https://github.com/microsoft/copilot-sdk/blob/main/docs/observability/opentelemetry.md)).
The runtime exports only OTLP/HTTP, so `container.py` runs a loopback OTLP/JSON
receiver and forwards the spans with the Azure Monitor exporter to the
Application Insights resource the platform injects
(`APPLICATIONINSIGHTS_CONNECTION_STRING`; Entra auth when
`APPLICATIONINSIGHTS_AUTH_MODE=entra`, as the AgentServer host does). The SDK
propagates the invocation's trace context, so these spans join the request's
operation. `capture_content` stays off: no prompts, answers or tool arguments.

### Turn spans (latency waterfall)

The Invocations host exports one server span per request (`invoke_agent`) to
the project's Application Insights ([Learn](https://learn.microsoft.com/azure/foundry/agents/how-to/configure-hosted-agent-telemetry)).
Model and MCP calls happen inside the Copilot CLI process, so `container.py`
adds child spans from the session events, through the OpenTelemetry tracer the
host already configured: `threadlight.copilot.turn` (carries
`threadlight.invocation_id` on the streamed path), `threadlight.copilot.session_open`
(`client_cold_start` when the Copilot client started in this request),
`chat <model>` and `execute_tool <tool>` (`threadlight.mcp.server` for MCP
tools). They carry durations, token counts and status codes only, never
prompt, answer, tool arguments, results or error messages, and a telemetry
failure never affects the answer. `threadlight-loadtest`
(`scripts/perf_evidence.py`) joins them to client timings for the per-segment
waterfall. Voice turns are not instrumented.

---

## Invoking the Agent

**Primary path — `azd ai agent invoke`.** Per the current GA CLI (verified
against a locally installed `azure.ai.agents` `1.0.0-beta.4` extension),
`azd ai agent invoke` DOES wrap the positional message argument correctly
and accepts a raw JSON payload for the Invocations protocol:

```bash
azd ai agent invoke "<agent-name>" '{"input": "Say hello in one short sentence."}' \
  --protocol invocations \
  --output raw \
  --timeout 180
```

- The reference `container.py` also accepts plain text, so the short form
  `azd ai agent invoke "<agent-name>" "Say hello in one short sentence."` works
  too (it returned HTTP 400 before the 2026-11-07 fix). Accepted bodies: a JSON
  object with `input` (or `message`), a JSON string, or plain UTF-8 text
  (including text such as `42` or `[1, 2]` that parses as other JSON)
- `--protocol invocations` selects the Invocations protocol (the CLI
  defaults to `responses` otherwise)
- `--output raw` (or `-o raw`) dumps the unmodified server response
  (status line, headers, body) — the SSE `data:` lines are visible verbatim,
  which is what you want to grep for `assistant.message` /
  `assistant.message_delta`
- `--timeout <seconds>` (or `-t`) bounds the request; the CLI default is
  1800s, which is far longer than most smoke/CI budgets need

Immediately after a new version becomes `active`, the first model call can
briefly return an HTTP-200 SSE readiness envelope while the platform's
implicit agent permission finishes propagating. The exception is exact and
has these guards:

1. The first recognized auth failure must be a `model.call_failure` event
   with `statusCode: 401` whose
   `PermissionDenied` error contains both
   `Microsoft.CognitiveServices/accounts/OpenAI/responses/write` and
   `POST /openai/v1/responses`.
2. After that anchor, subsequent generic 401 `PermissionDenied`
   `model.call_failure` events and `session.info` events containing
   `transient_auth_error` may interleave. At least one transient-info event
   is required. The anchor must not repeat; a repeated anchored failure is
   outside the observed readiness envelope and remains a hard failure.
3. The envelope must end with a terminal error containing
   `Authentication failed with provider` and
   `HTTP 401`.

Observed streams may include benign `session.usage_info` and
`assistant.turn_end` lifecycle events inside the recognized envelope. The SSE
epilogue is a separate `event: done` frame whose JSON payload contains a
non-empty string `invocation_id`; accept it only after assistant success or
the recognized provider-auth terminal. Untyped data outside that done frame,
unknown typed events inside the envelope, or a malformed done payload remain
hard failures.

If assistant output arrives after the recognized provider-auth terminal, it
establishes recovered assistant output. Only after that recovery may
`session.usage_info` and `assistant.turn_end` follow before the exact done
frame. Those lifecycle events before assistant recovery do not convert the
terminal failure into success.

Only that complete immediate-post-active sequence is retryable. Retry the
**same JSON positional invoke path** with bounded backoff (six attempts,
15 seconds between attempts). Do not switch invocation methods and do not
add a role grant. Missing, malformed, reordered, or unrelated terminal
events remain a hard failure.

> The older claim that `azd ai agent invoke` "does not wrap user input" was
> a pre-GA defect specific to earlier preview builds. It does not reproduce
> against the current GA CLI and is retired from this skill — do not carry
> it forward into new guidance.

### Via curl or the reference script (advanced/optional)

For callers that need to parse the raw SSE stream directly (e.g. wiring a
bot integration rather than a one-off smoke test), use
`references/invoke_agent.py` as a library or standalone script:

```bash
export AZURE_AI_PROJECT_ENDPOINT="https://<account>.services.ai.azure.com/api/projects/<project>"
export AGENT_NAME="my-agent"
# Required and write-once: a NEW path for every invocation (O_EXCL, mode 0600).
export INVOCATION_EVIDENCE_FILE="$(mktemp -d)/invocation-evidence.jsonl"
python references/invoke_agent.py "What is the capital of France?"
```

The script imports the canonical `operation_evidence` helper from
`references/hosted-agent/maf/references/python/`. Run from the skill layout,
it resolves that directory automatically. If you copy `invoke_agent.py` into
a project, copy `operation_evidence.py` beside it or set
`PYTHONPATH=<threadlight-deploy>/references/hosted-agent/maf/references/python`;
otherwise it stops with an explicit `ModuleNotFoundError` naming the helper.
`INVOCATION_EVIDENCE_FILE` is checked before a token is requested: if it is
unset or the path already exists, the script exits with code 1 and a message
asking for a fresh path. Keep the existing file as the earlier attempt's record.

The `invoke_invocations()` function POSTs to
`{endpoint}/agents/{agent_name}/endpoint/protocols/invocations?api-version=v1`
(GA endpoint API version literal `v1` — no `Foundry-Features` preview
header) and parses both `assistant.message` and `assistant.message_delta`
events, preferring the complete message when available.

**Important:** Always parse both event types. Some responses only emit deltas
without a final complete message event.

### Responses protocol (opt-in, `THREADLIGHT_AGENT_PROTOCOL=responses`)

Default: Invocations only, unchanged. With `THREADLIGHT_AGENT_PROTOCOL=responses`
the container composes `InvocationAgentServerHost` and `ResponsesAgentServerHost`
(the multi-protocol composition documented in `azure-ai-agentserver-invocations`;
Learn: "a Hosted agent can support both protocols simultaneously",
[hosted agents](https://learn.microsoft.com/azure/foundry/agents/concepts/hosted-agents))
and serves `/responses` next to `/invocations` on the same Copilot conversation
logic. A request with a conversation id, or chained by `previous_response_id`,
continues its Copilot session (the chain map is in memory: after a restart a
`previous_response_id` chain starts a new Copilot conversation; a conversation id
does not). Toolbox turns use a fresh session as on `/invocations`. The image
needs `azure-ai-agentserver-responses==2.4.0` (hashed), which
`generate_only.py --protocol responses` adds with the `responses` protocol entry
in `azure.yaml`. Any other value fails at startup; the voice front-end needs
Invocations. Tested offline on the real AgentServer hosts with a fake Copilot
client; the deployed Responses endpoint is not verified live.

### Citation check (`THREADLIGHT_CITATION_CHECK=drop|mark|off`)

Every bracketed document citation of an assistant message (`[POL-HR-005 v1.4 §2]`,
several separated by `;`) is checked against the tool results of the same turn:
the document id must appear in one retrieved record and, when the citation names
a clause (`§2`, `section 2`, `clause 2`), that record must carry it (a `clause`/
`section` field or the clause marker in its text). `drop` removes the unverified
citations and appends how many were removed, `mark` appends ` (unverified)`,
`off` (the container default) leaves the text alone; generate-only sets `drop`
for grounded pilots. Business rule ids (`BR-<n>`, `THREADLIGHT_CITATION_IGNORE`
regex) are SPEC rules, not retrieved documents. It applies to the final answer
(`"stream": false`, Responses, voice) and to the streamed `assistant.message`
event (deltas already sent are not rewritten). The turn span records
`threadlight.citations.checked`, `.unverified` and `.action`: counts only.

### Durable turns (opt-in, `THREADLIGHT_DURABLE_TURNS=1`)

Without it a turn is one synchronous SSE stream (the `invoke_agent.py` deadline is
capped at 1800 s): a client disconnect, process crash or session stop leaves no id
to reconnect to and the outcome is UNKNOWN. Set `THREADLIGHT_DURABLE_TURNS: "1"`
in the agent service's `environmentVariables` to run each streamed turn as an
AgentServer resilient task
([Learn: recover long-running work](https://learn.microsoft.com/azure/foundry/agents/how-to/recover-long-running-work),
[stream with reconnect](https://learn.microsoft.com/azure/foundry/agents/how-to/stream-with-reconnect)):

| Piece | Behaviour |
|---|---|
| Identity | The invocation id is the durable turn id (`input_id`); the Foundry session id is the task id of a multi-turn chain (a fresh conversation is a one-shot task). `set_resilient_tasks_enabled(True)` runs before host startup, so the startup scan reclaims an interrupted turn. |
| First frame | `threadlight.turn.accepted` with the id, written before any upstream work, plus the `x-threadlight-turn-id` header. A caller that only saw this frame can still retrieve the turn. |
| Retrieval | `GET /invocations/{id}` returns `status`, `answer` (when terminal), `native_retrievable_id: true` and `upstream_sent`; `GET /invocations/{id}?stream=true&starting_after=<id>` replays from a file-backed stream (SSE `id:` lines are the cursor). Pass the same `agent_session_id` so the request reaches the same session. |
| Disconnect | The turn keeps running; reconnect or poll by id. |
| Concurrency | One turn at a time per conversation: a second turn while one runs gets HTTP 409 `turn_in_progress` (the synchronous path queued it). |
| Crash | The turn is re-entered (at-least-once entry). The user message reaches the Copilot session at most once: a watermark is fsynced before the send, and a recovered turn reads the session transcript: answer present → reused, user message present → the session is asked to continue, absent → sent once. |
| Not durable | Toolbox turns (per-request caller context), `"stream": false` and the voice front-end keep the synchronous path; the governed GHCP host (`references/governance/ghcp-container.py`) is not covered. |

`invoke_agent.py` records the id (`durable-id`, `native_retrievable_id: true`)
before reading the body, reconnects by cursor after a drop until its deadline, and
`python invoke_agent.py --follow <id> [<agent-session-id>]` reads the turn later.
`THREADLIGHT_SIMULATE_CRASH_AFTER_SEND=1` (tests only) exits with 137 right after
the first attempt's upstream send.

**What a crash costs.** In the runs so far the in-flight user message was not in
the transcript after a kill (github-copilot-sdk 1.0.1 natively, for new and
existing sessions; microsoft-copilot-sdk 2.0.1 hosted, for a new session), so the
recovered turn sent it once to the (resumed or new) session. The session history
holds it once, but the model saw it in two requests across the two process
lifetimes. Effects inside the turn still need their own idempotency
(`threadlight-governed-actions` § Recovered handlers).

**Evidence.** Native (pinned SDK, real `container.py`, only the model HTTP and the
Entra credential are local; `test_ghcp_durable_turns.py`, required cases in both
SDK lanes): disconnect and process-group SIGKILL each end in one terminal result
retrievable by id; no session history contains the question twice. Hosted
(2026-11-22, tested, one run each, Sweden Central, microsoft-copilot-sdk 2.0.1,
agentserver core 2.3.0 / invocations 1.3.0, internal test subscription):
disconnect right after the headers → `completed` by `GET` in about 6 s; session
stop mid-turn → the turn finished during graceful shutdown and `GET` after the
wake returned the stored result; crash hook → the stream broke after the
accepted frame, the platform restarted the process in the same session (about 73 s,
client polling every 5 s), "Recovered task … is now active", transcript `missing`,
the question sent once to a new Copilot session, `completed`, one `done` in the replay.

---

## Evaluation

### Two-Phase Eval (Invocations Protocol)

Foundry eval SDK's `azure_ai_agent` target does not route to hosted agent endpoints.
Use a two-phase workaround:

1. **Invoke**: Call the agent via Invocations endpoint, collect responses
2. **Score**: Submit query+response pairs to Foundry evaluators

### Eval Data Format for Task Adherence

Task Adherence evaluates whether the agent followed its system instructions.
Include the system message in conversation array format:

```python
eval_item = {
    "query": [
        {"role": "system", "content": "Your system prompt here..."},
        {"role": "user", "content": [{"type": "text", "text": "User question"}]},
    ],
    "response": [
        {"role": "assistant", "content": [{"type": "text", "text": "Agent response"}]},
    ],
}
```

### Eval Judge Model Sensitivity

| Judge Model | Task Adherence | Other Evaluators |
|-------------|---------------|------------------|
| `gpt-5.4` | **7%** (overly strict) | Stable |
| `gpt-5.4-mini` | **86%** (accurate) | Stable |

**Always use `gpt-5.4-mini`** as the judge model for Task Adherence.
`gpt-5.4` penalizes responses for claiming tool usage that can't be verified
from response-only data. All other evaluators (Coherence, Intent Resolution,
Task Completion) are stable across both judge models.

### Validated Scores (14-query benchmark)

| Evaluator | Score | Notes |
|-----------|-------|-------|
| **Coherence** | 100% | Identical to MAF |
| **Intent Resolution** | 100% | Identical to MAF |
| **Task Adherence** | 86% | Identical to MAF (gpt-5.4-mini judge) |
| **Task Completion** | 64% | Identical to MAF |
| **Tool Usage (URLs)** | 100% | All responses contain source URLs |

---

## azure.yaml (unified GA deployment)

The old **two-file** contract (`agent.yaml` + a separately hand-wired
`azure.yaml`) is gone. A single `azure.yaml` at the project root is now the
source of truth for both the Foundry project/model deployment and the
hosted agent itself — declared as a graph of `services`, each with a `host`
field and a `uses` list of dependencies. This is the same unified shape
`threadlight-deploy/references/hosted-agent/maf` uses, adapted for the GHCP SDK's Invocations
protocol instead of MAF's Responses protocol.

> **MUST:** Copy verbatim from [`references/yaml/azure.yaml`](references/yaml/azure.yaml). Do NOT redefine inline — the validator enforces single-source-of-truth. That file is the canonical `azure.ai.project` + `azure.ai.agent` service pair for a container-built GHCP SDK hosted agent connecting to a **pre-provisioned** Foundry project.

```yaml
# yaml-language-server: $schema=https://raw.githubusercontent.com/Azure/azure-dev/main/schemas/v1.0/azure.yaml.json
name: my-agent-project

requiredVersions:
  extensions:
    azure.ai.agents: '>=1.0.0-beta.4'

services:
  ai-project:
    host: azure.ai.project
    # Point at an EXISTING project instead of provisioning a new one.
    endpoint: ${FOUNDRY_PROJECT_ENDPOINT}

  my-agent:
    host: azure.ai.agent
    project: .
    language: docker
    uses:
      - ai-project
    kind: hosted
    name: my-agent
    protocols:
      - protocol: invocations
        version: 2.0.0
    environmentVariables:
      - name: AZURE_AI_MODEL_DEPLOYMENT_NAME
        value: ${AZURE_AI_MODEL_DEPLOYMENT_NAME}
    container:
      resources:
        cpu: "1"
        memory: 2Gi

infra:
  provider: microsoft.foundry
```

### Critical rules

| Rule | Why |
|------|-----|
| `kind: hosted` on the `azure.ai.agent` service | Marks it as a containerized/source-built hosted agent (as opposed to a Foundry Agent Service prompt agent) |
| Protocol `invocations`, version `2.0.0` | Current GA protocol + version for the GHCP SDK's `InvocationAgentServerHost`. Do NOT add a `responses` protocol entry — see § "Why Invocations Protocol (Not Responses)" |
| `container.resources` nested object | NOT a top-level `resources:` list |
| NO `FOUNDRY_PROJECT_ENDPOINT` in `environmentVariables` | Reserved — the platform injects it automatically, along with `FOUNDRY_PROJECT_ARM_ID`, `FOUNDRY_AGENT_NAME`, `FOUNDRY_AGENT_VERSION`, `FOUNDRY_AGENT_SESSION_ID`, and `APPLICATIONINSIGHTS_CONNECTION_STRING`. Declaring any of them yourself is redundant at best and risks shadowing the platform value |
| `uses: [ai-project]` on the agent service | Forms the dependency graph `azd` resolves at provision/deploy time — the agent can't reference the project's model deployment without it |
| Connect to an existing project via `endpoint:` | Set `services.ai-project.endpoint` from `${FOUNDRY_PROJECT_ENDPOINT}` to reuse a pre-provisioned Foundry project instead of having `azd` provision a new one |
| `infra.provider: microsoft.foundry` | Selects the Foundry extension's bicep-less provisioning provider for the unified services graph |

### Guided init vs. direct-copy brownfield deploy

The **recommended guided path** adopts the manifest and wires the existing
project/registry context into the active azd environment:

```bash
PROJECT_ID="/subscriptions/<sub-id>/resourceGroups/<rg>/providers/Microsoft.CognitiveServices/accounts/<account>/projects/<project>"
azd ai agent init -m ./azure.yaml \
  --project-id "$PROJECT_ID" \
  --deploy-mode container
```

If you instead copy the canonical files into an existing repository and run
`azd deploy` directly (**direct-copy**), `azure.yaml` alone is insufficient.
The `azure.ai.agents` service target requires the full project ARM ID,
project endpoint, subscription, and bare ACR login server in the **active
azd environment**:

```bash
azd env set AZURE_SUBSCRIPTION_ID "<sub-id>"
azd env set FOUNDRY_PROJECT_ENDPOINT \
  "https://<account>.services.ai.azure.com/api/projects/<project>"
azd env set AZURE_AI_PROJECT_ID \
  "/subscriptions/<sub-id>/resourceGroups/<rg>/providers/Microsoft.CognitiveServices/accounts/<account>/projects/<project>"
azd env set AZURE_CONTAINER_REGISTRY_ENDPOINT "<registry>.azurecr.io"
azd env set AZURE_AI_MODEL_DEPLOYMENT_NAME "<model-deployment>"
azd deploy my-agent --no-prompt
```

`AZURE_CONTAINER_REGISTRY_ENDPOINT` is a **bare hostname** — no
`https://` scheme and no trailing slash. This direct-copy limitation is
the adoption wiring covered by
[Azure/azure-dev #8981](https://github.com/Azure/azure-dev/pull/8981):
`azd ai agent init ... --deploy-mode container` wires it automatically;
plain `azd deploy` cannot infer the omitted brownfield values.

### Installing the `azd` Foundry extensions

```bash
azd ext install microsoft.foundry
```

`microsoft.foundry` is a **beta meta-package** — it contributes no
commands of its own. Installing it pulls in every individual Foundry
extension: `azure.ai.agents` (`azd ai agent`, the one this skill uses),
`azure.ai.connections`, `azure.ai.inspector`, `azure.ai.projects`,
`azure.ai.routines`, `azure.ai.skills`, and `azure.ai.toolboxes`. It is
**not** a rename or replacement of `azure.ai.agents` — the agent
extension still owns the `azd ai agent` command group, the
`azure.ai.agent` service `host` value, and the `microsoft.foundry`
**provisioning** identifier azd uses internally when it synthesizes
infrastructure. Installing just `azure.ai.agents` also pulls in
`azure.ai.inspector` (a dependency), so it's a valid narrower
alternative to the meta-package:

```bash
# Just the agent surface (also pulls in azure.ai.inspector)
azd ext install azure.ai.agents

# Upgrade later
azd ext upgrade microsoft.foundry
```

Verify what's installed:

```bash
azd ext list --output json
```

---

## `azd env` variables for the `azure.ai.agents` extension

The guided `azd ai agent init` path is **bicep-less by default** — it
doesn't write an `infra/` directory; `azd` synthesizes infrastructure from
the `services` graph in `azure.yaml`. Guided init writes the brownfield
values below automatically. A direct-copy deploy must set them explicitly
before `azd deploy`:

| Env var | Set via | Format | Why it matters |
|---------|---------|--------|-----------------|
| `AZURE_SUBSCRIPTION_ID` | `azd env set` or guided init | subscription GUID | Selects the subscription containing the existing project and registry |
| `FOUNDRY_PROJECT_ENDPOINT` | `azd env set` or guided init | `https://<account>.services.ai.azure.com/api/projects/<project>` | Deploy-time project lookup for direct-copy brownfield deploy; also injected by Foundry into the running container, but MUST NOT be listed under `environmentVariables` |
| `AZURE_AI_PROJECT_ID` | `azd env set` or guided init | `/subscriptions/<sub-id>/resourceGroups/<rg>/providers/Microsoft.CognitiveServices/accounts/<account>/projects/<project>` | Full ARM ID required by the Foundry project resolver; an endpoint alone is insufficient |
| `AZURE_CONTAINER_REGISTRY_ENDPOINT` | `azd env set` or guided init | `<registry>.azurecr.io` | Bare ACR login server used for container build/push; no scheme or trailing slash |
| `AZURE_AI_MODEL_DEPLOYMENT_NAME` | `azd ai agent init` records it automatically from the deployment you select; change later with `azd env set` | deployment name (e.g. `gpt-5.4-mini`) | Projected through the agent service's `environmentVariables` entry in `azure.yaml`, and read by `container.py` as `os.environ["AZURE_AI_MODEL_DEPLOYMENT_NAME"]` |

> **Deploy-time azd env vs. runtime container env.**
> `FOUNDRY_PROJECT_ENDPOINT` MUST be set in the active azd environment for
> direct-copy brownfield deploy, but MUST NOT be projected through the
> agent's `environmentVariables` list. Foundry injects it into the running
> container. The same container-only prohibition applies to
> `FOUNDRY_PROJECT_ARM_ID`, `FOUNDRY_AGENT_NAME`,
> `FOUNDRY_AGENT_VERSION`, `FOUNDRY_AGENT_SESSION_ID`, and
> `APPLICATIONINSIGHTS_CONNECTION_STRING`.

---

## Identity & RBAC for hosted agents

Measured live on 2026-11-11 (westus3, GHCP pilot, Invocations 2.0.0); the full
record is [docs/agent-operations.md, "Identity model"](../../../../../docs/agent-operations.md#identity-model-who-acts-with-which-permissions).

`azd ai agent show --output json` shows two Entra objects
([Agent identity concepts](https://learn.microsoft.com/azure/foundry/agents/concepts/agent-identity)):

- **Agent identity** (`.instance_identity`): a service principal of type
  `agentIdentity` (Microsoft Entra Agent ID). The running container gets its
  tokens through the hosted-agent token service (`DefaultAzureCredential`
  reaches it as `ManagedIdentityCredential`); the project managed identity is
  not available to agent code
  ([token service](https://learn.microsoft.com/azure/foundry/agents/concepts/hosted-agent-token-service)).
  It stayed **the same principal across versions 1 to 5** of the agent, so
  role grants survive redeployments.
- **Agent identity blueprint** (`.blueprint`): the parent application. It never
  gets role grants; it is the sign-in audience of the preview `AgentBlueprint`
  endpoint scheme and holds the delegated permissions for on-behalf-of calls.

### Least privilege for model inference

The GHCP BYOK provider calls `POST {project endpoint}/openai/v1/responses`,
which is authorized as `Microsoft.CognitiveServices/accounts/OpenAI/responses/write`.
Learn documents implicit project access for the agent identity, but that did
not cover this path: with no grant the call returned 401 `lacks the required
data action .../OpenAI/responses/write`.

| Grant on the agent identity | Result on a new session |
|---|---|
| none | 401 `OpenAI/responses/write` |
| **Cognitive Services OpenAI User** (`5e0bd9bd-7b93-4f28-af87-19fc36ad61bd`) on the Foundry **account** only | works (4 of 4 new sessions), effective 38 s after the grant |
| all roles removed again | still worked 15 s after the removal; failed at 42 s |

`hooks/postdeploy.sh` grants exactly that role, by GUID, on the account scope.
`Foundry User` would also allow creating and managing agents, `listkeys` and
connection `listsecrets`; this agent does not need them. Grant the role
**before** the first invocation: a session that already received a 401 kept
failing for 20 minutes even with Foundry User on both scopes, while a new
session (`azd ai agent invoke --new-session`) worked at once.

```bash
INSTANCE_PID=$(azd ai agent show --output json | jq -er '.instance_identity.principal_id')
account_scope="${AZURE_AI_PROJECT_ID%/projects/*}"
az role assignment create --role 5e0bd9bd-7b93-4f28-af87-19fc36ad61bd \
  --assignee-object-id "$INSTANCE_PID" --assignee-principal-type ServicePrincipal \
  --scope "$account_scope" --query id -o tsv   # keep the id; revoke by --ids only
```

Tools the agent calls with its own identity need their own grants on the
target resource (for example Azure Storage or Cosmos DB data-plane roles), at
the narrowest scope ([assign permissions](https://learn.microsoft.com/azure/foundry/agents/concepts/agent-identity#assign-permissions-to-the-agent-identity)).
Revoke only assignments you created, by their id.

### User context: Foundry toolbox and on-behalf-of (opt-in)

Set `TOOLBOX_NAME` (azd env and the agent's `environmentVariables`) to bridge a
[Foundry toolbox](https://learn.microsoft.com/azure/foundry/agents/how-to/tools/toolbox)
into the session. `container.py` then:

- authenticates to the toolbox with the agent identity (`https://ai.azure.com`);
- forwards the platform's per-request `x-agent-foundry-call-id` unchanged, which
  the toolbox needs to resolve the signed-in user for `AgentOnBehalfOfUser` /
  `UserEntraToken` connections ([toolbox authentication](https://learn.microsoft.com/azure/foundry/agents/how-to/tools/tool-authentication));
- starts a fresh Copilot session for every toolbox turn, so no session keeps a
  previous request's caller;
- does not expose tools whose `_meta.tool_configuration.require_approval` is
  `always`: the toolbox does not block those calls and this runtime has no
  approval step ([toolbox approval](https://learn.microsoft.com/azure/foundry/agents/how-to/tools/use-toolbox-hosted-agent));
- registers the other toolbox tools as Copilot SDK tools through `_ToolboxBridge`
  (the session's permission handler still applies).
  Handing the toolbox to the SDK's native MCP client failed live: the toolbox
  returns `structuredContent: null` and the client rejected every result.

The downstream reference and the full recipe are in
`skills/threadlight-connect/references/obo-downstream/`.

### Deploying user

The **deploying user** still needs a Foundry data-plane role at the
**project** scope to create/update the agent. Subscription or resource-group
`Owner`/`Contributor` are control-plane roles only: without a project-scope
data-plane role, `azd deploy` fails with `403 Forbidden ERROR CODE: UserError`.

| Role | Scope | Why |
|------|-------|-----|
| `Foundry Project Manager` | Foundry project | Documented prerequisite ([Learn](https://learn.microsoft.com/azure/foundry/agents/how-to/deploy-hosted-agent#prerequisites)): data-plane permissions to create/update agents, plus assigning `Foundry User` to the agent identity |
| `Foundry User` (`53ca6127-db72-4b80-b1b0-d745d6d5456d`, formerly `Azure AI User`) | Foundry project | Minimum observed sufficient for `azd deploy` in the OS1 live E2E when you grant the agent-identity roles yourself |

Assign it after `azd provision` (the project exists) and **before** `azd deploy`:

```bash
az role assignment create \
  --role 53ca6127-db72-4b80-b1b0-d745d6d5456d \
  --assignee-object-id "$(az ad signed-in-user show --query id -o tsv)" \
  --assignee-principal-type User \
  --scope "$(azd env get-value AZURE_AI_PROJECT_ID)"
# Role propagation is not instant: wait about 60 seconds before azd deploy.
```

Threadlight's `azd-modules` `rbac.bicep` grants `Azure AI User` on the Foundry
account (inherited by its projects) when `deployingUserObjectId` is set; the
official `azd ai agent init` template does not, so add the step above.

`azd` handles the ACR pull role (**Container Registry Repository
Reader** on the project's managed identity) automatically as part of
`azd deploy`.

---

## Troubleshooting

| Problem | Cause | Fix |
|---------|-------|-----|
| **401 on BYOK** | Wrong scope (`cognitiveservices.azure.com`) | Use `https://ai.azure.com/.default` |
| **`send_and_wait()` timeout** | 60s default + 120s gateway limit | Use Invocations protocol instead of ResponsesHostServer |
| **SSE response 0 chars** | Parser only captures `assistant.message` | Also capture `assistant.message_delta` as fallback |
| **Task Adherence eval 0%** | Using `gpt-5.4` as judge model | Use `gpt-5.4-mini` as judge |
| **Agent feels much slower than expected** | CopilotClient internal-turn overhead (20-34 internal calls per query) | Use MAF runtime instead — see `## ⚠️ Performance Caveat: Per-Query Overhead` |
| **CopilotClient needs GITHUB_TOKEN** | Not using BYOK provider | Pass `provider` dict to `create_session()` |
| **`system_message` ignored** | Passed as string | Must be dict: `{"mode": "replace", "content": "..."}` |
| **Skills not loading** | Wrong path format | Use absolute paths in `skill_directories` list |
| **Agent crashes on startup** | Missing `azure-ai-agentserver-invocations` | Add to dependencies, use `prerelease = "if-necessary-or-explicit"` |
| **Gateway timeout (502/504)** | Using Responses protocol for long queries | Switch to Invocations protocol |
| **Token expired during long query** | BYOK token static per session | Token has ~1h validity; for longer sessions, create new session |
| **Token expired during eval runs** | Long eval runs (many scenarios) exhaust the BYOK token | The reference mints a fresh provider token for every new Copilot session, uses a fresh session per invocation without `agent_session_id`, and recreates a cached session after 45 minutes |
| **Container can't resolve packages** | pip doesn't handle pre-release deps | Use `uv` with pre-release settings in `[tool.uv]` |
| **Missing `[tool.setuptools] packages = []`** | uv resolution fails without it | Add to pyproject.toml (see `references/pyproject.toml`) |
| **CognitiveServices API version wrong** | Using old `2024-10-01` | Use `2025-10-01-preview` for agent management APIs |
| **Hooks fail on Windows** | `shell: sh` in a custom azd hook | Use `shell: pwsh` for cross-platform |
| **401 on real model inference** | Agent identity lacks `OpenAI/responses/write`, or the session already saw a 401 before the grant | Grant Cognitive Services OpenAI User (`5e0bd9bd-7b93-4f28-af87-19fc36ad61bd`) to `.instance_identity.principal_id` on the Foundry account, then invoke with `--new-session`. See § "Identity & RBAC for hosted agents" |
| **Immediate post-grant SSE `model.call_failure` 401 / `transient_auth_error`** | The grant is correct but role-assignment propagation has not completed | Inspect the full event stream and retry with bounded 15-second backoff (max six) on a **new** session (`--new-session`): a session that saw the 401 kept failing for 20 minutes. Accept recovered assistant output later in the stream. A 401 that never recovers on new sessions is a hard FAIL |
| **"responses protocol not declared" (bot 400)** | `azure.yaml`'s agent service only declares `invocations` but bot/CLI calls via Responses API (`oai.responses.create()`) | **Dual protocols don't work** — `InvocationAgentServerHost` only serves `/invocations`; the `/responses` path returns 404 even if a second protocol entry is declared. **Fix:** Rewrite the bot to POST directly to the Invocations SSE endpoint (or use `azd ai agent invoke --protocol invocations`) and parse `assistant.message` + `assistant.message_delta` events. **Alternative:** Use MAF runtime (ResponsesHostServer) which natively serves responses. |
| **`azd deploy` 403 Forbidden `ERROR CODE: UserError`** | Deploying user has only control-plane roles (subscription/RG `Owner`/`Contributor`), no Foundry data-plane role on the project | Assign `Foundry User` (`53ca6127-db72-4b80-b1b0-d745d6d5456d`) or `Foundry Project Manager` at `AZURE_AI_PROJECT_ID` scope, wait ~60 s, rerun `azd deploy` — see § "Deploying user" |
| **Foundry eval run `failed`: 401 `lacks the required data action Microsoft.CognitiveServices/accounts/OpenAI/evals/write`** | The identity that runs `evals/run_evals.py` has Foundry User at project scope only; the evaluation invokes the judge model on the account endpoint | The pilot `infra/main.bicep` also grants the deployer Foundry User at **account** scope (`deployerFoundryUserAccount`). For another identity assign `Foundry User` (`53ca6127-db72-4b80-b1b0-d745d6d5456d`) on the Foundry account ([Learn](https://learn.microsoft.com/azure/foundry/observability/how-to/evaluation-permissions)) |
| **ACR push 403 / RBAC error** | Deploying user lacks `AcrPush` on the target ACR | Assign `AcrPush` on the ACR, or use the guided `azd ai agent init --deploy-mode container` path, which wires the registry automatically (Azure/azure-dev #8981) |
| **Evals or traces show no telemetry** | Project monitoring not configured: no App Insights connection on the Foundry **project** | The pilot `hooks/postprovision.sh` creates it after provisioning (category `AppInsights`, target the App Insights resource ID, metadata `ApiType: Azure`); it is a hook rather than Bicep because a connection write can answer 500 while the service saves it (deploy failure mode F-23); in the portal it is Agents > Traces > Connect. One connection of this category per project. `APPLICATIONINSIGHTS_CONNECTION_STRING` is reserved — Foundry injects it only when project monitoring is configured ([Learn](https://learn.microsoft.com/azure/foundry/agents/how-to/configure-hosted-agent-telemetry)). |
| **Agent traces missing** | Agent identity lacks telemetry RBAC | Assign `Monitoring Metrics Publisher` on AppInsights to the agent identity (from `azd ai agent show`). Project MI needs `Log Analytics Data Reader` on Log Analytics workspace. |
| **gpt-4.1 encrypted content error** | gpt-4.1 deprecated, doesn't support encrypted content required by GHCP SDK | Default to `gpt-5.4-mini` or `gpt-5.4`. Update `AZURE_AI_MODEL_DEPLOYMENT_NAME` in `azure.yaml` / azd env. |
| **`azd deploy` says "deployed in <1s" and nothing ships** | Copied a stripped-down `azure.yaml` missing the `services:` block | Use the canonical `references/yaml/azure.yaml` verbatim — see § "azure.yaml (unified GA deployment)" |

---

## Architecture Comparison

```
MAF (Responses Protocol):
  container.py → Agent + FoundryChatClient + ResponsesHostServer → port 8088
    └── Request/response: caller waits for full response
    └── Timeout: ~120s (Foundry gateway)

GHCP SDK (Invocations Protocol):
  container.py → CopilotClient + InvocationAgentServerHost → port 8088
    └── SSE streaming: events flow continuously
    └── Timeout: unlimited (connection kept alive by events)
```

### Decision Matrix

| Factor | Choose MAF | Choose GHCP SDK |
|--------|-----------|----------------|
| Tool loop duration | <120s | >120s |
| Custom `@tool` functions | ✅ Required | ❌ Not supported |
| Foundry Toolbox | ✅ `MCPStreamableHTTPTool` (was `get_toolbox()`, removed 1.3.0) | ❌ Not available |
| Streaming output | ❌ Response only | ✅ Event stream |
| Progressive skills | ✅ `SkillsProvider.from_paths()` (or legacy concat) | ✅ `SkillsProvider` |
| MCP tools | `client.get_mcp_tool()` | `mcp_servers` parameter |
| Auth complexity | Low (DAC → FoundryChatClient) | Medium (BYOK token minting) |
| Packages | Stable releases | Pre-release beta |
| Deploy shape | Unified `azure.yaml` (`threadlight-deploy/references/hosted-agent/maf`) | Unified `azure.yaml` (this skill) — same GA shape, different protocol/runtime |
