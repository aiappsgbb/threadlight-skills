# Token economics for Threadlight pilots

> **Threadlight-owned reference.** Ported from the awesome-gbb token economics
> guidance (see [PROVENANCE.md](PROVENANCE.md)) and adapted to the two Threadlight
> runtimes. It explains **why** a pilot spends the tokens it spends and which
> levers reduce that spend without losing quality. It is guidance, not a
> projection: the forecast, actuals and reconciliation stay in
> [`threadlight-consumption-iq`](../../SKILL.md); router measurement stays in
> [`threadlight-router-bench`](../../../threadlight-router-bench/SKILL.md).
> Public-source review: 2026-12-10. **No live measurement was run for this
> reference**; every figure below is labelled with its source.

Labels: **[Documented]** = official docs (URL given), **[Tested]** = measured
live by the source (date and setup given), **[Analysis]** = derived.
"Non documentato" means no official page states it; do not fill the gap by
inference.

## The unit: cost per correctly completed business task

Optimise **cost per correctly completed business task**, not tokens per request.
Use the definition in
[`model-selection.md`](../../../threadlight-design/references/model-selection.md):
total runtime spend for all attempted business cases, failed cases and retries
included, divided by the cases that pass the predeclared bar
([`threadlight-evals`](../../../threadlight-evals/SKILL.md)). With zero correct
cases the ratio is undefined, not zero. One user turn can contain several
inferences (skill loading, tool calls, tool search, follow-ups, retries), so a
lever that shrinks the first request but adds an inference, more reasoning or a
lower pass rate can lose money.

The post-deploy counterpart is `KPI-003` (measured cost per successful
interaction from reconciled actuals, see [`SKILL.md`](../../SKILL.md)). This
reference is the pre-go-live side: lab figures are **estimates** (usage × list
price), not billed spend.

## The cost model per inference

```
cost = U·p_in + C·p_cached (+ W·p_write on GPT-5.6+) + O·p_out     (× tier multiplier)
U = uncached input   C = cached input reads   W = cache-write tokens
O = output tokens, INCLUDING hidden reasoning tokens
```

Three budgets move together: **money** (cached reads are discounted, not free;
on GPT-5.6 and later Standard deployments cache writes can be billed on top),
**throughput** (the TPM check estimates the prompt plus the full `max_tokens` /
`max_output_tokens` setting, even if fewer tokens come back) and
**context/latency** (large tool catalogs and histories raise time to first
token). **[Documented]** [Learn: prompt caching][caching],
[Learn: Azure OpenAI 429 and token rate limits][az429]. Never hardcode prices:
read the Azure Retail Prices API, as `threadlight-consumption-iq` and
`threadlight-router-bench` already do.

| Counter (Responses API) | Meaning |
|---|---|
| `usage.input_tokens` | All input of this inference |
| `usage.input_tokens_details.cached_tokens` | Cache reads (discounted) |
| `usage.input_tokens_details.cache_write_tokens` | Cache writes on GPT-5.6+ Standard pay-as-you-go ([Learn][caching]). Missing is unknown, not zero |
| `usage.output_tokens` / `output_tokens_details.reasoning_tokens` | Output, and the hidden reasoning share of it |

Sum the counters **per task** across all inferences and join them with the eval
outcome of that task. Record counts, model/deployment, catalog version and
timings only; **never log prompts, tool arguments or outputs** to diagnose cost.

## The lever ladder

Work top-down; judge every rung by cost per correctly completed task and latency.

| # | Lever | Watch out for |
|---|---|---|
| 1 | **Diet**: drop dead instructions and duplicated policy; return only the tool-output fields the model needs; paginate | Tool outputs stay in history and are re-sent on every later turn |
| 2 | **Defer tool definitions** (`tool_search` + `defer_loading`) | Pays on large or per-tenant catalogs; on a small catalog with a warm cache eager loading is cheaper (see below) |
| 3 | **Cache-friendly prefix**: stable instructions, skill catalog and tool schemas first, variable content last, append-only history | Needs at least 1,024 identical leading tokens ([Learn][caching]); never pad to reach it |
| 4 | **Reasoning effort, verbosity, `max_output_tokens`** | Lower effort can reduce the pass rate; an oversized `max_output_tokens` wastes TPM |
| 5 | **Compaction** of long sessions | Bounds input growth; starts a new cached prefix |
| 6 | **Right-size the model** or route per request | Decide with evals, not anecdotes; the router fee is per input token (below) |
| 7 | **Service tier** (Flex, Batch, Priority, PTU) | Flex can return 429 with no Standard fallback; PAYG vs PTU is a `threadlight-consumption-iq` decision |

