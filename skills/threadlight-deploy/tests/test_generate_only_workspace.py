"""Gap review A5 (2026-12, decision D3): the chat workspace follows SPEC § 8.

generate-only copies threadlight-workspace-ui's runnable `chat` shape (FastAPI
proxy + static UI + hashed lock with aiohttp) only when SPEC § 8 declares a web
channel. Voice keeps the Hosted Voice front-end, Teams/Microsoft 365 or API-only
get no workspace, and the workspace is never mandatory. Offline only: Bicep build
and file contracts, no Azure.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from test_generate_only import FIXTURE, GENERATOR, SKILLS, _run

CHAT = SKILLS / "threadlight-workspace-ui" / "references" / "shapes" / "chat"
WORKSPACE_FILES = ("src/workspace/app.py", "src/workspace/static/index.html", "src/workspace/static/app.js",
                   "src/workspace/static/app.css", "src/workspace/static/config.json",
                   "src/workspace/requirements.txt", "src/workspace/requirements.lock", "src/workspace/Dockerfile",
                   "infra/modules/workspace.bicep")


def _project(tmp_path: Path, channel: str | None, shape: str | None = None) -> Path:
    project = tmp_path / "order-returns"
    shutil.copytree(FIXTURE, project)
    spec = project / "specs" / "SPEC.md"
    text = spec.read_text(encoding="utf-8")
    section = ""
    if channel is not None:
        section = ("## 8. Human Interaction Points\n\n### Returns question\n- **Trigger**: an agent asks\n"
                   "- **Actor**: returns agent\n"
                   f"- **Channel**: {channel}\n- **Action gate**: `audit-view`\n\n---\n\n")
    if shape is not None:
        section += f"## 8b. Human Interaction (Workspace UX)\n\n- **Workspace shape**: `{shape}`\n\n---\n\n"
    spec.write_text(text.replace("## 9. Success Criteria", section + "## 9. Success Criteria", 1), encoding="utf-8")
    return project


def _generate(project: Path, tmp_path: Path, *extra: str) -> Path:
    result = _run([str(GENERATOR), "--project", str(project), *extra], tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    return project


def _services(project: Path) -> dict:
    yaml = pytest.importorskip("yaml")
    return yaml.safe_load((project / "azure.yaml").read_text(encoding="utf-8"))["services"]


def test_web_channel_generates_the_chat_workspace(tmp_path):
    project = _generate(_project(tmp_path, "web workspace (chat page) for the returns team"), tmp_path)
    for rel in WORKSPACE_FILES:
        assert (project / rel).is_file(), rel
    assert (project / "src/workspace/app.py").read_bytes() == (CHAT / "app.py").read_bytes()
    assert "aiohttp==" in (project / "src/workspace/requirements.txt").read_text()
    service = _services(project)["workspace"]
    assert service["host"] == "containerapp" and service["docker"]["path"] == "src/workspace/Dockerfile"
    assert service["docker"]["remoteBuild"] is True
    assert service["resourceName"] == "${WORKSPACE_CONTAINER_APP_NAME}"
    bicep = (project / "infra" / "main.bicep").read_text()
    assert "module workspace 'modules/workspace.bicep'" in bicep and "output WORKSPACE_FQDN" in bicep
    params = json.loads((project / "infra" / "main.parameters.json").read_text())["parameters"]
    assert params["workspaceAllowedCidrs"] == {"value": "${THREADLIGHT_WORKSPACE_ALLOWED_CIDRS=}"}
    config = json.loads((project / "src/workspace/static/config.json").read_text())
    assert config["starters"] and config["title"]
    deferred = (project / "specs" / "deferred-steps.md").read_text()
    assert "Chat workspace" in deferred and "THREADLIGHT_WORKSPACE_ALLOWED_CIDRS" in deferred
    assert "azd deploy workspace" in (project / "DEPLOY.md").read_text()


@pytest.mark.parametrize("channel", [None, "Microsoft Teams (Adaptive Card)", "Microsoft 365 Copilot chat",
                                     "phone call (voice)", "REST API called by the order system",
                                     "webhook from the returns portal backend"])
def test_non_web_channels_get_no_workspace(tmp_path, channel):
    project = _generate(_project(tmp_path, channel), tmp_path)
    assert not (project / "src" / "workspace").exists()
    assert not (project / "infra" / "modules" / "workspace.bicep").exists()
    assert "workspace" not in _services(project)
    assert "module workspace" not in (project / "infra" / "main.bicep").read_text()


def test_workspace_shape_none_wins_over_a_web_channel(tmp_path):
    project = _generate(_project(tmp_path, "web page", shape="none"), tmp_path)
    assert not (project / "src" / "workspace").exists()


def test_existing_workspace_is_never_overwritten(tmp_path):
    project = _project(tmp_path, "web workspace")
    own = project / "src" / "workspace" / "app.py"
    own.parent.mkdir(parents=True)
    own.write_text("# hand-built workspace\n")
    _generate(project, tmp_path, "--force")
    assert own.read_text() == "# hand-built workspace\n"
    assert not (project / "src/workspace/static/index.html").exists()
    assert "kept unchanged" in (project / "specs" / "deferred-steps.md").read_text()


@pytest.mark.skipif(shutil.which("az") is None, reason="az CLI (bicep) not installed")
@pytest.mark.parametrize("profile", ["fast-poc", "private"])
def test_workspace_bicep_builds(tmp_path, profile):
    project = _generate(_project(tmp_path, "web workspace"), tmp_path, "--profile", profile)
    out = tmp_path / "main.json"
    result = subprocess.run(["az", "bicep", "build", "--file", str(project / "infra" / "main.bicep"),
                             "--outfile", str(out)], capture_output=True, text=True, timeout=300)
    if result.returncode != 0 and "Unable to" in result.stderr and "bicep" in result.stderr.lower():
        pytest.skip("bicep CLI unavailable offline")
    assert result.returncode == 0, result.stderr
    template = json.loads(out.read_text())
    assert "workspace" in json.dumps(template["resources"])
    bicep = (project / "infra" / "main.bicep").read_text()
    internal = re.search(r"internalEnvironment: (true|false)", bicep).group(1)
    assert internal == ("true" if profile == "private" else "false")
