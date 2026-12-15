"""Gap review A5 (2026-12, decision D3): the chat workspace follows SPEC § 8.

generate-only copies threadlight-workspace-ui's runnable `chat` shape (FastAPI
proxy + static UI + hashed lock with aiohttp) only when SPEC § 8 declares a web
channel, or as the declared default when SPEC § 11f sets `deployment_target:
demo-sandbox` and § 8 declares no channel (v6 item 1). Voice keeps the Hosted Voice front-end, Teams/Microsoft 365 or API-only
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


def _project(tmp_path: Path, channel: str | None, shape: str | None = None, target: str | None = None) -> Path:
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
    if target is not None:
        text += ("\n## 11f. Deployment Posture\n\n```yaml\ndeployment_posture:\n"
                 f"  deployment_target: {target}\n  source: inferred\n```\n")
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


def _demo_section(project: Path) -> str:
    deploy = (project / "DEPLOY.md").read_text(encoding="utf-8")
    assert "## How to demo it" in deploy
    return deploy.split("## How to demo it", 1)[1].split("\n## ", 1)[0]


def test_demo_sandbox_without_a_channel_gets_the_declared_default_chat(tmp_path):
    """v6 item 1: one-sentence demo brief -> demo link, with the web channel as a changeable default."""
    project = _generate(_project(tmp_path, None, target="demo-sandbox"), tmp_path)
    for rel in WORKSPACE_FILES:
        assert (project / rel).is_file(), rel
    assert "workspace" in _services(project)
    deferred = (project / "specs" / "deferred-steps.md").read_text()
    assert "declared default" in deferred and "deployment_target: demo-sandbox" in deferred
    demo = _demo_section(project)
    question = json.loads((project / "src/workspace/static/config.json").read_text())["starters"][0]
    for marker in ("WORKSPACE_FQDN", "THREADLIGHT_WORKSPACE_ALLOWED_CIDRS", "laptop", "/32", "MCP_MIN_REPLICAS 1",
                   question, "sources"):
        assert marker in demo, marker
    assert "Entra" not in demo  # D5: the IP allow-list stays the demo default, no sign-in added here


def test_web_channel_deploy_md_says_how_to_demo_it(tmp_path):
    project = _generate(_project(tmp_path, "web chat page for HR"), tmp_path)
    assert "WORKSPACE_FQDN" in _demo_section(project)


def test_private_demo_is_opened_from_inside_the_vnet(tmp_path):
    project = _generate(_project(tmp_path, None, target="demo-sandbox"), tmp_path, "--profile", "private")
    demo = _demo_section(project)
    assert "demo_access_path" in demo and "THREADLIGHT_WORKSPACE_ALLOWED_CIDRS" not in demo


@pytest.mark.parametrize("channel,shape,target", [
    ("phone call (voice)", None, "demo-sandbox"),
    ("Microsoft Teams (Adaptive Card)", None, "demo-sandbox"),
    ("email to the HR mailbox", None, "demo-sandbox"),
    ("REST API called by the HR portal backend", None, "demo-sandbox"),
    (None, "none", "demo-sandbox"),
    (None, None, "customer-pilot"),
    (None, None, "production-bound"),
])
def test_demo_default_never_overrides_a_declared_choice(tmp_path, channel, shape, target):
    """D3: the workspace is never mandatory; a declared channel or § 8b none wins over the demo default."""
    project = _generate(_project(tmp_path, channel, shape=shape, target=target), tmp_path)
    assert not (project / "src" / "workspace").exists()
    assert "workspace" not in _services(project)
    assert "## How to demo it" not in (project / "DEPLOY.md").read_text()


@pytest.mark.parametrize("doc", [
    SKILLS / "threadlight-deploy" / "SKILL.md",
    SKILLS / "threadlight-workspace-ui" / "SKILL.md",
    CHAT / "README.md",
    SKILLS / "threadlight-workspace-ui" / "references" / "shapes" / "README.md",
])
def test_docs_state_the_demo_sandbox_default(doc):
    text = re.sub(r"\s+", " ", doc.read_text(encoding="utf-8"))
    assert "deployment_target: demo-sandbox" in text and "declared default" in text, doc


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


def _dockerignore_excludes(rules: list[str], rel: str) -> bool:
    """Docker semantics: last matching rule wins; a rule on a parent directory covers its files."""
    def regex(pattern: str) -> re.Pattern:
        out = ""
        i = 0
        while i < len(pattern):
            if pattern.startswith("**/", i):
                out, i = out + "(?:.*/)?", i + 3
            elif pattern.startswith("**", i):
                out, i = out + ".*", i + 2
            elif pattern[i] == "*":
                out, i = out + "[^/]*", i + 1
            else:
                out, i = out + re.escape(pattern[i]), i + 1
        return re.compile(out + r"\Z")

    parts = rel.split("/")
    candidates = ["/".join(parts[:n]) for n in range(1, len(parts) + 1)]
    excluded = False
    for rule in rules:
        negate = rule.startswith("!")
        if any(regex(rule.lstrip("!")).match(c) for c in candidates):
            excluded = not negate
    return excluded


@pytest.mark.parametrize("profile", ["fast-poc", "private"])
def test_root_dockerignore_keeps_every_file_the_workspace_and_mcp_images_copy(tmp_path, profile):
    """Live run 15/12 B4: the root allowlist dropped src/workspace/, so the workspace build failed."""
    project = _generate(_project(tmp_path, None, target="demo-sandbox"), tmp_path, "--profile", profile)
    rules = [line.strip() for line in (project / ".dockerignore").read_text().splitlines()
             if line.strip() and not line.startswith("#")]
    for dockerfile in ("src/workspace/Dockerfile", "src/mcp/Dockerfile"):
        for source in re.findall(r"^COPY\s+(?!--)(\S+)\s", (project / dockerfile).read_text(), re.M):
            path = project / source.rstrip("/")
            # A directory COPY needs its code and data, not the Dockerfile that sits beside it.
            files = ([p for p in path.rglob("*") if p.is_file() and p.name != "Dockerfile"
                      and "__pycache__" not in p.parts] if path.is_dir() else [path])
            assert files, (dockerfile, source)
            for file in files:
                rel = file.relative_to(project).as_posix()
                assert not _dockerignore_excludes(rules, rel), (dockerfile, rel)
    assert _dockerignore_excludes(rules, ".venv/lib/x.py") and _dockerignore_excludes(rules, "src/agent/container.py")


@pytest.mark.skipif(shutil.which("az") is None, reason="az CLI (bicep) not installed")
@pytest.mark.parametrize("profile", ["fast-poc", "private"])
def test_extra_tags_reach_every_resource_and_the_resource_group(tmp_path, profile):
    """Live run 15/12: arms hand-added project/review-by tags; THREADLIGHT_EXTRA_TAGS="k=v k2=v2" does it."""
    project = _generate(_project(tmp_path, None, target="demo-sandbox"), tmp_path, "--profile", profile)
    params = json.loads((project / "infra" / "main.parameters.json").read_text())["parameters"]
    assert params["extraTags"] == {"value": "${THREADLIGHT_EXTRA_TAGS=}"}
    bicep = (project / "infra" / "main.bicep").read_text()
    assert "param extraTags string = ''" in bicep
    for line in re.findall(r"^\s*tags:.*$", bicep, re.M):
        assert "allTags" in line, line
    for module in (project / "infra" / "modules").glob("*.bicep"):
        for line in re.findall(r"^\s*tags:.*$", module.read_text(), re.M):
            assert re.search(r"\btags\b", line.split(":", 1)[1]), (module.name, line)
    out = tmp_path / "main.json"
    result = subprocess.run(["az", "bicep", "build", "--file", str(project / "infra" / "main.bicep"),
                             "--outfile", str(out)], capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, result.stderr
    template = json.loads(out.read_text())
    assert "parameters('extraTags')" in json.dumps(template["variables"])
    resources = template["resources"]
    resources = resources.values() if isinstance(resources, dict) else resources
    rg_tags = [r for r in resources if r["type"] == "Microsoft.Resources/tags"]
    assert len(rg_tags) == 1 and "extraTagObject" in json.dumps(rg_tags[0])
    assert "azd env set THREADLIGHT_EXTRA_TAGS" in (project / "DEPLOY.md").read_text()
