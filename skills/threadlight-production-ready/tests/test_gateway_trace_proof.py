"""v6 item 9: a mandatory model gateway is proven after deploy (NET-502).

A correlated trace agent -> gateway -> model under one operation id is the
proof. ``scripts/collect_gateway_trace.py`` turns App Insights KQL rows into
``evidence/gateway-trace.json`` (run live after deploy; here only on fixture
rows), and production-ready reads it: correlated -> pass; gateway declared
mandatory (SPEC § 11b hub with model traffic, or a private-profile model
gateway) and the proof missing or uncorrelated -> must-fix; otherwise
not-verified. Offline: fixture traces, no Azure.
"""
from __future__ import annotations

import json
import subprocess
import sys
import types
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
import collect_gateway_trace as cgt  # noqa: E402
import production_ready as pr  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures" / "gateway-trace"
OP = "4bf92f3577b34da6a3ce929d0e0e4736"
HUB_SPEC = ("## 11b. AI Governance Hub Posture\n\n```yaml\ngovernance_hub:\n  required: yes\n"
            "  model_traffic_via_hub: {traffic}\n```\n\n## 12. Deployment\n")


def _collect(name: str, tmp_path: Path) -> Path:
    out = tmp_path / "evidence" / "gateway-trace.json"
    rc = cgt.main(["--from-kql", str(FIXTURES / name), "--operation-id", OP, "--agent-role", "returns-agent",
                   "--out", str(out)])
    assert rc in (0, 1)
    return out


def _ctx(tmp_path: Path, spec: str = "", posture: str = "", azd_env: dict | None = None):
    if posture:
        (tmp_path / "specs").mkdir(exist_ok=True)
        (tmp_path / "specs" / "deployment-posture.md").write_text(posture, encoding="utf-8")
    return types.SimpleNamespace(root=tmp_path, spec_text=spec, spec_11b=pr._scan_spec_section_11b(spec),
                                 azd_env=azd_env or {})


def test_collector_classifies_a_correlated_trace(tmp_path):
    data = json.loads(_collect("kql-correlated.json", tmp_path).read_text())
    assert data["schema"] == "threadlight-gateway-trace/v1" and data["operation_id"] == OP
    assert data["correlated"] is True
    assert {h["role"] for h in data["hops"]} == {"agent", "gateway", "model"}
    assert all(h["operation_id"] == OP for h in data["hops"])


def test_collector_exits_1_when_the_trace_is_not_correlated(tmp_path):
    out = tmp_path / "evidence" / "gateway-trace.json"
    rc = cgt.main(["--from-kql", str(FIXTURES / "kql-uncorrelated.json"), "--operation-id", OP,
                   "--agent-role", "returns-agent", "--out", str(out)])
    assert rc == 1
    data = json.loads(out.read_text())
    assert data["correlated"] is False and "gateway" in " ".join(data["missing"])


def test_correlated_trace_passes(tmp_path):
    _collect("kql-correlated.json", tmp_path)
    f = pr._net502_gateway_trace(_ctx(tmp_path, HUB_SPEC.format(traffic="yes")))
    assert f.status == "pass" and OP in f.detail


@pytest.mark.parametrize("fixture", ["kql-uncorrelated.json", "kql-no-gateway.json", None])
def test_mandatory_gateway_without_correlated_proof_is_must_fix(tmp_path, fixture):
    if fixture:
        _collect(fixture, tmp_path)
    f = pr._net502_gateway_trace(_ctx(tmp_path, HUB_SPEC.format(traffic="null")))
    assert f.status == "must-fix"
    assert "collect_gateway_trace.py" in f.detail


def test_private_profile_model_gateway_is_mandatory(tmp_path):
    f = pr._net502_gateway_trace(_ctx(tmp_path, posture="profile: private\nmodel_gateway: apim\n"))
    assert f.status == "must-fix"
    f = pr._net502_gateway_trace(_ctx(tmp_path / "x", azd_env={"THREADLIGHT_MODEL_GATEWAY": "external"}))
    assert f.status == "must-fix"


