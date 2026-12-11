"""Generated-artifact defects found by the live2 E2E (official skills + Threadlight).

D1 GHCP Dockerfile must COPY/CMD the real entrypoint (container.py) from an MCR base.
D2 Generated MCP server: no ``parents[2]`` path walk, ``getenv() or default``, ``mcp<2``.
D3 Pilot Bicep must create Foundry account+project with identity, model, tags and
   role assignments by GUID (role *names* such as "Azure AI User" do not resolve in az 2.86).
D4 azure.yaml must use remote ACR builds; a .dockerignore must ship with the build context.
D5 Platform steps (model deploy, hosted-agent create/run, eval) delegate to microsoft-foundry.
"""
import hashlib
import json
import re
from pathlib import Path

from deploy_skill_corpus import read_corpus

ROOT = Path(__file__).resolve().parents[3]
REFS = ROOT / "skills/threadlight-deploy/references/hosted-agent/ghcp/references"
PILOT = REFS / "pilot"
DEPLOY_SKILL = ROOT / "skills/threadlight-deploy/SKILL.md"
MCP_SKILL = ROOT / "skills/threadlight-mcp-aca/SKILL.md"
AUTO_SKILL = ROOT / "skills/threadlight-auto/SKILL.md"
MAF_DOCKERFILE = ROOT / "skills/threadlight-deploy/references/hosted-agent/maf/references/docker/Dockerfile"
FOUNDRY_USER = "53ca6127-db72-4b80-b1b0-d745d6d5456d"
OPENAI_USER = "5e0bd9bd-7b93-4f28-af87-19fc36ad61bd"  # Cognitive Services OpenAI User


def read(path):
    return path.read_text(encoding="utf-8")


def from_lines(text):
    return [line.split()[1] for line in text.splitlines() if line.startswith("FROM ")]


def test_ghcp_dockerfile_uses_mcr_and_existing_entrypoint():
    text = read(REFS / "Dockerfile")
    assert all(img.startswith("mcr.microsoft.com/") for img in from_lines(text)), from_lines(text)
    assert 'CMD ["python", "container.py"]' in text
    assert (REFS / "container.py").exists()
    # skills/ and copilot-instructions.md are optional for container.py, so the
    # build must not COPY them by name; the entrypoint must still fail fast.
    assert not re.search(r"^COPY .*(skills/|copilot-instructions\.md)", text, re.M)
    assert re.search(r"^RUN test -f container\.py", text, re.M)


def test_dockerignore_ships_with_ghcp_and_pilot():
    ghcp = read(REFS / "dockerignore")
    assert ".env" in ghcp and "__pycache__" in ghcp
    pilot = read(PILOT / "dockerignore").splitlines()
    assert "*" in pilot, "repo-root build context must be an allowlist (ACR tar limit)"
    assert any(l.startswith("!src/mcp") for l in pilot)


def test_maf_and_mcp_aca_dockerfiles_use_mcr_base():
    assert all(i.startswith("mcr.microsoft.com/") for i in from_lines(read(MAF_DOCKERFILE)))
    mcp = read(MCP_SKILL)
    assert "FROM python:" not in mcp
    assert "FROM mcr.microsoft.com/oryx/python:3.12" in mcp


def test_pilot_mcp_server_has_no_path_walk_and_lazy_defaults():
    server = read(PILOT / "mcp/server.py")
    code = "\n".join(l for l in server.splitlines() if not l.lstrip().startswith("#"))
    assert "parents[" not in code
    assert not re.search(r"getenv\([^)]*,", code), "use getenv(X) or default, never eager getenv(X, default)"
    assert "SAMPLE_DATA_DIR" in code
    assert "tool=" in code, "server-side tool log lines prove the business case"


def test_mcp_dependency_is_upper_bounded_everywhere():
    pattern = re.compile(r"mcp>=1\.10(?![\d.]*,<2)")
    for path, text in ((PILOT / "mcp/Dockerfile", read(PILOT / "mcp/Dockerfile")),
                       (DEPLOY_SKILL, read_corpus()), (MCP_SKILL, read(MCP_SKILL))):
        assert not pattern.search(text), f"{path}: pin mcp<2 (mcp 2.x removes mcp.server.fastmcp)"
    dockerfile = read(PILOT / "mcp/Dockerfile")
    assert "--require-hashes -r requirements.lock" in dockerfile
    lock = read(PILOT / "mcp/requirements.lock")
    assert re.search(r"^mcp==1\.\d+\.\d+ \\$", lock, re.M), "pilot MCP lock must pin mcp 1.x exactly"


