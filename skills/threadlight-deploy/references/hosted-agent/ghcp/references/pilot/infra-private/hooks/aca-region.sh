#!/bin/sh
# azd preprovision hook, both profiles: the Container Apps environment region
# (deploy failure mode F-24). The private profile calls it from preprovision.sh;
# the Fast-PoC profile runs it directly. Control plane only, read-only unless a
# fallback is applied (`azd env set ACA_LOCATION`).
set -eu

# Container Apps environment region (deploy failure mode F-24). A new managed
#    environment can fail with ManagedEnvironmentCapacityHeavyUsageError when the
#    region has no capacity; Learn's recovery is another region or a later retry:
#    https://learn.microsoft.com/azure/container-apps/troubleshoot-environment-capacity
#    The probe runs before every provision. THREADLIGHT_ACA_CAPACITY_PROBE:
#      check (default)  read-only: the region offers Microsoft.App/managedEnvironments,
#                       no earlier deployment in AZURE_RESOURCE_GROUP failed there
#                       with the capacity error, and no environment there is stuck:
#                       create accepted, then a non-terminal state (`Updating`, ...)
#                       for more than THREADLIGHT_ACA_STUCK_MINUTES (default 15).
#                       Observed in the 2026-12-15 live run (about 30 minutes in
#                       Updating); Learn documents only the capacity error;
#      create           also creates and deletes a throwaway environment (no VNet) in
#                       the existing resource group before provisioning;
#      off              skip.
#    On a capacity signal only the environment (MCP server, workspace) moves, through
#    ACA_LOCATION (infra parameter acaLocation); Foundry, models, data and telemetry
#    stay in AZURE_LOCATION. The policy comes from the SPEC, never forced on every
#    project:
#      deployment_target (SPEC § 11f, else specs/deployment-posture.md, else
#        THREADLIGHT_DEPLOYMENT_TARGET) demo-sandbox or customer-pilot: automatic
#        fallback, recorded in specs/region-decisions.md and as a recovery_events
#        entry in .threadlight/auto-state.json;
#      residency (SPEC § 12) declared: only regions of the same geography (EU means
#        the EU Data Boundary, EU and EFTA countries:
#        https://learn.microsoft.com/privacy/eudb/eu-data-boundary-learn);
#      production-bound, or no deployment target: stop and ask (the operator answers
#        with `azd env set ACA_LOCATION <region>`).
#    THREADLIGHT_ACA_FALLBACK_REGIONS (comma-separated) replaces the candidate order;
#    residency still filters it.
python3 - <<'PY'
import json, os, re, subprocess, sys, time
from datetime import datetime, timezone
from pathlib import Path

CAPACITY = "ManagedEnvironmentCapacityHeavyUsageError"
TARGETS = ("demo-sandbox", "customer-pilot", "production-bound")
# Region -> geography (the country is where the region is). EU: EU and EFTA countries.
GEOGRAPHIES = {
    "EU": ["swedencentral", "germanywestcentral", "francecentral", "italynorth", "polandcentral",
           "spaincentral", "northeurope", "westeurope", "norwayeast", "switzerlandnorth"],
    "UK": ["uksouth", "ukwest"],
    "US": ["westus3", "eastus2", "northcentralus", "eastus", "centralus", "southcentralus",
           "westus2", "westus"],
    "INDIA": ["centralindia", "southindia"],
}
GEO_OF = {r: g for g, regions in GEOGRAPHIES.items() for r in regions}


def say(msg):
    print(f"preprovision: {msg}", flush=True)


def stop(msg):
    print(f"preprovision: STOP: {msg}", file=sys.stderr, flush=True)
    sys.exit(1)


def az(*args):
    proc = subprocess.run(["az", *args], capture_output=True, text=True)
    return proc.returncode, proc.stdout, proc.stderr


def az_json(*args):
    rc, out, _ = az(*args, "-o", "json")
    if rc != 0:
        return None
    try:
        return json.loads(out or "null")
    except ValueError:
        return None


def norm(region):
    return re.sub(r"[^a-z0-9]", "", (region or "").lower())


def read(path):
    p = Path(path)
    return p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""


def deployment_target():
    for text in (read("specs/SPEC.md"), read("specs/deployment-posture.md")):
        m = re.search(r"^\s*deployment_target:\s*`?([a-z-]+)`?\s*(?:#.*)?$", text, re.M)
        if m and m.group(1) in TARGETS:
            return m.group(1)
    env = os.environ.get("THREADLIGHT_DEPLOYMENT_TARGET", "").strip()
    return env if env in TARGETS else None


