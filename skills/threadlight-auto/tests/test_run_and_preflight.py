"""v6 items 3 and 4: `orchestrator.py --run` drives the pipeline to the end, and
an executable preflight fails in minute one with one fix line per gap.

Offline only: `az`, `azd`, Docker and the pip index are simulated; no Azure
call, no resource and no network access.
"""
from __future__ import annotations

import json
import re

import pytest

from test_threadlight_auto_orchestrator import orch, REPO
from skills._shared.tests.foundry_package_fixtures import seed_foundry_package

pf = orch._preflight_module()

HEALTHY = {
    ("az", "version"): (0, '{"azure-cli": "2.86.0", "azure-cli-core": "2.86.0"}', ""),
    ("azd", "version"): (0, "azd version 1.25.4 (commit abc)", ""),
    ("az", "bicep", "version"): (0, "Bicep CLI version 0.43.1 (abc)", ""),
    ("uv", "--version"): (0, "uv 0.7.3", ""),
    ("node", "--version"): (0, "v22.11.0", ""),
    ("python3", "--version"): (0, "Python 3.12.4", ""),
    ("azd", "extension", "list"): (0, '[{"id": "azure.ai.agents", "version": "1.0.0"}]', ""),
    ("az", "account", "show"): (0, json.dumps({"id": "sub-1", "tenantId": "tenant-1",
                                               "user": {"name": "se@contoso.com", "type": "user"}}), ""),
    ("azd", "auth", "login", "--check-status"): (0, "Logged in to Azure", ""),
    ("az", "cognitiveservices", "usage", "list"): (0, json.dumps([
        {"name": {"value": "OpenAI.GlobalStandard.gpt-6-luna"}, "currentValue": 100, "limit": 1000}]), ""),
    ("az", "provider", "show"): (0, '["West US 3", "East US 2", "Sweden Central"]', ""),
    ("az", "role", "assignment", "list"): (0, '[{"roleDefinitionName": "Owner"}]', ""),
    ("az", "resource", "list"): (0, "[]", ""),
    ("docker", "info"): (0, "Server Version: 27", ""),
}


class Runner:
    def __init__(self, **overrides):
        self.responses = {**HEALTHY, **{tuple(k.split()): v for k, v in overrides.items()}}
        self.calls = []

    def __call__(self, cmd):
        self.calls.append(cmd)
        for key in sorted(self.responses, key=len, reverse=True):
            if tuple(cmd[:len(key)]) == key:
                return self.responses[key]
        return (1, "", "not simulated")

    def ran(self, *prefix):
        return any(tuple(c[:len(prefix)]) == prefix for c in self.calls)


def reachable(url):
    return 200


@pytest.fixture(autouse=True)
def no_real_tools(monkeypatch):
    """No test may reach the host's az/azd/docker or the network."""
    monkeypatch.setattr(pf, "default_runner", lambda cmd: pytest.fail("real command: " + " ".join(cmd)))
    monkeypatch.setattr(pf, "default_fetch", lambda url: pytest.fail("real fetch: " + url))


def preflight(tmp_path, runner=None, fetch=reachable, env=None, **kwargs):
    kwargs.setdefault("region", "westus3")
    kwargs.setdefault("model", "gpt-6-luna")
    return pf.run_preflight(tmp_path, runner=runner or Runner(), fetch=fetch, env=env or {}, **kwargs)


def result(report, probe):
    return [r for r in report["results"] if r["probe"] == probe]


def gaps(report):
    return [r for r in report["results"] if r["status"] == "gap"]


# --- item 4: executable preflight -------------------------------------------------

def test_healthy_preflight_passes_and_remote_build_needs_no_docker(tmp_path):
    (tmp_path / "azure.yaml").write_text("services:\n  agent:\n    docker:\n      remoteBuild: true\n")
    runner = Runner()
    report = preflight(tmp_path, runner)
    assert report["status"] == "pass", gaps(report)
    assert result(report, "docker")[0]["status"] == "not-applicable"
    assert not runner.ran("docker")


