"""The repo's own SPEC template, filled the way it intends, must not trip
production-ready false positives (gap review B1-B7, A12, C2; December 2026).

The SPEC is taken from `threadlight-design/references/speckit-template.md` and
the infrastructure from the private pilot template
(`threadlight-deploy/.../pilot/infra-private`), so both sides of the contract
live in this repository. Values are synthetic.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent
SKILL = TESTS.parent
REPO = SKILL.parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
import agent_identity  # noqa: E402
import production_ready as pr  # noqa: E402

TEMPLATE = REPO / "skills" / "threadlight-design" / "references" / "speckit-template.md"
PILOT_PRIVATE = (REPO / "skills" / "threadlight-deploy" / "references" / "hosted-agent"
                 / "ghcp" / "references" / "pilot" / "infra-private")

SUB = "00000000-0000-0000-0000-000000000000"
RG = "rg-template-pilot"


def _bicep_ok() -> bool:
    try:
        cp = subprocess.run(["az", "bicep", "version"], capture_output=True, text=True,
                            timeout=30, check=False)
        return cp.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


needs_bicep = pytest.mark.skipif(not _bicep_ok(), reason="az bicep not available")


# ---------------------------------------------------------------------------
# SPEC built from the template
# ---------------------------------------------------------------------------

def template_spec() -> str:
    """The SPEC body inside the template's outer ```markdown fence."""
    lines = TEMPLATE.read_text(encoding="utf-8").splitlines()
    start = lines.index("```markdown") + 1
    end = max(i for i, line in enumerate(lines) if line == "```")
    return "\n".join(lines[start:end]) + "\n"


def _set_line(spec: str, pattern: str, replacement: str) -> str:
    new, n = re.subn(pattern, lambda _m: replacement, spec, count=1, flags=re.M)
    assert n == 1, f"template line not found: {pattern}"
    return new


def filled_spec(*, incident_owner: str = "`hr-ops-oncall@contoso.example`",
                mcp_auth: str | None = None) -> str:
    """Fill the placeholders a read-only, keyless, Citadel-spoke pilot fills."""
    s = template_spec()
    s = _set_line(s, r"^- \*\*Action gate\*\*.*$", "- **Action gate**: `audit-view`")
    s = _set_line(s, r"^- \*\*Capacity \(TPM\)\*\*.*$",
                  "- **Capacity (TPM)**: `300K` GlobalStandard per model deployment")
    s = _set_line(s, r"^- \*\*Auth model\*\*.*$",
                  "- **Auth model**: keyless managed identity end-to-end")
    s = _set_line(s, r"^  identity end-to-end is the default; any deviation is a flag\]$", "")
    s = _set_line(s, r"^- \*\*target_posture\*\*.*$", "- **target_posture**: `citadel-spoke`")
    s = _set_line(s, r"^- \*\*residency\*\*.*$", "- **residency**: `EU` (swedencentral)")
    s = _set_line(s, r"^- \*\*rto\*\*.*$", "- **rto**: `4h`")
    s = _set_line(s, r"^- \*\*rpo\*\*.*$", "- **rpo**: `0` (stateless; corpus re-ingestable)")
    s = _set_line(s, r"^- \*\*sla\*\*.*$", "- **sla**: `99.5`")
    s = _set_line(s, r"^- \*\*incident_owner\*\*.*$", f"- **incident_owner**: {incident_owner}")
    s = _set_line(s, r"^- \*\*production_track\*\*.*$", "- **production_track**: `not-bound`")
    s = _set_line(s, r"^  deployment_target: .*$", "  deployment_target: customer-pilot")
    if mcp_auth is not None:
        # Lot L2 contract: deployment_posture.overrides.mcp_auth (entra | network-only).
        s = re.sub(r"^    mcp_auth: .*$\n", "", s, flags=re.M)
        s = _set_line(s, r"^  overrides:$", f"  overrides:\n    mcp_auth: {mcp_auth}")
    return s


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True,
                   env={"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
                        "HOME": str(root), "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"})


