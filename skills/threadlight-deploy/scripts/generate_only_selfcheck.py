#!/usr/bin/env python3
"""Offline acceptance self-check for a ``generate_only`` repository.

Proves the generated repo is deploy-ready without a subscription, login or
network beyond public base-image pulls:

* ``azure-yaml-schema``          azure.yaml validates against the vendored azd schema
* ``hosted-agent-definition``    one inline Foundry hosted agent, no agent.yaml / infra/core
                                 (plus, only when opted in, its managed ``kind: voice`` wrapper)
* ``foundry-package-incomplete`` skills/_shared/foundry_package.py exits 3 (never 2)
* ``secret-scan``                no keys, tokens, non-allowlisted GUIDs, emails or personal paths
* ``agent-unit-tests``           generated offline agent tests pass
* ``bicep-build``                ``bicep build infra/main.bicep`` (skipped when bicep is absent)
* ``docker-build``               local ``docker build`` of both images with an EMPTY temporary
                                 DOCKER_CONFIG (no stored credentials, image never pushed)
* ``no-bytecode``                no ``__pycache__`` directory or ``*.pyc`` file in the repo
                                 (checked last, after every subprocess above has run)

Usage::

    python generate_only_selfcheck.py --project <repo> --report <file.json>
        [--skip-docker] [--require-docker] [--skip-bicep] [--require-bicep]

Exit 0 when no check fails, 1 otherwise.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
SCHEMA = HERE.parent / "references" / "generate-only" / "schemas" / "azure.yaml.schema.json"
FOUNDRY_PACKAGE = HERE.parents[1] / "_shared" / "foundry_package.py"

# Well-known built-in Azure role definition ids used by the pilot Bicep/hook.
ALLOWED_GUIDS = {
    "53ca6127-db72-4b80-b1b0-d745d6d5456d",  # Azure AI User
    "7f951dda-4ed3-4680-a7ca-43fe172d538d",  # AcrPull
    "b93aa761-3e63-49ed-ac28-beffa264f7ac",  # Foundry/Cognitive Services role used by the pilot
    "5e0bd9bd-7b93-4f28-af87-19fc36ad61bd",  # Cognitive Services OpenAI User (agent identity)
    "b24988ac-6180-42a0-ab88-20f7382dd24c",  # Contributor (private profile operator host, own resource group)
    "f58310d9-a9f6-439a-9e8d-f62e7b41a168",  # Role Based Access Control Administrator (conditioned)
    "1407120a-92aa-4202-b7e9-c0e197c71c8f",  # Search Index Data Reader (reused AI Search)
    "7ca78c08-252a-4471-8644-bb5ff32d4ba0",  # Search Service Contributor (reused AI Search)
    "8ebe5a00-799e-43f5-93ac-243d3dce84a7",  # Search Index Data Contributor (reused AI Search)
}
# Reuse (generate_only --existing-*): the subscription of a DECLARED reused resource
# is the user's own deployment target, not a leaked id. Only those are allowed.
REUSE_PARAMETERS = ("existingProjectId", "existingSearchId")
REUSE_SUBSCRIPTION = re.compile(r"/subscriptions/([0-9a-fA-F-]{36})/", re.I)
SECRET_PATTERNS = {
    "guid": re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"),
    "storage-key": re.compile(r"AccountKey=[A-Za-z0-9+/=]{8,}"),
    "openai-key": re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}"),
    "github-token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}"),
    "private-key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "connection-secret": re.compile(r"(?i)(SharedAccessKey|InstrumentationKey|client_secret)\s*[=:]\s*['\"]?[A-Za-z0-9+/=_\-]{16,}"),
    "email": re.compile(r"\b[A-Za-z0-9._%+-]+@(?!example\.(?:com|org)\b)[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    "azd-env-dir": re.compile(r"(^|[\s\"'/])\.azure/"),
    # azureuser is the operator VM's admin account (private profile), not a person.
    "personal-path": re.compile(r"/(?:Users|home)/(?!azureuser/)[A-Za-z0-9._-]+/"),
}
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".pytest_cache"}
TEXT_SUFFIXES = {".py", ".md", ".json", ".jsonl", ".yaml", ".yml", ".toml", ".bicep", ".sh", ".txt",
                 ".lock", ".tmpl", ".env", ".cfg", ".ini", ".ps1", ""}


def check(name: str, status: str, detail: str = "") -> dict[str, str]:
    return {"name": name, "status": status, "detail": detail}


def _load_yaml(path: Path) -> Any:
    import yaml  # PyYAML; required for azure.yaml validation

    return yaml.safe_load(path.read_text(encoding="utf-8"))


def check_schema(project: Path) -> dict[str, str]:
    try:
        import jsonschema
    except ImportError:
        return check("azure-yaml-schema", "fail", "pip install jsonschema pyyaml")
    try:
        doc = _load_yaml(project / "azure.yaml")
    except Exception as exc:  # noqa: BLE001
        return check("azure-yaml-schema", "fail", f"azure.yaml unreadable: {exc}")
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    kwargs: dict[str, Any] = {}
    try:  # never fetch the external extension $refs: treat them as permissive
        from referencing import Registry, Resource
        from referencing.jsonschema import DRAFT201909

        def _retrieve(uri: str) -> Resource:
            return Resource.from_contents({}, default_specification=DRAFT201909)

        kwargs["registry"] = Registry(retrieve=_retrieve)
    except ImportError:
        pass
    validator = jsonschema.Draft201909Validator(schema, **kwargs)
    errors = sorted(validator.iter_errors(doc), key=lambda e: list(e.path))
    # A managed `kind: voice` wrapper is codeless: the official Hosted Voice sample
    # declares no `project`, which the vendored azd core schema still requires for
    # every azure.ai.agent service. Accept exactly that gap for voice wrappers.
    # A Copilot harness agent is a codeless prompt agent too (Learn azd example has no `project`).
    wrappers = {name for name, svc in ((doc or {}).get("services") or {}).items()
                if isinstance(svc, dict) and svc.get("host") == "azure.ai.agent"
                and (svc.get("kind") in VOICE_KINDS or _is_harness(svc))}
    errors = [e for e in errors if not (len(e.path) == 2 and list(e.path)[0] == "services"
                                         and list(e.path)[1] in wrappers
                                         and e.message == "'project' is a required property")]
    if errors:
        return check("azure-yaml-schema", "fail", "; ".join(f"{list(e.path)}: {e.message}" for e in errors[:5]))
    return check("azure-yaml-schema", "pass", f"validated against {SCHEMA.name}")


VOICE_KINDS = ("voice", "prompt-voice")
VOICE_WRAPPER_FORBIDDEN = ("model", "modelType", "instructions", "tools", "protocols", "project",
                           "codeConfiguration", "environmentVariables", "env", "docker", "language", "image")


def _voice_wrapper_problems(key: str, svc: dict, hosted: dict[str, dict]) -> list[str]:
    """A Hosted Voice wrapper must reference the generated hosted target, which must speak the Bridge."""
    problems = []
    engine = svc.get("conversationEngine") or {}
    target_key = engine.get("name")
    if engine.get("type") != "hosted_agent" or target_key not in hosted:
        return [f"{key}: conversationEngine must be hosted_agent naming the hosted service"]
    if target_key not in (svc.get("uses") or []):
        problems.append(f"{key}: uses must include {target_key}")
    if svc.get("name") == hosted[target_key].get("name"):
        problems.append(f"{key}: wrapper and target need distinct agent names")
    problems += [f"{key}: {field} belongs to the hosted target" for field in VOICE_WRAPPER_FORBIDDEN if field in svc]
    target = hosted[target_key]
    protocols = {(p.get("protocol"), str(p.get("version"))) for p in target.get("protocols") or []}
    if ("invocations_ws", "1.0.0") not in protocols:
        problems.append(f"{target_key}: voice target must declare invocations_ws 1.0.0")
    if (target.get("metadata") or {}) != {"voiceLiveCompatible": "true", "bridgeProtocolVersion": "1.0"}:
        problems.append(f"{target_key}: voice target metadata must set voiceLiveCompatible and bridgeProtocolVersion")
    env = {e.get("name"): str(e.get("value")) for e in target.get("environmentVariables") or []
           if isinstance(e, dict)}
    if env.get("THREADLIGHT_VOICE_BRIDGE") != "1":
        problems.append(f"{target_key}: voice target must set THREADLIGHT_VOICE_BRIDGE=1")
    return problems


HARNESS_TYPES = ("microsoft_copilot_preview", "github_copilot_preview")
HARNESS_FORBIDDEN = ("docker", "language", "protocols", "container", "environmentVariables", "image")
HARNESS_TELEMETRY_HOSTS = ("*.in.applicationinsights.azure.com", "*.livediagnostics.monitor.azure.com",
                           "settings.sdk.monitor.azure.com", "agent365.svc.cloud.microsoft")


def _is_harness(svc: dict) -> bool:
    return svc.get("kind") == "prompt" and (svc.get("harness") or {}).get("type") in HARNESS_TYPES


def check_harness(project: Path, doc: dict, agents: dict[str, dict]) -> dict[str, str]:
    """Foundry Copilot harness route (#229): codeless prompt agent, skills pinned, egress policy attached."""
    problems = []
    services = doc.get("services") or {}
    if len(agents) != 1:
        problems.append(f"expected exactly one azure.ai.agent service, found {len(agents)}")
    for key, svc in agents.items():
        problems += [f"{key}: {field} is hosted-only" for field in HARNESS_FORBIDDEN if field in svc]
        if svc.get("skills") and svc.get("project") != "src/agent":
            problems.append(f"{key}: project must be src/agent so azd resolves the local skills/ versions")
        toolsets = [t for t in svc.get("tools") or [] if t.get("type") in (
            "microsoft_copilot_toolset_preview", "github_copilot_toolset_preview")]
        if len(toolsets) != 1:
            problems.append(f"{key}: exactly one Copilot toolset block expected, found {len(toolsets)}")
        elif (toolsets[0].get("defaultConfig") or {}).get("enabled") is not False:
            problems.append(f"{key}: Copilot toolset must disable harness tools by default")
        for name in svc.get("skills") or []:
            skill = services.get(name) if isinstance(name, str) else None
            if not skill or skill.get("host") != "azure.ai.skill" or not (project / str(skill.get("archive", "")) / "SKILL.md").is_file():
                problems.append(f"{key}: skill {name!r} must be an azure.ai.skill service with SKILL.md at its archive")
        if not any(p.get("type") == "rai_policy" for p in svc.get("policies") or []):
            problems.append(f"{key}: rai_policy (egress) must be attached")
    egress = project / "infra" / "harness-egress.bicep"
    text = egress.read_text(encoding="utf-8") if egress.is_file() else ""
    problems += [f"infra/harness-egress.bicep must allow {h}" for h in HARNESS_TELEMETRY_HOSTS if f"'{h}'" not in text]
    for rel in ("hooks/preflight.sh", "hooks/postdeploy.sh", "infra/main.bicep", "src/mcp/server.py", "src/mcp/Dockerfile"):
        if not (project / rel).is_file():
            problems.append(f"{rel} missing")
    if problems:
        return check("harness-agent-definition", "fail", "; ".join(problems))
    return check("harness-agent-definition", "pass", f"Copilot harness prompt agent {', '.join(agents)}")


def check_hosted(project: Path) -> dict[str, str]:
    problems = []
    try:
        doc = _load_yaml(project / "azure.yaml") or {}
    except Exception as exc:  # noqa: BLE001
        return check("hosted-agent-definition", "fail", str(exc))
    services = doc.get("services") or {}
    harness_agents = {k: v for k, v in services.items() if isinstance(v, dict)
                      and v.get("host") == "azure.ai.agent" and _is_harness(v)}
    if harness_agents:
        return check_harness(project, doc, harness_agents)
    every = {k: v for k, v in services.items() if isinstance(v, dict) and v.get("host") == "azure.ai.agent"}
    wrappers = {k: v for k, v in every.items() if v.get("kind") in VOICE_KINDS}
    agents = {k: v for k, v in every.items() if k not in wrappers}
    if len(agents) != 1:
        problems.append(f"expected exactly one azure.ai.agent service, found {len(agents)}")
    if len(wrappers) > 1:
        problems.append(f"expected at most one voice wrapper, found {len(wrappers)}")
    for key, svc in wrappers.items():
        problems += _voice_wrapper_problems(key, svc, agents)
    for key, svc in agents.items():
        cfg = svc.get("config") or {}
        if (cfg.get("kind") or svc.get("kind")) != "hosted":
            problems.append(f"{key}: kind must be hosted")
        if svc.get("project") != "src/agent":
            problems.append(f"{key}: project must be src/agent")
    for rel in ("agent.yaml", "src/agent/agent.yaml", "infra/core"):
        if (project / rel).exists():
            problems.append(f"{rel} must not exist (agent is defined inline in azure.yaml)")
    for rel in ("src/agent/container.py", "src/agent/Dockerfile", "src/agent/requirements.lock",
                "src/mcp/server.py", "src/mcp/Dockerfile", "infra/main.bicep"):
        if not (project / rel).is_file():
            problems.append(f"{rel} missing")
    for rel in ("src/agent/requirements.lock", "src/mcp/requirements.lock", "evals/requirements.lock"):
        path = project / rel
        if path.is_file():
            reqs = [l for l in path.read_text().splitlines() if l and not l.startswith((" ", "#", "\t"))]
            if not reqs or not all("==" in r for r in reqs) or "--hash=sha256:" not in path.read_text():
                problems.append(f"{rel}: every requirement must be == pinned and hashed")
    if problems:
        return check("hosted-agent-definition", "fail", "; ".join(problems))
    return check("hosted-agent-definition", "pass", f"inline hosted agent {', '.join(agents)}")


def check_foundry_package(project: Path) -> dict[str, str]:
    result = subprocess.run([sys.executable, str(FOUNDRY_PACKAGE), "--workspace", str(project)],
                            capture_output=True, text=True, timeout=120)
    if result.returncode == 3:
        return check("foundry-package-incomplete", "pass", "INCOMPLETE (exit 3) until deploy evidence exists")
    return check("foundry-package-incomplete", "fail",
                 f"expected exit 3, got {result.returncode}: {(result.stdout + result.stderr)[-400:]}")


def _declared_reuse_subscriptions(project: Path) -> set[str]:
    try:
        params = json.loads((project / "infra" / "main.parameters.json").read_text(encoding="utf-8"))["parameters"]
    except (OSError, ValueError, KeyError, TypeError):
        return set()
    found = set()
    for name in REUSE_PARAMETERS:
        value = (params.get(name) or {}).get("value") if isinstance(params.get(name), dict) else None
        match = REUSE_SUBSCRIPTION.search(value) if isinstance(value, str) else None
        if match:
            found.add(match.group(1).lower())
    return found


def _scan_lines(path: Path, allowed: frozenset[str] = frozenset()) -> list[str]:
    hits = []
    try:
        text = path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return hits
    is_lock = path.suffix == ".lock" or path.name.startswith("requirements")
    is_ignore_file = path.name in {".gitignore", ".dockerignore", ".funcignore"}
    for lineno, line in enumerate(text.splitlines(), 1):
        if is_lock and "--hash=" in line:
            continue
        for name, pattern in SECRET_PATTERNS.items():
            for m in pattern.finditer(line):
                if name == "guid" and (m.group(0).lower() in ALLOWED_GUIDS or m.group(0).lower() in allowed):
                    continue
                # Built-in Azure role definition IDs are public constants.
                if name == "guid" and "roleDefinitions" in line:
                    continue
                if name == "azd-env-dir" and is_ignore_file:
                    continue
                hits.append(f"{path}:{lineno}: {name}")
    return hits


def check_secrets(project: Path) -> dict[str, str]:
    hits: list[str] = []
    allowed = frozenset(_declared_reuse_subscriptions(project))
    for root, dirs, files in os.walk(project):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for d in list(dirs):
            if d == ".azure":
                hits.append(f"{Path(root, d).relative_to(project)}: azd environment directory must not ship")
                dirs.remove(d)
        for name in files:
            path = Path(root, name)
            if name == ".env" or name.endswith(".pem") or name.endswith(".pfx"):
                hits.append(f"{path.relative_to(project)}: credential file must not ship")
                continue
            if path.suffix.lower() in TEXT_SUFFIXES or name in {"Dockerfile", ".dockerignore"}:
                hits.extend(h.replace(str(project) + os.sep, "") for h in _scan_lines(path, allowed))
    if hits:
        return check("secret-scan", "fail", "; ".join(hits[:20]))
    return check("secret-scan", "pass", "no secrets, subscription/tenant ids, emails or personal paths"
                 + (" (allowed: the subscription of the declared reused resources)" if allowed else ""))


def check_agent_tests(project: Path) -> dict[str, str]:
    tests = project / "src" / "agent" / "tests"
    if not tests.is_dir():
        return check("agent-unit-tests", "fail", "src/agent/tests missing")
    try:
        import pytest  # noqa: F401
    except ImportError:
        return check("agent-unit-tests", "skipped", "pytest not installed")
    result = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(tests)],
                            cwd=project, capture_output=True, text=True, timeout=300,
                            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    status = "pass" if result.returncode == 0 else "fail"
    return check("agent-unit-tests", status, result.stdout.strip().splitlines()[-1] if result.stdout.strip() else result.stderr[-300:])


