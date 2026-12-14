"""Foundry Hosted Agent — Microsoft Copilot SDK + BYOK via Invocations protocol.

Reference template for deploying a hosted agent using the Microsoft Copilot SDK
(``microsoft-copilot-sdk`` 2.x; the ``github-copilot-sdk`` 1.0.x line still runs
through the ``sdk_line: v1`` escape hatch) with BYOK authentication and SSE
streaming.

SDK 2.x shape (https://github.com/microsoft/copilot-sdk/blob/main/docs/v2-breaking-changes.md):
the client declares ``mode="empty"`` (no ambient shell/file tools; each session
opts in explicitly), the model is a named provider connection
(``inference.providers`` + ``inference.models``) with a bearer-token callback,
and session options are nested (``tools``, ``permissions``, ``events``, ...).

Two auth modes, selected automatically from environment variables:
  * BYOK Foundry model: ``FOUNDRY_PROJECT_ENDPOINT`` (auto-injected by the
    platform) + ``AZURE_AI_MODEL_DEPLOYMENT_NAME`` -> Managed Identity.
    No ``GITHUB_TOKEN`` required.
  * GitHub Copilot model: ``GITHUB_TOKEN`` set -> uses GitHub-hosted models.
    Fallback path; useful for local dev or quickstarts.

Optional voice front-end (Foundry Hosted Voice, preview): with
``THREADLIGHT_VOICE_BRIDGE=1`` the same container also serves Voice Live Bridge
Protocol 1.0 on ``/invocations_ws``, so a managed ``kind: voice`` wrapper can
use this agent as its conversation engine. Voice Live owns audio; this file
maps ``user.message`` text onto the same Copilot conversation logic. Off by
default; the generator sets it only on an explicit user opt-in.

Optional Responses protocol: with ``THREADLIGHT_AGENT_PROTOCOL=responses`` the
container also serves ``/responses`` (``azure-ai-agentserver-responses``) on the
same Copilot conversation logic; ``/invocations`` stays. Default: Invocations
only. ``THREADLIGHT_CITATION_CHECK`` (off | drop | mark) checks the answer's
citations against the turn's tool results (see "Citation check" below).

Usage:
    Copy this file as ``main.py`` in your agent project root.
    Adapt ``_load_mcp_servers()`` for your MCP server configuration
    (``dict[str, dict]`` keyed by server name).
"""

from __future__ import annotations

import asyncio
import datetime
import json
import logging
import os
import pathlib
import re
import sys
import time
import uuid
from collections import OrderedDict
from contextlib import asynccontextmanager
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse

from azure.ai.agentserver.invocations import InvocationAgentServerHost
from copilot import CopilotClient, PermissionHandler
from copilot.session_events import SessionEventType

import copilot as _copilot

# microsoft-copilot-sdk 2.x adds RuntimeConnection.for_default; github-copilot-sdk
# 1.0.x (sdk_line: v1) has RuntimeConnection without it and keeps ProviderConfig.
SDK_V2 = hasattr(getattr(_copilot, "RuntimeConnection", None), "for_default")
RuntimeConnection = getattr(_copilot, "RuntimeConnection", None)
ProviderConfig = getattr(_copilot, "ProviderConfig", None)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

BASE_DIR = pathlib.Path(os.getenv("PROJECT_DIR", "/app")).resolve()

# ---------------------------------------------------------------------------
# Turn telemetry (latency waterfall)
# ---------------------------------------------------------------------------
# The Invocations host exports one server span per invocation to the project's
# Application Insights (https://learn.microsoft.com/azure/foundry/agents/how-to/configure-hosted-agent-telemetry).
# The Copilot CLI makes the model and MCP calls in its own process, so these
# child spans, built from the SDK's session events, are what lets a load test
# (threadlight-loadtest waterfall) separate session start, model calls and tool
# calls from runtime overhead. Metadata only: never prompt, answer, tool
# arguments, tool results or error messages. A telemetry failure never affects
# the answer.
try:
    from opentelemetry import trace as _otel_trace
    _TRACER = _otel_trace.get_tracer("threadlight.ghcp.turn")
except Exception:  # noqa: BLE001 - telemetry is optional
    _otel_trace = None
    _TRACER = None

_EPOCH = datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc)


def _ns(value) -> int | None:
    """A duration (timedelta, or milliseconds as a number) in nanoseconds."""
    if value is None:
        return None
    if hasattr(value, "total_seconds"):
        return (value.days * 86_400 + value.seconds) * 1_000_000_000 + value.microseconds * 1_000
    if isinstance(value, (int, float)) and value >= 0:
        return int(value * 1_000_000)
    return None


def _event_ns(event) -> int:
    stamp = getattr(event, "timestamp", None)
    if stamp is not None and getattr(stamp, "tzinfo", None) is not None:
        return _ns(stamp - _EPOCH)
    return time.time_ns()


def _failure_status(data) -> int | None:
    """HTTP status of a failed model call; read from the message only when the SDK leaves it empty.

    Live 2026-11-11: throttled calls arrived with ``status_code`` None and the
    status only in ``error_message``. Only the number is kept, never the text.
    """
    status = getattr(data, "status_code", None)
    if isinstance(status, int):
        return status
    message = str(getattr(data, "error_message", "") or "")
    found = re.search(r"\b([45]\d\d)\b", message)
    if found:
        return int(found.group(1))
    lowered = message.lower()
    return 429 if "rate limit" in lowered or "too many requests" in lowered else None


def _event_kind(event) -> str:
    kind = getattr(event, "type", None)
    return str(getattr(kind, "value", kind) or "")


