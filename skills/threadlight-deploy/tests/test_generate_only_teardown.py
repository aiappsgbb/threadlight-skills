"""v6 item 12: teardown that deletes in the right order and verifies.

Field test: the private resource groups stayed alive until the soft-deleted
Foundry accounts were purged. generate-only ships ``scripts/teardown.py``: dry
run by default, ``--yes`` deletes agent -> container apps -> private endpoints
-> Foundry accounts (delete + purge) -> resource group, then verifies with
``az group exists`` and ``az cognitiveservices account list-deleted``. It never
touches a reused resource or a resource group it does not own. az and azd are
replaced by a fake here: offline only, never executed against Azure.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from test_generate_only_v6_correctness import _ok, _project

SUB = "00000000-0000-0000-0000-000000000000"
RG = "rg-pilot-dev"
ENV = "pilot-dev"


def _res(kind, name, tag=ENV, rg=RG, location="swedencentral"):
    rid = f"/subscriptions/{SUB}/resourceGroups/{rg}/providers/{kind}/{name}"
    return {"id": rid, "name": name, "type": kind, "location": location,
            "tags": {"azd-env-name": tag} if tag else {}}


ACCOUNT = _res("Microsoft.CognitiveServices/accounts", "ai-pilot")
RESOURCES = [
    _res("Microsoft.App/containerApps", "ca-mcp"),
    _res("Microsoft.App/containerApps", "ca-workspace"),
    _res("Microsoft.Network/privateEndpoints", "pe-ai"),
    ACCOUNT,
    _res("Microsoft.Storage/storageAccounts", "stpilot"),
]


class FakeCli:
    def __init__(self, resources=RESOURCES, group_tag=ENV, env_extra="", exists="false", deleted=None):
        self.calls: list[list[str]] = []
        self.resources, self.group_tag, self.exists = resources, group_tag, exists
        self.deleted = deleted if deleted is not None else []
        self.env = (f'AZURE_ENV_NAME="{ENV}"\nAZURE_RESOURCE_GROUP="{RG}"\nAZURE_SUBSCRIPTION_ID="{SUB}"\n'
                    + env_extra)

    def __call__(self, cmd):
        self.calls.append(cmd)
        if cmd[:3] == ["azd", "env", "get-values"]:
            return 0, self.env
        if cmd[:3] == ["az", "resource", "list"]:
            return 0, json.dumps(self.resources)
        if cmd[:3] == ["az", "group", "show"]:
            return 0, json.dumps({"name": RG, "tags": {"azd-env-name": self.group_tag} if self.group_tag else {}})
        if cmd[:3] == ["az", "group", "exists"]:
            return 0, self.exists + "\n"
        if cmd[:4] == ["az", "cognitiveservices", "account", "list-deleted"]:
            return 0, json.dumps(self.deleted)
        return 0, ""

    def mutations(self):
        return [c for c in self.calls if c[:4] != ["azd", "env", "get-values"] and not (
            c[:3] in (["az", "resource", "list"], ["az", "group", "show"], ["az", "group", "exists"])
            or c[:4] == ["az", "cognitiveservices", "account", "list-deleted"])]


def _teardown(tmp_path, monkeypatch, fake, *args, reuse: tuple[str, ...] = ()):
    project = _ok(_project(tmp_path), tmp_path, *reuse)
    spec = importlib.util.spec_from_file_location(f"teardown_{id(fake)}", project / "scripts" / "teardown.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "run", fake)
    return module.main(list(args))


def _labels(fake):
    out = []
    for c in fake.mutations():
        if c[:4] == ["azd", "ai", "agent", "delete"]:
            out.append("agent")
        elif c[:3] == ["az", "containerapp", "delete"]:
            out.append("aca:" + c[c.index("-n") + 1])
        elif c[:3] == ["az", "network", "private-endpoint"]:
            out.append("pe:" + c[c.index("-n") + 1])
        elif c[:4] == ["az", "cognitiveservices", "account", "delete"]:
            out.append("account:" + c[c.index("-n") + 1])
        elif c[:4] == ["az", "cognitiveservices", "account", "purge"]:
            out.append("purge:" + c[c.index("-n") + 1] + "@" + c[c.index("-l") + 1])
        elif c[:3] == ["az", "group", "delete"]:
            out.append("rg:" + c[c.index("-n") + 1])
        else:
            out.append(" ".join(c))
    return out


def test_dry_run_is_the_default_and_deletes_nothing(tmp_path, monkeypatch, capsys):
    fake = FakeCli()
    assert _teardown(tmp_path, monkeypatch, fake) == 0
    assert fake.mutations() == []
    out = capsys.readouterr().out
    assert "DRY RUN" in out and "Would delete, in order:" in out and "Will not touch:" in out
    assert "az group delete -n rg-pilot-dev" in out


def test_yes_deletes_in_order_then_verifies(tmp_path, monkeypatch, capsys):
    fake = FakeCli()
    assert _teardown(tmp_path, monkeypatch, fake, "--yes") == 0
    assert _labels(fake) == ["agent", "aca:ca-mcp", "aca:ca-workspace", "pe:pe-ai", "account:ai-pilot",
                             "purge:ai-pilot@swedencentral", f"rg:{RG}"]
    assert ["azd", "ai", "agent", "delete", "order-returns-agent", "--force", "--no-prompt"] in fake.calls
    verify = [c for c in fake.calls if c[:3] == ["az", "group", "exists"]
              or c[:4] == ["az", "cognitiveservices", "account", "list-deleted"]]
    assert len(verify) == 2 and fake.calls.index(verify[0]) > fake.calls.index(fake.mutations()[-1])
    assert "verified" in capsys.readouterr().out


def test_verification_failure_is_reported(tmp_path, monkeypatch, capsys):
    left = [{"name": "ai-pilot", "id": f"/subscriptions/{SUB}/providers/Microsoft.CognitiveServices/locations/"
                                      f"swedencentral/resourceGroups/{RG}/deletedAccounts/ai-pilot"}]
    fake = FakeCli(exists="true", deleted=left)
    assert _teardown(tmp_path, monkeypatch, fake, "--yes") == 1
    err = capsys.readouterr().err
    assert f"resource group {RG} still exists" in err and "ai-pilot not purged" in err


def test_reused_project_in_the_same_group_is_never_deleted(tmp_path, monkeypatch, capsys):
    reused = f"/subscriptions/{SUB}/resourceGroups/{RG}/providers/Microsoft.CognitiveServices/accounts/ai-pilot"
    fake = FakeCli(env_extra=f'THREADLIGHT_EXISTING_PROJECT_ID="{reused}/projects/shared"\n')
    assert _teardown(tmp_path, monkeypatch, fake, "--yes") == 0
    labels = _labels(fake)
    assert "account:ai-pilot" not in labels and not any(x.startswith("purge:") for x in labels)
    assert not any(x.startswith("rg:") for x in labels)
    out = capsys.readouterr().out
    assert "reused resource" in out and "holds a reused resource" in out


def test_baked_reuse_ids_are_respected(tmp_path, monkeypatch):
    other = f"/subscriptions/{SUB}/resourceGroups/rg-shared/providers/Microsoft.CognitiveServices/accounts/ai-shared"
    fake = FakeCli()
    rc = _teardown(tmp_path, monkeypatch, fake, reuse=("--existing-project", f"{other}/projects/proj-shared",
                                                       "--existing-model-deployment", "gpt-6-luna"))
    assert rc == 0
    script = (tmp_path / "order-returns" / "scripts" / "teardown.py").read_text()
    assert other in script


def test_foreign_resources_or_tag_keep_the_resource_group(tmp_path, monkeypatch, capsys):
    fake = FakeCli(resources=RESOURCES + [_res("Microsoft.KeyVault/vaults", "kv-team", tag="")])
    assert _teardown(tmp_path / "a", monkeypatch, fake, "--yes") == 0
    assert not any(x.startswith("rg:") for x in _labels(fake))
    assert "kv-team: not tagged azd-env-name=pilot-dev" in capsys.readouterr().out
    fake = FakeCli(group_tag="someone-else")
    assert _teardown(tmp_path / "b", monkeypatch, fake, "--yes") == 0
    assert not any(x.startswith("rg:") for x in _labels(fake))


def test_missing_azd_environment_refuses(tmp_path, monkeypatch, capsys):
    fake = FakeCli()
    fake.env = ""
    assert _teardown(tmp_path, monkeypatch, fake, "--yes") == 2
    assert fake.mutations() == []


def test_a_failed_delete_stops_before_the_next_step(tmp_path, monkeypatch):
    fake = FakeCli()
    original = fake.__call__

    def failing(cmd):
        if cmd[:3] == ["az", "network", "private-endpoint"]:
            fake.calls.append(cmd)
            return 1, ""
        return original(cmd)

    assert _teardown(tmp_path, monkeypatch, failing, "--yes") == 3
    labels = _labels(fake)
    assert labels[-1] == "pe:pe-ai" and not any(x.startswith(("account:", "rg:")) for x in labels)
