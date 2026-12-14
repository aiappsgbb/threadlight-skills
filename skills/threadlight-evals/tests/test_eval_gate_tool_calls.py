"""v6 item 11: the eval gate judge must really receive the tool calls.

Agentic Loop SDD run (2026-12-11, fixture ``references/fixtures/al-sdd-task-adherence``):
``builtin.task_adherence`` v16-19 declares only ``query``, ``response``,
``messages`` and ``tool_definitions``. Every judge input carried
``"tool_calls": ""`` although each retrieval row's ``sample.tool_calls`` held the
call, and the judge failed retrieval rows with "TOOL_CALLS is empty". No mapping
fixed it. Learn (agent evaluators, "Required inputs"): Task Adherence takes
(``query``, ``response``) or ``messages``, optional ``tool_definitions``; Tool
Call Accuracy takes (``query``, ``tool_definitions``) with optional ``response``
and ``tool_calls``. Offline: rendered YAML and a recorded export only.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
import eval_yaml  # noqa: E402

EXPORT = SKILL / "references" / "fixtures" / "al-sdd-task-adherence" / "evalrun-export.json"


def _gate(text: str) -> dict:
    yaml = pytest.importorskip("yaml")
    return next(e for e in yaml.safe_load(text)["evals"] if e["name"].endswith("-gate"))


def _by_evaluator(gate: dict) -> dict:
    return {ref["evaluator"]: ref for ref in gate["evaluators"]}


def test_task_adherence_never_maps_tool_calls():
    for tools in (False, True):
        refs = _by_evaluator(_gate(eval_yaml.render("a", "rub", "./r.json", "judge", "./o.jsonl", "./h.jsonl",
                                                    tool_definitions=tools, gate_builtins=["builtin.task_adherence"])))
        mapping = refs["builtin.task_adherence"]["dataMapping"]
        assert "tool_calls" not in mapping
        assert mapping["query"] == "{{item.query}}" and mapping["response"] == "{{sample.output_items}}"
        assert ("tool_definitions" in mapping) is tools
        if tools:
            assert mapping["tool_definitions"] == "{{item.tool_definitions}}"


def test_tool_using_gate_has_an_evaluator_that_receives_tool_calls():
    gate = _gate(eval_yaml.render("a", "rub", "./r.json", "judge", "./o.jsonl", "./h.jsonl", tool_definitions=True))
    refs = _by_evaluator(gate)
    accuracy = refs["builtin.tool_call_accuracy"]["dataMapping"]
    assert accuracy == {"query": "{{item.query}}", "response": "{{sample.output_items}}",
                        "tool_calls": "{{sample.tool_calls}}", "tool_definitions": "{{item.tool_definitions}}"}
    rubric = refs["rub"]["dataMapping"]
    assert rubric["response"] == "{{sample.output_items}}" and rubric["tool_definitions"] == "{{item.tool_definitions}}"
    # task_adherence cannot receive tool calls (fixture): not a default gate evaluator on a tool-using agent.
    assert "builtin.task_adherence" not in refs


def test_no_tool_gate_keeps_task_adherence_with_documented_inputs_only():
    refs = _by_evaluator(_gate(eval_yaml.render("a", "rub", "./r.json", "judge", "./o.jsonl", "./h.jsonl")))
    assert set(refs) == {"rub", "builtin.task_adherence"}
    assert refs["builtin.task_adherence"]["dataMapping"] == {"query": "{{item.query}}",
                                                             "response": "{{sample.output_items}}"}


def test_al_sdd_export_is_invalid_not_failed():
    verdict = eval_yaml.validity(json.loads(EXPORT.read_text(encoding="utf-8")))
    assert verdict["verdict"] == "INVALID"
    flagged = {(r["row"], r["evaluator"]) for r in verdict["invalid"]}
    # Retrieval rows reached task_adherence with empty TOOL_CALLS, passing or not.
    assert flagged == {("S01", "task_adherence"), ("S02", "task_adherence"), ("S04", "task_adherence")}
    # S10 has no tool call; intent_resolution has no TOOL_CALLS input at all.
    assert verdict["rows_with_tool_calls"] == 3


def test_a_run_whose_judge_saw_the_tool_calls_is_valid():
    export = json.loads(EXPORT.read_text(encoding="utf-8"))
    for item in export["items"]:
        for result in item["results"]:
            if result["name"] == "task_adherence":
                result["name"] = "tool_call_accuracy"
                calls = json.dumps(item["datasource_item"]["sample.tool_calls"])
                result["properties"]["sample_input"] = json.dumps(
                    [{"role": "user", "content": json.dumps({"query": "q", "tool_calls": calls})}])
                result["reason"] = "The retrieval call matches the question."
    assert eval_yaml.validity(export)["verdict"] == "VALID"


def test_judge_reason_alone_marks_the_row_invalid():
    export = {"items": [{"datasource_item": {"id": "X1", "sample.tool_calls": [{"role": "assistant"}]},
                         "results": [{"name": "rub-trajectory", "passed": False,
                                      "reason": "TOOL_CALLS is empty, so retrieval is not corroborated.",
                                      "properties": {}}]}]}
    verdict = eval_yaml.validity(export)
    assert verdict["verdict"] == "INVALID" and verdict["invalid"][0]["why"] == "judge reason: empty TOOL_CALLS"


def test_validity_cli_exits_3_on_invalid(tmp_path):
    out = subprocess.run([sys.executable, str(SKILL / "scripts" / "eval_yaml.py"), "validity", str(EXPORT)],
                         capture_output=True, text=True)
    assert out.returncode == 3, out.stderr
    assert json.loads(out.stdout)["verdict"] == "INVALID"


def test_split_adds_tool_definitions_and_scaffold_maps_them(tmp_path):
    golden = tmp_path / "golden.jsonl"
    golden.write_text("".join(json.dumps({"name": f"r{i}", "query": "q", "ground_truth": "g"}) + "\n"
                              for i in range(4)), encoding="utf-8")
    tools = tmp_path / "tools.json"
    tools.write_text(json.dumps([{"name": "lookup", "description": "d", "parameters": {"type": "object"}}]))
    evals = tmp_path / "evals"
    (evals / "evaluators").mkdir(parents=True)
    (evals / "evaluators" / "rub.json").write_text('{"pass_threshold": 0.7}')
    script = str(SKILL / "scripts" / "eval_yaml.py")
    subprocess.run([sys.executable, script, "split", str(golden), "--agent", "a", "--out-dir",
                    str(evals / "datasets"), "--tool-definitions", str(tools)], check=True, capture_output=True)
    rows = [json.loads(line) for line in (evals / "datasets" / "a-heldout.jsonl").read_text().splitlines()]
    assert rows and all(r["tool_definitions"][0]["name"] == "lookup" for r in rows)
    subprocess.run([sys.executable, script, "scaffold", "--agent", "a", "--rubric", "rub", "--rubric-file",
                    str(evals / "evaluators" / "rub.json"), "--judge-model", "j", "--evals-dir", str(evals)],
                   check=True, capture_output=True)
    refs = _by_evaluator(_gate((evals / "azure.eval.yaml").read_text()))
    assert "builtin.tool_call_accuracy" in refs
    # Expert path: the gate builtins stay selectable.
    subprocess.run([sys.executable, script, "scaffold", "--agent", "a", "--rubric", "rub", "--rubric-file",
                    str(evals / "evaluators" / "rub.json"), "--judge-model", "j", "--evals-dir", str(evals),
                    "--gate-builtin", "builtin.intent_resolution"], check=True, capture_output=True)
    refs = _by_evaluator(_gate((evals / "azure.eval.yaml").read_text()))
    assert set(refs) == {"rub", "builtin.intent_resolution"}
    assert os.path.isfile(evals / "azure.eval.yaml")


def _pilot(tmp_path, runs, *, tools=True, builtin=None):
    sys.path.insert(0, str(Path(__file__).parent))
    import test_evals_check as tec
    tec._gate_pilot(str(tmp_path), runs=runs, tools=tools, builtin=builtin)
    import evals_check
    return evals_check.evaluate(str(tmp_path), freshness_days=3650), evals_check


def test_an_invalid_gate_run_blocks_the_gate_instead_of_counting_as_a_failure(tmp_path):
    runs_dir = tmp_path / "evals" / "runs"
    runs_dir.mkdir(parents=True)
    (runs_dir / "al-sdd.json").write_text(EXPORT.read_text(encoding="utf-8"), encoding="utf-8")
    runs = {"eval": "a-gate", "floor": 0.7, "tolerance": 0.15, "baseline": {"run_id": "base", "pass_rate": 0.8},
            "runs": [{"run_id": "r1", "pass_rate": 0.67, "export": "evals/runs/al-sdd.json"},
                     {"run_id": "r2", "pass_rate": 0.85}, {"run_id": "r3", "pass_rate": 0.8}]}
    caps, ec = _pilot(tmp_path, runs)
    cap = caps["gate_runs_recorded"]
    assert cap["status"] == "must-fix" and "INVALID" in cap["hint"] and "r1" in cap["hint"]
    manifest = ec.manifest(str(tmp_path), caps, 3650)
    gate = manifest["metrics"]["gate"]
    assert gate["decision"] == "invalid" and gate["invalid_runs"] == ["r1"]
    assert [r["run_id"] for r in gate["runs"]] == ["r2", "r3"]


def test_task_adherence_on_a_tool_using_gate_is_flagged(tmp_path):
    caps, _ = _pilot(tmp_path / "default", None)
    assert caps["gate_evaluator_suitable"]["status"] == "pass"
    caps, _ = _pilot(tmp_path / "ta", None, builtin="builtin.task_adherence")
    assert caps["gate_evaluator_suitable"]["status"] == "should-fix"
    assert "TOOL_CALLS" in caps["gate_evaluator_suitable"]["hint"]