def check_bicep(project: Path, skip: bool, require: bool) -> dict[str, str]:
    if skip:
        return check("bicep-build", "skipped", "--skip-bicep")
    bicep = shutil.which("bicep")
    if not bicep:
        return check("bicep-build", "fail" if require else "skipped", "bicep CLI not on PATH")
    with tempfile.TemporaryDirectory() as tmp:
        result = subprocess.run([bicep, "build", str(project / "infra" / "main.bicep"), "--outfile",
                                 str(Path(tmp) / "main.json")], capture_output=True, text=True, timeout=300)
    if result.returncode != 0:
        return check("bicep-build", "fail", result.stderr[-600:])
    if "BCP037" in result.stdout + result.stderr:
        return check("bicep-build", "fail", "BCP037 (property not allowed by the resource type): "
                     + (result.stdout + result.stderr)[-600:])
    return check("bicep-build", "pass", "infra/main.bicep compiles")


def check_docker(project: Path, skip: bool, require: bool) -> dict[str, str]:
    if skip:
        return check("docker-build", "skipped", "--skip-docker")
    docker = shutil.which("docker")
    if not docker:
        return check("docker-build", "fail" if require else "skipped", "docker CLI not on PATH")
    builds = [("agent", project / "src" / "agent", project / "src" / "agent" / "Dockerfile"),
              ("mcp", project, project / "src" / "mcp" / "Dockerfile")]
    # A Copilot harness project has no agent container (check_harness requires none).
    builds = [b for b in builds if b[0] != "agent" or b[2].is_file()]
    details = []
    with tempfile.TemporaryDirectory() as config_dir:
        # Empty DOCKER_CONFIG: no credential helper, no stored registry auth.
        Path(config_dir, "config.json").write_text("{}", encoding="utf-8")
        env = {**os.environ, "DOCKER_CONFIG": config_dir}
        probe = subprocess.run([docker, "info", "--format", "{{.ServerVersion}}"], env=env,
                               capture_output=True, text=True, timeout=60)
        if probe.returncode != 0:
            return check("docker-build", "fail" if require else "skipped",
                         f"docker daemon unavailable: {probe.stderr.strip()[-200:]}")
        for name, context, dockerfile in builds:
            tag = f"threadlight-generate-only-{name}:selfcheck"
            result = subprocess.run([docker, "build", "-f", str(dockerfile), "-t", tag, str(context)],
                                    env=env, capture_output=True, text=True, timeout=1800)
            if result.returncode != 0:
                return check("docker-build", "fail", f"{name}: {(result.stdout + result.stderr)[-800:]}")
            details.append(f"{name} built (local only)")
    return check("docker-build", "pass", "; ".join(details))


