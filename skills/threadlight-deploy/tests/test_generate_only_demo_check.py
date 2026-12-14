"""v6 item 7: demo-day safe. generate-only ships ``scripts/demo_check.py``.

The script warms the MCP server and the agent, asks one known SPEC demo question,
checks the answer cites a business rule, checks the chat page returns 200 and
prints PASS/FAIL with the time. azd and HTTP are replaced by fakes here: offline
only, no Azure.
"""
from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

import pytest

from test_generate_only_workspace import _demo_section, _generate, _project

QUESTION = "Return ORD-1001, item damaged"
VALUES = ('AGENT_FQDN="agent.example"\nWORKSPACE_FQDN="chat.example.azurecontainerapps.io"\n'
          'MCP_SERVER_FQDN="mcp.example.azurecontainerapps.io"\n')
CITED = "Approved: AUTO_REFUND under BR-001 (within 30 days) and BR-002.\nTrace ID: 0123\n"


def _load(project: Path):
    spec = importlib.util.spec_from_file_location(f"demo_check_{id(project)}", project / "scripts" / "demo_check.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def chat_pilot(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("demo-check-chat")
    return _generate(_project(tmp, None, target="demo-sandbox"), tmp)


@pytest.fixture(scope="module")
def plain_pilot(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("demo-check-plain")
    return _generate(_project(tmp, None), tmp)


class Azd:
    """Fake azd: env values and invoke answers, recording every command."""

    def __init__(self, values=VALUES, answers=(CITED,), invoke_code=0):
        self.values, self.answers, self.invoke_code, self.calls = values, list(answers), invoke_code, []

    def __call__(self, cmd, timeout):
        self.calls.append(cmd)
        if cmd[:3] == ["azd", "env", "get-values"]:
            return (0, self.values, "") if self.values is not None else (1, "", "no environment")
        if cmd[:4] == ["azd", "ai", "agent", "invoke"]:
            answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
            return self.invoke_code, answer, ""
        if cmd[1:2] and cmd[1].endswith("orchestrator.py"):
            return 0, "STATUS: done", ""
        raise AssertionError(f"unexpected command {cmd}")

    def invokes(self):
        return [c for c in self.calls if c[:4] == ["azd", "ai", "agent", "invoke"]]


def _check(module, monkeypatch, capsys, azd, statuses, *argv):
    seen = []

    def fetch(url, timeout):
        seen.append(url)
        status = statuses.get(url)
        return status.pop(0) if isinstance(status, list) else status

    monkeypatch.setattr(module, "run", azd)
    monkeypatch.setattr(module, "fetch", fetch)
    monkeypatch.setattr(module.time, "sleep", lambda s: None)
    code = module.main(list(argv))
    return code, capsys.readouterr().out, seen


CHAT = "https://chat.example.azurecontainerapps.io/"
MCP = "https://mcp.example.azurecontainerapps.io/"


def test_generate_only_ships_the_demo_check(plain_pilot, chat_pilot):
    for project, chat in ((plain_pilot, False), (chat_pilot, True)):
        script = project / "scripts" / "demo_check.py"
        assert script.is_file() and os.access(script, os.X_OK)
        module = _load(project)
        assert module.CONFIG["question"] == QUESTION and module.CONFIG["chat"] is chat
        assert module.CONFIG["citations"][:2] == ["BR-001", "BR-002"]
        assert "scripts/demo_check.py" in (project / "DEPLOY.md").read_text(encoding="utf-8")
        text = script.read_text(encoding="utf-8")
        assert "import requests" not in text and "azure." not in text.replace("azurecontainerapps", "")


def test_how_to_demo_it_says_ten_minutes_before_and_a_backup_video(chat_pilot):
    demo = " ".join(_demo_section(chat_pilot).split())
    for marker in ("python scripts/demo_check.py", "10 minutes before", "backup video", "--first-answer demo-check"):
        assert marker in demo, marker


def test_private_demo_check_runs_inside_the_vnet(tmp_path):
    project = _generate(_project(tmp_path, None, target="demo-sandbox"), tmp_path, "--profile", "private")
    demo = " ".join(_demo_section(project).split())
    assert "vnet_run.py run 'python3 scripts/demo_check.py'" in demo and "backup video" in demo


def test_pass_warms_asks_checks_citation_and_chat(chat_pilot, monkeypatch, capsys):
    module = _load(chat_pilot)
    azd = Azd()
    code, out, seen = _check(module, monkeypatch, capsys, azd, {MCP: [None, None, 404], CHAT: 200})
    assert code == 0, out
    assert seen.count(MCP) == 3 and CHAT in seen
    invokes = azd.invokes()
    assert len(invokes) == 2 and all(QUESTION in c and "--new-session" in c for c in invokes)
    assert "cites BR-001" in out
    assert out.strip().splitlines()[-1].startswith("PASS demo-check in ")


def test_an_answer_without_a_citation_fails(chat_pilot, monkeypatch, capsys):
    module = _load(chat_pilot)
    azd = Azd(answers=("Sorry, the policy source is unavailable right now.",))
    code, out, _ = _check(module, monkeypatch, capsys, azd, {MCP: 404, CHAT: 200})
    assert code == 1 and "no citation" in out and out.strip().splitlines()[-1].startswith("FAIL demo-check in ")


@pytest.mark.parametrize("status", [503, None])
def test_a_chat_page_that_is_not_200_fails(chat_pilot, monkeypatch, capsys, status):
    module = _load(chat_pilot)
    code, out, _ = _check(module, monkeypatch, capsys, Azd(), {MCP: 404, CHAT: status})
    assert code == 1 and "chat" in out.strip().splitlines()[-1]


def test_a_pilot_without_a_chat_page_skips_that_check(plain_pilot, monkeypatch, capsys):
    module = _load(plain_pilot)
    code, out, seen = _check(module, monkeypatch, capsys, Azd(), {MCP: 404})
    assert code == 0 and CHAT not in seen and "no chat page" in out


@pytest.mark.parametrize("values", [None, ""])
def test_missing_azd_env_fails_with_its_fix(chat_pilot, monkeypatch, capsys, values):
    module = _load(chat_pilot)
    azd = Azd(values=values)
    code, out, _ = _check(module, monkeypatch, capsys, azd, {})
    assert code == 1 and "azd env select" in out and not azd.invokes()


def test_first_answer_is_recorded_only_on_pass(chat_pilot, monkeypatch, capsys, tmp_path):
    module = _load(chat_pilot)
    orchestrator = tmp_path / "orchestrator.py"
    azd = Azd()
    assert _check(module, monkeypatch, capsys, azd, {MCP: 404, CHAT: 200},
                  "--orchestrator", str(orchestrator))[0] == 0
    recorded = [c for c in azd.calls if c[1:2] == [str(orchestrator)]]
    assert recorded and recorded[0][0] == sys.executable
    assert recorded[0][2:] == ["--workspace", str(chat_pilot), "--run", "--first-answer", "demo-check"]

    azd = Azd(answers=("no sources",))
    assert _check(module, monkeypatch, capsys, azd, {MCP: 404, CHAT: 200},
                  "--orchestrator", str(orchestrator))[0] == 1
    assert not [c for c in azd.calls if c[1:2] == [str(orchestrator)]]


def test_options_keep_the_expert_in_control(chat_pilot, monkeypatch, capsys):
    module = _load(chat_pilot)
    azd = Azd(answers=("Denied under CLAUSE-7.",))
    code, out, seen = _check(module, monkeypatch, capsys, azd, {CHAT: 200},
                             "--no-warm", "--question", "Return ORD-9", "--cite", r"CLAUSE-\d+")
    assert code == 0, out
    assert MCP not in seen and len(azd.invokes()) == 1 and "Return ORD-9" in azd.invokes()[0]
