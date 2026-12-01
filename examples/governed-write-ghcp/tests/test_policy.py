"""Native ACS/OPA evaluation of the governed-write policy: the four business rules.

Runs the real published ACS engine (Linux amd64, governance_runtime marker) on the
exact bundle that scripts/build_policy.py builds. Offline policy evidence only:
not gateway dispatch, approval, audit or live Azure proof.
"""
import asyncio
import importlib.util
import json
from pathlib import Path
import sys

import pytest

pytestmark = pytest.mark.governance_runtime

EXAMPLE = Path(__file__).resolve().parents[1]
CATALOG = EXAMPLE.parents[1]


def build_policy():
    spec = importlib.util.spec_from_file_location("governed_write_build", EXAMPLE / "scripts/build_policy.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CONFIG = {
    "tenant_id": "11111111-1111-1111-1111-111111111111",
    "gateway_url": "https://gateway.example/mcp",
    "agent_id": "returns-governed", "agent_version": "1",
    "agent_image": "registry.example/agent@sha256:" + "a" * 64,
    "agent_principal": "22222222-2222-2222-2222-222222222222",
    "environment": "preproduction",
    "subscription": "33333333-3333-3333-3333-333333333333", "resource_group": "rg-example",
    "business_url": "https://business.example", "business_scope": "api://44444444-4444-4444-4444-444444444444/.default",
}


@pytest.mark.parametrize("case_id,decision,expected", [
    ("RMA-W01-A", "approve_refund", ("allow", "ordinary_return_decision")),
    ("RMA-W01-A", "request_more_info", ("allow", "ordinary_return_decision")),
    ("RMA-W01-A", "deny_refund", ("deny", "refund_eligibility_mismatch")),
    ("RMA-W01-B", "approve_refund", ("deny", "refund_eligibility_mismatch")),
    ("RMA-W01-B", "deny_refund", ("allow", "ordinary_return_decision")),
    ("RMA-W01-C", "escalate_to_supervisor", ("escalate", "supervisor_handoff_requires_approval")),
    ("RMA-W01-C", "approve_refund", ("deny", "high_value_requires_supervisor")),
    ("RMA-UNKNOWN", "approve_refund", ("deny", "case_not_in_signed_snapshot")),
])
def test_four_business_rules_under_native_acs(tmp_path, case_id, decision, expected):
    from agent_control_specification import AgentControl
    bundle = build_policy().build(tmp_path / "bundle", policy_id="returns-write", version="1", config=CONFIG)
    engine = AgentControl.from_path(str(bundle.manifest_path))
    arguments = {"case_id": case_id, "expected_etag": "\"etag\"", "decision": decision, "reason": "fixture"}
    outcome = asyncio.run(engine.evaluate_intervention_point(
        "pre_tool_call", {"tool_call": {"name": "returns_apply_decision", "args": arguments},
                          "safe": {"verified": True}}, mode="enforce"))
    assert (outcome.verdict.decision.value, outcome.verdict.reason) == expected


def test_final_bundle_registry_selects_policy_deferred_review(tmp_path):
    from govern_gateway.dispatcher import Registry
    bundle = build_policy().build(tmp_path / "bundle", policy_id="returns-write", version="1", config=CONFIG)
    registry = Registry.model_validate_json((bundle.root / "gateway-registry.json").read_bytes())
    action = registry.actions[0]
    assert (action.name, action.approval_mode, action.approval_requirement, action.approval_roles) == (
        "returns_apply_decision", "deferred", "policy", ["Approver"])
    assert action.workloads == [CONFIG["agent_principal"]]
    bootstrap = build_policy().build(tmp_path / "bootstrap", policy_id="returns-write", version="1")
    assert not (bootstrap.root / "gateway-registry.json").exists()
    assert json.loads((EXAMPLE / "governance/cases.json").read_text())["cases"][0]["case_id"] == "RMA-W01-A"


PROBE = {"fixture_url": "https://fixture.example",
         "fixture_scope": "api://55555555-5555-5555-5555-555555555555/.default"}


@pytest.mark.parametrize("variant,expected", [
    ("allow", ("allow", "governance_probe_allow")),
    ("deny", ("deny", "governance_probe_deny")),
])
def test_optional_probe_noop_uses_the_same_signed_policy(tmp_path, variant, expected):
    """safe-check's reserved noop probe is evaluated by the same returns-write policy, never a business rule."""
    from agent_control_specification import AgentControl
    bundle = build_policy().build(tmp_path / "bundle", policy_id="returns-write", version="1",
                                  config={**CONFIG, "probe": PROBE})
    engine = AgentControl.from_path(str(bundle.manifest_path))
    arguments = {"probe_run_id": "6f1d6c1e-8f5c-4a43-9f1a-2b9b1f0f0c11", "variant": variant}
    outcome = asyncio.run(engine.evaluate_intervention_point(
        "pre_tool_call", {"tool_call": {"name": "governance_probe_noop", "args": arguments},
                          "safe": {"verified": True}}, mode="enforce"))
    assert (outcome.verdict.decision.value, outcome.verdict.reason) == expected
    # The probe variant can never authorize the business write.
    outcome = asyncio.run(engine.evaluate_intervention_point(
        "pre_tool_call", {"tool_call": {"name": "returns_apply_decision", "args": arguments},
                          "safe": {"verified": True}}, mode="enforce"))
    assert outcome.verdict.decision.value == "deny"