@pytest.mark.parametrize("override, probe, fix", [
    ({"az version": (127, "", "not found")}, "cli", "install-azure-cli"),
    ({"az version": (0, '{"azure-cli": "2.80.1"}', "")}, "cli", "az upgrade"),
    ({"azd version": (0, "azd version 1.20.0", "")}, "cli", "install-azd"),
    ({"az bicep version": (0, "Bicep CLI version 0.30.0", "")}, "cli", "az bicep upgrade"),
    ({"uv --version": (0, "uv 0.5.0", "")}, "cli", "uv self update"),
    ({"node --version": (0, "v20.1.0", "")}, "cli", "Node.js"),
    ({"python3 --version": (0, "Python 3.11.9", "")}, "cli", "Python"),
    ({"azd extension list": (0, "[]", "")}, "cli", "azd extension install azure.ai.agents"),
    ({"az account show": (1, "", "Please run 'az login'")}, "signin", "az login"),
    ({"azd auth login --check-status": (1, "", "not logged in")}, "signin", "azd auth login"),
    ({"az cognitiveservices usage list": (0, json.dumps([
        {"name": {"value": "OpenAI.GlobalStandard.gpt-6-luna"}, "currentValue": 990, "limit": 1000}]), "")},
     "model_quota", "--region"),
    ({"az provider show": (0, '["East US 2"]', "")}, "aca_capacity", "--region eastus2"),
    ({"az role assignment list": (0, '[{"roleDefinitionName": "Reader"}]', "")}, "roles", "User Access Administrator"),
])
def test_each_gap_blocks_with_its_one_line_fix(tmp_path, override, probe, fix):
    report = preflight(tmp_path, Runner(**override))
    assert report["status"] == "blocked"
    found = [g for g in gaps(report) if g["probe"] == probe]
    assert found and found[0]["blocking"], report["results"]
    assert fix in found[0]["fix"] and "\n" not in found[0]["fix"]
    assert any(fix in line and line.startswith("✗") for line in pf.format_lines(report))


def test_subscription_mismatch_proposes_the_switch(tmp_path):
    report = preflight(tmp_path, subscription="sub-2")
    gap = result(report, "signin")[0]
    assert gap["status"] == "gap" and gap["fix"] == "az account set --subscription sub-2"


def test_quota_reads_model_and_capacity_from_the_generated_parameters(tmp_path):
    (tmp_path / "infra").mkdir()
    (tmp_path / "infra/main.parameters.json").write_text(json.dumps({"parameters": {
        "modelName": {"value": "${AZURE_AI_MODEL_NAME=gpt-6-luna}"},
        "modelSku": {"value": "${AZURE_AI_MODEL_SKU=GlobalStandard}"},
        "modelCapacity": {"value": "${AZURE_AI_MODEL_CAPACITY=950}"}}}))
    report = preflight(tmp_path, model=None)
    gap = result(report, "model_quota")[0]
    assert gap["status"] == "gap" and "900" in gap["detail"] and "950" in gap["detail"]
    assert "AZURE_AI_MODEL_CAPACITY" in gap["fix"]


def test_unknown_model_or_region_is_not_checked_not_blocking(tmp_path):
    report = preflight(tmp_path, model=None, region=None)
    for probe in ("model_quota", "aca_capacity"):
        entry = result(report, probe)[0]
        assert entry["status"] == "not-checked" and not entry["blocking"] and "--region" in entry["fix"] + entry["detail"]
    assert report["status"] == "pass"


def test_aca_probe_honours_the_existing_switch(tmp_path):
    runner = Runner(**{"az provider show": (0, '["East US 2"]', "")})
    report = preflight(tmp_path, runner, env={"THREADLIGHT_ACA_CAPACITY_PROBE": "off"})
    assert result(report, "aca_capacity")[0]["status"] == "skipped"
    assert report["status"] == "pass" and not runner.ran("az", "provider")
    bad = preflight(tmp_path, env={"THREADLIGHT_ACA_CAPACITY_PROBE": "maybe"})
    assert "check, create or off" in result(bad, "aca_capacity")[0]["fix"]


def test_earlier_capacity_failure_in_the_resource_group_is_a_gap(tmp_path):
    env_dir = tmp_path / ".azure/dev"
    env_dir.mkdir(parents=True)
    (env_dir / ".env").write_text('AZURE_RESOURCE_GROUP="rg-demo"\nAZURE_LOCATION="westus3"\n')
    runner = Runner(**{
        "az resource list": (0, '[{"name": "cae-1", "location": "westus3"}]', ""),
        "az deployment group list": (0, '["main"]', ""),
        "az deployment operation group list": (0, json.dumps([{"properties": {
            "targetResource": {"resourceName": "cae-1"},
            "statusMessage": "ManagedEnvironmentCapacityHeavyUsageError"}}]), ""),
    })
    report = preflight(tmp_path, runner, region=None)
    gap = result(report, "aca_capacity")[0]
    assert gap["status"] == "gap" and "ManagedEnvironmentCapacityHeavyUsageError" in gap["detail"]


