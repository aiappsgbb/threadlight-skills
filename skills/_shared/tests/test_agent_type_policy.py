"""SPEC agent_type resolution against runtime-policy.json (harness opt-in and disqualifiers).

The Foundry Copilot harness is preview: it resolves to ``harness`` only on the user's
explicit, preview-acknowledged opt-in with a complete ``harness_fit`` record and no
disqualifier. Everything else resolves to the hosted default.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from skills._shared import agent_type_policy as atp  # noqa: E402

FIT = """harness_fit:
  citadel_model_path_required: false
  acs_in_process_pep_required: false
  foundry_memory_required: false
  voice_frontend_required: false
  region: swedencentral
  consequential_write_seam: none
"""
OPT_IN = ("agent_type: harness\nharness_opt_in_source: user\n"
          "harness_opt_in_evidence: \"User: use the Copilot harness\"\npreview_acknowledged: true\n" + FIT)


def _spec(block: str) -> str:
    return f"# SPEC\n\n## 11e. Workflow Model\n\n```yaml\n{block}workflow_model: agent\n```\n"


def test_clean_opt_in_resolves_to_harness():
    result = atp.resolve(_spec(OPT_IN))
    assert result == {"requested": "harness", "agent_type": "harness", "reasons": [], "disqualifiers": []}


@pytest.mark.parametrize("value", ["none", "function-tool", "governed-mcp"])
def test_supported_write_seams_do_not_disqualify(value):
    result = atp.resolve(_spec(OPT_IN.replace("consequential_write_seam: none", f"consequential_write_seam: {value}")))
    assert result["agent_type"] == "harness", result


def test_policy_disqualifiers_are_the_only_ones_evaluated():
    ids = [d["id"] for d in atp.load_policy()["agent_hosting"]["harness_disqualifiers"]]
    result = atp.resolve(_spec("agent_type: harness\n"))
    assert set(result["disqualifiers"]) == set(ids)


def test_hosted_prompt_and_voice_pass_through():
    assert atp.resolve(_spec("agent_type: hosted\n"))["agent_type"] == "hosted"
    assert atp.resolve(_spec(""))["agent_type"] == "hosted"
    assert atp.resolve(_spec("agent_type: prompt\n"))["requested"] == "prompt"
    assert atp.resolve(_spec("agent_type: voice\n"))["requested"] == "voice"


def test_region_match_is_case_and_space_insensitive():
    result = atp.resolve(_spec(OPT_IN.replace("region: swedencentral", "region: Sweden Central")))
    assert result["agent_type"] == "harness", result


def test_fit_verdict_is_independent_of_the_opt_in_and_lists_reasons():
    assert atp.fit_verdict(None)["verdict"] == "not-assessed"
    fit = {"read_mostly": False, "citadel_model_path_required": False, "acs_in_process_pep_required": False,
           "foundry_memory_required": False, "voice_frontend_required": False, "region": "westeurope",
           "consequential_write_seam": "governed-mcp"}
    clean = atp.fit_verdict(fit)
    assert clean["verdict"] == "fit" and clean["reasons"] == [] and len(clean["advisories"]) == 1
    hit = atp.fit_verdict({**fit, "region": "eastus2"})
    assert hit["verdict"] == "not-fit" and hit["disqualifiers"] == ["region-not-supported"]
    md = atp.verdict_markdown(hit)
    assert md.startswith("**Harness fit verdict: not-fit**")
    assert "region-not-supported" in md and "| disqualifier |" in md and "| advisory |" in md


# --- Citadel model path vs runtime framework (gap A1) -------------------------------

HUB = """governance_hub:
  required: yes
  model_traffic_via_hub: true
{extra}  hub_endpoint: https://hub.example.invalid
  access_contracts:
    - tl-sample