def test_pilot_bicep_is_complete_and_uses_role_guids():
    bicep = read(PILOT / "infra/main.bicep")
    for needle in (
        "Microsoft.CognitiveServices/accounts@",
        "Microsoft.CognitiveServices/accounts/projects@",
        "Microsoft.CognitiveServices/accounts/deployments@",
        "SystemAssigned",
        "param tags object",
        FOUNDRY_USER,
    ):
        assert needle in bicep, needle
    code = "\n".join(l.split("//")[0] for l in bicep.splitlines())
    assert "Azure AI User" not in code
    # deployer Foundry User at project scope
    block = re.search(r"scope: project\s*\n.*?roleFoundryUser", bicep, re.S)
    assert block, "deployer needs Foundry User at project scope"
    # No personal alias (matched by SHA-256 so the test does not republish it).
    aliases = {"0674a3040cc01c5d6bc47f63af1df72b37a68af626a0866d35b4d9c47597ed77",
        "0f447dc02c09d52bc7c21f49147b37ed1914e136b8493da37ab2f9db07d225a7",
        "f1d654b62242e415e8e2bc42714013e0823eb1772d8112e7bcdf7dbda364e0c5"}
    words = re.findall(r"[a-z0-9]+", bicep.lower())
    assert not {hashlib.sha256(w.encode()).hexdigest() for w in words} & aliases
    params = json.loads(read(PILOT / "infra/main.parameters.json"))
    tags = params["parameters"]["tags"]["value"]
    assert set(tags) >= {"owner", "purpose", "disposable"}
    assert all(v.startswith("${") for v in tags.values()), "tags come from azd env, never hard-coded"


def test_pilot_azure_yaml_remote_builds_and_postdeploy_hook():
    yaml_text = read(PILOT / "azure.yaml")
    assert len(re.findall(r"^\s+remoteBuild: true", yaml_text, re.M)) == 2
    assert "host: azure.ai.agent" in yaml_text and "host: containerapp" in yaml_text
    assert "hooks/postdeploy.sh" in yaml_text
    hook = read(PILOT / "hooks/postdeploy.sh")
    assert OPENAI_USER in hook and "instance_identity" in hook
    assert "--role \"Azure AI User\"" not in hook and "--role 'Azure AI User'" not in hook


def test_deploy_skill_never_assigns_foundry_roles_by_name():
    text = read_corpus()
    offenders = [
        line for line in text.splitlines()
        if "role assignment create" in line and re.search(r"--role ['\"]Azure AI (User|Developer)", line)
    ]
    assert not offenders, offenders
    assert FOUNDRY_USER in text
    assert "references/hosted-agent/ghcp/references/pilot" in text


def test_auto_skill_names_the_real_entrypoint():
    text = read(AUTO_SKILL)
    assert "src/agent/main.py` runs" not in text
    assert "{main.py,container.py" not in text


def test_deploy_skill_delegates_platform_steps_to_microsoft_foundry():
    text = read(DEPLOY_SKILL)
    section = re.search(r"## Platform steps owned by `microsoft-foundry`\n(.*?)\n## ", text, re.S)
    assert section, "explicit delegation section required"
    body = section.group(1)
    for step in ("model deployment", "hosted-agent", "evaluation", "azd ai agent"):
        assert step in body, step
    assert "threadlight-safe-check" in body


def test_pilot_deployer_principal_type_follows_azd_login():
    params = read(PILOT / "infra" / "main.parameters.json")
    assert '"principalType": { "value": "${AZURE_PRINCIPAL_TYPE=User}" }' in params


def test_pilot_postdeploy_publishes_agent_fqdn_for_the_auto_deploy_probe():
    hook = read(PILOT / "hooks" / "postdeploy.sh")
    assert "azd env set AGENT_FQDN" in hook
    assert hook.index('[ -z "$pid" ]') < hook.index("azd env set AGENT_FQDN")


