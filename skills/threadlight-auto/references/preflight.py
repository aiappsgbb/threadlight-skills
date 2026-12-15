#!/usr/bin/env python3
"""threadlight-auto executable preflight: fail in minute one, not hour two.

Runs before anything is created and reports every gap with a one-line fix:

  cli           az, azd, bicep, uv, node, python versions + the azd ai agents extension
  signin        az and azd sign-in, and the expected subscription
  model_quota   free model quota in the region (`az cognitiveservices usage list`)
  aca_capacity  Container Apps in the region, read-only (deploy failure mode F-24);
                THREADLIGHT_ACA_CAPACITY_PROBE=off skips it, as in the private
                profile's preprovision hook
  roles         Owner, or Contributor + User Access Administrator, on the subscription
  packages      the configured pip index is reachable; when public PyPI is not,
                propose the corporate proxy (THREADLIGHT_PYPI_PROXY), never a default
  docker        only when azure.yaml builds an image locally (remote ACR build does not)

Read-only: it creates nothing and never changes the az/azd context.
Every probe can be skipped with `--skip-probe <name>` (repeatable).

Usage (from a workspace root):
  python3 .github/skills/threadlight-auto/references/preflight.py [--region R] [--model M]

Exit codes: 0 no blocking gap, 1 blocking gap. The report is written to
`.threadlight/preflight-probes.json`.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

PROBES = ("cli", "signin", "model_quota", "aca_capacity", "roles", "packages", "docker")
REPORT_PATH = ".threadlight/preflight-probes.json"
PUBLIC_PYPI = "https://pypi.org/simple/"
CAPACITY_ERROR = "ManagedEnvironmentCapacityHeavyUsageError"
# Region fallback policy default order (threadlight-auto SKILL.md); SPEC § 12 residency still applies.
DEFAULT_REGIONS = ("westus3", "eastus2", "northcentralus")
# SPEC § 12 residency -> the regions a fallback may use (same table as hooks/aca-region.sh). EU: EU and EFTA.
GEOGRAPHIES = {
    "EU": ("swedencentral", "germanywestcentral", "francecentral", "italynorth", "polandcentral", "spaincentral",
           "northeurope", "westeurope", "norwayeast", "switzerlandnorth"),
    "UK": ("uksouth", "ukwest"),
    "US": ("westus3", "eastus2", "northcentralus", "eastus", "centralus", "southcentralus", "westus2", "westus"),
    "INDIA": ("centralindia", "southindia"),
}
# An environment left in a non-terminal state this long counts as no capacity (live run 2026-12-15:
# create accepted, then `Updating` for about 30 minutes). THREADLIGHT_ACA_STUCK_MINUTES overrides it.
ACA_STUCK_MINUTES = 15
_ACA_TERMINAL = {"succeeded", "failed", "canceled", "cancelled", "deleting", "scheduledfordelete"}
# Without a configured capacity, the F-03 recovery margin.
MIN_FREE_QUOTA = 30

# Stage 0 minimums (threadlight-auto SKILL.md); (command, minimum, fix when missing, fix when old)
TOOLS = {
    "az": (["az", "version", "-o", "json"], (2, 86, 0),
           "install Azure CLI >= 2.86: https://learn.microsoft.com/cli/azure/install-azure-cli", "az upgrade"),
    "azd": (["azd", "version"], (1, 25, 4),
            "install azd >= 1.25.4: https://learn.microsoft.com/azure/developer/azure-developer-cli/install-azd",
            "upgrade azd >= 1.25.4: https://learn.microsoft.com/azure/developer/azure-developer-cli/install-azd"),
    "bicep": (["az", "bicep", "version"], (0, 43, 0), "az bicep install", "az bicep upgrade"),
    "uv": (["uv", "--version"], (0, 7, 0),
           "install uv: https://docs.astral.sh/uv/getting-started/installation/", "uv self update"),
    "node": (["node", "--version"], (22, 0, 0),
             "install Node.js >= 22: https://nodejs.org/en/download",
             "install Node.js >= 22: https://nodejs.org/en/download"),
    "python": (["python3", "--version"], (3, 12, 0),
               "install Python >= 3.12: https://www.python.org/downloads/",
               "install Python >= 3.12: https://www.python.org/downloads/"),
}
AGENTS_EXTENSION = "azure.ai.agents"

Runner = Callable[[list[str]], tuple[int, str, str]]
Fetch = Callable[[str], int]


def default_runner(cmd: list[str]) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    except FileNotFoundError:
        return 127, "", f"{cmd[0]}: command not found"
    except subprocess.TimeoutExpired:
        return 124, "", f"{' '.join(cmd)}: timed out"
    return proc.returncode, proc.stdout, proc.stderr


def default_fetch(url: str) -> int:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, method="GET"), timeout=10) as response:
            return response.status
    except urllib.error.HTTPError as exc:
        return exc.code


def _result(probe: str, status: str, detail: str, fix: str = "", blocking: bool | None = None) -> dict[str, Any]:
    return {"probe": probe, "status": status, "blocking": status == "gap" if blocking is None else blocking,
            "detail": detail, "fix": fix}


def _version(text: str) -> tuple[int, ...] | None:
    match = re.search(r'"azure-cli"\s*:\s*"(\d+)\.(\d+)\.(\d+)', text) or re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", text)
    return tuple(int(part or 0) for part in match.groups()) if match else None


def _json(text: str) -> Any:
    try:
        return json.loads(text or "null")
    except ValueError:
        return None


def _norm(region: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (region or "").lower())


def azd_env(workspace: Path) -> dict[str, str]:
    """Values of the single azd environment (`.azure/<env>/.env`), or the default one."""
    root = workspace / ".azure"
    if not root.is_dir() or root.is_symlink():
        return {}
    envs = [p for p in root.iterdir() if p.is_dir() and (p / ".env").is_file()]
    if len(envs) > 1:
        config = _json((root / "config.json").read_text(encoding="utf-8")) if (root / "config.json").is_file() else None
        chosen = config.get("defaultEnvironment") if isinstance(config, dict) else None
        envs = [p for p in envs if p.name == chosen]
    if len(envs) != 1:
        return {}
    values = {}
    for line in (envs[0] / ".env").read_text(encoding="utf-8", errors="ignore").splitlines():
        match = re.match(r'^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$', line)
        if match and not line.lstrip().startswith("#"):
            values[match.group(1)] = match.group(2).strip().strip('"').strip("'")
    return values


def _parameter(workspace: Path, name: str, azd: dict[str, str]) -> str | None:
    """A `infra/main.parameters.json` value, resolving `${VAR=default}` against the azd env."""
    data = _json((workspace / "infra/main.parameters.json").read_text(encoding="utf-8")) \
        if (workspace / "infra/main.parameters.json").is_file() else None
    value = ((data or {}).get("parameters", {}).get(name) or {}).get("value") if isinstance(data, dict) else None
    if not isinstance(value, str):
        return None
    match = re.fullmatch(r"\$\{(\w+)(?:=([^}]*))?\}", value)
    if not match:
        return value
    return azd.get(match.group(1)) or match.group(2) or None


def resolve_inputs(workspace: Path, *, region=None, model=None, subscription=None, capacity=None) -> dict[str, Any]:
    azd = azd_env(workspace)
    capacity = capacity or azd.get("AZURE_AI_MODEL_CAPACITY") or _parameter(workspace, "modelCapacity", azd)
    return {
        "region": _norm(region or azd.get("AZURE_LOCATION")) or None,
        "aca_region": _norm(azd.get("ACA_LOCATION")) or None,
        "model": model or azd.get("AZURE_AI_MODEL_NAME") or _parameter(workspace, "modelName", azd),
        "sku": azd.get("AZURE_AI_MODEL_SKU") or _parameter(workspace, "modelSku", azd) or "GlobalStandard",
        "capacity": int(capacity) if str(capacity or "").isdigit() else None,
        "subscription": subscription or azd.get("AZURE_SUBSCRIPTION_ID") or None,
        "tenant": azd.get("AZURE_TENANT_ID") or None,
        "resource_group": azd.get("AZURE_RESOURCE_GROUP") or None,
        # Reuse (generate_only --existing-model-deployment, or SPEC § 11f before generate-only ran):
        # no model deployment is created, so the probe checks the reused one exists instead of quota.
        "existing_model_deployment": _parameter(workspace, "existingModelDeployment", azd)
        or _spec_value(workspace, "existing_model_deployment"),
        "existing_project": _parameter(workspace, "existingProjectId", azd)
        or _spec_value(workspace, "existing_foundry_project"),
    }


def _spec_value(workspace: Path, key: str) -> str | None:
    """A top-level ``key: value`` of SPEC § 11f (specs/SPEC.md); ``none``/``null`` and placeholders count as unset."""
    path = workspace / "specs" / "SPEC.md"
    text = path.read_text(encoding="utf-8", errors="ignore") if path.is_file() else ""
    match = re.search(rf"^\s*{key}:[ \t]*([^\s#]+)", text, re.M)
    value = match.group(1).strip("`'\"") if match else ""
    return None if value.lower() in ("", "none", "null", "~") or value.startswith(("<", "[")) else value


_PROJECT_ID = re.compile(r"/subscriptions/([0-9a-fA-F-]{36})/resourceGroups/([\w.()-]{1,90})/providers/"
                         r"Microsoft\.CognitiveServices/accounts/([A-Za-z0-9][A-Za-z0-9-]{1,63})/projects/[\w.-]+", re.I)


# -- probes ----------------------------------------------------------------------

def probe_cli(run: Runner, **_) -> list[dict[str, Any]]:
    out, ok = [], []
    for tool, (cmd, minimum, missing_fix, old_fix) in TOOLS.items():
        rc, stdout, stderr = run(cmd)
        found = _version(stdout + "\n" + stderr) if rc == 0 else None
        want = ".".join(map(str, minimum))
        if found is None:
            out.append(_result("cli", "gap", f"{tool} not found (need >= {want})", missing_fix))
        elif found < minimum:
            out.append(_result("cli", "gap", f"{tool} {'.'.join(map(str, found))} is older than {want}", old_fix))
        else:
            ok.append(f"{tool} {'.'.join(map(str, found))}")
    if not any(r["detail"].startswith("azd ") for r in out):
        rc, stdout, _ = run(["azd", "extension", "list", "--output", "json"])
        if rc != 0 or AGENTS_EXTENSION not in stdout:
            out.append(_result("cli", "gap", f"azd extension {AGENTS_EXTENSION} not installed",
                               f"azd extension install {AGENTS_EXTENSION}"))
        else:
            ok.append(f"azd extension {AGENTS_EXTENSION}")
    if ok:
        out.insert(0, _result("cli", "pass", ", ".join(ok)))
    return out


def probe_signin(run: Runner, inputs: dict[str, Any], context: dict[str, Any], **_) -> list[dict[str, Any]]:
    out = []
    tenant = inputs.get("tenant")
    rc, stdout, _ = run(["az", "account", "show", "-o", "json"])
    account = _json(stdout) if rc == 0 else None
    if not isinstance(account, dict):
        out.append(_result("signin", "gap", "az is not signed in", "az login" + (f" --tenant {tenant}" if tenant else "")))
    else:
        context["account"] = account
        expected = inputs.get("subscription")
        if expected and account.get("id") != expected:
            out.append(_result("signin", "gap",
                               f"az subscription is {account.get('name') or account.get('id')}, expected {expected}",
                               f"az account set --subscription {expected}"))
        else:
            out.append(_result("signin", "pass", f"az signed in, subscription {account.get('name') or account.get('id')}"))
    rc, _, _ = run(["azd", "auth", "login", "--check-status"])
    if rc != 0:
        out.append(_result("signin", "gap", "azd is not signed in",
                           "azd auth login" + (f" --tenant-id {tenant}" if tenant else "")))
    return out


def _signed_in(probe: str, context: dict[str, Any]) -> dict[str, Any] | None:
    if "account" in context:
        return None
    return _result(probe, "not-checked", "needs an az sign-in", "fix the signin gap, then re-run", blocking=False)


def probe_model_quota(run: Runner, inputs: dict[str, Any], context: dict[str, Any], **_) -> list[dict[str, Any]]:
    if inputs.get("existing_model_deployment"):
        return _probe_reused_deployment(run, inputs, context)
    region, model, sku = inputs.get("region"), inputs.get("model"), inputs.get("sku")
    if not region or not model:
        return [_result("model_quota", "not-checked", "region or model not known yet",
                        "pass --region <region> --model <model>", blocking=False)]
    pending = _signed_in("model_quota", context)
    if pending:
        return [pending]
    rc, stdout, stderr = run(["az", "cognitiveservices", "usage", "list", "--location", region, "-o", "json"])
    usage = _json(stdout) if rc == 0 else None
    if not isinstance(usage, list):
        return [_result("model_quota", "not-checked", f"usage list failed in {region}: {stderr.strip()[:120]}",
                        f"az cognitiveservices usage list --location {region}", blocking=False)]
    wanted = f"openai.{sku}.{model}".lower()
    entry = next((u for u in usage if isinstance(u, dict)
                  and str((u.get("name") or {}).get("value", "")).lower() == wanted), None)
    if entry is None:
        return [_result("model_quota", "not-checked", f"no {sku} quota entry for {model} in {region}: availability not verified",
                        f"check that {region} offers {model} {sku}, or pass --region <region>", blocking=False)]
    free = int(float(entry.get("limit", 0)) - float(entry.get("currentValue", 0)))
    need = inputs.get("capacity") or MIN_FREE_QUOTA
    if free < need:
        return [_result("model_quota", "gap", f"{model} {sku} in {region}: {free} free, {need} needed",
                        "choose a region with free quota (region fallback policy): re-run with --region <region>, "
                        "or lower the deployment: azd env set AZURE_AI_MODEL_CAPACITY <n>")]
    return [_result("model_quota", "pass", f"{model} {sku} in {region}: {free} free, {need} needed")]


def _probe_reused_deployment(run: Runner, inputs: dict[str, Any], context: dict[str, Any]) -> list[dict[str, Any]]:
    """Reuse (#273): the deployment must exist in the reused account; its SKU (DataZoneStandard, ...) is not ours to check."""
    name = inputs["existing_model_deployment"]
    match = _PROJECT_ID.fullmatch(inputs.get("existing_project") or "")
    if not match:
        return [_result("model_quota", "pass", f"reuses the existing model deployment {name}: no new model quota "
                        "needed (existence not verified: no existing_foundry_project resource id)")]
    pending = _signed_in("model_quota", context)
    if pending:
        return [pending]
    subscription, group, account = match.groups()
    rc, stdout, stderr = run(["az", "cognitiveservices", "account", "deployment", "show", "--name", account,
                              "--resource-group", group, "--deployment-name", name, "--subscription", subscription,
                              "-o", "json"])
    found = _json(stdout) if rc == 0 else None
    listing = (f"az cognitiveservices account deployment list --name {account} --resource-group {group} "
               f"--subscription {subscription}")
    if isinstance(found, dict):
        sku = found.get("sku") or {}
        state = (found.get("properties") or {}).get("provisioningState", "Succeeded")
        model = ((found.get("properties") or {}).get("model") or {}).get("name") or "?"
        detail = (f"reuses the existing deployment {name} ({model}, {sku.get('name', '?')}, capacity "
                  f"{sku.get('capacity', '?')}) in {account}: no new model quota needed")
        if state != "Succeeded":
            return [_result("model_quota", "gap", f"{detail}, but it is {state}",
                            f"wait for the deployment to finish, or name another one in SPEC § 11f existing_model_deployment ({listing})")]
        return [_result("model_quota", "pass", detail)]
    if re.search(r"NotFound|does not exist|could not be found", stderr, re.I):
        return [_result("model_quota", "gap", f"the reused deployment {name} does not exist in {account}",
                        f"name an existing one in SPEC § 11f existing_model_deployment ({listing})")]
    return [_result("model_quota", "not-checked", f"cannot read the reused deployment {name} in {account}: "
                    f"{stderr.strip()[:120]}", listing, blocking=False)]


def _aca_fix(workspace: Path, region: str) -> str:
    bicep = workspace / "infra/main.bicep"
    if bicep.is_file() and "acaLocation" in bicep.read_text(encoding="utf-8", errors="ignore"):
        return f"azd env set ACA_LOCATION {region} (F-24; within the SPEC § 12 residency)"
    return f"re-run with --region {region} (within the SPEC § 12 residency)"


def probe_aca_capacity(run: Runner, inputs: dict[str, Any], context: dict[str, Any], env: dict[str, str],
                       workspace: Path, **_) -> list[dict[str, Any]]:
    mode = env.get("THREADLIGHT_ACA_CAPACITY_PROBE", "check")
    if mode == "off":
        return [_result("aca_capacity", "skipped", "THREADLIGHT_ACA_CAPACITY_PROBE=off")]
    if mode not in ("check", "create"):
        return [_result("aca_capacity", "gap", f"THREADLIGHT_ACA_CAPACITY_PROBE={mode}",
                        "set THREADLIGHT_ACA_CAPACITY_PROBE to check, create or off")]
    region = inputs.get("aca_region") or inputs.get("region")
    if not region:
        return [_result("aca_capacity", "not-checked", "region not known yet", "pass --region <region>", blocking=False)]
    pending = _signed_in("aca_capacity", context)
    if pending:
        return [pending]
    rc, stdout, _ = run(["az", "provider", "show", "--namespace", "Microsoft.App", "--query",
                         "resourceTypes[?resourceType=='managedEnvironments'].locations[]", "-o", "json"])
    locations = _json(stdout) if rc == 0 else None
    if not isinstance(locations, list):
        return [_result("aca_capacity", "not-checked", "az provider show Microsoft.App failed",
                        "az provider register --namespace Microsoft.App", blocking=False)]
    offered = {_norm(x) for x in locations}
    residency = _residency(workspace)
    order = GEOGRAPHIES.get(residency or "", ()) if residency else DEFAULT_REGIONS
    candidates = [r for r in order if r != region and r in offered]
    if not residency:
        candidates = candidates or sorted(offered - {region})[:1]
    alternative = candidates[0] if candidates else "<region>"
    if region not in offered:
        return [_result("aca_capacity", "gap", f"{region} does not offer Microsoft.App/managedEnvironments",
                        "choose a region that offers Container Apps: " + _aca_fix(workspace, alternative))]
    # Resume: an earlier deployment in the same resource group failed there with the capacity error,
    # or an environment there is stuck in a non-terminal state.
    rg = inputs.get("resource_group")
    if rg:
        envs = _json(run(["az", "resource", "list", "--resource-group", rg, "--resource-type",
                          "Microsoft.App/managedEnvironments", "--expand", "createdTime,changedTime",
                          "-o", "json"])[1]) or []
        here = {e.get("name") for e in envs if isinstance(e, dict) and _norm(e.get("location")) == region}
        stuck = _stuck_environment(envs, region, env)
        if stuck:
            gap = _result("aca_capacity", "gap", f"{stuck} in {region} (create accepted, never finished)",
                          "stop azd up, cancel the running deployment (az deployment group cancel), then "
                          + _aca_fix(workspace, alternative)
                          + " (the region fallback policy applies it for demo-sandbox/customer-pilot)")
            return [{**gap, "signal": "stuck"}]
        if here:
            failed = _json(run(["az", "deployment", "group", "list", "--resource-group", rg, "--query",
                                "[?properties.provisioningState=='Failed'].name", "-o", "json"])[1]) or []
            for name in failed[:5]:
                ops = _json(run(["az", "deployment", "operation", "group", "list", "--resource-group", rg,
                                 "--name", name, "-o", "json"])[1]) or []
                for op in ops:
                    target = ((op.get("properties") or {}).get("targetResource") or {}).get("resourceName")
                    if target in here and CAPACITY_ERROR in json.dumps(op):
                        gap = _result("aca_capacity", "gap", f"{CAPACITY_ERROR} in {region} (deployment {name})",
                                      "retry later in the same region, or " + _aca_fix(workspace, alternative))
                        return [{**gap, "signal": "capacity"}]
    note = "; create mode runs in the preprovision hook" if mode == "create" else ""
    return [_result("aca_capacity", "pass", f"{region} offers Container Apps, no earlier capacity failure{note}")]


def _residency(workspace: Path) -> str | None:
    """SPEC § 12 ``- **residency**: `EU```; the template's choice list counts as unset."""
    path = workspace / "specs" / "SPEC.md"
    text = path.read_text(encoding="utf-8", errors="ignore") if path.is_file() else ""
    match = re.search(r"^\s*-\s*\*\*residency\*\*\s*:\s*(.+)$", text, re.M)
    if not match or re.search(r"`\s*\|\s*`", match.group(1)):
        return None
    values = re.findall(r"`([^`]+)`", match.group(1)) or [match.group(1).strip()]
    return None if values[0].startswith("[") else values[0].strip().upper()


def _stuck_environment(envs: Any, region: str, env: dict[str, str]) -> str | None:
    raw = str(env.get("THREADLIGHT_ACA_STUCK_MINUTES", ACA_STUCK_MINUTES)).strip()
    bound = int(raw) if raw.isdigit() and int(raw) >= 1 else ACA_STUCK_MINUTES
    now = datetime.now(timezone.utc)
    for item in envs if isinstance(envs, list) else []:
        if not isinstance(item, dict) or _norm(item.get("location")) != region:
            continue
        state = str(item.get("provisioningState") or (item.get("properties") or {}).get("provisioningState") or "")
        since = str(item.get("changedTime") or item.get("createdTime") or "")
        if not state or state.lower() in _ACA_TERMINAL or not since:
            continue
        try:
            started = datetime.fromisoformat(since.replace("Z", "+00:00"))
        except ValueError:
            continue
        if started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
        minutes = int((now - started).total_seconds() // 60)
        if minutes >= bound:
            return f"Container Apps environment {item.get('name')} stuck in {state} for {minutes} min"
    return None


def probe_roles(run: Runner, inputs: dict[str, Any], context: dict[str, Any], **_) -> list[dict[str, Any]]:
    pending = _signed_in("roles", context)
    if pending:
        return [pending]
    account = context["account"]
    user = (account.get("user") or {}).get("name")
    scope = f"/subscriptions/{inputs.get('subscription') or account.get('id')}"
    rc, stdout, _ = run(["az", "role", "assignment", "list", "--assignee", str(user), "--scope", scope,
                         "--include-inherited", "--include-groups", "-o", "json"])
    assignments = _json(stdout) if rc == 0 else None
    if not isinstance(assignments, list):
        return [_result("roles", "not-checked", f"cannot list role assignments for {user}",
                        "--skip-probe roles if your roles are managed elsewhere", blocking=False)]
    roles = {a.get("roleDefinitionName") for a in assignments if isinstance(a, dict)}
    write = roles & {"Owner", "Contributor"}
    assign = roles & {"Owner", "User Access Administrator", "Role Based Access Control Administrator"}
    if write and assign:
        return [_result("roles", "pass", f"{user}: {', '.join(sorted(roles & {'Owner', 'Contributor', 'User Access Administrator', 'Role Based Access Control Administrator'}))} on {scope}")]
    missing = [r for r, held in (("Contributor", write), ("User Access Administrator", assign)) if not held]
    return [_result("roles", "gap", f"{user} lacks {' and '.join(missing)} on {scope} (the deploy creates resources and role assignments)",
                    f"ask a subscription Owner: az role assignment create --assignee {user} --role \"{missing[-1]}\" "
                    f"--scope {scope}" + (" (and Contributor)" if len(missing) > 1 else "")
                    + "; custom roles: --skip-probe roles")]


def _reachable(fetch: Fetch, index: str) -> tuple[bool, str]:
    try:
        status = fetch(index.rstrip("/") + "/pip/")
    except Exception as exc:  # network errors differ per platform
        return False, str(exc)[:120]
    return status < 400, f"HTTP {status}"


def probe_packages(run: Runner, fetch: Fetch, env: dict[str, str], **_) -> list[dict[str, Any]]:
    index = env.get("PIP_INDEX_URL") or env.get("UV_DEFAULT_INDEX") or env.get("UV_INDEX_URL")
    if not index:
        rc, stdout, _ = run(["python3", "-m", "pip", "config", "get", "global.index-url"])
        index = stdout.strip() if rc == 0 and stdout.strip().startswith("http") else PUBLIC_PYPI
    ok, why = _reachable(fetch, index)
    if ok:
        return [_result("packages", "pass", f"{index} reachable")]
    if index.rstrip("/") != PUBLIC_PYPI.rstrip("/"):
        return [_result("packages", "gap", f"configured index {index} not reachable ({why})",
                        "check the index URL, VPN and credentials (PIP_INDEX_URL / UV_DEFAULT_INDEX / pip config)")]
    proxy = env.get("THREADLIGHT_PYPI_PROXY")
    if proxy:
        proxy_ok, proxy_why = _reachable(fetch, proxy)
        state = "reachable" if proxy_ok else f"also not reachable ({proxy_why})"
        return [_result("packages", "gap", f"public PyPI not reachable ({why}); corporate proxy {proxy} {state}",
                        f"export PIP_INDEX_URL={proxy} UV_DEFAULT_INDEX={proxy}")]
    return [_result("packages", "gap", f"public PyPI not reachable ({why})",
                    "on a corporate network point pip and uv at your PyPI proxy: export PIP_INDEX_URL=<proxy>/simple/ "
                    "UV_DEFAULT_INDEX=<proxy>/simple/ (set THREADLIGHT_PYPI_PROXY once to have it proposed)")]


def docker_needed(workspace: Path) -> bool:
    path = workspace / "azure.yaml"
    if not path.is_file():
        return False
    text = path.read_text(encoding="utf-8", errors="ignore")
    builds = max(len(re.findall(r"^\s*docker:\s*$", text, re.M)), len(re.findall(r"^\s*language:\s*docker\b", text, re.M)))
    return builds > len(re.findall(r"^\s*remoteBuild:\s*true\b", text, re.M))


def probe_docker(run: Runner, workspace: Path, **_) -> list[dict[str, Any]]:
    if not docker_needed(workspace):
        return [_result("docker", "not-applicable", "images build remotely in ACR (remoteBuild: true or no azure.yaml yet)")]
    rc, _, stderr = run(["docker", "info"])
    if rc != 0:
        return [_result("docker", "gap", f"azure.yaml builds locally and Docker is not running ({stderr.strip()[:80]})",
                        "start Docker, or build in ACR: set remoteBuild: true under each service's docker: in azure.yaml")]
    return [_result("docker", "pass", "Docker is running")]


PROBE_FUNCTIONS = {
    "cli": probe_cli, "signin": probe_signin, "model_quota": probe_model_quota,
    "aca_capacity": probe_aca_capacity, "roles": probe_roles, "packages": probe_packages, "docker": probe_docker,
}


ENV_INPUTS = ("THREADLIGHT_ACA_CAPACITY_PROBE", "THREADLIGHT_ACA_STUCK_MINUTES", "PIP_INDEX_URL", "UV_DEFAULT_INDEX", "UV_INDEX_URL",
              "THREADLIGHT_PYPI_PROXY")


def fingerprint(workspace: Path, *, region=None, model=None, subscription=None, capacity=None, skip=(),
                env: dict[str, str] | None = None, **_) -> dict[str, Any]:
    """The inputs a preflight report is valid for; a change re-runs the probes."""
    env = dict(os.environ) if env is None else env
    return {**resolve_inputs(Path(workspace), region=region, model=model, subscription=subscription, capacity=capacity),
            "skip": sorted(skip), "docker_needed": docker_needed(Path(workspace)),
            "env": {name: env.get(name) for name in ENV_INPUTS}}


def run_preflight(workspace: Path, *, region=None, model=None, subscription=None, capacity=None, skip=(),
                  runner: Runner | None = None, fetch: Fetch | None = None,
                  env: dict[str, str] | None = None) -> dict[str, Any]:
    unknown = set(skip) - set(PROBES)
    if unknown:
        raise ValueError(f"unknown preflight probe(s): {', '.join(sorted(unknown))}; choose from {', '.join(PROBES)}")
    workspace = Path(workspace)
    env = dict(os.environ) if env is None else env
    inputs = resolve_inputs(workspace, region=region, model=model, subscription=subscription, capacity=capacity)
    kwargs = {"run": runner or default_runner, "fetch": fetch or default_fetch, "env": env, "workspace": workspace,
              "inputs": inputs, "context": {}}
    results = []
    for probe in PROBES:
        if probe in skip:
            results.append(_result(probe, "skipped", f"--skip-probe {probe}"))
        else:
            results.extend(PROBE_FUNCTIONS[probe](**kwargs))
    return {
        "schema": "threadlight-auto-preflight/v1",
        "status": "blocked" if any(r["blocking"] for r in results) else "pass",
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "inputs": fingerprint(workspace, region=region, model=model, subscription=subscription,
                              capacity=capacity, skip=skip, env=env),
        "results": results,
    }


def format_lines(report: dict[str, Any]) -> list[str]:
    marks = {"pass": "✓", "gap": "✗", "skipped": "–", "not-checked": "?", "not-applicable": "–"}
    lines = []
    for r in report["results"]:
        line = f"{marks[r['status']]} {r['probe']}: {r['detail']}"
        if r["status"] in ("gap", "not-checked") and r["fix"]:
            line += f" → fix: {r['fix']}"
        lines.append(line)
    return lines


def write_report(workspace: Path, report: dict[str, Any]) -> Path:
    path = Path(workspace) / REPORT_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return path


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--region", help="Pilot region (default: azd env AZURE_LOCATION)")
    parser.add_argument("--model", help="Model name (default: azd env, then infra/main.parameters.json)")
    parser.add_argument("--subscription", help="Expected subscription id (default: azd env AZURE_SUBSCRIPTION_ID)")
    parser.add_argument("--skip-probe", action="append", default=[], choices=PROBES, metavar="PROBE",
                        help=f"Skip one probe (repeatable): {', '.join(PROBES)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--workspace", default=".", help="Workspace root (default: cwd)")
    parser.add_argument("--output", choices=["human", "json"], default="human")
    add_arguments(parser)
    args = parser.parse_args(argv)
    workspace = Path(args.workspace).resolve()
    report = run_preflight(workspace, region=args.region, model=args.model, subscription=args.subscription,
                           skip=set(args.skip_probe))
    write_report(workspace, report)
    if args.output == "json":
        print(json.dumps(report, indent=2))
    else:
        print("\n".join(format_lines(report)))
    return 1 if report["status"] == "blocked" else 0


if __name__ == "__main__":
    sys.exit(main())