def residency():
    """SPEC § 12 `- **residency**: `EU``. The template's choice list counts as unset."""
    m = re.search(r"^\s*-\s*\*\*residency\*\*\s*:\s*(.+)$", read("specs/SPEC.md"), re.M)
    if not m:
        return None, []
    line = m.group(1)
    values = re.findall(r"`([^`]+)`", line) or [line.strip()]
    if re.search(r"`\s*\|\s*`", line) or values[0].startswith("["):
        return None, []
    cited = [norm(r) for r in re.findall(r"[a-z]+[a-z0-9]*", line.lower()) if norm(r) in GEO_OF]
    return values[0].strip().upper(), cited


def allowed(region, res, cited):
    if res is None:
        return True
    if res in GEOGRAPHIES:
        return GEO_OF.get(region) == res
    return region in cited  # multi-region: only the regions the SPEC names


offered_cache = []


def offered(region):
    if not offered_cache:
        locs = az_json("provider", "show", "--namespace", "Microsoft.App", "--query",
                       "resourceTypes[?resourceType=='managedEnvironments'].locations[]")
        offered_cache.append({norm(x) for x in locs} if isinstance(locs, list) else None)
    known = offered_cache[0]
    return None if known is None else norm(region) in known


TERMINAL = {"succeeded", "failed", "canceled", "cancelled", "deleting", "scheduledfordelete"}


def stuck_minutes():
    raw = os.environ.get("THREADLIGHT_ACA_STUCK_MINUTES", "15").strip()
    if not raw.isdigit() or int(raw) < 1:
        stop(f"THREADLIGHT_ACA_STUCK_MINUTES must be a whole number of minutes >= 1, got {raw}")
    return int(raw)


