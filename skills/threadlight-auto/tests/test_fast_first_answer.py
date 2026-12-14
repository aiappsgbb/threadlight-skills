"""v6 item 5: the path to the first answer is measured, and reuse needs no new quota.

`orchestrator.py --run` writes `.threadlight/auto-timing.json`: per-stage
handoff start and end, when the demo link first exists, and the time to the
first answer (`--first-answer invoke|demo-check`, or the invoke evidence). The
done status prints it. The demo link is reported before the advisory stages.
Offline only: no az/azd call, no Azure.
"""
from __future__ import annotations

import json
import os
import time

import pytest

from test_run_and_preflight import Runner, deployed, next_json, pf, preflight, result, run, skip_all_but
from test_threadlight_auto_orchestrator import orch
from skills._shared.tests.foundry_package_fixtures import seed_foundry_package

ADVISORY = ("cost_projection", "agentops", "evals", "redteam")


def timing(root):
    return json.loads((root / ".threadlight/auto-timing.json").read_text())


def test_demo_link_comes_before_every_advisory_stage(tmp_path, monkeypatch, capsys):
    for stages in (orch.STAGES, orch.GOVERNANCE_STAGES):
        assert all(stages.index("deploy") < stages.index(s) for s in ADVISORY)
    deployed(tmp_path)
    skip_all_but(monkeypatch, "cost_projection")
    monkeypatch.setitem(orch.STAGE_PROBES, "cost_projection",
                        lambda w, s: orch.StageDecision("cost_projection", "run", "manifest missing"))
    code, line, _ = run(tmp_path, capsys)
    assert code == orch.EXIT_WAITING and line.startswith("STATUS: waiting on cost_projection")
    assert "demo: https://chat.example.azurecontainerapps.io/" in line
    assert timing(tmp_path)["demo_link_at"]


def test_run_records_each_stage_handoff_start_and_end(tmp_path, monkeypatch, capsys):
    deployed(tmp_path)
    skip_all_but(monkeypatch, "safe_check")
    status = {"safe_check": "run"}
    monkeypatch.setitem(orch.STAGE_PROBES, "safe_check",
                        lambda w, s: orch.StageDecision("safe_check", status["safe_check"], "fixture"))
    run(tmp_path, capsys)
    first = timing(tmp_path)
    assert first["schema"] == "threadlight-auto-timing/v1" and first["started_at"]
    assert first["stages"]["safe_check"]["started_at"] and first["stages"]["safe_check"]["ended_at"] is None
    status["safe_check"] = "skip"
    seed_foundry_package(tmp_path)
    code, line, _ = run(tmp_path, capsys)
    assert code == 0
    stage = timing(tmp_path)["stages"]["safe_check"]
    assert stage["ended_at"] >= stage["started_at"]
    assert timing(tmp_path)["finished_at"]


def test_first_answer_is_recorded_once_and_printed_in_the_done_status(tmp_path, monkeypatch, capsys):
    deployed(tmp_path)
    skip_all_but(monkeypatch)
    seed_foundry_package(tmp_path)
    code, line, _ = run(tmp_path, capsys, "--first-answer", "demo-check")
    record = timing(tmp_path)
    assert code == 0 and record["first_answer"]["source"] == "demo-check"
    assert isinstance(record["time_to_first_answer_seconds"], (int, float))
    assert record["time_to_first_answer_seconds"] >= 0
    assert line.startswith("STATUS: done | ") and "first answer after " in line
    at = record["first_answer"]["at"]
    run(tmp_path, capsys, "--first-answer", "invoke")
    assert timing(tmp_path)["first_answer"] == {"at": at, "source": "demo-check"}
    assert next_json(tmp_path)["run"]["timing"]["time_to_first_answer_seconds"] is not None


def test_invoke_evidence_counts_as_the_first_answer(tmp_path, monkeypatch, capsys):
    deployed(tmp_path)
    skip_all_but(monkeypatch, "invoke")
    monkeypatch.setitem(orch.STAGE_PROBES, "invoke", orch._check_invoke)
    run(tmp_path, capsys)
    assert "first_answer" not in timing(tmp_path)
    doc = tmp_path / "docs/invoke-results.md"
    doc.parent.mkdir(parents=True, exist_ok=True)
    doc.write_text("# invoke\n")
    later = time.time() + 5
    os.utime(doc, (later, later))
    seed_foundry_package(tmp_path)
    run(tmp_path, capsys)
    assert timing(tmp_path)["first_answer"]["source"] == "invoke"


def test_first_answer_needs_run(tmp_path):
    with pytest.raises(SystemExit):
        orch.main(["--workspace", str(tmp_path), "--first-answer", "invoke"])


def test_existing_model_deployment_needs_no_new_quota(tmp_path):
    (tmp_path / "infra").mkdir()
    (tmp_path / "infra/main.parameters.json").write_text(json.dumps({"parameters": {
        "modelName": {"value": "${AZURE_AI_MODEL_NAME=gpt-6-luna}"},
        "existingModelDeployment": {"value": "${THREADLIGHT_EXISTING_MODEL_DEPLOYMENT=hr-luna}"}}}))
    report = preflight(tmp_path, runner=Runner(**{"az cognitiveservices usage list": (0, json.dumps([
        {"name": {"value": "OpenAI.GlobalStandard.gpt-6-luna"}, "currentValue": 1000, "limit": 1000}]), "")}))
    quota = result(report, "model_quota")
    assert [r["status"] for r in quota] == ["pass"] and "hr-luna" in quota[0]["detail"]
    assert report["status"] == "pass"