def test_pilot_parameters_map_mcp_image_and_model_capacity():
    """Live P3 kyc C-03/C-07: unmapped params made `azd provision` revert the MCP
    app to the quickstart image and pinned capacity to a 429-prone value."""
    params = json.loads(read(PILOT / "infra/main.parameters.json"))["parameters"]
    assert params["mcpImage"]["value"].startswith("${SERVICE_MCP_IMAGE_NAME=mcr.microsoft.com/")
    capacity = params["modelCapacity"]["value"]
    assert re.fullmatch(r"\$\{AZURE_AI_MODEL_CAPACITY=(\d+)\}", capacity), capacity
    assert int(re.search(r"=(\d+)", capacity).group(1)) >= 300
    bicep = read(PILOT / "infra/main.bicep")
    assert re.search(r"^param modelCapacity int = 300$", bicep, re.M)


def test_pilot_mcp_server_never_writes_logs_to_stdout():
    """Live P3 kyc C-06: print() to stdout corrupts the stdio JSON-RPC stream."""
    text = read(PILOT / "mcp/server.py")
    for call in re.findall(r"print\((.*)\)", text):
        assert "file=sys.stderr" in call, call


def test_pilot_mcp_reads_an_optional_business_cosmos_without_hand_edits():
    """Governed-write kit step 1 used to edit the generated Bicep by hand (live 2026-11-10):
    the design-owned MCP reader needs its identity and the business Cosmos endpoint."""
    bicep = read(PILOT / "infra/main.bicep")
    assert re.search(r"^param returnsCosmosUrl string = ''$", bicep, re.M)
    for needle in ("{ name: 'AZURE_CLIENT_ID', value: uami.properties.clientId }",
                   "{ name: 'RETURNS_COSMOS_URL', value: returnsCosmosUrl }",
                   "{ name: 'RETURNS_COSMOS_DATABASE', value: 'returns' }",
                   "{ name: 'RETURNS_COSMOS_CONTAINER', value: 'returns-cases' }",
                   "empty(returnsCosmosUrl) ? [] :",
                   "output MCP_IDENTITY_PRINCIPAL_ID string = uami.properties.principalId"):
        assert needle in bicep, needle
    params = json.loads(read(PILOT / "infra/main.parameters.json"))["parameters"]
    assert params["returnsCosmosUrl"] == {"value": "${RETURNS_COSMOS_URL=}"}


def test_postdeploy_grants_the_agent_identity_least_privilege_inference_only():
    # Live 2026-11-11 (docs/agent-operations.md "Identity model"): the GHCP BYOK
    # call POST {project}/openai/v1/responses needs only OpenAI/responses/write,
    # and Cognitive Services OpenAI User at ACCOUNT scope was sufficient. Foundry
    # User adds agent management, listkeys and connection listsecrets.
    hook = read(PILOT / "hooks/postdeploy.sh")
    code = "\n".join(l for l in hook.splitlines() if not l.lstrip().startswith("#"))
    assert OPENAI_USER in code
    grant = re.search(r'for scope in ([^;]+); do', code)
    assert grant and "ACCOUNT_SCOPE" in grant.group(1) and "PROJECT_SCOPE" not in grant.group(1)
    assert "--new-session" in hook, "document that a session that already saw a 401 keeps failing"


def _run_postdeploy(tmp_path, gateway):
    import os, subprocess
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(parents=True)
    calls = tmp_path / "az-calls.txt"
    (bin_dir / "azd").write_text(
        "#!/bin/sh\n"
        "case \"$*\" in *'agent show'*) echo '{\"instance_identity\": {\"principal_id\": \"pid-1\"}}';; esac\n")
    (bin_dir / "az").write_text(f"#!/bin/sh\necho \"$*\" >> {calls}\n")
    for f in bin_dir.iterdir():
        f.chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}",
           "AZURE_AI_PROJECT_ID": "/subscriptions/s/resourceGroups/r/providers/Microsoft.CognitiveServices/accounts/a/projects/p",
           "AZURE_AI_PROJECT_ENDPOINT": "https://a.services.ai.azure.com/api/projects/p",
           "THREADLIGHT_AGENT_NAME": "agent-x"}
    if gateway:
        env["THREADLIGHT_MODEL_GATEWAY"] = gateway
    subprocess.run(["sh", str(PILOT / "hooks" / "postdeploy.sh")], env=env, check=True, capture_output=True)
    return [l for l in calls.read_text().splitlines() if "role assignment create" in l]


