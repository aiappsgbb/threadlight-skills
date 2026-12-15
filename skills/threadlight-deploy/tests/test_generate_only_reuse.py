"""v6 item 5: fast first answer by reusing what exists.

`generate_only.py --existing-project / --existing-model-deployment /
--existing-search` (or the same values in SPEC § 11f) makes the generated Bicep
reference the existing Foundry project, model deployment and AI Search service
(`existing`) and add only role assignments on them, instead of creating new
ones. Without reuse inputs the pilot infra is unchanged. The private profile
refuses reuse: hosted-agent network injection is set only when an account is
first created (Learn: agents/how-to/virtual-networks).

Offline only: file contracts and `az bicep build`, no Azure.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from test_generate_only import FIXTURE, GENERATOR, PILOT, _run
from test_generate_only_workspace import _project

SUB = "00000000-0000-0000-0000-000000000000"
PROJECT_ID = (f"/subscriptions/{SUB}/resourceGroups/rg-shared-foundry/providers/"
              "Microsoft.CognitiveServices/accounts/ais-shared/projects/proj-hr")
SEARCH_ID = f"/subscriptions/{SUB}/resourceGroups/rg-shared-search/providers/Microsoft.Search/searchServices/srch-hr"
REUSE = ("--existing-project", PROJECT_ID, "--existing-model-deployment", "gpt-6-luna")


def _copy(tmp_path: Path) -> Path:
    project = tmp_path / "order-returns"
    shutil.copytree(FIXTURE, project)
    return project


def _gen(project: Path, tmp_path: Path, *extra: str) -> subprocess.CompletedProcess:
    return _run([str(GENERATOR), "--project", str(project), *extra], tmp_path)


def _ok(project: Path, tmp_path: Path, *extra: str) -> Path:
    result = _gen(project, tmp_path, *extra)
    assert result.returncode == 0, result.stdout + result.stderr
    return project


def _params(project: Path) -> dict:
    return json.loads((project / "infra" / "main.parameters.json").read_text())["parameters"]


def _block(bicep: str, name: str) -> str:
    match = re.search(rf"^(resource|module) {name} '[^']+'[^\n]*\n(.*?)^\}}", bicep, re.M | re.S)
    assert match, name
    return match.group(0)


def test_without_reuse_inputs_the_pilot_infra_is_unchanged(tmp_path):
    project = _ok(_copy(tmp_path), tmp_path)
    assert (project / "infra" / "main.bicep").read_bytes() == (PILOT / "infra" / "main.bicep").read_bytes()
    assert not any("existing" in name.lower() for name in _params(project))
    assert not (project / "infra" / "modules").exists()
    assert not (project / "hooks" / "reuse-guard.sh").exists()


def test_existing_project_and_deployment_are_referenced_not_created(tmp_path):
    project = _ok(_copy(tmp_path), tmp_path, *REUSE)
    bicep = (project / "infra" / "main.bicep").read_text()
    account, proj = _block(bicep, "account"), _block(bicep, "project")
    assert "existing = {" in account and "scope: resourceGroup(existingSubscriptionId, existingResourceGroup)" in account
    assert "existing = {" in proj and "parent: account" in proj
    assert "existing = {" in _block(bicep, "existingDeployment")
    # Nothing is created or changed in the existing account.
    for created in ("resource modelDeployments", "resource router", "resource groundedPolicy",
                    "customSubDomainName: 'ais-${token}'", "resource deployerFoundryUser"):
        assert created not in bicep, created
    assert "output AZURE_AI_MODEL_DEPLOYMENT_NAME string = existingDeployment.name" in bicep
    assert "output AZURE_AI_FIXED_MODEL_DEPLOYMENT_NAME string = existingDeployment.name" in bicep
    # Role assignments on the existing resources, deployed in their resource group.
    access = _block(bicep, "deployerFoundryAccess")
    assert "modules/existing-foundry-access.bicep" in access
    assert "scope: resourceGroup(existingSubscriptionId, existingResourceGroup)" in access
    assert "accountScope: true" in access
    module = (project / "infra" / "modules" / "existing-foundry-access.bicep").read_text()
    assert module.count("Microsoft.Authorization/roleAssignments") == 2
    assert "scope: project" in module and "scope: account" in module
    assert "53ca6127-db72-4b80-b1b0-d745d6d5456d" in module
    # The new ACR still grants the existing project identity the image pull.
    assert "principalId: project.identity.principalId" in _block(bicep, "projectAcrPull")
    params = _params(project)
    assert params["existingProjectId"] == {"value": f"${{THREADLIGHT_EXISTING_PROJECT_ID={PROJECT_ID}}}"}
    assert params["existingModelDeployment"] == {"value": "${THREADLIGHT_EXISTING_MODEL_DEPLOYMENT=gpt-6-luna}"}
    assert params["reuseDeployerRoles"] == {"value": "${THREADLIGHT_REUSE_DEPLOYER_ROLES=true}"}


def test_reused_resources_survive_azd_down(tmp_path):
    project = _ok(_copy(tmp_path), tmp_path, *REUSE, "--existing-search", SEARCH_ID)
    yaml = pytest.importorskip("yaml")
    hooks = yaml.safe_load((project / "azure.yaml").read_text())["hooks"]
    assert hooks["predown"]["posix"]["run"] == "sh hooks/reuse-guard.sh"
    # The guard runs first, then the Container Apps region hook (live run 15/12, F-24).
    assert hooks["preprovision"]["posix"]["run"] == "sh hooks/reuse-guard.sh && sh hooks/aca-region.sh"
    guard = (project / "hooks" / "reuse-guard.sh").read_text()
    assert "rg-shared-foundry" in guard and "rg-shared-search" in guard and "AZURE_RESOURCE_GROUP" in guard
    rows = (project / "specs" / "deferred-steps.md").read_text()
    assert "Reused Foundry project" in rows and "azd down" in rows


def test_existing_search_gets_role_assignments_and_the_endpoint(tmp_path):
    project = _ok(_copy(tmp_path), tmp_path, "--existing-search", SEARCH_ID)
    bicep = (project / "infra" / "main.bicep").read_text()
    assert "existing = {" in _block(bicep, "search")
    access = _block(bicep, "searchAccess")
    assert "modules/existing-search-access.bicep" in access and "readerPrincipalId: project.identity.principalId" in access
    assert "output AZURE_AI_SEARCH_ENDPOINT string" in bicep
    module = (project / "infra" / "modules" / "existing-search-access.bicep").read_text()
    for role in ("1407120a-92aa-4202-b7e9-c0e197c71c8f", "7ca78c08-252a-4471-8644-bb5ff32d4ba0",
                 "8ebe5a00-799e-43f5-93ac-243d3dce84a7"):
        assert role in module
    # A search-only reuse still creates the Foundry project and its model.
    assert "resource modelDeployments" in bicep and "existing = {" not in _block(bicep, "account")
    assert _params(project)["existingSearchId"] == {"value": f"${{THREADLIGHT_EXISTING_SEARCH_ID={SEARCH_ID}}}"}


def _with_spec_reuse(project: Path) -> Path:
    spec = project / "specs" / "SPEC.md"
    spec.write_text(spec.read_text() + (
        "\n## 11f. Deployment Posture\n\n```yaml\ndeployment_posture:\n  deployment_target: demo-sandbox\n"
        f"  existing_foundry_project: {PROJECT_ID}\n  existing_model_deployment: gpt-6-luna\n```\n"))
    return project


def test_a_project_named_in_the_spec_is_reused_by_default_and_can_be_turned_off(tmp_path):
    project = _ok(_with_spec_reuse(_copy(tmp_path)), tmp_path)
    assert "existing = {" in _block((project / "infra" / "main.bicep").read_text(), "account")
    assert "SPEC § 11f" in (project / "specs" / "deferred-steps.md").read_text()
    _ok(project, tmp_path, "--force", "--existing-project", "none")
    assert "existing = {" not in _block((project / "infra" / "main.bicep").read_text(), "account")
    assert not (project / "infra" / "modules" / "existing-foundry-access.bicep").exists()


def test_reused_project_wires_the_chat_workspace_role_on_the_existing_project(tmp_path):
    project = _ok(_project(tmp_path, "web workspace"), tmp_path, *REUSE)
    bicep = (project / "infra" / "main.bicep").read_text()
    assert "assignProjectRole: false" in _block(bicep, "workspace")
    grant = _block(bicep, "workspaceFoundryAccess")
    assert "principalId: workspace.outputs.principalId" in grant
    assert "scope: resourceGroup(existingSubscriptionId, existingResourceGroup)" in grant
    shape = (project / "infra" / "modules" / "workspace.bicep").read_text()
    assert "param assignProjectRole bool = true" in shape


@pytest.mark.parametrize("args,message", [
    (("--profile", "private", *REUSE), "agents/how-to/virtual-networks"),
    (("--profile", "private", "--existing-search", SEARCH_ID), "--profile private"),
    (("--existing-project", PROJECT_ID), "--existing-model-deployment"),
    (("--existing-model-deployment", "gpt-6-luna"), "--existing-project"),
    (("--existing-project", "/subscriptions/x/resourceGroups/rg", "--existing-model-deployment", "m"),
     "resource id"),
    (("--existing-search", "srch-hr"), "resource id"),
])
def test_unsupported_reuse_is_refused_with_the_reason(tmp_path, args, message):
    result = _gen(_copy(tmp_path), tmp_path, *args)
    assert result.returncode == 2, result.stdout + result.stderr
    assert message in result.stderr


def test_pilot_infra_has_no_needless_dependson_chains():
    """Every explicit dependsOn in the pilot serialises writes that conflict (documented)."""
    bicep = (PILOT / "infra" / "main.bicep").read_text()
    found = dict(re.findall(r"^resource (\w+) [^\n]*\n(?:(?!^\}).*\n)*?\s+dependsOn: \[ ([^\]]+) \]", bicep, re.M))
    assert found == {"mcp": "uamiAcrPull", "groundedPolicy": "project",
                     "modelDeployments": "project, groundedPolicy", "router": "modelDeployments"}
    assert "parallel deployment writes on one\n// account conflict" in bicep


@pytest.mark.skipif(shutil.which("az") is None, reason="az CLI (bicep) not installed")
def test_reuse_bicep_builds(tmp_path):
    project = _ok(_project(tmp_path, "web workspace"), tmp_path, *REUSE, "--existing-search", SEARCH_ID)
    out = tmp_path / "main.json"
    result = subprocess.run(["az", "bicep", "build", "--file", str(project / "infra" / "main.bicep"),
                             "--outfile", str(out)], capture_output=True, text=True, timeout=300)
    if result.returncode != 0 and "Unable to" in result.stderr and "bicep" in result.stderr.lower():
        pytest.skip("bicep CLI unavailable offline")
    assert result.returncode == 0, result.stderr
    arm = json.loads(out.read_text())
    resources = arm["resources"].values() if isinstance(arm["resources"], dict) else arm["resources"]
    types = [r["type"] for r in resources if not r.get("existing")]
    assert "Microsoft.CognitiveServices/accounts" not in types
    assert "Microsoft.CognitiveServices/accounts/deployments" not in types
    assert "Microsoft.Search/searchServices" not in types


SKILLS_DIR = PILOT.parents[4].parent


@pytest.mark.parametrize("doc,tokens", [
    ("threadlight-design/SKILL.md", ("existing_foundry_project", "existing_model_deployment", "reused by default")),
    ("threadlight-design/references/speckit-template.md", ("existing_foundry_project", "existing_model_deployment",
                                                          "existing_search_service")),
    ("threadlight-auto/SKILL.md", ("foundry_project:", "--first-answer", "auto-timing.json")),
    ("threadlight-deploy/references/generate-only-mode.md", ("--existing-project", "--existing-model-deployment",
                                                            "--existing-search", "agents/how-to/virtual-networks")),
])
def test_docs_wire_the_reuse_default(doc, tokens):
    text = (SKILLS_DIR / doc).read_text()
    for token in tokens:
        assert token in text, (doc, token)


def test_selfcheck_allows_only_the_declared_reuse_subscription(tmp_path):
    from test_generate_only import SELFCHECK
    project = _ok(_with_spec_reuse(_copy(tmp_path)), tmp_path, "--existing-search", SEARCH_ID)
    report = tmp_path / "selfcheck.json"
    _run([str(SELFCHECK), "--project", str(project), "--report", str(report), "--skip-docker", "--skip-bicep"],
         tmp_path)
    scan = next(c for c in json.loads(report.read_text())["checks"] if c["name"] == "secret-scan")
    assert scan["status"] == "pass", scan
    (project / "specs" / "notes.md").write_text("subscription 11111111-2222-3333-4444-555555555555\n")
    _run([str(SELFCHECK), "--project", str(project), "--report", str(report), "--skip-docker", "--skip-bicep"],
         tmp_path)
    scan = next(c for c in json.loads(report.read_text())["checks"] if c["name"] == "secret-scan")
    assert scan["status"] == "fail" and "notes.md" in scan["detail"]