def make_project(root: Path, spec: str, *, jumpbox_exception: bool = True,
                 kv_enabled: bool = False, purge_protection: bool = True,
                 rai_policy: bool = True) -> Path:
    """Project on the shipped private pilot template.

    The template declares the jumpbox exception, Key Vault purge protection and
    `raiPolicyName` (gap review C2, B4, C1); the flags strip them to prove the
    checks still fire on a template without those fixes.
    """
    (root / "specs").mkdir(parents=True)
    (root / "specs" / "SPEC.md").write_text(spec, encoding="utf-8")
    infra = root / "infra"
    infra.mkdir()
    shutil.copy(PILOT_PRIVATE / "main.bicep", infra / "main.bicep")
    shutil.copytree(PILOT_PRIVATE / "modules", infra / "modules")
    params = json.loads((PILOT_PRIVATE / "main.parameters.json").read_text(encoding="utf-8"))
    if kv_enabled:
        params["parameters"]["enableKeyVault"] = {"value": True}
    (infra / "main.parameters.json").write_text(json.dumps(params, indent=2), encoding="utf-8")
    def strip(rel: str, pattern: str) -> None:
        path = infra / rel
        text = path.read_text(encoding="utf-8")
        new = re.sub(pattern, "", text)
        assert new != text, (rel, pattern)
        path.write_text(new, encoding="utf-8")

    if not jumpbox_exception:
        strip("modules/jumpbox.bicep", r"(?m)^\s*description: 'threadlight-declared-exception:[^\n]*\n")
    if not purge_protection:
        strip("modules/data-services.bicep", r"(?m)^\s*enablePurgeProtection: true\n")
    if not rai_policy:
        strip("main.bicep", r"(?m)^\s*raiPolicyName: raiPolicyName\n")
        strip("main.bicep", r",?\s*raiPolicyName: raiPolicyName(?=\s*\})")
    src = root / "src" / "agent"
    src.mkdir(parents=True)
    (src / "main.py").write_text(
        "from azure.identity import DefaultAzureCredential\n"
        "credential = DefaultAzureCredential()\n", encoding="utf-8")
    # A vendored catalog copy (A10 workaround seen in the review) is not project code.
    vendored = root / ".tlcat" / "skills" / "threadlight-governed-actions" / "scripts"
    vendored.mkdir(parents=True)
    (vendored / "ghcp.py").write_text(
        "from azure.identity import ClientSecretCredential\n", encoding="utf-8")
    # azd env: git-ignored, holds the App Insights connection string.
    env = root / ".azure" / "pilot"
    env.mkdir(parents=True)
    (env / ".env").write_text(
        f'AZURE_SUBSCRIPTION_ID="{SUB}"\nAZURE_RESOURCE_GROUP="{RG}"\n'
        'APPLICATIONINSIGHTS_CONNECTION_STRING="InstrumentationKey=00000000-0000-0000-0000-'
        '000000000000;IngestionEndpoint=https://example.invalid/"\n', encoding="utf-8")
    (root / ".azure" / "config.json").write_text('{"defaultEnvironment": "pilot"}', encoding="utf-8")
    (root / ".gitignore").write_text(".azure/\n", encoding="utf-8")
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "init")
    return root


def _context(root: Path) -> pr.RepoContext:
    ctx = pr.RepoContext.from_repo(root, {})
    _declared, _detected, resolved = pr._resolve_posture(None, ctx.spec_12, ctx.spec_11b, None)
    ctx.resolved_posture = resolved
    return ctx


def _by_id(findings) -> dict:
    return {f.id: f for f in findings}


def _fake_az(monkeypatch, responses: dict[tuple[str, ...], object]) -> None:
    def fake(*args):
        for prefix, value in responses.items():
            if args[:len(prefix)] == prefix:
                return value
        return []
    monkeypatch.setattr(pr, "_az_json", fake)


ALL_TIERS = {0: True, 1: True, 2: True, 3: True, 4: True, 5: True}


# ---------------------------------------------------------------------------
# B1 — SPEC section 12 parser
# ---------------------------------------------------------------------------

def test_section_12_template_format_is_parsed():
    s12 = pr._scan_spec_section_12(filled_spec())
    assert s12["target_posture"] == "citadel-spoke"
    assert s12["rto"] == "4h"
    assert s12["rpo"] == "0"
    assert s12["sla"] == "99.5"
    assert s12["residency"] == "EU"
    assert s12["incident_owner"] == "hr-ops-oncall@contoso.example"


