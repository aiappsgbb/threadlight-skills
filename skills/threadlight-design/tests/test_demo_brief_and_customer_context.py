"""v6 items 1 and 2: a one-sentence demo brief reaches a demo link, and customer context comes from Work IQ first.

Item 1: a demo sandbox whose SPEC § 8 names no channel gets a declared default
web chat in § 8 that the SE can change; a declared voice, Teams/Microsoft 365,
email or API-only channel, or § 8b ``none``, still means no workspace (D3). The
chat keeps the IP allow-list, no Entra sign-in (D5 point 2).

Item 2: before the interview, the customer-context step queries the ``workiq``
MCP server, shows each finding with its source type for confirmation, never
copies confidential content, personal data or secrets, continues when Work IQ
is unavailable, asks only what is still missing and reports per run in SPEC
§ 13. The expert path has an explicit opt-out. Offline contract checks only.
"""
from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
DESIGN = REPO_ROOT / "skills" / "threadlight-design"
SKILL = DESIGN / "SKILL.md"
TEMPLATE = DESIGN / "references" / "speckit-template.md"


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def _section(text: str, heading: str, stop: str = "\n### ") -> str:
    start = text.index(heading)
    end = text.find(stop, start + len(heading))
    return _flat(text[start:end if end != -1 else None])


def test_demo_brief_defaults_are_declared_and_overridable():
    section = _section(SKILL.read_text(encoding="utf-8"), "#### Demo brief defaults")
    for marker in (
        "deployment_target: demo-sandbox", "Fast-PoC", "SPEC § 8", "declared default", "web chat page",
        "§ 8b", "Workspace shape: none", "voice", "Teams", "email", "API-only",
        "Public endpoints", "--profile fast-poc", "allow-list", "laptop", "Synthetic",
        "private-required", "--profile private", "Citadel", "§ 11b",
        "Customer context report", "How to demo it",
    ):
        assert marker in section, marker
    # The example brief from the field test reaches the default without skill names, flags or profiles.
    assert "open it from my laptop" in section
    # D5 point 2: no Entra sign-in added as the demo default.
    assert "no sign-in" in section and "Easy Auth" not in section


def test_template_writes_the_default_channel_where_the_se_can_change_it():
    text = TEMPLATE.read_text(encoding="utf-8")
    section8 = _section(text, "## 8. Human Interaction Points", "\n## 8b.")
    for marker in ("declared default", "deployment_target: demo-sandbox", "change it here", "§ 8b", "none"):
        assert marker in section8, marker
    posture = _section(text, "## 11f. Deployment Posture", "\n## 12.")
    assert "Demo brief defaults" in posture
    table = _section(text, "### Captured-context source table", "\n### Assumptions")
    assert "§ 8.channel" in table


def test_customer_context_step_runs_before_the_interview():
    text = SKILL.read_text(encoding="utf-8")
    heading = "### Step 1a: Customer context from Work IQ"
    assert text.index("### Step 1: Clarify Purpose") < text.index(heading) < text.index("### Step 1.5") \
        < text.index("### Step 2: Discover via Trait Detection")
    section = _section(text, heading)
    for marker in (
        "`workiq`", "names a customer or a process", "meetings", "mails", "chats", "documents",
        "business process", "users", "systems", "constraints", "data", "success criteria",
        "source type", "confirm", "Fast-PoC", "Full",
    ):
        assert marker in section, marker


def test_customer_context_never_copies_sensitive_content_and_degrades_gracefully():
    section = _section(SKILL.read_text(encoding="utf-8"), "### Step 1a: Customer context from Work IQ")
    for marker in ("confidential", "personal data", "secrets", "paraphrase",
                   "unavailable", "consent", "continue"):
        assert marker in section, marker


def test_customer_context_asks_only_what_changes_the_build_and_lists_defaults():
    text = SKILL.read_text(encoding="utf-8")
    section = _section(text, "### Step 1a: Customer context from Work IQ")
    assert "changes what gets built" in section and "defaults" in section
    core = _section(text, "#### Core Questions", "\n#### ")
    assert "Step 1a" in core and "already answered" in core


def test_customer_context_has_an_explicit_expert_opt_out():
    section = _section(SKILL.read_text(encoding="utf-8"), "### Step 1a: Customer context from Work IQ")
    assert "skip Work IQ" in section and "workiq: skip" in section
    report = _section(TEMPLATE.read_text(encoding="utf-8"), "### Customer context report")
    assert "workiq: auto | skip" in report


def test_customer_context_report_fields_exist_in_spec_13():
    text = TEMPLATE.read_text(encoding="utf-8")
    report = _section(text, "### Customer context report")
    assert text.index("## 13. Assumptions") < text.index("### Customer context report") < text.index("## 14.")
    for marker in ("status:", "used", "skipped-by-request", "unavailable", "consent-needed", "not-applicable",
                   "From Work IQ", "Source type", "Confirmed", "Asked", "Defaulted"):
        assert marker in report, marker


def test_work_iq_findings_are_filtered_to_the_named_customer_or_process():
    """Live run 15/12: an internal demo got 23 Work IQ findings from other engagements (2 kept)."""
    section = _section(SKILL.read_text(encoding="utf-8"), "### Step 1a: Customer context from Work IQ")
    for marker in (
        "only about the named customer or process",
        "Discard",
        "does not mention the named customer or the exact process",
        "clearly about this demo or process",
        "nothing specific found",
        "only the kept rows",
        "discarded",
        "Never surface another customer's name or details",
    ):
        assert marker in section, marker
    # The filter runs before anything is shown, not as an SE clean-up afterwards.
    assert section.index("Discard") < section.index("Show what was kept")
    report = _section(TEMPLATE.read_text(encoding="utf-8"), "### Customer context report")
    assert "Discarded" in report
