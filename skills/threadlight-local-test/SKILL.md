---
name: threadlight-local-test
description: >
  Run a threadlight-designed PoC locally without `azd up`. Four patterns:
  (0) **Quickstart** — `python -m threadlight_quickstart` boots MAF Agent
  + SkillsProvider + stub tools + Streamlit UI on localhost:8501; one LLM
  dep (Foundry OR AOAI OR GitHub Models via GITHUB_TOKEN — zero Azure).
  (1) MCP-direct — local MCP at `~/.copilot/mcp.json`;
  (2) Smoke-client — `agent.run_async()` bypassing ResponsesHostServer;
  (3) Local-stack — docker-compose + Cosmos emulator (Linux/Win x86 only).
  USE FOR: local test, smoke test, run agent locally, dev loop, no azd,
  copilot cli mcp, faster iteration, prompt tuning, cowork iteration,
  demo rehearsal, screen-shareable PoC, streamlit demo, GitHub Models,
  boot Kratos export locally, offline crash-recovery (SIGKILL) test of a
  long-running Responses agent.
  DO NOT USE FOR: prod deployment (use threadlight-deploy), pre-pilot
  validation (use threadlight-safe-check), hosted-agent runtime testing
  in cloud (use microsoft-foundry).
metadata:
  version: "1.4.2"
---

# Threadlight — Local Test Loop (no azd up)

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
>
> Local test runs the **same Foundry hosted-agent container** locally before deploy. It is not an alternative runtime, and a local loop is never the shipped agent.

## Presenter-ready integration contract

For the explicit [presenter-ready profile](../../docs/presenter-ready.md), exercise
the **exact packaged SDK/framework, host/client and process adapter** selected in
the process handoff. Cover response shapes (data-plane, not management-plane
substitutes), legitimate metadata reads, real retry/dispatch, pending lifecycle,
terminal stream errors, persistence, independent readback, reopening and recovery.
Bind outputs to the dependency lock/source and record the layer actually run:
offline, native, hosted and quality/human evidence are different.

Pattern 0 remains a quick iteration option, not a universal runtime or durable
result store. Its in-memory data resets on recreation and cannot satisfy promised
save/reopen. Provisional stream text is not success before terminal validation;
a late failure replaces successful-looking result text. Reuse valid focused
evidence; no blanket SDK upgrade, broad rerun or business replay for screenshots.

Run a generated PoC entirely on your dev box so you can iterate on
**tools**, **prompts**, and **workspace UI** in seconds — not in the
20-30 min round-trip of `azd deploy`. Designed for use **inside**
GitHub Copilot CLI, Cowork, or Clawpilot, where you want to hand
the running agent / MCP server to the CLI itself for hands-on
testing.

> **What this skill is NOT.** This is not a "make Foundry run on
> your laptop" skill — Foundry hosted-agent runtime stays in Azure.
> What this skill *is* is the recipe for running the **same agent
> code, the same MCP server code, the same workspace HTML** on
> localhost so you can debug fast, then redeploy via
> `threadlight-deploy` when you're happy.

---

## When to use which pattern