def test_unfilled_template_alternatives_are_not_values():
    s12 = pr._scan_spec_section_12(template_spec())
    assert s12["rto"] is None and s12["rpo"] is None
    assert s12["target_posture"] is None


def test_section_12_legacy_yaml_and_bold_label_formats_still_parse():
    yaml_style = "## 12. Production Readiness\n\n```yaml\nrto: 1h\nrpo: 15m\nincident_owner: ai-ops@bank.example\n```\n"
    s12 = pr._scan_spec_section_12(yaml_style)
    assert (s12["rto"], s12["rpo"], s12["incident_owner"]) == ("1h", "15m", "ai-ops@bank.example")
    prose = "## 12. Production Readiness\n\n**Target posture:** citadel-spoke\n"
    assert pr._scan_spec_section_12(prose)["target_posture"] == "citadel-spoke"


@needs_bicep
def test_rel_001_and_sre_001_pass_on_filled_template(tmp_path):
    ctx = _context(make_project(tmp_path, filled_spec()))
    rel = _by_id(pr._check_reliability_static(ctx))
    sre = _by_id(pr._check_sre_static(ctx))
    assert rel["REL-001"].status == "pass", rel["REL-001"].detail
    assert sre["SRE-001"].status == "pass", sre["SRE-001"].detail


@pytest.mark.parametrize("owner", ["TBD", "TBD by customer (open question)", "`TBD`", "tbc", "n/a"])
def test_sre_001_rejects_placeholder_incident_owner(owner):
    spec = "## 12. Production Readiness\n\n- **rto**: `4h`\n- **rpo**: `0`\n" \
           f"- **incident_owner**: {owner}\n"
    ctx = pr.RepoContext(root=Path("."), bicep_files=[], src_files=[], test_files=[],
                         spec_text=spec, spec_12=pr._scan_spec_section_12(spec), spec_11b={},
                         azure_yaml_text="", docs_text="", azd_env={}, manifest={})
    f = _by_id(pr._check_sre_static(ctx))["SRE-001"]
    assert f.status == "must-fix"
    assert "placeholder" in f.detail.lower()


# ---------------------------------------------------------------------------
# B2 — HITL declared only by real approval gates
# ---------------------------------------------------------------------------

def test_audit_view_only_section_8_is_not_hitl():
    assert pr._spec_declares_hitl(filled_spec()) is False


def test_real_gate_or_legacy_prose_is_hitl():
    gated = filled_spec().replace("- **Action gate**: `audit-view`", "- **Action gate**: `approve`")
    assert pr._spec_declares_hitl(gated) is True
    legacy = "## 8. HITL\nHITL gate: human-in-the-loop approval required for any tool call.\n"
    assert pr._spec_declares_hitl(legacy) is True


@needs_bicep
def test_hitl_002_and_101_not_applicable_without_gates(tmp_path, monkeypatch):
    ctx = _context(make_project(tmp_path, filled_spec()))
    static = _by_id(pr._check_hitl_static(ctx))
    assert static["HITL-002"].status == "not-applicable", static["HITL-002"].detail
    _fake_az(monkeypatch, {("storage", "account", "list"): []})
    live, _ = pr._check_hitl_live(ctx, ALL_TIERS, SUB, RG)
    assert _by_id(live)["HITL-101"].status == "not-applicable"


def test_hitl_101_still_fires_when_gates_are_declared(monkeypatch, tmp_path):
    spec = "## 8. Human Interaction Points\n\n### Refund\n- **Action gate**: `approve`\n"
    (tmp_path / "specs").mkdir()
    (tmp_path / "specs" / "SPEC.md").write_text(spec, encoding="utf-8")
    ctx = pr.RepoContext.from_repo(tmp_path, {})
    _fake_az(monkeypatch, {("storage", "account", "list"): []})
    live, _ = pr._check_hitl_live(ctx, ALL_TIERS, SUB, RG)
    assert _by_id(live)["HITL-101"].status == "must-fix"


# ---------------------------------------------------------------------------
# B3 — COST-001 reads the plan where the template declares it
# ---------------------------------------------------------------------------