class _TurnTelemetry:
    """Child spans for one turn: session open, model calls, tool calls."""

    def __init__(self, invocation_id: str = "") -> None:
        self._turn = None
        self._context = None
        self._tools: dict[str, tuple[int, str, str]] = {}
        self._sent_ns: int | None = None
        self._first_token_ns: int | None = None
        self.totals = {"model_calls": 0, "tool_calls": 0, "model_failures": 0, "throttled": 0,
                       "input_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0}
        self._model = ""
        self._citations = [0, 0]
        try:
            if _TRACER is not None:
                # The invocation id joins these spans to the caller's request:
                # the host's own baggage is detached before the body streams.
                self._turn = _TRACER.start_span("threadlight.copilot.turn", attributes=(
                    {"threadlight.invocation_id": invocation_id} if invocation_id else None))
                self._context = _otel_trace.set_span_in_context(self._turn)
        except Exception:  # noqa: BLE001
            self._turn = None

    def _span(self, name: str, start: int, end: int, attributes: dict, error: str | None = None) -> None:
        if self._turn is None:
            return
        try:
            span = _TRACER.start_span(name, context=self._context, start_time=start,
                                      attributes={k: v for k, v in attributes.items() if v is not None})
            if error is not None:
                span.set_attribute("error.type", error)
                span.set_status(_otel_trace.Status(_otel_trace.StatusCode.ERROR))
            span.end(end_time=max(start, end))
        except Exception:  # noqa: BLE001
            pass

    def session_open(self, started_ns: int, *, client_cold_start: bool, kind: str) -> None:
        self._span("threadlight.copilot.session_open", started_ns, time.time_ns(),
                   {"threadlight.session.client_cold_start": client_cold_start, "threadlight.session.kind": kind})

    def sent(self) -> None:
        self._sent_ns = time.time_ns()

    def citations(self, checked: int, unverified: int) -> None:
        if self._turn is None or not checked:
            return
        try:
            self._citations[0] += checked
            self._citations[1] += unverified
            self._turn.set_attribute("threadlight.citations.checked", self._citations[0])
            self._turn.set_attribute("threadlight.citations.unverified", self._citations[1])
            self._turn.set_attribute("threadlight.citations.action", CITATION_CHECK)
        except Exception:  # noqa: BLE001
            pass

    def observe(self, event) -> None:
        try:
            self._observe(_event_kind(event), getattr(event, "data", None), event)
        except Exception:  # noqa: BLE001
            pass

    def _observe(self, kind: str, data, event) -> None:
        if kind in ("assistant.message_delta", "assistant.streaming_delta") and self._first_token_ns is None:
            self._first_token_ns = time.time_ns()
        elif kind == "tool.execution_start":
            name = getattr(data, "mcp_tool_name", None) or getattr(data, "tool_name", None) or "tool"
            self._tools[str(getattr(data, "tool_call_id", ""))] = (
                _event_ns(event), str(name), str(getattr(data, "mcp_server_name", None) or ""))
        elif kind == "tool.execution_complete":
            started = self._tools.pop(str(getattr(data, "tool_call_id", "")), None)
            if started is None:
                return
            start, name, server = started
            success = bool(getattr(data, "success", False))
            self.totals["tool_calls"] += 1
            self._span(f"execute_tool {name}", start, _event_ns(event),
                       {"gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": name,
                        "threadlight.mcp.server": server or None, "threadlight.tool.success": success},
                       None if success else "tool_error")
        elif kind == "assistant.usage":
            end = _event_ns(event)
            model = str(getattr(data, "model", "") or self._model or "model")
            self._model = model
            ttft = _ns(getattr(data, "time_to_first_token", None))
            usage = {key: getattr(data, key, None) for key in
                     ("input_tokens", "output_tokens", "reasoning_tokens", "cache_read_tokens")}
            self.totals["model_calls"] += 1
            for key in ("input_tokens", "output_tokens", "reasoning_tokens"):
                self.totals[key] += int(usage[key] or 0)
            self._span(f"chat {model}", end - (_ns(getattr(data, "duration", None)) or 0), end, {
                "gen_ai.operation.name": "chat", "gen_ai.request.model": model,
                "gen_ai.usage.input_tokens": usage["input_tokens"],
                "gen_ai.usage.output_tokens": usage["output_tokens"],
                "threadlight.usage.reasoning_tokens": usage["reasoning_tokens"],
                "threadlight.usage.cache_read_tokens": usage["cache_read_tokens"],
                "threadlight.time_to_first_token_ms": None if ttft is None else ttft // 1_000_000,
                "gen_ai.response.finish_reasons": (str(getattr(data, "finish_reason", "") or "") or None),
            })
        elif kind == "model.call_failure":
            end = _event_ns(event)
            model = str(getattr(data, "model", "") or self._model or "model")
            status = _failure_status(data)
            error_class = ("throttled" if status == 429 else "server_error" if status and status >= 500
                           else "client_error" if status else "unknown")
            self.totals["model_failures"] += 1
            if status == 429:
                self.totals["throttled"] += 1
            # The Azure Monitor exporter folds http.response.status_code/error.type
            # into its own columns, so the threadlight.* copies stay queryable.
            self._span(f"chat {model}", end - (_ns(getattr(data, "duration", None)) or 0), end,
                       {"gen_ai.operation.name": "chat", "gen_ai.request.model": model,
                        "http.response.status_code": status, "threadlight.model.status_code": status,
                        "threadlight.error_class": error_class},
                       str(status) if status is not None else "model_call_failure")

    def finish(self, error: bool = False) -> None:
        if self._turn is None:
            return
        try:
            now = time.time_ns()
            for start, name, server in self._tools.values():
                self._span(f"execute_tool {name}", start, now,
                           {"gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": name,
                            "threadlight.mcp.server": server or None}, "incomplete")
            self._tools.clear()
            for key, value in self.totals.items():
                name = f"gen_ai.usage.{key}" if key in ("input_tokens", "output_tokens") else f"threadlight.turn.{key}"
                self._turn.set_attribute(name, value)
            if self._model:
                self._turn.set_attribute("gen_ai.request.model", self._model)
            if self._sent_ns is not None and self._first_token_ns is not None:
                self._turn.set_attribute("threadlight.turn.first_token_ms",
                                         (self._first_token_ns - self._sent_ns) // 1_000_000)
            if error:
                self._turn.set_status(_otel_trace.Status(_otel_trace.StatusCode.ERROR))
            self._turn.end()
        except Exception:  # noqa: BLE001
            pass
        self._turn = None

# ---------------------------------------------------------------------------
# BYOK Authentication
# ---------------------------------------------------------------------------
# SDK 2.x: one named provider connection ``foundry`` of ``type="openai"``,
# ``wire_api="responses"``, ``base_url=<project endpoint>/openai/v1`` and a
# ``bearer_token_provider`` callback, plus one model definition whose
# ``wire_model`` is the deployment name; ``github.capi.enabled=False`` keeps the
# catalog BYOK-only (Named provider connections and model definitions;
# Credentials and transport). The callback is invoked before each outbound
# request, so a long-lived session never sends an expired token.
#
# SDK 1.0.x (sdk_line: v1): ProviderConfig(type="azure", base_url=<bare project
# endpoint>, wire_api="responses") with a static bearer token minted per
# session; the SDK appends the ``?api-version=...`` query itself.
#
# Token scope is ``https://ai.azure.com/.default`` (NOT
# ``cognitiveservices.azure.com`` — renamed in the May 2026 Foundry
# data-plane rename).

_TOKEN_SCOPE = "https://ai.azure.com/.default"
_PROVIDER_NAME = "foundry"
_BYOK_CREDENTIAL = None
_BYOK_ENDPOINT = ""
_MODEL_BASE_URL = ""
_MODEL = os.getenv("AZURE_AI_MODEL_DEPLOYMENT_NAME", "") or os.getenv("MODEL_DEPLOYMENT_NAME", "")


def _model_base_url(project_endpoint: str) -> str:
    """Where MODEL calls go: the customer's model gateway when set, else the project endpoint.

    ``MODEL_GATEWAY_URL`` (private profile with an API Management gateway) is a
    pass-through route to the same project endpoint, so the token audience and the
    Responses wire format stay the same. It must end in ``/openai/v1``. Unset
    or empty: the Fast-PoC behaviour. Only model calls use it; project calls
    (toolbox MCP) keep ``_BYOK_ENDPOINT``.
    """
    return os.getenv("MODEL_GATEWAY_URL", "").strip().rstrip("/") or project_endpoint


def _openai_v1_base_url() -> str:
    """SDK 2.x OpenAI-compatible base URL: ``<project endpoint>/openai/v1`` or the gateway route."""
    base = (_MODEL_BASE_URL or _BYOK_ENDPOINT).rstrip("/")
    return base if base.endswith("/openai/v1") else base + "/openai/v1"


def _init_byok() -> bool:
    """Initialise the BYOK credential. Returns False if BYOK is not configured."""
    global _BYOK_CREDENTIAL, _BYOK_ENDPOINT, _MODEL_BASE_URL
    endpoint = (
        os.getenv("FOUNDRY_PROJECT_ENDPOINT", "").strip().rstrip("/")
        or os.getenv("AZURE_AI_PROJECT_ENDPOINT", "").strip().rstrip("/")
    )
    if not endpoint or not _MODEL:
        return False
    try:
        from azure.identity import DefaultAzureCredential
        _BYOK_CREDENTIAL = DefaultAzureCredential()
        _BYOK_ENDPOINT = endpoint
        _MODEL_BASE_URL = _model_base_url(endpoint)
        token = _BYOK_CREDENTIAL.get_token(_TOKEN_SCOPE)
        logger.info("BYOK verified: %s (model=%s, model route %s, token expires in %ds)",
                    endpoint, _MODEL, _openai_v1_base_url() if SDK_V2 else _MODEL_BASE_URL,
                    int(token.expires_on - time.time()))
        return True
    except Exception as exc:
        logger.error("BYOK init failed: %s", exc)
        return False


def _wire_api() -> str:
    """BYOK wire format. ``completions`` when the deployment is a model router
    (GitHub Copilot BYOK reaches model router over Chat Completions; the pilot
    Bicep outputs it), else ``responses``."""
    wire = os.getenv("AZURE_AI_MODEL_WIRE_API", "").strip().lower() or "responses"
    return wire if wire in ("responses", "completions") else "responses"


def _byok_ready() -> bool:
    return bool(_BYOK_CREDENTIAL and _BYOK_ENDPOINT)


async def _bearer_token(_args=None) -> str:
    """SDK 2.x ``bearer_token_provider``: a raw Entra token (no ``Bearer `` prefix) per request."""
    token = await asyncio.to_thread(_BYOK_CREDENTIAL.get_token, _TOKEN_SCOPE)
    return token.token


def _get_provider():
    """SDK 1.0.x: mint a fresh BYOK ProviderConfig for one session.

    Returns ``None`` when BYOK is not configured — caller falls back to the
    GITHUB_TOKEN path.
    """
    if not _byok_ready():
        return None
    try:
        token = _BYOK_CREDENTIAL.get_token(_TOKEN_SCOPE).token
        return ProviderConfig(
            type="azure",
            base_url=_MODEL_BASE_URL or _BYOK_ENDPOINT,
            wire_api=_wire_api(),
            bearer_token=token,
        )
    except Exception as exc:
        logger.error("BYOK token mint failed: %s", exc)
        return None


def _inference_options() -> dict[str, Any] | None:
    """SDK 2.x named provider connection and model definition (None without BYOK)."""
    if not _byok_ready():
        return None
    return {
        "providers": [{
            "name": _PROVIDER_NAME, "type": "openai", "wire_api": _wire_api(),
            "base_url": _openai_v1_base_url(), "bearer_token_provider": _bearer_token,
        }],
        "models": [{"provider": _PROVIDER_NAME, "id": _MODEL, "model_id": _MODEL, "wire_model": _MODEL}],
    }


# ---------------------------------------------------------------------------
# Instructions & MCP
# ---------------------------------------------------------------------------

def _load_instructions() -> str:
    ci = BASE_DIR / "copilot-instructions.md"
    return ci.read_text(encoding="utf-8").strip() if ci.exists() else ""


def _load_mcp_servers() -> dict[str, dict] | None:
    """Load MCP servers from environment variables.

    Adapt this function for your agent's MCP server configuration. Return a
    ``dict[str, dict]`` keyed by server name: github-copilot-sdk 1.0.x converts
    ``mcp_servers`` with ``servers.items()``, so any other shape fails session
    creation and the Invocations call returns 502.

    Each value needs ``type`` plus ``url`` (``"http"``) or ``command``
    (``"stdio"``), and a ``tools`` allow-list. Pass an HTTPS URL ending in
    ``/mcp`` for HTTP servers.
    """
    servers: dict[str, dict] = {}
    mcp_fqdn = os.environ.get("MCP_SERVER_FQDN", "").strip()
    if mcp_fqdn:
        servers["mcp"] = {"type": "http", "url": f"https://{mcp_fqdn}/mcp", "tools": ["*"]}
    return servers or None


def _toolbox_enabled() -> bool:
    return bool(os.environ.get("TOOLBOX_NAME", "").strip())


class _ToolboxBridge:
    """Minimal MCP (streamable HTTP, JSON-RPC) client for one Foundry toolbox request.

    Bridges toolbox tools into Copilot SDK custom tools instead of handing the
    toolbox to the SDK's native MCP client: through the toolbox the native client
    rejected every result because the proxy returns ``structuredContent: null``
    (live, 2026-11-11). Learn shows the same bridge pattern for the Copilot SDK
    (https://learn.microsoft.com/azure/foundry/agents/how-to/tools/toolbox).

    The agent authenticates with its own agent identity (``https://ai.azure.com``).
    Per-user tools (``AgentOnBehalfOfUser`` / ``UserEntraToken`` connections) also
    need the platform's per-request ``x-agent-foundry-call-id``: the toolbox
    resolves the caller from it. It is forwarded unchanged, never parsed, logged
    or reused across requests
    (https://learn.microsoft.com/azure/foundry/agents/how-to/tools/tool-authentication).
    """

    def __init__(self, url: str, token: str, call_id: str) -> None:
        self.url = url
        self.headers = {"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream",
                        "Content-Type": "application/json"}
        if call_id:
            self.headers["x-agent-foundry-call-id"] = call_id
        self._id = 0

    async def _rpc(self, http, method: str, params: dict | None = None, *, notify: bool = False) -> dict:
        body: dict[str, Any] = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        if not notify:
            self._id += 1
            body["id"] = self._id
        async with http.post(self.url, json=body, headers=self.headers) as resp:
            if "mcp-session-id" in resp.headers:
                self.headers["mcp-session-id"] = resp.headers["mcp-session-id"]
            text = await resp.text()
            if notify:
                return {}
            if resp.status >= 400:
                raise RuntimeError(f"toolbox HTTP {resp.status}")
        messages = [text] if not text.lstrip().startswith(("event:", "data:")) else [
            line[5:].strip() for line in text.splitlines() if line.startswith("data:")]
        for raw in messages:
            msg = json.loads(raw) if raw else {}
            if msg.get("id") == body.get("id"):
                if "error" in msg:
                    raise RuntimeError(str(msg["error"].get("message", msg["error"]))[:500])
                return msg.get("result") or {}
        raise RuntimeError(f"toolbox: no JSON-RPC result for {method}")

    async def _session(self, http) -> None:
        await self._rpc(http, "initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                                             "clientInfo": {"name": "threadlight-ghcp", "version": "1"}})
        await self._rpc(http, "notifications/initialized", notify=True)

    async def list_tools(self) -> list[dict]:
        import aiohttp
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as http:
            await self._session(http)
            return (await self._rpc(http, "tools/list")).get("tools") or []

    async def call_tool(self, name: str, arguments: dict) -> str:
        import aiohttp
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=120)) as http:
            await self._session(http)
            result = await self._rpc(http, "tools/call", {"name": name, "arguments": arguments or {}})
        if result.get("structuredContent") is not None:
            return json.dumps(result["structuredContent"])
        return "\n".join(c.get("text", "") for c in result.get("content") or [] if c.get("type") == "text")


async def _toolbox_tools(call_id: str) -> list:
    """Copilot SDK tools for the configured toolbox (empty when not configured)."""
    name = os.environ.get("TOOLBOX_NAME", "").strip()
    if not name or not _BYOK_ENDPOINT or not _BYOK_CREDENTIAL:
        return []
    from copilot.tools import Tool, ToolResult

    if not call_id:
        logger.warning("toolbox: request without x-agent-foundry-call-id; per-user tools cannot resolve the caller")
    token = _BYOK_CREDENTIAL.get_token("https://ai.azure.com/.default").token
    url = f"{_BYOK_ENDPOINT}/toolboxes/{name}/mcp?api-version=v1"
    bridge = _ToolboxBridge(url, token, call_id)
    try:
        listed = await bridge.list_tools()
    except Exception as exc:  # noqa: BLE001 - a failing toolbox must not fail the turn
        logger.warning("toolbox: tools/list failed: %s", str(exc)[:300])
        return []

    def make(original: str, schema: dict | None, description: str):
        async def handler(invocation):
            try:
                # One bridge (one MCP session) per call: parallel tool calls never share state.
                text = await _ToolboxBridge(url, token, call_id).call_tool(original, invocation.arguments or {})
                return ToolResult(text_result_for_llm=text)
            except Exception as exc:  # noqa: BLE001
                return ToolResult(text_result_for_llm=f"tool error: {exc}", result_type="failure", error=str(exc)[:300])
        safe = re.sub(r"[^A-Za-z0-9_-]", "_", original)[:64]
        return Tool(name=safe, description=description or original, handler=handler,
                    parameters=schema or {"type": "object", "properties": {}})

    def needs_approval(tool: dict) -> bool:
        config = ((tool.get("_meta") or {}).get("tool_configuration") or {})
        return str(config.get("require_approval", "never")).lower() == "always"

    # The toolbox does not block tools/call for require_approval "always"; the
    # runtime must. This runtime has no approval step, so those tools are not
    # exposed (https://learn.microsoft.com/azure/foundry/agents/how-to/tools/use-toolbox-hosted-agent).
    held = [t.get("name") for t in listed if needs_approval(t)]
    if held:
        logger.warning("toolbox: %d tool(s) need approval and are not exposed: %s", len(held), held)
    tools = [make(t["name"], t.get("inputSchema"), t.get("description", ""))
             for t in listed if t.get("name") and not needs_approval(t)]
    logger.info("toolbox: %d tool(s) bridged", len(tools))
    return tools


# ---------------------------------------------------------------------------
# Session Management
# ---------------------------------------------------------------------------
# One CopilotClient per container, one Copilot session per FOUNDRY session.
#
# The caller's ``agent_session_id`` query parameter selects the conversation:
# the same id continues it, a different id never sees it. Without one, each
# invocation gets a fresh session that is closed afterwards. The container-wide
# ``FOUNDRY_AGENT_SESSION_ID`` is deliberately NOT a conversation key: one
# shared session made every Foundry evaluation row join the same conversation
# in the 2026-11-07 live run (21 s -> 135 s per row, earlier rows visible to
# later ones). A body with ``"new_conversation": true`` always gets a fresh
# session too.
#
# Lifecycle (github-copilot-sdk keeps transcripts on disk until
# ``client.delete_session(id)``; ``disconnect()`` only frees memory):
# * fresh / new_conversation sessions: disconnect, then delete from disk;
# * keyed sessions use the Foundry session id as the Copilot session id
#   (``create_session(session_id=key)``), so ``resume_session(key)`` restores
#   the conversation. The in-memory cache is LRU-bounded
#   (``COPILOT_MAX_SESSIONS``) and a session is reopened after
#   ``_SESSION_MAX_AGE_SECONDS`` so a BYOK bearer token minted at creation never
#   outlives its validity; both only disconnect and keep the transcript on disk.
# * at most ``COPILOT_MAX_DORMANT_SESSIONS`` (default 4x the cache) evicted
#   transcripts stay on disk; the oldest beyond that are deleted.
# Turns in one session are serialised.

VOICE_BRIDGE = os.environ.get("THREADLIGHT_VOICE_BRIDGE", "").strip().lower() in ("1", "true")

# Protocol (opt-in Responses): "invocations" (default) serves /invocations only.
# "responses" composes the documented multi-protocol host
# (InvocationAgentServerHost + ResponsesAgentServerHost, azure-ai-agentserver-
# invocations docstring) so /responses is served next to /invocations on the
# same Copilot conversation logic; the chat workspace, demo check and evals keep
# using /invocations. An unknown value fails closed: invalid is not "off".
AGENT_PROTOCOL = (os.environ.get("THREADLIGHT_AGENT_PROTOCOL", "") or "invocations").strip().lower()
if AGENT_PROTOCOL not in ("invocations", "responses"):
    raise RuntimeError(f"THREADLIGHT_AGENT_PROTOCOL must be invocations or responses, got {AGENT_PROTOCOL!r}")
if VOICE_BRIDGE and AGENT_PROTOCOL == "responses":
    raise RuntimeError("THREADLIGHT_VOICE_BRIDGE needs THREADLIGHT_AGENT_PROTOCOL=invocations: the voice "
                       "front-end is served on the Invocations host (/invocations_ws)")

if AGENT_PROTOCOL == "responses":
    from azure.ai.agentserver.responses import ResponsesAgentServerHost, TextResponse

    class _InvocationsAndResponsesHost(InvocationAgentServerHost, ResponsesAgentServerHost):
        """One process, one session store: /invocations and /responses."""

    app = _InvocationsAndResponsesHost()
elif VOICE_BRIDGE:
    # Same Invocations host plus the typed Voice Live Bridge routes
    # (/invocations_ws and /voice_conversation_engine).
    from azure.ai.agentserver.invocations.voice import (
        AgentError, ResponseCreated, ResponseDone, ResponseNone, ResponseOutputTextDone,
        SessionReady, SessionRejected, VoiceAgentServerHost, new_item_id, new_response_id,
    )
    app = VoiceAgentServerHost()
else:
    app = InvocationAgentServerHost()

_client: CopilotClient | None = None
_client_lock = asyncio.Lock()
_skills_dir = str(BASE_DIR / "skills")
_MAX_SESSIONS = max(1, int(os.environ.get("COPILOT_MAX_SESSIONS", "") or "16"))
_SESSION_MAX_AGE_SECONDS = 45 * 60
_MAX_DORMANT_SESSIONS = max(0, int(os.environ.get("COPILOT_MAX_DORMANT_SESSIONS", "") or str(4 * _MAX_SESSIONS)))
_dormant: "OrderedDict[str, None]" = OrderedDict()
_sessions: "OrderedDict[str, tuple[Any, float]]" = OrderedDict()
_session_locks: dict[str, asyncio.Lock] = {}
_sessions_lock = asyncio.Lock()


# ---------------------------------------------------------------------------
# Copilot runtime telemetry (opt-in: THREADLIGHT_COPILOT_TELEMETRY=1)
# ---------------------------------------------------------------------------
# The SDK 2.x runtime emits GenAI semantic-convention spans (invoke_agent,
# chat <model>, execute_tool ...) but exports only OTLP/HTTP or a file
# (https://github.com/microsoft/copilot-sdk/blob/main/docs/observability/opentelemetry.md).
# The hosted agent's own telemetry goes to the project's Application Insights
# through the platform-injected APPLICATIONINSIGHTS_CONNECTION_STRING
# (https://learn.microsoft.com/azure/foundry/agents/how-to/configure-hosted-agent-telemetry).
# This loopback receiver accepts the runtime's OTLP/JSON traces and exports them
# with the Azure Monitor exporter to that same resource, so runtime spans join
# the invocation's operation. Content capture stays off (metadata only).
_RUNTIME_BRIDGE_URL: str | None = None


def _telemetry_enabled() -> bool:
    return (os.environ.get("THREADLIGHT_COPILOT_TELEMETRY", "").strip().lower() in ("1", "true")
            and bool(os.environ.get("APPLICATIONINSIGHTS_CONNECTION_STRING", "").strip()))


def _otlp_id(value: str, size: int) -> int:
    value = value or ""
    if len(value) == size * 2:
        return int(value, 16)
    import base64
    return int.from_bytes(base64.b64decode(value), "big") if value else 0


def _otlp_value(value: dict):
    for key in ("stringValue", "boolValue", "doubleValue"):
        if key in value:
            return value[key]
    if "intValue" in value:
        return int(value["intValue"])
    if "arrayValue" in value:
        return [_otlp_value(v) for v in value["arrayValue"].get("values") or []]
    return None


def _otlp_attributes(items) -> dict:
    out = {}
    for item in items or []:
        converted = _otlp_value(item.get("value") or {})
        if converted is not None:
            out[item["key"]] = converted
    return out


def _otlp_status(status: dict, codes: dict):
    from opentelemetry.trace import Status, StatusCode
    code = codes.get(int(status.get("code") or 0), StatusCode.UNSET)
    return Status(code, status.get("message") or None) if code == StatusCode.ERROR else Status(code)


def _otlp_json_to_spans(payload: dict) -> list:
    """OTLP/JSON ``ExportTraceServiceRequest`` -> OpenTelemetry SDK ``ReadableSpan`` list."""
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import Event, ReadableSpan
    from opentelemetry.sdk.util.instrumentation import InstrumentationScope
    from opentelemetry.trace import SpanContext, SpanKind, StatusCode, TraceFlags
    kinds = {1: SpanKind.INTERNAL, 2: SpanKind.SERVER, 3: SpanKind.CLIENT, 4: SpanKind.PRODUCER, 5: SpanKind.CONSUMER}
    codes = {1: StatusCode.OK, 2: StatusCode.ERROR}
    spans = []
    for resource_spans in payload.get("resourceSpans") or []:
        resource = Resource.create(_otlp_attributes((resource_spans.get("resource") or {}).get("attributes")))
        for scope_spans in resource_spans.get("scopeSpans") or []:
            scope = InstrumentationScope((scope_spans.get("scope") or {}).get("name") or "copilot.runtime")
            for raw in scope_spans.get("spans") or []:
                trace_id = _otlp_id(raw.get("traceId", ""), 16)
                context = SpanContext(trace_id, _otlp_id(raw.get("spanId", ""), 8), is_remote=False,
                                      trace_flags=TraceFlags(TraceFlags.SAMPLED))
                parent_id = _otlp_id(raw.get("parentSpanId", ""), 8)
                parent = SpanContext(trace_id, parent_id, is_remote=True) if parent_id else None
                status = raw.get("status") or {}
                spans.append(ReadableSpan(
                    name=raw.get("name") or "copilot.runtime", context=context, parent=parent,
                    resource=resource, attributes=_otlp_attributes(raw.get("attributes")),
                    events=[Event(e.get("name") or "event", _otlp_attributes(e.get("attributes")),
                                  int(e.get("timeUnixNano") or 0)) for e in raw.get("events") or []],
                    kind=kinds.get(int(raw.get("kind") or 1), SpanKind.INTERNAL),
                    status=_otlp_status(status, codes),
                    start_time=int(raw.get("startTimeUnixNano") or 0), end_time=int(raw.get("endTimeUnixNano") or 0),
                    instrumentation_scope=scope))
    return spans


def _span_exporter():
    from azure.monitor.opentelemetry.exporter import AzureMonitorTraceExporter
    options = {"connection_string": os.environ["APPLICATIONINSIGHTS_CONNECTION_STRING"]}
    # Same rule as the AgentServer host's own exporter (azure-ai-agentserver-core _tracing).
    if os.environ.get("APPLICATIONINSIGHTS_AUTH_MODE", "").strip().lower() == "entra":
        from azure.identity import ManagedIdentityCredential
        options["credential"] = ManagedIdentityCredential()
    return AzureMonitorTraceExporter(**options)


def _runtime_span_bridge(exporter=None) -> str:
    """Start (once) the loopback OTLP/JSON receiver; returns its base URL."""
    global _RUNTIME_BRIDGE_URL
    if _RUNTIME_BRIDGE_URL:
        return _RUNTIME_BRIDGE_URL
    import http.server
    import threading
    exporter = exporter or _span_exporter()

    class Receiver(http.server.BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802 - http.server API
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            try:
                if self.path.rstrip("/").endswith("/v1/traces"):
                    spans = _otlp_json_to_spans(json.loads(body or b"{}"))
                    if spans:
                        exporter.export(spans)
            except Exception as exc:  # noqa: BLE001 - telemetry never affects the answer
                logger.warning("runtime span export failed: %s", type(exc).__name__)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *args):  # silence per-request access logs
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Receiver)
    threading.Thread(target=server.serve_forever, name="copilot-runtime-spans", daemon=True).start()
    _RUNTIME_BRIDGE_URL = f"http://127.0.0.1:{server.server_address[1]}"
    logger.info("Copilot runtime spans bridged to Application Insights via %s", _RUNTIME_BRIDGE_URL)
    return _RUNTIME_BRIDGE_URL


