"""F-03 region fallback follows the SPEC region policy (gap review 2026-12, A4, decision D3).

A quota fallback must not move every project to US regions: production-bound
pilots stop and ask, a declared SPEC § 12 residency keeps the fallback inside
its geography, and only demo-sandbox / customer-pilot move on their own.
"""
from __future__ import annotations

import re
from pathlib import Path

AUTO = Path(__file__).resolve().parents[1]
SKILL = (AUTO / "SKILL.md").read_text(encoding="utf-8")


def _f03_row() -> str:
    return next(line for line in SKILL.splitlines() if "(F-03)" in line and line.startswith("|"))


def test_f03_recovery_reads_the_region_policy_first():
    row = _f03_row()
    for token in ("deployment_target", "residency", "production-bound", "HARD STOP", "demo-sandbox",
                  "customer-pilot", "SPEC § 12"):
        assert token in row, token


def test_us_fallback_is_only_for_projects_without_residency():
    row = _f03_row()
    us = row.index("`westus3`")
    assert "without" in row[:us] and "residency" in row[:us]
    region = next(line for line in SKILL.splitlines() if line.startswith("- **Region**"))
    assert "residency" in region and "production-bound" in region


def test_region_policy_section_maps_residency_to_a_geography():
    section = SKILL[SKILL.index("### Region fallback policy"):]
    section = section[:section.index("\n## ")]
    assert "EU" in section and "EFTA" in section and "eu-data-boundary" in section
    assert "recovery_events" in section and "docs/auto-run.md" in section


def test_scenarios_do_not_promise_an_unconditional_us_fallback():
    for scenario in sorted((AUTO / "references" / "scenarios").glob("*.md")):
        for line in scenario.read_text(encoding="utf-8").splitlines():
            if line.startswith("| Region |"):
                assert re.search(r"region (fallback )?policy", line, re.I), (scenario.name, line)