@needs_bicep
def test_cost_001_passes_on_filled_template(tmp_path):
    ctx = _context(make_project(tmp_path, filled_spec()))
    f = _by_id(pr._check_cost_static(ctx))["COST-001"]
    assert f.status == "pass", f.detail


def test_cost_001_still_fails_without_any_plan(tmp_path):
    (tmp_path / "specs").mkdir()
    (tmp_path / "specs" / "SPEC.md").write_text("## 1. Process Overview\n\nNothing about cost.\n",
                                                encoding="utf-8")
    ctx = pr.RepoContext.from_repo(tmp_path, {})
    assert _by_id(pr._check_cost_static(ctx))["COST-001"].status == "must-fix"


# ---------------------------------------------------------------------------
# B4 — keyless design and ARM conditions
# ---------------------------------------------------------------------------

@needs_bicep
def test_conditional_key_vault_is_not_in_the_graph_when_disabled(tmp_path):
    ctx = _context(make_project(tmp_path, filled_spec()))
    assert ctx.bicep_graph.by_type("Microsoft.KeyVault/vaults") == []
    assert any(e["type"].lower() == "microsoft.resources/deployments"
               for e in ctx.bicep_graph.excluded_by_condition)


@needs_bicep
def test_keyless_design_makes_key_vault_checks_not_applicable(tmp_path, monkeypatch):
    ctx = _context(make_project(tmp_path, filled_spec()))
    static = _by_id(pr._check_secrets_static(ctx))
    for fid in ("SEC-001", "SEC-005", "SEC-006"):
        assert static[fid].status == "not-applicable", (fid, static[fid].detail)
    _fake_az(monkeypatch, {("keyvault", "list"): [],
                           ("security", "pricing", "show"): {"pricingTier": "Standard"}})
    live, _ = pr._check_secrets_live(ctx, ALL_TIERS, SUB, RG)
    by = _by_id(live)
    for fid in ("SEC-101", "SEC-102", "SEC-103", "SEC-104", "SEC-105", "SEC-106"):
        assert by[fid].status == "not-applicable", (fid, by[fid].detail)


@needs_bicep
def test_enabled_key_vault_without_purge_protection_still_fails(tmp_path, monkeypatch):
    ctx = _context(make_project(tmp_path, filled_spec(), kv_enabled=True, purge_protection=False))
    assert len(ctx.bicep_graph.by_type("Microsoft.KeyVault/vaults")) == 1
    static = _by_id(pr._check_secrets_static(ctx))
    assert static["SEC-005"].status == "must-fix"
    _fake_az(monkeypatch, {("keyvault", "list"): []})
    live, _ = pr._check_secrets_live(ctx, ALL_TIERS, SUB, RG)
    assert _by_id(live)["SEC-101"].status == "must-fix"


def test_arm_condition_evaluator():
    arm = {
        "parameters": {
            "enableKeyVault": {"type": "bool", "defaultValue": False},
            "gateway": {"type": "string", "defaultValue": "none"},
            "opaque": {"type": "string"},
        },
        "variables": {"useKv": "[parameters('enableKeyVault')]"},
        "resources": [
            {"type": "Microsoft.KeyVault/vaults", "name": "kv", "condition": "[variables('useKv')]"},
            {"type": "Microsoft.App/containerApps", "name": "apim-only",
             "condition": "[equals(parameters('gateway'), 'apim')]"},
            {"type": "Microsoft.App/containerApps", "name": "unknown",
             "condition": "[not(empty(parameters('opaque')))]"},
            {"type": "Microsoft.Resources/deployments", "name": "mod",
             "properties": {"expressionEvaluationOptions": {"scope": "inner"},
                            "parameters": {"on": {"value": "[not(parameters('enableKeyVault'))]"}},
                            "template": {"parameters": {"on": {"type": "bool"}},
                                         "resources": [{"type": "Microsoft.Storage/storageAccounts",
                                                        "name": "st", "condition": "[parameters('on')]"}]}}},
        ],
    }
    excluded: list[dict] = []
    kept = pr.BicepGraph._walk(arm["resources"], pr._ArmScope(arm, {}), excluded)
    names = sorted(r["name"] for r in kept)
    assert names == ["st", "unknown"]
    assert sorted(e["name"] for e in excluded) == ["apim-only", "kv"]
    # Overrides win over defaults (main.parameters.json / azd env).
    kept = pr.BicepGraph._walk(arm["resources"], pr._ArmScope(arm, {"enableKeyVault": "true"}), [])
    assert sorted(r["name"] for r in kept) == ["kv", "unknown"]


