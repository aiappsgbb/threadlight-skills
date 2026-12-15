#!/usr/bin/env python3
"""Delete an access-contract deployment record and prove it is gone (A7).

With ``useTargetAzureKeyVault = false`` (Option C) the APIM subscription key is
an output of the subscription-scope deployment and of its nested deployments,
readable in the deployment history by anyone with read access. Run this right
after a successful ``az deployment sub create`` and after you read the key:

    python references/python/purge_deployment_record.py --deployment-name <name> \\
        [--subscription <spoke-sub>] [--hub-subscription <hub-sub> --hub-resource-group <rg> ...]

It deletes the record (``az deployment sub delete``: the history entry, never the
resources), deletes nested records whose name contains the deployment name in
each hub resource group given, then verifies with ``az deployment sub show``
(must report DeploymentNotFound) and ``az deployment group list`` (must be empty).
Output: one JSON report; secret output paths are named, values never printed.
Exit 0 deleted and verified, 1 otherwise.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from typing import Any, Callable

Runner = Callable[[list[str]], tuple[int, str, str]]
SECRET_KEY = re.compile(r"key|secret|password|token", re.I)
NOT_FOUND = re.compile(r"DeploymentNotFound|could not be found|was not found", re.I)


def default_runner(cmd: list[str]) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    except FileNotFoundError:
        return 127, "", f"{cmd[0]}: command not found"
    except subprocess.TimeoutExpired:
        return 124, "", "timed out"
    return proc.returncode, proc.stdout, proc.stderr


def secret_paths(value: Any, path: str = "") -> list[str]:
    """Paths of output fields that look like credentials (names only)."""
    out: list[str] = []
    if isinstance(value, dict):
        if set(value) >= {"type", "value"} and len(value) <= 3 and path.count(".") == 0 and path:
            return secret_paths(value["value"], path)
        for key, item in value.items():
            child = f"{path}.{key}" if path else key
            if SECRET_KEY.search(key) and isinstance(item, str) and item:
                out.append(child)
            else:
                out.extend(secret_paths(item, child))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            out.extend(secret_paths(item, f"{path}[{index}]"))
    return out


def _scope(args: argparse.Namespace) -> list[str]:
    return ["--subscription", args.subscription] if args.subscription else []


def purge(args: argparse.Namespace, run: Runner, sleep: Callable[[float], None]) -> tuple[int, dict[str, Any]]:
    name = args.deployment_name
    report: dict[str, Any] = {"deployment": name, "secret_outputs": [], "nested_deleted": []}
    rc, out, err = run(["az", "deployment", "sub", "show", "--name", name, *_scope(args), "-o", "json"])
    if rc != 0:
        if NOT_FOUND.search(err):
            report.update(status="already-absent", detail=f"{name} has no subscription-scope record")
        else:
            return 1, {**report, "status": "error", "detail": err.strip()[:200]}
    else:
        record = json.loads(out or "{}")
        state = (record.get("properties") or {}).get("provisioningState")
        if state != "Succeeded":
            return 1, {**report, "status": "not-deleted",
                       "detail": f"{name} is {state}: run this after a successful deploy"}
        report["secret_outputs"] = secret_paths((record.get("properties") or {}).get("outputs") or {})
        rc, _, err = run(["az", "deployment", "sub", "delete", "--name", name, *_scope(args)])
        if rc != 0:
            return 1, {**report, "status": "error", "detail": f"delete failed: {err.strip()[:200]}"}
    for group in args.hub_resource_group:
        scope = ["--subscription", args.hub_subscription] if args.hub_subscription else []
        listing = ["az", "deployment", "group", "list", "--resource-group", group, *scope,
                   "--query", f"[?contains(name, '{name}')].name", "-o", "json"]
        rc, out, err = run(listing)
        names = json.loads(out or "[]") if rc == 0 else None
        if names is None:
            return 1, {**report, "status": "error", "detail": f"cannot list {group}: {err.strip()[:200]}"}
        for nested in names:
            rc, _, err = run(["az", "deployment", "group", "delete", "--resource-group", group, "--name", nested,
                              *scope])
            if rc != 0:
                return 1, {**report, "status": "error", "detail": f"delete {nested} failed: {err.strip()[:200]}"}
            report["nested_deleted"].append(nested)
        rc, out, _ = run(listing)
        if rc != 0 or json.loads(out or "[]"):
            return 1, {**report, "status": "still-present", "detail": f"nested records remain in {group}"}
    # The proof: the subscription-scope record no longer exists (ARM can lag a few seconds).
    for attempt in range(args.verify_attempts):
        rc, _, err = run(["az", "deployment", "sub", "show", "--name", name, *_scope(args), "-o", "json"])
        if rc != 0 and NOT_FOUND.search(err):
            if report.get("status") != "already-absent":
                report.update(status="deleted-and-verified",
                              detail=f"az deployment sub show --name {name}: DeploymentNotFound")
            return 0, report
        if attempt + 1 < args.verify_attempts:
            sleep(10)
    return 1, {**report, "status": "still-present", "detail": f"az deployment sub show still returns {name}"}


def main(argv: list[str] | None = None, *, runner: Runner | None = None,
         sleep: Callable[[float], None] = time.sleep) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--deployment-name", required=True, help="the az deployment sub create --name")
    parser.add_argument("--subscription", help="subscription of the deployment (default: az context)")
    parser.add_argument("--hub-subscription", help="hub subscription for nested records")
    parser.add_argument("--hub-resource-group", action="append", default=[],
                        help="hub resource group with nested records (repeatable)")
    parser.add_argument("--verify-attempts", type=int, default=6)
    args = parser.parse_args(argv)
    code, report = purge(args, runner or default_runner, sleep)
    print(json.dumps(report, indent=2))
    return code


if __name__ == "__main__":
    sys.exit(main())
