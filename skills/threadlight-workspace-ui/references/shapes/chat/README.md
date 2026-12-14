# `chat` shape — runnable reference

A conversational workspace for a Foundry hosted agent: a static chat page and a
thin FastAPI proxy. No agent loop runs here; the proxy only forwards each message
to the hosted agent with the workspace's managed identity, so the browser never
holds a token.

| File | Copy to | Purpose |
|---|---|---|
| `app.py` | `src/workspace/app.py` | `POST /api/chat` → hosted agent Invocations endpoint (`"stream": false`), `GET /health`, static files with `Cache-Control: no-cache` |
| `static/index.html`, `static/app.js`, `static/app.css` | `src/workspace/static/` | Chat page: starter questions, transcript, "New chat" (new `agent_session_id`). No CDN, no build step |
| `static/config.json` | `src/workspace/static/config.json` | Title, badge, description and starter questions (generate-only fills them from the manifest and the eval questions) |
| `requirements.txt` | `src/workspace/requirements.txt` | Exact top-level pins, **including `aiohttp`** (`azure.identity.aio` needs it; without it the container crash-loops) |
| `requirements.lock` | `src/workspace/requirements.lock` | sha256-hashed lock compiled from `requirements.txt` (linux x86_64, CPython 3.12); the image installs it with `--require-hashes` |
| `Dockerfile` | `src/workspace/Dockerfile` | MCR Python base, non-root, uvicorn on 8080; build context is the repo root |
| `workspace.bicep` | `infra/modules/workspace.bicep` | Container App + its own identity: AcrPull on the registry, Foundry User on the project (granted by the caller instead with `assignProjectRole: false`, for a reused project in another resource group), nothing else |

## Contract

- **Agent call.** `POST {FOUNDRY_PROJECT_ENDPOINT}/agents/{AGENT_NAME}/endpoint/protocols/invocations?api-version=v1&agent_session_id=<id>`
  with `{"input": "<message>", "stream": false}` and a Microsoft Entra token for
  `https://ai.azure.com/.default`. The GHCP hosted agent answers with its final
  text (newline heartbeats first, stripped by the proxy). Agents on the Responses
  protocol use the `get_openai_client(agent_name=...)` pattern in the parent
  `SKILL.md` instead.
- **Session.** The page keeps one `agent_session_id` per conversation; the
  agent container resumes that session. "New chat" starts a new id.
- **Errors.** Agent HTTP errors → 502, timeouts (`AGENT_TIMEOUT_SECONDS`,
  default 300) → 504; the page shows them as error messages, never as answers.

## Reachability

- **Private profile** (internal Container Apps environment): reachable only from
  the VNet. Check it from the operator host, for example
  `python scripts/private/vnet_run.py run 'curl -fsS "https://$(azd env get-value WORKSPACE_FQDN)/health"'`.
- **Fast-PoC** (public environment): the page has no sign-in, so the ingress is
  open only to the CIDRs in `THREADLIGHT_WORKSPACE_ALLOWED_CIDRS`
  ([IP ingress restrictions](https://learn.microsoft.com/azure/container-apps/ip-restrictions)).
  Empty means not reachable from outside the environment. Add Container Apps
  authentication before sharing it more widely.

## When to use it

Generate-only ships this shape **only** when SPEC § 8 declares a web channel,
or as the declared default when SPEC § 11f sets `deployment_target:
demo-sandbox` and § 8 declares no channel (threadlight-design writes that
default into § 8, where the SE can change it). A voice channel uses the existing Hosted Voice front-end (`voice_frontend:
hosted-voice`); Teams, Microsoft 365 or API-only channels get no workspace. The
workspace is never mandatory. It has no HITL panels: it serves conversational
read-only or recommend-only pilots. When SPEC § 8 declares approval gates, use
`case-list` (or Adaptive Cards from `threadlight-hitl-patterns`).

Offline checks only (`tests/test_workspace_shapes.py`): the proxy is exercised
with a stubbed agent call. That is not browser, hosted or governance evidence.