def _observability() -> dict | None:
    if not _telemetry_enabled():
        return None
    try:
        endpoint = _runtime_span_bridge()
    except Exception as exc:  # noqa: BLE001 - telemetry is optional
        logger.warning("Copilot runtime telemetry disabled: %s", type(exc).__name__)
        return None
    return {"telemetry": {"otlp_endpoint": endpoint, "otlp_protocol": "http/json", "exporter_type": "otlp-http",
                          "source_name": "threadlight.copilot.runtime", "capture_content": False}}


def _state_directory() -> str:
    """Where the Copilot runtime keeps session state (transcripts, journals).

    ``$HOME`` is the per-Foundry-session directory the platform persists across
    turns and idle periods, so this is a per-session journal that a resumed
    session reads back after compute restarts
    (https://learn.microsoft.com/azure/foundry/agents/concepts/hosted-agents#key-concepts).
    """
    return os.environ.get("COPILOT_HOME", "").strip() or str(pathlib.Path.home() / ".copilot")


def _new_client(github_token: str) -> CopilotClient:
    if not SDK_V2:
        return CopilotClient() if not github_token else CopilotClient(github_token=github_token)
    # mode="empty": no ambient shell or host-file tools; every session opts in
    # through tools.available_tools (Explicit client mode). The runtime is hosted
    # in-process by default (COPILOT_SDK_DEFAULT_CONNECTION=stdio keeps a child
    # process); empty mode needs an explicit state directory.
    github = {"token": github_token} if github_token else {"use_logged_in_user": False}
    options: dict[str, Any] = {"mode": "empty", "github": github,
                               "runtime": RuntimeConnection.for_default(base_directory=_state_directory())}
    observability = _observability()
    if observability:
        options["observability"] = observability
    return CopilotClient(**options)


