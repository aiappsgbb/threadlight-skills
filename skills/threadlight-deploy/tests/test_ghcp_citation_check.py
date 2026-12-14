"""v6 item 10: citations are checked against the turn's retrieved set before the answer leaves.

Field test, question Q07: the Full arm cited ``POL-HR-005 v1.4 §2``, a clause its
knowledge tool never returned in that turn. ``THREADLIGHT_CITATION_CHECK``
(``drop`` | ``mark`` | ``off``; generate-only sets ``drop`` for grounded
pilots) compares every bracketed document citation of the final answer with
the tool results of the same turn, removes (or marks) the ones not found there,
and records the counts on the turn span. Offline: real ``container.py``, fake
Copilot client, scripted SDK events.
"""
from __future__ import annotations

import asyncio
import json
import types
from pathlib import Path

import pytest

pytest.importorskip("starlette")

import test_ghcp_session_isolation as base  # noqa: E402
from test_ghcp_session_isolation import runtime  # noqa: E402,F401  (fixture)

Q07 = json.loads((Path(__file__).parent / "fixtures" / "citation-q07.json").read_text(encoding="utf-8"))
UNRETRIEVED = "[POL-HR-005 v1.4 §2]"


def _ev(kind, **data):
    event = types.SimpleNamespace(type=base._Type(kind), data=types.SimpleNamespace(**data))
    event.to_dict = lambda: {"type": kind, "data": {"content": data.get("content")}}
    return event


def _turn(answer=Q07["answer"], result=Q07["tool_result"], tool=True):
    events = []
    if tool:
        events += [
            _ev("tool.execution_start", tool_call_id="c1", tool_name=Q07["tool_name"], mcp_server_name="mcp"),
            _ev("tool.execution_complete", tool_call_id="c1", success=True,
                result=types.SimpleNamespace(content=json.dumps(result), detailed_content=None,
                                             structured_content=None)),
        ]
    return events + [_ev("assistant.message", content=answer)]


def _ask(module, script, *, stream=False):
    async def send(self, text):
        self.history.append(text)
        await asyncio.sleep(0)
        for event in script + [base._Event(base.IDLE)]:
            for handler in list(self.handlers):
                handler(event)

    original, base.FakeSession.send = base.FakeSession.send, send
    try:
        out = base._invoke(module, Q07["question"], stream=stream)
    finally:
        base.FakeSession.send = original
    return out if stream else out.strip()


def _with(runtime, monkeypatch, mode):
    monkeypatch.setattr(runtime, "CITATION_CHECK", mode)
    return runtime


def test_q07_unretrieved_clause_is_dropped(runtime, monkeypatch):
    answer = _ask(_with(runtime, monkeypatch, "drop"), _turn())
    assert UNRETRIEVED not in answer
    assert "[POL-HR-005 v1.4 §4]" in answer and "[POL-HR-005 v1.4 §1]" in answer
    assert "1 citation" in answer and "not in the sources retrieved" in answer


def test_q07_unretrieved_clause_is_marked(runtime, monkeypatch):
    answer = _ask(_with(runtime, monkeypatch, "mark"), _turn())
    assert "[POL-HR-005 v1.4 §2 (unverified)]" in answer
    assert "[POL-HR-005 v1.4 §4]" in answer and "(unverified)]" not in answer.replace("§2 (unverified)]", "")


def test_check_off_leaves_the_answer_untouched(runtime, monkeypatch):
    assert _ask(_with(runtime, monkeypatch, "off"), _turn()) == Q07["answer"]


def test_citations_without_any_retrieval_are_all_unverified(runtime, monkeypatch):
    answer = _ask(_with(runtime, monkeypatch, "drop"), _turn(tool=False))
    assert "POL-HR-005" not in answer.split("Sources:")[-1].split("\n")[0]
    assert "3 citations" in answer


def test_business_rule_ids_are_not_document_citations(runtime, monkeypatch):
    text = "Approved under [BR-001] and [BR-002]."
    assert _ask(_with(runtime, monkeypatch, "drop"), _turn(answer=text)) == text


def test_streamed_final_message_is_filtered_too(runtime, monkeypatch):
    sse = _ask(_with(runtime, monkeypatch, "drop"), _turn(), stream=True)
    final = base._answers(sse)[-1]
    assert UNRETRIEVED not in final and "[POL-HR-005 v1.4 §4]" in final


def test_unverified_citations_are_recorded_on_the_turn_span(runtime, monkeypatch):
    sdk_trace = pytest.importorskip("opentelemetry.sdk.trace")
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    exporter = InMemorySpanExporter()
    provider = sdk_trace.TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(runtime, "_TRACER", provider.get_tracer("test"))
    _ask(_with(runtime, monkeypatch, "drop"), _turn())
    turn = next(s for s in exporter.get_finished_spans() if s.name == "threadlight.copilot.turn")
    assert turn.attributes["threadlight.citations.checked"] == 3
    assert turn.attributes["threadlight.citations.unverified"] == 1
    assert turn.attributes["threadlight.citations.action"] == "drop"
    # Metadata only: no citation text or answer on the span.
    assert all("POL-HR" not in str(v) for v in turn.attributes.values())


def test_default_follows_the_environment(monkeypatch):
    import importlib.util
    import sys

    monkeypatch.setitem(sys.modules, "azure.ai.agentserver.invocations", types.SimpleNamespace(
        InvocationAgentServerHost=lambda: types.SimpleNamespace(invoke_handler=lambda fn: fn)))
    monkeypatch.setitem(sys.modules, "copilot", types.SimpleNamespace(
        CopilotClient=base.FakeClient, PermissionHandler=None, ProviderConfig=None))
    monkeypatch.setitem(sys.modules, "copilot.session_events", types.SimpleNamespace(
        SessionEventType=types.SimpleNamespace(SESSION_IDLE=base.IDLE, SESSION_ERROR=base.ERROR)))
    monkeypatch.delenv("THREADLIGHT_AGENT_PROTOCOL", raising=False)

    def load(value):
        if value is None:
            monkeypatch.delenv("THREADLIGHT_CITATION_CHECK", raising=False)
        else:
            monkeypatch.setenv("THREADLIGHT_CITATION_CHECK", value)
        spec = importlib.util.spec_from_file_location("ghcp_citation_default", base.CONTAINER)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.CITATION_CHECK

    assert load(None) == "off"
    assert load("drop") == "drop" and load("MARK") == "mark"
    with pytest.raises(RuntimeError, match="THREADLIGHT_CITATION_CHECK"):
        load("strip-everything")