def check_no_bytecode(project: Path) -> dict[str, str]:
    leaked = sorted(str(p.relative_to(project)) for p in project.rglob("*")
                    if p.name == "__pycache__" or p.suffix == ".pyc")
    if leaked:
        return check("no-bytecode", "fail", "compiled Python artefacts in the repo: " + ", ".join(leaked[:10]))
    return check("no-bytecode", "pass", "no __pycache__ or .pyc files")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline acceptance self-check for a generate_only repo.")
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--skip-docker", action="store_true")
    parser.add_argument("--require-docker", action="store_true")
    parser.add_argument("--skip-bicep", action="store_true")
    parser.add_argument("--require-bicep", action="store_true")
    args = parser.parse_args(argv)
    project = args.project.resolve()
    checks = [
        check_schema(project),
        check_hosted(project),
        check_foundry_package(project),
        check_secrets(project),
        check_agent_tests(project),
        check_bicep(project, args.skip_bicep, args.require_bicep),
        check_docker(project, args.skip_docker, args.require_docker),
    ]
    checks.append(check_no_bytecode(project))
    failed = [c["name"] for c in checks if c["status"] == "fail"]
    report = {"schema": "threadlight-generate-only-selfcheck/v1", "project": project.name,
              "status": "fail" if failed else "pass", "failed": failed, "checks": checks}
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": report["status"], "failed": failed}))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
