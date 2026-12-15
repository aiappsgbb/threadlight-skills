"""Design and Citadel guidance from the December 2026 gap review (A1, A6, A7, A12, A13).

A1: a mandatory Citadel model path plus the Copilot SDK stops the design and makes
the SE choose MAF or a declared alternative route; threadlight-citadel-spoke no
longer imposes Option B on a runtime that cannot resolve a Foundry connection, and
the keyless Entra-token product route is documented only as "da provare".
A6: Copilot SDK + Responses is an explicit design question, not a silent choice.
A7: Option C warns that the APIM key stays in deployment history.
A12: SPEC § 11f carries ``mcp_auth``. A13: private profile + demo asks for the
access path and records it in SPEC § 13.
"""
from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
DESIGN = REPO / "skills" / "threadlight-design"
SKILL = (DESIGN / "SKILL.md").read_text(encoding="utf-8")
TEMPLATE = (DESIGN / "references" / "speckit-template.md").read_text(encoding="utf-8")
SPOKE = (REPO / "skills" / "threadlight-citadel-spoke" / "SKILL.md").read_text(encoding="utf-8")


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def _section(text: str, start: str, end: str) -> str:
    i = text.index(start)
    return _flat(text[i:text.index(end, i + len(start))])


def test_template_11b_declares_the_model_path_and_copilot_sdk_route_fields():
    block = _section(TEMPLATE, "### 11b. AI Governance Hub Posture", "## 11c.")
    for key in ("governance_hub:", "model_traffic_via_hub:", "copilot_sdk_model_route:",
                "copilot_sdk_route_source:", "copilot_sdk_route_evidence:", "copilot_sdk_alternative_route:"):
        assert key in block, key
    assert "switch-to-maf | declared-alternative-route" in block
    assert "--model-gateway-json" in block


def test_design_flow_stops_on_citadel_model_path_with_copilot_sdk():
    gate = _section(SKILL, "#### Citadel model-path gate", "\n#### ")
    assert "microsoft-copilot-sdk" in gate and "model_traffic_via_hub" in gate
    assert "stop" in gate.lower() and "switch-to-maf" in gate and "declared-alternative-route" in gate
    assert "never choose" in gate.lower()
    assert "da verificare" in gate
    assert "not proven" in gate.lower() or "da provare" in gate
    assert "Connected models and BYOM work with Agents v2 prompt agents." in gate
    # Step 0 framework lock points at the gate
    step0 = _section(SKILL, "### Step 0: Foundation", "### Step 1: Clarify Purpose")
    assert "Citadel model-path gate" in step0


def test_design_asks_the_copilot_sdk_responses_question():
    step0 = _section(SKILL, "### Step 0: Foundation", "### Step 1: Clarify Purpose")
    assert "Copilot SDK + Responses" in step0
    # Implemented as an opt-in (v6 item 8): a compatible tuple, still asked, never the default.
    assert "compatible_combinations" in step0 and "--protocol responses" in step0
    assert "never the default" in step0


def test_spoke_does_not_impose_option_b_on_the_copilot_sdk():
    top = _flat(SPOKE[:SPOKE.index("## Key Concepts")])
    assert "Threadlight pilots MUST use Option B" not in top
    assert "Copilot SDK" in top and "copilot_sdk_model_route" in top
    option_b = _section(SPOKE, "### Option B: Foundry Connection", "### Option C")
    assert "Copilot SDK" in option_b
    assert "da verificare" in option_b


def test_spoke_documents_the_keyless_entra_route_as_not_proven():
    section = _section(SPOKE, "### Copilot SDK hosted agent: Entra-token product (da provare)", "\n### Option C")
    assert "validate-azure-ad-token" in section
    assert "not proven" in section.lower() and "not supported" in section.lower()
    assert "--model-gateway external" in section


def test_spoke_option_c_warns_about_deployment_history():
    option_c = _section(SPOKE, "### Option C", "## JWT Authentication")
    assert "deployment history" in option_c
    assert "az deployment sub list" in option_c and "az deployment group list" in option_c
    assert "Key Vault" in option_c and "mandatory" in option_c.lower()
    assert "useTargetAzureKeyVault = true" in _flat(SPOKE) and "deployment history" in _section(
        SPOKE, "param useTargetAzureKeyVault", "param keyVault")


def test_template_11f_carries_mcp_auth():
    block = _section(TEMPLATE, "## 11f. Deployment Posture", "## 12. Production Readiness")
    assert "mcp_auth: entra | network-only" in block
    assert "before production" in block


def test_step_1_5_asks_the_private_demo_access_path_and_template_13_records_it():
    step = _section(SKILL, "### Step 1.5: Audience & Presentation Context", "### Step 2:")
    assert "private-required" in step and "demo_access_path" in step
    for option in ("bastion", "jumpbox-browser", "public-frontend-entra"):
        assert option in step, option
    assert "§ 13" in step
    s13 = _section(TEMPLATE, "## 13. Assumptions & Open Questions", "### Assumptions")
    assert "§ 11f.demo_access_path" in s13


def test_citadel_gate_asks_for_the_eval_judge_at_design_time():
    """Live run 15/12 B8: a Citadel-only account found out at the eval stage that the judge had no model."""
    gate = _section(SKILL, "#### Citadel model-path gate", "#### Pre-generation confirmation")
    for marker in ("eval judge", "eval_judge_deployment", "evaluate-admin-connected-models", "score_model"):
        assert marker in gate, marker
