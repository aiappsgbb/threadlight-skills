"""Tests for COST-008 — advisory token budget (SPEC § 12 `token_budget:`).

COST-008 never blocks: it is experimental (excluded from the score) and only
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


def test_cost_008_is_advisory_and_excluded_from_the_score():
    entry = mod.FINDING_CATALOG["COST-008"]
    assert entry["pillar"] == "cost"
    assert entry["severity"] == "informational"
    assert entry.get("experimental") is True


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


def test_cost_008_never_changes_the_cost_pillar_score():
    ctx = _ctx(SPEC_HEAD + SPEC_TAIL)
    findings = mod._check_cost_static(ctx)
    without = [f for f in findings if f.id != "COST-008"]
    assert mod._score_pillar(findings) == mod._score_pillar(without)
