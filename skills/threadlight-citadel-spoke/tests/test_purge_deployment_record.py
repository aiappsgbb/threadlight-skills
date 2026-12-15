"""A7 (live run 15/12): with useTargetAzureKeyVault=false the APIM key stays in the
subscription-scope deployment record outputs. The scripted step deletes the record
right after a successful deploy and proves with `az deployment sub show` it is gone.

Offline only: `az` is simulated, no Azure call.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "references" / "python"))

import purge_deployment_record as purge  # noqa: E402

KEY = "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4"
OUTPUTS = {"endpoints": {"type": "Array", "value": [{"code": "LLM", "endpoint": "https://apim/x", "apiKey": KEY}]}}


class Az:
    def __init__(self, *, sub_gone_after_delete=True, nested=None, show_state="Succeeded"):
        self.calls, self.deleted, self.nested = [], set(), list(nested or [])
        self.sub_gone_after_delete, self.show_state = sub_gone_after_delete, show_state

    def __call__(self, cmd):
        self.calls.append(cmd)
        args = cmd[1:]
        name = args[args.index("--name") + 1] if "--name" in args else None
        if args[:3] == ["deployment", "sub", "show"]:
            if name in self.deleted and self.sub_gone_after_delete:
                return 3, "", f"(DeploymentNotFound) Deployment '{name}' could not be found."
            return 0, json.dumps({"name": name, "properties": {"provisioningState": self.show_state,
                                                               "outputs": OUTPUTS}}), ""
        if args[:3] == ["deployment", "sub", "delete"]:
            self.deleted.add(name)
            return 0, "", ""
        if args[:3] == ["deployment", "group", "list"]:
            return 0, json.dumps([n for n in self.nested if n not in self.deleted]), ""
        if args[:3] == ["deployment", "group", "delete"]:
            self.deleted.add(name)
            return 0, "", ""
        return 2, "", "unexpected az call"


def test_deletes_the_record_and_proves_it_is_gone(capsys):
    az = Az()
    code = purge.main(["--deployment-name", "v6live-hr-contract", "--subscription", "sub-1"], runner=az)
    report = json.loads(capsys.readouterr().out)
    assert code == 0 and report["status"] == "deleted-and-verified"
    assert report["secret_outputs"] == ["endpoints[0].apiKey"]
    assert ["az", "deployment", "sub", "delete", "--name", "v6live-hr-contract", "--subscription", "sub-1"] in az.calls
    assert az.calls[-1][:4] == ["az", "deployment", "sub", "show"]  # the proof is the last call
    assert KEY not in json.dumps(report)  # never echoes the key


def test_nested_records_in_the_hub_resource_groups_are_deleted_and_verified(capsys):
    az = Az(nested=["v6live-hr-contract-apim", "v6live-hr-contract-product"])
    code = purge.main(["--deployment-name", "v6live-hr-contract", "--hub-subscription", "hub-sub",
                       "--hub-resource-group", "rg-citadel-hub-01"], runner=az)
    report = json.loads(capsys.readouterr().out)
    assert code == 0 and sorted(report["nested_deleted"]) == ["v6live-hr-contract-apim", "v6live-hr-contract-product"]


def test_fails_when_the_record_is_still_there(capsys):
    code = purge.main(["--deployment-name", "c"], runner=Az(sub_gone_after_delete=False), sleep=lambda _s: None)
    assert code == 1 and json.loads(capsys.readouterr().out)["status"] == "still-present"


def test_refuses_a_deployment_that_did_not_succeed(capsys):
    code = purge.main(["--deployment-name", "c"], runner=Az(show_state="Running"))
    assert code == 1 and "Running" in json.loads(capsys.readouterr().out)["detail"]


def test_skill_names_the_scripted_step():
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    assert "references/python/purge_deployment_record.py" in text and "az deployment sub show" in text