def test_public_pypi_failure_proposes_the_corporate_proxy_without_defaulting_to_it(tmp_path):
    seen = []

    def blocked(url):
        seen.append(url)
        raise OSError("403 Forbidden")
    report = preflight(tmp_path, fetch=blocked)
    gap = result(report, "packages")[0]
    assert seen and seen[0].startswith("https://pypi.org/simple")
    assert gap["status"] == "gap" and "PIP_INDEX_URL=" in gap["fix"] and "UV_DEFAULT_INDEX=" in gap["fix"]
    assert "packagefeedproxy" not in "".join(seen) + gap["fix"]
    configured = preflight(tmp_path, fetch=blocked, env={"PIP_INDEX_URL": "https://mirror.example/simple/"})
    assert seen[-1].startswith("https://mirror.example/simple")
    assert "mirror.example" in result(configured, "packages")[0]["detail"]


def test_known_corporate_proxy_is_proposed_and_checked_only_after_pypi_fails(tmp_path):
    proxy = "https://proxy.example/pypi/simple/"
    seen = []

    def only_proxy(url):
        seen.append(url)
        if url.startswith(proxy):
            return 200
        raise OSError("403 Forbidden")
    report = preflight(tmp_path, fetch=only_proxy, env={"THREADLIGHT_PYPI_PROXY": proxy})
    gap = result(report, "packages")[0]
    assert seen[0].startswith("https://pypi.org/simple") and seen[1].startswith(proxy)
    assert gap["status"] == "gap" and f"export PIP_INDEX_URL={proxy} UV_DEFAULT_INDEX={proxy}" in gap["fix"]
    assert "reachable" in gap["detail"]
    assert preflight(tmp_path, fetch=reachable, env={"THREADLIGHT_PYPI_PROXY": proxy})["status"] == "pass"


def test_docker_only_when_the_build_is_local(tmp_path):
    (tmp_path / "azure.yaml").write_text("services:\n  agent:\n    docker:\n      path: Dockerfile\n")
    report = preflight(tmp_path, Runner(**{"docker info": (1, "", "Cannot connect to the Docker daemon")}))
    gap = result(report, "docker")[0]
    assert gap["status"] == "gap" and "remoteBuild: true" in gap["fix"]


def test_each_probe_can_be_skipped_explicitly(tmp_path):
    runner = Runner(**{"az role assignment list": (0, "[]", "")})
    report = preflight(tmp_path, runner, skip={"roles", "packages"},
                       fetch=lambda url: pytest.fail("package probe was skipped"))
    assert result(report, "roles")[0]["status"] == "skipped"
    assert report["status"] == "pass" and not runner.ran("az", "role")
    with pytest.raises(ValueError):
        preflight(tmp_path, skip={"nonsense"})


def test_signed_out_dependent_probes_are_not_run(tmp_path):
    runner = Runner(**{"az account show": (1, "", "Please run 'az login'")})
    report = preflight(tmp_path, runner)
    for probe in ("model_quota", "aca_capacity", "roles"):
        assert result(report, probe)[0]["status"] == "not-checked"
    assert not runner.ran("az", "cognitiveservices")


