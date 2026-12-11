"""Tests for the threadlight-qualify skill (`qualify.py`)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = SKILL_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import qualify  # noqa: E402
from qualify import QualificationError, run_qualification, PROVENANCE_VALUES  # noqa: E402

FIXTURES = SKILL_ROOT / "references" / "fixtures" / "sample-qualification"
PINNED = "2026-06-12T12:00:00+00:00"


def _profile() -> dict:
    return json.loads((FIXTURES / "profile.json").read_text())


def _profile_with_roi() -> dict:
    return json.loads((FIXTURES / "profile-with-roi.json").read_text())


def _run(profile, tmp_path, generated_at=PINNED):
    return run_qualification(profile, output_dir=tmp_path, generated_at=generated_at)


# ---------------------------------------------------------------------------
# Validation — writes nothing on failure
# ---------------------------------------------------------------------------

def test_missing_annual_volume_writes_no_files(tmp_path):
    profile = _profile()
    del profile["annual_transaction_volume"]
    with pytest.raises(QualificationError):
        _run(profile, tmp_path)
    assert not (tmp_path / "qualification").exists()


def test_missing_any_required_field_writes_nothing(tmp_path):
    for field in qualify.REQUIRED_FIELDS:
        profile = _profile()
        profile.pop(field, None)
        target = tmp_path / field
        with pytest.raises(QualificationError):
            _run(profile, target)
        assert not (target / "qualification").exists()


def test_non_positive_volume_rejected(tmp_path):
    profile = _profile()
    profile["annual_transaction_volume"] = 0
    with pytest.raises(QualificationError):
        _run(profile, tmp_path)
    assert not (tmp_path / "qualification").exists()


# ---------------------------------------------------------------------------
# Happy path — files written
# ---------------------------------------------------------------------------

def test_writes_core_artifacts(tmp_path):
    result = _run(_profile(), tmp_path)
    outdir = tmp_path / "qualification"
    assert (outdir / "sizing.md").exists()
    assert (outdir / "sizing-manifest.json").exists()
    assert (outdir / "discovery.md").exists()
    # No ROI inputs → no roi.md
    assert not (outdir / "roi.md").exists()
    assert result["roi_written"] is False


def test_discovery_declares_no_live_probe(tmp_path):
    _run(_profile(), tmp_path)
    text = (tmp_path / "qualification" / "discovery.md").read_text()
    assert "no live discovery" in text.lower()


# ---------------------------------------------------------------------------
# Determinism
# ---------------------------------------------------------------------------

def test_sizing_manifest_bytes_deterministic(tmp_path):
    a = tmp_path / "a"
    b = tmp_path / "b"
    _run(_profile(), a)
    _run(_profile(), b)
    bytes_a = (a / "qualification" / "sizing-manifest.json").read_bytes()
    bytes_b = (b / "qualification" / "sizing-manifest.json").read_bytes()
    assert bytes_a == bytes_b


# ---------------------------------------------------------------------------
# Provenance + hub/app separation
# ---------------------------------------------------------------------------

def test_every_assumption_has_allowed_provenance(tmp_path):
    result = _run(_profile(), tmp_path)
    assumptions = result["sizing_manifest"]["assumptions"]
    assert assumptions, "expected a non-empty assumptions ledger"
    for a in assumptions:
        assert a["provenance"] in PROVENANCE_VALUES, a


def test_hub_and_application_sizings_are_separate(tmp_path):
    result = _run(_profile(), tmp_path)
    sizings = result["sizing_manifest"]["sizings"]
    kinds = [s["kind"] for s in sizings]
    assert "citadel-hub" in kinds
    assert "threadlight-application" in kinds
    hub = [s for s in sizings if s["kind"] == "citadel-hub"]
    app = [s for s in sizings if s["kind"] == "threadlight-application"]
    assert len(hub) == 1
    # MVP + production application sizings
    assert {s["stage"] for s in app} == {"mvp", "production"}
    # Hub cost is estate-billed and separate (not folded into an app manifest)
    assert hub[0]["estate_billed"] is True
    assert "cost_manifest" not in hub[0]


def test_normalized_load_profile_present(tmp_path):
    result = _run(_profile(), tmp_path)
    lp = result["sizing_manifest"]["load_profile"]
    assert lp["monthly_transactions"] == pytest.approx(1200000 / 12)
    assert lp["workload_class"] == "chat-agent"
    assert lp["peak_requests_per_second"] > 0


# ---------------------------------------------------------------------------
# Optional ROI — positive and negative
# ---------------------------------------------------------------------------

def test_roi_written_only_with_both_inputs(tmp_path):
    result = _run(_profile_with_roi(), tmp_path)
    assert result["roi_written"] is True
    assert (tmp_path / "qualification" / "roi.md").exists()


def test_roi_positive(tmp_path):
    profile = _profile_with_roi()
    profile["current_annual_cost_usd"] = 8000000
    profile["current_handling_minutes_per_transaction"] = 15
    _run(profile, tmp_path)
    text = (tmp_path / "qualification" / "roi.md").read_text()
    assert "ROI is positive" in text


def test_roi_negative(tmp_path):
    profile = _profile_with_roi()
    profile["current_annual_cost_usd"] = 1000
    profile["current_handling_minutes_per_transaction"] = 0.1
    _run(profile, tmp_path)
    text = (tmp_path / "qualification" / "roi.md").read_text()
    assert "ROI is negative" in text


def test_roi_absent_without_handling_minutes(tmp_path):
    profile = _profile_with_roi()
    del profile["current_handling_minutes_per_transaction"]
    result = _run(profile, tmp_path)
    assert result["roi_written"] is False
    assert not (tmp_path / "qualification" / "roi.md").exists()


def test_roi_net_excludes_labor_savings_no_double_count(tmp_path):
    """Net benefit is current − projected only; large labor savings must NOT be
    added into it (that would double-count savings the current cost reflects)."""
    profile = _profile_with_roi()
    # current < projected, but labor savings are enormous. If labor savings were
    # (wrongly) folded into net, ROI would read positive; conservatively it must
    # read negative because net = current − projected alone.
    profile["current_annual_cost_usd"] = 100000
    profile["current_handling_minutes_per_transaction"] = 30
    manifest = {
        "sizings": [
            {
                "kind": "threadlight-application",
                "stage": "production",
                "cost_manifest": {"totals": {"monthly_cost_current_usd": 20000.0}},
            }
        ]
    }
    text = qualify._render_roi_md(profile, manifest)
    low = text.lower()

    # projected annual = 20000 * 12 = 240000; net = 100000 − 240000 = −140000.
    # The exact net magnitude proves labor savings ($12.6M here) were NOT added.
    assert "ROI is negative" in text
    assert "$-140,000.00" in text  # net = current − projected (labor excluded)
    # Net formula is explicit and defined as current − projected only.
    assert "net = current annual cost" in low
    assert "projected annual solution cost" in low
    # Labor savings surface separately, flagged as excluded from net.
    assert "not included in net" in low
    assert "labor savings" in low


def test_roi_positive_net_is_current_minus_projected(tmp_path):
    profile = _profile_with_roi()
    profile["current_annual_cost_usd"] = 5000000
    profile["current_handling_minutes_per_transaction"] = 9
    manifest = {
        "sizings": [
            {
                "kind": "threadlight-application",
                "stage": "production",
                "cost_manifest": {"totals": {"monthly_cost_current_usd": 100000.0}},
            }
        ]
    }
    text = qualify._render_roi_md(profile, manifest)
    # net = 5,000,000 − (100000*12 = 1,200,000) = 3,800,000
    assert "ROI is positive" in text
    assert "$3,800,000.00" in text


# ---------------------------------------------------------------------------
# No discovery — qualify must not import azd/bicep/discover
# ---------------------------------------------------------------------------

def test_no_discovery_imports():
    src = (SCRIPTS / "qualify.py").read_text()
    # Guard against real discovery — imports/calls, not docstring prose.
    for banned in ("\nimport subprocess", "from discover", "\nimport discover", "discover_resources("):
        assert banned not in src, f"qualify.py must not reference {banned!r}"


# ---------------------------------------------------------------------------
# Foundry Copilot harness: fit verdict and its two cost lines (#232)
# ---------------------------------------------------------------------------

CLEAN_FIT = {
    "read_mostly": True,
    "citadel_model_path_required": False,
    "acs_in_process_pep_required": False,
    "foundry_memory_required": False,
    "voice_frontend_required": False,
    "consequential_write_seam": "function-tool",
}


def _harness_profile(**fit) -> dict:
    profile = _profile()
    profile["harness_fit"] = {**CLEAN_FIT, **fit}
    return profile


def _harness(tmp_path, profile):
    return _run(profile, tmp_path)["sizing_manifest"]["harness"]


def test_harness_is_not_assessed_without_fit_answers_and_questions_are_open(tmp_path):
    harness = _harness(tmp_path, _profile())
    assert harness["verdict"] == "not-assessed"
    discovery = (tmp_path / "qualification" / "discovery.md").read_text()
    assert "Copilot harness" in discovery
    for phrase in ("read-mostly", "Citadel", "consequential writes", "region", "Memory", "voice"):
        assert phrase in discovery, phrase


def test_clean_fit_answers_give_a_fit_verdict_using_the_pinned_region(tmp_path):
    harness = _harness(tmp_path, _harness_profile())
    assert harness["verdict"] == "fit", harness
    assert harness["reasons"] == []
    assert harness["fit_answers"]["region"] == "swedencentral"


@pytest.mark.parametrize("override,disqualifier", [
    ({"citadel_model_path_required": True}, "citadel-model-path-required"),
    ({"acs_in_process_pep_required": True}, "acs-in-process-pep-required"),
    ({"foundry_memory_required": True}, "foundry-memory-required"),
    ({"voice_frontend_required": True}, "voice-frontend-required"),
    ({"region": "eastus2"}, "region-not-supported"),
    ({"consequential_write_seam": "direct-api"}, "consequential-write-without-function-or-governed-mcp"),
    ({"foundry_memory_required": None}, "foundry-memory-required"),
])
def test_any_disqualifier_gives_not_fit_with_its_reason(tmp_path, override, disqualifier):
    harness = _harness(tmp_path, _harness_profile(**override))
    assert harness["verdict"] == "not-fit"
    assert disqualifier in harness["disqualifiers"]
    assert any(reason.startswith(disqualifier) for reason in harness["reasons"])


def test_not_read_mostly_is_an_advisory_not_a_disqualifier(tmp_path):
    harness = _harness(tmp_path, _harness_profile(read_mostly=False))
    assert harness["verdict"] == "fit"
    assert any("read-mostly" in note for note in harness["advisories"])


def test_both_harness_cost_lines_are_labelled_estimated_by_default(tmp_path):
    manifest = _run(_harness_profile(), tmp_path)["sizing_manifest"]
    lines = {line["id"]: line for line in manifest["harness"]["cost_lines"]}
    assert set(lines) == {"harness-model-tokens", "harness-sandbox"}
    for line in lines.values():
        assert line["label"] == "estimated"
        assert line["monthly_usd_low"] <= line["monthly_usd_high"]
        assert line["basis"]
    sandbox = lines["harness-sandbox"]
    # USD 0.0994/vCPU-h + 0.0118/GiB-h (documented) at the observed 1 vCPU / 2.2 GiB (tested).
    assert sandbox["usd_per_active_hour"] == pytest.approx(0.12536)
    monthly_tx = manifest["load_profile"]["monthly_transactions"]
    assert sandbox["monthly_usd_low"] == pytest.approx(monthly_tx * 37 / 3600 * 0.12536, rel=1e-6)
    assert "idle" in sandbox["basis"].lower()
    sizing = (tmp_path / "qualification" / "sizing.md").read_text()
    assert "## Foundry Copilot harness (preview)" in sizing
    assert sizing.count("| estimated |") >= 2


def test_measured_inputs_turn_each_line_measured(tmp_path):
    profile = _harness_profile()
    profile["harness_measured"] = {"model_tokens_usd_per_task": 0.044, "sandbox_active_seconds_per_task": 40}
    manifest = _run(profile, tmp_path)["sizing_manifest"]
    lines = {line["id"]: line for line in manifest["harness"]["cost_lines"]}
    monthly_tx = manifest["load_profile"]["monthly_transactions"]
    assert lines["harness-model-tokens"]["label"] == "measured"
    assert lines["harness-model-tokens"]["monthly_usd_low"] == pytest.approx(monthly_tx * 0.044)
    assert lines["harness-sandbox"]["label"] == "measured"
    assert lines["harness-sandbox"]["monthly_usd_high"] == pytest.approx(monthly_tx * 40 / 3600 * 0.12536)


def test_harness_recommendations_size_tpm_and_keep_subagents_off(tmp_path):
    harness = _harness(tmp_path, _harness_profile())
    recs = harness["recommendations"]
    assert recs["min_tpm"] == 40 * 300_000
    assert recs["subagents"] == "off"


def test_harness_fit_answers_are_validated(tmp_path):
    profile = _profile()
    profile["harness_fit"] = ["not", "an", "object"]
    with pytest.raises(QualificationError):
        _run(profile, tmp_path)
    assert not (tmp_path / "qualification").exists()


def test_harness_block_matches_the_sizing_manifest_schema(tmp_path):
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads((SKILL_ROOT / "references" / "sizing-manifest.schema.json").read_text())
    for profile in (_profile(), _harness_profile(region="eastus2")):
        manifest = _run(profile, tmp_path / profile.get("pinned_region", "x") / str(len(profile)))["sizing_manifest"]
        jsonschema.validate(manifest, schema)
        assert "harness" in schema["properties"]


# ---------------------------------------------------------------------------
# Foundry autopilot (preview): fit verdict, prerequisites, licensing basis
# ---------------------------------------------------------------------------

AUTOPILOT_FIT = {
    "acts_as_itself_in_m365": True,
    "pattern": "group",
    "channel_path": "native-activity",
    "m365_write_seam": "governed-mcp",
    "manager_named": True,
    "frontier_enrolled": True,
    "agent365_terms_accepted": True,
    "m365_copilot_or_agent365_license": True,
    "frontier_seat_available": True,
    "tenant_admin_approver": "ai-administrator",
}


def _autopilot(tmp_path, **fit):
    profile = _profile()
    profile["autopilot_fit"] = {**AUTOPILOT_FIT, **fit}
    return _run(profile, tmp_path)["sizing_manifest"]["autopilot"]


def test_autopilot_is_not_assessed_by_default_and_never_an_opt_in(tmp_path):
    block = _run(_profile(), tmp_path)["sizing_manifest"]["autopilot"]
    assert block["verdict"] == "not-assessed"
    assert "item 2e" in block["opt_in_required"]
    assert (tmp_path / "qualification" / "discovery.md").read_text().count("autopilot_fit.") >= 5


def test_clean_autopilot_answers_are_fit_and_publish_ready(tmp_path):
    block = _autopilot(tmp_path)
    assert block["verdict"] == "fit", block
    assert block["publish_ready"] is True
    assert block["agent_kind"] == "autopilot"
    assert "one Frontier seat per hired instance" in block["licensing"]
    assert "not documented" in block["licensing"]


def test_autopilot_not_acting_as_itself_points_to_assistive_or_background(tmp_path):
    block = _autopilot(tmp_path, acts_as_itself_in_m365=False)
    assert block["verdict"] == "not-fit"
    assert "not-acting-as-itself-in-m365" in block["disqualifiers"]
    assert block["agent_kind"] == "assistive-or-background-service"


def test_unknown_tenant_prerequisites_keep_the_design_but_not_publish_ready(tmp_path):
    block = _autopilot(tmp_path, frontier_enrolled=None, frontier_seat_available=False)
    assert block["verdict"] == "fit"
    assert block["publish_ready"] is False
    assert block["pending_prerequisites"] == ["frontier-enrolled", "frontier-seat-available"]
    md = (tmp_path / "qualification" / "sizing.md").read_text()
    assert "Foundry autopilot (preview)" in md and "frontier-seat-available" in md


def test_autopilot_fit_must_be_an_object(tmp_path):
    profile = _profile()
    profile["autopilot_fit"] = ["no"]
    with pytest.raises(QualificationError, match="autopilot_fit"):
        _run(profile, tmp_path)