| Pattern | What it runs | When to use |
|---------|--------------|-------------|
| **0. Quickstart** (default) | `python -m threadlight_quickstart` → MAF `Agent + SkillsProvider` + JSON stub tools + Streamlit UI on `localhost:8501` | **First reach-for after `threadlight-design`.** Closes the design → screen-shareable demo loop to <30 min. Zero Docker, zero MCP server boot, one LLM dep (Foundry project OR AOAI deployment OR GitHub Models via `GITHUB_TOKEN`). |
| **1. MCP-direct** (CLI ↔ MCP) | Just the PoC's FastMCP server on `localhost:8000`; CLI calls tools natively | You're iterating on **MCP tool implementation** (DB queries, business rules, error handling). The CLI itself is the agent. |
| **2. Smoke-client** (CLI → Python → Agent) | The PoC's `Agent + FoundryChatClient` invoked via `agent.run_async()` from a smoke script | You're iterating on the **prompt** or the **agent's tool-orchestration** behaviour. Skips the `ResponsesHostServer` HTTP layer. |
| **project-tools** (offline, no LLM) | `scripts/project_tools.py` imports the generated `src/mcp/server.py` and calls its REAL SPEC § 6 tools with the SPEC sample-data IDs | Acceptance for a [generate-only](../threadlight-deploy/SKILL.md#generate-only-mode) repo, or any repo whose MCP server came from `threadlight-deploy`. Proves the project's own tools work over its own data. It is not Pattern 0 generic CRUD. |
| **3. Local-stack** (compose) ⚠️ | All of: MCP server + Cosmos emulator + workspace UI on nginx + (optional) Search mock | End-to-end smoke before redeploying. **Linux / Windows x86 only** — Cosmos emulator container is fragile on macOS ARM; use Pattern 0 there. |

Reach for **Pattern 0** first. Drop to **Pattern 1** when you need
to iterate on the real MCP server. Use **Pattern 2** for headless
prompt tuning that needs to be driven from the CLI. **Pattern 3** is
a pre-deploy parity check on platforms where the Cosmos emulator
container actually works.

---

## Project-tools harness (generate-only acceptance)

`scripts/project_tools.py` is the offline harness for a repository produced by
`threadlight-deploy` generate-only mode. It needs no LLM, no login and no
network.

```bash
python3 skills/threadlight-local-test/scripts/project_tools.py \
  --project <workspace> --report <workspace>/tests/project-tools-report.json
```

- It imports the generated `src/mcp/server.py` with `SAMPLE_DATA_DIR` pointing
  at `specs/sample-data/`, so the calls go to the **project's real tools**.
- The call plan comes from `specs/project-tools.json`, which records the SPEC
  § 6 tools in order. Arguments are filled first from earlier results (for
  example the `customer_id` returned by `get_order`), then from IDs found in
  the sample data. SPEC inputs written as prose (`case + order + amount`)
  become optional arguments (`case_id`, `order_id`, `amount`), which are sent
  only when a real value is known.
- Every tool in the plan is called, with up to 3 argument candidates. A tool
  that raises or returns an `error` result on every attempt fails the run.
- Contract failures fail the run before any call (`attempts: 0`): a tool with
  no declared arguments, placeholder arguments such as `none_id`, or a
  required `*_id` argument with no value in the sample data or earlier
  results. The harness never sends `{}` (unless the SPEC explicitly declares
  the tool's inputs as `none`) or an invented ID; required non-ID
  values fall back to `"sample"`.
- It runs with bytecode writing disabled, so the project gains no
  `__pycache__`.
- Report: `threadlight-local-test-report/v1` with `pattern: "project-tools"`.
  Exit codes: 0 pass, 1 a tool failed, 2 no generated MCP server.

This is not Pattern 0: Pattern 0 boots an LLM over in-process tools. The
project-tools harness checks, without an LLM, the tools that will actually
ship. When threadlight-design owns `src/mcp/server.py`, it calls the
deploy-owned `src/mcp/threadlight_mcp_entry.py` that serves it. A required
enumeration the server rejects (`invalid_<arg>` with "one of [...]") is retried
once with the first value the server itself declares valid.

## Crash-recovery harness (long-running Responses agents)

`scripts/crash_recovery.py` is the offline proof that a Responses-protocol
agent generated in the opt-in long-running mode (threadlight-deploy MAF
`long_running.py`) recovers from a crash. No Azure resource, no model, about
10 s per run (a non-resilient control takes about 30 s).

```bash
python3 skills/threadlight-local-test/scripts/crash_recovery.py \
  --agent src/agent/container.py --offline-phases --output crash-evidence.json
```

- It runs the agent with an isolated `AGENTSERVER_STATE_ROOT` (the SDK then
  uses its file-backed task, response and stream stores: the same recovery
  code path as hosted), starts a `store` + `background` + `stream` request with
  the generated client, SIGKILLs the process right after the first checkpoint,
  restarts it and waits for a terminal status.
- Pass: the recovered entry has `is_recovery` and resumes at the first
  un-checkpointed phase; no checkpointed phase completes twice (the interrupted
  phase starts twice, by design); a full replay has one `response.created`, a
  second `response.in_progress` (the snapshot reset) and one
  `response.completed`; the client reconnects from its persisted cursor to the
  same output with no duplicated items.
- An agent without the opt-in fails (exit 1, `verdict: not_recovered`).
  `--expect no-recovery` turns that into a documented control run labelled
  "background only, not crash-resilient".
- `--offline-phases` replaces the agent's `run_phase` with timed deterministic
  phases. The agent module must expose `PHASES`, `run_phase`, `main()` and
  print `threadlight.long_running {json}` lifecycle lines.
- The output says `evidence: local`. It is never hosted crash-test evidence;
  a deployed image and version need their own hosted crash test.
  Exit codes: 0 expectation met, 1 not met, 2 harness error.

---

## Pattern 0 — Quickstart (default)

The new default for "I just finished `threadlight-design`, now I want
to see it run." Consumes what design already emits — `specs/sample-data/`,
`src/agent/skills/<name>/SKILL.md` — and gives you a MAF agent + a
chat UI on `localhost:8501` without ever touching Docker, the MCP
server, or a real Cosmos.

> **Kratos-export mode.** Pattern 0 also boots a **Kratos-exported project**
> (`src/hosted-agent/` + `use-cases/<x>/` — see
> [`docs/KRATOS-BRIDGE.md`](../../docs/KRATOS-BRIDGE.md)) — the hosted-agent
> contract is identical, so the same MAF `Agent + SkillsProvider` recipe applies.
> Two path differences: load skills from the resolved skills root
> `use-cases/<x>/skills/` (auto-detected; `--skills-root` to override) instead of
> `src/agent/skills/`, and seed the in-memory store from the export's `mocks/`
> directory in place of `specs/sample-data/`. The agent identity/system prompt
> comes from `use-cases/<x>/SYSTEM_PROMPT.md`. No `azd up`, same fast loop.

### What you need

| Need | Why | One-time? |
|------|-----|-----------|
| **Python ≥ 3.10** + `pip` (or `uv`) | Run the reference package | Yes |
| **A threadlight-designed PoC** (the cwd at minimum has `specs/sample-data/*.json`) | Pattern 0 auto-discovers it | Per PoC |
| **One LLM endpoint** — Foundry project URL **OR** Azure OpenAI deployment **OR** GitHub Models (zero Azure) | The only external dep | Per tenant (shared GBB sandbox is fine; or just `gh auth token` for GitHub Models) |
| **Auth** — `az login` to the LLM tenant (Foundry/AOAI) **OR** `GITHUB_TOKEN` (GitHub Models) | Credential for the LLM call | Per tenant |

> **No Docker. No Cosmos emulator. No MCP server boot.** Pattern 0
> replaces all three with an in-memory dict-of-records loaded from
> `specs/sample-data/<entity>.json`. When `specs/SPEC.md` declares tools in
> § 6, the agent gets those **SPEC § 6 tool names** (see *How the tools come
> from your SPEC*); otherwise it falls back to three CRUD tools per entity
> (`list_<entity>`, `get_<entity>`, `update_<entity>`).

### The bootstrap (one-time per PoC)

```bash
# 1) Install the quickstart package once (editable, from the catalog)
pip install -e <awesome-gbb>/skills/threadlight-local-test/references/quickstart

# 2) Drop the env template into the PoC and edit it
cp <awesome-gbb>/skills/threadlight-local-test/references/quickstart/.env.local.example .env.local
$EDITOR .env.local        # set LLM_BACKEND: foundry (default), aoai, or copilot (GitHub Models, no Azure)
echo .env.local >> .gitignore

# 3) Sanity-check the wiring without a live LLM round-trip (<5s)
python -m threadlight_quickstart --check
```

`--check` also prints the instructions source (`AGENTS.md` or defaults) and
every SPEC § 6 tool with its backing and approval mode.

> **Public PyPI blocked?** On a corporate laptop the install can fail before
> anything runs. Use the package mirror or proxy your organisation approves for
> that one install (for example `pip install --index-url <approved-mirror> ...`);
> do not change global pip/uv configuration or disable security controls.

### The loop (every time)

```bash
az login --tenant <dev-tid>          # per threadlight-tenant-isolation skill
python -m threadlight_quickstart     # Streamlit on http://localhost:8501
```

Or with the demo-prompt pump pre-loaded so you can step through the
prep-guide acts hands-free:

```bash
python -m threadlight_quickstart --simulator
```

`--simulator` reads prompts in priority order from:

1. `<poc-root>/tests/demo-prompts.txt` (one prompt per line; `#` comments allowed)
2. `<poc-root>/specs/prep-guide.html` § *Demo Script* (regex on `<strong>Type this:</strong>` blocks)

> **`.env.local` is auto-loaded.** The CLI parses `<poc-root>/.env.local`
> on every launch and injects the keys into the process env (only ones
> not already set in the shell). No need to `source` it manually.
> Disable with `THREADLIGHT_QUICKSTART_NO_TRANSCRIPT=1` if you don't
> want the side-effect.

> **Every UI turn appends to `<poc-root>/tests/quickstart.jsonl`.**
> Shape matches what [`microsoft-foundry`](https://github.com/microsoft/azure-skills/tree/v1.2.147/.github/plugins/azure-skills/skills/microsoft-foundry)
> consumes — `{ts, query, response}` per row. Run a few Pattern 0
> demos, then promote the JSONL into your Foundry eval dataset
> without reshaping. Disable with `THREADLIGHT_QUICKSTART_NO_TRANSCRIPT=1`.
> Add `tests/quickstart.jsonl` to your PoC's `.gitignore` (it's local
> demo state, not a fixture).

### How the tools come from your SPEC

**Instructions.** The agent runs with the project's own `AGENTS.md` (the same
instructions the hosted agent gets) plus a short Pattern 0 suffix: tools answer
from synthetic sample data, never invent ids or clauses, writes wait for human
approval. Without `AGENTS.md` it uses the generic Pattern 0 defaults.

**SPEC § 6 tool names.** For every tool in `specs/SPEC.md` § 6 Pattern 0
registers a tool with the same name and arguments, backed in this order:

| Backing | When | Behaviour |
|---|---|---|
| design server | `src/mcp/server.py` defines a function with that name | Imported unchanged (lazy framework imports never run), so its safeguards apply: field allow-lists, validation, required citations |
| knowledge | § 6 **Backed by** names Foundry IQ, a knowledge base or AI Search | Read-only local search over `specs/knowledge/*.md`, returning clause ids for citation. A labelled stand-in, not Foundry IQ |
| sample-data adapter | otherwise | Reads filter the matching entity by the given ids; writes store the arguments on the in-memory record |

When `specs/knowledge/*.md` exists but § 6 declares no knowledge tool, Pattern 0
also registers the read-only `knowledge_search(query)` over that corpus, so the
agent reads the policy instead of trying a skill script. `threadlight-deploy`
`generate_only` serves the same tool from the generated MCP server and lists it
in `specs/deferred-steps.md` until Foundry IQ is provisioned.

**Approvals.** Pattern 0 parses and classifies SPEC § 6 exactly like
`threadlight-deploy` (a byte-identical copy of
`skills/_shared/spec_tool_contracts.py`, checked by a repository test). Read
tools (§ 11a `consequence: read`, § 5b `R`, knowledge tools, else a read verb as the first or second name token, such as `get_case`
or `returns_get_case`) are registered with `approval_mode="never_require"`; a
§ 6 **Side Effects** that declares an effect makes any tool without a
§ 11a/§ 5b classification a write. Only a bullet that is exactly `none`,
`n/a`, `no side effects`, `no state changes`, `no writes`, `read-only` or
similar, optionally with a qualifier such as `(read-only lookup)`, means no
effect; any further clause ("None; issues a refund") is an effect. Write tools use
`always_require`: nothing approves them implicitly.

**Recommend-only pilots.** When `specs/manifest.json` declares
`"action_mode": "recommend-only"` (the threadlight-design Fast-PoC default),
Pattern 0 registers no write tool: the agent proposes the decision with its
citations and a person records it. A write tool still listed in SPEC § 6 is
withheld and shown in `--check` as `not exposed`; generic `update_*` tools are
dropped too. The agent's instructions say the pilot is recommend-only.

**Governed-write pilots.** When `specs/manifest.json` declares
`"action_mode": "governed-write"` (the workshop governed write), the one
write runs only through the governed tool gateway after deploy. Pattern 0 has
no gateway, so it withholds that write exactly like recommend-only (shown in
`--check` as `not exposed`) instead of running it as an ungoverned local
effect, and the agent's instructions say so.

- **Streamlit:** a paused write (or skill script) shows the tool and
  arguments with **Approve and continue** / **Reject** buttons; the turn
  resumes with your decision, and the reply states what was approved or
  rejected from the recorded decisions. A human may approve a skill script here.
- **Headless:** `python -m threadlight_quickstart --ask "<prompt>"` (repeatable)
  runs the same agent and prints a JSON report. Every pending approval is
  **rejected** (no effect; the model sees the rejection and finishes its
  answer) unless the operator names that tool with `--approve-tool <tool>`.
  A rejection reaches the model with a note that nothing was recorded and that
  it must still state its recommended decision; an empty reply after a
  rejection gets one follow-up asking for that decision.
  This up-front policy can never approve skill scripts (`run_skill_script`);
  only a human click can.

Use `--ask` to rehearse the killer prompts before the workshop. Pattern 0
results check prompt behaviour against the design's own tools and policy text;
they are not evidence of the deployed agent.

**CRUD fallback.** Without a SPEC § 6 tool list, for every
`specs/sample-data/<entity>.json` discovered, Pattern 0
registers three MAF `@tool`-decorated callables backed by an
in-memory `InMemoryStore`:

| Tool | Returns | Notes |
|------|---------|-------|
| `list_<entity>(filters=None)` | `list[dict]` | Equality match on each field in the filters object; no filter → all records |
| `get_<entity>(id)` | `dict \| None` | Lookup by record id |
| `update_<entity>(id, fields)` | `dict` | Explicit fields object; mutates the in-memory snapshot; **reset every launch** |

The named object parameters are intentional: the actual native SDK schema omits
arbitrary `**kwargs`, which otherwise silently drops filters and update fields.
Existing Python store methods retain their keyword API; native tool callers use
the explicit `filters` / `fields` objects.

The agent's `SkillsProvider` discovers `src/agent/skills/<name>/SKILL.md`
under `from_paths(skills_dir)` and loads bodies on demand. Follow the
[autonomous MAF skill-read contract](../_shared/maf-skill-approval.md):
only trusted local instructions/resources bypass the provider's read approval;
scripts and other tools keep their policies. Unresolved native approvals raise
`approval_required`, surfaced by the existing UI error path rather than an empty
successful turn. This local configuration is not proof of hosted parity.

### Custom tools (when CRUD isn't enough)

For cross-entity joins, derived fields, business rules — drop a
`tests/quickstart_tools.py` next to the PoC, exposing:

```python
def register(tools: list, stores: dict) -> list:
    """Return extra MAF tools to append to the auto-generated CRUD set."""
    from agent_framework import tool

    @tool
    def reassign_urgent(assignee: str) -> int:
        urgent = stores["tickets"].list_all(severity="urgent")
        for row in urgent:
            stores["tickets"].update(row["id"], assignee=assignee)
        return len(urgent)

    return [reassign_urgent]
```

`agent_wiring` auto-discovers and calls `register(tools, stores)` after
the CRUD triple is built.

### What ships in the reference package

```
references/quickstart/
├── pyproject.toml                 # pip-installable; pins streamlit + agent-framework
├── threadlight_quickstart/
│   ├── __main__.py                # `python -m threadlight_quickstart`
│   ├── cli.py                     # argparse: --check, --info, --simulator, --port
│   ├── discover.py                # walks up cwd for the canonical PoC layout
│   ├── agent_wiring.py            # Agent + SkillsProvider + tool registration
│   ├── stub_tools.py              # InMemoryStore + CRUD tool factory (fallback)
│   ├── spec_tools.py              # SPEC § 6 tools: design server, knowledge, adapters
│   ├── knowledge.py               # read-only search over specs/knowledge/*.md
│   ├── approvals.py               # explicit approve/reject; headless --ask policy
│   ├── simulator.py               # demo-prompt cursor
│   └── ui_streamlit.py            # the Streamlit chat page
├── .env.local.example             # env-var template
├── Makefile.demo                  # drop-in for PoCs that want `make demo`
├── fixture-poc/                   # 1-skill, 1-entity toy PoC (smoke target)
└── tests/                         # pytest against fixture-poc
```

### When Pattern 0 is **not** the right answer

- **You need the real React workspace UI render** → Pattern 1 + run
  the PoC's own `npm run dev:workspace` separately. Pattern 0 ships
  Streamlit only on purpose (zero Node toolchain).
- **You're debugging the real MCP server** → Pattern 1. Pattern 0
  bypasses the MCP layer entirely.
- **You need real Cosmos / Search semantics** (ranking, partition keys,
  RU shape) → Pattern 3 on Linux/Windows x86, or `azd up` to a dev sub.
- **You need multi-agent orchestration** → Pattern 2.

---



## Prerequisites (one-time, dev box)

| Need | Why | Install |
|------|-----|---------|
| **Python 3.13** + `uv` | Run agent/MCP code | [uv install](https://docs.astral.sh/uv/) |
| **Docker Desktop** (or Rancher) | Cosmos emulator + nginx | Standard install |
| **Azure OpenAI deployment** of `gpt-5.4-mini` (or any model), **OR** GitHub Models via `GITHUB_TOKEN` | Agent needs a real LLM | Any AOAI account, or just a GitHub account for GitHub Models. **The skill does NOT require Foundry locally.** |
| **`az` logged in** to the AOAI tenant | DefaultAzureCredential in the agent code resolves to your `az` token | `az login --tenant <tid>` (per `threadlight-tenant-isolation`) |
| **GitHub Copilot CLI** ≥ 1.0.40 | For Pattern 1 (MCP-direct) | `gh extension install github/gh-copilot-cli` |

> **Bring-Your-Own-Foundry option.** If you have a Foundry project,
> Patterns 2 and 3 can use `FoundryChatClient(project_endpoint=...)`
> exactly as in production. If you don't, swap to plain `OpenAIClient`
> pointed at AOAI directly — the agent code is identical aside from
> the client constructor. See `references/local-stack/local_smoke.py`
> for both forms.

---

## Pattern 1 — MCP-direct (Copilot CLI ↔ local MCP)

The cleanest dev loop for **tool development**. The CLI itself acts
as the agent; you call tools natively from natural language.

### Setup (3 lines)

```powershell
# 1. Run the PoC's MCP server locally
cd <poc-root>/src/mcp_server
uv run python main.py     # binds to http://localhost:8000/mcp

# 2. Register it with Copilot CLI (per-user; persists)
copilot mcp add <poc-name>-local --url http://localhost:8000/mcp

# 3. Restart the CLI session
copilot
```

### Iteration loop

In the CLI, ask: `"call list_open_disputes; what do you see?"`
→ the CLI invokes the local tool directly, you see the JSON
response, you tweak `mcp_server/main.py`, the dev-loop reload picks
it up (FastMCP supports `--reload`), you re-ask the CLI.

**Why this is fast:** zero LLM round-trips for the dev parts you
don't care about (no agent prompt to debug here); the CLI's
built-in agent calls your tool once, you read the JSON, you fix.

> **Pitfall.** If your MCP server reads from Azure resources
> (Cosmos, Search) using `DefaultAzureCredential`, the local
> process needs to authenticate to those — either use the dev
> stack from Pattern 3 (local Cosmos), or `az login` against the
> tenant that owns the real cloud resources. See
> `references/cli-integration/copilot_mcp_register.md` for the
> full setup including a localhost MCP that reads from cloud
> Cosmos via your `az` token.

See `references/cli-integration/copilot_mcp_register.md`.

---

## Pattern 2 — Smoke-client (direct `agent.run_async()`)

For **prompt tuning** and **agent-orchestration** debugging, skip
the `ResponsesHostServer` HTTP layer entirely. Build the agent
in-process and call `run_async()` directly.

### Worked example

`tests/local_smoke.py` (template ships in
`references/local-stack/local_smoke.py`):

```python
import asyncio
import os
from agent.container import build_agent     # PoC's existing factory

async def main():
    os.environ.setdefault("MCP_SERVER_FQDN", "localhost:8000")
    os.environ.setdefault("MODEL_DEPLOYMENT_NAME", "gpt-5.4-mini")
    os.environ.setdefault("FOUNDRY_PROJECT_ENDPOINT",
                          "https://<your-foundry>.services.ai.azure.com/api/projects/<proj>")

    agent = build_agent()
    while True:
        prompt = input("\n> ").strip()
        if not prompt or prompt in {"quit", "exit"}: break
        async for event in agent.run_streaming(prompt):
            print(event.text, end="", flush=True)

if __name__ == "__main__":
    asyncio.run(main())
```

Then: `uv run python tests/local_smoke.py` — interactive REPL
against the local agent. Fast iteration on prompt + tool selection
without the full ACA round-trip.

### Variant — drive from the CLI

For natural-language prompts dispatched **by** Copilot CLI
(useful when you want the CLI to script a multi-turn smoke
session), wrap as a one-shot:

```python
# tests/local_smoke_oneshot.py
import asyncio, sys
from agent.container import build_agent
async def go(prompt):
    agent = build_agent()
    out = await agent.run_async(prompt)
    print(out.messages[-1].text)
asyncio.run(go(" ".join(sys.argv[1:])))
```

CLI: `uv run python tests/local_smoke_oneshot.py "investigate case dc001"`

---

## Pattern 3 — Local stack (docker-compose)

> ⚠️ **Linux / Windows x86 only.** The Cosmos DB emulator container
> (`mcr.microsoft.com/cosmosdb/linux/azure-cosmos-emulator`) does not
> run reliably on **macOS Apple Silicon (arm64)** — there is no native
> ARM image as of 2026-05, and the x86 image under Rosetta fails the
> internal endpoint validation (SSL bind on `0.0.0.0:8081`).
> **On macOS ARM, use Pattern 0** for the design → demo loop and
> Pattern 1/2 for tool / prompt work; reach for Pattern 3 only on a
> Linux box or Windows x86 dev machine when you need true Cosmos-shape
> parity before `azd up`.

For **end-to-end smoke** with real Cosmos, real workspace UI, and
the same FastMCP server you'd deploy. Closest fidelity to prod
without the deploy cost.

### Stack components

```
┌────────────────────────────┐  ┌──────────────────────────┐  ┌─────────────────────────────┐
│  Workspace UI              │  │  MCP Server (FastMCP)    │  │  Cosmos DB Emulator         │
│  http://localhost:8080     │──▶  http://localhost:8000   │──▶  https://localhost:8081     │
│  (nginx serving static/)   │  │  (Python uv run)         │  │  (mcr.microsoft.com/cosmosdb)│
└────────────────────────────┘  └──────────────────────────┘  └─────────────────────────────┘
                                          │
                                          ▼
                              ┌──────────────────────────┐
                              │  Smoke client (Pattern 2) │
                              │  posts to MCP + agent     │
                              └──────────────────────────┘
```

### Bring up

```powershell
cd <poc-root>
cp references/local-stack/.env.local.example .env.local
# Edit .env.local: set FOUNDRY_PROJECT_ENDPOINT, MODEL_DEPLOYMENT_NAME

docker compose -f references/local-stack/compose.local.yaml --env-file .env.local up -d

# Seed Cosmos with sample data (the PoC's own factory script)
uv run python tests/seed_local_cosmos.py    # template provided

# Smoke
uv run python tests/local_smoke.py
```

### Tear down

```powershell
docker compose -f references/local-stack/compose.local.yaml down -v
```

See `references/local-stack/compose.local.yaml` for the full
file (Cosmos + nginx; MCP server intentionally runs OUTSIDE
docker so you can iterate on Python without rebuilding).

> **AI Search note.** No good local emulator exists. For
> RAG-heavy PoCs, either: (a) point at a real cheap dev Search
> instance via env var; (b) use `references/local-stack/mock_search.py`
> as a drop-in shim that returns canned hits from a local JSON
> file. Option (b) is fine for prompt iteration but doesn't
> exercise hybrid/vector ranking realistically.

---

## What this skill ships

```
scripts/
├── project_tools.py          # project-tools harness (generate-only acceptance)
└── crash_recovery.py         # offline crash-recovery harness (long-running Responses mode)
references/
├── local-stack/
│   ├── compose.local.yaml        # Cosmos emulator + nginx
│   ├── .env.local.example        # template env file
│   ├── local_smoke.py            # interactive REPL (Pattern 2)
│   ├── local_smoke_oneshot.py    # one-shot for CLI scripting
│   ├── seed_local_cosmos.py      # Cosmos emulator seeding
│   ├── mock_search.py            # in-memory AI Search shim
│   └── cosmos_emulator_notes.md  # gotchas (SSL, perf, ports)
└── cli-integration/
    ├── copilot_mcp_register.md   # Pattern 1 setup walkthrough
    └── ghcp_cowork_recipe.md     # Cowork / GHCP-CLI dev loop
```

Each file is **drop-in** — copy into the PoC's `tests/` (Python
files), `infra/` (compose), or root (`.env.local`). The skill
templates use `<poc-name>` and `<table-name>` placeholders that
the developer string-replaces.

---

## Anti-patterns

- ❌ **Run the agent against prod Cosmos / Search by accident.**
  Always `az account show` before starting; the smoke client uses
  `DefaultAzureCredential` and will happily auth into any
  subscription you're logged into. Per `threadlight-tenant-isolation`,
  set `AZURE_CONFIG_DIR` to a dev-tenant alias before any
  smoke run.
- ❌ **Use `ollama` / local LLM instead of AOAI.** Tempting for
  offline dev, but the production agent is tuned for `gpt-5.4`
  family behaviour. Tool-calling reliability differs significantly
  on smaller open models, so smoke results don't transfer. See
  `threadlight-deploy/references/hosted-agent/maf/references/model-selection.md` § "1 — Capability selection".
- ❌ **Skip Pattern 1 because "the CLI is just a chat box".**
  Copilot CLI's MCP integration is genuinely the fastest tool-dev
  loop available — write a tool, save the file, ask the CLI to
  call it, read the result, fix. No agent prompt to disentangle.
- ❌ **Run Cosmos emulator on macOS / Linux ARM and expect SSL to
  Just Work.** The Linux emulator image is x86-only and has known
  SSL quirks; the smoke client must trust the emulator cert or
  set `COSMOS_VERIFY_SSL=false` on `CosmosClient`. See
  `cosmos_emulator_notes.md`.
- ❌ **Treat Pattern 3 as a substitute for `threadlight-safe-check`.**
  The local stack does NOT verify Bicep, RBAC assignments, ACA
  diagnostic settings, or any of the cloud-shaped concerns. It's
  a fast smoke, not a deploy gate. Run safe-check after `azd up`.
- ❌ **Commit `.env.local` to the PoC repo.** It typically contains
  the AOAI key or Foundry endpoint. Add `.env.local` to
  `.gitignore` in every PoC scaffold.

---

## Cost note

| Pattern | Cloud spend | Why |
|---------|-------------|-----|
| 0 (quickstart) | Selected backend's inference charges | Local stubs do not make remote inference free |
| 1 (MCP-direct) | Depends on the resources the MCP tools access | Host coding-assistant usage is separate from a generated agent's inference |
| 2 (smoke-client) | Selected backend's inference + any cloud tools | Measure actual usage and failed/retried cases |
| 3 (local-stack) | AOAI tokens + (optional) cloud Search | Same as 2; Cosmos local; UI local |

Keep authoring credits, iterations and review separate from recurring runtime
spend. Local smoke testing does not establish a daily cost or latency guarantee.

## After validation — optional runtime cost experiment

Building with a capable authoring model does not require deploying that model.
If domain/capability/risk requirements permit, offer a small lower-cost runtime
A/B using the [fixed-artifact checklist](../threadlight-design/references/model-selection.md)
and `threadlight-evals` F3. Keep one validated implementation unchanged: no
regeneration, prompt edits, relaxed controls or paid runs without explicit scope
and budget approval. Promote only against the predeclared quality, tool/skill,
safety and latency bar; otherwise retain the stronger runtime.

Use the generated agent's actual client and tools for this comparison.
Pattern 1 exercises the coding host, not the deployed business agent; Pattern 0's
stub tools do not prove real-tool or hosted parity. Record the tested boundary.
If a defect requires a fix, validate the new artifact before restarting the A/B.

---

## Composition with other skills

- **Comes before `threadlight-deploy`.** Local-test → safe → push
  to `azd up`. Failing here = don't deploy.
- **Comes after `threadlight-design`.** The design output's
  `agent/container.py` factory is the entry point Pattern 2 calls.
  If your `build_agent()` factory bakes in cloud-only assumptions
  (e.g. hardcoded Foundry endpoint), refactor it to read from
  env-vars first; that's the prerequisite for local test.
- **Pairs with `threadlight-deploy/references/hosted-agent/maf`.** The Pattern 2 smoke uses
  the same `Agent + FoundryChatClient` you ship to ACA; the only
  difference is no `ResponsesHostServer` wrapping it. If
  `threadlight-deploy/references/hosted-agent/maf` says the agent needs `MCPStreamableHTTPTool
  + parse_tool_results=_mcp_text_extractor`, that's still required
  here.
- **Pairs with `threadlight-deploy/references/azd-modules`.** When the local smoke fails at
  step "agent calls MCP tool and gets `[<Content object>]`",
  that's `gap-009` from `threadlight-deploy/references/hosted-agent/maf` — the local stack
  is identical to prod here so the same fix applies.
- **Cross-cuts `threadlight-tenant-isolation`.** Your local AOAI / Foundry
  must be in the dev tenant; never the prod one. The smoke
  client auths via `DefaultAzureCredential` so the active
  `AZURE_CONFIG_DIR` decides which tenant gets billed.

---

## Reference files

| File | Purpose |
|------|---------|
| `references/local-stack/compose.local.yaml` | Docker compose: Cosmos emulator + nginx for UI |
| `references/local-stack/.env.local.example` | Template env file (Foundry endpoint, AOAI deployment name, etc.) |
| `references/local-stack/local_smoke.py` | Interactive REPL — Pattern 2 entry point |
| `references/local-stack/local_smoke_oneshot.py` | One-shot CLI driver (for scripting from Copilot CLI) |
| `references/local-stack/seed_local_cosmos.py` | Bulk-load sample data into the emulator |
| `references/local-stack/mock_search.py` | In-memory AI Search shim for offline RAG smoke |
| `references/local-stack/cosmos_emulator_notes.md` | Cosmos emulator gotchas (SSL, ARM, ports) |
| `references/cli-integration/copilot_mcp_register.md` | Pattern 1 — full Copilot CLI MCP registration walkthrough |
| `references/cli-integration/ghcp_cowork_recipe.md` | GHCP CLI / Cowork-specific dev loop notes |