def test_preflight_cli_writes_the_report_and_exits_nonzero_on_a_gap(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(pf, "default_runner", Runner(**{"az account show": (1, "", "")}))
    monkeypatch.setattr(pf, "default_fetch", reachable)
    assert pf.main(["--workspace", str(tmp_path), "--region", "westus3"]) == 1
    out = capsys.readouterr().out
    assert "az login" in out
    saved = json.loads((tmp_path / ".threadlight/preflight-probes.json").read_text())
    assert saved["status"] == "blocked"


# --- item 3: one command that runs to the end ------------------------------------

def deployed(root, workspace_fqdn="chat.example.azurecontainerapps.io"):
    for name, text in {
        "infra/main.bicep": "// fixture\n", "azure.yaml": "name: fixture\n",
        ".azure/dev/.env": f'AGENT_FQDN="agent.example"\nWORKSPACE_FQDN="{workspace_fqdn}"\n',
        "specs/SPEC.md": "# SPEC\n",
    }.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def skip_all_but(monkeypatch, *running):
    for name in orch.STAGE_PROBES:
        if name in ("deploy",) or name in running:
            continue
        monkeypatch.setitem(orch.STAGE_PROBES, name,
                            lambda w, s, name=name: orch.StageDecision(name, "skip", "fixture"))


def run(root, capsys, *extra):
    code = orch.main(["--workspace", str(root), "--run", *extra])
    out = capsys.readouterr().out
    status = [line for line in out.splitlines() if line.startswith("STATUS:")]
    assert len(status) == 1, out
    return code, status[0], out


def next_json(root):
    return json.loads((root / ".threadlight/auto-next.json").read_text())


def test_run_is_an_accepted_entry(tmp_path, capsys):
    code, line, _ = run(tmp_path, capsys, "--skip-preflight")
    assert code == orch.EXIT_WAITING
    assert line.startswith("STATUS: waiting on preflight") and "next step:" in line


def test_run_hands_one_stage_to_the_agent_and_says_how_to_continue(tmp_path, capsys):
    run(tmp_path, capsys, "--skip-preflight")
    handoff = next_json(tmp_path)["run"]
    assert handoff["status"] == "waiting" and handoff["stage"] == "preflight"
    assert handoff["skill"] == "threadlight-auto" and "--run" in handoff["then"]
    assert next_json(tmp_path)["next_action"]["stages_to_run"][0] == "preflight"


def test_run_runs_the_preflight_first_and_stops_on_a_blocking_gap(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(pf, "default_runner", Runner(**{"az account show": (1, "", "")}))
    monkeypatch.setattr(pf, "default_fetch", reachable)
    monkeypatch.setattr(orch, "execute", lambda *a, **k: pytest.fail("worker ran after a blocking gap"))
    code, line, out = run(tmp_path, capsys, "--region", "westus3")
    assert code == 1 and line.startswith("STATUS: blocked at preflight") and "az login" in line
    assert re.search(r"^✗ signin: .*az login", out, re.M)


def test_preflight_is_not_repeated_while_its_inputs_are_unchanged(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(pf, "default_runner", Runner())
    monkeypatch.setattr(pf, "default_fetch", reachable)
    assert run(tmp_path, capsys, "--region", "westus3")[0] == orch.EXIT_WAITING
    monkeypatch.setattr(pf, "default_runner", lambda cmd: pytest.fail("preflight repeated: " + " ".join(cmd)))
    assert run(tmp_path, capsys, "--region", "westus3")[0] == orch.EXIT_WAITING
    monkeypatch.setattr(pf, "default_runner", Runner(**{"az account show": (1, "", "")}))
    assert run(tmp_path, capsys, "--region", "eastus2")[1].startswith("STATUS: blocked at preflight")


def test_resume_after_interruption_continues_without_reprovisioning(tmp_path, monkeypatch, capsys):
    deployed(tmp_path)
    skip_all_but(monkeypatch, "safe_check")
    monkeypatch.setitem(orch.STAGE_PROBES, "safe_check",
                        lambda w, s: orch.StageDecision("safe_check", "run", "manifest missing"))
    # The deployment exists: no probe may run again, and no stage before safe_check.
    monkeypatch.setattr(pf, "default_runner", lambda cmd: pytest.fail("preflight after deploy: " + " ".join(cmd)))
    code, line, _ = run(tmp_path, capsys)
    assert code == orch.EXIT_WAITING and line.startswith("STATUS: waiting on safe_check")
    assert "demo: https://chat.example.azurecontainerapps.io/" in line
    assert next_json(tmp_path)["run"]["skill"] == "threadlight-safe-check"
    assert "deploy" not in next_json(tmp_path)["run"]["executed"]


def test_run_reports_done_with_the_demo_link(tmp_path, monkeypatch, capsys):
    deployed(tmp_path)
    skip_all_but(monkeypatch)
    seed_foundry_package(tmp_path)
    code, line, _ = run(tmp_path, capsys)
    assert code == 0 and line == "STATUS: done | demo: https://chat.example.azurecontainerapps.io/"


def test_run_reports_incomplete_package_as_the_next_step(tmp_path, monkeypatch, capsys):
    deployed(tmp_path, workspace_fqdn="")
    skip_all_but(monkeypatch)
    code, line, _ = run(tmp_path, capsys)
    assert code == 1 and line.startswith("STATUS: blocked at foundry_package") and "demo:" not in line


def test_hard_stop_is_reported_with_its_reason(tmp_path, monkeypatch, capsys):
    deployed(tmp_path)
    skip_all_but(monkeypatch)
    (tmp_path / "specs/SPEC.md").write_text("[NEEDS CLARIFICATION: channel]\n")
    monkeypatch.setitem(orch.STAGE_PROBES, "design", orch._check_design)
    code, line, _ = run(tmp_path, capsys)
    assert code == 1 and line.startswith("STATUS: blocked at design") and "NEEDS CLARIFICATION" in line


def test_repeated_handoff_without_progress_stops_and_can_be_retried(tmp_path, capsys):
    for _ in range(orch.MAX_HANDOFFS):
        assert run(tmp_path, capsys, "--skip-preflight")[0] == orch.EXIT_WAITING
    code, line, _ = run(tmp_path, capsys, "--skip-preflight")
    assert code == 1 and line.startswith("STATUS: blocked at preflight") and "--retry-stage preflight" in line
    assert run(tmp_path, capsys, "--skip-preflight", "--retry-stage", "preflight")[0] == orch.EXIT_WAITING


def test_governed_deploy_handoff_names_the_attempt_record():
    deploy = orch.handoff_for("deploy", governed=True)
    assert deploy["skill"] == "threadlight-deploy" and "--complete-stage deploy" in deploy["complete_with"]
    assert "--complete-stage governed_actions_gate" in orch.handoff_for("governed_actions_gate")["complete_with"]
    # Live run 15/12: an ungoverned deploy completes the same way, to record the deploy time.
    assert orch.handoff_for("deploy")["complete_with"] == "orchestrator.py --complete-stage deploy --run"
    assert set(orch.STAGE_PROBES) | set(orch.GOVERNANCE_PROBES) | {"presenter_package", "presenter_ready"} \
        <= set(orch.STAGE_HANDOFFS)


def test_run_cannot_be_combined_with_dry_run(tmp_path):
    with pytest.raises(SystemExit):
        orch.main(["--workspace", str(tmp_path), "--run", "--dry-run"])


def test_existing_entries_are_unchanged(tmp_path, capsys):
    assert orch.main(["--workspace", str(tmp_path), "--dry-run"]) == 0
    assert "STATUS:" not in capsys.readouterr().out
    assert not (tmp_path / ".threadlight/auto-next.json").exists()
    assert orch.main(["--workspace", str(tmp_path), "--commit", "--output", "json"]) == 0
    assert "run" not in next_json(tmp_path)


def test_skill_documents_the_run_loop_and_the_preflight():
    text = (REPO / "skills/threadlight-auto/SKILL.md").read_text(encoding="utf-8")
    flat = re.sub(r"\s+", " ", text)
    for marker in ("--run", "STATUS: done", "waiting on", "blocked at", "--skip-preflight", "--skip-probe",
                   "--retry-stage", "references/preflight.py", "THREADLIGHT_ACA_CAPACITY_PROBE",
                   "PIP_INDEX_URL", "keep calling"):
        assert marker in flat, marker


# --- v6 item 6: the Lifecycle Canvas follows the run --------------------------

def test_run_block_carries_a_clean_demo_url_for_the_canvas(tmp_path, monkeypatch, capsys):
    deployed(tmp_path)
    skip_all_but(monkeypatch)
    seed_foundry_package(tmp_path)
    run(tmp_path, capsys)
    block = next_json(tmp_path)["run"]
    assert block["demo_url"] == "https://chat.example.azurecontainerapps.io/"
    assert block["demo_private"] is False


def test_private_demo_url_stays_clean_and_is_flagged(tmp_path, monkeypatch, capsys):
    deployed(tmp_path)
    (tmp_path / "scripts" / "private").mkdir(parents=True)
    skip_all_but(monkeypatch)
    seed_foundry_package(tmp_path)
    _, line, _ = run(tmp_path, capsys)
    block = next_json(tmp_path)["run"]
    assert block["demo_url"] == "https://chat.example.azurecontainerapps.io/" and block["demo_private"] is True
    assert "private network" in line


@pytest.mark.parametrize("fqdn", ['evil.example/"><script>', "http://chat.example", "chat example", "-bad.example",
                                  "user@chat.example"])
def test_a_malformed_workspace_fqdn_is_never_a_demo_link(tmp_path, monkeypatch, capsys, fqdn):
    deployed(tmp_path, workspace_fqdn=fqdn)
    skip_all_but(monkeypatch)
    seed_foundry_package(tmp_path)
    _, line, _ = run(tmp_path, capsys)
    block = next_json(tmp_path)["run"]
    assert "demo:" not in line and block["demo"] is None and block["demo_url"] is None