async def _ensure_client() -> CopilotClient:
    """Start the CopilotClient once per worker."""
    global _client
    async with _client_lock:
        if _client is not None:
            return _client
        github_token = os.environ.get("GITHUB_TOKEN", "")
        if _byok_ready():
            # BYOK mode: Foundry model via Managed Identity, no token needed.
            client = _new_client("")
        elif github_token:
            # Copilot mode: GitHub-hosted models via personal/app token.
            client = _new_client(github_token)
        else:
            raise RuntimeError(
                "No auth configured. Set FOUNDRY_PROJECT_ENDPOINT + "
                "AZURE_AI_MODEL_DEPLOYMENT_NAME (BYOK Foundry) or GITHUB_TOKEN (GHCP)."
            )
        await client.start()
        logger.info("CopilotClient started (sdk=%s, mode=%s)", "2.x" if SDK_V2 else "1.0.x",
                    "BYOK" if _BYOK_ENDPOINT else "GITHUB_TOKEN")
        _client = client
        return client


# Tool allowlist. Without it a session also exposes the Copilot CLI built-ins
# (bash, create, edit, web_fetch, task, sql, ...): in the 2026-11-11 load test a
# recommend-only pilot ran `bash` 359 times (up to 260 s) and `web_fetch` (#192).
# `available_tools` is the session-wide allowlist, "only these tools exist for
# anyone" (https://docs.github.com/en/copilot/how-tos/copilot-sdk/features/custom-agents);
# entries are source-qualified (SDK ToolSet: builtin:/mcp:/custom:). The pilot gets
# its MCP tools, its custom (toolbox) tools and the `skill` tool for its skills.
# A built-in is added only by name through THREADLIGHT_BUILTIN_TOOLS, which the
# generator sets from an explicit SPEC § 11e `copilot_builtin_tools` opt-in.
_DEFAULT_TOOLS = ("mcp:*", "custom:*", "builtin:skill")
_BUILTIN_NAME = re.compile(r"[a-z][a-z0-9_]{0,63}")


def _available_tools() -> list[str]:
    tools = list(_DEFAULT_TOOLS)
    for name in os.environ.get("THREADLIGHT_BUILTIN_TOOLS", "").split(","):
        name = name.strip()
        if not name:
            continue
        if not _BUILTIN_NAME.fullmatch(name):
            logger.warning("Ignoring THREADLIGHT_BUILTIN_TOOLS entry %r: only plain built-in tool names", name)
            continue
        if f"builtin:{name}" not in tools:
            tools.append(f"builtin:{name}")
    return tools


def _builtin_names() -> set[str]:
    return {entry.split(":", 1)[1] for entry in _available_tools() if entry.startswith("builtin:")}


def _governed_tools() -> set[str]:
    """Tool ids routed to the governed tool gateway (THREADLIGHT_GOVERNED_TOOLS, set by the generator)."""
    return {t.strip() for t in os.environ.get("THREADLIGHT_GOVERNED_TOOLS", "").split(",") if t.strip()}


def _pre_tool_use_gate(servers: list[str], custom: list[str]):
    """SDK 2.x ``hooks.on_pre_tool_use`` gate: fail closed before any tool handler runs.

    Allows only tools of the configured MCP servers (``<server>-<tool>``), this
    session's custom tools and the allowlisted built-ins. A governed write
    (THREADLIGHT_GOVERNED_TOOLS) is always denied here: it runs only in the
    governed host, through the authenticated tool gateway. This is defence in
    depth next to ``tools.available_tools``; it is not the governance PEP.
    """
    governed, builtins = _governed_tools(), _builtin_names()
    prefixes = tuple(f"{server}-" for server in servers)

    async def gate(event, _invocation):
        name = str(event.get("toolName") or "")
        if any(name == tool or name.endswith("-" + tool) for tool in governed):
            reason = f"{name}: governed write, served only through the governed tool gateway"
        elif name in builtins or name in custom or (prefixes and name.startswith(prefixes)):
            return None
        else:
            reason = f"{name}: not in this pilot's tool allowlist"
        logger.warning("pre_tool_use gate denied %s", name)
        return {"permissionDecision": "deny", "permissionDecisionReason": reason}
    return gate


def _session_kwargs(tools: list | None = None) -> dict[str, Any]:
    """Session options for the installed SDK line.

    SDK 2.x: nested options; the bearer-token callback is re-registered on every
    create/resume (Provider routing on resume). SDK 1.0.x: flat options with a
    BYOK bearer token minted for this session.
    """
    instructions = _load_instructions()
    skills = [_skills_dir] if pathlib.Path(_skills_dir).is_dir() else []
    mcp = _load_mcp_servers()
    if SDK_V2:
        options: dict[str, Any] = {
            "working_directory": str(pathlib.Path.home()),
            "permissions": {"on_request": PermissionHandler.approve_all},
            "events": {"streaming": True},
            "tools": {"available_tools": _available_tools()},
            "hooks": {"handlers": {"on_pre_tool_use": _pre_tool_use_gate(
                list(mcp or {}), [getattr(t, "name", "") for t in tools or []])}},
        }
        inference = _inference_options()
        if inference:
            options["inference"] = inference
            options["github"] = {"capi": {"enabled": False}}
            options["model"] = f"{_PROVIDER_NAME}/{_MODEL}"
        elif _MODEL:
            options["model"] = _MODEL
        if tools:
            options["tools"]["definitions"] = tools
        if instructions:
            options["system_message"] = {"mode": "replace", "content": instructions}
        if skills:
            options["skills"] = {"enabled": True, "directories": skills}
        if mcp:
            options["mcp"] = {"servers": mcp}
        return options
    kwargs: dict[str, Any] = {
        "on_permission_request": PermissionHandler.approve_all,
        "available_tools": _available_tools(),
        "streaming": True,
        "working_directory": str(pathlib.Path.home()),
        "provider": _get_provider(),
        "model": _MODEL or None,
    }
    if tools:
        kwargs["tools"] = tools
    if instructions:
        kwargs["system_message"] = {"mode": "replace", "content": instructions}
    if skills:
        kwargs["skill_directories"] = skills
    if mcp:
        kwargs["mcp_servers"] = mcp
    return kwargs


async def _delete_transcript(session_id: str) -> None:
    """Best-effort ``client.delete_session``: removes the transcript from disk."""
    if _client is None or not session_id:
        return
    try:
        await _client.delete_session(session_id)
    except Exception as exc:  # noqa: BLE001 - cleanup must not fail the caller
        logger.warning("Copilot session delete failed for %s: %s", session_id, type(exc).__name__)


async def _close_session(session, *, delete: bool) -> None:
    """Disconnect; with ``delete`` also remove the on-disk transcript (best-effort)."""
    close = getattr(session, "disconnect", None)
    if close is not None:
        try:
            await close()
        except Exception as exc:  # noqa: BLE001 - cleanup must not fail the caller
            logger.warning("Copilot session disconnect failed: %s", type(exc).__name__)
    if delete:
        await _delete_transcript(str(getattr(session, "session_id", "") or ""))


class SessionResumeError(RuntimeError):
    """A stored conversation exists but could not be reopened (never replaced by an empty one)."""


_RESUME_ATTEMPTS = 2  # one retry for a transient CLI/transport error


def _is_not_found(exc: Exception) -> bool:
    return "not found" in str(exc).lower()


async def _stored_session_exists(client: CopilotClient, key: str) -> bool | None:
    """True/False from the SDK's O(1) metadata lookup; None when it cannot tell.

    Checking first avoids calling ``resume_session`` for every new Foundry
    session: a failing resume makes the SDK log a full "Session not found"
    traceback even though creating the session is the normal path.
    """
    lookup = getattr(client, "get_session_metadata", None)
    if lookup is None:
        return None
    try:
        return await lookup(key) is not None
    except Exception as exc:  # noqa: BLE001
        logger.warning("Session lookup for Foundry session %s failed (%s); trying resume", key, type(exc).__name__)
        return None


