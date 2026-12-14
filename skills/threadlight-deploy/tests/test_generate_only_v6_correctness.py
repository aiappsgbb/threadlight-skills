"""v6 Part 2 in generate-only: Responses opt-in (8), citation check default (10),
teardown script (12) and the held-out eval split (13).

Every new behaviour is a default with an explicit override: Invocations stays
the default protocol, the citation check follows the grounding and
``--citation-check`` overrides it, the teardown is generated dry-run, and the
eval gate file is plain YAML. Offline: file contracts only, no Azure.
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

from test_generate_only import FIXTURE, GENERATOR, _run

GHCP = GENERATOR.parents[1] / "references" / "hosted-agent" / "ghcp" / "references"


def _project(tmp_path: Path, *, knowledge: bool = False, rows: int = 0, foundation: str | None = None) -> Path:
    project = tmp_path / "order-returns"
    shutil.copytree(FIXTURE, project)
    if knowledge:
        (project / "specs" / "knowledge").mkdir()
        (project / "specs" / "knowledge" / "returns-policy.md").write_text(
            "# Returns Policy (POL-RET-001, v2.0)\n\n1. Returns are accepted within 30 days.\n", encoding="utf-8")
    if rows:
        (project / "tests").mkdir()
        cats = ("happy-path", "edge-case", "approval")
        (project / "tests" / "eval_dataset.jsonl").write_text("".join(
            json.dumps({"id": f"S-{i:03d}", "query": f"Return ORD-{1000 + i}", "expected": "AUTO_REFUND",
                        "business_rules": ["BR-001"], "category": cats[i % 3]}) + "\n"
            for i in range(1, rows + 1)), encoding="utf-8")
    if foundation is not None:
        (project / "specs" / "foundation.md").write_text(foundation, encoding="utf-8")
    return project


def _generate(project: Path, tmp_path: Path, *extra: str):
    return _run([str(GENERATOR), "--project", str(project), *extra], tmp_path)


def _ok(project: Path, tmp_path: Path, *extra: str) -> Path:
    result = _generate(project, tmp_path, *extra)
    assert result.returncode == 0, result.stdout + result.stderr
    return project


def _agent(project: Path) -> dict:
    yaml = pytest.importorskip("yaml")
    services = yaml.safe_load((project / "azure.yaml").read_text(encoding="utf-8"))["services"]
    return next(s for s in services.values() if s.get("host") == "azure.ai.agent")


def _env(service: dict) -> dict:
    return {e["name"]: e["value"] for e in service.get("environmentVariables") or []}


# --- item 8: Responses as an opt-in protocol ---------------------------------------------

def test_default_protocol_stays_invocations_only(tmp_path):
    project = _ok(_project(tmp_path), tmp_path)
    agent = _agent(project)
    assert [p["protocol"] for p in agent["protocols"]] == ["invocations"]
    assert "THREADLIGHT_AGENT_PROTOCOL" not in _env(agent)
    assert "agentserver-responses" not in (project / "src/agent/pyproject.toml").read_text()
    assert "agentserver-responses" not in (project / "src/agent/requirements.lock").read_text()
    assert (project / "src/agent/requirements.lock").read_text() == (GHCP / "requirements.lock").read_text()


def test_protocol_responses_declares_both_protocols_and_pins_the_package(tmp_path):
    project = _ok(_project(tmp_path), tmp_path, "--protocol", "responses")
    agent = _agent(project)
    assert {(p["protocol"], p["version"]) for p in agent["protocols"]} == {("invocations", "2.0.0"),
                                                                           ("responses", "2.0.0")}
    assert _env(agent)["THREADLIGHT_AGENT_PROTOCOL"] == "responses"
    pyproject = (project / "src/agent/pyproject.toml").read_text()
    assert '"azure-ai-agentserver-responses==2.4.0"' in pyproject
    lock = (project / "src/agent/requirements.lock").read_text()
    entry = re.search(r"^azure-ai-agentserver-responses==2\.4\.0 \\\n((?:    --hash=sha256:[0-9a-f]{64}.*\n)+)",
                      lock, re.M)
    assert entry and entry.group(1).count("--hash=sha256:") == 2
    deploy = (project / "DEPLOY.md").read_text()
    assert "/protocols/openai/responses" in deploy
    gaps = json.loads((project / "tests/postdeploy-manifest.json").read_text())["gaps"]
    assert any("Responses" in g and "not verified" in g for g in gaps)


def test_protocol_comes_from_foundation_when_the_design_locked_it(tmp_path):
    project = _ok(_project(tmp_path, foundation="framework: microsoft-copilot-sdk\nruntime_shape: agent\n"
                                                "protocol: responses\n"), tmp_path)
    assert _env(_agent(project))["THREADLIGHT_AGENT_PROTOCOL"] == "responses"
    # The CLI wins over the design default (expert path).
    project = _ok(project, tmp_path, "--force", "--protocol", "invocations")
    assert "THREADLIGHT_AGENT_PROTOCOL" not in _env(_agent(project))


def test_protocol_refuses_unknown_values_and_the_v1_sdk_line(tmp_path):
    bad = _generate(_project(tmp_path), tmp_path, "--protocol", "activity")
    assert bad.returncode == 2 and "--protocol" in bad.stderr
    v1 = _generate(_project(tmp_path / "v1"), tmp_path, "--protocol", "responses", "--sdk-line", "v1")
    assert v1.returncode == 2 and "sdk-line" in v1.stderr


# --- item 10: citation check on by default for grounded pilots ---------------------------

def test_grounded_pilot_gets_the_citation_check_by_default(tmp_path):
    project = _ok(_project(tmp_path, knowledge=True), tmp_path)
    assert _env(_agent(project))["THREADLIGHT_CITATION_CHECK"] == "drop"


def test_citation_check_override_and_ungrounded_default(tmp_path):
    project = _ok(_project(tmp_path, knowledge=True), tmp_path, "--citation-check", "off")
    assert _env(_agent(project))["THREADLIGHT_CITATION_CHECK"] == "off"
    project = _ok(_project(tmp_path / "plain"), tmp_path)
    assert "THREADLIGHT_CITATION_CHECK" not in _env(_agent(project))
    project = _ok(_project(tmp_path / "forced"), tmp_path, "--citation-check", "mark")
    assert _env(_agent(project))["THREADLIGHT_CITATION_CHECK"] == "mark"


# --- item 12: teardown script ------------------------------------------------------------

def test_teardown_script_is_generated_and_documented(tmp_path):
    project = _ok(_project(tmp_path), tmp_path)
    script = (project / "scripts" / "teardown.py").read_text()
    assert "--yes" in script and "order-returns" in script
    deploy = (project / "DEPLOY.md").read_text()
    assert "python scripts/teardown.py" in deploy and "--yes" in deploy


# --- item 13: held-out eval split by default ---------------------------------------------

def test_enough_rows_generate_the_held_out_gate(tmp_path):
    yaml = pytest.importorskip("yaml")
    project = _ok(_project(tmp_path, rows=60), tmp_path)
    data = yaml.safe_load((project / "evals" / "azure.eval.yaml").read_text())
    gate = next(e for e in data["evals"] if e["name"] == "order-returns-agent-gate")
    assert gate["dataset"] == "order-returns-agent-heldout"
    heldout = (project / "evals" / "datasets" / "order-returns-agent-heldout.jsonl").read_text().splitlines()
    optimize = (project / "evals" / "datasets" / "order-returns-agent-optimize.jsonl").read_text().splitlines()
    assert len(heldout) == 18 and len(optimize) == 42
    row = json.loads(heldout[0])
    assert {"name", "query", "ground_truth", "category", "tool_definitions"} <= set(row)
    assert {t["name"] for t in row["tool_definitions"]} >= {"get_order", "get_customer"}
    assert not ({json.loads(r)["name"] for r in heldout} & {json.loads(r)["name"] for r in optimize})
    # Tool-using agent: the gate has an evaluator that receives tool calls (item 11).
    names = [r["evaluator"] for r in gate["evaluators"]]
    assert "builtin.tool_call_accuracy" in names
    report = (project / "specs" / "deferred-steps.md").read_text()
    assert "held-out" in report and "60" in report


def test_too_few_rows_say_so_and_write_no_gate(tmp_path):
    project = _ok(_project(tmp_path), tmp_path)
    assert not (project / "evals" / "azure.eval.yaml").exists()
    report = (project / "specs" / "deferred-steps.md").read_text()
    assert "3 golden rows" in report and "50" in report and "EVAL-107" in report
