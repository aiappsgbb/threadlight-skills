"""Foundry autopilot blueprint (preview): offline publish request and check.

An autopilot is a Foundry hosted agent published as a blueprint with
``publishAsAutopilot: true`` and ``publishScope: Tenant`` on
``POST {project}/agents/<name>/microsoft365/publish?api-version=2025-11-15-preview``
(https://learn.microsoft.com/azure/foundry/agents/how-to/agent-365). Threadlight
builds that request offline only on the user's explicit opt-in (item 2e of
skills/_shared/foundry-only-agents.md); publishing needs a Frontier tenant.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from test_generate_only import FIXTURE, GENERATOR, _run

DEPLOY = Path(__file__).resolve().parents[1]
SCRIPT = DEPLOY / "scripts" / "autopilot_publish.py"
sys.path.insert(0, str(DEPLOY / "scripts"))

FIT = """autopilot_fit:
  acts_as_itself_in_m365: true
  pattern: group
  channel_path: native-activity
  m365_write_seam: governed-mcp
  manager_named: true
  frontier_enrolled: null
  agent365_terms_accepted: null
  m365_copilot_or_agent365_license: true
  frontier_seat_available: null
  tenant_admin_approver: ai-administrator
"""
OPT_IN = f"""agent_type: hosted
autopilot_publish: blueprint
autopilot_opt_in_source: user
autopilot_opt_in_evidence: "User: the returns coordinator must work in the team chat as its own member (preview accepted)"
preview_acknowledged: true
{FIT}autopilot_publish_details:
  display_name: "Contoso Returns Coordinator"
  app_version: 1.2.0
  can_respond_without_mention: false
  developer_name: "Contoso IT"
  developer_website_url: https://contoso.example
  privacy_url: https://contoso.example/privacy
  terms_of_use_url: https://contoso.example/terms