`previous_response_id` and stored conversations save bandwidth, not tokens: the
prior input is still billed
([OpenAI: conversation state](https://developers.openai.com/api/docs/guides/conversation-state)).
Only caching, compaction and a smaller context reduce the bill. Flex does not
fall back to Standard by itself
([Learn: Flex processing](https://learn.microsoft.com/azure/foundry/openai/how-to/flex-processing)).

## Deferred tool loading: when it pays

**[Documented]** Tool search in the Responses API is supported on
**gpt-5.4 and later**. You add `{"type": "tool_search"}` and mark functions,
namespace members or MCP servers with `defer_loading: true`; the model first sees
only surface names and descriptions, and loaded definitions are injected at the
end of the context so the earlier prefix stays cacheable. Namespaces and MCP
servers are the preferred surfaces. It is a different feature from Foundry
Toolbox tool search
([Learn: tool search](https://learn.microsoft.com/azure/foundry/openai/how-to/tool-search)).

**[Tested]** by the source on 2026-10-14 (Sweden Central, Global Standard;
single runs on synthetic tools, so treat ±10–15 points as noise): earlier models
such as gpt-5-mini and gpt-4.1 reject the request with HTTP 400. There is **no
silent fallback** to eager loading, so gate the feature on the deployment's model
family and log any change of tool list. Raw input fell 57–94% everywhere, yet
money moved both ways:

| Catalog, traffic | Deferred vs eager cost (8 model families) |
|---|---|
| ≈3.4k tokens (30 functions), warm cache | **+7% to +171%**: dearer on every family |
| ≈22k tokens (160 functions), warm cache | −12% to −68%, except gpt-5.5 independent conversations (+1%: its deferred prefix got no cache hits) |
| Cold first use, GPT-5.6 and later | small catalog −5% to +21%; large catalog −62% to −74% |

Cheaper cache reads shrink the win (gpt-6.1-sol reads cache at 0.05× input and
saved only 12% on the warm large catalog). Source evidence: the pinned upstream
table, see [PROVENANCE.md](PROVENANCE.md).

**[Analysis]** Defer when the catalog is a large share of the request (≈10k+
tokens), the tool set varies per user or tenant (the eager cache is already
broken), traffic is bursty, or 429s hurt. Stay eager for a few thousand tokens of
steady traffic or tools used on most turns. Rules that keep the saving honest:
keep always-needed tools eager; return only trusted, authorised definitions
(deferral hides a schema, not a permission); mark only truly mandatory parameters
as required; and check one real wire request, because a framework that drops
`namespace` or `defer_loading` silently turns deferral into eager loading or a 400.

On a raw Responses request you build yourself, restrict tools per turn without
breaking the cache by keeping the `tools` array stable and passing
`tool_choice: {"type": "allowed_tools", ...}`. **[Tested]** by the source on
gpt-5.4: it accepts top-level functions only (namespaces and namespace members
returned HTTP 400), so it complements namespaced deferral rather than combining
with it. Whether a Threadlight runtime can emit it is in the table below.

## Runtime applicability

Status 2026-12-10. Service-side features are documented for the Azure OpenAI
Responses API; whether a Threadlight runtime **emits** them is a separate
question, answered here only from official docs.

| Lever | MAF hosted agent | Copilot SDK hosted agent (BYOK, Responses wire) |
|---|---|---|
| Automatic prompt caching | **[Documented]** service-side on supported models; no switch needed. Details and pinned-cohort limits: [`prompt-caching.md`](../../../threadlight-deploy/references/hosted-agent/maf/references/prompt-caching.md) | **[Documented]** service-side; the SDK reports `cacheReadTokens` and `cacheWriteTokens` per call ([usage and billing][sdk-usage]) |
| Explicit cache breakpoints (GPT-5.6+) | **[Documented]** in current MAF docs (`prompt_cache_options`, `prompt_cache_breakpoint`) ([MAF OpenAI provider][maf-openai]); not verified on the pinned cohort, see [`prompt-caching.md`](../../../threadlight-deploy/references/hosted-agent/maf/references/prompt-caching.md) | non documentato |
| `tool_search` + `defer_loading` | non documentato: the MAF docs do not describe declaring deferred tools ([MAF tools overview][maf-tools], [MAF OpenAI provider][maf-openai]) | **[Documented]** only as the MCP server option `deferTools: "auto"` or `"never"` and the tool option `defer: "never"`, under the runtime's own deferral policy ([MCP][sdk-mcp], [context management][sdk-context]); whether that policy applies to a BYOK Foundry provider is non documentato |
| Cache-preserving tool changes (`allowed_tools`) | non documentato | **[Documented]** only on the CAPI WebSocket Responses route; other provider endpoints, which include a BYOK Foundry provider, receive the complete current tool list ([getting started: updating tools][sdk-tools]) |
| Context breakdown for a tool-surface budget | Measure `input_tokens` with and without the catalog | **[Documented]** `session.metadata.contextInfo` returns `systemTokens`, `conversationTokens` and `toolDefinitionsTokens` ([usage and billing][sdk-usage]) |
| Compaction | non documentato for the hosted path | **[Documented]** infinite sessions with `backgroundCompactionThreshold`; the summariser call reports `compactionTokensUsed` ([session persistence][sdk-persist], [agent loop][sdk-loop]) |

The Copilot SDK links point at docs commit `e52e1267`; the Threadlight template
pins the `microsoft-copilot-sdk` 2.0.x line
([`upstream-pin.md`](../../../threadlight-deploy/references/hosted-agent/ghcp/references/upstream-pin.md)).
None of these rows was exercised live on a Threadlight deployment. Prove a lever
on the pilot (counters before and after, same eval set) before counting a saving.

## Model router economics

**[Documented]** The router charges a routing fee per 1M **input** tokens plus
the selected model's usage at its own rates. The fee applies to Auto, router
deployments and requests your own deployments serve (your PTU of an OpenAI model:
fee only); AI Gateway automatic model selection has no routing fee while it is in
preview ([Learn: model router](https://learn.microsoft.com/azure/foundry/openai/concepts/model-router)).
Whether the routing fee on input also covers cached input tokens is not
documented: settle it from billed meters in Cost Management.

**[Analysis]** At the Retail Prices API figures recorded in
[`prices.py`](../../../threadlight-router-bench/scripts/prices.py) on 2026-11-20
($0.14 per 1M input tokens Global), the fee is more than the input price of
gpt-6-luna ($0.10) and gpt-5-nano ($0.05), 70% of gpt-5.6-luna's ($0.20) and
noise on frontier models. That is an overhead warning, not a verdict: output and
reasoning tokens often dominate a task's cost (the source measured fixed
gpt-5-nano at $0.121 per 1k tasks against $0.044 for the router in Cost mode, both
24/24, because nano spent more reasoning output). The router wins only when

```
Σ_requests [cost(baseline) − cost(chosen)]  >  fee × Σ input tokens
```

and quality holds on your evals. The baseline you compare with decides the
verdict: measure it with `threadlight-router-bench` `workload` and apply the
decision rule in
[`model-selection.md`](../../../threadlight-design/references/model-selection.md)
(90 % or more on one model: call it directly). For multi-turn conversations,
session affinity (preview) can keep turns on one model so cache hits keep paying:
the `Foundry-Features: ModelRouterControls=V1Preview` header turns on the
`adaptive` strategy even without `routing_config`, and an explicit
`routing_config.session_affinity.session_id` is optional; without the header the
router ignores `routing_config`. It is
preview, so treat a warm cache as likely, not guaranteed
([Learn: routing controls](https://learn.microsoft.com/azure/foundry/openai/how-to/model-router-routing-controls)).

## Anti-patterns

- Judging a lever by one request's `input_tokens` instead of cost per correctly
  completed task.
- Assuming deferral always helps: on a small, warm catalog it costs more.
- Editing the `tools` array per turn instead of using `allowed_tools`.
- Injecting timestamps, request IDs or per-user data at the top of instructions.
- Returning full API payloads as tool outputs.
- Setting `max_output_tokens` to the model maximum "just in case".
- Enabling `tool_search` on a pre-5.4 deployment and catching the 400 silently.
- Adopting the router for savings without measuring it against the small model you
  would otherwise call.
- Logging prompts or tool payloads to diagnose cost.

[caching]: https://learn.microsoft.com/azure/foundry/openai/how-to/prompt-caching
[az429]: https://learn.microsoft.com/microsoft-cloud/dev/dev-proxy/concepts/azure-openai-429-token-rate-limit
[maf-openai]: https://learn.microsoft.com/agent-framework/integrations/by-component/model-providers/openai?pivots=programming-language-python
[maf-tools]: https://learn.microsoft.com/agent-framework/agents/tools/?pivots=programming-language-python
[sdk-usage]: https://github.com/microsoft/copilot-sdk/blob/e52e1267ec8b2117d10a5533d8956cdc73bd7ff3/docs/features/usage-and-billing.md
[sdk-mcp]: https://github.com/microsoft/copilot-sdk/blob/e52e1267ec8b2117d10a5533d8956cdc73bd7ff3/docs/features/mcp.md
[sdk-context]: https://github.com/microsoft/copilot-sdk/blob/e52e1267ec8b2117d10a5533d8956cdc73bd7ff3/docs/features/context-management.md
[sdk-tools]: https://github.com/microsoft/copilot-sdk/blob/e52e1267ec8b2117d10a5533d8956cdc73bd7ff3/docs/getting-started.md#updating-external-tools-in-a-running-session
[sdk-persist]: https://github.com/microsoft/copilot-sdk/blob/e52e1267ec8b2117d10a5533d8956cdc73bd7ff3/docs/features/session-persistence.md
[sdk-loop]: https://github.com/microsoft/copilot-sdk/blob/e52e1267ec8b2117d10a5533d8956cdc73bd7ff3/docs/features/agent-loop.md