def test_optional_probe_action_is_the_dedicated_noop_contract(tmp_path):
    from govern_gateway.dispatcher import Registry
    bundle = build_policy().build(tmp_path / "bundle", policy_id="returns-write", version="1",
                                  config={**CONFIG, "probe": PROBE})
    registry = Registry.model_validate_json((bundle.root / "gateway-registry.json").read_bytes())
    write, probe = registry.actions
    assert write.name == "returns_apply_decision" and not write.probe_safe
    assert (probe.name, probe.probe_safe, probe.policy_binding, probe.scope, probe.approval_mode) == (
        "governance_probe_noop", True, "returns-write", "governance-probe", "inline")
    assert probe.workloads == [CONFIG["agent_principal"]]
    assert (probe.endpoint, probe.outcome_endpoint, probe.credential_scope) == (
        "https://fixture.example/governance/noop", "https://fixture.example/governance/outcomes",
        PROBE["fixture_scope"])
    plain = build_policy().build(tmp_path / "plain", policy_id="returns-write", version="1", config=CONFIG)
    assert [a["name"] for a in json.loads((plain.root / "gateway-registry.json").read_text())["actions"]] == [
        "returns_apply_decision"]


def collector():
    references = CATALOG / "skills/threadlight-safe-check/references"
    for path in (str(CATALOG), str(references)):
        if path not in sys.path:
            sys.path.insert(0, path)
    spec = importlib.util.spec_from_file_location("kit_governance_probe", references / "governance_probe.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_safe_check_collector_accepts_the_kit_gateway_registry_with_write_and_probe(tmp_path):
    """One gateway serves the governed write and the reserved probe; the collector must accept that registry."""
    probe = collector()
    bundle = build_policy().build(tmp_path / "bundle", policy_id="returns-write", version="1",
                                  config={**CONFIG, "probe": PROBE})
    registry = json.loads((bundle.root / "gateway-registry.json").read_text())
    endpoints = sorted({url for action in registry["actions"] for url in (action["endpoint"], action["outcome_endpoint"])})
    agent, controller, controller_client = CONFIG["agent_principal"], "66666666-6666-6666-6666-666666666666", \
        "77777777-7777-7777-7777-777777777777"
    settings = {"tenant_id": CONFIG["tenant_id"], "audience": "88888888-8888-8888-8888-888888888888",
                "key_id": "https://vault.vault.azure.net/keys/policy/" + "a" * 32,
                "workloads": {agent: {"client_id": agent, "agent_id": CONFIG["agent_id"], "policies": ["returns-write"]}},
                "human_clients": ["99999999-9999-9999-9999-999999999999"],
                "approver_subjects": ["aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"], "approver_roles": ["Approver"],
                "probe_controllers": {controller: {"client_id": controller_client, "subjects": [agent],
                                                   "actions": ["governance_probe_noop"]}}}
    tools = [{"id": "returns_get_case", "consequence": "read", "policy_binding": "none", "enforcement_path": "none",
              "intervention_points": [], "safe_principles": ["least-privilege"], "requires": []},
             {"id": "returns_apply_decision", "consequence": "write", "policy_binding": "returns-write",
              "enforcement_path": "governed-tool-gateway", "intervention_points": ["pre_tool_call"],
              "safe_principles": ["scope", "audit"],
              "requires": ["authorization", "signed-policy-bundle", "decision-receipt", "idempotency-or-transaction"]},
             {"id": "governance_probe_noop", "consequence": "read", "policy_binding": "returns-write",
              "enforcement_path": "governed-tool-gateway", "intervention_points": ["pre_tool_call"],
              "safe_principles": ["scope", "audit"], "requires": ["signed-policy-bundle", "decision-receipt"]}]
    contract = {"framework": "microsoft-copilot-sdk", "tools": tools, "governance": {
        "mode": "selective", "lifecycle_bindings": [], "environment_modes": {
            "development": "evaluate_only", "staging": "evaluate_only", "preproduction": "enforce",
            "production": "enforce"}}}
    urls = {"producer": "https://gateway.example", "fixture": "https://fixture.example",
            "control_plane": "https://control.example"}
    config = {"schema": "threadlight-governance-probe/v1", "selection": {}, "contract": contract,
              "producer": "gateway", "policy": {"bundle_path": str(bundle.root), "policy_digest": bundle.bundle_digest},
              "expected_deployment": registry["deployment"], "subject": agent, "client_id": agent,
              "tenant_id": CONFIG["tenant_id"], "allowed_endpoints": endpoints, "fixture_scope": PROBE["fixture_scope"],
              "controller_principal": controller, "controller_client_id": controller_client,
              **{name + "_url": url for name, url in urls.items()},
              "auth": {name: settings for name in urls}, "services": {name: {"url": url} for name, url in urls.items()}}
    _, _, action = probe.preflight(config)
    assert action.name == "governance_probe_noop"
    with pytest.raises(probe.ProbeEvidenceError):
        probe.preflight({**config, "allowed_endpoints": endpoints + ["https://other.example/decisions"]})
