"""Live run 15/12 (2.90.0): the Container Apps region fallback (F-24) for every profile.

Every arm lost 30-80 minutes on swedencentral: the create failed with
ManagedEnvironmentCapacityHeavyUsageError, or it was accepted and the
environment then stayed `Updating`. The Fast-PoC profile had no ACA_LOCATION,
so the arms moved the whole pilot by hand. The shared `hooks/aca-region.sh`
now runs before every provision in both profiles and also treats an
environment stuck in a non-terminal state beyond THREADLIGHT_ACA_STUCK_MINUTES
as a capacity signal. Offline only: `az`/`azd` are stubs, Bicep is built locally.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from test_generate_only import PILOT
from test_generate_only_workspace import _generate, _project, _services
from test_private_profile import _AZ_STUB, _OFFERED, _spec

HOOK = PILOT / "infra-private" / "hooks" / "aca-region.sh"


def _ago(minutes: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _stuck(minutes: int, state: str = "Updating") -> dict:
    return {"envs": [{"name": "cae-tok", "location": "swedencentral", "provisioningState": state,
                      "changedTime": _ago(minutes), "createdTime": _ago(minutes)}],
            "offered": _OFFERED}


def _hook(tmp_path: Path, stub: dict, *, target: str | None = "demo-sandbox", residency: str | None = "`EU`",
          **env: str):
    project = tmp_path / "proj"
    (project / "specs").mkdir(parents=True)
    (project / "specs" / "SPEC.md").write_text(_spec(target, residency))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "az").write_text(_AZ_STUB)
    (bin_dir / "azd").write_text('#!/bin/sh\necho "$@" >> "$AZD_LOG"\n')
    for tool in ("az", "azd"):
        (bin_dir / tool).chmod(0o755)
    (tmp_path / "stub.json").write_text(json.dumps(stub))
    run_env = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(tmp_path),
               "AZURE_LOCATION": "swedencentral", "AZURE_RESOURCE_GROUP": "rg-pilot", "AZURE_ENV_NAME": "dev",
               "AZ_STUB_JSON": str(tmp_path / "stub.json"), "AZ_STUB_LOG": str(tmp_path / "az.log"),
               "AZD_LOG": str(tmp_path / "azd.log"), **env}
    result = subprocess.run(["sh", str(HOOK)], cwd=project, env=run_env, capture_output=True, text=True, timeout=60)
    azd = (tmp_path / "azd.log").read_text().splitlines() if (tmp_path / "azd.log").is_file() else []
    return result, [line for line in azd if line.startswith("env set ACA_LOCATION")], project


def test_an_environment_stuck_updating_moves_a_demo_within_its_residency(tmp_path):
    result, aca, project = _hook(tmp_path, _stuck(29))
    assert result.returncode == 0, result.stderr
    assert aca == ["env set ACA_LOCATION germanywestcentral"]
    assert "stuck in Updating" in (project / "specs" / "region-decisions.md").read_text()
    events = json.loads((project / ".threadlight" / "auto-state.json").read_text())["recovery_events"]
    assert events[-1]["signature"].startswith("F-24") and events[-1]["new_region"] == "germanywestcentral"
    assert events[-1]["residency"] == "EU" and events[-1]["deployment_target"] == "demo-sandbox"


def test_a_young_environment_still_creating_is_not_moved(tmp_path):
    result, aca, _ = _hook(tmp_path, _stuck(4))
    assert result.returncode == 0, result.stderr
    assert aca == []


def test_the_stuck_bound_can_be_changed(tmp_path):
    result, aca, _ = _hook(tmp_path, _stuck(4), THREADLIGHT_ACA_STUCK_MINUTES="3")
    assert result.returncode == 0 and aca == ["env set ACA_LOCATION germanywestcentral"]


def test_production_bound_stops_on_a_stuck_environment(tmp_path):
    result, aca, _ = _hook(tmp_path, _stuck(29), target="production-bound")
    assert result.returncode == 1 and aca == []
    assert "stuck in Updating" in result.stderr and "not automatic" in result.stderr


@pytest.mark.skipif(shutil.which("az") is None, reason="az CLI (bicep) not installed")
def test_fast_poc_pilot_gets_the_aca_region_hook_and_parameter(tmp_path):
    project = _generate(_project(tmp_path, None, target="demo-sandbox"), tmp_path)
    assert (project / "hooks" / "aca-region.sh").read_bytes() == HOOK.read_bytes()
    import yaml
    hooks = yaml.safe_load((project / "azure.yaml").read_text())["hooks"]
    assert hooks["preprovision"]["posix"]["run"] == "sh hooks/aca-region.sh"
    assert "mcp" in _services(project)
    params = json.loads((project / "infra" / "main.parameters.json").read_text())["parameters"]
    assert params["acaLocation"] == {"value": "${ACA_LOCATION=}"}
    bicep = (project / "infra" / "main.bicep").read_text()
    assert "param acaLocation string = ''" in bicep and "location: caeLocation" in bicep
    out = tmp_path / "main.json"
    result = subprocess.run(["az", "bicep", "build", "--file", str(project / "infra" / "main.bicep"),
                             "--outfile", str(out)], capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, result.stderr
    assert "Learn: https://learn.microsoft.com/azure/container-apps/troubleshoot-environment-capacity" in \
        (project / "DEPLOY.md").read_text()
