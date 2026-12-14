"""v6 item 8: the GHCP template serves the Responses protocol as an opt-in.

Learn (https://learn.microsoft.com/azure/foundry/agents/concepts/hosted-agents):
other frameworks and agent SDKs wrap their agent with
``azure-ai-agentserver-responses`` or ``azure-ai-agentserver-invocations``, and
"a Hosted agent can support both protocols simultaneously". The invocations
package documents the composition (``class MyHost(InvocationAgentServerHost,
ResponsesAgentServerHost)``).

``THREADLIGHT_AGENT_PROTOCOL=responses`` adds ``/responses`` next to
``/invocations`` on the same Copilot conversation logic; Invocations stays the
default and unchanged. These tests load the real ``container.py`` on the real
AgentServer hosts with a fake Copilot client: no network, no model, no Azure.
They prove the container contract only, never a deployed Responses endpoint.
"""
from __future__ import annotations

import importlib.util
import os
import sys
import types

import pytest

pytest.importorskip("starlette.testclient")
pytest.importorskip("httpx")
if os.environ.get("THREADLIGHT_REQUIRE_AGENTSERVER") == "1":
    import azure.ai.agentserver.responses  # noqa: F401
else:
    pytest.importorskip("azure.ai.agentserver.responses")
from azure.ai.agentserver.invocations import InvocationAgentServerHost  # noqa: E402
from azure.ai.agentserver.responses import ResponsesAgentServerHost  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

import test_ghcp_session_isolation as base  # noqa: E402


def _load(monkeypatch, protocol: str | None, voice: bool = False):
    copilot = types.ModuleType("copilot")
    copilot.CopilotClient = base.FakeClient
    copilot.PermissionHandler = types.SimpleNamespace(approve_all=lambda *a, **k: None)
    copilot.ProviderConfig = lambda **kw: kw
    events = types.ModuleType("copilot.session_events")
    events.SessionEventType = types.SimpleNamespace(SESSION_IDLE=base.IDLE, SESSION_ERROR=base.ERROR)
    monkeypatch.setitem(sys.modules, "copilot", copilot)
    monkeypatch.setitem(sys.modules, "copilot.session_events", events)
    monkeypatch.setenv("GITHUB_TOKEN", "test-only-not-a-token")
    monkeypatch.delenv("FOUNDRY_PROJECT_ENDPOINT", raising=False)
    monkeypatch.delenv("THREADLIGHT_CITATION_CHECK", raising=False)
    if voice:
        monkeypatch.setenv("THREADLIGHT_VOICE_BRIDGE", "1")
    else:
        monkeypatch.delenv("THREADLIGHT_VOICE_BRIDGE", raising=False)
    if protocol is None:
        monkeypatch.delenv("THREADLIGHT_AGENT_PROTOCOL", raising=False)
    else:
        monkeypatch.setenv("THREADLIGHT_AGENT_PROTOCOL", protocol)
    spec = importlib.util.spec_from_file_location(f"ghcp_responses_{protocol}_{voice}", base.CONTAINER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _output_text(body: dict) -> str:
    return "".join(part.get("text", "") for item in body.get("output") or [] if item.get("type") == "message"
                   for part in item.get("content") or [] if part.get("type") == "output_text")


def test_invocations_stays_the_default_and_serves_no_responses_route(monkeypatch):
    module = _load(monkeypatch, None)
    assert module.AGENT_PROTOCOL == "invocations"
    assert isinstance(module.app, InvocationAgentServerHost)
    assert not isinstance(module.app, ResponsesAgentServerHost)
    with TestClient(module.app) as client:
        assert client.post("/invocations", json={"input": "hello", "stream": False}).status_code == 200
        assert client.post("/responses", json={"model": "m", "input": "hello"}).status_code == 404


def test_responses_opt_in_serves_both_protocols_on_one_conversation_logic(monkeypatch):
    module = _load(monkeypatch, "responses")
    assert isinstance(module.app, InvocationAgentServerHost) and isinstance(module.app, ResponsesAgentServerHost)
    with TestClient(module.app) as client:
        first = client.post("/responses", json={"model": "m", "input": "Triage RMA-1"})
        assert first.status_code == 200, first.text
        body = first.json()
        assert body["status"] == "completed"
        assert _output_text(body).endswith("turn 1|seen: Triage RMA-1")
        # A chained turn (previous_response_id) continues the same Copilot conversation.
        second = client.post("/responses", json={"model": "m", "input": "And the refund?",
                                                 "previous_response_id": body["id"]})
        assert second.status_code == 200, second.text
        assert _output_text(second.json()).endswith("turn 2|seen: Triage RMA-1 / And the refund?")
        # The Invocations route keeps working for the chat workspace, demo check and evals.
        inv = client.post("/invocations", json={"input": "Row 1", "stream": False})
        assert inv.status_code == 200 and inv.text.strip().endswith("turn 1|seen: Row 1")


def test_unknown_protocol_or_voice_with_responses_fails_closed(monkeypatch):
    with pytest.raises(RuntimeError, match="THREADLIGHT_AGENT_PROTOCOL"):
        _load(monkeypatch, "activity")
    with pytest.raises(RuntimeError, match="voice"):
        _load(monkeypatch, "responses", voice=True)