"""
SDK_FOUNDATION = "framework: microsoft-copilot-sdk\nruntime_shape: agent\nprotocol: invocations\n"
MAF_FOUNDATION = "framework: microsoft-agent-framework\nruntime_shape: agent\nprotocol: responses\n"


def _hub_spec(extra: str = "", required: str = "yes", traffic: str = "true") -> str:
    block = HUB.format(extra=extra).replace("required: yes", f"required: {required}").replace(
        "model_traffic_via_hub: true", f"model_traffic_via_hub: {traffic}")
    return f"# SPEC\n\n### 11b. AI Governance Hub Posture\n\n```yaml\n{block}```\n"


def test_policy_declares_the_citadel_model_path_gate_for_the_copilot_sdk():
    rule = atp.load_policy()["model_gateway_constraints"]["copilot_sdk_citadel_model_path"]
    assert rule["framework"] == "microsoft-copilot-sdk"
    assert rule["agent_may_resolve_on_own_initiative"] is False
    assert rule["resolution_values"] == ["switch-to-maf", "declared-alternative-route"]
    assert "Connected models and BYOM work with Agents v2 prompt agents." in rule["evidence"]["quote"]
    assert rule["evidence"]["url"].startswith("https://learn.microsoft.com/")
    assert rule["maf_hosted_connection_resolution"] == "da verificare"
    keyless = rule["known_alternatives"]["citadel-entra-token-product"]
    assert keyless["status"] == "not-proven"
    assert rule["known_alternatives"]["external-gateway-pass-through"]["satisfies_hub_mandate"] is False


def test_copilot_sdk_with_mandatory_hub_model_path_stops_the_design():
    result = atp.resolve_model_gateway(_hub_spec(), SDK_FOUNDATION)
    assert result["verdict"] == "stop"
    assert result["choices"] == ["switch-to-maf", "declared-alternative-route"]
    assert result["framework"] == "microsoft-copilot-sdk"


def test_unknown_model_traffic_answer_with_a_required_hub_also_stops():
    assert atp.resolve_model_gateway(_hub_spec(traffic="null"), SDK_FOUNDATION)["verdict"] == "stop"


def test_missing_foundation_uses_the_policy_default_framework_and_aliases_resolve():
    assert atp.resolve_model_gateway(_hub_spec(), None)["verdict"] == "stop"
    legacy = SDK_FOUNDATION.replace("microsoft-copilot-sdk", "github-copilot-sdk")
    assert atp.resolve_model_gateway(_hub_spec(), legacy)["framework"] == "microsoft-copilot-sdk"


@pytest.mark.parametrize("required,traffic", [("no", "true"), ("yes", "false")])
def test_gate_is_not_applicable_without_a_mandatory_hub_model_path(required, traffic):
    result = atp.resolve_model_gateway(_hub_spec(required=required, traffic=traffic), SDK_FOUNDATION)
    assert result["verdict"] == "not-applicable"


def test_maf_passes_with_the_unverified_connection_resolution_advisory():
    result = atp.resolve_model_gateway(_hub_spec(), MAF_FOUNDATION)
    assert result["verdict"] == "ok"
    assert any("da verificare" in a for a in result["advisories"])


def test_switch_to_maf_choice_needs_the_foundation_framework_to_change():
    extra = ("  copilot_sdk_model_route: switch-to-maf\n  copilot_sdk_route_source: user\n"
             "  copilot_sdk_route_evidence: \"SE: move to MAF\"\n")
    result = atp.resolve_model_gateway(_hub_spec(extra), SDK_FOUNDATION)
    assert result["verdict"] == "stop"
    assert any("specs/foundation.md" in r for r in result["reasons"])
    assert atp.resolve_model_gateway(_hub_spec(extra), MAF_FOUNDATION)["verdict"] == "ok"


def test_declared_alternative_route_is_recorded_but_never_proven():
    extra = ("  copilot_sdk_model_route: declared-alternative-route\n  copilot_sdk_route_source: user\n"
             "  copilot_sdk_route_evidence: \"SE: try the Entra product\"\n"
             "  copilot_sdk_alternative_route: citadel-entra-token-product\n")
    result = atp.resolve_model_gateway(_hub_spec(extra), SDK_FOUNDATION)
    assert result["verdict"] == "alternative-declared"
    assert result["proven"] is False
    assert any("not proven" in a for a in result["advisories"])


@pytest.mark.parametrize("extra", [
    # agent-written choice is not the SE's decision
    "  copilot_sdk_model_route: declared-alternative-route\n  copilot_sdk_route_source: agent\n"
    "  copilot_sdk_route_evidence: x\n  copilot_sdk_alternative_route: citadel-entra-token-product\n",
    # the external pass-through reaches the spoke project endpoint, not the hub
    "  copilot_sdk_model_route: declared-alternative-route\n  copilot_sdk_route_source: user\n"
    "  copilot_sdk_route_evidence: x\n  copilot_sdk_alternative_route: external-gateway-pass-through\n",
    # no alternative named
    "  copilot_sdk_model_route: declared-alternative-route\n  copilot_sdk_route_source: user\n"
    "  copilot_sdk_route_evidence: x\n",
])
def test_invalid_alternative_route_declarations_keep_the_stop(extra):
    assert atp.resolve_model_gateway(_hub_spec(extra), SDK_FOUNDATION)["verdict"] == "stop"


def test_cli_prints_the_model_gateway_resolution(tmp_path):
    spec = tmp_path / "SPEC.md"
    spec.write_text(_hub_spec(), encoding="utf-8")
    foundation = tmp_path / "foundation.md"
    foundation.write_text(SDK_FOUNDATION, encoding="utf-8")
    out = subprocess.run([sys.executable, str(REPO / "skills/_shared/agent_type_policy.py"), "--spec", str(spec),
                          "--foundation", str(foundation), "--model-gateway-json"],
                         capture_output=True, text=True, check=True).stdout
    assert json.loads(out)["verdict"] == "stop"


# --- Copilot SDK + Responses (gap A6; implemented as an opt-in, v6 item 8) ----------------

def test_copilot_sdk_responses_is_a_compatible_opt_in_never_the_default():
    policy = atp.load_policy()
    tuple_ = {"framework": "microsoft-copilot-sdk", "runtime_shape": "agent", "protocol": "responses"}
    assert tuple_ in policy["compatible_combinations"]
    assert tuple_ in policy["operator_only_combinations"]  # explicit-supported-choice only
    assert not any({k: e[k] for k in tuple_} == tuple_ for e in policy["unsupported_combinations"])
    assert policy["default"]["protocol"] == "invocations"
    note = policy["copilot_sdk_responses"]
    assert note["repo_status"] == "implemented-opt-in" and "learn.microsoft.com" in note["platform_source"]
    assert "THREADLIGHT_AGENT_PROTOCOL=responses" in note["repo_evidence"]
    assert "not verified live" in note["live_status"]
    ghcp = REPO / "skills/threadlight-deploy/references/hosted-agent/ghcp/references"
    container = (ghcp / "container.py").read_text(encoding="utf-8")
    # The template really serves it, next to the unchanged Invocations default.
    assert "ResponsesAgentServerHost" in container and "InvocationAgentServerHost" in container
    assert "protocol: invocations" in (ghcp / "yaml/azure.yaml").read_text(encoding="utf-8")
