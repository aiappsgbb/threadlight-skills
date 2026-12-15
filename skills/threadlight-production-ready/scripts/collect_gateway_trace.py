#!/usr/bin/env python3
"""collect_gateway_trace.py — post-deploy proof that model traffic went through the gateway (NET-502).

A mandatory model gateway (SPEC § 11b hub with model traffic, or a private
profile ``model_gateway``) is proven by one correlated trace: the agent's turn,
the gateway's request and the gateway's call to the model, under the SAME
operation id. Run it after deploy with the trace id of one agent invocation
(``azd ai agent invoke`` prints it, or take ``operation_Id`` from App Insights):

    python collect_gateway_trace.py --app <agent-appi> --app <gateway-appi> \
        --operation-id <32-hex trace id> --agent-role <agent cloud_RoleName> \
        --out evidence/gateway-trace.json

It runs one read-only KQL query (``az monitor app-insights query``) over
``requests`` and ``dependencies`` of each App Insights resource
(cross-resource ``app('<name>')``), classifies the rows and writes
``threadlight-gateway-trace/v1``. ``--from-kql FILE`` classifies a saved query
result instead (offline). production-ready reads the file; it recomputes the
verdict from the hops, never from the ``correlated`` flag.

Classification (overridable): agent = rows whose ``cloud_RoleName`` is
``--agent-role``; gateway = requests whose ``cloud_RoleName`` matches
``--gateway-role`` (API Management logs every frontend request); model =
dependencies of the gateway whose target matches ``--model-target`` (API
Management records the ``forward-request`` backend call as a correlated
dependency: https://learn.microsoft.com/azure/api-management/api-management-howto-app-insights).
The three share one operation id only when the agent propagates W3C trace
context and the gateway's Application Insights diagnostic uses the W3C
correlation protocol; an uncorrelated result is the finding, not a tool error.

In a pilot, ``--from-azd --latest`` takes the inputs from the azd environment:
the agent's App Insights (``APPLICATIONINSIGHTS_RESOURCE_ID``), the gateway's
(``THREADLIGHT_GATEWAY_APPINSIGHTS``: the Citadel hub's App Insights resource id
or name, which the SE sets once) and the agent role (``THREADLIGHT_AGENT_ROLE``),
and ``--latest`` uses the operation id of the agent's most recent request (run
one ``azd ai agent invoke`` first). ``--list-roles`` prints the
``cloud_RoleName`` values the apps hold, to choose ``--agent-role`` from.
App Insights cross-resource queries accept a name, app id or resource id in
``app()``: https://learn.microsoft.com/azure/azure-monitor/logs/cross-workspace-query

Exit codes: 0 correlated, 1 not correlated (file still written), 2 usage or
query error. Read-only; never changes Azure.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
import subprocess
import sys
from pathlib import Path

SCHEMA = "threadlight-gateway-trace/v1"
OPERATION_ID = re.compile(r"[0-9a-f]{32}")
DEFAULT_GATEWAY_ROLE = r"apim|api-?management|gateway"
DEFAULT_MODEL_TARGET = r"openai\.azure\.com|cognitiveservices\.azure\.com|services\.ai\.azure\.com"
COLUMNS = ("timestamp", "itemType", "name", "cloud_RoleName", "target", "operation_Id", "id",
           "operation_ParentId", "resultCode", "success")


def kql(apps: list[str], operation_id: str) -> str:
    sources = ", ".join(f"app('{a}').requests, app('{a}').dependencies" for a in apps)
    return (f"union {sources}\n| where operation_Id == \"{operation_id}\"\n"
            f"| project {', '.join(COLUMNS)}\n| order by timestamp asc")


def az_command(apps: list[str], operation_id: str) -> list[str]:
    return ["az", "monitor", "app-insights", "query", "--app", apps[0], "--analytics-query",
            kql(apps, operation_id), "-o", "json"]


def _query(apps: list[str], text: str) -> tuple[dict | None, str]:
    done = subprocess.run(["az", "monitor", "app-insights", "query", "--app", apps[0], "--analytics-query", text,
                           "-o", "json"], capture_output=True, text=True, check=False)
    if done.returncode:
        return None, done.stderr.strip()[:500]
    return json.loads(done.stdout or "{}"), ""


def latest_operation(apps: list[str], agent_role: str) -> tuple[str | None, str]:
    """The operation id of the agent's most recent request (one `azd ai agent invoke` first)."""
    role = agent_role.replace("'", "")
    result, error = _query(apps, f"app('{apps[0]}').requests\n| where cloud_RoleName == '{role}'\n"
                                 "| top 1 by timestamp desc\n| project operation_Id")
    rows = rows_of(result or {})
    return (str(rows[0].get("operation_Id") or "").lower() or None, error) if rows else (None, error)


def azd_inputs() -> dict:
    done = subprocess.run(["azd", "env", "get-values", "--output", "json"], capture_output=True, text=True,
                          check=False)
    try:
        return json.loads(done.stdout or "{}") if done.returncode == 0 else {}
    except ValueError:
        return {}


def rows_of(result: dict) -> list[dict]:
    out = []
    for table in result.get("tables") or []:
        names = [c.get("name") for c in table.get("columns") or []]
        out += [dict(zip(names, row)) for row in table.get("rows") or []]
    return out


