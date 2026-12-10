"""The presenter deployment pin follows the official azure-skills guide.

Frozen incumbent contracts (for example the library's returns-triage
presenter contract) keep validating against the exact legacy awesome-gbb pin.
"""
import copy
import json
from pathlib import Path

import pytest

from skills._shared import presenter
from skills._shared.tests.test_presenter import pilot, write


ROOT = Path(__file__).resolve().parents[3]
SHARED = ROOT / "skills/_shared"
LOCK = json.loads((SHARED / "official-skills-lock.json").read_text())
LEGACY = {
    "repository": "aiappsgbb/awesome-gbb",
    "commit": "2a29e084882a52e74b94def3ee9bb32b73592e60",
    "path": "skills/foundry-hosted-agents/SKILL.md",
}
DEPLOY_GUIDE = "microsoft-foundry/foundry-agent/deploy/deploy.md"
PREVIOUS_OFFICIAL = {
    "repository": "microsoft/azure-skills",
    "tag": "v1.2.77",
    "commit": "74f27068b21b85807e35ae69ab3976756b060c03",
    "path": ".github/plugins/azure-skills/skills/microsoft-foundry/foundry-agent/deploy/deploy.md",
    "sha256": "54d7725d5f33238cd36fc6c00f468be67ee560d26849f8d32699ac4dd51cba50",
}
PREVIOUS_OFFICIAL_V1279 = {
    "repository": "microsoft/azure-skills",
    "tag": "v1.2.79",
    "commit": "344bd5b3e041445237de09007ef62f4b3c51805d",
    "path": ".github/plugins/azure-skills/skills/microsoft-foundry/foundry-agent/deploy/deploy.md",
    "sha256": "54d7725d5f33238cd36fc6c00f468be67ee560d26849f8d32699ac4dd51cba50",
}
PREVIOUS_OFFICIAL_V12113 = {
    "repository": "microsoft/azure-skills",
    "tag": "v1.2.113",
    "commit": "3c89228484f4a9241d255ec7c703976d13277c2d",
    "path": ".github/plugins/azure-skills/skills/microsoft-foundry/foundry-agent/deploy/deploy.md",
    "sha256": "c44eecde5f0e161592a51e2f38e5b13e45897e5dee16c47212bbe5414971cb71",
}


def _contract(tmp_path, guidance):
    contract = pilot(tmp_path)
    contract["deployment"]["guidance"] = guidance
    write(tmp_path, presenter.CONTRACT, contract)
    return contract


def test_pin_is_the_locked_official_foundry_deploy_guide():
    pin = json.loads((SHARED / "presenter-deployment-pin.json").read_text())
    plugin = LOCK["plugins"]["azure@azure-skills"]
    skill, _, rel = DEPLOY_GUIDE.partition("/")
    assert pin == presenter.DEPLOYMENT_PIN
    assert pin["repository"] == LOCK["repository"] == "microsoft/azure-skills"
    assert pin["tag"] == LOCK["tag"] and pin["commit"] == LOCK["commit"]
    assert pin["path"] == f"{plugin['root']}/skills/{DEPLOY_GUIDE}"
    assert pin["sha256"] == plugin["skills"][skill]["files"][rel]
    assert "awesome-gbb" not in json.dumps(pin)


def test_new_contracts_validate_with_the_official_pin(tmp_path):
    _contract(tmp_path, copy.deepcopy(presenter.DEPLOYMENT_PIN))
    presenter.load_contract(tmp_path)


@pytest.mark.parametrize("previous", [PREVIOUS_OFFICIAL, PREVIOUS_OFFICIAL_V1279, PREVIOUS_OFFICIAL_V12113])
def test_contracts_written_against_a_previous_official_release_still_validate(tmp_path, previous):
    """2.19.0 pilots copied the v1.2.77 pin, 2.19.1-2.20.x the v1.2.79 pin, 2.21.0-2.81.x the v1.2.113 pin.

    The deploy guide changed at v1.2.113 and again by v1.2.147, so each stays read-only accepted
    with its own sha256.
    """
    assert previous["sha256"] != presenter.DEPLOYMENT_PIN["sha256"]
    _contract(tmp_path, dict(previous))
    presenter.load_contract(tmp_path)
    assert previous in presenter.LEGACY_DEPLOYMENT_PINS


def test_frozen_incumbent_legacy_pin_still_validates(tmp_path):
    _contract(tmp_path, dict(LEGACY))
    presenter.load_contract(tmp_path)
    assert LEGACY in presenter.LEGACY_DEPLOYMENT_PINS


@pytest.mark.parametrize("guidance", [
    {**LEGACY, "commit": "0" * 40},
    {**LEGACY, "path": "skills/foundry-hosted-agents/README.md"},
    {**LEGACY, "sha256": "0" * 64},
    {k: v for k, v in LEGACY.items() if k != "path"},
    {"repository": "microsoft/azure-skills", "commit": "74f27068b21b85807e35ae69ab3976756b060c03",
     "path": "skills/microsoft-foundry/SKILL.md"},
    None,
])
def test_any_other_guidance_is_rejected(tmp_path, guidance):
    official = copy.deepcopy(presenter.DEPLOYMENT_PIN)
    _contract(tmp_path, guidance)
    with pytest.raises(ValueError, match="deployment-guidance-pin-mismatch"):
        presenter.load_contract(tmp_path)
    if guidance is not None:
        _contract(tmp_path, {**official, "sha256": "0" * 64})
        with pytest.raises(ValueError, match="deployment-guidance-pin-mismatch"):
            presenter.load_contract(tmp_path)


def test_legacy_pins_are_read_only_acceptance_with_reasons():
    data = json.loads((SHARED / "presenter-deployment-pin-legacy.json").read_text())
    assert data["schema"] == "threadlight-presenter-deployment-pin-legacy/v1"
    assert [entry["guidance"] for entry in data["accepted"]] == [LEGACY, PREVIOUS_OFFICIAL, PREVIOUS_OFFICIAL_V1279,
                                                                     PREVIOUS_OFFICIAL_V12113]
    for entry in data["accepted"]:
        assert "new contracts" in entry["reason"]
    assert presenter.LEGACY_DEPLOYMENT_PINS == [LEGACY, PREVIOUS_OFFICIAL, PREVIOUS_OFFICIAL_V1279,
                                                PREVIOUS_OFFICIAL_V12113]


def test_docs_name_the_official_guide_and_the_native_sdk_gap():
    doc = (ROOT / "docs/presenter-ready.md").read_text()
    assert "microsoft/azure-skills" in doc and LOCK["commit"] in doc
    assert "awesome-gbb's hosted-agent guide at an immutable commit" not in doc
    assert "presenter-deployment-pin-legacy.json" in doc
    assert "references/hosted-agent/maf" in doc


def test_incumbent_adoption_guide_keeps_legacy_guidance_unrewritten():
    guide = (ROOT / "skills/threadlight-deploy/references/presenter-adoption.md").read_text()
    flat = " ".join(guide.split())
    assert "presenter-deployment-pin-legacy.json" in flat
    assert "keep `deployment.guidance` equal to that pin" not in flat
    assert "keeps its existing guidance object" in flat
    assert "Only new contracts copy" in flat