def test_postdeploy_adds_foundry_user_only_behind_an_external_gateway(tmp_path):
    # Live 2026-11-12: the agent identity calling {project}/openai/v1/responses through a
    # customer's pass-through proxy got 403 with Cognitive Services OpenAI User alone,
    # also in a new session; adding Foundry User at account scope made it 200. The
    # direct route keeps the least-privilege single grant.
    default = _run_postdeploy(tmp_path / "d", None)
    assert len(default) == 1 and OPENAI_USER in default[0]
    external = _run_postdeploy(tmp_path / "e", "external")
    roles = " ".join(external)
    assert OPENAI_USER in roles and FOUNDRY_USER in roles
    assert all("/projects/" not in c for c in external), "account scope only"


def _postdeploy_without_agent(tmp_path, azd_command):
    """postdeploy where `azd ai agent show` finds no agent, triggered by ``azd_command``."""
    import os, subprocess
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(parents=True)
    calls = tmp_path / "calls.txt"
    (bin_dir / "azd").write_text(f"#!/bin/sh\necho \"azd $*\" >> {calls}\nexit 1\n")
    (bin_dir / "az").write_text(f"#!/bin/sh\necho \"az $*\" >> {calls}\n")
    (bin_dir / "sleep").write_text("#!/bin/sh\nexit 0\n")
    for f in bin_dir.iterdir():
        f.chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}",
           "AZURE_AI_PROJECT_ID": "/subscriptions/s/resourceGroups/r/providers/Microsoft.CognitiveServices/accounts/a/projects/p",
           "AZURE_AI_PROJECT_ENDPOINT": "https://a.services.ai.azure.com/api/projects/p",
           "THREADLIGHT_AGENT_NAME": "agent-x", "THREADLIGHT_AZD_COMMAND": azd_command}
    done = subprocess.run(["sh", str(PILOT / "hooks" / "postdeploy.sh")], env=env, capture_output=True, text=True)
    return done, (calls.read_text() if calls.exists() else "")


def test_postdeploy_skips_the_agent_grant_on_a_service_only_deploy(tmp_path):
    # Gap review A8 (2026-12): `azd deploy workspace` ran the project postdeploy hook,
    # which exited 1 with "agent identity ... not found" although the agent was not deployed.
    for command in ("azd deploy workspace", "/usr/local/bin/azd deploy mcp workspace -e dev --no-prompt"):
        done, calls = _postdeploy_without_agent(tmp_path / str(len(command)), command)
        assert done.returncode == 0, done.stderr
        assert "not part of this deploy" in done.stdout + done.stderr
        assert "role assignment" not in calls and "AGENT_FQDN" not in calls


def test_postdeploy_still_fails_when_the_deployed_agent_has_no_identity(tmp_path):
    for i, command in enumerate(("azd deploy", "azd deploy agent-x", "azd deploy --all", "azd up", "")):
        done, _ = _postdeploy_without_agent(tmp_path / f"c{i}", command)
        assert done.returncode == 1 and "agent identity for agent-x not found" in done.stderr, command


# --- #218: router-ready, evidence-gated model configuration ---------------------

ROUTER_SUBSET = (("gpt-6-luna", "2026-09-22"), ("gpt-6.1-terra", "2026-10-26"),
                 ("gpt-6.1-sol", "2026-09-29"))


def _pilot_biceps():
    return {name: read(PILOT / name / "main.bicep") for name in ("infra", "infra-private")}


def test_pilot_bicep_defaults_to_router_subset_with_own_deployments():
    for name, bicep in _pilot_biceps().items():
        assert re.search(r"^param modelStrategy string = 'router-subset'$", bicep, re.M), name
        assert "@allowed([ 'router-subset', 'fixed' ])" in bicep, name
        assert re.search(r"^param modelName string = 'gpt-6-luna'$", bicep, re.M), name
        for model, version in ROUTER_SUBSET:
            assert f"{{ name: '{model}', version: '{version}' }}" in bicep, (name, model)
        assert re.search(r"^param routerMode string = 'balanced'$", bicep, re.M), name
        # Own deployment of every subset model, one at a time, then the router with its subset.
        assert "@batchSize(1)\nresource modelDeployments 'Microsoft.CognitiveServices/accounts/deployments@2025-10-01-preview'" in bicep, name
        assert "resource router 'Microsoft.CognitiveServices/accounts/deployments@2025-10-01-preview' = if (useRouter)" in bicep, name
        assert "routing: {" in bicep and "mode: routerMode" in bicep, name
        assert "ownModels" in bicep, name
        assert "output AZURE_AI_MODEL_DEPLOYMENT_NAME string = useRouter ? router.name : modelName" in bicep, name
        assert "output AZURE_AI_MODEL_WIRE_API string = useRouter ? 'completions' : 'responses'" in bicep, name
        assert "output AZURE_AI_FIXED_MODEL_DEPLOYMENT_NAME string = modelName" in bicep, name
        assert "= 'gpt-5.4-mini'" not in bicep, name


