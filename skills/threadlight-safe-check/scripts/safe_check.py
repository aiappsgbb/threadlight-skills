"""threadlight-safe-check — single-file CLI for the threadlight completeness gate.

Three lifecycle phases:
  --phase design       contract: specs/manifest.json must have deployment_manifest{}
  --phase pre-deploy   manifest <-> azure.yaml + infra/main.bicep + src/<dir>/Dockerfile
  --phase post-deploy  manifest <-> az resource list + channel reachability

Drop into a pilot repo as `tests/safe_check.py` (or install as a package)
and invoke:

    python3 tests/safe_check.py --phase post-deploy

Exit codes:
    0  gate passed (gaps empty)
    1  gate failed (gaps non-empty); JSON manifest written
    2  prerequisite missing (no manifest.json, no deployment_manifest, env vars)
    3  tooling error (az auth, az not on PATH)

See SKILL.md for the full specification.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.request
import urllib.error
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


# Child resources `az resource list -g` does not return (verify them another way).
UNLISTED_CHILD_RESOURCE_TYPES = frozenset({
    "Microsoft.CognitiveServices/accounts/deployments",
})

SELECTOR_TO_RESOURCE_TYPES: dict[str, list[str]] = {
    "foundry-account":  ["Microsoft.CognitiveServices/accounts"],
    "cosmos-db":        ["Microsoft.DocumentDB/databaseAccounts"],
    "ai-search":        ["Microsoft.Search/searchServices"],
    "app-insights":     ["Microsoft.Insights/components",
                         "Microsoft.OperationalInsights/workspaces"],
    "acr":              ["Microsoft.ContainerRegistry/registries"],
    "uami":             ["Microsoft.ManagedIdentity/userAssignedIdentities"],
    "aca-environment":  ["Microsoft.App/managedEnvironments"],
    "aca-mcp":          ["Microsoft.App/containerApps"],
    "aca-bot":          ["Microsoft.App/containerApps",
                         "Microsoft.BotService/botServices"],
    "aca-job":          ["Microsoft.App/jobs"],
    "workspace-ui":     ["Microsoft.App/containerApps"],
    "event-grid":       ["Microsoft.EventGrid/topics"],
    "service-bus":      ["Microsoft.ServiceBus/namespaces"],
    "key-vault":        ["Microsoft.KeyVault/vaults"],
    "storage-blob":     ["Microsoft.Storage/storageAccounts"],
    "foundry-iq-index": ["Microsoft.Search/searchServices"],
}

ACA_ROLE_KEYWORDS = {
    "aca-mcp":      "mcp",
    "aca-bot":      "bot",
    "workspace-ui": "workspace",
}

# Behavioural-check tunables (post-deploy phase)
# ------------------------------------------------------------------
# G9.1 — Placeholder image regex. ANY ACA / ACA Job container image
# matching this pattern is the result of `azd provision` running before
# `azd deploy` (or a Bicep run that didn't honor SERVICE_*_RESOURCE_EXISTS).
# It means the SPEC asked for our code but Azure is running Microsoft's
# helloworld sample. azd reports SUCCESS, evals fall apart, deadline-watcher
# silently 404s. Catch it here.
PLACEHOLDER_IMAGE_REGEX = re.compile(
    r"^mcr\.microsoft\.com/azuredocs/.*", re.IGNORECASE,
)

# G9.2 — Job execution-success window. If the last N executions of an
# ACA Job all show status=Failed, the cron is dead — even if azd deploy
# succeeded and the image is the right one. Trip the gate.
JOB_EXECUTION_WINDOW = 5

# G9.7 — Integration binding. A system integration whose deployment snapshot
# declares availability `real` MUST NOT still resolve to the scaffolded mock
# MCP endpoint. This regex is the ONLY mock signal the binding check trusts —
# an explicit `mock` token in an endpoint string (url / host / name). It is
# deliberately conservative: it matches `mock` only as a delimited token
# (`mock`, `mocked`, `mockserver`, or `mock` bounded by non-alphanumerics such
# as `mock.example` / `erp-mock` / `local mock`), NEVER as a substring of an
# unrelated word like `mockingbird` or `smock`. Missing endpoint metadata is
# *never* treated as a mock (absence of evidence is not evidence of a mock), so
# the gate only fires on a certain contradiction (declared real + provably-mock
# endpoint).
MOCK_ENDPOINT_MARKER = re.compile(
    r"(?<![A-Za-z0-9])(?:mockserver|mocked|mock)(?![A-Za-z0-9])",
    re.IGNORECASE,
)

# Candidate locations for the effective MCP server config, in priority order.
# threadlight-connect writes `infra/mcp-config.json`; a Foundry agent bundle may
# instead carry `src/agent/mcp-config.json`; a bare repo may keep it at the root.
MCP_CONFIG_CANDIDATES = (
    "infra/mcp-config.json",
    "src/agent/mcp-config.json",
    "mcp-config.json",
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _az(*args: str, capture: bool = True, redact_errors: bool = False) -> str:
    """Run `az <args>` safely across platforms.

    On POSIX (macOS/Linux) the args are passed as an argv list with
    ``shell=False`` so JMESPath ``--query`` values such as
    ``{t:tenantId,s:name,sid:id}`` are NOT mangled by shell brace/comma
    expansion (which would split a single ``--query`` value into multiple
    args and make `az` fail). On Windows we keep ``shell=True`` with a joined
    string so ``az.cmd`` resolves on PATH.
    """
    display = "az " + " ".join(args)
    if os.name == "nt":
        cmd: str | list[str] = display
        use_shell = True
    else:
        cmd = ["az", *args]
        use_shell = False
    try:
        result = subprocess.run(
            cmd, shell=use_shell, capture_output=capture,
            text=True, check=True,
        )
        return result.stdout
    except subprocess.CalledProcessError as e:
        stderr = "Azure CLI context unavailable" if redact_errors else (e.stderr or "").strip()
        print(f"[ERROR] {display}\n        {stderr}", file=sys.stderr)
        raise SystemExit(3)
    except FileNotFoundError:
        print("[ERROR] `az` not on PATH. Install Azure CLI and re-run.",
              file=sys.stderr)
        raise SystemExit(3)


def _load_manifest(path: Path) -> dict[str, Any]:
    if not path.exists():
        print(f"[ERROR] specs/manifest.json missing at {path}", file=sys.stderr)
        raise SystemExit(2)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        print(f"[ERROR] specs/manifest.json invalid JSON: {e}", file=sys.stderr)
        raise SystemExit(2)
    if "deployment_manifest" not in data:
        print("[ERROR] specs/manifest.json missing top-level "
              "`deployment_manifest{}` block. See threadlight-design SKILL §3.",
              file=sys.stderr)
        raise SystemExit(2)
    return data


def _endpoint_is_provably_mock(server: Any) -> bool:
    """True only when a server's declared endpoint metadata EXPLICITLY carries a
    mock marker.

    Conservative on purpose: inspects the endpoint-shaped fields
    (``url`` / ``host`` / ``name`` / ``endpoint``) for an explicit ``mock``
    token and nothing else. A server with no endpoint metadata, or endpoints
    that carry no mock marker, is never reported as mock — missing metadata is
    not evidence of a mock.
    """
    if not isinstance(server, dict):
        return False
    for key in ("url", "host", "name", "endpoint"):
        val = server.get(key)
        if isinstance(val, str) and MOCK_ENDPOINT_MARKER.search(val):
            return True
    return False


def integration_binding_gaps(integrations: Any, mcp_config: Any) -> list[str]:
    """Report the certain contradiction: a system integration whose deployment
    snapshot declares ``availability: real`` while its effective MCP server
    endpoint is provably still the scaffolded mock.

    Pure and total — never raises, never calls the network. The ONLY gap emitted
    is when ALL of the following hold for an integration:

      * the snapshot declares ``availability == "real"``; and
      * a matching MCP server exists (keyed by the integration id, or by an
        explicit ``server`` / ``mcp_server`` reference on the integration); and
      * that server's endpoint metadata carries an explicit mock marker.

    A mock integration, a real integration with no matching server, and a real
    integration whose server has no endpoint metadata all produce NO gap — the
    check never invents a mock from missing config, and never flags unrelated
    drift.
    """
    gaps: list[str] = []
    if not isinstance(integrations, list):
        return gaps
    servers: dict[str, Any] = {}
    if isinstance(mcp_config, dict):
        raw = mcp_config.get("servers")
        if isinstance(raw, dict):
            servers = raw
    for integ in integrations:
        if not isinstance(integ, dict):
            continue
        if str(integ.get("availability", "")).strip().lower() != "real":
            continue
        integ_id = integ.get("id")
        if not isinstance(integ_id, str) or not integ_id:
            continue
        server_ref = integ.get("server") or integ.get("mcp_server") or integ_id
        server = servers.get(server_ref)
        if server is None and server_ref != integ_id:
            server = servers.get(integ_id)
        if not _endpoint_is_provably_mock(server):
            continue
        gaps.append(
            f"integration {integ_id} is declared real but runtime endpoint is still mock"
        )
    return gaps


# Resource types whose data plane must be private in the `private` profile, and
# the ARM property that says so. Key Vault, Storage, AI Search and Cosmos DB are
# checked when a pilot selects them (the base GHCP pilot creates none of them).
PRIVATE_DATA_PLANES = {
    "microsoft.cognitiveservices/accounts": "publicNetworkAccess",
    "microsoft.containerregistry/registries": "publicNetworkAccess",
    "microsoft.keyvault/vaults": "publicNetworkAccess",
    "microsoft.storage/storageaccounts": "publicNetworkAccess",
    "microsoft.search/searchservices": "publicNetworkAccess",
    "microsoft.documentdb/databaseaccounts": "publicNetworkAccess",
    "microsoft.apimanagement/service": "publicNetworkAccess",
}
NEEDS_PRIVATE_ENDPOINT = set(PRIVATE_DATA_PLANES) | {"microsoft.insights/privatelinkscopes"}


def network_posture(repo: Path | None) -> str:
    """``private`` when specs/deployment-posture.md records private networking, else ``public``."""
    if repo is None:
        return "public"
    path = Path(repo) / "specs" / "deployment-posture.md"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return "public"
    # Only the value `--profile private` writes; `private-required` (T-0, still deferred) is not private.
    return "private" if re.search(r"^\s*networking:\s*private(?![\w-])", text, re.M) else "public"


def private_network_gaps(resources: list[dict], endpoints: list[dict],
                         zone_links: dict[str, list[str]]) -> tuple[list[str], list[dict]]:
    """Gaps for a private deployment, from ARM reads. Pure and total.

    ``resources``: ``{id, name, type, properties}``; ``endpoints``: private endpoints as
    ``{name, targets: [{id, status}], zones: [zone ids]}``; ``zone_links``: zone id ->
    linked VNet ids. A container registry may keep its public endpoint only when it is
    Deny-by-default with explicit IP rules (the ACR Tasks prefixes `azd` remote builds need).
    """
    gaps: list[str] = []
    results: list[dict] = []
    by_target: dict[str, list[dict]] = {}
    for pe in endpoints or []:
        for target in pe.get("targets") or []:
            by_target.setdefault(str(target.get("id", "")).lower(), []).append({**pe, "status": target.get("status")})
    for res in resources or []:
        rtype = str(res.get("type", "")).lower()
        name = res.get("name", "?")
        props = res.get("properties") or {}
        entry: dict[str, Any] = {"name": name, "type": res.get("type"), "status": "OK"}
        problems: list[str] = []
        if rtype in PRIVATE_DATA_PLANES:
            pna = props.get(PRIVATE_DATA_PLANES[rtype])
            entry["publicNetworkAccess"] = pna
            if rtype == "microsoft.containerregistry/registries" and pna == "Enabled":
                rules = (props.get("networkRuleSet") or {})
                if rules.get("defaultAction") == "Deny" and rules.get("ipRules"):
                    entry["note"] = (f"public endpoint Deny-by-default with {len(rules['ipRules'])} IP rule(s) "
                                     "(ACR Tasks prefixes for azd remote builds)")
                else:
                    problems.append("publicNetworkAccess Enabled without a Deny-by-default IP allow-list")
            elif str(pna).lower() != "disabled":  # AI Search reports 'disabled'
                problems.append(f"publicNetworkAccess={pna!r} (expected 'Disabled')")
            if rtype == "microsoft.cognitiveservices/accounts" and not any(
                    (n or {}).get("scenario") == "agent" and (n or {}).get("subnetArmId")
                    for n in props.get("networkInjections") or []):
                problems.append("no hosted-agent network injection (networkInjections scenario 'agent')")
        if rtype == "microsoft.insights/components":
            ingestion = props.get("publicNetworkAccessForIngestion")
            entry["publicNetworkAccessForIngestion"] = ingestion
            if ingestion != "Disabled":
                problems.append(f"public ingestion publicNetworkAccessForIngestion={ingestion!r}")
        if rtype == "microsoft.app/managedenvironments":
            internal = bool((props.get("vnetConfiguration") or {}).get("internal"))
            entry["internal"] = internal
            if not internal:
                problems.append("Container Apps environment is not internal")
        if rtype in NEEDS_PRIVATE_ENDPOINT:
            pes = by_target.get(str(res.get("id", "")).lower(), [])
            entry["private_endpoints"] = [p.get("name") for p in pes]
            if not pes:
                problems.append("no private endpoint")
            elif not any(p.get("status") == "Approved" for p in pes):
                problems.append("private endpoint connection not Approved")
            for pe in pes:
                if not pe.get("zones"):
                    problems.append(f"private endpoint {pe.get('name')!r} has no DNS zone group")
                for zone in pe.get("zones") or []:
                    if not zone_links.get(zone):
                        problems.append(f"private DNS zone {zone.rsplit('/', 1)[-1]} is not linked to a VNet")
        if problems:
            entry["status"] = "GAP"
            entry["problems"] = problems
            gaps.extend(f"private-network {name!r} ({res.get('type')}): {p}" for p in problems)
        if rtype in NEEDS_PRIVATE_ENDPOINT or rtype in ("microsoft.insights/components",
                                                         "microsoft.app/managedenvironments"):
            results.append(entry)
    return gaps, results


def _collect_private_network(scoped_az, rg: str) -> tuple[list[dict], list[dict], dict[str, list[str]]]:
    """ARM reads for private_network_gaps (control plane only; works from outside the VNet)."""
    ids = json.loads(scoped_az("resource", "list", "-g", rg, "--query", "[].{id:id,type:type}", "-o", "json") or "[]")
    wanted = NEEDS_PRIVATE_ENDPOINT | {"microsoft.insights/components", "microsoft.app/managedenvironments"}
    resources = []
    for item in ids:
        if str(item.get("type", "")).lower() in wanted:
            resources.append(json.loads(scoped_az(
                "resource", "show", "--ids", item["id"],
                "--query", "{id:id,name:name,type:type,properties:properties}", "-o", "json") or "{}"))
    raw = json.loads(scoped_az(
        "network", "private-endpoint", "list", "-g", rg, "--query",
        "[].{name:name,targets:privateLinkServiceConnections[].{id:privateLinkServiceId,"
        "status:privateLinkServiceConnectionState.status}}", "-o", "json") or "[]")
    endpoints, zone_links = [], {}
    for pe in raw:
        zones = json.loads(scoped_az(
            "network", "private-endpoint", "dns-zone-group", "list", "-g", rg, "--endpoint-name", pe["name"],
            "--query", "[].privateDnsZoneConfigs[].privateDnsZoneId", "-o", "json") or "[]")
        endpoints.append({**pe, "zones": zones})
        for zone in zones:
            if zone not in zone_links:
                parts = zone.split("/")
                zone_links[zone] = json.loads(scoped_az(
                    "network", "private-dns", "link", "vnet", "list", "-g", parts[4], "-z", parts[-1],
                    "--query", "[?virtualNetworkLinkState=='Completed'].virtualNetwork.id", "-o", "json") or "[]")
    return resources, endpoints, zone_links


def _load_effective_mcp_config(repo: Path) -> dict[str, Any]:
    """Load the effective MCP server config from the first candidate path that
    parses. Returns ``{}`` when none is present or valid — a missing config
    contributes no integration-binding gaps."""
    for rel in MCP_CONFIG_CANDIDATES:
        path = repo / rel
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            continue
        if isinstance(data, dict):
            return data
    return {}


# Directory entries that identify a repo/project ROOT (not the ``specs`` subdir
# the manifest lives in). Used to resolve the root a manifest belongs to when it
# sits at a non-default (nested) path and no explicit CLI root was supplied —
# instead of blindly assuming the manifest is exactly one directory below the
# root (``manifest_path.parent.parent``).
_REPO_ROOT_MARKERS = ("azure.yaml", ".git", "infra")


def _looks_like_repo_root(path: Path) -> bool:
    """True when *path* carries a recognizable repo/project-root marker: an
    ``azure.yaml`` / ``.git`` / ``infra`` entry, or one of the known
    effective-MCP-config candidates."""
    for marker in _REPO_ROOT_MARKERS:
        if (path / marker).exists():
            return True
    return any((path / candidate).exists() for candidate in MCP_CONFIG_CANDIDATES)


def _repo_root_for_manifest(manifest_path: Path,
                            explicit_root: Path | None = None) -> Path:
    """Resolve the repo root a manifest belongs to.

    Prefers an *explicit* root (the CLI's ``Path.cwd()``) whenever one is
    supplied. Otherwise walks up from the manifest's own directory to the
    nearest ancestor that looks like a repo root (see
    :func:`_looks_like_repo_root`) rather than assuming the manifest sits exactly
    one level below the root. Falls back to the legacy grandparent
    (``manifest_path.parent.parent``) only when no marker is found up the tree,
    so the default ``<root>/specs/manifest.json`` layout is unaffected while a
    nested ``--manifest a/b/specs/manifest.json`` no longer mis-roots.
    """
    if explicit_root is not None:
        return explicit_root
    start = manifest_path.parent
    for candidate in (start, *start.parents):
        if _looks_like_repo_root(candidate):
            return candidate
    return manifest_path.parent.parent


def _account_target(rg: str, subscription: str | None = None) -> dict[str, str]:
    """Resolve IDs from the CLI account, never from collector declarations."""
    if subscription is not None and (
            not isinstance(subscription, str) or not subscription.strip() or len(subscription) > 512):
        raise ValueError("invalid subscription selector")
    options = ("--subscription", subscription) if subscription is not None else ()
    ctx = json.loads(_az("account", "show", *options,
                        "--query", "{id:id,tenantId:tenantId}", "-o", "json",
                        redact_errors=True))
    uuid = r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"
    if not isinstance(ctx, dict) or any(
            not isinstance(ctx.get(key), str) or not re.fullmatch(uuid, ctx[key])
            for key in ("id", "tenantId")):
        raise ValueError("invalid observed account IDs")
    if subscription is not None and re.fullmatch(uuid, subscription) and subscription.lower() != ctx["id"].lower():
        raise ValueError("subscription selector does not match observed account")
    return {"tenant": ctx["tenantId"].lower(), "subscription": ctx["id"].lower(),
            "resource_group": rg}


def _parent_scope(dm: dict, rg: str, subscription: str | None) -> tuple[dict | None, list[str]]:
    try:
        target = _account_target(rg, subscription)
    except (Exception, SystemExit):
        return None, ["parent-scope: Azure CLI account context unavailable or invalid; not verified"]
    print(f"[ctx] tenant={target['tenant']} sub_id={target['subscription']}")
    try:
        for key in ("tenant_id", "tenant"):
            if key in dm and (not isinstance(dm[key], str) or dm[key].lower() != target["tenant"]):
                raise ValueError("tenant selector mismatch")
        for key in ("subscription_id", "subscription"):
            if key not in dm:
                continue
            selected = dm[key]
            if not isinstance(selected, str) or not selected.strip():
                raise ValueError("invalid subscription selector")
            if selected.lower() != target["subscription"] and _account_target(rg, selected) != target:
                raise ValueError("subscription selector mismatch")
    except (Exception, SystemExit):
        return target, ["parent-scope: manifest tenant/subscription does not match observed CLI account"]
    return target, []


# ---------------------------------------------------------------------------
# Phase 1 — design
# ---------------------------------------------------------------------------

def phase_design(manifest_path: Path, out_path: Path) -> int:
    data = _load_manifest(manifest_path)
    dm = data["deployment_manifest"]
    gaps: list[str] = []
    gaps.extend(_presenter_deployment_gaps(_repo_root_for_manifest(manifest_path), data))

    selectors = dm.get("module_selectors", {})
    if not selectors or not isinstance(selectors, dict):
        gaps.append("deployment_manifest.module_selectors missing or not dict")
    else:
        for k, v in selectors.items():
            if v not in ("yes", "no"):
                gaps.append(
                    f"selector {k!r}={v!r} must be 'yes' or 'no'")

    services = dm.get("services", [])
    for svc in services:
        for required_key in ("name", "host", "src"):
            if required_key not in svc:
                gaps.append(f"service entry missing {required_key!r}: {svc}")

    if selectors.get("aca-job") == "yes":
        if not dm.get("scheduled_jobs"):
            gaps.append("aca-job:yes but no scheduled_jobs[] entries")

    expected = set(dm.get("expected_resource_types", []))
    for t in sorted(expected & UNLISTED_CHILD_RESOURCE_TYPES):
        gaps.append(
            f"expected_resource_types lists {t!r}, which az resource list never "
            "returns; remove it (post-deploy would report it missing)")
    if not expected:
        gaps.append("expected_resource_types[] is empty")
    else:
        for sel, val in selectors.items():
            if val != "yes":
                continue
            for required in SELECTOR_TO_RESOURCE_TYPES.get(sel, []):
                if required not in expected:
                    gaps.append(
                        f"selector {sel!r}=yes but expected_resource_types "
                        f"is missing {required!r}")

    manifest = {
        "phase": "design",
        "checked_at": _utc_now(),
        "manifest_source": str(manifest_path),
        "selectors": selectors,
        "services_count": len(services),
        "scheduled_jobs_count": len(dm.get("scheduled_jobs", [])),
        "channels_count": len(dm.get("channels", [])),
        "expected_resource_types_count": len(expected),
        "gaps": gaps,
    }
    out_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return _emit(out_path, gaps)


# ---------------------------------------------------------------------------
# Phase 2 — pre-deploy
# ---------------------------------------------------------------------------

def _azure_yaml_builds(azure_text: str, src: str) -> bool:
    """True when azure.yaml builds ``src`` via ``project:`` or ``docker.path``.

    The GHCP pilot scaffold declares ``project: .`` + ``docker.path:
    src/mcp/Dockerfile``; older layouts use ``project: ./src/mcp``.
    """
    s = re.escape(src)
    return bool(re.search(rf"^\s*project:\s*['\"]?(?:\./)?{s}/?['\"]?\s*(?:#.*)?$", azure_text, re.MULTILINE)
                or re.search(rf"^\s*path:\s*['\"]?(?:\./)?{s}/Dockerfile['\"]?\s*(?:#.*)?$", azure_text, re.MULTILINE))


def _report_relative(repo: Path, out_path: Path) -> str:
    """Workspace path as seen from the report, so no absolute home path lands in the pilot repo."""
    try:
        return Path(os.path.relpath(Path(repo).resolve(), Path(out_path).resolve().parent)).as_posix()
    except ValueError:  # different drives on Windows
        return Path(repo).name


def phase_predeploy(repo: Path, manifest_path: Path, out_path: Path) -> int:
    data = _load_manifest(manifest_path)
    dm = data["deployment_manifest"]
    selectors = dm.get("module_selectors", {})
    services = {s["name"]: s for s in dm.get("services", [])}
    gaps: list[str] = []
    gaps.extend(_presenter_deployment_gaps(repo, data, packaged=True))
    governance = _governance_static(repo, data, manifest_path=manifest_path)
    gaps.extend(governance.get("gaps", []))
    gaps.extend(_action_mode_gaps(repo))
    extra = {"repo": _report_relative(repo, out_path), **({"governance_health": governance} if governance else {})}

    if data.get("delivery_profile") == "presenter-ready":
        # This consumer validates its selected layout, not legacy Bicep/agent.yaml assumptions.
        return _write_and_emit(out_path, "pre-deploy", gaps, extra=extra)

    azure_yaml = repo / "azure.yaml"
    if not azure_yaml.exists():
        gaps.append("azure.yaml missing at repo root")
        return _write_and_emit(out_path, "pre-deploy", gaps,
                               extra=extra)
    azure_text = azure_yaml.read_text(encoding="utf-8")

    main_bicep = repo / "infra" / "main.bicep"
    if not main_bicep.exists():
        gaps.append("infra/main.bicep missing")
        return _write_and_emit(out_path, "pre-deploy", gaps,
                               extra=extra)
    main_text = main_bicep.read_text(encoding="utf-8")

    for selector, val in selectors.items():
        if val != "yes":
            continue
        if selector == "aca-bot":
            if "project: ./src/bot" not in azure_text:
                gaps.append(
                    "aca-bot:yes but azure.yaml missing service with "
                    "project: ./src/bot")
            if "module botService" not in main_text and \
               "bot-service.bicep" not in main_text:
                gaps.append(
                    "aca-bot:yes but main.bicep missing bot-service module ref")
            if "module botApp" not in main_text and \
               not re.search(r"module\s+\w*[Bb]ot\w*\s+", main_text):
                gaps.append("aca-bot:yes but main.bicep missing bot ACA module")
            bot_dir = repo / "src" / "bot"
            for required in ("Dockerfile", "bot.py", "app.py"):
                if not (bot_dir / required).exists():
                    gaps.append(f"aca-bot:yes but src/bot/{required} missing")
            tm = bot_dir / "teams_package" / "manifest.json"
            if not tm.exists():
                gaps.append(
                    "aca-bot:yes but src/bot/teams_package/manifest.json missing")
        elif selector == "aca-mcp":
            if not _azure_yaml_builds(azure_text, "src/mcp"):
                gaps.append(
                    "aca-mcp:yes but azure.yaml missing service with "
                    "project: ./src/mcp")
            if not (repo / "src" / "mcp" / "Dockerfile").exists():
                gaps.append("aca-mcp:yes but src/mcp/Dockerfile missing")
        elif selector == "workspace-ui":
            if not _azure_yaml_builds(azure_text, "src/workspace"):
                gaps.append(
                    "workspace-ui:yes but azure.yaml missing service with "
                    "project: ./src/workspace")
            if not (repo / "src" / "workspace" / "Dockerfile").exists():
                gaps.append(
                    "workspace-ui:yes but src/workspace/Dockerfile missing "
                    "(static index.html-only is not 'deployed')")
        elif selector == "aca-job":
            for job in dm.get("scheduled_jobs", []):
                src = repo / job.get("src", f"src/jobs/{job['name']}")
                if not (src / "Dockerfile").exists():
                    gaps.append(
                        f"aca-job:yes but {src}/Dockerfile missing for "
                        f"job {job['name']!r}")
                if not (src / "main.py").exists():
                    gaps.append(
                        f"aca-job:yes but {src}/main.py missing for "
                        f"job {job['name']!r}")

    for bicep in (repo / "infra").glob("**/*.bicep"):
        rel = bicep.relative_to(repo / "infra")
        parts = rel.parts
        if "core" in parts or "modules" in parts or rel.name == "main.bicep":
            continue
        if rel.as_posix() in governance.get("auxiliary_modules", []):
            continue
        base = bicep.stem
        if base not in main_text and rel.as_posix() not in main_text:
            gaps.append(
                f"orphan Bicep module: infra/{rel.as_posix()} not "
                "referenced from main.bicep")

    src_dir = repo / "src"
    if src_dir.exists():
        for child in src_dir.iterdir():
            if not child.is_dir() or child.name in ("agent", "jobs", "__pycache__"):
                continue
            if child.name not in services:
                gaps.append(
                    f"orphan src folder: src/{child.name}/ has no entry in "
                    "azure.yaml services")
        jobs_dir = src_dir / "jobs"
        if jobs_dir.exists():
            for jchild in jobs_dir.iterdir():
                if not jchild.is_dir() or jchild.name == "__pycache__":
                    continue
                if jchild.name not in services:
                    gaps.append(
                        f"orphan src folder: src/jobs/{jchild.name}/ has no "
                        "entry in azure.yaml services")

    return _write_and_emit(out_path, "pre-deploy", gaps,
                           extra=extra)


def _presenter_deployment_gaps(repo, data, *, packaged=False):
    canonical = repo / "specs/manifest.json"
    try:
        with canonical.open("rb") as stream:
            raw = stream.read(2 * 1024 * 1024 + 1)
        if len(raw) > 2 * 1024 * 1024:
            return ["presenter: canonical manifest exceeds size limit"]
        canonical_data = json.loads(raw)
    except FileNotFoundError:
        canonical_data = {}
    except (OSError, ValueError):
        return ["presenter: canonical manifest unreadable or invalid"]
    if not isinstance(canonical_data, dict):
        return ["presenter: canonical manifest must be an object"]
    if "delivery_profile" not in data and "delivery_profile" not in canonical_data:
        return []
    catalog = Path(__file__).resolve().parents[3]
    if str(catalog) not in sys.path:
        sys.path.insert(0, str(catalog))
    try:
        from skills._shared.presenter import deployment_gaps, load_contract, selected
    except ImportError:
        return ["presenter: run safe-check from the complete pinned catalog (skills/_shared required)"]
    try:
        enabled = selected(repo)
        if data.get("delivery_profile", "default") != canonical_data.get("delivery_profile", "default"):
            return ["presenter: selected manifest differs from canonical specs/manifest.json"]
        if enabled:
            return deployment_gaps(repo, load_contract(repo),
                                   inventory=data.get("deployment_manifest"), packaged=packaged)
        return []
    except (ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
        return [f"presenter contract: {exc}"]


FOUNDRY_PROJECT_TYPE = "Microsoft.CognitiveServices/accounts/projects"


_DEFERRED_ROW = re.compile(
    r"^\|\s*SPEC § 11c modules (?P<mods>[^|]+?)\s*\|\s*not provisioned\s*\|", re.MULTILINE)


def _recorded_deferred_types(root: Path | None) -> set[str]:
    """Resource types threadlight-deploy recorded as not provisioned in specs/deferred-steps.md."""
    try:
        text = (Path(root) / "specs" / "deferred-steps.md").read_text(encoding="utf-8")
    except (OSError, TypeError):
        return set()
    types: set[str] = set()
    for row in _DEFERRED_ROW.finditer(text):
        for module in re.findall(r"`([a-z0-9-]+)`", row.group("mods")):
            types.update(SELECTOR_TO_RESOURCE_TYPES.get(module, []))
    return types


def _azure_yaml_service_hosts(root: Path | None) -> dict[str, str]:
    """Map azd service name -> host from azure.yaml (empty when absent/unreadable)."""
    try:
        text = (Path(root) / "azure.yaml").read_text(encoding="utf-8")
    except (OSError, TypeError):
        return {}
    try:
        import yaml
        services = (yaml.safe_load(text) or {}).get("services") or {}
        return {str(k): str((v or {}).get("host", "")) for k, v in services.items()}
    except ImportError:
        pass
    except Exception:  # noqa: BLE001 - optional enrichment, never fatal
        return {}
    # Stdlib fallback for copied CLIs without PyYAML: block-style services only.
    hosts: dict[str, str] = {}
    current = None
    in_services = False
    for line in text.splitlines():
        if re.match(r"^services:\s*$", line):
            in_services = True
            continue
        if in_services and re.match(r"^\S", line):
            break
        m = re.match(r"^  ([A-Za-z0-9_.-]+):\s*$", line) if in_services else None
        if m:
            current = m.group(1)
            continue
        m = re.match(r"^\s{4,}host:\s*['\"]?([A-Za-z0-9_.-]+)", line) if current else None
        if m:
            hosts[current] = m.group(1)
    return hosts


def _governance_enabled(data):
    """Conservative validation hint, never authority to disable a selected contract."""
    if not isinstance(data, dict):
        return True
    value = data.get("governance")
    return (bool({"governance_mode", "governanceMode"} & data.keys())
            or ("governance" in data and (value != {"mode": "off"}
                or bool({"framework", "tools", "lifecycle_bindings", "required", "requires"} & data.keys()))))


def _legacy_governance_unselected(repo, data, manifest_path):
    """Conservative stdlib-only fallback for the copied CLI, not a contract validator."""
    if _governance_enabled(data):
        return False
    try:
        def unique(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError()
                result[key] = value
            return result
        for path in {repo / "specs/manifest.json", Path(manifest_path) if manifest_path else repo / "specs/manifest.json",
                     repo / "specs/governance-contract.json", repo / "specs/SPEC.md"}:
            if (any(p.is_symlink() for p in (path, *path.parents))
                    or not path.resolve().is_relative_to(repo.resolve())):
                return False
            if not path.exists():
                continue
            with path.open("rb") as stream:
                raw = stream.read(2 * 1024 * 1024 + 1)
            if len(raw) > 2 * 1024 * 1024:
                return False
            if path.name == "governance-contract.json":
                return False
            if path.name == "SPEC.md":
                if re.search(r"governance", raw.decode("utf-8"), re.I):
                    return False
            elif _governance_enabled(json.loads(raw, object_pairs_hook=unique,
                    parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))):
                return False
        return True
    except (OSError, ValueError):
        return False


def _action_mode_gaps(repo) -> list[str]:
    """A recommend-only pilot (Fast-PoC) must expose no consequential tool.

    Recommend-only means the agent proposes and a person records, with
    governance not selected (SPEC 11a ``mode: off``); a write tool there would
    run unbound. A governed-write pilot (workshop) binds exactly one write to the
    governed tool gateway and keeps every other tool an unbound read; its
    selected binding still gets the usual ``governance:`` gaps. Pilots without
    ``action_mode`` are unaffected.
    """
    catalog = Path(__file__).resolve().parents[3]
    if (catalog / "skills" / "_shared").is_dir() and str(catalog) not in sys.path:
        sys.path.insert(0, str(catalog))
    try:
        from skills._shared.action_mode import governed_write_gaps, recommend_only_gaps
    except ImportError:
        return []
    try:
        return recommend_only_gaps(Path(repo)) + governed_write_gaps(Path(repo))
    except ValueError as exc:
        return [f"action-mode: {exc}"]


def _governance_static(repo, data, *, manifest_path=None):
    # The selection loader imports `skills._shared.*`. Run from an installed
    # catalog with cwd = the pilot and no PYTHONPATH, that import failed and a
    # valid selected contract was reported as invalid (2026-11-07 live run).
    catalog = Path(__file__).resolve().parents[3]
    if (catalog / "skills" / "_shared").is_dir() and str(catalog) not in sys.path:
        sys.path.insert(0, str(catalog))
    try:
        from governance_references.governance_static import check
    except ImportError:
        reference = Path(__file__).resolve().parent.parent / "references"
        if reference.is_dir():
            sys.path.insert(0, str(reference))
        try:
            from governance_static import check
        except ImportError:
            if _legacy_governance_unselected(repo, data, manifest_path):
                return {}
            return {"gaps": ["governance: install the governance safe-check collector package"],
                    "scope": "static-declarations-not-enforcement"}
    return check(repo, data, manifest_path=manifest_path)


# ---------------------------------------------------------------------------
# Phase 3 — post-deploy
# ---------------------------------------------------------------------------

def phase_postdeploy(manifest_path: Path, out_path: Path,
                     rg: str | None, repo_root: Path | None = None,
                     governance_dependencies: dict | None = None,
                     subscription: str | None = None) -> int:
    data = _load_manifest(manifest_path)
    dm = data["deployment_manifest"]
    raw_selectors = dm.get("module_selectors", {})
    selectors = {k for k, v in raw_selectors.items() if v == "yes"}
    expected_types = set(dm.get("expected_resource_types", []))
    channels = dm.get("channels", [])
    scheduled_jobs = dm.get("scheduled_jobs", [])
    gaps: list[str] = []
    # A non-"yes"/"no" value would otherwise silently disable that selector's checks.
    for k, v in raw_selectors.items():
        if v not in ("yes", "no"):
            gaps.append(f"selector {k!r}={v!r} must be 'yes' or 'no'")

    gaps.extend(_presenter_deployment_gaps(_repo_root_for_manifest(manifest_path, repo_root), data))
    rg = rg or os.environ.get("AZURE_RESOURCE_GROUP")
    if not rg:
        try:
            rg = subprocess.run(
                ["azd", "env", "get-value", "AZURE_RESOURCE_GROUP"],
                shell=False, capture_output=True, text=True, check=True,
            ).stdout.strip()
        except subprocess.CalledProcessError:
            rg = ""
    if not rg:
        print("[ERROR] AZURE_RESOURCE_GROUP env not set and "
              "`azd env get-value` failed. Pass --rg <name>.", file=sys.stderr)
        raise SystemExit(2)

    print(f"[ctx] resource_group={rg}")
    parent_target, parent_gaps = _parent_scope(dm, rg, subscription)
    gaps.extend(parent_gaps)

    def scoped_az(*args: str) -> str:
        # Never read an unknown scope; pin every read even if the CLI default changes.
        if parent_target is None:
            return "[]"
        return _az(*args, "--subscription", parent_target["subscription"])

    deployed_raw = scoped_az("resource", "list", "-g", rg,
                       "--query", "[].{type:type,name:name}", "-o", "json")
    deployed_resources = json.loads(deployed_raw or "[]")
    deployed_types = {r["type"] for r in deployed_resources}

    acas_raw = scoped_az("containerapp", "list", "-g", rg,
                   "--query",
                   "[].{name:name,fqdn:properties.configuration.ingress.fqdn,"
                   "image:properties.template.containers[0].image,"
                   "state:properties.runningStatus}",
                   "-o", "json")
    deployed_acas = json.loads(acas_raw or "[]")

    jobs_raw = scoped_az("containerapp", "job", "list", "-g", rg,
                   "--query",
                   "[].{name:name,schedule:properties.configuration."
                   "scheduleTriggerConfig.cronExpression,"
                   "image:properties.template.containers[0].image}", "-o", "json")
    deployed_jobs = json.loads(jobs_raw or "[]")

    bots_raw = scoped_az("resource", "list", "-g", rg,
                   "--resource-type", "Microsoft.BotService/botServices",
                   "-o", "json")
    deployed_bots = json.loads(bots_raw or "[]")

    # A type deploy itself recorded as "not provisioned" is reported as deferred,
    # not as a deployment failure; anything else missing stays a gap.
    recorded_deferred = _recorded_deferred_types(
        _repo_root_for_manifest(manifest_path, repo_root))
    missing_types = sorted(expected_types - deployed_types)
    deferred_types = [t for t in missing_types if t in recorded_deferred]
    for t in missing_types:
        if t not in recorded_deferred:
            gaps.append(f"missing resource type: {t}")

    for selector in selectors:
        if selector not in ACA_ROLE_KEYWORDS:
            continue
        keyword = ACA_ROLE_KEYWORDS[selector]
        if not any(keyword in a["name"].lower() for a in deployed_acas):
            gaps.append(
                f"selector {selector!r}=yes but no ACA matched name pattern "
                f"*{keyword}*")

    if "aca-bot" in selectors and not deployed_bots:
        gaps.append("aca-bot:yes but no Microsoft.BotService/botServices found")

    # ------------------------------------------------------------------
    # G9.1 — Image-probe behavioural check (image_probe_results)
    # Any deployed ACA / ACA Job whose container image matches the
    # azuredocs helloworld placeholder is a `azd provision`-only deploy
    # masquerading as a real one. azd will report SUCCESS but the SPEC
    # behaviour is missing.
    # ------------------------------------------------------------------
    image_probe_results: list[dict[str, Any]] = []
    for resource in deployed_acas + deployed_jobs:
        image = (resource.get("image") or "").strip()
        kind = "containerapp" if resource in deployed_acas else "containerapp-job"
        entry = {
            "name": resource.get("name"),
            "kind": kind,
            "image": image,
            "status": "OK",
        }
        if not image:
            entry["status"] = "no_image_reported"
            gaps.append(
                f"image-probe {kind} {resource.get('name')!r}: az returned "
                f"no image string (deploy state unknown)"
            )
        elif PLACEHOLDER_IMAGE_REGEX.match(image):
            entry["status"] = "PLACEHOLDER"
            gaps.append(
                f"image-probe {kind} {resource.get('name')!r} is running the "
                f"azuredocs helloworld placeholder ({image}). The real "
                f"application image was never promoted; run "
                f"`azd deploy <service>` for this service. See "
                f"threadlight-deploy Gotchas → fetch-container-image pattern."
            )
        image_probe_results.append(entry)

    # ------------------------------------------------------------------
    # G9.2 — Job execution-success behavioural check
    # For each deployed ACA Job, fetch the last JOB_EXECUTION_WINDOW
    # executions; trip the gate if ALL of them are status=Failed.
    # Catches silent cron rot — the deploy succeeded but the cron
    # crashes on every tick.
    # ------------------------------------------------------------------
    job_health_results: list[dict[str, Any]] = []
    for job in deployed_jobs:
        job_name = job.get("name") or ""
        if not job_name:
            continue
        try:
            execs_raw = scoped_az(
                "containerapp", "job", "execution", "list",
                "-n", job_name, "-g", rg,
                "--query",
                f"sort_by([], &properties.startTime)[-{JOB_EXECUTION_WINDOW}:]"
                ".{name:name,status:properties.status,startTime:"
                "properties.startTime}",
                "-o", "json",
            )
            executions = json.loads(execs_raw or "[]")
        except (subprocess.CalledProcessError, json.JSONDecodeError) as exc:
            job_health_results.append({
                "name": job_name, "status": "probe_failed",
                "error": str(exc)[:200],
            })
            gaps.append(
                f"job-success probe failed for {job_name!r}: {exc} "
                f"(unable to verify last {JOB_EXECUTION_WINDOW} executions)"
            )
            continue
        statuses = [e.get("status") for e in executions]
        if not executions:
            job_health_results.append({
                "name": job_name, "status": "no_executions_yet",
                "executions": [],
            })
            continue
        all_failed = bool(statuses) and all(s == "Failed" for s in statuses)
        entry = {
            "name": job_name,
            "executions_checked": len(executions),
            "statuses": statuses,
            "status": "OK" if not all_failed else "ALL_FAILED",
        }
        if all_failed:
            gaps.append(
                f"job-success {job_name!r}: last {len(executions)} "
                f"executions ALL Failed ({', '.join(e.get('name','?') for e in executions)}). "
                f"Cron is dead even though deploy succeeded — investigate "
                f"replica logs and image entrypoint."
            )
        job_health_results.append(entry)

    # ------------------------------------------------------------------
    # G9.3 — App Insights existence behavioural check (appin_health)
    # If the SPEC declared `app-insights: yes` (or expected_resource_types
    # includes `Microsoft.Insights/components`), the post-deploy gate FAILS
    # if no AppIn resource exists in the deployed RG. Catches the silent
    # observability gap discovered in recent pilots (azd up returned
    # 0 but App Insights stayed completely empty because the bicep module
    # was never composed in main.bicep). See threadlight-deploy observability reference (references/observability).
    # ------------------------------------------------------------------
    appin_health_results: list[dict[str, Any]] = []
    appin_expected = (
        "app-insights" in selectors
        or "Microsoft.Insights/components" in expected_types
        or "appinsights" in selectors
    )
    if appin_expected:
        try:
            appin_raw = scoped_az(
                "resource", "list",
                "-g", rg,
                "--resource-type", "Microsoft.Insights/components",
                "--query", "[].{name:name,id:id,kind:kind}",
                "-o", "json",
            )
            appin_resources = json.loads(appin_raw or "[]")
        except (subprocess.CalledProcessError, json.JSONDecodeError) as exc:
            appin_health_results.append({
                "status": "probe_failed", "error": str(exc)[:200],
            })
            gaps.append(
                f"appin-existence probe failed: {exc} "
                f"(unable to verify Microsoft.Insights/components in {rg})"
            )
        else:
            if not appin_resources:
                appin_health_results.append({
                    "status": "MISSING",
                    "expected": "Microsoft.Insights/components",
                    "found_in_rg": [],
                })
                gaps.append(
                    f"appin-existence: SPEC declared app-insights but NO "
                    f"Microsoft.Insights/components resource exists in "
                    f"{rg!r}. azd up returned success but App Insights was "
                    f"never provisioned — agent traces, MCP tool calls, and "
                    f"cron logs will be silently lost. Check that "
                    f"infra/main.bicep includes app-insights.bicep (always-on). "
                    f"See threadlight-deploy observability reference (references/observability) for the drop-in module."
                )
            else:
                for appin in appin_resources:
                    appin_health_results.append({
                        "name": appin.get("name"),
                        "kind": appin.get("kind"),
                        "status": "OK",
                    })
    else:
        # SPEC did not declare AppIn. Record the check was skipped so the
        # auditor can see we considered it; do NOT trip the gate.
        appin_health_results.append({
            "status": "not_required_by_spec",
            "note": (
                "SPEC § 11c did not include app-insights selector AND "
                "expected_resource_types did not include "
                "Microsoft.Insights/components. Add them to enable "
                "this gate. (Threadlight default: app-insights is "
                "always-on — see threadlight-deploy observability reference (references/observability).)"
            ),
        })

    # ------------------------------------------------------------------
    # G9.4 — Bot AUTHTYPE behavioural check (bot_auth_health)
    # When the SPEC declares aca-bot AND the deployed Bot Service is
    # registered as appType=UserAssignedMSI, the bot ACA's env block
    # MUST contain CONNECTIONS__SERVICE_CONNECTION__SETTINGS__AUTHTYPE
    # =UserManagedIdentity. Without it, the microsoft-agents-* SDK
    # falls back to ConfidentialClient flow and demands a client secret
    # the deploy never provisioned -> every real Teams message comes
    # back as HTTP 500 with AADSTS7000216 in the bot logs. The synthetic
    # _probe_teams() check returns OK_jwt_alive (JWT middleware fires
    # BEFORE outbound token acquisition), so this gap escapes channel
    # reachability. Caught in recent pilots; protecting future pilots.
    # ------------------------------------------------------------------
    bot_auth_health_results: list[dict[str, Any]] = []
    if "aca-bot" in selectors:
        for bot_svc in deployed_bots:
            bot_name = bot_svc.get("name") or ""
            try:
                bot_props_raw = scoped_az(
                    "bot", "show", "-g", rg, "-n", bot_name,
                    "--query",
                    "{appType:properties.msaAppType,"
                    "msaAppId:properties.msaAppId}",
                    "-o", "json",
                )
                bot_props = json.loads(bot_props_raw or "{}")
            except (subprocess.CalledProcessError, json.JSONDecodeError) as exc:
                bot_auth_health_results.append({
                    "name": bot_name, "status": "probe_failed",
                    "error": str(exc)[:200],
                })
                continue
            app_type = (bot_props.get("appType") or "").strip()
            if app_type != "UserAssignedMSI":
                bot_auth_health_results.append({
                    "name": bot_name, "appType": app_type,
                    "status": "skipped_not_uami",
                })
                continue
            bot_aca = next(
                (a for a in deployed_acas if "bot" in a["name"].lower()),
                None,
            )
            if not bot_aca:
                bot_auth_health_results.append({
                    "bot_service": bot_name, "appType": app_type,
                    "status": "no_aca_matched",
                })
                gaps.append(
                    f"bot-authtype: Bot Service {bot_name!r} is "
                    f"appType=UserAssignedMSI but no ACA matched name "
                    f"pattern *bot* — cannot verify AUTHTYPE env"
                )
                continue
            try:
                env_raw = scoped_az(
                    "containerapp", "show", "-g", rg, "-n", bot_aca["name"],
                    "--query",
                    "properties.template.containers[0].env[].{name:name,"
                    "value:value}",
                    "-o", "json",
                )
                env_vars = json.loads(env_raw or "[]")
            except (subprocess.CalledProcessError, json.JSONDecodeError) as exc:
                bot_auth_health_results.append({
                    "bot_service": bot_name, "aca": bot_aca["name"],
                    "status": "env_probe_failed", "error": str(exc)[:200],
                })
                continue
            authtype_var = next(
                (v for v in env_vars
                 if v.get("name") == "CONNECTIONS__SERVICE_CONNECTION__"
                                     "SETTINGS__AUTHTYPE"),
                None,
            )
            authtype_value = (authtype_var or {}).get("value", "")
            entry = {
                "bot_service": bot_name, "aca": bot_aca["name"],
                "appType": app_type, "authtype": authtype_value,
            }
            if authtype_value != "UserManagedIdentity":
                entry["status"] = "AUTHTYPE_MISSING_OR_WRONG"
                gaps.append(
                    f"bot-authtype {bot_aca['name']!r}: Bot Service "
                    f"{bot_name!r} is appType=UserAssignedMSI but ACA env "
                    f"CONNECTIONS__SERVICE_CONNECTION__SETTINGS__AUTHTYPE="
                    f"{authtype_value!r} (expected 'UserManagedIdentity'). "
                    f"Without it MSAL falls back to ConfidentialClient -> "
                    f"AADSTS7000216 on every Teams message. Patch with "
                    f"`az containerapp update --set-env-vars CONNECTIONS"
                    f"__SERVICE_CONNECTION__SETTINGS__AUTHTYPE="
                    f"UserManagedIdentity` AND fix Bicep main.bicep / "
                    f"foundry-teams-bot Bicep snippet."
                )
            else:
                entry["status"] = "OK"
            bot_auth_health_results.append(entry)

    # ------------------------------------------------------------------
    # G9.5 — Cosmos firewall pilot-posture (cosmos_firewall_health)
    # When the SPEC declares cosmos-db, every Cosmos account in the RG
    # MUST have publicNetworkAccess=Enabled OR the deploy is silently
    # broken: seed scripts get Forbidden ("Request originated from IP
    # X.X.X.X through public internet"), the data-realism gate (G9.6)
    # then fails with empty containers, and the agent honestly reports
    # "case not found" on every realistic prompt. Trips even when ACA
    # workloads CAN reach Cosmos (because they're inside the trusted
    # Azure backbone) — because operator workstations + postdeploy
    # hooks cannot.
    #
    # Origin: pilot retrospective — Bicep declared PNA=Enabled but
    # Azure Policy / a stray `az cosmosdb update --public-network-access
    # Disabled` drifted it back. azd up returned 0; postdeploy seed
    # crashed; analyst typed real case id; agent said "not found";
    # 90 minutes lost diagnosing.
    # ------------------------------------------------------------------
    # ------------------------------------------------------------------
    # G9.8 — Private network (private_network_health), private profile only.
    # specs/deployment-posture.md `networking: private` (generate_only
    # --profile private): every data plane private, approved private endpoints,
    # linked private DNS, internal Container Apps environment, hosted-agent
    # VNet injection. Control-plane reads, so it runs from the laptop.
    # ------------------------------------------------------------------
    posture = network_posture(_repo_root_for_manifest(manifest_path, repo_root))
    private_network_results: list[dict[str, Any]] | dict[str, Any]
    if posture == "private":
        try:
            pn_gaps, private_network_results = private_network_gaps(*_collect_private_network(scoped_az, rg))
        except (subprocess.CalledProcessError, json.JSONDecodeError, KeyError, IndexError) as exc:
            pn_gaps, private_network_results = [f"private-network probe failed: {str(exc)[:200]}"], []
        gaps.extend(pn_gaps)
    else:
        private_network_results = {"status": "not_required_by_posture", "networking": posture}

    cosmos_firewall_health_results: list[dict[str, Any]] = []
    if "cosmos-db" in selectors and posture == "private":
        cosmos_firewall_health_results.append({
            "status": "covered_by_private_network",
            "note": "networking: private — Cosmos DB must have publicNetworkAccess Disabled (G9.8).",
        })
    elif "cosmos-db" in selectors:
        try:
            cosmos_raw = scoped_az(
                "cosmosdb", "list", "-g", rg,
                "--query",
                "[].{name:name,pna:publicNetworkAccess,"
                "bypass:networkAclBypass,"
                "ipRules:ipRules[].ipAddressOrRange}",
                "-o", "json",
            )
            cosmos_accounts = json.loads(cosmos_raw or "[]")
        except (subprocess.CalledProcessError, json.JSONDecodeError) as exc:
            cosmos_firewall_health_results.append({
                "status": "probe_failed", "error": str(exc)[:200],
            })
            gaps.append(
                f"cosmos-firewall probe failed: {exc} "
                f"(unable to verify publicNetworkAccess in {rg})"
            )
        else:
            if not cosmos_accounts:
                cosmos_firewall_health_results.append({
                    "status": "no_account_found",
                })
                gaps.append(
                    f"cosmos-firewall: SPEC declared cosmos-db but NO "
                    f"Microsoft.DocumentDB/databaseAccounts found in "
                    f"{rg!r}. Structural check (G7) should also have "
                    f"caught this — investigate Bicep composition."
                )
            for acct in cosmos_accounts:
                pna = (acct.get("pna") or "").strip()
                bypass = (acct.get("bypass") or "").strip()
                ip_rules = acct.get("ipRules") or []
                entry = {
                    "name": acct.get("name"),
                    "publicNetworkAccess": pna,
                    "networkAclBypass": bypass,
                    "ipRules": ip_rules,
                }
                if pna == "Disabled":
                    entry["status"] = "PNA_DISABLED"
                    gaps.append(
                        f"cosmos-firewall {acct.get('name')!r}: "
                        f"publicNetworkAccess=Disabled. Seed scripts "
                        f"and operator workstations CANNOT reach "
                        f"Cosmos (ipRules is IGNORED when PNA is "
                        f"Disabled). Pilot fix: "
                        f"`az cosmosdb update -g {rg} -n {acct.get('name')} "
                        f"--public-network-access Enabled`. Permanent "
                        f"fix: Bicep cosmos-db.bicep with "
                        f"pilotPosture=true (PNA=Enabled + "
                        f"networkAclBypass=AzureServices + ipAllowlist). "
                        f"See threadlight-deploy/references/azd-modules Cosmos firewall callout + "
                        f"threadlight-mcp-aca runbook."
                    )
                else:
                    entry["status"] = "OK"
                cosmos_firewall_health_results.append(entry)
    else:
        cosmos_firewall_health_results.append({
            "status": "not_required_by_spec",
            "note": (
                "SPEC § 11c did not include cosmos-db selector. "
                "Add it to enable this gate."
            ),
        })

    channel_results: list[dict[str, Any]] = []
    service_hosts = _azure_yaml_service_hosts(
        _repo_root_for_manifest(manifest_path, repo_root))
    # Design manifests name services generically ("agent"); azure.yaml may name the
    # same hosted agent after the process. Fall back to the manifest's declared host.
    for svc_entry in dm.get("services", []) or []:
        if isinstance(svc_entry, dict) and svc_entry.get("name") and svc_entry.get("host"):
            service_hosts.setdefault(str(svc_entry["name"]), str(svc_entry["host"]))
    for ch in channels:
        ch_type = ch.get("type", "").lower()
        ch_name = ch.get("name", "?")
        svc = ch.get("service", "")
        target = next((a for a in deployed_acas
                       if svc and svc in a["name"].lower()), None)
        result: dict[str, Any] = {
            "name": ch_name, "type": ch_type, "service": svc,
            "fqdn": target["fqdn"] if target else None,
            "status": "skipped",
        }
        if not target and service_hosts.get(svc) == "azure.ai.agent":
            # Foundry hosted agents are served by the Foundry project (playground /
            # Responses API), not by an ACA ingress. Require the project to exist.
            result["host"] = "azure.ai.agent"
            if FOUNDRY_PROJECT_TYPE in deployed_types:
                result["status"] = "foundry_hosted_agent"
            else:
                result["status"] = "foundry_project_missing"
                gaps.append(f"channel {ch_name!r} ({ch_type}): service {svc!r} is a "
                            f"Foundry hosted agent but no Foundry project "
                            f"({FOUNDRY_PROJECT_TYPE}) is deployed")
        elif not target:
            result["status"] = "no_aca_matched"
            if ch_type in ("web", "teams"):
                gaps.append(f"channel {ch_name!r} ({ch_type}): no matching ACA")
        elif ch_type == "web":
            result["status"] = _probe_web(target["fqdn"], gaps, ch_name, private=posture == "private")
        elif ch_type == "teams":
            result["status"] = _probe_teams(target["fqdn"], gaps, ch_name, private=posture == "private")
        if result["status"] == NOT_REACHABLE_FROM_HERE:
            result["note"] = PRIVATE_CHANNEL_NOTE
        channel_results.append(result)

    job_results: list[dict[str, Any]] = []
    for job in scheduled_jobs:
        # Match deployed job by ANY token of manifest name (split on '-').
        # The Bicep convention drops descriptor suffixes (e.g. manifest
        # 'deadline-watcher' deploys as 'ca-job-deadline-{token}'),
        # so a strict substring match would false-flag.
        name_tokens = [t for t in job["name"].lower().split("-") if t]
        match = next(
            (j for j in deployed_jobs
             if any(tok in j["name"].lower() for tok in name_tokens)),
            None,
        )
        if not match:
            gaps.append(f"missing scheduled job: {job['name']}")
            job_results.append({"name": job["name"], "status": "missing"})
            continue
        if match["schedule"] != job.get("schedule"):
            gaps.append(
                f"job {job['name']} cron drift: deployed={match['schedule']!r} "
                f"expected={job.get('schedule')!r}")
            job_results.append({"name": job["name"],
                                "deployed_schedule": match["schedule"],
                                "expected_schedule": job.get("schedule"),
                                "status": "drift"})
        else:
            job_results.append({"name": job["name"],
                                "schedule": match["schedule"], "status": "OK"})

    # ------------------------------------------------------------------
    # G9.7 — Integration binding (integration_binding)
    # A system integration whose deployment snapshot declares availability
    # `real` must not still resolve to the scaffolded mock MCP endpoint. This
    # is a pure, file-only check (deployment_manifest.integrations[] vs the
    # effective mcp-config.json) folded into the same failure contract as every
    # other post-deploy gap. It only fires on a certain contradiction, so a
    # snapshot with no integrations (or all-mock integrations) adds nothing.
    # ------------------------------------------------------------------
    integrations = dm.get("integrations", [])
    resolved_root = _repo_root_for_manifest(manifest_path, repo_root)
    effective_mcp_config = _load_effective_mcp_config(resolved_root)
    binding_gaps = integration_binding_gaps(integrations, effective_mcp_config)
    gaps.extend(binding_gaps)
    gaps.extend(_action_mode_gaps(resolved_root))
    integration_binding_results = {
        "integrations_declared": len(integrations) if isinstance(integrations, list) else 0,
        "mcp_config_present": bool(effective_mcp_config),
        "gaps": binding_gaps,
    }

    payload = {
        "phase": "post-deploy",
        "checked_at": _utc_now(),
        "deployed_at": _utc_now(),
        "deployment_manifest": dm,
        "rg": rg,
        "parent_target": parent_target,
        "checked_selectors": sorted(selectors),
        "deployed_resource_types": sorted(deployed_types),
        "deferred_resource_types": deferred_types,
        "image_probe": image_probe_results,
        "job_health": job_health_results,
        "appin_health": appin_health_results,
        "bot_auth_health": bot_auth_health_results,
        "cosmos_firewall_health": cosmos_firewall_health_results,
        "private_network_health": private_network_results,
        "integration_binding": integration_binding_results,
        "channels": channel_results,
        "scheduled_jobs": job_results,
        "gaps": gaps,
    }
    health = _governance_static(resolved_root, data, manifest_path=manifest_path)
    if health:
        governance_gaps = [*parent_gaps, *health.get("gaps", [])]
        payload.update(governance_health=health, governance_probes=[], governance_gaps=governance_gaps)
        configuration = resolved_root / ".threadlight/governance-probe.json"
        if not configuration.is_file():
            governance_gaps.append("governance: no explicit signed safe probe configuration; not verified")
        elif not governance_gaps:
            try:
                import asyncio
                try:
                    from governance_references.governance_probe import collect_project
                except ImportError:
                    from governance_probe import collect_project
                collected = asyncio.run(collect_project(
                    resolved_root, configuration, manifest_path=manifest_path,
                    **{**(governance_dependencies or {}), "required_target": parent_target}))
                governance_gaps.extend(collected["governance_gaps"])
                payload.update({k: v for k, v in collected.items() if k != "governance_gaps"})
            except Exception:
                governance_gaps.append("governance: collector unavailable; not verified")
        gaps.extend(g for g in governance_gaps if g not in parent_gaps)
    out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return _emit(out_path, gaps)


# Private profile: a channel on an internal Container Apps environment resolves only
# inside the VNet. A connection failure from outside is expected, not a channel gap;
# the channel is then verified from the operator host (private-profile.md "Run order").
NOT_REACHABLE_FROM_HERE = "not_reachable_from_here"
PRIVATE_CHANNEL_NOTE = ("private channel: not reachable from this machine and not verified here; check it "
                        "from inside the VNet, e.g. python scripts/private/vnet_run.py run "
                        "'curl -fsS https://<channel fqdn>/'")


def _unreachable(exc: Exception) -> bool:
    """Name resolution or connection failure (no HTTP answer at all)."""
    reason = getattr(exc, "reason", exc)
    return isinstance(reason, OSError) and not isinstance(exc, urllib.error.HTTPError)


def _probe_web(fqdn: str, gaps: list[str], name: str, private: bool = False) -> str:
    if not fqdn:
        gaps.append(f"channel {name!r}: ACA has no fqdn")
        return "no_fqdn"
    try:
        with urllib.request.urlopen(f"https://{fqdn}/", timeout=10) as resp:
            if resp.status == 200:
                return "OK"
            gaps.append(f"channel {name!r}: GET / returned HTTP {resp.status}")
            return f"HTTP_{resp.status}"
    except urllib.error.HTTPError as e:
        gaps.append(f"channel {name!r}: HTTP {e.code} on GET /")
        return f"HTTP_{e.code}"
    except Exception as e:
        if private and _unreachable(e):
            return NOT_REACHABLE_FROM_HERE
        gaps.append(f"channel {name!r}: web probe failed: {e}")
        return "ERROR"


def _probe_teams(fqdn: str, gaps: list[str], name: str, private: bool = False) -> str:
    """Bot is healthy when POST /api/messages returns 401 + JWT-rejection
    body (microsoft-agents SDK middleware alive)."""
    if not fqdn:
        gaps.append(f"channel {name!r}: bot ACA has no fqdn")
        return "no_fqdn"
    try:
        req = urllib.request.Request(
            f"https://{fqdn}/api/messages",
            data=b"{}", method="POST",
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=10):
            gaps.append(
                f"channel {name!r}: POST /api/messages returned 200 "
                "(JWT middleware NOT enforcing!)")
            return "JWT_NOT_ENFORCING"
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return "OK_jwt_alive"
        gaps.append(f"channel {name!r}: bot returned HTTP {e.code}")
        return f"HTTP_{e.code}"
    except Exception as e:
        if private and _unreachable(e):
            return NOT_REACHABLE_FROM_HERE
        gaps.append(f"channel {name!r}: bot probe failed: {e}")
        return "ERROR"


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _emit(out_path: Path, gaps: list[str]) -> int:
    if gaps:
        print(f"\n[FAIL] {len(gaps)} gap(s):")
        for g in gaps:
            print(f"  - {g}")
        print(f"\n        manifest: {out_path}")
        return 1
    print(f"\n[OK] gate passed (manifest: {out_path})")
    return 0


def _write_and_emit(out_path: Path, phase: str, gaps: list[str],
                    extra: dict[str, Any] | None = None) -> int:
    payload = {"phase": phase, "checked_at": _utc_now(),
               **(extra or {}), "gaps": gaps}
    out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return _emit(out_path, gaps)


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="safe-check",
        description="threadlight completeness gate (design / pre-deploy / "
                    "post-deploy)")
    parser.add_argument("--phase", required=True,
                        choices=["design", "pre-deploy", "post-deploy"])
    parser.add_argument("--manifest", default="specs/manifest.json",
                        help="Path to manifest.json (default: %(default)s)")
    parser.add_argument("--out", default="tests",
                        help="Output directory for the safe-check manifest "
                             "(default: %(default)s). A value ending in .json "
                             "is used as the exact output file path.")
    parser.add_argument("--rg",
                        help="Override AZURE_RESOURCE_GROUP for post-deploy")
    parser.add_argument("--subscription",
                        help="Post-deploy subscription ID or name (default: current CLI account)")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()

    repo = Path.cwd()
    manifest_path = repo / args.manifest
    out_target = (repo / args.out).resolve()
    explicit_file = out_target.suffix.lower() == ".json"
    out_dir = out_target.parent if explicit_file else out_target
    out_dir.mkdir(parents=True, exist_ok=True)

    def out_file(default_name: str) -> Path:
        return out_target if explicit_file else out_dir / default_name

    if args.phase == "post-deploy":
        return phase_postdeploy(manifest_path, out_file("postdeploy-manifest.json"),
                                args.rg, repo_root=repo,
                                subscription=args.subscription)
    if args.phase == "design":
        return phase_design(manifest_path, out_file("safe-check-design-manifest.json"))
    return phase_predeploy(repo, manifest_path, out_file("safe-check-predeploy-manifest.json"))


if __name__ == "__main__":
    raise SystemExit(main())
