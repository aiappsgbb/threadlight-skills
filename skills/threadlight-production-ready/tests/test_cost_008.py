"""Tests for COST-008 — advisory token budget (SPEC § 12 `token_budget:`).

COST-008 never blocks: it is advisory (always visible, never scored, never
counted in verification coverage or the go-live recommendation) and only
reports `pass` or `not-verified`.
  * no `token_budget:` block in SPEC § 12                      → not-verified
  * block declared, evidence missing / absent / outside repo   → not-verified
  * block declared and its evidence file exists in the repo    → pass
"""
from __future__ import annotations

import importlib.util
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "production_ready.py"

_spec = importlib.util.spec_from_file_location("production_ready", SCRIPT)
mod = importlib.util.module_from_spec(_spec)
sys.modules.setdefault("production_ready", mod)
_spec.loader.exec_module(mod)

SPEC_HEAD = "# SPEC\n\n## 12. Production Readiness\n\n- **target_posture**: `agt-only`\n\n"
SPEC_TAIL = "\n## 13. Assumptions & Open Questions\n\ntoken_budget: stray\n"
# A later, unnumbered H2 also ends § 12.
SPEC_OTHER = "\n## Appendix\n\n```yaml\ntoken_budget:\n  tool_surface: eager\n  evidence: evals/token-usage.json\n```\n"


def _budget(evidence: str | None) -> str:
    lines = [
        "```yaml",
        "token_budget:",
        "  tool_surface: eager            # eager | deferred | mixed",
        "  tool_definition_tokens: 3400",
        "  cache_strategy: automatic",
        "  max_output_tokens: 2000",
    ]
    if evidence is not None:
        lines.append(f"  evidence: {evidence}")
    lines.append("```")
    return "\n".join(lines) + "\n"


def _ctx(spec_text: str, files: dict[str, str] | None = None):
    tmp = Path(tempfile.mkdtemp())
    for rel, body in (files or {}).items():
        path = tmp / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
    return mod.RepoContext(
        root=tmp, bicep_files=[], src_files=[], test_files=[], spec_text=spec_text,
        spec_12={}, spec_11b={}, azure_yaml_text="", docs_text="", azd_env={},
        manifest={}, bicep_text="", src_text="", bicep_graph=mod.BicepGraph(resources=[], source_files=[]),
    )


def _cost_008(ctx):
    found = [f for f in mod._check_cost_static(ctx) if f.id == "COST-008"]
    assert len(found) == 1
    return found[0]


def test_cost_008_is_advisory_not_experimental():
    entry = mod.FINDING_CATALOG["COST-008"]
    assert entry["pillar"] == "cost"
    assert entry["severity"] == "informational"
    assert entry.get("advisory") is True
    assert not entry.get("experimental")


def test_token_budget_after_a_later_h2_is_not_section_12():
    ctx = _ctx(SPEC_HEAD + SPEC_OTHER, {"evals/token-usage.json": "{}"})
    assert _cost_008(ctx).status == "not-verified"


def test_no_token_budget_in_section_12_is_not_verified():
    # A `token_budget:` outside § 12 does not count.
    f = _cost_008(_ctx(SPEC_HEAD + SPEC_TAIL))
    assert f.status == "not-verified"
    assert "token_budget" in f.detail
    assert "consumption-iq/references/token-economics/README.md" in f.detail


def test_declared_budget_without_evidence_is_not_verified():
    f = _cost_008(_ctx(SPEC_HEAD + _budget(None) + SPEC_TAIL))
    assert f.status == "not-verified"
    assert "not measured" in f.detail


def test_declared_budget_with_missing_or_escaping_evidence_is_not_verified():
    for path in ("evals/token-usage.json", "../outside.json", "/etc/hosts"):
        f = _cost_008(_ctx(SPEC_HEAD + _budget(path) + SPEC_TAIL))
        assert f.status == "not-verified", path


def test_declared_budget_with_evidence_passes_without_claiming_savings():
    ctx = _ctx(SPEC_HEAD + _budget("evals/token-usage.json") + SPEC_TAIL,
               {"evals/token-usage.json": "{}"})
    f = _cost_008(ctx)
    assert f.status == "pass"
    assert f.evidence_refs == ["evals/token-usage.json"]
    assert "advisory" in f.detail
    assert "eager" in f.detail and "automatic" in f.detail


def _manifest(rows, include_experimental=False):
    grouped = {}
    for fid, status in rows:
        finding = mod._mk_finding(fid, status)
        grouped.setdefault(finding.pillar, []).append(finding)
    return mod._build_manifest(
        posture={"declared": "agt-only", "detected": None, "resolved": "agt-only"},
        pillar_results_raw=grouped, pillar_results_waived=grouped, evidence=[],
        not_verified=[f for fs in grouped.values() for f in fs if f.status == "not-verified"],
        waivers={}, tiers={0: True}, warnings=[], agt_profile="none", safe_check_ref={},
        quick=False, static_only=True, include_experimental=include_experimental,
    )


def test_cost_008_never_changes_score_coverage_or_recommendation_but_stays_visible():
    base = [("COST-001", "pass"), ("COST-003", "pass"), ("COST-004", "pass"),
            ("COST-005", "pass"), ("COST-006", "not-verified")]
    for include_experimental in (False, True):
        without = _manifest(base, include_experimental)
        for status in ("not-verified", "pass"):
            with_adv = _manifest(base + [("COST-008", status)], include_experimental)
            for key in ("score", "verification_coverage", "verification_debt", "go_live_recommendation"):
                assert with_adv[key] == without[key], (key, status, include_experimental)
            cost = next(p for p in with_adv["pillars"] if p["pillar"] == "cost")
            assert "COST-008" in [f["id"] for f in cost["findings"]]
            assert cost["score_raw"] == next(p for p in without["pillars"] if p["pillar"] == "cost")["score_raw"]
