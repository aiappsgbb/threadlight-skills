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
    ap.add_argument("--operation-id", required=True, help="32-hex trace id of one agent invocation")
    ap.add_argument("--agent-role", required=True, help="the hosted agent's cloud_RoleName in App Insights")
    ap.add_argument("--app", action="append", default=[], help="App Insights name or app id (repeatable)")
    ap.add_argument("--from-kql", type=Path, help="classify a saved `az monitor app-insights query` result")
    ap.add_argument("--gateway-role", default=DEFAULT_GATEWAY_ROLE, help="regex on the gateway's cloud_RoleName")
    ap.add_argument("--model-target", default=DEFAULT_MODEL_TARGET, help="regex on the model backend host")
    ap.add_argument("--out", type=Path, default=Path("evidence/gateway-trace.json"))
    args = ap.parse_args(argv)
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