def stuck(region, rg):
    """An environment in this resource group and region left in a non-terminal state past the bound."""
    if not rg:
        return None
    envs = az_json("resource", "list", "--resource-group", rg, "--resource-type",
                   "Microsoft.App/managedEnvironments", "--expand", "createdTime,changedTime") or []
    now = datetime.now(timezone.utc)
    for env in envs:
        if not isinstance(env, dict) or norm(env.get("location")) != norm(region):
            continue
        state = str(env.get("provisioningState") or (env.get("properties") or {}).get("provisioningState") or "")
        since = env.get("changedTime") or env.get("createdTime") or ""
        if not state or state.lower() in TERMINAL or not since:
            continue
        try:
            started = datetime.fromisoformat(since.replace("Z", "+00:00"))
        except ValueError:
            continue
        minutes = int((now - started).total_seconds() // 60)
        if minutes >= stuck_minutes():
            return f"environment {env.get('name')} stuck in {state} for {minutes} min"
    return None


def capacity_failed(region, rg):
    """An earlier deployment in this resource group failed with the capacity error there."""
    if not rg:
        return False
    envs = az_json("resource", "list", "--resource-group", rg, "--resource-type",
                   "Microsoft.App/managedEnvironments") or []
    here = {e.get("name") for e in envs if isinstance(e, dict) and norm(e.get("location")) == norm(region)}
    if not here:
        return False
    failed = az_json("deployment", "group", "list", "--resource-group", rg, "--query",
                     "[?properties.provisioningState=='Failed'].name") or []
    for name in failed[:5]:
        for op in az_json("deployment", "operation", "group", "list", "--resource-group", rg,
                          "--name", name) or []:
            target = ((op.get("properties") or {}).get("targetResource") or {}).get("resourceName")
            if target in here and CAPACITY in json.dumps(op):
                return True
    return False


def create_probe(region, rg):
    if not rg or az("group", "show", "--name", rg)[0] != 0:
        say(f"create probe skipped for {region}: resource group {rg or '(unset)'} doesn't exist yet")
        return None
    name = f"cae-probe-{norm(region)}"[:32]
    rc, _, err = az("containerapp", "env", "create", "--resource-group", rg, "--name", name,
                    "--location", region, "--logs-destination", "none", "--enable-workload-profiles",
                    "-o", "none")
    if rc == 0:
        az("containerapp", "env", "delete", "--resource-group", rg, "--name", name, "--yes", "--no-wait")
        return True
    if CAPACITY in err:
        az("containerapp", "env", "delete", "--resource-group", rg, "--name", name, "--yes", "--no-wait")
        return False
    say(f"create probe inconclusive in {region}: {err.strip().splitlines()[-1] if err.strip() else rc}")
    return None


stuck_reason = {}


def probe(region, rg, mode):
    """'ok', 'unsupported', 'capacity', 'stuck' or 'unknown'."""
    if offered(region) is False:
        return "unsupported"
    if capacity_failed(region, rg):
        return "capacity"
    why = stuck(region, rg)
    if why:
        stuck_reason[region] = why
        return "stuck"
    if mode == "create":
        created = create_probe(region, rg)
        if created is False:
            return "capacity"
    return "ok" if offered(region) else "unknown"


def record(primary, chosen, reason, target, res):
    log = Path("specs/region-decisions.md")
    log.parent.mkdir(parents=True, exist_ok=True)
    if not log.is_file():
        log.write_text("# Region decisions\n\nAppended by `hooks/preprovision.sh` (deploy failure mode F-24). "
                       "Only the Container Apps environment moves; Foundry, models, data and telemetry stay "
                       "in the pilot region.\n\n| When (UTC) | Pilot region | ACA region | Reason | "
                       "deployment_target | residency |\n|---|---|---|---|---|---|\n", encoding="utf-8")
    when = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with log.open("a", encoding="utf-8") as fh:
        fh.write(f"| {when} | {primary} | {chosen} | {reason} | {target} | {res or 'not declared'} |\n")
    # The same recovery_events entry threadlight-auto's region fallback policy records.
    state_path = Path(".threadlight/auto-state.json")
    try:
        state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {}
    except ValueError:
        state = {}
    state = state if isinstance(state, dict) else {}
    state.setdefault("recovery_events", []).append({
        "signature": f"F-24 {reason}", "at": when, "scope": "Container Apps environment (ACA_LOCATION)",
        "old_region": os.environ.get("ACA_LOCATION") or primary, "new_region": chosen,
        "deployment_target": target, "residency": res or "not declared",
        "learn": "https://learn.microsoft.com/azure/container-apps/troubleshoot-environment-capacity"})
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def main():
    mode = os.environ.get("THREADLIGHT_ACA_CAPACITY_PROBE", "check")
    if mode == "off":
        say("Container Apps capacity probe off (THREADLIGHT_ACA_CAPACITY_PROBE=off)")
        return
    if mode not in ("check", "create"):
        stop(f"THREADLIGHT_ACA_CAPACITY_PROBE must be check, create or off, got {mode}")
    primary = norm(os.environ["AZURE_LOCATION"])
    aca = norm(os.environ.get("ACA_LOCATION", "")) or primary
    rg = os.environ.get("AZURE_RESOURCE_GROUP", "")
    landing = bool(os.environ.get("THREADLIGHT_EXISTING_VNET_ID") or os.environ.get("THREADLIGHT_DNS_ZONES_RG"))
    target = deployment_target()
    res, cited = residency()
    if aca != primary:
        if landing:
            stop(f"ACA_LOCATION={aca} needs the template's own VNet and DNS zones; in landing-zone mode ask "
                 "the platform team for an snet-aca subnet with capacity, or clear ACA_LOCATION")
        if not allowed(aca, res, cited):
            stop(f"ACA_LOCATION={aca} is outside the residency {res} declared in SPEC § 12")
    status = probe(aca, rg, mode)
    if status in ("ok", "unknown"):
        say(f"Container Apps environment region {aca}: {'capacity probe passed' if status == 'ok' else 'not probed (az provider show failed)'}")
        return
    reason = (f"{CAPACITY} in {aca}" if status == "capacity"
              else f"{stuck_reason[aca]} in {aca}" if status == "stuck"
              else f"{aca} doesn't offer Microsoft.App/managedEnvironments")
    if landing:
        stop(f"{reason}; landing-zone mode can't move the environment: ask the platform team")
    if target not in ("demo-sandbox", "customer-pilot"):
        stop(f"{reason}. deployment_target is {target or 'not declared'}: the region fallback is not automatic. "
             "Choose a region (residency " + (res or "not declared") + ") and run "
             "`azd env set ACA_LOCATION <region>`, or retry later in the same region")
    override = [norm(r) for r in os.environ.get("THREADLIGHT_ACA_FALLBACK_REGIONS", "").split(",") if r.strip()]
    if override:
        order = override
    elif res is None:
        home = GEO_OF.get(primary)
        order = (GEOGRAPHIES.get(home, []) + [r for g, rs in GEOGRAPHIES.items() if g != home for r in rs])
    elif res in GEOGRAPHIES:
        order = GEOGRAPHIES[res]
    else:
        order = cited
    tried = {aca}
    for region in order:
        if region in tried or not allowed(region, res, cited):
            continue
        tried.add(region)
        if probe(region, rg, mode) == "ok":
            subprocess.run(["azd", "env", "set", "ACA_LOCATION", region], check=True,
                           stdout=subprocess.DEVNULL)
            record(primary, region, reason, target, res)
            say(f"{reason}: Container Apps environment moves to {region} ({target}, residency "
                f"{res or 'not declared'}); recorded in specs/region-decisions.md")
            return
    stop(f"{reason}; no candidate region passed the probe within residency {res or 'not declared'}: "
         "retry later or set ACA_LOCATION")


main()
PY