# ---------------------------------------------------------------------------
# B5 — NET-502 is not run, so it is not-verified
# ---------------------------------------------------------------------------

@needs_bicep
def test_net_502_is_not_verified_not_must_fix(tmp_path, monkeypatch):
    ctx = _context(make_project(tmp_path, filled_spec()))
    assert ctx.resolved_posture == pr.POSTURE_CITADEL
    monkeypatch.delenv("TL_CITADEL_HUB_RG", raising=False)
    _fake_az(monkeypatch, {})
    live, _ = pr._check_network_live(ctx, ALL_TIERS, pr.POSTURE_CITADEL, SUB, RG)
    f = _by_id(live)["NET-502"]
    assert f.status == "not-verified"
    assert "NET-502.md" in f.detail


# ---------------------------------------------------------------------------
# B6 — vendored catalog copies are not project identities
# ---------------------------------------------------------------------------

@needs_bicep
def test_iam_006_ignores_vendored_catalog(tmp_path):
    root = make_project(tmp_path, filled_spec())
    bom, findings = agent_identity.assess(root)
    assert not any(s["declared_in"].startswith(".tlcat/") for s in bom["subjects"])
    assert {f["id"]: f["status"] for f in findings}["IAM-006"] == "pass"
    ctx = _context(root)
    assert not any(".tlcat" in p.parts for p in ctx.bicep_files)


def test_catalog_copy_detection():
    assert agent_identity.is_catalog_copy(Path(".tlcat/skills/x/a.py"))
    assert agent_identity.is_catalog_copy(Path("vendor/skills/threadlight-deploy/a.bicep"))
    assert agent_identity.is_catalog_copy(Path("x/skills/_shared/governance.py"))
    assert not agent_identity.is_catalog_copy(Path("src/agent/skills/hr-policy/SKILL.md"))
    assert not agent_identity.is_catalog_copy(Path("infra/main.bicep"))


# ---------------------------------------------------------------------------
# B7 — SEC-007 reads committed files only; App Insights connection string is not a secret
# ---------------------------------------------------------------------------

@needs_bicep
def test_sec_007_ignores_untracked_env_and_app_insights(tmp_path):
    root = make_project(tmp_path, filled_spec())
    ctx = _context(root)
    assert _by_id(pr._check_secrets_static(ctx))["SEC-007"].status == "pass"
    # Committed with a real-looking secret → must-fix.
    (root / ".gitignore").write_text("", encoding="utf-8")
    (root / ".azure" / "pilot" / ".env").write_text(
        'AZURE_OPENAI_API_KEY="abcd1234abcd1234abcd1234"\n'
        'APPLICATIONINSIGHTS_CONNECTION_STRING="InstrumentationKey=00000000-0000"\n',
        encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "oops")
    ctx = _context(root)
    assert _by_id(pr._check_secrets_static(ctx))["SEC-007"].status == "must-fix"


def test_app_insights_connection_string_alone_is_not_a_secret():
    text = 'APPLICATIONINSIGHTS_CONNECTION_STRING="InstrumentationKey=00000000-0000-0000"\n'
    assert pr._secret_like(text) is False
    assert pr._secret_like('STORAGE_CONNECTION_STRING="DefaultEndpointsProtocol=https;AccountKey=abc"') is True


# ---------------------------------------------------------------------------
# A12 — MCP server with network isolation only
# ---------------------------------------------------------------------------

@needs_bicep
def test_mcp_without_auth_inside_vnet_blocks_production(tmp_path):
    ctx = _context(make_project(tmp_path, filled_spec()))
    f = _by_id(pr._check_identity_static(ctx))["IAM-010"]
    assert f.status == "must-fix"
    assert f.severity == "must-fix"
    assert "pilot" in f.detail.lower() and "production" in f.detail.lower()


@needs_bicep
def test_mcp_auth_declared_network_only_in_spec(tmp_path):
    ctx = _context(make_project(tmp_path, filled_spec(mcp_auth="network-only")))
    f = _by_id(pr._check_identity_static(ctx))["IAM-010"]
    assert f.status == "must-fix"
    assert "network-only" in f.detail