async def _open_keyed_session(client: CopilotClient, key: str):
    """Resume the stored conversation for ``key`` or create it when none exists.

    A resume error other than "not found" is retried once and then raised as
    ``SessionResumeError``: silently creating a new session would drop the
    caller's history without any trace.
    """
    exists = await _stored_session_exists(client, key)
    if exists is False:
        session = await client.create_session(session_id=key, **_session_kwargs())
        logger.info("Created Copilot session for Foundry session %s", key)
        return session
    last_error: Exception | None = None
    for attempt in range(1, _RESUME_ATTEMPTS + 1):
        try:
            session = await client.resume_session(key, **_session_kwargs())
            logger.info("Resumed Copilot session for Foundry session %s", key)
            return session
        except Exception as exc:  # noqa: BLE001
            if exists is None and _is_not_found(exc):
                session = await client.create_session(session_id=key, **_session_kwargs())
                logger.info("No stored Copilot session for Foundry session %s; created it", key)
                return session
            last_error = exc
            logger.warning("Resume of Foundry session %s failed (attempt %d/%d): %s: %s",
                           key, attempt, _RESUME_ATTEMPTS, type(exc).__name__, exc)
    logger.error("Could not resume Foundry session %s after %d attempts (%s); not starting an empty conversation",
                 key, _RESUME_ATTEMPTS, type(last_error).__name__)
    raise SessionResumeError(
        f"Could not resume conversation {key} ({type(last_error).__name__}); its history is kept. "
        "Retry the turn, or start a new conversation with a different agent_session_id."
    ) from last_error


async def _keyed_session(client: CopilotClient, key: str):
    """Cached session for ``key`` (caller holds the key's lock), creating it if needed."""
    stale = None
    async with _sessions_lock:
        entry = _sessions.get(key)
        if entry is not None and time.time() - entry[1] < _SESSION_MAX_AGE_SECONDS:
            _sessions.move_to_end(key)
            return entry[0]
        if entry is not None:
            stale = _sessions.pop(key)[0]
    if stale is not None:
        await _close_session(stale, delete=False)  # reopened below with a fresh token
    session = await _open_keyed_session(client, key)
    evicted = []
    async with _sessions_lock:
        _dormant.pop(key, None)
        _sessions[key] = (session, time.time())
        for old_key in list(_sessions):
            if len(_sessions) <= _MAX_SESSIONS:
                break
            lock = _session_locks.get(old_key)
            if old_key == key or (lock is not None and lock.locked()):
                continue  # never close a session in the middle of a turn
            evicted.append(_sessions.pop(old_key)[0])
            _session_locks.pop(old_key, None)
            _dormant[old_key] = None
        expired = []
        while len(_dormant) > _MAX_DORMANT_SESSIONS:
            expired.append(_dormant.popitem(last=False)[0])
    for old in evicted:
        await _close_session(old, delete=False)  # transcript kept: resume_session(key) restores it
    for old_key in expired:
        await _delete_transcript(old_key)
    return session


@asynccontextmanager
async def _conversation(session_key: str, call_id: str = "", telemetry: "_TurnTelemetry | None" = None):
    """Yield the Copilot session for one turn of ``session_key`` (fresh when empty)."""
    started, cold = time.time_ns(), _client is None
    client = await _ensure_client()
    if not session_key:
        tools = await _toolbox_tools(call_id) if _toolbox_enabled() else []
        session = await client.create_session(**_session_kwargs(tools))
        if telemetry is not None:
            telemetry.session_open(started, client_cold_start=cold, kind="fresh")
        try:
            yield session
        finally:
            await _close_session(session, delete=True)
        return
    async with _sessions_lock:
        lock = _session_locks.setdefault(session_key, asyncio.Lock())
    async with lock:
        session = await _keyed_session(client, session_key)
        if telemetry is not None:
            telemetry.session_open(started, client_cold_start=cold, kind="keyed")
        yield session


def _session_key(request: Request) -> str:
    """The caller's Foundry ``agent_session_id``; empty means a fresh conversation."""
    params = getattr(request, "query_params", None) or {}
    return str(params.get("agent_session_id") or "").strip()


# ---------------------------------------------------------------------------
# SSE Streaming Handler
# ---------------------------------------------------------------------------

def _event_payload(event) -> dict | None:
    """Serialise one SDK event without letting a bad field abort the SSE stream.

    github-copilot-sdk 1.0.x ``to_dict()`` raises AssertionError on some usage
    fields (e.g. ``timeToFirstTokenMs``); in the 2026-11-07 live deploy that
    killed the stream mid-response. Message events keep their text.
    """
    try:
        return event.to_dict()
    except Exception as exc:  # noqa: BLE001
        event_type = getattr(getattr(event, "type", None), "value", str(getattr(event, "type", "")))
        logger.warning("Skipping unserialisable %s event: %s", event_type, type(exc).__name__)
        if event_type in ("assistant.message", "assistant.message_delta"):
            data = getattr(event, "data", None)
            content = getattr(data, "content", None) or getattr(data, "delta_content", None) or ""
            return {"type": event_type, "data": {"content": content}}
        return None


# ---------------------------------------------------------------------------
# Citation check (THREADLIGHT_CITATION_CHECK = off | drop | mark)
# ---------------------------------------------------------------------------
# A grounded answer may cite only what the knowledge tools returned in the same
# turn (field test 2026-12, Q07: the answer cited POL-HR-005 §2, a clause its
# tool call never returned). Every bracketed document citation of an assistant
# message ("[POL-HR-005 v1.4 §2]", several separated by ";") is checked against
# that turn's tool results: the document id must appear in one retrieved record
# and, when the citation names a clause (§2, section 2, clause 2), that record
# must carry the clause. "drop" removes the unverified ones and says how many,
# "mark" appends " (unverified)", "off" (default; generate-only sets "drop" for
# grounded pilots) leaves the text alone. Business rule ids (default BR-<n>,
# THREADLIGHT_CITATION_IGNORE) are SPEC rules, not retrieved documents. The turn
# span records counts only (metadata, never the citations or the answer).

CITATION_CHECK = (os.environ.get("THREADLIGHT_CITATION_CHECK", "") or "off").strip().lower()
if CITATION_CHECK not in ("off", "drop", "mark"):
    raise RuntimeError(f"THREADLIGHT_CITATION_CHECK must be off, drop or mark, got {CITATION_CHECK!r}")
_CITATION_IGNORE = re.compile(os.environ.get("THREADLIGHT_CITATION_IGNORE", "") or r"BR-\d+")
_CITATION_BRACKET = re.compile(r" ?\[([^\[\]\n]{2,200})\](?!\()")
_DOC_ID = re.compile(r"\b[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+\b")
_CLAUSE_MARK = r"(?:§+\s*|\b(?:section|clause|sec\.|article|art\.)\s+)"
_CLAUSE = re.compile(_CLAUSE_MARK + r"([A-Za-z0-9]+(?:\.[A-Za-z0-9]+)*)", re.I)
_CLAUSE_KEYS = ("clause", "clause_id", "section", "section_id", "paragraph", "article")


class _TurnCitations:
    """The tool results of one turn and the check of its assistant messages."""

    def __init__(self, telemetry: "_TurnTelemetry | None" = None) -> None:
        self._units: list[tuple[str, set[str]]] = []
        self._telemetry = telemetry

    def observe(self, event) -> None:
        if CITATION_CHECK == "off" or _event_kind(event) != "tool.execution_complete":
            return
        result = getattr(getattr(event, "data", None), "result", None)
        for value in (getattr(result, "content", None), getattr(result, "detailed_content", None),
                      getattr(result, "structured_content", None), result if isinstance(result, str) else None):
            if value is None:
                continue
            self._add(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str))

    def _add(self, text: str) -> None:
        try:
            data = json.loads(text)
        except (TypeError, ValueError):
            data = None
        if isinstance(data, (dict, list)):
            self._walk(data)
        else:
            self._units += [(part, set()) for part in re.split(r"\n\s*\n", text) if part.strip()]

    def _walk(self, node) -> None:
        if isinstance(node, list):
            for item in node:
                self._walk(item)
        elif isinstance(node, dict):
            children = [v for v in node.values() if isinstance(v, (dict, list))]
            if not any(isinstance(v, dict) or (isinstance(v, list) and any(isinstance(i, dict) for i in v))
                       for v in children):
                clauses = {str(v).strip().lstrip("§").strip().lower() for k, v in node.items()
                           if str(k).lower() in _CLAUSE_KEYS and isinstance(v, (str, int))}
                self._units.append((json.dumps(node, ensure_ascii=False), clauses))
            for child in children:
                self._walk(child)
        elif isinstance(node, str):
            self._units += [(part, set()) for part in re.split(r"\n\s*\n", node) if part.strip()]

    def _verified(self, doc: str, clause: str | None) -> bool:
        for text, clauses in self._units:
            if not re.search(rf"(?<![\w-]){re.escape(doc)}(?![\w-])", text, re.I):
                continue
            if clause is None or clause.lower() in clauses:
                return True
            if re.search(_CLAUSE_MARK + re.escape(clause) + r"(?![\w.])", text, re.I):
                return True
        return False

    def check(self, text: str) -> str:
        if CITATION_CHECK == "off" or not text:
            return text
        checked = unverified = 0

        def bracket(match: re.Match) -> str:
            nonlocal checked, unverified
            kept = []
            for part in match.group(1).split(";"):
                doc = _DOC_ID.search(part)
                if doc is None or _CITATION_IGNORE.fullmatch(doc.group(0)):
                    kept.append(part)
                    continue
                checked += 1
                clause = _CLAUSE.search(part)
                if self._verified(doc.group(0), clause.group(1) if clause else None):
                    kept.append(part)
                    continue
                unverified += 1
                if CITATION_CHECK == "mark":
                    kept.append(part.rstrip() + " (unverified)")
            if not kept:
                return ""
            lead = " " if match.group(0).startswith(" ") else ""
            return f"{lead}[{';'.join(kept)}]"

        out = _CITATION_BRACKET.sub(bracket, text)
        if self._telemetry is not None:
            self._telemetry.citations(checked, unverified)
        if unverified:
            logger.warning("Citation check: %d of %d citation(s) not in this turn's tool results (%s)",
                           unverified, checked, CITATION_CHECK)
        if unverified and CITATION_CHECK == "drop":
            noun = "citation" if unverified == 1 else "citations"
            out = (out.rstrip() + f"\n\n(Removed {unverified} {noun} not in the sources retrieved for this "
                   "answer.)")
        return out


async def _stream_response(invocation_id: str, input_text: str, session_key: str = "", call_id: str = ""):
    """Stream CopilotClient events as SSE."""
    telemetry = _TurnTelemetry(invocation_id)
    try:
        async with _conversation(session_key, call_id, telemetry) as session:
            async for chunk in _stream_session(session, invocation_id, input_text, telemetry):
                yield chunk
    except SessionResumeError as exc:
        telemetry.finish(error=True)
        yield f"data: {json.dumps({'type': 'error', 'message': str(exc)})}\n\n".encode()
        yield f"event: done\ndata: {json.dumps({'invocation_id': invocation_id})}\n\n".encode()
    finally:
        telemetry.finish()


async def _stream_session(session, invocation_id: str, input_text: str, telemetry: "_TurnTelemetry | None" = None):
    queue: asyncio.Queue = asyncio.Queue()
    cites = _TurnCitations(telemetry)

    def on_event(event):
        if telemetry is not None:
            telemetry.observe(event)
        cites.observe(event)
        if event.type == SessionEventType.SESSION_IDLE:
            queue.put_nowait(None)
        elif event.type == SessionEventType.SESSION_ERROR:
            queue.put_nowait(RuntimeError(getattr(event.data, "message", "error")))
        else:
            queue.put_nowait(event)

    unsubscribe = session.on(on_event)
    try:
        if telemetry is not None:
            telemetry.sent()
        await session.send(input_text)
        while True:
            item = await queue.get()
            if item is None:
                break
            if isinstance(item, Exception):
                yield f"data: {json.dumps({'type': 'error', 'message': str(item)})}\n\n".encode()
                break
            payload = _event_payload(item)
            if payload is not None:
                if payload.get("type") == "assistant.message" and isinstance(payload.get("data"), dict):
                    payload["data"]["content"] = cites.check(payload["data"].get("content") or "")
                yield f"data: {json.dumps(payload)}\n\n".encode()

        yield f"event: done\ndata: {json.dumps({'invocation_id': invocation_id})}\n\n".encode()
    finally:
        unsubscribe()


