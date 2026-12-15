"""Live run 15/12 (2.90.0) regressions, offline: one test per field finding.

Every external call (`az`, `azd`, HTTP) is simulated; no Azure resource and no
network access.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys

from test_threadlight_auto_orchestrator import orch, REPO

EVALS_CHECK = REPO / "skills" / "threadlight-evals" / "scripts" / "evals_check.py"
EVALS_FIXTURE = REPO / "skills" / "threadlight-evals" / "references" / "fixtures" / "sample-scheduled"


# Item 1: the planner must accept every capability evals_check emits (EVAL-106..109).
def test_planner_accepts_the_evals_manifest_evals_check_emits(tmp_path):
    root = tmp_path / "pilot"
    shutil.copytree(EVALS_FIXTURE, root)
    run = subprocess.run(
        [sys.executable, str(EVALS_CHECK), "--target", str(root), "--emit", "--freshness-days", "36500"],
        capture_output=True, text=True,
    )
    assert run.returncode == 0, run.stdout + run.stderr
    manifest = json.loads((root / "specs" / "evals-manifest.json").read_text())
    assert {"rubric_trajectory_mapped", "gate_split_ok", "gate_evaluator_suitable",
            "gate_runs_recorded"} <= set(manifest["capabilities"])
    decision = orch._check_leg_manifest(root, "evals")
    assert "unsupported capabilities" not in decision.reason, decision.reason
    assert decision.decision == "skip", decision.reason


def test_planner_still_rejects_unknown_and_malformed_evals_capabilities(tmp_path):
    root = tmp_path / "pilot"
    shutil.copytree(EVALS_FIXTURE, root)
    subprocess.run([sys.executable, str(EVALS_CHECK), "--target", str(root), "--emit",
                    "--freshness-days", "36500"], check=True, capture_output=True)
    path = root / "specs" / "evals-manifest.json"
    manifest = json.loads(path.read_text())
    manifest["capabilities"]["made_up"] = {"status": "pass", "check_id": "X"}
    path.write_text(json.dumps(manifest))
    reason = orch._check_leg_manifest(root, "evals").reason
    assert "unsupported capabilities" in reason and "made_up" in reason
    del manifest["capabilities"]["made_up"]
    manifest["capabilities"]["gate_split_ok"] = {"status": "great"}
    path.write_text(json.dumps(manifest))
    assert "gate_split_ok" in orch._check_leg_manifest(root, "evals").reason


# Item 4: reuse declared in SPEC § 11f (preflight runs before generate-only) checks the deployment, not quota.
from test_run_and_preflight import Runner, preflight, result, no_real_tools  # noqa: E402,F401

PROJECT_ID = ("/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/rg-foundry/providers/"
              "Microsoft.CognitiveServices/accounts/aif-hr/projects/hr")
REUSE_SPEC = ("# SPEC\n\n## 11f. Deployment Posture\n\n```yaml\ndeployment_posture:\n  deployment_target: demo-sandbox\n"
              f"  existing_foundry_project: {PROJECT_ID}\n  existing_model_deployment: gpt-6-luna\n```\n")
FULL_QUOTA = {"az cognitiveservices usage list": (0, json.dumps([
    {"name": {"value": "OpenAI.GlobalStandard.gpt-6-luna"}, "currentValue": 1000, "limit": 1000}]), "")}


def _reuse_workspace(tmp_path):
    (tmp_path / "specs").mkdir()
    (tmp_path / "specs" / "SPEC.md").write_text(REUSE_SPEC)
    return tmp_path


def test_preflight_checks_the_reused_deployment_instead_of_global_standard_quota(tmp_path):
    deployment = {"name": "gpt-6-luna", "sku": {"name": "DataZoneStandard", "capacity": 30},
                  "properties": {"provisioningState": "Succeeded", "model": {"name": "gpt-6-luna"}}}
    runner = Runner(**FULL_QUOTA, **{"az cognitiveservices account deployment show": (0, json.dumps(deployment), "")})
    report = preflight(_reuse_workspace(tmp_path), runner=runner)
    quota = result(report, "model_quota")
    assert [r["status"] for r in quota] == ["pass"], quota
    assert "DataZoneStandard" in quota[0]["detail"] and "gpt-6-luna" in quota[0]["detail"]
    assert not runner.ran("az", "cognitiveservices", "usage", "list")
    show = next(c for c in runner.calls if c[:5] == ["az", "cognitiveservices", "account", "deployment", "show"])
    assert {"aif-hr", "rg-foundry", "gpt-6-luna", "00000000-0000-0000-0000-000000000001"} <= set(show)


def test_preflight_blocks_when_the_reused_deployment_does_not_exist(tmp_path):
    runner = Runner(**FULL_QUOTA, **{"az cognitiveservices account deployment show": (
        3, "", "(DeploymentNotFound) The deployment gpt-6-luna does not exist")})
    quota = result(preflight(_reuse_workspace(tmp_path), runner=runner), "model_quota")
    assert quota[0]["status"] == "gap" and "gpt-6-luna" in quota[0]["detail"]
    assert "existing_model_deployment" in quota[0]["fix"]


# Item 6: the deploy time is recorded where the planner reads it, so cost_projection is not re-handed forever.
from test_run_and_preflight import deployed, run as run_cli  # noqa: E402

FULL_PROFILE = "\n".join(["load_profile:", "  workload_class: steady", "  peak_concurrent_sessions: 10",
                          "  avg_requests_per_session: 4", "  avg_tokens_per_request: 800",
                          "  peak_requests_per_second: 3", "  business_hours_only: true",
                          "  cosmos_gb_year_one: 1", "  storage_gb_year_one: 1", "  ai_search_documents: 10",
                          "  monthly_growth_rate: 0.1"]) + "\n"


def _cost_manifest_after(root, last_deploy_at):
    from datetime import timedelta
    later = (orch._parse_iso(last_deploy_at) + timedelta(seconds=5)).isoformat()
    (root / "specs" / "cost-manifest.json").write_text(json.dumps({"schema_version": "1.0", "generated_at": later}))


def _state(root):
    return json.loads((root / ".threadlight" / "auto-state.json").read_text())


def test_complete_stage_deploy_records_the_deploy_time_the_planner_reads(tmp_path):
    deployed(tmp_path)
    (tmp_path / "specs" / "SPEC.md").write_text("# SPEC\n\n" + FULL_PROFILE)
    assert orch.main(["--workspace", str(tmp_path), "--complete-stage", "deploy"]) == 0
    state = _state(tmp_path)
    last = state["cost_projection"]["last_deploy_at"]
    assert orch._parse_iso(last) is not None
    _cost_manifest_after(tmp_path, last)
    assert orch._check_cost_projection(tmp_path, state).decision == "skip"


def test_run_records_the_deploy_time_when_the_deploy_handoff_comes_back_done(tmp_path, capsys):
    deployed(tmp_path)
    (tmp_path / ".threadlight").mkdir(exist_ok=True)
    (tmp_path / ".threadlight" / "auto-next.json").write_text(json.dumps(
        {"run": {"status": "waiting", "stage": "deploy", "handoff_count": 1}}))
    run_cli(tmp_path, capsys, "--skip-preflight")
    assert orch._parse_iso(_state(tmp_path)["cost_projection"]["last_deploy_at"]) is not None
    assert orch.handoff_for("deploy")["complete_with"] == "orchestrator.py --complete-stage deploy --run"


def test_generated_postdeploy_hook_records_the_deploy_time():
    hook = (REPO / "skills/threadlight-deploy/references/hosted-agent/ghcp/references/pilot/hooks/postdeploy.sh")
    assert 'azd env set AZURE_LAST_DEPLOY_AT "$(date -u +%Y-%m-%dT%H:%M:%SZ)"' in hook.read_text()


# Item 3: an environment stuck in Updating (or the capacity error) triggers the region fallback in --run.
from datetime import datetime, timedelta, timezone  # noqa: E402

import pytest  # noqa: E402

from test_run_and_preflight import pf, reachable  # noqa: E402

AUTO_SPEC = ("# SPEC\n\n## 11f. Deployment Posture\n\n```yaml\ndeployment_posture:\n  deployment_target: {target}\n```\n\n"
             "## 12. Production Readiness\n\n- **residency**: `EU`\n")


EU_OFFERED = {"az provider show": (0, '["Sweden Central", "Germany West Central", "West US 3"]', "")}


def _stuck_env(minutes):
    changed = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return json.dumps([{"name": "cae-tok", "location": "swedencentral", "provisioningState": "Updating",
                        "changedTime": changed}])


def _generated(root, target):
    for name, text in {"infra/main.bicep": "param acaLocation string = ''\n", "azure.yaml": "name: fixture\n",
                       "hooks/aca-region.sh": "# fixture\n", "specs/SPEC.md": AUTO_SPEC.format(target=target),
                       ".azure/dev/.env": 'AZURE_LOCATION="swedencentral"\nAZURE_RESOURCE_GROUP="rg-pilot"\n'}.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    (root / ".azure" / "config.json").write_text('{"defaultEnvironment": "dev"}')


def test_preflight_flags_an_environment_stuck_in_updating(tmp_path):
    _generated(tmp_path, "demo-sandbox")
    report = preflight(tmp_path, runner=Runner(**{"az resource list": (0, _stuck_env(29), "")}), region=None)
    gap = result(report, "aca_capacity")[0]
    assert gap["status"] == "gap" and gap["signal"] == "stuck" and "Updating" in gap["detail"]
    # The fix line stays within the SPEC § 12 residency (an arm was told westus3 for an EU pilot).
    eu = preflight(tmp_path, runner=Runner(**{"az resource list": (0, _stuck_env(29), ""), **EU_OFFERED}),
                   region=None)
    assert "germanywestcentral" in result(eu, "aca_capacity")[0]["fix"]
    assert "westus3" not in result(eu, "aca_capacity")[0]["fix"]
    young = preflight(tmp_path, runner=Runner(**{"az resource list": (0, _stuck_env(3), "")}), region=None)
    assert result(young, "aca_capacity")[0]["status"] == "pass"


def _hook_moves(calls):
    def hook(workspace, env):
        calls.append(env)
        envfile = workspace / ".azure" / "dev" / ".env"
        envfile.write_text(envfile.read_text() + 'ACA_LOCATION="germanywestcentral"\n')
        return 0, "aca-region: moved to germanywestcentral", ""
    return hook


def test_run_applies_the_region_fallback_for_a_demo_and_hands_deploy_again(tmp_path, monkeypatch, capsys):
    _generated(tmp_path, "demo-sandbox")
    monkeypatch.setattr(pf, "default_runner", Runner(**{"az resource list": (0, _stuck_env(29), ""), **EU_OFFERED}))
    monkeypatch.setattr(pf, "default_fetch", reachable)
    calls = []
    monkeypatch.setattr(orch, "_run_aca_region_hook", _hook_moves(calls))
    code, line, out = run_cli(tmp_path, capsys)
    assert len(calls) == 1 and calls[0]["AZURE_RESOURCE_GROUP"] == "rg-pilot"
    assert "blocked at preflight" not in line, out
    assert "ACA_LOCATION=germanywestcentral" in out


def test_run_stops_and_asks_for_production_bound(tmp_path, monkeypatch, capsys):
    _generated(tmp_path, "production-bound")
    monkeypatch.setattr(pf, "default_runner", Runner(**{"az resource list": (0, _stuck_env(29), ""), **EU_OFFERED}))
    monkeypatch.setattr(pf, "default_fetch", reachable)
    monkeypatch.setattr(orch, "_run_aca_region_hook",
                        lambda w, e: pytest.fail("the fallback is not automatic for production-bound"))
    code, line, _ = run_cli(tmp_path, capsys)
    assert code == 1 and line.startswith("STATUS: blocked at preflight") and "production-bound" in line


# NET-502: with a mandatory gateway, --run hands off "collect gateway trace" after invoke and before evals.
HUB_SPEC = ("# SPEC\n\n## 11b. AI Governance Hub Posture\n\n```yaml\ngovernance_hub:\n  required: yes\n"
            "  model_traffic_via_hub: yes\n```\n\n## 12. Deployment\n")
TRACE_OP = "4bf92f3577b34da6a3ce929d0e0e4736"


def _hub_workspace(root):
    deployed(root)
    (root / "specs" / "SPEC.md").write_text(HUB_SPEC)
    return root


def _trace(root, correlated=True, captured_at=None):
    hops = [{"role": r, "operation_id": TRACE_OP} for r in (("agent", "gateway", "model") if correlated else ("agent",))]
    path = root / "evidence" / "gateway-trace.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"schema": "threadlight-gateway-trace/v1", "operation_id": TRACE_OP, "hops": hops,
                                "captured_at": captured_at or datetime.now(timezone.utc).isoformat()}))


def test_a_mandatory_gateway_adds_the_trace_stage_between_invoke_and_evals(tmp_path):
    stages = orch._stages_for(_hub_workspace(tmp_path))
    assert stages.index("invoke") < stages.index("gateway_trace") < stages.index("evals")
    plain = tmp_path / "plain"
    plain.mkdir()
    deployed(plain)
    assert "gateway_trace" not in orch._stages_for(plain)


def test_run_hands_off_the_gateway_trace_collection_before_evals(tmp_path, monkeypatch, capsys):
    from test_run_and_preflight import skip_all_but, next_json
    _hub_workspace(tmp_path)
    skip_all_but(monkeypatch, "evals")
    code, line, _ = run_cli(tmp_path, capsys, "--skip-preflight")
    handoff = next_json(tmp_path)["run"]
    assert code == orch.EXIT_WAITING and handoff["stage"] == "gateway_trace", line
    assert handoff["skill"] == "threadlight-production-ready"
    assert "collect_gateway_trace.py --from-azd --latest" in handoff["do"]
    assert "THREADLIGHT_GATEWAY_APPINSIGHTS" in handoff["do"] and "--list-roles" in handoff["do"]


def test_gateway_trace_stage_reads_the_evidence(tmp_path):
    root = _hub_workspace(tmp_path)
    assert orch._check_gateway_trace(root, {}).decision == "run"
    _trace(root)
    assert orch._check_gateway_trace(root, {}).decision == "skip"
    _trace(root, correlated=False)
    decision = orch._check_gateway_trace(root, {})
    assert decision.decision == "skip" and "NOT correlated" in decision.reason
    _trace(root, captured_at="2026-01-01T00:00:00+00:00")
    assert orch._check_gateway_trace(root, {"cost_projection": {"last_deploy_at": "2026-02-01T00:00:00+00:00"}}
                                     ).decision == "run"
