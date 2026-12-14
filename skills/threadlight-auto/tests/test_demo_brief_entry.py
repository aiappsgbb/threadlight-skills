"""v6 items 1 and 2 at the threadlight-auto entry: one demo sentence in, a demo link out.

The SE writes a one-sentence brief with no skill names, flags or profiles. Auto
passes it to threadlight-design, which applies the Demo brief defaults (web
chat, public endpoints, synthetic data, no gateway) and the Work IQ customer
context step; every default stays overridable and the closing report gives the
demo URL, the How to demo it note and the customer context report. Offline
contract checks only.
"""
from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
AUTO_SKILL = REPO / "skills" / "threadlight-auto" / "SKILL.md"


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def _between(start: str, end: str) -> str:
    text = AUTO_SKILL.read_text(encoding="utf-8")
    i = text.index(start)
    return _flat(text[i:text.index(end, i + len(start))])


def test_freeform_demo_brief_reaches_the_demo_defaults():
    section = _between("### Freeform (default)", "### Structured (power-user override)")
    assert "open it from my laptop" in section
    for marker in ("Demo brief defaults", "demo-sandbox", "web chat", "--profile fast-poc",
                   "--profile private", "API-only", "Citadel", "no skill names, flags or profiles",
                   "Step 1a", "Work IQ", "skip Work IQ"):
        assert marker in section, marker


def test_structured_override_keeps_every_choice_open():
    section = _between("### Structured (power-user override)", "### Kratos-export entry path")
    for marker in ("mode:", "channel:", "network:", "gateway:", "workiq: skip"):
        assert marker in section, marker


def test_closing_report_gives_the_demo_link_and_customer_context():
    section = _between("## Closing report", "## When to use vs. NOT use")
    for marker in ("WORKSPACE_FQDN", "How to demo it", "Customer context", "Work IQ", "asked", "defaulted"):
        assert marker in section, marker