"""
MANIFEST = {"name": "order-returns-agent", "description": "Triage order returns."}


def _spec(block: str) -> str:
    return f"# SPEC\n\n## 11e. Workflow Model\n\n```yaml\n{block}workflow_model: agent\n```\n"


@pytest.fixture(scope="module")
def ap():
    import autopilot_publish
    return autopilot_publish


def test_builds_the_documented_autopilot_request_from_the_spec(ap):
    body = ap.build_request(_spec(OPT_IN), MANIFEST)
    assert body["publishAsAutopilot"] is True
    assert body["publishScope"] == "Tenant"
    assert body["appVersion"] == "1.2.0"
    assert body["agentDisplayName"] == "Contoso Returns Coordinator"
    assert body["canRespondWithoutMention"] is False
    assert body["shortDescription"] == "Triage order returns."
    assert body["privacyUrl"] == "https://contoso.example/privacy"
    assert ap.check_request(body) == []


def test_display_details_default_from_the_manifest(ap):
    spec = _spec(OPT_IN.split("autopilot_publish_details:")[0])
    body = ap.build_request(spec, MANIFEST)
    assert body["agentDisplayName"] == "order-returns-agent"
    assert body["appVersion"] == "1.0.0"
    assert body["canRespondWithoutMention"] is False
    assert "privacyUrl" not in body
    assert ap.check_request(body) == []


def test_refuses_without_the_user_opt_in_or_with_a_disqualifier(ap):
    for block in (
        OPT_IN.replace("autopilot_opt_in_source: user", "autopilot_opt_in_source: agent"),
        OPT_IN.replace("channel_path: native-activity", "channel_path: invocations"),
        OPT_IN.replace("autopilot_publish: blueprint", "autopilot_publish: none"),
    ):
        with pytest.raises(ap.AutopilotRefused):
            ap.build_request(_spec(block), MANIFEST)


@pytest.mark.parametrize("change, message", [
    ({"publishAsAutopilot": False}, "publishAsAutopilot"),
    ({"publishScope": "Shared"}, "publishScope"),
    ({"appVersion": "v1"}, "appVersion"),
    ({"appVersion": "0.1.0"}, "appVersion"),
    ({"publishAsAutopilot": 1}, "publishAsAutopilot"),
    ({"privacyUrl": "https://"}, "privacyUrl"),
    ({"agentDisplayName": ""}, "agentDisplayName"),
    ({"canRespondWithoutMention": "yes"}, "canRespondWithoutMention"),
    ({"privacyUrl": "http://contoso.example/privacy"}, "privacyUrl"),
    ({"fullDescription": "Uses key sk-abcdefghijklmnopqrstuvwxyz0123456789"}, "secret"),
    ({"developerName": "AccountKey=abc123=="}, "secret"),
    ({"tenantId": "x"}, "tenantId"),
])
def test_check_rejects_undocumented_or_unsafe_requests(ap, change, message):
    body = ap.build_request(_spec(OPT_IN), MANIFEST)
    body.update(change)
    problems = ap.check_request(body)
    assert any(message in p for p in problems), problems


def test_cli_check_exit_codes(tmp_path, ap):
    good = tmp_path / "good.json"
    good.write_text(json.dumps(ap.build_request(_spec(OPT_IN), MANIFEST)), encoding="utf-8")
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"publishAsAutopilot": False}), encoding="utf-8")
    ok = subprocess.run([sys.executable, str(SCRIPT), "--check", str(good)], capture_output=True, text=True)
    assert ok.returncode == 0, ok.stdout + ok.stderr
    ko = subprocess.run([sys.executable, str(SCRIPT), "--check", str(bad)], capture_output=True, text=True)
    assert ko.returncode == 1 and "publishScope" in ko.stdout


def _workspace(tmp_path: Path, block: str) -> Path:
    project = tmp_path / "order-returns"
    shutil.copytree(FIXTURE, project)
    spec = project / "specs" / "SPEC.md"
    spec.write_text(spec.read_text().replace("agent_type: hosted\n", block, 1), encoding="utf-8")
    return project


def test_generate_only_writes_the_publish_request_and_runbook_on_opt_in(tmp_path):
    project = _workspace(tmp_path, OPT_IN)
    result = _run([str(GENERATOR), "--project", str(project)], tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    body = json.loads((project / "autopilot" / "publish-request.json").read_text())
    assert body["publishAsAutopilot"] is True and body["publishScope"] == "Tenant"
    runbook = (project / "autopilot" / "README.md").read_text()
    for needle in ("digital_worker_type", "microsoft365/publish?api-version=2025-11-15-preview",
                   "https://ai.azure.com", "Global Administrator or AI Administrator", "Invocations",
                   "native Activity", "frontier-enrolled", "frontier-seat-available", "not tenant-ready"):
        assert needle in runbook, needle
    gaps = json.loads((project / "tests" / "postdeploy-manifest.json").read_text())["gaps"]
    assert any("autopilot blueprint (preview) not published" in g for g in gaps), gaps
    assert "Foundry autopilot blueprint" in (project / "specs" / "deferred-steps.md").read_text()


def test_generate_only_ignores_an_agent_written_autopilot(tmp_path):
    block = OPT_IN.replace("autopilot_opt_in_source: user", "autopilot_opt_in_source: agent")
    project = _workspace(tmp_path, block)
    result = _run([str(GENERATOR), "--project", str(project)], tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert not (project / "autopilot").exists()
    assert "autopilot_publish ignored" in result.stderr
    gaps = json.loads((project / "tests" / "postdeploy-manifest.json").read_text())["gaps"]
    assert any("autopilot_publish ignored" in g for g in gaps), gaps


def test_generate_only_without_autopilot_writes_nothing_extra(tmp_path):
    project = _workspace(tmp_path, "agent_type: hosted\n")
    result = _run([str(GENERATOR), "--project", str(project)], tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert not (project / "autopilot").exists()
    assert "autopilot" not in result.stderr


def test_generate_only_refuses_a_request_that_fails_the_check(tmp_path):
    for bad in ("app_version: 1.2.0", 'developer_name: "Contoso IT"'):
        replacement = "app_version: garbage" if bad.startswith("app") else 'developer_name: "AccountKey=abc123=="'
        project = _workspace(tmp_path / bad[:3], OPT_IN.replace(bad, replacement))
        result = _run([str(GENERATOR), "--project", str(project)], tmp_path)
        assert result.returncode != 0, result.stdout
        assert "autopilot publish request" in result.stderr
        assert not (project / "autopilot").exists()


def test_cli_build_does_not_write_a_rejected_body(tmp_path):
    spec = tmp_path / "SPEC.md"
    spec.write_text(_spec(OPT_IN.replace("app_version: 1.2.0", "app_version: garbage")), encoding="utf-8")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(MANIFEST), encoding="utf-8")
    out = tmp_path / "autopilot" / "publish-request.json"
    result = subprocess.run([sys.executable, str(SCRIPT), "--spec", str(spec), "--manifest", str(manifest),
                             "--out", str(out)], capture_output=True, text=True)
    assert result.returncode == 1 and "appVersion" in result.stderr
    assert not out.exists()


def test_regenerating_after_the_opt_in_is_withdrawn_removes_the_generated_autopilot_files(tmp_path):
    project = _workspace(tmp_path, OPT_IN)
    assert _run([str(GENERATOR), "--project", str(project)], tmp_path).returncode == 0
    spec = project / "specs" / "SPEC.md"
    spec.write_text(spec.read_text().replace("autopilot_opt_in_source: user", "autopilot_opt_in_source: agent"),
                    encoding="utf-8")
    result = _run([str(GENERATOR), "--project", str(project), "--force"], tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert not (project / "autopilot" / "publish-request.json").exists()
    assert not (project / "autopilot" / "README.md").exists()


def test_regeneration_keeps_user_owned_autopilot_files(tmp_path):
    project = _workspace(tmp_path, "agent_type: hosted\n")
    (project / "autopilot").mkdir()
    (project / "autopilot" / "README.md").write_text("# my own notes\n", encoding="utf-8")
    result = _run([str(GENERATOR), "--project", str(project)], tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (project / "autopilot" / "README.md").read_text() == "# my own notes\n"