def test_not_mandatory_and_no_proof_is_not_verified(tmp_path):
    f = pr._net502_gateway_trace(_ctx(tmp_path, HUB_SPEC.format(traffic="false")))
    assert f.status == "not-verified"
    f = pr._net502_gateway_trace(_ctx(tmp_path / "plain"))
    assert f.status == "not-verified"


def test_a_tampered_correlated_flag_is_recomputed(tmp_path):
    out = _collect("kql-uncorrelated.json", tmp_path)
    data = json.loads(out.read_text())
    data["correlated"] = True
    out.write_text(json.dumps(data))
    assert pr._net502_gateway_trace(_ctx(tmp_path, HUB_SPEC.format(traffic="yes"))).status == "must-fix"


def test_collector_builds_the_kql_and_az_command_without_running_it(tmp_path):
    cmd = cgt.az_command(["appi-agent", "appi-hub"], OP)
    assert cmd[:5] == ["az", "monitor", "app-insights", "query", "--app"]
    query = cmd[cmd.index("--analytics-query") + 1]
    assert f'operation_Id == "{OP}"' in query and "app('appi-hub').requests" in query
    with pytest.raises(SystemExit):
        cgt.main(["--operation-id", "not-a-trace-id", "--app", "x", "--agent-role", "a"])


def test_collector_cli_runs_offline(tmp_path):
    out = tmp_path / "trace.json"
    done = subprocess.run([sys.executable, str(SKILL / "scripts" / "collect_gateway_trace.py"), "--from-kql",
                           str(FIXTURES / "kql-correlated.json"), "--operation-id", OP, "--agent-role",
                           "returns-agent", "--out", str(out)], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert json.loads(out.read_text())["correlated"] is True


# Live run 15/12: the proof was never run in the Citadel arm. The agent needs the trace id
# and the App Insights inputs without a manual hunt.

def test_collector_finds_the_latest_agent_operation_and_the_apps_from_azd(tmp_path, monkeypatch):
    calls = []
    azd = {"APPLICATIONINSIGHTS_RESOURCE_ID": "/subscriptions/s/resourceGroups/rg/providers/microsoft.insights/components/appi-agent",
           "THREADLIGHT_GATEWAY_APPINSIGHTS": "/subscriptions/h/resourceGroups/rg-hub/providers/microsoft.insights/components/appi-hub",
           "THREADLIGHT_AGENT_ROLE": "returns-agent"}
    saved = json.loads((FIXTURES / "kql-correlated.json").read_text())

    def fake(cmd, **_):
        calls.append(cmd)
        if cmd[:3] == ["azd", "env", "get-values"]:
            return types.SimpleNamespace(returncode=0, stdout=json.dumps(azd), stderr="")
        query = cmd[cmd.index("--analytics-query") + 1]
        if "top 1 by timestamp" in query:
            assert "returns-agent" in query
            latest = {"tables": [{"columns": [{"name": "operation_Id"}], "rows": [[OP]]}]}
            return types.SimpleNamespace(returncode=0, stdout=json.dumps(latest), stderr="")
        assert "appi-hub" in query and "appi-agent" in query
        return types.SimpleNamespace(returncode=0, stdout=json.dumps(saved), stderr="")

    monkeypatch.setattr(cgt.subprocess, "run", fake)
    out = tmp_path / "evidence" / "gateway-trace.json"
    assert cgt.main(["--from-azd", "--latest", "--out", str(out)]) == 0
    data = json.loads(out.read_text())
    assert data["operation_id"] == OP and data["correlated"] is True


def test_collector_without_an_agent_role_lists_the_roles_to_choose_from(tmp_path, monkeypatch, capsys):
    roles = {"tables": [{"columns": [{"name": "cloud_RoleName"}, {"name": "n"}],
                         "rows": [["returns-agent", 12], ["apim-hub", 40]]}]}
    monkeypatch.setattr(cgt.subprocess, "run", lambda cmd, **_: types.SimpleNamespace(
        returncode=0, stdout=json.dumps(roles), stderr=""))
    assert cgt.main(["--app", "appi-agent", "--list-roles"]) == 0
    out = capsys.readouterr().out
    assert "returns-agent" in out and "apim-hub" in out