_HEARTBEAT_SECONDS = 15


async def _final_answer_response(input_text: str, session_key: str = "", call_id: str = ""):
    """Non-streaming mode (``"stream": false``): emit only the final answer text.

    Used by Foundry evaluations: the full SSE event stream is 200-300 KB per
    case, which exhausted the judge model's TPM (429) and exceeded the eval
    result size limit (413). Newline heartbeats keep the connection alive
    while the agent works; they are whitespace for the evaluators.
    """
    telemetry = _TurnTelemetry()
    try:
        async with _conversation(session_key, call_id, telemetry) as session:
            async for chunk in _final_answer_session(session, input_text, telemetry):
                yield chunk
    except SessionResumeError as exc:
        telemetry.finish(error=True)
        yield f"Error: {exc}".encode("utf-8")
    finally:
        telemetry.finish()


async def _final_answer_session(session, input_text: str, telemetry: "_TurnTelemetry | None" = None):
    queue: asyncio.Queue = asyncio.Queue()
    cites = _TurnCitations(telemetry)

    def on_event(event):
        if telemetry is not None:
            telemetry.observe(event)
        cites.observe(event)
        if event.type == SessionEventType.SESSION_IDLE:
            queue.put_nowait(None)
        elif event.type == SessionEventType.SESSION_ERROR:
            queue.put_nowait(RuntimeError(getattr(event.data, "message", "error")))
        elif getattr(event.type, "value", "") == "assistant.message":
            queue.put_nowait(getattr(getattr(event, "data", None), "content", None) or "")

    unsubscribe = session.on(on_event)
    final = ""
    try:
        if telemetry is not None:
            telemetry.sent()
        await session.send(input_text)
        while True:
            try:
                item = await asyncio.wait_for(queue.get(), timeout=_HEARTBEAT_SECONDS)
            except asyncio.TimeoutError:
                yield b"\n"
                continue
            if item is None:
                break
            if isinstance(item, Exception):
                final = f"Error: {item}"
                break
            if item.strip():
                final = item
        yield (cites.check(final) if final and not final.startswith("Error: ") else
               final or "Error: the agent returned no answer.").encode("utf-8")
    finally:
        unsubscribe()


async def _read_invocation(request: Request) -> tuple[dict[str, Any], str]:
    """The request body as ``(options, input_text)``.

    Accepted: a JSON object with ``input`` (or ``message``), a JSON string, or
    plain UTF-8 text. ``azd ai agent invoke <agent> "<text>"`` sends the text as
    is; it returned HTTP 400 when only JSON objects were accepted.
    """
    raw = await request.body()
    text = raw.decode("utf-8").strip()  # UnicodeDecodeError is a ValueError
    try:
        data = json.loads(text) if text else None
    except json.JSONDecodeError:
        data = text
    if not isinstance(data, dict):
        # A JSON string is the input; any other non-object JSON (42, true,
        # null, [1, 2]) is plain text that happens to parse as JSON.
        data = {"input": data if isinstance(data, str) else text}
    input_text = data.get("input") if data.get("input") is not None else data.get("message")
    if not isinstance(input_text, str) or not input_text.strip():
        raise ValueError('missing or empty "input" field')
    return data, input_text



# ---------------------------------------------------------------------------
# Durable turns (opt-in: THREADLIGHT_DURABLE_TURNS=1)
# ---------------------------------------------------------------------------
# Without this mode a turn is one synchronous SSE stream: a client disconnect,
# process crash or session stop leaves no id to reconnect to and the outcome is
# UNKNOWN. With it, each streamed turn runs as an AgentServer resilient task
# (https://learn.microsoft.com/azure/foundry/agents/how-to/recover-long-running-work):
# * the invocation id is the durable turn id (input_id); the Foundry session id
#   is the task id of a multi-turn chain (a fresh conversation is a one-shot task);
# * events go to a file-backed replay stream keyed by the turn id, so
#   GET /invocations/{id}?stream=true&starting_after=<seq> reconnects, and
#   GET /invocations/{id} returns the turn status and final answer;
# * the turn keeps running when the client disconnects; after a crash the
#   startup scan re-enters it (at-least-once entry);
# * the user message is sent to the Copilot session at most once: a watermark is
#   written before the send, and a recovered turn reads the session transcript
#   instead (final answer present: reuse it; user message present: ask the
#   session to continue; absent: send it). Effects inside a turn still need their
#   own idempotency (threadlight-governed-actions § Recovered handlers).
# Toolbox turns (per-request caller context) and "stream": false keep the
# synchronous path.

DURABLE_TURNS = os.environ.get("THREADLIGHT_DURABLE_TURNS", "").strip().lower() in ("1", "true")
_RECOVERY_PROMPT = ("Your previous turn was interrupted before you finished. Continue from where you stopped "
                    "and give your final answer to my last message.")
_TERMINAL_TURN = ("completed", "failed")


def _turn_dir() -> pathlib.Path:
    return pathlib.Path(_state_directory()) / "threadlight-turns"


def _turn_path(turn_id: str) -> pathlib.Path:
    if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", turn_id or ""):
        raise ValueError("invalid turn id")
    return _turn_dir() / "records" / f"{turn_id}.json"


def _load_turn(turn_id: str) -> dict | None:
    try:
        return json.loads(_turn_path(turn_id).read_text())
    except (OSError, ValueError):
        return None