def test_pilot_bicep_compiles_router_and_fixed_shapes(tmp_path):
    import shutil as _sh
    import subprocess
    import pytest
    az = _sh.which("az")
    if not az or subprocess.run([az, "bicep", "version"], capture_output=True).returncode != 0:
        pytest.skip("az bicep not available")
    for name in ("infra", "infra-private"):
        out = tmp_path / f"{name}.json"
        res = subprocess.run([az, "bicep", "build", "--file", str(PILOT / name / "main.bicep"),
                              "--outfile", str(out)], capture_output=True, text=True)
        assert res.returncode == 0, res.stderr
        arm = json.loads(out.read_text())
        res_list = arm["resources"]
        items = res_list.values() if isinstance(res_list, dict) else res_list
        router = [r for r in items if r.get("type") == "Microsoft.CognitiveServices/accounts/deployments"
                  and "routing" in json.dumps(r.get("properties", {}))]
        assert router and "condition" in router[0], name
        assert arm["parameters"]["modelStrategy"]["defaultValue"] == "router-subset"


def test_pilot_passes_model_wire_api_to_the_agent():
    azure = read(PILOT / "azure.yaml")
    assert "- name: AZURE_AI_MODEL_WIRE_API\n        value: ${AZURE_AI_MODEL_WIRE_API}" in azure
    container = read(REFS / "container.py")
    assert 'wire_api=_wire_api()' in container
    assert 'os.getenv("AZURE_AI_MODEL_WIRE_API"' in container


def test_pilot_parameters_let_the_evidence_gate_switch_strategy_and_model():
    for name in ("infra", "infra-private"):
        params = json.loads(read(PILOT / name / "main.parameters.json"))["parameters"]
        assert params["modelStrategy"]["value"] == "${AZURE_AI_MODEL_STRATEGY=router-subset}", name
        assert params["modelName"]["value"] == "${AZURE_AI_MODEL_NAME=gpt-6-luna}", name
        assert params["modelVersion"]["value"] == "${AZURE_AI_MODEL_VERSION=2026-09-22}", name
        assert params["routerCapacity"]["value"] == "${AZURE_AI_ROUTER_CAPACITY=300}", name


def test_pilot_bicep_dedupes_own_deployments_by_model_name():
    # Same model with a different version must not declare two deployments
    # with one name (ARM rejects duplicate resources).
    for name, bicep in _pilot_biceps().items():
        assert "contains(map(routerSubset, m => m.name), modelName)" in bicep, name
        assert "union(routerSubset, [ fixedModel ])" not in bicep, name


def test_pilot_parameters_map_model_sku():
    for name in ("infra", "infra-private"):
        params = json.loads(read(PILOT / name / "main.parameters.json"))["parameters"]
        assert params["modelSku"]["value"] == "${AZURE_AI_MODEL_SKU=GlobalStandard}", name


def test_citadel_handoff_follows_the_copilot_sdk_model_route():
    # Gap review A1 (lot L2): a Copilot SDK hosted agent calls its model endpoint directly,
    # so the Option B Foundry connection is never resolved; the handoff must not impose it.
    from deploy_skill_corpus import read_reference
    text = read_reference("citadel-handoff.md")
    step3 = text[text.index("3. threadlight-citadel-spoke produces"):text.index("4. Redeploy agent")]
    assert "use Option B — Foundry Connection — NOT Option A" not in step3
    assert "copilot_sdk_model_route" in step3 and "switch-to-maf" in step3
    assert "declared-alternative-route" in step3 and "stop" in step3.lower()