@needs_bicep
def test_mcp_auth_entra_declared_without_arm_evidence_is_not_verified(tmp_path):
    ctx = _context(make_project(tmp_path, filled_spec(mcp_auth="entra")))
    f = _by_id(pr._check_identity_static(ctx))["IAM-010"]
    assert f.status == "not-verified"


def test_mcp_auth_not_applicable_without_mcp(tmp_path):
    (tmp_path / "specs").mkdir()
    (tmp_path / "specs" / "SPEC.md").write_text("## 1. Overview\n", encoding="utf-8")
    ctx = pr.RepoContext.from_repo(tmp_path, {})
    assert _by_id(pr._check_identity_static(ctx))["IAM-010"].status == "not-applicable"


def test_mcp_with_auth_config_passes():
    arm_resources = [
        {"type": "Microsoft.App/managedEnvironments", "name": "cae",
         "properties": {"vnetConfiguration": {"internal": True}}},
        {"type": "Microsoft.App/containerApps", "name": "ca-mcp-x",
         "properties": {"configuration": {"ingress": {"external": True}}}},
        {"type": "Microsoft.App/containerApps/authConfigs", "name": "ca-mcp-x/current",
         "properties": {"platform": {"enabled": True}}},
    ]
    ctx = pr.RepoContext(root=Path("."), bicep_files=[], src_files=[], test_files=[],
                         spec_text="", spec_12={}, spec_11b={}, azure_yaml_text="",
                         docs_text="", azd_env={}, manifest={},
                         bicep_graph=pr.BicepGraph(arm_resources, []))
    f = pr._check_mcp_auth(ctx)
    assert f.id == "IAM-010" and f.status == "pass", f.detail


# ---------------------------------------------------------------------------
# C2 — declared exception on the jumpbox Contributor assignment
# ---------------------------------------------------------------------------

@needs_bicep
def test_jumpbox_contributor_without_exception_is_must_fix(tmp_path):
    root = make_project(tmp_path, filled_spec(), jumpbox_exception=False)
    _bom, findings = agent_identity.assess(root)
    assert {f["id"]: f["status"] for f in findings}["IAM-008"] == "must-fix"


@needs_bicep
def test_declared_exception_is_reported_not_must_fix(tmp_path):
    root = make_project(tmp_path, filled_spec())
    bom, findings = agent_identity.assess(root)
    f = {f["id"]: f for f in findings}["IAM-008"]
    assert f["status"] == "should-fix", f
    assert "declared exception" in f["detail"].lower()
    assert "pilot operator host" in f["detail"]
    assert bom["declared_exceptions"]


def test_iam_102_live_respects_declared_exception(monkeypatch):
    ctx = pr.RepoContext(root=Path("."), bicep_files=[], src_files=[], test_files=[],
                         spec_text="", spec_12={}, spec_11b={}, azure_yaml_text="",
                         docs_text="", azd_env={}, manifest={})
    ra = [{"roleDefinitionName": "Contributor", "principalName": "vm-jumpbox",
           "description": "threadlight-declared-exception: azd deploy from the in-VNet jumpbox needs it"}]
    _fake_az(monkeypatch, {("role", "assignment", "list"): ra})
    live, _ = pr._check_identity_live(ctx, ALL_TIERS, SUB, RG)
    f = _by_id(live)["IAM-102"]
    assert f.status == "should-fix" and "declared exception" in f.detail.lower()
    ra.append({"roleDefinitionName": "Owner", "principalName": "someone", "description": None})
    live, _ = pr._check_identity_live(ctx, ALL_TIERS, SUB, RG)
    assert _by_id(live)["IAM-102"].status == "must-fix"


# ---------------------------------------------------------------------------
# B9 — probe subscription must match the azd environment
# ---------------------------------------------------------------------------

def test_probe_subscription_mismatch_is_an_error():
    scope = pr.AssessmentTargetScope(subscription_id="sub-b", resource_group=RG,
                                     subscription_source="manifest", resource_group_source="azd_env")
    line, err = pr._probe_subscription_context(scope, {"AZURE_SUBSCRIPTION_ID": "sub-a"})
    assert "sub-b" in line and "manifest" in line
    assert err and "sub-a" in err
    scope = pr.AssessmentTargetScope(subscription_id="sub-a", resource_group=RG,
                                     subscription_source="azd_env", resource_group_source="azd_env")
    line, err = pr._probe_subscription_context(scope, {"AZURE_SUBSCRIPTION_ID": "sub-a"})
    assert err is None and "sub-a" in line