def classify(rows: list[dict], operation_id: str, agent_role: str, gateway_role: str = DEFAULT_GATEWAY_ROLE,
             model_target: str = DEFAULT_MODEL_TARGET) -> dict:
    gateway_re, model_re = re.compile(gateway_role, re.I), re.compile(model_target, re.I)
    hops = []
    for row in rows:
        role_name = str(row.get("cloud_RoleName") or "")
        kind = str(row.get("itemType") or "")
        if role_name == agent_role:
            role = "agent"
        elif gateway_re.search(role_name) and kind == "request":
            role = "gateway"
        elif gateway_re.search(role_name) and kind == "dependency" and model_re.search(str(row.get("target") or "")):
            role = "model"
        else:
            continue
        hops.append({"role": role, "operation_id": str(row.get("operation_Id") or ""), "item_type": kind,
                     "name": str(row.get("name") or ""), "cloud_role": role_name,
                     "target": str(row.get("target") or ""), "timestamp": str(row.get("timestamp") or ""),
                     "result_code": str(row.get("resultCode") or "")})
    verdict = verdict_of(hops, operation_id)
    return {"schema": SCHEMA, "operation_id": operation_id, "agent_role": agent_role,
            "gateway_role": gateway_role, "model_target": model_target, "hops": hops, **verdict}


def verdict_of(hops: list[dict], operation_id: str) -> dict:
    """Correlated = an agent, a gateway and a model hop, all under ``operation_id``."""
    missing = [role for role in ("agent", "gateway", "model")
               if not any(h.get("role") == role and h.get("operation_id") == operation_id for h in hops)]
    return {"correlated": not missing, "missing": [f"no {role} hop under operation {operation_id}" for role in missing]}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--operation-id", help="32-hex trace id of one agent invocation")
    ap.add_argument("--latest", action="store_true", help="use the agent's most recent request as the operation")
    ap.add_argument("--agent-role", help="the hosted agent's cloud_RoleName in App Insights")
    ap.add_argument("--from-azd", action="store_true",
                    help="--app and --agent-role from azd env (APPLICATIONINSIGHTS_RESOURCE_ID, "
                         "THREADLIGHT_GATEWAY_APPINSIGHTS, THREADLIGHT_AGENT_ROLE)")
    ap.add_argument("--list-roles", action="store_true", help="print the cloud_RoleName values in the apps")
    ap.add_argument("--app", action="append", default=[], help="App Insights name or app id (repeatable)")
    ap.add_argument("--from-kql", type=Path, help="classify a saved `az monitor app-insights query` result")
    ap.add_argument("--gateway-role", default=DEFAULT_GATEWAY_ROLE, help="regex on the gateway's cloud_RoleName")
    ap.add_argument("--model-target", default=DEFAULT_MODEL_TARGET, help="regex on the model backend host")
    ap.add_argument("--out", type=Path, default=Path("evidence/gateway-trace.json"))
    args = ap.parse_args(argv)
    if args.from_azd:
        env = azd_inputs()
        args.app = args.app or [v for v in (env.get("APPLICATIONINSIGHTS_RESOURCE_ID"),
                                            env.get("THREADLIGHT_GATEWAY_APPINSIGHTS")) if v]
        args.agent_role = args.agent_role or env.get("THREADLIGHT_AGENT_ROLE")
        if len(args.app) < 2:
            ap.error("azd env needs APPLICATIONINSIGHTS_RESOURCE_ID and THREADLIGHT_GATEWAY_APPINSIGHTS "
                     "(azd env set THREADLIGHT_GATEWAY_APPINSIGHTS <hub App Insights resource id>)")
    if args.list_roles:
        if not args.app:
            ap.error("--list-roles needs --app or --from-azd")
        sources = ", ".join(f"app('{a}').requests" for a in args.app)
        result, error = _query(args.app, f"union {sources}\n| summarize n = count() by cloud_RoleName")
        if result is None:
            print(f"collect_gateway_trace: query failed: {error}", file=sys.stderr)
            return 2
        for row in rows_of(result):
            print(f"{row.get('cloud_RoleName')}\t{row.get('n')}")
        return 0
    if not args.agent_role:
        ap.error("--agent-role is required (find it with --list-roles; or azd env set THREADLIGHT_AGENT_ROLE)")
    if args.latest and not args.operation_id:
        if not args.app:
            ap.error("--latest needs --app or --from-azd")
        found, error = latest_operation(args.app, args.agent_role)
        if not found:
            print(f"collect_gateway_trace: no request from {args.agent_role} yet ({error or 'empty result'}); "
                  "run one azd ai agent invoke, wait a few minutes for ingestion, retry", file=sys.stderr)
            return 2
        args.operation_id = found
    if not args.operation_id:
        ap.error("pass --operation-id or --latest")
    operation_id = args.operation_id.strip().lower()
    if not OPERATION_ID.fullmatch(operation_id):
        ap.error("--operation-id must be a 32-hex W3C trace id")
    if args.from_kql:
        result = json.loads(args.from_kql.read_text(encoding="utf-8"))
        source = f"file:{args.from_kql.name}"
    elif args.app:
        done = subprocess.run(az_command(args.app, operation_id), capture_output=True, text=True, check=False)
        if done.returncode:
            print(f"collect_gateway_trace: query failed: {done.stderr.strip()[:500]}", file=sys.stderr)
            return 2
        result = json.loads(done.stdout or "{}")
        source = "az monitor app-insights query: " + ", ".join(args.app)
    else:
        ap.error("pass --app (live query) or --from-kql (saved result)")
    evidence = classify(rows_of(result), operation_id, args.agent_role, args.gateway_role, args.model_target)
    evidence.update(source=source, captured_at=_dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    print(f"collect_gateway_trace: {'correlated' if evidence['correlated'] else 'NOT correlated'} "
          f"({len(evidence['hops'])} hops) -> {args.out}")
    for line in evidence["missing"]:
        print(f"  {line}", file=sys.stderr)
    return 0 if evidence["correlated"] else 1


if __name__ == "__main__":
    sys.exit(main())