def _save_turn(record: dict) -> None:
    """Atomic, fsynced: the send watermark must be durable before the send."""
    path = _turn_path(record["turn_id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(record, handle)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


def _payload_kind(payload) -> str:
    return str((payload or {}).get("type") or "")


def _event_content(payload) -> str:
    data = (payload or {}).get("data") or {}
    return str(data.get("content") or "")


async def _transcript_after_crash(session, text: str) -> tuple[str, str | None]:
    """('answered', answer) | ('received', None) | ('missing', None) | ('unknown', None)."""
    get_events = getattr(session, "get_events", None)
    if get_events is None:
        return "unknown", None
    try:
        events = [_event_payload(event) or {} for event in await get_events()]
    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not read the transcript of a recovered turn: %s", type(exc).__name__)
        return "unknown", None
    logger.info("Recovered transcript: %d events, %d user messages", len(events),
                sum(_payload_kind(e) == "user.message" for e in events))
    last_user = max((i for i, e in enumerate(events)
                     if _payload_kind(e) == "user.message" and text in _event_content(e)), default=None)
    if last_user is None:
        return "missing", None
    answers = [_event_content(e) for e in events[last_user + 1:] if _payload_kind(e) == "assistant.message"]
    later_user = any(_payload_kind(e) == "user.message" for e in events[last_user + 1:])
    if answers and answers[-1].strip() and not later_user:
        return "answered", answers[-1]
    return "received", None


if DURABLE_TURNS:
    from azure.ai.agentserver.core.streaming import streams
    from azure.ai.agentserver.core.tasks import (
        TaskConflictError, TaskContext, multi_turn_task, set_resilient_tasks_enabled, task,
    )

    set_resilient_tasks_enabled(True)  # before host startup: the startup scan recovers turns
    streams.use_file_backed_replay(storage_dir=_turn_dir() / "streams", cursor_fn=lambda event: event["seq"])

    async def _run_durable_turn(ctx) -> dict:
        turn = dict(ctx.input)
        turn_id, text, key = turn["turn_id"], turn["input"], turn["session_key"]
        record = _load_turn(turn_id) or {"turn_id": turn_id, "status": "running", "sent": False,
                                         "session_key": key, "fresh": not key}
        stream = await streams.get_or_create(turn_id)
        last = await stream.last_cursor()
        seq = -1 if last is None else last

        async def emit(payload, *, close=False):
            nonlocal seq
            seq += 1
            await stream.emit({"seq": seq, **payload}, close=close)

        if record["status"] in _TERMINAL_TURN:
            return {"status": record["status"]}
        recovered = ctx.entry_mode == "recovered"
        conversation = key or f"turn-{turn_id}"
        telemetry = _TurnTelemetry(turn_id)
        answer, status = "", "completed"
        try:
            client = await _ensure_client()
            async with _sessions_lock:
                lock = _session_locks.setdefault(conversation, asyncio.Lock())
            async with lock:
                session = await (_keyed_session(client, conversation) if key
                                 else _open_keyed_session(client, conversation))
                send = text
                if recovered and record["sent"]:
                    state, previous = await _transcript_after_crash(session, text)
                    logger.info("Recovered turn %s: transcript %s", turn_id, state)
                    await emit({"type": "threadlight.turn.recovered", "data": {"transcript": state}})
                    send = None if state == "answered" else text if state == "missing" else _RECOVERY_PROMPT
                    if state == "answered":
                        answer = previous or ""
                        await emit({"type": "assistant.message", "data": {"content": answer}})
                if send is not None:
                    record["sent"] = True
                    _save_turn(record)  # watermark BEFORE the upstream send
                    queue: asyncio.Queue = asyncio.Queue()

                    cites = _TurnCitations(telemetry)

                    def on_event(event):
                        telemetry.observe(event)
                        cites.observe(event)
                        if event.type == SessionEventType.SESSION_IDLE:
                            queue.put_nowait(None)
                        elif event.type == SessionEventType.SESSION_ERROR:
                            queue.put_nowait(RuntimeError(getattr(event.data, "message", "error")))
                        else:
                            queue.put_nowait(event)

                    unsubscribe = session.on(on_event)
                    try:
                        telemetry.sent()
                        await session.send(send)
                        if not recovered and os.environ.get("THREADLIGHT_SIMULATE_CRASH_AFTER_SEND") == "1":
                            # Crash-test hook (off unless set): die while the model call is in flight.
                            logger.warning("Simulated crash after the upstream send of turn %s", turn_id)
                            os._exit(137)
                        while True:
                            item = await queue.get()
                            if item is None:
                                break
                            if isinstance(item, Exception):
                                status = "failed"
                                await emit({"type": "error", "message": str(item)})
                                break
                            payload = _event_payload(item)
                            if payload is None:
                                continue
                            if _payload_kind(payload) == "assistant.message" and isinstance(payload.get("data"), dict):
                                payload["data"]["content"] = cites.check(_event_content(payload))
                            if _payload_kind(payload) == "assistant.message" and _event_content(payload).strip():
                                answer = _event_content(payload)
                            await emit(payload)
                    finally:
                        unsubscribe()
                if not key:
                    await _close_session(session, delete=True)
        except Exception as exc:  # noqa: BLE001
            status = "failed"
            logger.error("Durable turn %s failed: %s", turn_id, type(exc).__name__)
            await emit({"type": "error", "message": str(exc)})
        finally:
            telemetry.finish(error=status != "completed")
        record.update(status=status, answer=answer)
        _save_turn(record)
        await emit({"type": "done", "invocation_id": turn_id, "status": status}, close=True)
        return {"status": status}

    @multi_turn_task(name="threadlight_copilot_conversation")
    async def _durable_conversation_turn(ctx: TaskContext[dict]) -> dict:
        return await _run_durable_turn(ctx)

    @task(name="threadlight_copilot_turn")
    async def _durable_fresh_turn(ctx: TaskContext[dict]) -> dict:
        return await _run_durable_turn(ctx)

    def _sse(event) -> bytes:
        frame = {k: v for k, v in event.items() if k != "seq"}
        if frame.get("type") == "done":
            return (f"id: {event['seq']}\nevent: done\ndata: "
                    f"{json.dumps({'invocation_id': frame['invocation_id'], 'status': frame['status']})}\n\n").encode()
        return f"id: {event['seq']}\ndata: {json.dumps(frame)}\n\n".encode()

    async def _replay(turn_id: str, after: int | None):
        stream = await streams.get_or_create(turn_id)
        async for event in stream.subscribe(after=after):
            yield _sse(event)

    async def _start_durable(turn_id: str, input_text: str, session_key: str, call_id: str):
        payload = {"turn_id": turn_id, "input": input_text, "session_key": session_key, "call_id": call_id}
        _save_turn({"turn_id": turn_id, "status": "running", "sent": False,
                    "session_key": session_key, "fresh": not session_key})
        # First frame, before any upstream work: the caller holds the durable id even
        # if the process dies right after the send (headers flush with the first chunk).
        stream = await streams.get_or_create(turn_id)
        await stream.emit({"seq": 0, "type": "threadlight.turn.accepted", "invocation_id": turn_id})
        if session_key:
            await _durable_conversation_turn.start(task_id=session_key, input_id=turn_id, input=payload)
        else:
            await _durable_fresh_turn.start(task_id=f"turn-{turn_id}", input=payload)

    @app.get_invocation_handler
    async def handle_get_invocation(request: Request) -> Response:
        turn_id = str(request.path_params.get("invocation_id") or "")
        try:
            record = _load_turn(turn_id)
        except ValueError:
            record = None
        if record is None:
            return JSONResponse(status_code=404, content={"error": "not_found", "invocation_id": turn_id})
        if str(request.query_params.get("stream", "")).lower() == "true":
            after = request.query_params.get("starting_after")
            return StreamingResponse(
                _replay(turn_id, int(after) if after not in (None, "") else None),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-cache", "x-threadlight-turn-id": turn_id})
        body = {"invocation_id": turn_id, "status": record["status"],
                "native_retrievable_id": True, "upstream_sent": record.get("sent", False)}
        if record["status"] in _TERMINAL_TURN:
            body["answer"] = record.get("answer", "")
        return JSONResponse(body)

@app.invoke_handler
async def handle_invoke(request: Request) -> Response:
    try:
        data, input_text = await _read_invocation(request)
    except ValueError:
        return JSONResponse(
            status_code=400,
            content={
                "error": "invalid_request",
                "message": (
                    'Request body must be plain text or a JSON object with a non-empty "input" string, '
                    'e.g. {"input": "What can you help me with?"}'
                ),
            },
        )
    # "new_conversation": true (sent per row by evals/run_evals.py) starts a fresh
    # conversation even when the caller reuses one agent_session_id: the
    # Foundry eval sent all rows with one session id in the 2026-11-07 live run.
    # The platform forwards invocations bodies untouched, so this never affects
    # sandbox routing, and the caller's ongoing session is left as it was.
    session_key = "" if data.get("new_conversation") is True else _session_key(request)
    # The toolbox call id is per request: a toolbox turn always uses a fresh
    # session so no session keeps a previous request's caller context.
    call_id = str(getattr(request.state, "call_id", "") or "")
    if _toolbox_enabled():
        session_key = ""
    if data.get("stream") is False:
        return StreamingResponse(
            _final_answer_response(input_text, session_key, call_id),
            media_type="text/plain; charset=utf-8",
            headers={"Cache-Control": "no-cache"},
        )
    if DURABLE_TURNS and not _toolbox_enabled():
        turn_id = str(request.state.invocation_id)
        try:
            await _start_durable(turn_id, input_text, session_key, call_id)
        except TaskConflictError:
            _save_turn({"turn_id": turn_id, "status": "failed", "sent": False, "session_key": session_key,
                        "fresh": not session_key, "answer": "", "reason": "turn_in_progress"})
            stream = await streams.get_or_create(turn_id)
            await stream.emit({"seq": 1, "type": "done", "invocation_id": turn_id, "status": "failed"}, close=True)
            return JSONResponse(status_code=409, content={
                "error": "turn_in_progress",
                "message": "This conversation already has a turn in progress; reconnect to it by its id."})
        return StreamingResponse(
            _replay(turn_id, None), media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "x-threadlight-turn-id": turn_id})
    return StreamingResponse(
        _stream_response(request.state.invocation_id, input_text, session_key, call_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


if AGENT_PROTOCOL == "responses":
    _response_chains: "OrderedDict[str, str]" = OrderedDict()
    _MAX_RESPONSE_CHAINS = 1024

    def _responses_session_key(request, context) -> str:
        """The Copilot session key of a Responses turn ("" = fresh).

        A ``conversation_id`` turn uses ``context.conversation_chain_id`` (the
        same for every turn of the conversation). Without steering the SDK gives
        each ``previous_response_id`` turn its own chain id, so the chain is kept
        here: response id -> session key (in memory; after a restart the chain
        starts a new Copilot conversation, a conversation id does not).
        """
        if _toolbox_enabled():
            return ""
        if getattr(context, "conversation_id", None):
            return str(context.conversation_chain_id)
        previous = (request.get("previous_response_id") if isinstance(request, dict)
                    else getattr(request, "previous_response_id", None))
        key = _response_chains.get(str(previous or "")) or str(context.response_id)
        _response_chains[str(context.response_id)] = key
        while len(_response_chains) > _MAX_RESPONSE_CHAINS:
            _response_chains.popitem(last=False)
        return key

    @app.response_handler
    async def handle_response(request, context, cancellation_signal):
        """One Copilot turn per Responses request; the final answer is the output text.

        Chained requests continue their Copilot session (see
        ``_responses_session_key``); a toolbox turn uses a fresh session, as on
        /invocations. Citations are checked as on the non-streaming path.
        """
        input_text = await context.get_input_text()
        session_key = _responses_session_key(request, context)
        call_id = str(getattr(getattr(context, "platform_context", None), "call_id", "") or "")

        async def answer() -> str:
            chunks = [chunk async for chunk in _final_answer_response(input_text, session_key, call_id)]
            return b"".join(chunks).decode("utf-8").strip()

        return TextResponse(context, request, text=answer)


# ---------------------------------------------------------------------------
# Voice Live Bridge Protocol 1.0 (opt-in Foundry Hosted Voice front-end)
# ---------------------------------------------------------------------------
# https://learn.microsoft.com/azure/foundry/how-to/voice-first-with-hosted-agent
# The managed `kind: voice` wrapper (Voice Live) owns microphone audio, speech
# recognition, turn detection, synthesis and playback interruption. It sends
# finalised caller text here as `user.message`; the reply is the final answer
# of one turn of the SAME Copilot session logic as /invocations (tools, MCP,
# skills and any governance stay in this text agent).
#
# * One voice call (one Bridge WebSocket) = one Copilot conversation, keyed by
#   a per-call id; never the container-wide FOUNDRY_AGENT_SESSION_ID. The call
#   transcript is deleted at session.end or disconnect. A reconnect on a new
#   WebSocket starts a new conversation.
# * Only the final assistant message is spoken (intermediate "Let me check"
#   messages and tool events are not), as response.output_text.done, with
#   markdown markup removed (the agent's instructions are written for text).
# * Voice Live fails a response with `response_timeout:first_output` when no
#   output arrives before the deadlines it announces in session.start
#   (first_output_ms / idle_ms; 30 s each in the 2026-11-10 live run). A turn
#   with MCP tool calls easily takes longer, so while the turn runs the
#   container speaks a short hold message (THREADLIGHT_VOICE_HOLD_TEXT) as its
#   own output item before each deadline, then the final answer.
# * Turns in a call run in arrival order. user.barge_in, response.cancelled
#   and response.timeout cancel the active turn and abort the Copilot turn; no
#   further output is sent for that response. heard_text is not written back:
#   the Copilot transcript keeps the full answer.

_VOICE_MAX_INPUT_CHARS = 16_000
_VOICE_MAX_PENDING_TURNS = 4
_VOICE_ABORT_WAIT_SECONDS = 5
_VOICE_HOLD_SECONDS = float(os.environ.get("THREADLIGHT_VOICE_HOLD_SECONDS", "") or "4")
# Hold message in the caller's language when THREADLIGHT_VOICE_HOLD_TEXT is not set
# (review 2026-11-12: Italian calls had an English hold message).
_VOICE_HOLD_TEXTS = {
    "en": "One moment, I'm checking that.", "it": "Un momento, sto verificando.",
    "es": "Un momento, lo estoy comprobando.", "fr": "Un instant, je vérifie.",
    "de": "Einen Moment, ich prüfe das.", "pt": "Um momento, estou a verificar.",
    "el": "Μια στιγμή, το ελέγχω.",
}
_VOICE_LANGUAGE_WORDS = {
    "en": {"the", "please", "and", "to", "of", "is", "it", "my", "should", "we", "return", "hi", "can", "you", "this", "what"},
    "it": {"il", "lo", "la", "di", "che", "per", "un", "una", "reso", "può", "puoi", "valuti", "dobbiamo", "non", "è",
           "mi", "buongiorno", "grazie", "sono", "favore", "del", "della", "questo", "vorrei", "ciao"},
    "es": {"el", "los", "por", "favor", "que", "devolución", "puede", "hola", "quiero", "esta", "gracias"},
    "fr": {"le", "les", "pour", "est", "bonjour", "retour", "vous", "je", "merci", "une", "des"},
    "de": {"der", "die", "das", "und", "bitte", "ist", "ich", "rückgabe", "guten", "können", "eine"},
    "pt": {"o", "os", "por", "favor", "devolução", "obrigado", "olá", "uma", "não", "você"},
}


def _voice_language(text: str) -> str:
    """Best-effort language of a recognised utterance; English when unsure."""
    if any("\u0370" <= ch <= "\u03ff" for ch in text):
        return "el"
    words = re.findall(r"[^\W\d_]+", text.lower())
    scores = {lang: sum(w in vocab for w in words) for lang, vocab in _VOICE_LANGUAGE_WORDS.items()}
    best = max(scores, key=lambda lang: (scores[lang], lang == "en"))
    return best if scores[best] > scores["en"] else "en"


def _voice_hold_text(utterance: str) -> str:
    configured = os.environ.get("THREADLIGHT_VOICE_HOLD_TEXT", "").strip()
    return configured or _VOICE_HOLD_TEXTS[_voice_language(utterance)]
# Speech recognition drops separators from spoken identifiers ("RMA2026104418" for a spoken
# RMA-2026-104418, live voice eval 2026-11-11), and long spoken answers cost audio time.
_VOICE_NOTE = ("Host note: this is a spoken call; the caller's words come from speech recognition. "
               "Answer in the same language as the caller, every word including labels and decision names "
               "(say \"approvare il rimborso\", not \"approve_refund\", to an Italian caller). "
               "Identifiers and numbers may have lost their separators or spacing (ABC-2026-0042 heard as "
               "ABC20260042 or ABC 2026 0042): restore the format your tools expect before calling them, and "
               "if a lookup still finds nothing, ask the caller to spell the identifier. Keep the spoken answer "
               "short: the outcome, the main reason and the next step, without reading long identifiers aloud.")


def _voice_prompt(utterance: str) -> str:
    return _VOICE_NOTE + "\n\nCaller: " + utterance


_MD_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_MD_EMPHASIS = re.compile(r"(\*\*|__|`)")
_MD_LINE_PREFIX = re.compile(r"^[ \t]*(?:#{1,6}[ \t]+|[-*+][ \t]+|>[ \t]?)", re.M)


def _speakable(text: str) -> str:
    """Drop markdown markup (links, emphasis, code ticks, headings, bullets) before speech; keep the words."""
    text = _MD_LINK.sub(r"\1", text)
    text = _MD_EMPHASIS.sub("", text)
    text = _MD_LINE_PREFIX.sub("", text)
    return "\n".join(line.rstrip() for line in text.splitlines()).strip()


def _voice_hold_schedule(*, first_output_ms: int, idle_ms: int, hold_seconds: float) -> tuple[float, float]:
    """(first hold delay, repeat interval) in seconds, inside Voice Live's announced deadlines."""
    first = min(hold_seconds, first_output_ms / 2000)
    idle = idle_ms / 1000
    repeat = min(20.0, idle - 10 if idle >= 20 else idle / 2)
    return first, repeat


class _VoiceCall:
    def __init__(self, bridge_session) -> None:
        self.bridge_session = bridge_session  # held so id() is never reused while registered
        self.key = f"voice-{uuid.uuid4().hex}"
        self.lock = asyncio.Lock()
        self.tasks: dict[str, asyncio.Task] = {}
        self.current_item: str | None = None
        self.current_response: str | None = None
        self.hold_first, self.hold_repeat = _VOICE_HOLD_SECONDS, 20.0


_voice_calls: dict[int, _VoiceCall] = {}
_voice_cleanups: set[asyncio.Task] = set()


async def _final_answer(session, input_text: str) -> str:
    """Run one Copilot turn and return its final assistant message."""
    queue: asyncio.Queue = asyncio.Queue()
    cites = _TurnCitations()

    def on_event(event):
        cites.observe(event)
        if event.type == SessionEventType.SESSION_IDLE:
            queue.put_nowait(None)
        elif event.type == SessionEventType.SESSION_ERROR:
            queue.put_nowait(RuntimeError(getattr(event.data, "message", "error")))
        elif getattr(event.type, "value", "") == "assistant.message":
            queue.put_nowait(getattr(getattr(event, "data", None), "content", None) or "")

    unsubscribe = session.on(on_event)
    final = ""
    try:
        await session.send(input_text)
        while True:
            item = await queue.get()
            if item is None:
                return cites.check(final)
            if isinstance(item, Exception):
                raise item
            if item.strip():
                final = item
    finally:
        unsubscribe()


async def _abort_turn(session) -> None:
    """Abort an interrupted Copilot turn and wait for it to settle (best-effort)."""
    abort = getattr(session, "abort", None)
    if abort is None:
        return
    idle = asyncio.Event()

    def on_event(event):
        # github-copilot-sdk 1.0.x emits `abort`, then the aborted turn's `session.idle`.
        # Wait for that idle: if it arrived after we unsubscribed, it would end the NEXT turn.
        if event.type == SessionEventType.SESSION_IDLE:
            idle.set()

    unsubscribe = session.on(on_event)
    try:
        await abort()
        await asyncio.wait_for(idle.wait(), timeout=_VOICE_ABORT_WAIT_SECONDS)
    except Exception as exc:  # noqa: BLE001 - an interrupted turn must not fail the call
        logger.warning("Copilot turn abort did not settle: %s", type(exc).__name__)
    finally:
        unsubscribe()


async def _end_conversation(key: str) -> None:
    """Drop a finished call's Copilot session from the cache and delete its transcript."""
    async with _sessions_lock:
        lock = _session_locks.get(key)
    if lock is not None:
        await lock.acquire()
    try:
        async with _sessions_lock:
            entry = _sessions.pop(key, None)
            _session_locks.pop(key, None)
            _dormant.pop(key, None)
    finally:
        if lock is not None:
            lock.release()
    if entry is not None:
        await _close_session(entry[0], delete=True)
    else:
        await _delete_transcript(key)


async def _voice_turn(bridge_session, call: _VoiceCall, item_id: str, input_text: str) -> None:
    try:
        async with call.lock:
            response_id = new_response_id()
            call.current_item, call.current_response = item_id, response_id
            await bridge_session.send(ResponseCreated(response_id=response_id, in_reply_to=(item_id,)))
            try:
                async with _conversation(call.key) as copilot_session:
                    work = asyncio.ensure_future(_final_answer(copilot_session, _voice_prompt(input_text)))
                    try:
                        wait = call.hold_first
                        while True:
                            done, _ = await asyncio.wait({work}, timeout=wait)
                            if done:
                                break
                            await bridge_session.send(ResponseOutputTextDone(
                                response_id=response_id, item_id=new_item_id(), text=_voice_hold_text(input_text)))
                            wait = call.hold_repeat
                        answer = work.result()
                    except asyncio.CancelledError:
                        work.cancel()

                        async def settle() -> None:
                            await asyncio.gather(work, return_exceptions=True)
                            await _abort_turn(copilot_session)

                        # A second cancel (barge-in then response.cancelled) must not cut the
                        # abort short: the next turn would then see this turn's late idle.
                        cleanup = asyncio.ensure_future(settle())
                        while not cleanup.done():
                            try:
                                await asyncio.shield(cleanup)
                            except asyncio.CancelledError:
                                continue
                        raise
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - reported to Voice Live as a response error
                logger.warning("Voice turn failed: %s", type(exc).__name__)
                await bridge_session.send(AgentError(
                    code="generation_failed", message="The agent could not answer this turn.",
                    response_id=response_id))
                return
            if not answer.strip():
                await bridge_session.send(AgentError(
                    code="empty_answer", message="The agent returned no answer.", response_id=response_id))
                return
            await bridge_session.send(ResponseOutputTextDone(
                response_id=response_id, item_id=new_item_id(), text=_speakable(answer)))
            await bridge_session.send(ResponseDone(response_id=response_id))
    except asyncio.CancelledError:
        logger.info("Voice turn cancelled")
    except Exception as exc:  # noqa: BLE001 - transport closed while sending
        logger.warning("Voice turn could not be delivered: %s", type(exc).__name__)
    finally:
        if call.current_item == item_id:
            call.current_item = call.current_response = None
        call.tasks.pop(item_id, None)


def _cancel_response(call: _VoiceCall, response_id: str | None, item_ids=()) -> None:
    for item_id, task in list(call.tasks.items()):
        if task.cancelling():
            continue
        if item_id in (item_ids or ()) or (response_id and call.current_item == item_id
                                           and call.current_response == response_id):
            task.cancel()


def _finish_call(bridge_session) -> None:
    """Cancel a call's turns and delete its conversation once they settle."""
    call = _voice_calls.pop(id(bridge_session), None)
    if call is None:
        return
    tasks = list(call.tasks.values())
    for task in tasks:
        task.cancel()

    async def cleanup() -> None:
        await asyncio.gather(*tasks, return_exceptions=True)
        await _end_conversation(call.key)

    task = asyncio.get_running_loop().create_task(cleanup())
    _voice_cleanups.add(task)
    task.add_done_callback(_voice_cleanups.discard)


if VOICE_BRIDGE:

    @app.on_session_start
    async def _voice_session_start(bridge_session, event) -> None:
        if id(bridge_session) in _voice_calls:
            logger.warning("Ignoring duplicate session.start")
            return
        if event.protocol_version != "1.0":
            await bridge_session.send(SessionRejected(code="protocol_mismatch", retriable=False))
            return
        try:
            await _ensure_client()
        except Exception as exc:  # noqa: BLE001
            logger.error("Voice session start failed: %s", type(exc).__name__)
            await bridge_session.send(SessionRejected(code="startup_failed", retriable=True))
            return
        call = _VoiceCall(bridge_session)
        timeouts = getattr(event, "response_timeouts", None)
        if timeouts is not None:
            call.hold_first, call.hold_repeat = _voice_hold_schedule(
                first_output_ms=timeouts.first_output_ms, idle_ms=timeouts.idle_ms,
                hold_seconds=_VOICE_HOLD_SECONDS)
        _voice_calls[id(bridge_session)] = call
        await bridge_session.send(SessionReady())

    @app.on_user_message
    async def _voice_user_message(bridge_session, event) -> None:
        call = _voice_calls.get(id(bridge_session))
        if call is None:
            logger.warning("user.message before session.ready; ignored")
            return
        text = "".join(getattr(part, "text", "") or "" for part in event.content).strip()
        reason = None
        if not text:
            reason = "empty_input"
        elif len(text) > _VOICE_MAX_INPUT_CHARS:
            reason = "input_too_large"
        elif len(call.tasks) >= _VOICE_MAX_PENDING_TURNS:
            reason = "capacity_exceeded"
        if reason:
            await bridge_session.send(ResponseNone(in_reply_to=(event.item_id,), reason=reason))
            return
        call.tasks[event.item_id] = asyncio.get_running_loop().create_task(
            _voice_turn(bridge_session, call, event.item_id, text))

    @app.on_user_barge_in
    async def _voice_barge_in(bridge_session, event) -> None:
        call = _voice_calls.get(id(bridge_session))
        if call is not None:
            _cancel_response(call, event.response_id)

    @app.on_response_cancelled
    async def _voice_response_cancelled(bridge_session, event) -> None:
        call = _voice_calls.get(id(bridge_session))
        if call is not None:
            _cancel_response(call, event.response_id)

    @app.on_response_timeout
    async def _voice_response_timeout(bridge_session, event) -> None:
        call = _voice_calls.get(id(bridge_session))
        if call is not None:
            _cancel_response(call, event.response_id, event.item_ids or ())

    @app.on_session_end
    async def _voice_session_end(bridge_session, event) -> None:
        _finish_call(bridge_session)

    @app.on_connection_terminating
    def _voice_connection_terminating(bridge_session) -> None:
        _finish_call(bridge_session)


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    has_token = bool(os.environ.get("GITHUB_TOKEN"))
    has_byok = _init_byok()
    if not has_token and not has_byok:
        sys.exit(
            "Error: Set GITHUB_TOKEN (Copilot model) or "
            "FOUNDRY_PROJECT_ENDPOINT + AZURE_AI_MODEL_DEPLOYMENT_NAME "
            "(BYOK Foundry model)"
        )
    logger.info("GHCP SDK + %s starting (BYOK=%s, GITHUB_TOKEN=%s)",
                "Invocations + Responses" if AGENT_PROTOCOL == "responses" else "Invocations", has_byok, has_token)
    app.run()