def test_azd_env_uses_default_environment(tmp_path):
    for name, sub in (("aaa-other", "sub-other"), ("pilot", "sub-pilot"), ("zzz-other", "sub-z")):
        d = tmp_path / ".azure" / name
        d.mkdir(parents=True)
        (d / ".env").write_text(f'AZURE_SUBSCRIPTION_ID="{sub}"\n', encoding="utf-8")
    (tmp_path / ".azure" / "config.json").write_text('{"defaultEnvironment": "pilot"}', encoding="utf-8")
    assert pr._load_azd_env(tmp_path)["AZURE_SUBSCRIPTION_ID"] == "sub-pilot"


# ---------------------------------------------------------------------------
# Verdict stays honest on the filled template: true findings still fire
# ---------------------------------------------------------------------------

@needs_bicep
def test_true_findings_still_fire_on_filled_template(tmp_path):
    ctx = _context(make_project(tmp_path, filled_spec(), jumpbox_exception=False, rai_policy=False))
    rai = _by_id(pr._check_rai_static(ctx))
    assert rai["RAI-001"].status == "must-fix"
    iam = _by_id(pr._check_identity_static(ctx))
    assert iam["IAM-005"].status == "must-fix"
    assert iam["IAM-008"].status == "must-fix"


@needs_bicep
def test_shipped_template_resolves_c1_c2(tmp_path):
    ctx = _context(make_project(tmp_path, filled_spec()))
    assert _by_id(pr._check_rai_static(ctx))["RAI-001"].status == "pass"
    assert _by_id(pr._check_identity_static(ctx))["IAM-008"].status == "should-fix"


# ---------------------------------------------------------------------------
# End to end: every pillar on the template project, live probes answered by a
# fake `az` that describes a keyless private pilot (no Azure call is made)
# ---------------------------------------------------------------------------

REVIEW_FALSE_POSITIVES = ("REL-001", "COST-001", "HITL-002", "HITL-101", "SEC-005",
                          "SEC-101", "SEC-102", "SEC-103", "SEC-104", "SEC-105", "SEC-106",
                          "IAM-006", "SEC-007", "SRE-001")


@needs_bicep
def test_template_project_all_pillars_have_no_review_false_positives(tmp_path, monkeypatch):
    ctx = _context(make_project(tmp_path, filled_spec()))
    monkeypatch.delenv("TL_CITADEL_HUB_RG", raising=False)
    _fake_az(monkeypatch, {
        ("keyvault", "list"): [],
        ("storage", "account", "list"): [],
        ("role", "assignment", "list"): [{"roleDefinitionName": "Contributor",
                                          "principalName": "jumpbox", "description": None}],
    })
    status: dict[str, str] = {}
    for pid in pr.PILLAR_IDS:
        findings, _ = pr._run_pillar(pid, ctx, static_only=False, tiers=ALL_TIERS, sub=SUB, rg=RG,
                                     resolved_posture=ctx.resolved_posture, agt_profile="auto",
                                     quick=False)
        status.update({f.id: f.status for f in findings})
    noisy = {fid: status.get(fid) for fid in REVIEW_FALSE_POSITIVES if status.get(fid) == "must-fix"}
    assert noisy == {}
    # The verdict stays honest: real gaps of this template project still fire.
    for fid in ("IAM-005", "IAM-010", "IAM-102"):
        assert status.get(fid) == "must-fix", (fid, status.get(fid))
    # v6 item 9 supersedes B5 for a MANDATORY gateway: the hub carries model
    # traffic (model_traffic_via_hub null counts as yes) and no correlated trace
    # was collected, so the model path is unproven: must-fix, not a false positive.
    assert status.get("NET-502") == "must-fix"
    # Fixed in the shipped template (C1, C2): reported, not must-fix.
    assert status.get("RAI-001") == "pass"
    assert status.get("IAM-008") == "should-fix"
