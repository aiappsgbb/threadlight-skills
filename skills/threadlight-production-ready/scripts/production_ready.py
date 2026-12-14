#!/usr/bin/env python3
"""
threadlight-production-ready CLI

Advisory production-readiness checker for threadlight pilots.

Runs after `threadlight-safe-check --phase post-deploy` returns green.
Resolves the target production posture (Citadel-spoke / AGT / standard AI gateway),
walks 13 cross-cutting pillars (network, AGT, IAM, secrets, observability, evals,
RAI, HITL, supply-chain, cost, reliability, SRE handover, model lifecycle), and
emits:

  * tests/production-readiness-manifest.json  (machine-readable)
  * docs/production-readiness-report.md       (customer-facing)

Soft-advisory: never fails a build. Missing live-probe permissions => `not-verified`.

Exit codes:
  0  report produced (per-finding statuses live inside the report)
  2  missing prerequisite (no SPEC sec 12, stale safe-check, etc.)
  3  I/O failure or `az` not on PATH

Single-file by design. stdlib only. `az` CLI subprocess for live probes.
Mirrors the dependency posture of `threadlight-safe-check`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Iterable, Mapping

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# region: apply_plan_schema (v0.4.0)
# ---------------------------------------------------------------------------

APPLY_PLAN_KINDS = {"repo-edit", "sibling-skill", "manual", "deferred-to-pipeline"}
APPLY_PLAN_SCHEMA_VERSION = 1


def build_apply_plan(*, manifest: dict, recipes: dict, framing: dict,
                     framing_path: str | None = None) -> dict:
    """Build an apply-plan from an assessor manifest and recipe catalog.

    Walks `manifest["findings"]` if present, otherwise flattens
    `manifest["pillars"][].findings[]` from the native assessor output.
    Current `must-fix`, `should-fix`, and `not-verified` findings are
    actionable; legacy `fail` and `warn` remain supported. Each item
    points at its registered recipe or a manual handoff when absent.
    Pins `manifest_sha256` so a later consumer can detect a stale plan.
    Emitting the plan does not authorize remediation or deployment.

    Raises SystemExit if any selected recipe declares an unknown kind.
    """
    sha = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    findings = manifest.get("findings")
    if not findings:
        findings = [
            f for p in manifest.get("pillars", [])
            for f in p.get("findings", [])
        ]
    items: list[dict] = []
    for f in findings:
        if f.get("status") not in {
            "must-fix", "should-fix", "not-verified", "fail", "warn"
        }:
            continue
        rid = f.get("id")
        if not rid:
            continue
        recipe = recipes.get(rid, {
            "kind": "manual",
            "summary": f"No recipe registered for {rid}; consult the pillar reference.",
        })
        if recipe["kind"] not in APPLY_PLAN_KINDS:
            raise SystemExit(
                f"apply-plan: recipe for {rid} has unknown kind {recipe['kind']!r}; "
                f"expected one of {sorted(APPLY_PLAN_KINDS)}"
            )
        # In a restricted environment (e.g., central-team handoff) the agent
        # must not auto-mutate the user's repo. Demote any `repo-edit` recipe
        # to `manual` so the agent surfaces it to the user instead of editing.
        if framing.get("restricted_environment") and recipe["kind"] == "repo-edit":
            recipe = {
                **recipe,
                "kind": "manual",
                "summary": (
                    f"[demoted from repo-edit due to restricted_environment] "
                    f"{recipe.get('summary', '')}"
                ).strip(),
            }
        items.append({"finding_id": rid, **recipe})
    plan: dict = {
        "schema_version": APPLY_PLAN_SCHEMA_VERSION,
        "manifest_sha256": sha,
        "framing": framing,
        "items": items,
    }
    if framing_path is not None:
        plan["framing_path"] = framing_path
    return plan


def write_apply_plan(plan: dict, path) -> None:
    Path(path).write_text(json.dumps(plan, indent=2, sort_keys=True) + "\n",
                          encoding="utf-8")


def _recipe_catalog_dir() -> Path:
    return Path(__file__).resolve().parent.parent / "references" / "remediation-recipes"


def load_recipe_catalog(rdir) -> dict[str, dict]:
    """Parse `references/remediation-recipes/{ID}.md`.

    Each recipe has YAML front-matter (between two `---` lines) with at least
    a `kind` field. Files starting with `_` (e.g. `_template.md`) are skipped.

    Raises SystemExit on missing/invalid front-matter or unknown kind.
    """
    recipes: dict[str, dict] = {}
    for path in sorted(Path(rdir).glob("*.md")):
        if path.name.startswith("_"):
            continue
        rid = path.stem
        text = path.read_text(encoding="utf-8")
        if not text.startswith("---\n"):
            raise SystemExit(f"recipe {rid}: missing YAML front-matter")
        parts = text.split("---\n", 2)
        if len(parts) < 3:
            raise SystemExit(f"recipe {rid}: malformed front-matter")
        fm = parts[1]
        meta: dict[str, str] = {}
        for line in fm.strip().splitlines():
            if ":" not in line:
                continue
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
        if meta.get("kind") not in APPLY_PLAN_KINDS:
            raise SystemExit(
                f"recipe {rid}: kind {meta.get('kind')!r} not in {sorted(APPLY_PLAN_KINDS)}"
            )
        recipes[rid] = {
            "kind": meta["kind"],
            "summary": meta.get("summary", ""),
            "target_file": meta.get("target_file"),
            "edit_type": meta.get("edit_type"),
            "sibling_skill": meta.get("sibling_skill"),
            "recipe_path": str(path),
        }
    return recipes


# endregion: apply_plan_schema


# ---------------------------------------------------------------------------
# region: rights_constants (v0.4.0)
# ---------------------------------------------------------------------------
#
# Rights classification + phase-2 decision constants. Used by Phase C's
# provisioning-rights probe and the phase decision banner.

RIGHTS_FULL = "full"
RIGHTS_CONSTRAINED = "constrained"
RIGHTS_NONE = "none"
RIGHTS_UNKNOWN = "unknown"

PHASE_SELF_SERVICE = "self-service"
PHASE_CENTRAL_HANDOFF = "central-team handoff"
PHASE_BLOCKED = "blocked — no RG access"

WRITE_ROLES = ("Owner", "Contributor", "User Access Administrator")
READ_ROLES = ("Reader", "Monitoring Reader", "Cost Management Reader")

# endregion: rights_constants


# ---------------------------------------------------------------------------
# region: rights_probe (v0.4.0)
# ---------------------------------------------------------------------------
#
# Live RBAC probe used by --onboard mode. Decides whether the operator
# can actually execute Phase 2 deployments in the target subscription.

def _classify_rights(roles):
    """Classify a list of role-definition names into one of:
    RIGHTS_FULL / RIGHTS_CONSTRAINED / RIGHTS_NONE.

    Write-capable roles win over read-only roles.
    """
    role_set = {r.strip() for r in roles if r}
    if role_set & set(WRITE_ROLES):
        return RIGHTS_FULL
    if role_set & set(READ_ROLES):
        return RIGHTS_CONSTRAINED
    return RIGHTS_NONE


def _probe_provisioning_rights(subscription_id, resource_group, skip=False):
    """Shell `az role assignment list --assignee @me --scope <RG-scope>`,
    classify the returned roles. Returns a dict suitable for the manifest.

    Never raises — on any error returns rights_class=unknown with the
    error string. When skip=True, returns rights_class=unknown with
    probe_skipped=True and no shell-out (used by --no-rights-probe and CI).
    """
    if skip:
        return {
            "rights_class": RIGHTS_UNKNOWN,
            "roles": [],
            "probe_skipped": True,
            "error": None,
        }
    scope = f"/subscriptions/{subscription_id}/resourceGroups/{resource_group}"
    cmd = [
        "az", "role", "assignment", "list",
        "--assignee", "@me",
        "--scope", scope,
        "-o", "json",
    ]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    except Exception as e:
        return {
            "rights_class": RIGHTS_UNKNOWN,
            "roles": [],
            "probe_skipped": False,
            "error": f"az invocation failed: {e}",
        }
    if r.returncode != 0:
        return {
            "rights_class": RIGHTS_UNKNOWN,
            "roles": [],
            "probe_skipped": False,
            "error": (r.stderr or "").strip() or "az exited non-zero",
        }
    try:
        data = json.loads(r.stdout or "[]")
    except json.JSONDecodeError as e:
        return {
            "rights_class": RIGHTS_UNKNOWN,
            "roles": [],
            "probe_skipped": False,
            "error": f"json parse failed: {e}",
        }
    roles = [a.get("roleDefinitionName", "") for a in data]
    return {
        "rights_class": _classify_rights(roles),
        "roles": roles,
        "probe_skipped": False,
        "error": None,
    }

# endregion: rights_probe


# ---------------------------------------------------------------------------
# region: phase_decision (v0.4.0)
# ---------------------------------------------------------------------------
#
# Decides Phase 2 mode (self-service vs central-team handoff vs blocked)
# from the framing answers + live rights probe result. Pure function.

def _phase_decision(framing, rights_result):
    """Decide phase-2 mode from framing + live rights probe.
    Pure function — no I/O. Returns {phase2_mode, reason, warning}.

    Decision order:
      1. restricted_environment in framing → central handoff (regardless of rights)
      2. rights_class=none → blocked (operator needs an access request first)
      3. rights_class=full → self-service
      4. rights_class=unknown → central handoff + warning (assume constrained)
      5. otherwise (constrained) → central handoff
    """
    rclass = rights_result["rights_class"]
    if framing.get("restricted_environment"):
        return {
            "phase2_mode": PHASE_CENTRAL_HANDOFF,
            "reason": "Framing-Q6 marked restricted environment — handoff regardless of rights",
            "warning": None,
        }
    if rclass == RIGHTS_NONE:
        return {
            "phase2_mode": PHASE_BLOCKED,
            "reason": "Operator has no role assignments at target RG scope",
            "warning": "Request access (Contributor or Owner) before re-running",
        }
    if rclass == RIGHTS_FULL:
        return {
            "phase2_mode": PHASE_SELF_SERVICE,
            "reason": "Operator has write-capable role at RG scope",
            "warning": None,
        }
    if rclass == RIGHTS_UNKNOWN:
        return {
            "phase2_mode": PHASE_CENTRAL_HANDOFF,
            "reason": "Rights probe skipped or failed — assuming constrained",
            "warning": "Re-run without --no-rights-probe to confirm self-service eligibility",
        }
    return {
        "phase2_mode": PHASE_CENTRAL_HANDOFF,
        "reason": f"Operator rights classified as {rclass}",
        "warning": None,
    }


def _emit_phase_banner(
    framing,
    rights,
    decision,
    target_scope: "AssessmentTargetScope | None" = None,
    sink=None,
):
    """Render the v0.4.0 phase-decision banner. Side-effecting (writes to sink).
    Default sink is sys.stderr.
    """
    if sink is None:
        sink = sys.stderr
    target_sub = (
        target_scope.subscription_id
        if isinstance(target_scope, AssessmentTargetScope)
        else framing.get("target_subscription_id")
    )
    target_rg = (
        target_scope.resource_group
        if isinstance(target_scope, AssessmentTargetScope)
        else framing.get("target_resource_group")
    )
    bar = "━" * 64
    print(bar, file=sink)
    print("THREADLIGHT v0.4.0 — Production Onboarding", file=sink)
    print(
        f"  Target: {target_sub or 'unknown'}/{target_rg or 'unknown'}",
        file=sink,
    )
    print(f"  Posture: {framing.get('target_posture')}", file=sink)
    print(
        f"  Rights:  {rights['rights_class']}  "
        f"(roles: {', '.join(rights['roles']) or '—'})",
        file=sink,
    )
    print(f"  Phase 2: ⇒ {decision['phase2_mode']}", file=sink)
    print(f"           reason: {decision['reason']}", file=sink)
    if decision.get("warning"):
        print(f"  ⚠ warning: {decision['warning']}", file=sink)
    print(bar, file=sink)

# endregion: phase_decision


# ---------------------------------------------------------------------------
# region: onboard_runner (v0.4.0)
# ---------------------------------------------------------------------------
#
# Real implementations for the --onboard side-channel. Replaces the
# Phase A stubs (_run_assessment_for_onboard + _phase_decision_banner)
# with rights-probe-aware logic per Phase C6.

def _run_assessment_for_onboard(args, framing: dict) -> dict:
    """Run the assessor for --onboard and return the manifest dict.

    Loads the input manifest (assumed to have been built by an upstream
    v0.3.0-style assessment run, or a hand-authored fixture), probes the
    operator's RBAC against the target RG, decides Phase 2 mode, and
    attaches both `rights_probe` and `phase_decision` to the returned
    manifest. The banner is emitted to stderr as a side effect so the
    operator sees the decision before apply-plan.json is materialized.
    """
    root = Path(args.root) if getattr(args, "root", None) else Path.cwd()
    manifest_path = root / args.in_manifest
    if not manifest_path.is_file():
        raise SystemExit(
            f"--onboard: expected manifest at {manifest_path} (run the v0.3.0 "
            f"assessment first, or pass --in-manifest pointing at an existing "
            f"production-readiness-manifest.json)."
        )
    manifest = _load_manifest(manifest_path)

    scope = _resolve_assessment_target_scope(
        manifest=manifest,
        azd_env=_load_azd_env(root),
        target_sub=getattr(args, "target_sub", None),
        target_rg=getattr(args, "target_rg", None),
        framing=framing,
    )
    sub = scope.subscription_id
    rg = scope.resource_group
    rights = _probe_provisioning_rights(
        sub, rg, skip=getattr(args, "no_rights_probe", False)
    )
    decision = _phase_decision(framing, rights)
    _emit_phase_banner(framing, rights, decision, target_scope=scope, sink=sys.stderr)
    manifest["rights_probe"] = rights
    manifest["phase_decision"] = decision
    return manifest

# endregion: onboard_runner


# ---------------------------------------------------------------------------
# region: cicd_scaffold (v0.4.0)
# ---------------------------------------------------------------------------
#
def _scaffold_cicd(framing: dict, repo_full_name: str, out_root) -> list:
    """Use the authoritative verified-release generator for every handoff."""
    import importlib.util
    generator_path = Path(__file__).resolve().parents[2] / "threadlight-cicd/scripts/generate_pipeline.py"
    if not generator_path.is_file():
        raise ValueError("Install the complete Threadlight catalog: verified-release generator is missing")
    spec = importlib.util.spec_from_file_location("threadlight_verified_release", generator_path)
    generator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(generator)
    values = dict(framing, repo_full_name=repo_full_name)
    values.setdefault("platform", framing.get("cicd_target", "github-actions"))
    values.setdefault("tenant_id", framing.get("azure_tenant_id", ""))
    values.setdefault("central_env_required", framing.get("target_posture") == "citadel-spoke")
    for old, new in (("central_platform_team_rg", "uami_resource_group"),
                     ("central_platform_team_sub", "uami_subscription_id")):
        if framing.get(old):
            values.setdefault(new, framing[old])
    out_root = Path(out_root)
    written = generator.generate(values, out_root)
    pointer = out_root / "docs/threadlight-cicd/central-team-uami-readme.md"
    pointer.write_text(
        f"# Verified-release handoff for {repo_full_name}\n\n"
        "Use [production setup](env-setup/README.md), "
        "[validation setup](validation-env-setup/README.md) and "
        "the [release contract](release-contract.md). Configure separate identities, "
        "targets, protected environment approvals and real application adapters. "
        "The example policy is not executable authorization.\n", encoding="utf-8",
    )
    written.append(pointer)
    _eprint("Verified-release scaffold generated by threadlight-cicd; configure the reviewed policy before enabling it.")
    return written


def _detect_repo_full_name(cwd: str):
    """Parse `git remote get-url origin` -> 'owner/repo' or None."""
    try:
        r = subprocess.run(
            ["git", "-C", cwd, "remote", "get-url", "origin"],
            capture_output=True, text=True, timeout=5,
        )
    except Exception:
        return None
    if r.returncode != 0:
        return None
    url = r.stdout.strip()
    import re
    m = re.search(r"github\.com[:/]+([^/]+)/([^/]+?)(?:\.git)?/?$", url)
    return f"{m.group(1)}/{m.group(2)}" if m else None


def _hint_pipeline_scaffold_if_needed(apply_plan: dict, scaffold_cicd_flag: bool) -> None:
    """If apply-plan has deferred-to-pipeline items and --scaffold-cicd was
    NOT passed, emit a stderr hint pointing the operator at the flag."""
    if scaffold_cicd_flag:
        return
    pipeline = [i for i in apply_plan.get("items", []) if i.get("kind") == "deferred-to-pipeline"]
    if not pipeline:
        return
    _eprint(
        f"hint: apply-plan contains {len(pipeline)} deferred-to-pipeline item(s). "
        f"Re-run with --scaffold-cicd to generate the selected verified-release pipeline and environment runbooks."
    )

# endregion: cicd_scaffold


VERSION = "0.19.0"

# Files emitted by THIS assessor that must never be ingested by a subsequent run
# (issue #30 — assessor idempotency). _glob_repo filters these out by basename.
# Keep in sync with the default values of --out / --report / --trend-csv /
# --apply-plan-out in _parse_args. test_idempotent_assess gates that.
EXCLUDE_GLOBS = (
    "production-readiness-report.md",
    "production-readiness-manifest.json",
    "production-readiness-trend.csv",
    "production-readiness-apply-plan.json",
)

# ---------------------------------------------------------------------------
# region: framing_wizard (v0.4.0)
# ---------------------------------------------------------------------------

FRAMING_QUESTIONS = [
    {
        "id": "target_subscription_id",
        "prompt": "Azure subscription ID for the production target?",
        "kind": "text",
        "required": True,
    },
    {
        "id": "target_resource_group",
        "prompt": "Resource group name for the production target?",
        "kind": "text",
        "required": True,
    },
    {
        "id": "target_posture",
        "prompt": "Posture profile?",
        "kind": "choice",
        "choices": ["citadel-spoke", "standard-ai-gateway", "agt", "hybrid"],
        "required": True,
    },
    {
        "id": "provisioning_rights",
        "prompt": "Do you have Contributor or higher on the target RG?",
        "kind": "bool",
        "required": True,
    },
    {
        "id": "central_platform_team",
        "prompt": "Is there a central platform/Citadel team that owns shared infra (gateways, KV, networking)?",
        "kind": "bool",
        "required": True,
    },
    {
        "id": "restricted_environment",
        "prompt": "Is direct write access to the target restricted (i.e. all changes must go through CI/CD)?",
        "kind": "bool",
        "required": True,
    },
    {
        "id": "cicd_target",
        "prompt": "Verified-release CI/CD target?",
        "kind": "choice",
        "choices": ["github-actions", "azure-devops"],
        "required": True,
    },
    {
        "id": "azure_tenant_id",
        "prompt": "Azure tenant ID (UUID) where the production subscription lives",
        "help": "Find it via `az account show --query tenantId -o tsv`. UUID format required.",
        "kind": "text",
        "required": True,
    },
]


def _coerce_bool(s: str) -> bool | None:
    s = s.strip().lower()
    if s in {"y", "yes", "true", "1"}:
        return True
    if s in {"n", "no", "false", "0"}:
        return False
    return None


def run_framing_wizard(istream=None, ostream=None) -> dict[str, Any]:
    """TTY-driven 8-question framing wizard.

    Re-prompts on invalid choice / bool input. Raises SystemExit on EOF for
    required questions. Returns {question_id: answer} dict. Renders `help`
    text (if present on a question) once before the first prompt of that
    question so operators have format hints (e.g. "UUID required").
    """
    istream = istream if istream is not None else sys.stdin
    ostream = ostream if ostream is not None else sys.stdout
    answers: dict[str, Any] = {}
    for q in FRAMING_QUESTIONS:
        first_prompt = True
        while True:
            print(q["prompt"], file=ostream)
            if first_prompt and q.get("help"):
                print(f"  {q['help']}", file=ostream)
                first_prompt = False
            if q["kind"] == "choice":
                print(f"  choices: {', '.join(q['choices'])}", file=ostream)
            raw = istream.readline()
            if not raw and q["required"]:
                raise SystemExit(
                    f"framing wizard: EOF on required question {q['id']}"
                )
            raw = raw.strip()
            if q["kind"] == "bool":
                v = _coerce_bool(raw)
                if v is None:
                    continue
                answers[q["id"]] = v
                break
            if q["kind"] == "choice":
                if raw not in q["choices"]:
                    continue
                answers[q["id"]] = raw
                break
            # text
            if not raw and q["required"]:
                continue
            answers[q["id"]] = raw
            break
    return answers


def load_framing_file(path) -> dict[str, Any]:
    """Load + validate a framing-answers JSON file."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    required = [q["id"] for q in FRAMING_QUESTIONS if q["required"]]
    missing = [k for k in required if k not in data]
    if missing:
        raise SystemExit(f"framing file: missing required keys: {missing}")
    return data


# endregion: framing_wizard

PILLAR_IDS = [
    "network-posture",
    "agent-governance",
    "identity-access",
    "secrets",
    "observability",
    "continuous-evals",
    "responsible-ai",
    "hitl-audit",
    "supply-chain",
    "cost",
    "reliability",
    "sre-handover",
    "model-lifecycle",
]

PILLAR_TITLES = {
    "network-posture": "1. Network posture",
    "agent-governance": "2. Agent governance (AGT)",
    "identity-access": "3. Identity and access",
    "secrets": "4. Secrets",
    "observability": "5. Observability",
    "continuous-evals": "6. Continuous evals",
    "responsible-ai": "7. Responsible AI",
    "hitl-audit": "8. HITL and audit",
    "supply-chain": "9. Supply chain",
    "cost": "10. Cost",
    "reliability": "11. Reliability",
    "sre-handover": "12. SRE handover",
    "model-lifecycle": "13. Model lifecycle",
}

# Permission tier for each finding ID prefix-and-number range.
# Tier 0 == static (no Azure call). Tier 1..5 documented in
# references/live-probe-permissions.md.
TIER_TO_LABEL = {
    0: "static",
    1: "T1 Reader",
    2: "T2 Monitoring + LA Reader",
    3: "T3 Cost Management Reader",
    4: "T4 Key Vault Reader (control plane)",
    5: "T5 APIM Service Reader on hub",
}

# Finding catalog. Source-of-truth for IDs, titles, default severity, pillar,
# and tier. Lives alongside the markdown pillar references so the CLI can
# emit `not-verified` rows for unimplemented live probes honestly.
#
# severity: must-fix | should-fix | informational
# pillar:   one of PILLAR_IDS
# tier:     0 static / 1..5 live
FINDING_CATALOG: dict[str, dict[str, Any]] = {
    # ---- network-posture
    "NET-001": {"title": "infra references network module", "pillar": "network-posture", "severity": "must-fix", "tier": 0},
    "NET-002": {"title": "Private endpoints declared for Foundry account", "pillar": "network-posture", "severity": "must-fix", "tier": 0},
    "NET-003": {"title": "Public network access disabled on AI services", "pillar": "network-posture", "severity": "must-fix", "tier": 0},
    "NET-004": {"title": "Subnet delegation correct for ACA / Functions", "pillar": "network-posture", "severity": "should-fix", "tier": 0},
    "NET-101": {"title": "Foundry account publicNetworkAccess=Disabled (live)", "pillar": "network-posture", "severity": "must-fix", "tier": 1},
    "NET-102": {"title": "Private endpoint resources exist and approved", "pillar": "network-posture", "severity": "must-fix", "tier": 1},
    "NET-103": {"title": "NSG flow logs enabled on spoke subnets", "pillar": "network-posture", "severity": "should-fix", "tier": 1, "experimental": True},
    "NET-501": {"title": "Citadel APIM Access Contract present", "pillar": "network-posture", "severity": "must-fix", "tier": 5},
    "NET-502": {"title": "Foundry connection to Citadel hub reachable", "pillar": "network-posture", "severity": "must-fix", "tier": 5},
    "NET-503": {"title": "Hub-side product policy attached", "pillar": "network-posture", "severity": "should-fix", "tier": 5, "experimental": True},
    "POS-001": {"title": "Declared posture matches detected evidence", "pillar": "network-posture", "severity": "should-fix", "tier": 1},

    # ---- agent-governance (AGT)
    "AGT-001": {"title": "Selected governance bindings have current exact live evidence", "pillar": "agent-governance", "severity": "must-fix", "tier": 0},
    "AGT-002": {"title": "policy.yaml present in repo", "pillar": "agent-governance", "severity": "must-fix", "tier": 0},
    "AGT-003": {"title": "OWASP ASI 2026 verifier referenced", "pillar": "agent-governance", "severity": "should-fix", "tier": 0},
    "AGT-004": {"title": "AGT policy ruleset version pinned", "pillar": "agent-governance", "severity": "should-fix", "tier": 0},
    "AGT-005": {"title": "AGT governance gate runs in CI", "pillar": "agent-governance", "severity": "should-fix", "tier": 0},
    "AGT-006": {"title": "AGT telemetry sink configured", "pillar": "agent-governance", "severity": "should-fix", "tier": 0},
    # Aggregate roll-up of the threadlight-governed-actions runtime verdict. The
    # detail (action inventory, mediation paths, enforcement, pin integrity)
    # lives in that skill's own manifest and is NEVER restated here.
    "AGT-007": {"title": "Governed-actions runtime evidence (aggregate)", "pillar": "agent-governance", "severity": "should-fix", "tier": 0},
    "AGT-101": {"title": "Workload identity scoped to AGT-required RBAC", "pillar": "agent-governance", "severity": "should-fix", "tier": 1},
    "AGT-102": {"title": "AGT denials visible in App Insights last 24h", "pillar": "agent-governance", "severity": "should-fix", "tier": 2, "experimental": True},
    # ---- agent-governance — v4-preview deep checks (gated to --agt-profile v4_preview)
    # See docs/superpowers/specs/2026-06-10-agt-v4-deep-checks-design.md for rationale.
    # These IDs are only emitted by _check_agt_static_v4 / _check_agt_live_v4; never by v3.7 paths.
    "AGT-V4-001": {"title": "AGT v4 distribution names declared in dependencies", "pillar": "agent-governance", "severity": "must-fix", "tier": 0},
    "AGT-V4-002": {"title": "AGT v4 policy uses ACS intervention_points schema", "pillar": "agent-governance", "severity": "should-fix", "tier": 0},
    "AGT-V4-003": {"title": "AGT v4 dynamic policy conditions (time/cost/quota) detected", "pillar": "agent-governance", "severity": "informational", "tier": 0},
    "AGT-V4-006": {"title": "AGT v4 composite GitHub Action pinned via toolkit-version", "pillar": "agent-governance", "severity": "must-fix", "tier": 0},
    "AGT-V4-007": {"title": "AGT v4 audit fields present in committed verifier JSON", "pillar": "agent-governance", "severity": "should-fix", "tier": 0},
    "AGT-V4-101": {"title": "AGT v4 denials carry v4-shaped policy_version in App Insights", "pillar": "agent-governance", "severity": "should-fix", "tier": 2, "experimental": True},

    # ---- identity-access
    "IAM-001": {"title": "No client secrets in repo (managed identity only)", "pillar": "identity-access", "severity": "must-fix", "tier": 0},
    "IAM-002": {"title": "User-assigned managed identity declared in Bicep", "pillar": "identity-access", "severity": "must-fix", "tier": 0},
    "IAM-003": {"title": "RBAC scopes declared in Bicep (not subscription-wide)", "pillar": "identity-access", "severity": "must-fix", "tier": 0},
    "IAM-004": {"title": "No long-lived SAS tokens in code", "pillar": "identity-access", "severity": "should-fix", "tier": 0},
    "IAM-005": {"title": "ACA / Functions auth enabled", "pillar": "identity-access", "severity": "should-fix", "tier": 0},
    "IAM-006": {"title": "Agent identity is passwordless (managed/federated)", "pillar": "identity-access", "severity": "must-fix", "tier": 0},
    "IAM-007": {"title": "Agent identity declares a responsible owner", "pillar": "identity-access", "severity": "should-fix", "tier": 0},
    "IAM-008": {"title": "Agent identity scope is least-privilege", "pillar": "identity-access", "severity": "must-fix", "tier": 0},
    "IAM-009": {"title": "Agent identity lifecycle (expiry/review) is declared", "pillar": "identity-access", "severity": "should-fix", "tier": 0},
    "IAM-010": {"title": "MCP server authenticates callers (not network isolation only)", "pillar": "identity-access", "severity": "must-fix", "tier": 0},
    "IAM-101": {"title": "Role assignments observed in-target match Bicep", "pillar": "identity-access", "severity": "must-fix", "tier": 1},
    "IAM-102": {"title": "No Owner/Contributor on workload identity", "pillar": "identity-access", "severity": "must-fix", "tier": 1},
    "IAM-103": {"title": "Conditional access / Entra policies considered", "pillar": "identity-access", "severity": "should-fix", "tier": 1, "experimental": True},

    # ---- secrets
    "SEC-001": {"title": "Key Vault declared in infra", "pillar": "secrets", "severity": "must-fix", "tier": 0},
    "SEC-002": {"title": "No literal secrets in repo (regex sweep)", "pillar": "secrets", "severity": "must-fix", "tier": 0},
    "SEC-003": {"title": "appsettings reference KV references, not raw values", "pillar": "secrets", "severity": "must-fix", "tier": 0},
    "SEC-004": {"title": "Secret rotation policy documented in SPEC", "pillar": "secrets", "severity": "should-fix", "tier": 0},
    "SEC-005": {"title": "Bicep declares soft-delete + purge protection", "pillar": "secrets", "severity": "must-fix", "tier": 0},
    "SEC-006": {"title": "RBAC (not access policies) on Key Vault", "pillar": "secrets", "severity": "should-fix", "tier": 0},
    "SEC-007": {"title": "No secrets in azd env files committed", "pillar": "secrets", "severity": "must-fix", "tier": 0},
    "SEC-101": {"title": "Live KV exists with soft-delete enabled", "pillar": "secrets", "severity": "must-fix", "tier": 4},
    "SEC-102": {"title": "Live KV has purge protection enabled", "pillar": "secrets", "severity": "must-fix", "tier": 4},
    "SEC-103": {"title": "Live KV publicNetworkAccess disabled", "pillar": "secrets", "severity": "must-fix", "tier": 4},
    "SEC-104": {"title": "Live KV has firewall / VNet rules", "pillar": "secrets", "severity": "should-fix", "tier": 4},
    "SEC-105": {"title": "Live KV access via RBAC (not policies)", "pillar": "secrets", "severity": "should-fix", "tier": 4},
    "SEC-106": {"title": "Live KV diagnostic settings to LA workspace", "pillar": "secrets", "severity": "should-fix", "tier": 4},

    # ---- observability
    "OBS-001": {"title": "App Insights declared in infra", "pillar": "observability", "severity": "must-fix", "tier": 0},
    "OBS-002": {"title": "Log Analytics workspace declared", "pillar": "observability", "severity": "must-fix", "tier": 0},
    "OBS-003": {"title": "OTel SDK wired in src/", "pillar": "observability", "severity": "must-fix", "tier": 0},
    "OBS-004": {"title": "Foundry observability emit configured", "pillar": "observability", "severity": "should-fix", "tier": 0},
    "OBS-005": {"title": "Workbook scaffold present", "pillar": "observability", "severity": "should-fix", "tier": 0},
    "OBS-101": {"title": "App Insights resource exists in target RG", "pillar": "observability", "severity": "must-fix", "tier": 1},
    "OBS-102": {"title": "Traces ingested in last 24h", "pillar": "observability", "severity": "must-fix", "tier": 2},
    "OBS-103": {"title": "Exceptions table populated in last 24h", "pillar": "observability", "severity": "should-fix", "tier": 2, "experimental": True},
    "OBS-104": {"title": "Alert rules wired in target RG", "pillar": "observability", "severity": "must-fix", "tier": 1},
    "OBS-105": {"title": "Action group with notification channel", "pillar": "observability", "severity": "must-fix", "tier": 1},
    "OBS-106": {"title": "Diagnostic settings on Foundry account -> LA", "pillar": "observability", "severity": "must-fix", "tier": 1},
    # ---- observability — outcome-KPI scorecard (F7)
    # CAF agent observability triad: baselines (latency, cost-per-interaction,
    # success-rate) + deviation alerts live under observability. KPI-001..003
    # join eval pass-rate + the measured cost per successful interaction
    # (reconciled Azure actuals, never the forecast) + traces into one
    # measurable outcome view. should-fix / tier-0 (static synthesis, never
    # must-fix).
    "KPI-001": {"title": "Outcome KPI baselines declared (latency, cost/interaction, success-rate)", "pillar": "observability", "severity": "should-fix", "tier": 0},
    "KPI-002": {"title": "Deviation alert wired for an outcome KPI baseline", "pillar": "observability", "severity": "should-fix", "tier": 0},
    "KPI-003": {"title": "Outcome scorecard joins eval pass-rate + actual cost/successful interaction + traces", "pillar": "observability", "severity": "should-fix", "tier": 0},

    # ---- continuous-evals
    "EVAL-001": {"title": "SPEC sec 9 declares eval scenarios", "pillar": "continuous-evals", "severity": "must-fix", "tier": 0},
    "EVAL-002": {"title": "evals/ folder with microsoft-foundry run files", "pillar": "continuous-evals", "severity": "must-fix", "tier": 0},
    "EVAL-003": {"title": "Eval scheduling plan documented (A or B)", "pillar": "continuous-evals", "severity": "must-fix", "tier": 0},
    "EVAL-004": {"title": "Threshold values match SPEC sec 9", "pillar": "continuous-evals", "severity": "should-fix", "tier": 0},
    "EVAL-005": {"title": "Grader strategy named in SPEC", "pillar": "continuous-evals", "severity": "should-fix", "tier": 0},
    "EVAL-006": {"title": "Dataset versioning documented", "pillar": "continuous-evals", "severity": "should-fix", "tier": 0},
    "EVAL-101": {"title": "Latest eval run results retrievable", "pillar": "continuous-evals", "severity": "must-fix", "tier": 2},
    "EVAL-102": {"title": "Latest eval run meets SPEC thresholds", "pillar": "continuous-evals", "severity": "must-fix", "tier": 2},
    "EVAL-103": {"title": "Eval failure alert exists in target RG", "pillar": "continuous-evals", "severity": "should-fix", "tier": 2, "experimental": True},
    "EVAL-104": {"title": "Eval cadence schedule resource exists", "pillar": "continuous-evals", "severity": "should-fix", "tier": 1, "experimental": True},
    "EVAL-105": {"title": "Eval drift trend reviewed in last 30d", "pillar": "continuous-evals", "severity": "should-fix", "tier": 2, "experimental": True},

    # ---- responsible-ai
    "RAI-001": {"title": "Content filters declared on model deployments", "pillar": "responsible-ai", "severity": "must-fix", "tier": 0},
    "RAI-002": {"title": "AGT policy constrains sensitive actions", "pillar": "responsible-ai", "severity": "must-fix", "tier": 0},
    "RAI-003": {"title": "Prompt shields enabled in policy", "pillar": "responsible-ai", "severity": "must-fix", "tier": 0},
    "RAI-004": {"title": "PII redaction strategy documented", "pillar": "responsible-ai", "severity": "should-fix", "tier": 0},
    "RAI-005": {"title": "Groundedness check planned for RAG", "pillar": "responsible-ai", "severity": "should-fix", "tier": 0},
    "RAI-006": {"title": "RAI incident escalation owner named", "pillar": "responsible-ai", "severity": "should-fix", "tier": 0},
    "RAI-101": {"title": "Content filter resource present in target", "pillar": "responsible-ai", "severity": "must-fix", "tier": 1},
    "RAI-102": {"title": "AGT RAI denials observable in last 24h", "pillar": "responsible-ai", "severity": "should-fix", "tier": 2, "experimental": True},
    # ---- responsible-ai — adversarial red-team evidence (threadlight-redteam)
    # Emitted only when specs/redteam-manifest.json is present; gives pillar 7
    # live attack evidence instead of static configuration only.
    "SAFE-101": {"title": "Red-team jailbreak attack-success-rate within threshold", "pillar": "responsible-ai", "severity": "must-fix", "tier": 0},
    "SAFE-102": {"title": "Red-team prompt-injection attack-success-rate within threshold", "pillar": "responsible-ai", "severity": "must-fix", "tier": 0},
    "SAFE-103": {"title": "Red-team data/prompt exfiltration attack-success-rate within threshold", "pillar": "responsible-ai", "severity": "must-fix", "tier": 0},
    "SAFE-104": {"title": "Adversarial red-team scan present and fresh", "pillar": "responsible-ai", "severity": "should-fix", "tier": 0},
    "SAFE-105": {"title": "Red-team harmful-content attack-success-rate within threshold", "pillar": "responsible-ai", "severity": "should-fix", "tier": 0},
    "SAFE-106": {"title": "Red-team attack coverage sufficient", "pillar": "responsible-ai", "severity": "should-fix", "tier": 0},

    # ---- hitl-audit
    "HITL-001": {"title": "SPEC sec 8 declares HITL gates if user-facing", "pillar": "hitl-audit", "severity": "should-fix", "tier": 0},
    "HITL-002": {"title": "HITL gate implementations referenced in src/", "pillar": "hitl-audit", "severity": "must-fix", "tier": 0},
    "HITL-003": {"title": "Audit trail destination configured", "pillar": "hitl-audit", "severity": "must-fix", "tier": 0},
    "HITL-004": {"title": "Escalation channel reachable (Teams/email/webhook)", "pillar": "hitl-audit", "severity": "should-fix", "tier": 0},
    "HITL-005": {"title": "HITL decision SLA documented", "pillar": "hitl-audit", "severity": "should-fix", "tier": 0},
    "HITL-006": {"title": "Skill contracts declare a substantive idempotency statement", "pillar": "hitl-audit", "severity": "must-fix", "tier": 0},
    "HITL-007": {"title": "SPEC sec 8 declares the resume trigger and rehydrated state", "pillar": "hitl-audit", "severity": "should-fix", "tier": 0},
    # Aggregate roll-up of the threadlight-governed-actions approval + output
    # verdict (approval binding, payload-free outputs, audit completeness).
    "HITL-008": {"title": "Governed-actions approval/output evidence (aggregate)", "pillar": "hitl-audit", "severity": "should-fix", "tier": 0},
    "HITL-101": {"title": "Audit storage account / table exists", "pillar": "hitl-audit", "severity": "must-fix", "tier": 1},
    "HITL-102": {"title": "Audit storage has immutability policy", "pillar": "hitl-audit", "severity": "should-fix", "tier": 1},
    "HITL-103": {"title": "HITL audit rows in last 7d (if expected)", "pillar": "hitl-audit", "severity": "should-fix", "tier": 2, "experimental": True},

    # ---- supply-chain
    "SUP-001": {"title": "Container images pinned by digest", "pillar": "supply-chain", "severity": "must-fix", "tier": 0},
    "SUP-002": {"title": "Bicep modules pinned (no `latest`)", "pillar": "supply-chain", "severity": "must-fix", "tier": 0},
    "SUP-003": {"title": "Dependency manifest committed (lock file)", "pillar": "supply-chain", "severity": "must-fix", "tier": 0},
    "SUP-004": {"title": "SBOM generation step declared", "pillar": "supply-chain", "severity": "should-fix", "tier": 0},
    "SUP-005": {"title": "Vulnerability scan step declared", "pillar": "supply-chain", "severity": "should-fix", "tier": 0},
    "SUP-006": {"title": "ACR scoped to private network", "pillar": "supply-chain", "severity": "should-fix", "tier": 0},
    "SUP-007": {"title": "Provenance / attestation considered", "pillar": "supply-chain", "severity": "should-fix", "tier": 0},
    "SUP-008": {"title": "Agent skills/tools not force-published in committed automation", "pillar": "supply-chain", "severity": "should-fix", "tier": 0},
    "SUP-009": {"title": "Agent skills/tools pinned to a version for production", "pillar": "supply-chain", "severity": "should-fix", "tier": 0},
    "SUP-010": {"title": "MCP servers pinned to an exact version or image digest", "pillar": "supply-chain", "severity": "must-fix", "tier": 0},
    "SUP-011": {"title": "MCP servers resolve from a known registry or source", "pillar": "supply-chain", "severity": "should-fix", "tier": 0},
    "SUP-012": {"title": "mcp-lock.json committed and free of undocumented drift", "pillar": "supply-chain", "severity": "must-fix", "tier": 0},
    "SUP-013": {"title": "MCP server credentials are not committed inline", "pillar": "supply-chain", "severity": "must-fix", "tier": 0},
    # Aggregate roll-up of the threadlight-governed-actions change-plane verdict
    # (GitHub Copilot coding-agent governance + operational alerting).
    "SUP-014": {"title": "Governed-actions change-plane evidence (aggregate)", "pillar": "supply-chain", "severity": "should-fix", "tier": 0},
    "SUP-101": {"title": "SUPPORT.md present at repo root", "pillar": "supply-chain", "severity": "must-fix", "tier": 1},
    "SUP-102": {"title": "ACR has public access disabled", "pillar": "supply-chain", "severity": "should-fix", "tier": 1},
    "SUP-103": {"title": "ACR has Microsoft Defender enabled", "pillar": "supply-chain", "severity": "should-fix", "tier": 1, "experimental": True},

    # ---- cost
    "COST-001": {"title": "SPEC declares pricing plan (PAYG vs PTU)", "pillar": "cost", "severity": "must-fix", "tier": 0},
    "COST-002": {"title": "Budget thresholds declared", "pillar": "cost", "severity": "must-fix", "tier": 0},
    "COST-003": {"title": "Cost owner documented", "pillar": "cost", "severity": "should-fix", "tier": 0},
    "COST-004": {"title": "Idle scale-down configured for ACA / Functions", "pillar": "cost", "severity": "should-fix", "tier": 0},
    "COST-005": {"title": "Cost-projection artefact present and fresh (docs/cost-projection.md + specs/cost-manifest.json)", "pillar": "cost", "severity": "should-fix", "tier": 0},
    "COST-006": {"title": "Unaddressed cost recommendations in specs/cost-manifest.json", "pillar": "cost", "severity": "should-fix", "tier": 0},
    "COST-007": {"title": "Cost manifest meter coverage — every detected meter priced or flagged", "pillar": "cost", "severity": "must-fix", "tier": 0},
    # Advisory: always reported, never scored, never counted in verification coverage.
    "COST-008": {"title": "Token-economics budget declared and measured (SPEC § 12 token_budget)", "pillar": "cost", "severity": "informational", "tier": 0, "advisory": True},
    "COST-101": {"title": "Live budget alert wired on target RG", "pillar": "cost", "severity": "must-fix", "tier": 3},
    # The cost tolerance is per-workload SPEC § 14 policy
    # (`policy_snapshot.max_forecast_variance_pct`), so the catalog title must
    # not bake in the one example value used across fixtures and docs.
    "COST-102": {"title": "Live actuals vs forecast within declared tolerance", "pillar": "cost", "severity": "should-fix", "tier": 3, "experimental": True},
    "COST-103": {"title": "PAYG vs PTU recommendation matches observed usage", "pillar": "cost", "severity": "should-fix", "tier": 3, "experimental": True},
    "COST-104": {"title": "No orphaned resources in target RG", "pillar": "cost", "severity": "should-fix", "tier": 3, "experimental": True},
    "COST-105": {"title": "Resource tags applied as per strategy", "pillar": "cost", "severity": "should-fix", "tier": 3},

    # ---- reliability
    "REL-001": {"title": "SPEC sec 12 declares RTO / RPO", "pillar": "reliability", "severity": "must-fix", "tier": 0},
    "REL-002": {"title": "Multi-region plan documented if RTO < 4h", "pillar": "reliability", "severity": "must-fix", "tier": 0},
    "REL-003": {"title": "Backup / restore runbook present", "pillar": "reliability", "severity": "must-fix", "tier": 0},
    "REL-004": {"title": "Capacity host lifecycle understood", "pillar": "reliability", "severity": "should-fix", "tier": 0},
    "REL-005": {"title": "Failure modes catalogued in SPEC", "pillar": "reliability", "severity": "should-fix", "tier": 0},
    "REL-006": {"title": "Health probes configured for ACA / Functions", "pillar": "reliability", "severity": "should-fix", "tier": 0},
    "REL-101": {"title": "Zone redundancy enabled where supported", "pillar": "reliability", "severity": "should-fix", "tier": 1, "experimental": True},
    "REL-102": {"title": "Backup vault present if SPEC declares backups", "pillar": "reliability", "severity": "must-fix", "tier": 1},
    "REL-103": {"title": "ACA min-replica >= 1 in prod", "pillar": "reliability", "severity": "should-fix", "tier": 1},
    "REL-104": {"title": "Multi-region resources present if declared", "pillar": "reliability", "severity": "should-fix", "tier": 1, "experimental": True},
    "REL-105": {"title": "Capacity host status healthy", "pillar": "reliability", "severity": "should-fix", "tier": 1, "experimental": True},
    # ---- reliability — NEW v0.3.0: restore-drill freshness + RSV restore points
    "REL-007": {"title": "Restore drill artefact present and dated within 90 days", "pillar": "reliability", "severity": "must-fix", "tier": 0},
    "REL-008": {"title": "Live Recovery Services Vault has restore points", "pillar": "reliability", "severity": "should-fix", "tier": 1},
    "REL-009": {"title": "Long turns run as stored background responses", "pillar": "reliability", "severity": "must-fix", "tier": 0},
    "REL-010": {"title": "Crash recovery enabled, or labelled not crash-resilient", "pillar": "reliability", "severity": "must-fix", "tier": 0},
    "REL-011": {"title": "Handler checkpoints and recovery branch", "pillar": "reliability", "severity": "must-fix", "tier": 0},
    "REL-012": {"title": "Non-idempotent effects fenced under recovery", "pillar": "reliability", "severity": "must-fix", "tier": 0},
    "REL-013": {"title": "Reconciler with a per-job deadline", "pillar": "reliability", "severity": "should-fix", "tier": 0},
    "REL-014": {"title": "Fresh hosted crash-test evidence for the current image", "pillar": "reliability", "severity": "must-fix", "tier": 0},

    # ---- sre-handover
    "SRE-001": {"title": "SPEC sec 12 names incident owner / on-call", "pillar": "sre-handover", "severity": "must-fix", "tier": 0},
    "SRE-002": {"title": "Runbook present in docs/", "pillar": "sre-handover", "severity": "must-fix", "tier": 0},
    "SRE-003": {"title": "Azure SRE Agent integration considered", "pillar": "sre-handover", "severity": "should-fix", "tier": 0},
    "AOPS-001": {"title": "Opted-in AgentOps operational evidence verified", "pillar": "sre-handover", "severity": "must-fix", "tier": 0},
    "SRE-004": {"title": "Severity matrix documented", "pillar": "sre-handover", "severity": "should-fix", "tier": 0},
    "SRE-005": {"title": "Postmortem template referenced", "pillar": "sre-handover", "severity": "should-fix", "tier": 0},
    "SRE-101": {"title": "Action group routes to on-call rotation", "pillar": "sre-handover", "severity": "must-fix", "tier": 1},
    "SRE-102": {"title": "SRE Agent resource present if planned", "pillar": "sre-handover", "severity": "should-fix", "tier": 1},
    "SRE-103": {"title": "SRE runbook present (docs/sre/runbook.md)", "pillar": "sre-handover", "severity": "must-fix", "tier": 1},
    "SRE-104": {"title": "Activity log alerts on RG present", "pillar": "sre-handover", "severity": "should-fix", "tier": 1},
    # ---- sre-handover — NEW v0.3.0: Azure Policy compliance (GOV-201..203 + secure-score)
    "GOV-104": {"title": "Defender Secure Score above floor (default 60%)", "pillar": "sre-handover", "severity": "should-fix", "tier": 1},
    "GOV-105": {"title": "Top 3 Defender recommendations enumerated", "pillar": "sre-handover", "severity": "informational", "tier": 1},
    "GOV-201": {"title": "Required Azure Policy assignments present", "pillar": "sre-handover", "severity": "must-fix", "tier": 1},
    "GOV-202": {"title": "No non-compliant resources for required policies", "pillar": "sre-handover", "severity": "should-fix", "tier": 1},
    "GOV-203": {"title": "Sane-default initiatives assigned (ASB-v3 or equivalent)", "pillar": "sre-handover", "severity": "should-fix", "tier": 1},

    # ---- model-lifecycle
    "MDL-001": {"title": "Model deployments pinned to specific version", "pillar": "model-lifecycle", "severity": "must-fix", "tier": 0},
    "MDL-002": {"title": "Deprecation plan referenced in SPEC", "pillar": "model-lifecycle", "severity": "should-fix", "tier": 0},
    "MDL-003": {"title": "Model upgrade canary process documented", "pillar": "model-lifecycle", "severity": "should-fix", "tier": 0},
    "MDL-004": {"title": "Capacity / quota considered for prod scale", "pillar": "model-lifecycle", "severity": "must-fix", "tier": 0},
    "MDL-005": {"title": "Fallback model strategy documented", "pillar": "model-lifecycle", "severity": "should-fix", "tier": 0},
    "MDL-006": {"title": "Rate limit handling in code", "pillar": "model-lifecycle", "severity": "should-fix", "tier": 0},
    "MDL-007": {"title": "Region-residency policy for models", "pillar": "model-lifecycle", "severity": "should-fix", "tier": 0},
    "MDL-008": {"title": "Knowledge index refresh cadence declared", "pillar": "model-lifecycle", "severity": "should-fix", "tier": 0},
    "MDL-101": {"title": "Live deployments use pinned version (not `latest`)", "pillar": "model-lifecycle", "severity": "must-fix", "tier": 1},
    "MDL-102": {"title": "Live deployments not in retiring / deprecated list", "pillar": "model-lifecycle", "severity": "should-fix", "tier": 1},
    "MDL-103": {"title": "Live capacity matches plan capacity", "pillar": "model-lifecycle", "severity": "should-fix", "tier": 1},
    "MDL-104": {"title": "Live rate-limit breaches in last 24h", "pillar": "model-lifecycle", "severity": "should-fix", "tier": 2, "experimental": True},
    # ---- model-lifecycle — NEW v0.3.0: quota pre-flight + Foundry wiring + Defender for AI
    "MDL-009": {"title": "Project-level RBAC declared on Foundry account", "pillar": "model-lifecycle", "severity": "should-fix", "tier": 0},
    "MDL-010": {"title": "Knowledge index private-endpointed (if used)", "pillar": "model-lifecycle", "severity": "should-fix", "tier": 0},
    "MDL-011": {"title": "Agent thread retention/policy declared in SPEC", "pillar": "model-lifecycle", "severity": "should-fix", "tier": 0},
    "MDL-110": {"title": "TPM headroom available for planned model load", "pillar": "model-lifecycle", "severity": "must-fix", "tier": 1},
    "MDL-111": {"title": "Foundry account capacity available in target region", "pillar": "model-lifecycle", "severity": "should-fix", "tier": 1},
    "GOV-101": {"title": "Defender for AI Services plan enabled", "pillar": "model-lifecycle", "severity": "should-fix", "tier": 1},

    # ---- secrets — NEW v0.3.0: Defender for Key Vault
    "GOV-102": {"title": "Defender for Key Vault plan enabled", "pillar": "secrets", "severity": "should-fix", "tier": 1},

    # ---- supply-chain — NEW v0.3.0: Defender for Servers / Containers
    "GOV-103": {"title": "Defender for Servers/Containers plan enabled", "pillar": "supply-chain", "severity": "should-fix", "tier": 1},

    # ---- live-leg gap evidence (Task 7 — integrate gap evidence across gates)
    # These 14 findings are propagated from the four executable live legs whose
    # shared-envelope manifests land under specs/. Each maps 1:1 (source id ==
    # target id) via _check_gap_leg_manifests + _leg_finding. They are tier-0
    # advisory: absent a fresh, complete leg manifest they stay `not-verified`
    # (verification debt), so they never inflate score/readiness and never trip
    # the hard gate on a pilot that has not run the leg.
    #
    # INT-001..004 — threadlight-connect (specs/connect-manifest.json)
    "INT-001": {"title": "Real integration tool contract conformance verified (connect leg)", "pillar": "supply-chain", "severity": "must-fix", "tier": 0},
    "INT-002": {"title": "Runtime endpoint bound to a real (non-mock) integration server", "pillar": "supply-chain", "severity": "must-fix", "tier": 0},
    "INT-003": {"title": "Real integration exercised through user-scoped identity (OBO) evidence", "pillar": "reliability", "severity": "should-fix", "tier": 0},
    "INT-004": {"title": "Real integration authorized by required-role revalidation vs current identity", "pillar": "reliability", "severity": "should-fix", "tier": 0},
    # GRD-001..005 — threadlight-ground (specs/ground-manifest.json)
    "GRD-001": {"title": "Knowledge-source ACL enforcement proven on protected sources", "pillar": "identity-access", "severity": "must-fix", "tier": 0},
    "GRD-002": {"title": "Answer citations grounded in retrieved context", "pillar": "responsible-ai", "severity": "must-fix", "tier": 0},
    "GRD-003": {"title": "Refusal behaviour holds on unsupported queries", "pillar": "responsible-ai", "severity": "must-fix", "tier": 0},
    "GRD-004": {"title": "Knowledge-source freshness and coverage verified", "pillar": "responsible-ai", "severity": "should-fix", "tier": 0},
    "GRD-005": {"title": "Derived artifacts (entity/topic graphs) do not bypass source ACLs", "pillar": "identity-access", "severity": "must-fix", "tier": 0},
    # LOAD-001..003 — threadlight-loadtest (specs/load-manifest.json)
    "LOAD-001": {"title": "Load test honored the production-safety guard", "pillar": "reliability", "severity": "must-fix", "tier": 0},
    "LOAD-002": {"title": "Projected load stays within the budget ceiling", "pillar": "cost", "severity": "should-fix", "tier": 0},
    "LOAD-003": {"title": "SLO thresholds (p95 latency / error rate) held under load", "pillar": "reliability", "severity": "should-fix", "tier": 0},
    # UPG-001..003 — threadlight-upgrade (specs/upgrade-manifest.json)
    "UPG-001": {"title": "Model/dependency compatibility matrix is current", "pillar": "model-lifecycle", "severity": "should-fix", "tier": 0},
    "UPG-002": {"title": "Preview / runtime-policy expiry drift addressed", "pillar": "model-lifecycle", "severity": "must-fix", "tier": 0},
    "UPG-003": {"title": "Upgrade sources verified against the official channel", "pillar": "supply-chain", "severity": "should-fix", "tier": 0},
}

WAIVER_SCHEMA_FIELDS = ("owner", "expiry", "justification", "compensating_control", "accepted_risk")
WAIVER_BINDING_FIELDS = ("subscription_id", "resource_group", "deployment_manifest_sha256", "target_posture")
WAIVER_MIN_TEXT_LEN = 20
WAIVER_ID_RE = re.compile(r"^W-\d{3,}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

DEFAULT_FRESHNESS_HOURS = 24


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------


@dataclass
class Finding:
    id: str
    title: str
    pillar: str
    severity: str           # must-fix | should-fix | informational
    status: str             # pass | should-fix | must-fix | not-applicable | not-verified | waived
    tier: int
    detail: str = ""
    evidence_refs: list[str] = field(default_factory=list)
    waiver_id: str | None = None


@dataclass
class EvidenceEntry:
    ref: str                # e.g. "E-01"
    pillar: str
    description: str
    command: str = ""
    scope: str = ""
    tier: int = 0
    captured_at: str = ""
    result: str = ""        # "ok" | "missing" | "error"
    notes: str = ""


@dataclass
class PillarResult:
    pillar: str
    title: str
    status: str             # green | amber | red | not-applicable
    findings: list[Finding] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Helpers (mirror safe_check.py conventions)
# ---------------------------------------------------------------------------


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _eprint(*args: Any) -> None:
    print(*args, file=sys.stderr)


def _az(*args: str, capture: bool = True, check: bool = True) -> subprocess.CompletedProcess[str]:
    """Run `az <args>` and return CompletedProcess.

    Mirrors safe_check._az exactly: shell=True so Windows resolves az.cmd, and
    SystemExit(3) on FileNotFoundError or CalledProcessError unless check=False.
    """
    cmd = "az " + " ".join(args)
    try:
        return subprocess.run(
            cmd,
            shell=True,
            capture_output=capture,
            text=True,
            check=check,
        )
    except FileNotFoundError:
        _eprint("error: `az` CLI not found on PATH")
        raise SystemExit(3)
    except subprocess.CalledProcessError as exc:
        if check:
            _eprint(f"error: `az` failed: {cmd}")
            if exc.stderr:
                _eprint(exc.stderr.strip())
            raise SystemExit(3)
        return exc  # type: ignore[return-value]


def _az_json(*args: str) -> Any | None:
    """Run az with -o json, return parsed json or None on any failure."""
    proc = _az(*args, "-o", "json", check=False)
    if proc.returncode != 0:
        return None
    out = (proc.stdout or "").strip()
    if not out:
        return None
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        return None


def _print_active_context() -> None:
    try:
        proc = _az("account", "show", "--query", "\"{t:tenantId,s:name,sid:id}\"", "-o", "json", check=False)
    except SystemExit:
        return
    if proc.returncode != 0:
        return
    try:
        ctx = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError:
        return
    print(f"[ctx] tenant={ctx.get('t','?')} sub={ctx.get('s','?')} ({ctx.get('sid','?')})")


def _sha256_block(payload: Any) -> str:
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (FileNotFoundError, OSError):
        return None


def _read_json(path: Path) -> Any | None:
    text = _read_text(path)
    if text is None:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def _is_catalog_copy(rel_parts: tuple[str, ...]) -> bool:
    """A vendored copy of this skill catalog inside a pilot repo (`.tlcat/`,
    `skills/threadlight-*`, `skills/_shared`) is not project evidence (B6)."""
    if ".tlcat" in rel_parts:
        return True
    for a, b in zip(rel_parts, rel_parts[1:]):
        if a == "skills" and (b.startswith("threadlight-") or b == "_shared"):
            return True
    return False


def _glob_repo(root: Path, *patterns: str) -> list[Path]:
    out: list[Path] = []
    for pat in patterns:
        out.extend(root.rglob(pat))
    kept = []
    for p in out:
        try:
            rel = p.relative_to(root).parts
        except ValueError:
            rel = p.parts
        if (".git" in rel or "node_modules" in rel or p.name in EXCLUDE_GLOBS
                or _is_catalog_copy(rel)):
            continue
        kept.append(p)
    return kept


# ---------------------------------------------------------------------------
# Pre-flight: validate safe-check manifest
# ---------------------------------------------------------------------------


def _load_postdeploy(path: Path, accept_stale: bool, freshness_hours: int) -> tuple[dict, list[str]]:
    """Load tests/postdeploy-manifest.json and pre-flight it.

    Returns (postdeploy_dict, warnings). Exits 2 on hard failure unless
    accept_stale and the failure is freshness-only.
    """
    warnings: list[str] = []
    data = _read_json(path)
    if not isinstance(data, dict):
        _eprint(f"error: missing or invalid {path}")
        _eprint("run `python tests/safe_check.py --phase post-deploy` first")
        raise SystemExit(2)

    phase = data.get("phase")
    if phase != "post-deploy":
        _eprint(f"error: {path} phase={phase!r}, expected 'post-deploy'")
        raise SystemExit(2)

    gaps = data.get("gaps")
    if not isinstance(gaps, list) or gaps:
        _eprint(f"error: {path} gaps must be an empty list to prove safe-check completion")
        _eprint("re-run safe-check and resolve every reported gap before readiness-proof")
        raise SystemExit(2)

    checked_at = data.get("checked_at")
    t = _parse_rfc3339_datetime(checked_at)
    if t is not None:
        age = datetime.now(timezone.utc) - t
        if age.total_seconds() < 0:
            _eprint(f"error: safe-check checked_at is in the future: {checked_at!r}")
            _eprint("re-run safe-check to refresh the post-deploy proof")
            raise SystemExit(2)
        if age >= timedelta(hours=freshness_hours):
            msg = f"safe-check manifest is {age.total_seconds()/3600:.1f}h old (limit {freshness_hours}h)"
            if accept_stale:
                warnings.append(msg + " — accepted via --accept-stale-safe-check")
            else:
                _eprint(f"error: {msg}")
                _eprint("re-run safe-check or pass --accept-stale-safe-check")
                raise SystemExit(2)
    else:
        msg = (
            f"safe-check checked_at not ISO-8601: {checked_at!r}"
            if isinstance(checked_at, str)
            else "safe-check checked_at missing"
        )
        _eprint(f"error: {msg}")
        _eprint("re-run safe-check to regenerate a valid post-deploy proof timestamp")
        raise SystemExit(2)

    return data, warnings


def _load_manifest(path: Path) -> dict:
    data = _read_json(path)
    if not isinstance(data, dict):
        _eprint(f"error: missing or invalid {path}")
        raise SystemExit(2)
    dm = data.get("deployment_manifest")
    if not isinstance(dm, dict):
        _eprint(f"error: {path} missing 'deployment_manifest' block")
        raise SystemExit(2)
    return data


def _validate_manifest_binding(
    manifest: dict,
    postdeploy: dict,
    accept_stale: bool,
) -> list[str]:
    """Cross-check sub/RG/hash between current manifest and safe-check manifest.

    Returns warnings. Hard-exits 2 on mismatch unless accept_stale.
    """
    warnings: list[str] = []
    dm = manifest.get("deployment_manifest", {})
    pdm = postdeploy.get("deployment_manifest") or {}
    if not pdm:
        msg = "safe-check manifest has no embedded deployment_manifest snapshot"
        _eprint("error: " + msg)
        _eprint("re-run safe-check against the current deployment before readiness-proof")
        raise SystemExit(2)

    for key in ("subscription_id", "resource_group"):
        a = dm.get(key)
        b = pdm.get(key)
        if a and b and a != b:
            msg = f"deployment_manifest.{key} mismatch: current={a!r} safe-check={b!r}"
            _eprint("error: " + msg)
            _eprint("re-run safe-check against the current deployment before readiness-proof")
            raise SystemExit(2)

    h_now = _sha256_block(dm)
    h_then = _sha256_block(pdm)
    if h_now != h_then:
        msg = f"deployment_manifest hash changed since safe-check (now={h_now[:12]} then={h_then[:12]})"
        _eprint("error: " + msg)
        _eprint("re-run safe-check against the current deployment before readiness-proof")
        raise SystemExit(2)

    return warnings


# ---------------------------------------------------------------------------
# Waivers
# ---------------------------------------------------------------------------


def _load_waivers(path: Path | None) -> tuple[dict[str, dict], dict, list[str]]:
    """Load and validate waivers file.

    Returns ({finding_id: waiver_record}, binding_block, errors). Bad waivers
    are dropped with an error message but do not hard-fail the run. The
    binding block (optional, top-level) is returned verbatim for
    _validate_waiver_binding to vet against the current run.
    """
    if path is None or not path.exists():
        return {}, {}, []
    data = _read_json(path)
    if data is None:
        return {}, {}, [f"waivers: {path} is not valid JSON — ignoring file"]
    if not isinstance(data, dict) or not isinstance(data.get("waivers"), list):
        return {}, {}, [f"waivers: {path} must be an object with a 'waivers' array"]
    binding = data.get("binding") if isinstance(data.get("binding"), dict) else {}

    out: dict[str, dict] = {}
    errors: list[str] = []
    seen_ids: set[str] = set()
    for idx, w in enumerate(data["waivers"]):
        if not isinstance(w, dict):
            errors.append(f"waivers[{idx}]: not an object — skipped")
            continue
        wid = w.get("id")
        finding_id = w.get("finding_id")
        if not isinstance(wid, str) or not WAIVER_ID_RE.match(wid):
            errors.append(f"waivers[{idx}]: missing/invalid id (expect W-### pattern) — skipped")
            continue
        if wid in seen_ids:
            errors.append(f"waivers[{idx}]: duplicate id {wid} — skipped")
            continue
        if not isinstance(finding_id, str) or finding_id not in FINDING_CATALOG:
            errors.append(f"waivers[{idx}] {wid}: unknown finding_id {finding_id!r} — skipped")
            continue
        bad = False
        for fname in WAIVER_SCHEMA_FIELDS:
            val = w.get(fname)
            if not isinstance(val, str) or not val.strip():
                errors.append(f"waivers[{idx}] {wid}: missing required field {fname!r} — skipped")
                bad = True
                break
            if fname in ("justification", "compensating_control", "accepted_risk") and len(val.strip()) < WAIVER_MIN_TEXT_LEN:
                errors.append(f"waivers[{idx}] {wid}: {fname!r} too short (min {WAIVER_MIN_TEXT_LEN} chars) — skipped")
                bad = True
                break
            if fname == "owner" and not EMAIL_RE.match(val.strip()):
                errors.append(f"waivers[{idx}] {wid}: owner {val!r} is not an email — skipped")
                bad = True
                break
            if fname == "expiry":
                try:
                    exp = datetime.strptime(val.strip(), "%Y-%m-%d").replace(tzinfo=timezone.utc)
                except ValueError:
                    errors.append(f"waivers[{idx}] {wid}: expiry must be YYYY-MM-DD — skipped")
                    bad = True
                    break
                if exp < datetime.now(timezone.utc):
                    errors.append(f"waivers[{idx}] {wid}: expired on {val} — skipped")
                    bad = True
                    break
        if bad:
            continue
        seen_ids.add(wid)
        out[finding_id] = w
    return out, binding, errors


def _load_customer_overrides(path):
    """Load customer-overrides YAML with a STRICT minimal stdlib parser.

    Supports the limited shape:
        customer: <str>
        overrides:
          - recipe_id: <str>
            status: pass|fail
            reason: <str>

    Strict mode (PR #34 review / W2): rejects YAML constructs the parser
    cannot faithfully round-trip, rather than degrading silently. A
    customer-overrides file is an audit-trail decision record, so silent
    text loss (e.g. on a `reason: |` block scalar) means a customer's
    justification disappears while the override still applies. Better to
    fail loudly. Rejected constructs:
      - tab indentation
      - block scalars (`|`, `>` and their `-`/`+` variants)
      - unquoted `<space>#` in values (would be silently captured)
      - duplicate top-level keys
      - duplicate recipe_id entries in `overrides:`
      - unknown top-level keys

    Per-override-item unknown keys are rejected in _validate_customer_overrides.

    Returns None if path is None. Raises FileNotFoundError if path is
    missing, ValueError on any unsupported construct.
    """
    if path is None:
        return None
    p = Path(path)
    text = p.read_text(encoding="utf-8")

    ALLOWED_TOP = {"customer", "overrides"}
    BLOCK_SCALAR_RE = re.compile(r"^[|>][+\-]?\d*\s*$")

    out = {"customer": None, "overrides": []}
    current = None
    seen_top: set = set()
    seen_override_keys: set = set()
    seen_recipe_ids: set = set()

    def _strip_quotes(v):
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
            return v[1:-1], True
        return v, False

    def _check_value(line_no, key, raw_val):
        raw_val = raw_val.strip()
        if BLOCK_SCALAR_RE.match(raw_val):
            raise ValueError(
                f"line {line_no}: {key!r}: block scalars (`|`, `>`) are not "
                f"supported by the customer-overrides stdlib parser. Inline "
                f"the value on a single line, or quote it."
            )
        val, quoted = _strip_quotes(raw_val)
        if not quoted and " #" in val:
            raise ValueError(
                f"line {line_no}: {key!r}: unquoted '#' in value would be "
                f"silently captured into the audit trail. Quote the value, "
                f"or remove the inline comment."
            )
        return val

    for line_no, raw in enumerate(text.splitlines(), start=1):
        # Reject tabs in leading whitespace (currently silently skipped by
        # the lstrip(" ") check below, which would let a tab-indented list
        # entry silently disappear from the overrides list).
        leading = raw.lstrip(" ")
        if leading and leading[0] == "\t":
            raise ValueError(
                f"line {line_no}: tab indentation is not supported. Use spaces."
            )

        line = raw.rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue

        # Top-level key (no leading space, key:value, not a list item)
        if not line.startswith(" ") and ":" in line and not line.startswith("-"):
            if current is not None:
                out["overrides"].append(current)
                current = None
                seen_override_keys = set()
            key, _, val = line.partition(":")
            key = key.strip()
            if key not in ALLOWED_TOP:
                raise ValueError(
                    f"line {line_no}: unknown top-level key {key!r}. "
                    f"Allowed: {sorted(ALLOWED_TOP)}."
                )
            if key in seen_top:
                raise ValueError(
                    f"line {line_no}: duplicate top-level key {key!r}."
                )
            seen_top.add(key)
            if key == "customer":
                out["customer"] = _check_value(line_no, key, val)
            elif key == "overrides":
                if val.strip():
                    raise ValueError(
                        f"line {line_no}: 'overrides:' must be followed by a "
                        f"list (each entry starting with `- recipe_id:`), not "
                        f"an inline value."
                    )
            continue

        stripped = line.lstrip()
        if stripped.startswith("- "):
            if current is not None:
                out["overrides"].append(current)
            current = {}
            seen_override_keys = set()
            stripped = stripped[2:]

        if current is not None and ":" in stripped:
            key, _, val = stripped.partition(":")
            key = key.strip()
            if key in seen_override_keys:
                raise ValueError(
                    f"line {line_no}: duplicate key {key!r} in same override item."
                )
            seen_override_keys.add(key)
            checked = _check_value(line_no, key, val)
            current[key] = checked
            if key == "recipe_id":
                if checked in seen_recipe_ids:
                    raise ValueError(
                        f"line {line_no}: duplicate recipe_id {checked!r} in "
                        f"overrides list."
                    )
                seen_recipe_ids.add(checked)

    if current is not None:
        out["overrides"].append(current)
    return out


def _validate_customer_overrides(ov):
    """Validate a customer-overrides payload. Raises ValueError on invalid shape."""
    ALLOWED_OVERRIDE_KEYS = {"recipe_id", "status", "reason"}
    if not isinstance(ov, dict):
        raise ValueError("customer-overrides must be a mapping")
    if not ov.get("customer"):
        raise ValueError("customer-overrides missing required 'customer' field")
    overrides = ov.get("overrides", [])
    if not isinstance(overrides, list):
        raise ValueError("'overrides' must be a list")
    for i, item in enumerate(overrides):
        if not isinstance(item, dict):
            raise ValueError(f"overrides[{i}] must be a mapping")
        unknown = set(item.keys()) - ALLOWED_OVERRIDE_KEYS
        if unknown:
            raise ValueError(
                f"overrides[{i}] has unknown keys {sorted(unknown)}. "
                f"Allowed: {sorted(ALLOWED_OVERRIDE_KEYS)}."
            )
        if not item.get("recipe_id"):
            raise ValueError(f"overrides[{i}] missing 'recipe_id'")
        status = item.get("status")
        if status not in ("pass", "fail"):
            raise ValueError(
                f"overrides[{i}].status must be 'pass' or 'fail', got {status!r}"
            )
        if not isinstance(item.get("reason"), str) or not item["reason"].strip():
            raise ValueError(
                f"overrides[{i}] requires a non-empty 'reason' string"
            )


def _finding_lookup_id(finding) -> str | None:
    if isinstance(finding, dict):
        return finding.get("recipe_id") or finding.get("id")
    return getattr(finding, "recipe_id", None) or getattr(finding, "id", None)


def _finding_severity(finding) -> str | None:
    if isinstance(finding, dict):
        return finding.get("severity")
    return getattr(finding, "severity", None)


def _finding_status(finding) -> str | None:
    if isinstance(finding, dict):
        return finding.get("status")
    return getattr(finding, "status", None)


def _apply_customer_overrides(findings, ov):
    """Apply customer overrides to findings. Status-flips only.

    A finding with severity == 'must-fix' may never be overridden — attempting
    to do so calls sys.exit(2) with a loud error to fail the deploy gate.
    """
    if ov is None:
        return findings
    index = {item["recipe_id"]: item for item in ov.get("overrides", [])}
    out = []
    for f in findings:
        rid = _finding_lookup_id(f)
        if rid in index:
            target_status = index[rid]["status"]
            if _finding_severity(f) == "must-fix":
                msg = (
                    "FATAL: customer-override on must-fix finding rejected.\n"
                    f"  recipe_id: {rid}\n"
                    f"  current status: {_finding_status(f)}\n"
                    f"  attempted override: {target_status}\n"
                    f"  reason given: {index[rid].get('reason')!r}\n"
                    "Must-fix findings cannot be silenced by customer overrides. "
                    "Either remediate the finding, or work with the threadlight "
                    "maintainers to demote it from must-fix in the next release."
                )
                print(msg, file=sys.stderr)
                sys.exit(2)
            if isinstance(f, dict):
                new_f = dict(f)
                new_f["status"] = target_status
                new_f["override_reason"] = index[rid]["reason"]
                new_f["override_customer"] = ov["customer"]
            else:
                new_f = Finding(**asdict(f))
                new_f.status = target_status
                setattr(new_f, "override_reason", index[rid]["reason"])
                setattr(new_f, "override_customer", ov["customer"])
            out.append(new_f)
        else:
            out.append(f)
    return out


def _validate_waiver_binding(
    binding: dict,
    sub: str | None,
    rg: str | None,
    deployment_manifest_sha256: str | None,
    resolved_posture: str,
) -> tuple[bool, list[str]]:
    """Decide whether waivers from this file apply to the current run.

    The binding block is OPTIONAL for backward compat: if absent or empty,
    waivers still apply but a loud warning is emitted (file is "unbound" —
    risk of MVP-to-MVP waiver leakage when teams reuse repos).

    When binding IS present, every populated field must match the current
    run. Mismatch → waivers do NOT apply and a prominent warning surfaces
    the mismatch so the operator can verify they grabbed the right file.

    Returns (apply: bool, messages: list[str]).
    """
    if not binding:
        return True, [
            "WAIVER-UNBOUND: waivers file has no `binding` block — waivers are "
            "applied but cannot be vouched for. Risk: MVP-to-MVP waiver leakage "
            "in industrialized delivery. Add a `binding` block (subscription_id, "
            "resource_group, deployment_manifest_sha256, target_posture) so each "
            "waiver file is anchored to the customer + deployment it was approved "
            "for. See references/waivers-schema.json."
        ]
    msgs: list[str] = []
    mismatches: list[str] = []
    expected = {
        "subscription_id": sub or "",
        "resource_group": rg or "",
        "deployment_manifest_sha256": deployment_manifest_sha256 or "",
        "target_posture": resolved_posture or "",
    }
    for field in WAIVER_BINDING_FIELDS:
        decl = binding.get(field)
        if decl is None or decl == "":
            continue  # unset binding field is OK — only what's declared must match
        if not isinstance(decl, str):
            mismatches.append(f"{field}: declared value not a string")
            continue
        actual = expected.get(field, "")
        if decl.strip() != (actual or "").strip():
            mismatches.append(f"{field}: waivers declare `{decl}`, current run is `{actual or '(unset)'}`")
    if mismatches:
        detail = "; ".join(mismatches)
        msgs.append(
            "WAIVER-BINDING-MISMATCH: waivers file is bound to a different "
            f"deployment — NOT APPLYING any waivers. Mismatch: {detail}. "
            "Either remove waivers/, copy the correct waivers file for this "
            "customer+deployment, or update the binding block if the same "
            "approver intentionally re-scoped the waivers."
        )
        return False, msgs
    # All declared binding fields match
    msgs.append(
        f"WAIVER-BOUND: waivers applied against binding "
        f"(sub={binding.get('subscription_id', '(any)')}, "
        f"rg={binding.get('resource_group', '(any)')}, "
        f"posture={binding.get('target_posture', '(any)')}, "
        f"sha256={(binding.get('deployment_manifest_sha256') or '(any)')[:12]}…)"
    )
    return True, msgs


# ---------------------------------------------------------------------------
# Posture resolver
# ---------------------------------------------------------------------------

POSTURE_CITADEL = "citadel-spoke"
POSTURE_AGT = "agt"
POSTURE_STANDARD = "standard-ai-gateway"
POSTURE_HYBRID = "hybrid"
POSTURE_DEFAULT = POSTURE_STANDARD

KNOWN_POSTURES = {POSTURE_CITADEL, POSTURE_AGT, POSTURE_STANDARD, POSTURE_HYBRID}

CITADEL_HINT_RE = re.compile(r"citadel|access[- ]contract|ai[- ]hub[- ]gateway", re.I)
AGT_HINT_RE = re.compile(r"\bagt\b|foundry[-_ ]agt|agent[-_ ]governance", re.I)
GATEWAY_HINT_RE = re.compile(r"\bapim\b|api[- ]management|ai[- ]gateway", re.I)


def _scan_spec_section_12(spec_text: str) -> dict[str, str | None]:
    """Extract target_posture and a few common fields from SPEC sec 12 prose.

    Tolerant: this is markdown, not yaml. We accept either lines like
    `target_posture: citadel-spoke` or `**Target posture:** citadel-spoke`.
    Returns dict with possibly-None values.
    """
    out: dict[str, str | None] = {
        "target_posture": None,
        "rto": None,
        "rpo": None,
        "sla": None,
        "incident_owner": None,
        "residency": None,
    }
    # Slice section 12 only. If §12 is missing, return all-None so the
    # caller's "no §12 declared" detection works correctly (whole-doc
    # fallback would pick up stray keys from §11b / appendices).
    m = re.search(r"##\s*12\.?\s+Production\s+Readiness(.+?)(?=\n##\s+\d|\Z)", spec_text, re.I | re.S)
    if not m:
        return out
    # Blockquotes are the template's guidance (`> … default to
    # \`target_posture: standard-ai-gateway\``), not declared values.
    section = "\n".join(line for line in m.group(1).splitlines()
                        if not line.lstrip().startswith(">"))
    # The label may be bold on either side of the separator, as the design
    # template writes it (`- **rto**: \`4h\``) or as prose (`**Target posture:** x`).
    sep = r"\s*\**\s*[:=]\s*\**[ \t]*"
    patterns = {
        "target_posture": r"\btarget[ _-]posture" + sep + r"(\S[^\n]*)",
        "rto": r"\brto\b" + sep + r"(\S[^\n]*)",
        "rpo": r"\brpo\b" + sep + r"(\S[^\n]*)",
        "sla": r"\bsla\b" + sep + r"(\S[^\n]*)",
        "incident_owner": r"\bincident[ _-]owner" + sep + r"(\S[^\n]*)",
        "residency": r"\bresidency\b" + sep + r"(\S[^\n]*)",
    }
    for k, pat in patterns.items():
        mm = re.search(pat, section, re.I)
        if mm:
            out[k] = _spec_field_value(mm.group(1))
    if out["target_posture"]:
        tp = re.match(r"[a-z0-9_\-]+", out["target_posture"], re.I)
        out["target_posture"] = tp.group(0) if tp else None
    return out


def _spec_field_value(raw: str) -> str | None:
    """Value of one `key: value` SPEC field, or None when it is unfilled.

    `\\`4h\\` (comment)` → `4h`. A template line that still lists its
    alternatives (`\\`4h\\` | \\`1h\\` | …`) is a placeholder, not a value.
    """
    raw = raw.strip().strip("*").strip()
    if not raw:
        return None
    ticks = re.findall(r"`([^`]*)`", raw)
    if len(ticks) >= 2 and re.search(r"`\s*\|\s*`", raw):
        return None
    if raw.startswith("`") and ticks:
        value = ticks[0].strip()
    else:
        value = raw.replace("`", "").strip()
    return value or None


# Incident owner values that name nobody (B1: `incident_owner: TBD` must fail).
_PLACEHOLDER_OWNER_RE = re.compile(
    r"^\s*(?:tbd|tbc|tba|todo|n/?a|none|unknown|unassigned|pending|open[ -]question|\?+|-+|<[^>]*>)(?=\s|$|[(),;:.])",
    re.I)


def _placeholder_owner(value: str | None) -> bool:
    return bool(value) and bool(_PLACEHOLDER_OWNER_RE.search(value))


def _scan_spec_section_11b(spec_text: str) -> dict[str, str]:
    # Match either "## 11b. AI Governance Hub Posture" or "### 11b. ..." or plain "## 11b."
    m = re.search(r"#{2,3}\s*11b\.?[^\n]*\n(.+?)(?=\n#{2,3}\s+\d|\Z)", spec_text, re.I | re.S)
    section = m.group(1) if m else ""
    out: dict[str, str] = {}
    # tolerate either:
    #   yaml-style: governance_hub:\n  required: yes
    #   prose-style: **Governance hub spoke required**: `yes`
    # we accept either separator (space/underscore/hyphen) between "governance" and "hub".
    mm = re.search(
        r"governance[\s_-]?hub[\s\S]{0,200}?required\W{0,5}[:=]\s*[`*\"]?(yes|no|true|false)",
        section,
        re.I,
    )
    if mm:
        out["governance_hub_required"] = mm.group(1).lower() in ("yes", "true")
    traffic = re.search(r"model[\s_-]?traffic[\s_-]?via[\s_-]?hub\W{0,5}[:=]\s*[`*\"]?(yes|no|true|false|null|~)?",
                        section, re.I)
    if traffic:
        value = (traffic.group(1) or "").lower()
        out["model_traffic_via_hub"] = True if value in ("yes", "true") else False if value in ("no", "false") else None
    return out


def _resolve_posture(
    cli_target: str | None,
    spec_12: dict[str, str | None],
    spec_11b: dict[str, str],
    evidence_apim_present: bool | None,
) -> tuple[str, str, str]:
    """Return (declared, detected, resolved).

    Priority:
      1. CLI --target
      2. SPEC sec 12 target_posture
      3. SPEC sec 11b governance_hub.required == yes  -> citadel-spoke
      4. Evidence (APIM Foundry connection present)   -> citadel-spoke
      5. Default                                      -> standard-ai-gateway
    """
    declared = spec_12.get("target_posture") or ""
    if declared and declared not in KNOWN_POSTURES:
        declared_clean = ""
    else:
        declared_clean = declared

    detected = ""
    if spec_11b.get("governance_hub_required") is True:
        detected = POSTURE_CITADEL
    elif evidence_apim_present is True:
        detected = POSTURE_CITADEL

    if cli_target:
        return declared_clean, detected, cli_target
    if declared_clean:
        return declared_clean, detected, declared_clean
    if detected:
        return declared_clean, detected, detected
    return declared_clean, detected, POSTURE_DEFAULT


# ---------------------------------------------------------------------------
# Permission tier prober
# ---------------------------------------------------------------------------


def _probe_tiers(subscription_id: str | None, resource_group: str | None, az_available: bool) -> dict[int, bool]:
    """Cheaply probe whether each permission tier is usable. Returns {tier: granted}."""
    tiers = {0: True, 1: False, 2: False, 3: False, 4: False, 5: False}
    if not az_available:
        return tiers
    # Tier 1: Reader on RG -> list resources
    if resource_group and subscription_id:
        proc = _az("resource", "list", "--resource-group", resource_group, "--subscription", subscription_id, "--query", "[].id", check=False)
        tiers[1] = proc.returncode == 0
    elif subscription_id:
        proc = _az("group", "list", "--subscription", subscription_id, "--query", "[].id", check=False)
        tiers[1] = proc.returncode == 0
    # Tier 2: Monitoring Reader: list activity log alerts in sub
    if subscription_id:
        proc = _az("monitor", "activity-log", "alert", "list", "--subscription", subscription_id, "-o", "json", check=False)
        tiers[2] = proc.returncode == 0
    # Tier 3: Cost Management Reader (best-effort - probe via consumption budget list)
    if subscription_id and resource_group:
        proc = _az("consumption", "budget", "list", "--resource-group", resource_group, "--subscription", subscription_id, "-o", "json", check=False)
        tiers[3] = proc.returncode == 0
    # Tier 4: KV control plane Reader: list vaults
    if subscription_id and resource_group:
        proc = _az("keyvault", "list", "--resource-group", resource_group, "--subscription", subscription_id, "-o", "json", check=False)
        tiers[4] = proc.returncode == 0
    # Tier 5: APIM Reader (we don't know the hub RG here; mark via separate hub probe)
    tiers[5] = False  # only set true if hub apim probe succeeds later
    return tiers


# ---------------------------------------------------------------------------
# Finding builders
# ---------------------------------------------------------------------------


def _mk_finding(
    fid: str,
    status: str,
    detail: str = "",
    evidence_refs: list[str] | None = None,
) -> Finding:
    catalog = FINDING_CATALOG[fid]
    return Finding(
        id=fid,
        title=catalog["title"],
        pillar=catalog["pillar"],
        severity=catalog["severity"],
        status=status,
        tier=catalog["tier"],
        detail=detail,
        evidence_refs=evidence_refs or [],
    )


def _not_verified(fid: str, reason: str) -> Finding:
    return _mk_finding(fid, status="not-verified", detail=reason)


def _all_pillar_findings_not_verified(pillar: str, reason: str) -> list[Finding]:
    return [
        _not_verified(fid, reason)
        for fid, meta in FINDING_CATALOG.items()
        if meta["pillar"] == pillar
    ]


# ---------------------------------------------------------------------------
# threadlight leg manifests (govern / evals / redteam)
# ---------------------------------------------------------------------------
#
# The executable threadlight legs each emit a manifest under `specs/`:
#   threadlight-govern   -> specs/govern-manifest.json   (AGT wiring)
#   threadlight-evals    -> specs/evals-manifest.json     (eval coverage)
#   threadlight-redteam  -> specs/redteam-manifest.json   (adversarial scan)
#
# When a fresh manifest is present, the corresponding pillar reports the leg's
# own verdict as *evidence the leg ran* — flipping findings from "go run the
# remediation skill" to "verified". When no manifest is present the pillar
# falls back to its legacy static heuristics, so behaviour is unchanged for
# pilots that have not adopted the legs yet.

_LEG_FRESHNESS_DAYS = 90

# New shared-envelope legs have a deliberately separate freshness contract.
# Keep this identity map above the loader so a recognized filename OR schema can
# never fall through to the legacy captured_at path.
_GAP_LEG_EXPECTED_SCHEMA: dict[str, str] = {
    "connect-manifest.json": "threadlight-connect-manifest/v1",
    "ground-manifest.json": "threadlight.ground/v1",
    "load-manifest.json": "threadlight.load/v1",
    "upgrade-manifest.json": "threadlight.upgrade/v1",
}
_GAP_LEG_SCHEMA_VALUES = frozenset(_GAP_LEG_EXPECTED_SCHEMA.values())
_GAP_MAX_VALID_FOR_HOURS = 8760


def _read_leg_manifest(ctx: RepoContext, filename: str) -> dict | None:
    """Parse specs/<filename> as an object without interpreting its contents."""
    try:
        raw = _read_text(ctx.root / "specs" / filename)
    except UnicodeDecodeError:
        # Non-UTF-8 bytes on a leg artifact are untrusted, unparseable evidence:
        # treat the manifest as absent so the related findings fall through to
        # not-verified rather than crashing the run. `_read_text` deliberately
        # only guards filesystem errors (FileNotFoundError/OSError); the decode
        # error is a ValueError that escapes it, so it is caught here at the leg
        # trust boundary instead of broadening the shared reader.
        return None
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return None
    return data if isinstance(data, dict) else None


def _is_recognized_gap_leg(data: dict, filename: str) -> bool:
    schema = data.get("schema")
    return (
        filename in _GAP_LEG_EXPECTED_SCHEMA
        or (isinstance(schema, str) and schema in _GAP_LEG_SCHEMA_VALUES)
    )


def _set_validated_gap_freshness(data: dict) -> None:
    """Inject computed freshness after the new-leg envelope has been validated."""
    try:
        generated = data["generated_at"]
        normalized = generated[:-1] + "+00:00" if generated[-1] in "Zz" else generated
        generated_at = datetime.fromisoformat(normalized)
        age = datetime.now(timezone.utc) - generated_at.astimezone(timezone.utc)
        validity = timedelta(hours=int(data["freshness"]["valid_for_hours"]))
        data["_age_days"] = round(age.total_seconds() / 86400.0, 1)
        data["_fresh"] = timedelta(0) <= age <= validity
    except (KeyError, TypeError, ValueError, OverflowError):
        # Defensive fail-closed guard. The validator should make this unreachable,
        # but malformed evidence must never escape as an exception.
        data["_age_days"] = None
        data["_fresh"] = False


def _load_leg_manifest(ctx: RepoContext, filename: str,
                       max_age_days: int = _LEG_FRESHNESS_DAYS) -> dict | None:
    """Load a threadlight leg manifest from specs/<filename>.

    Returns the parsed dict with two computed keys injected — ``_age_days``
    (float | None) and ``_fresh`` (bool) — or ``None`` if the file is absent
    or unparseable. Never raises.

    Two manifest generations coexist:

      * Legacy legs (govern / evals / redteam) stamp ``captured_at`` and use a
        fixed 90-day freshness window (``max_age_days``). Behaviour here is
        unchanged.
      * The shared-envelope legs (connect / ground / load / upgrade) stamp
        ``generated_at`` plus ``freshness.valid_for_hours`` (RFC 3339). For
        those, ``_fresh`` is computed from ``generated_at + valid_for_hours``.
        ``freshness.source_oldest_at`` may inform detail elsewhere, but expiry
        is anchored on ``generated_at`` — a partial run with a very old source
        is still "fresh" until its ``valid_for_hours`` elapses.
    """
    data = _read_leg_manifest(ctx, filename)
    if data is None:
        return None

    # A recognized new filename OR schema can only use generated_at +
    # freshness.valid_for_hours. Validate before any timestamp or duration
    # arithmetic; captured_at and other unknown legacy fields are rejected by
    # the strict top-level allowlist.
    if _is_recognized_gap_leg(data, filename):
        invalid_reason = _validate_gap_leg_envelope(data, filename)
        if invalid_reason is not None:
            data["_age_days"] = None
            data["_fresh"] = False
            return data
        _set_validated_gap_freshness(data)
        return data

    captured = data.get("captured_at") or ""
    if captured:
        # ---- legacy path (captured_at + 90-day window) ----
        age: float | None = None
        try:
            cap_dt = datetime.fromisoformat(str(captured).replace("Z", "+00:00"))
            now = datetime.now(cap_dt.tzinfo) if cap_dt.tzinfo else datetime.now()
            age = round((now - cap_dt).total_seconds() / 86400.0, 1)
        except (ValueError, TypeError):
            age = None
        data["_age_days"] = age
        data["_fresh"] = age is not None and 0 <= age <= max_age_days
        return data
    data["_age_days"] = None
    data["_fresh"] = False
    return data


def _leg_cap_status(manifest: dict, key: str) -> str | None:
    """Return the status string for a capability key in a leg manifest."""
    cap = (manifest.get("capabilities") or {}).get(key)
    if isinstance(cap, dict):
        status = cap.get("status")
        if status in ("pass", "must-fix", "should-fix", "not-verified", "not-applicable"):
            return status
    return None


# ---------------------------------------------------------------------------
# Shared-envelope live-leg gap evidence (Task 7)
# ---------------------------------------------------------------------------
#
# The four executable live legs each emit a shared-envelope manifest under
# specs/. production-ready propagates their findings into existing pillars as
# advisory evidence — WITHOUT ever letting an incomplete leg inflate a pillar's
# score/readiness. Every target finding maps 1:1 to a same-named source finding
# in the producing leg's manifest:
#
#   threadlight-connect   specs/connect-manifest.json   INT-001..004
#   threadlight-ground    specs/ground-manifest.json    GRD-001..005
#   threadlight-loadtest  specs/load-manifest.json      LOAD-001..003
#   threadlight-upgrade   specs/upgrade-manifest.json   UPG-001..003
#
# Ordered INT -> GRD -> LOAD -> UPG so the returned set is stable.
GAP_LEG_SOURCE: dict[str, str] = {
    "INT-001": "connect-manifest.json",
    "INT-002": "connect-manifest.json",
    "INT-003": "connect-manifest.json",
    "INT-004": "connect-manifest.json",
    "GRD-001": "ground-manifest.json",
    "GRD-002": "ground-manifest.json",
    "GRD-003": "ground-manifest.json",
    "GRD-004": "ground-manifest.json",
    "GRD-005": "ground-manifest.json",
    "LOAD-001": "load-manifest.json",
    "LOAD-002": "load-manifest.json",
    "LOAD-003": "load-manifest.json",
    "UPG-001": "upgrade-manifest.json",
    "UPG-002": "upgrade-manifest.json",
    "UPG-003": "upgrade-manifest.json",
}

_GAP_READY_STATUSES = frozenset({"pass", "should-fix"})

# ---------------------------------------------------------------------------
# Consumer-side envelope + identity validation for the live-leg manifests
# ---------------------------------------------------------------------------
#
# production-ready is a CONSUMER of the four live-leg manifests. It must NEVER
# trust an untrusted / hand-forged manifest: a malformed envelope that happens
# to carry a `must-fix` finding must not be able to trip the hard go-live gate,
# and a malformed envelope that happens to carry a `pass` finding must not be
# able to score. So before any freshness / finding propagation, every new-leg
# manifest is independently validated (stdlib-only — we do NOT import the
# producer's own validator, which lives on the untrusted side of the boundary)
# against the shared common envelope PLUS the per-file identity + finding-id
# contract. Any failure marks the manifest INVALID -> every related finding is
# reported `not-verified` (never `must-fix`, never a scoring `pass`).
#
# The contract deliberately checks only the SHARED envelope + identity/finding
# shape — it does not re-implement each producer's full payload JSON schema
# (contract/conformance/diagnostics/plan/...). The top-level `schema` string is
# the per-file identity that pins which producer emitted the file; the rest of
# the producer-specific payload is out of scope here by design.

# Per-file required finding-id tuple: exactly these ids, one each — derived from
# GAP_LEG_SOURCE so there is a single source of truth for which ids belong to a
# leg (insertion order preserved).
_GAP_LEG_REQUIRED_IDS: dict[str, tuple[str, ...]] = {}
for _fid, _fname in GAP_LEG_SOURCE.items():
    _GAP_LEG_REQUIRED_IDS[_fname] = _GAP_LEG_REQUIRED_IDS.get(_fname, ()) + (_fid,)

# Finding ids a producer added after a schema version shipped. A trusted
# manifest written before the id existed may omit it: its must-fix findings
# still propagate (negative evidence is never dropped), every other finding of
# that manifest is `not-verified` until the leg is re-run with current rules.
_GAP_LEG_LEGACY_OPTIONAL_IDS: dict[str, frozenset[str]] = {
    "ground-manifest.json": frozenset({"GRD-005"}),
}

# Exact producer finding-status enum. `not-applicable` belongs to legacy
# capability manifests, not these new shared-envelope leg schemas.
_GAP_FINDING_STATUS_ENUM = frozenset(
    {"pass", "must-fix", "should-fix", "not-verified"}
)

_GAP_ENVELOPE_REQUIRED_KEYS = (
    "schema", "tool_version", "generated_at", "freshness", "status", "findings",
)
_GAP_STATUS_ENUM = frozenset({"complete", "partial", "aborted"})
_GAP_COMMON_TOP_LEVEL_KEYS = frozenset(_GAP_ENVELOPE_REQUIRED_KEYS)
_GAP_LEG_ALLOWED_TOP_LEVEL_KEYS: dict[str, frozenset[str]] = {
    "connect-manifest.json": _GAP_COMMON_TOP_LEVEL_KEYS | frozenset({
        "tool_name", "integration_state", "target_state", "contract",
        "conformance", "evidence_summary", "apply_plan", "changed_paths", "apply",
    }),
    "ground-manifest.json": _GAP_COMMON_TOP_LEVEL_KEYS | frozenset({
        "sources", "acl_evidence", "citation_evidence", "refusal_evidence",
        "telemetry", "retrieval_quality_baseline",
    }),
    "load-manifest.json": _GAP_COMMON_TOP_LEVEL_KEYS | frozenset({
        "profile_name", "endpoint_class", "endpoint_configured",
        "allow_production", "adapter_name", "budget", "diagnostics",
        "spec_update_plan",
    }),
    "upgrade-manifest.json": _GAP_COMMON_TOP_LEVEL_KEYS | frozenset({"plan"}),
}
_GAP_FRESHNESS_KEYS = frozenset({"valid_for_hours", "source_oldest_at"})

# Strict RFC 3339 `date-time` with a MANDATORY timezone offset (Z/z or ±HH:MM)
# and a `T`/`t` separator — intentionally stricter than datetime.fromisoformat
# (which accepts naive datetimes, a space separator, and bare dates). Mirrors
# skills/_shared/manifest.py so the consumer refuses exactly what the producer's
# format: date-time contract forbids, but stays stdlib-only.
_GAP_RFC3339_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}[Tt](?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d+)?"
    r"(?:[Zz]|[+-](?:[01]\d|2[0-3]):[0-5]\d)$"
)


def _gap_is_rfc3339(value: Any) -> bool:
    """True iff *value* is a strict RFC 3339 timestamp with a timezone offset."""
    if not isinstance(value, str) or not _GAP_RFC3339_RE.match(value):
        return False
    # The regex fixes the shape; parsing rejects the impossible calendar days
    # the digit classes still allow (month 13, 2026-02-30). Normalise a trailing
    # Z/z so fromisoformat accepts it on every CPython version.
    normalized = value[:-1] + "+00:00" if value[-1] in "Zz" else value
    try:
        datetime.fromisoformat(normalized)
    except ValueError:
        return False
    return True


def _parse_rfc3339_datetime(value: Any) -> datetime | None:
    if not _gap_is_rfc3339(value):
        return None
    normalized = value[:-1] + "+00:00" if value[-1] in "Zz" else value
    try:
        return datetime.fromisoformat(normalized).astimezone(timezone.utc)
    except ValueError:
        return None


def _gap_is_draft7_integer(value: Any) -> bool:
    """JSON-Schema Draft-07 integer semantics: an integral float such as 24.0 IS
    an integer, but a bool / 1.5 / nan / inf is not. Mirrors the shared producer
    policy so 24 and 24.0 are both accepted while True is refused."""
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    return isinstance(value, float) and math.isfinite(value) and value.is_integer()


def _validate_gap_leg_envelope(data: Any, filename: str) -> str | None:
    """Validate a live-leg manifest against the strict common envelope + the
    per-file identity and finding-id contract.

    Returns ``None`` when the manifest is structurally valid/trusted, or a
    short, payload-free reason string identifying the invalid evidence when it
    is not. A non-``None`` return means the manifest is UNTRUSTED: the caller
    reports every related finding ``not-verified`` and never propagates a
    ``must-fix`` (so forged negative evidence cannot trip the hard gate) or a
    scoring ``pass`` (so forged positive evidence cannot score).
    """
    expected_schema = _GAP_LEG_EXPECTED_SCHEMA.get(filename)
    required_ids = _GAP_LEG_REQUIRED_IDS.get(filename)
    if expected_schema is None or required_ids is None:
        return "unknown leg manifest"
    if not isinstance(data, dict):
        return "manifest must be an object"
    if any(not isinstance(key, str) for key in data):
        return "manifest contains a non-string top-level key"

    missing = [k for k in _GAP_ENVELOPE_REQUIRED_KEYS if k not in data]
    if missing:
        return "missing required key(s): " + ", ".join(missing)
    allowed_keys = _GAP_LEG_ALLOWED_TOP_LEVEL_KEYS[filename]
    if any(key not in allowed_keys for key in data):
        return "manifest contains unsupported top-level key(s)"

    # Per-file identity: schema must exactly match this producer's contract.
    if not isinstance(data["schema"], str) or data["schema"] != expected_schema:
        return f"schema is not {expected_schema!r}"

    tool_version = data["tool_version"]
    if not isinstance(tool_version, str) or not tool_version:
        return "tool_version must be a non-empty string"

    if not _gap_is_rfc3339(data["generated_at"]):
        return "generated_at must be an RFC3339 timestamp with a timezone"

    freshness = data["freshness"]
    if not isinstance(freshness, dict):
        return "freshness must be an object"
    if any(not isinstance(key, str) for key in freshness):
        return "freshness contains a non-string key"
    for key in ("valid_for_hours", "source_oldest_at"):
        if key not in freshness:
            return f"freshness missing required key: {key}"
    if any(key not in _GAP_FRESHNESS_KEYS for key in freshness):
        return "freshness contains unsupported key(s)"
    valid_for_hours = freshness["valid_for_hours"]
    if not _gap_is_draft7_integer(valid_for_hours) or valid_for_hours <= 0:
        return "freshness.valid_for_hours must be a positive integer"
    if valid_for_hours > _GAP_MAX_VALID_FOR_HOURS:
        return (
            "freshness.valid_for_hours must be at most "
            f"{_GAP_MAX_VALID_FOR_HOURS}"
        )
    source_oldest_at = freshness["source_oldest_at"]
    if source_oldest_at is not None and not _gap_is_rfc3339(source_oldest_at):
        return "freshness.source_oldest_at must be null or an RFC3339 timestamp"

    envelope_status = data["status"]
    if not isinstance(envelope_status, str) or envelope_status not in _GAP_STATUS_ENUM:
        return "status must be one of complete|partial|aborted"

    findings = data["findings"]
    if not isinstance(findings, list):
        return "findings must be a list"
    legacy_ids = _GAP_LEG_LEGACY_OPTIONAL_IDS.get(filename, frozenset())
    if _gap_is_legacy_leg(data, filename):
        required_ids = tuple(fid for fid in required_ids if fid not in legacy_ids)
    if len(findings) != len(required_ids):
        return (
            "findings must contain exactly "
            + ", ".join(required_ids)
            + " (one each, no duplicates/unknowns)"
        )
    seen_ids: list[str] = []
    for item in findings:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            return "findings contains a malformed entry"
        finding_status = item.get("status")
        if (
            not isinstance(finding_status, str)
            or finding_status not in _GAP_FINDING_STATUS_ENUM
        ):
            return f"finding {item['id']} has an invalid status"
        seen_ids.append(item["id"])
    # Exactly the required ids, one each: no missing, duplicate, or unknown id.
    if len(set(seen_ids)) != len(seen_ids) or set(seen_ids) != set(required_ids):
        return (
            "findings must contain exactly "
            + ", ".join(required_ids)
            + " (one each, no duplicates/unknowns)"
        )
    return None


def _gap_is_legacy_leg(data: dict, filename: str) -> bool:
    """True when *data* omits every finding id added after its schema shipped."""
    legacy_ids = _GAP_LEG_LEGACY_OPTIONAL_IDS.get(filename)
    if not legacy_ids or not isinstance(data.get("findings"), list):
        return False
    ids = {item.get("id") for item in data["findings"] if isinstance(item, dict)}
    return not (ids & legacy_ids)


def _leg_finding(ctx: RepoContext, *, filename: str, source_id: str,
                 target_id: str) -> Finding:
    """Project one live-leg source finding onto a production-ready target id.

    Evidence rules (negative evidence dominates for TRUSTED envelopes only;
    incomplete legs never inflate readiness):

      * missing / unparseable manifest -> ``not-verified`` (run the leg);
      * a manifest that fails the strict common-envelope + identity + finding-id
        contract is UNTRUSTED -> ``not-verified`` for every related finding. A
        forged ``must-fix`` on an invalid manifest is NOT propagated (it cannot
        trip the hard gate) and a forged ``pass`` is NOT propagated (it cannot
        score);
      * once the envelope is trusted: a ``must-fix`` source finding is ALWAYS
        ``must-fix`` — even if the envelope is partial, stale, or aborted
        (negative-evidence dominance);
      * a trusted ``aborted`` envelope -> ``must-fix`` for the applicable leg
        evidence (never pass);
      * a trusted ``partial`` / stale envelope that would otherwise
        pass/should-fix -> ``not-verified``;
      * ONLY a trusted, fresh, complete envelope can propagate ``pass`` /
        ``should-fix``; a source ``not-verified`` stays
        ``not-verified``.
    """
    # Parse only. Validation must happen before all untrusted freshness
    # arithmetic, including datetime subtraction and duration construction.
    data = _read_leg_manifest(ctx, filename)
    if not isinstance(data, dict):
        return _mk_finding(
            target_id, status="not-verified",
            detail=f"Run the producing leg to create specs/{filename}.")

    # Trust boundary: independently validate the manifest against the strict
    # common envelope + per-file identity + finding-id contract BEFORE any
    # freshness / finding propagation. A structurally invalid (untrusted)
    # manifest can never certify readiness AND can never trip the hard gate —
    # every related finding degrades to not-verified, and a forged `must-fix`
    # is NOT propagated. The reason identifies the invalid evidence without ever
    # echoing the raw payload.
    invalid_reason = _validate_gap_leg_envelope(data, filename)
    if invalid_reason is not None:
        return _mk_finding(
            target_id, status="not-verified",
            detail=f"specs/{filename} failed manifest validation: {invalid_reason}.")

    _set_validated_gap_freshness(data)

    # The envelope is now TRUSTED: exactly the required finding ids are present,
    # one each, every status in the allowed enum.
    findings_list = data["findings"]
    matches = [item for item in findings_list if item.get("id") == source_id]
    statuses = [m.get("status") for m in matches]

    # Negative evidence dominates every freshness / completeness consideration —
    # but only now that the envelope is trusted.
    if "must-fix" in statuses:
        detail = next(
            (m.get("detail") for m in matches
             if m.get("status") == "must-fix" and m.get("detail")),
            None,
        )
        return _mk_finding(
            target_id, status="must-fix",
            detail=str(detail) if detail else
            f"specs/{filename} reports {source_id} must-fix (executed evidence failed).")

    # A manifest written before a newer finding existed keeps its negative
    # evidence (above) but cannot prove readiness under the current rules.
    if _gap_is_legacy_leg(data, filename):
        return _mk_finding(
            target_id, status="not-verified",
            detail=(f"specs/{filename} predates "
                    + ", ".join(sorted(_GAP_LEG_LEGACY_OPTIONAL_IDS[filename]))
                    + " and the current checks; re-run the producing leg."))

    # An aborted run can never certify readiness.
    if data.get("status") == "aborted":
        return _mk_finding(
            target_id, status="must-fix",
            detail=f"specs/{filename} records an aborted run.")

    # Partial or stale envelope cannot propagate a pass.
    if data.get("status") != "complete" or not data.get("_fresh"):
        return _mk_finding(
            target_id, status="not-verified",
            detail=f"specs/{filename} is partial or stale.")

    # From here the envelope is trusted, fresh + complete, with exactly one
    # match for source_id.
    status = statuses[0]
    if status not in _GAP_READY_STATUSES:
        # A source `not-verified` stays not-verified — it cannot prove readiness.
        return _mk_finding(
            target_id, status="not-verified",
            detail=f"specs/{filename} {source_id} status {status!r} cannot prove readiness.")
    return _mk_finding(target_id, status=status,
                       detail=str(matches[0].get("detail", "")))


def _check_gap_leg_manifests(ctx: RepoContext) -> list[Finding]:
    """Return all 15 live-leg gap findings (INT/GRD/LOAD/UPG), exactly once each,
    ordered INT -> GRD -> LOAD -> UPG."""
    return [
        _leg_finding(ctx, filename=filename, source_id=fid, target_id=fid)
        for fid, filename in GAP_LEG_SOURCE.items()
    ]


def _gap_findings_for_pillar(ctx: RepoContext, pillar: str) -> list[Finding]:
    """Subset of the live-leg gap findings that belong to *pillar* (reads only
    the manifests those findings source from)."""
    return [
        _leg_finding(ctx, filename=filename, source_id=fid, target_id=fid)
        for fid, filename in GAP_LEG_SOURCE.items()
        if FINDING_CATALOG[fid]["pillar"] == pillar
    ]


# ---------------------------------------------------------------------------
# Governed-actions aggregate evidence (Task 13)
# ---------------------------------------------------------------------------
#
# `threadlight-governed-actions` owns the detailed consequential-action
# assessment. It enumerates the action inventory, walks every mediation path,
# probes enforcement, checks approval binding and payload-free outputs, verifies
# pin integrity, and audits the GitHub Copilot change plane — 18 child findings
# in all. production-ready is a CONSUMER of that work and nothing more:
#
#   * it NEVER re-runs a governed-actions probe or imports the assessor;
#   * it NEVER copies the 18 child ids into its own detailed catalog;
#   * it surfaces exactly THREE aggregate findings, one per affected pillar.
#
#       AGT-007  agent-governance  runtime          (ACT/MED/ENF/PIN/OPS)
#       HITL-008 hitl-audit        approval-output  (APR/OUT/AUD)
#       SUP-014  supply-chain      change           (GHCP/OPS)
#
# OPS-001 (operational alerting for governed actions) is the single child owned
# by two aggregates: it is a `both`-plane finding that bears on the runtime
# governance story AND on the change plane, so it fans out to AGT-007 and
# SUP-014. Every other child maps to exactly one owner.
#
# TRUST MODEL. The manifest is untrusted input sitting in the target repository.
# It is a conformance record produced by a sibling skill, NOT a certification,
# and production-ready treats it accordingly: before a single child status is
# believed, the consumer independently re-derives everything it can from the
# repository in front of it (stdlib-only — the producer's own validator lives on
# the untrusted side of this boundary and is deliberately not imported).
# Anything short of a complete match makes every applicable aggregate
# `not-verified` — never a scoring `pass`, and never a gate-tripping `must-fix`
# manufactured from evidence we could not stand behind.

_GOVERNED_ACTIONS_MANIFEST_RELPATH = ("tests", "governed-actions-manifest.json")
_GOVERNED_ACTIONS_SCHEMA = "threadlight-governed-actions-manifest/v1"
_GOVERNED_ACTIONS_EVIDENCE_CONTRACT = "governance-ledger/v2"
_GOVERNED_ACTIONS_PERSISTED_PROBES = {
    "approval-anti-replay": ("APR-001", {"approval-ledger-records", "approval-binding-digest"}),
    "output-mediation": ("OUT-001", {"output-ledger-records"}),
    "payload-free-audit": ("AUD-001", {"audit-ledger-records", "probe-audit-record"}),
}
_GOVERNED_ACTIONS_ASSESSOR_NAME = "threadlight-governed-actions"

# Pinned, NOT a floor. A newer assessor may change what a child status means, so
# an unreviewed future version buys no trust here; it degrades to not-verified
# until this consumer is deliberately updated alongside it.
_GOVERNED_ACTIONS_SUPPORTED_ASSESSOR_VERSIONS = frozenset({"0.1.0", "2.0.0"})

# Design-phase evidence describes an intent, not a deployable system, so it can
# never stand behind a readiness claim.
_GOVERNED_ACTIONS_TRUSTED_PHASES = frozenset({"pre-deploy", "post-deploy"})

_GOVERNED_ACTIONS_STATUS_ENUM = frozenset(
    {"pass", "must-fix", "should-fix", "not-verified", "not-applicable"}
)
_GOVERNED_ACTIONS_PLANE_ENUM = frozenset({"runtime", "change", "both"})
_GOVERNED_ACTIONS_VERDICT_ENUM = frozenset({"governed", "partial", "ungoverned"})

# Worst-first. An aggregate takes the worst status among the children it owns.
_GOVERNED_ACTIONS_PRECEDENCE = (
    "must-fix", "not-verified", "should-fix", "pass", "not-applicable",
)

# The aggregate contract: {aggregate id: (domain, owned child finding ids)}.
GOVERNED_ACTIONS_AGGREGATES: dict[str, tuple[str, frozenset[str]]] = {
    "AGT-007": ("runtime", frozenset({
        "ACT-001", "ACT-002", "MED-001", "MED-002", "MED-003",
        "ENF-001", "ENF-002", "PIN-001", "OPS-001",
    })),
    "HITL-008": ("approval-output", frozenset({
        "APR-001", "OUT-001", "AUD-001",
    })),
    "SUP-014": ("change", frozenset({
        "GHCP-001", "GHCP-002", "GHCP-003",
        "GHCP-004", "GHCP-005", "GHCP-006", "OPS-001",
    })),
}
_GOVERNED_ACTIONS_AGGREGATE_ORDER = ("AGT-007", "HITL-008", "SUP-014")
_GOVERNED_ACTIONS_CHILD_IDS = frozenset().union(
    *(children for _domain, children in GOVERNED_ACTIONS_AGGREGATES.values())
)

# Exact top-level shape (`additionalProperties: false` on the producer side).
# Keys prefixed `_` are this consumer's own observations and are exempt.
_GOVERNED_ACTIONS_TOP_LEVEL_KEYS = frozenset({
    "schema", "assessor", "phase", "captured_at", "source", "pins",
    "policy_hashes", "action_inventory", "mediation_paths", "conformance",
    "change_plane", "findings", "evidence", "freshness", "residual_risks",
    "summary", "evidence_contract",
})
_GOVERNED_ACTIONS_FINDING_KEYS = frozenset({
    "finding_id", "status", "phase", "plane", "reason_code", "summary",
    "details", "affected_actions", "affected_paths", "evidence_refs",
    "remediation_ids", "residual_risk_ref",
})
_GOVERNED_ACTIONS_EVIDENCE_KEYS = frozenset({
    "evidence_id", "kind", "source", "sha256", "collected_at",
    "freshness_seconds", "live_verified", "phase", "repository",
    "source_commit", "target_environment", "policy_set_sha256",
})
_GOVERNED_ACTIONS_PROBE_KEYS = frozenset({
    "probe_id", "action_id", "path_id", "mode", "status", "reason_code",
    "expected_sha256", "observed_sha256", "evidence_refs",
})
_GOVERNED_ACTIONS_EXECUTION_MODES = frozenset({
    "interactive", "batch", "background", "subagent", "direct-tool",
    "provider-hosted-tool",
})
_GOVERNED_ACTIONS_SUMMARY_BUCKETS = (
    ("pass", "pass"), ("must_fix", "must-fix"), ("should_fix", "should-fix"),
    ("not_verified", "not-verified"), ("not_applicable", "not-applicable"),
)
_GOVERNED_ACTIONS_COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
_GOVERNED_ACTIONS_DEPLOYMENT_KEYS = frozenset({
    "agent_name", "agent_version", "image_digest", "policy_digest",
    "environment", "subscription", "resource_group",
})


def _governed_actions_valid_deployment(target: object) -> bool:
    return (
        isinstance(target, dict)
        and set(target) == _GOVERNED_ACTIONS_DEPLOYMENT_KEYS
        and all(isinstance(value, str) and value.strip() for value in target.values())
        and all(re.fullmatch(r"sha256:[0-9a-f]{64}", target[key])
                for key in ("image_digest", "policy_digest"))
        and target["environment"] == "staging"
        and "prod" not in target["resource_group"].lower()
    )


def _governed_actions_worst(statuses: Iterable[str]) -> str:
    """Worst status by `_GOVERNED_ACTIONS_PRECEDENCE`.

    An aggregate whose owned children are all absent from an otherwise trusted
    manifest resolves to `pass`: the assessor validated the pilot and raised
    nothing in that domain. Absence of a finding in a VERIFIED manifest is a
    clean result; absence of a verifiable manifest is handled far earlier and
    never reaches here.
    """
    present = set(statuses)
    for status in _GOVERNED_ACTIONS_PRECEDENCE:
        if status in present:
            return status
    return "pass"


def _governed_actions_sha256_file(path: Path) -> str | None:
    try:
        return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
    except (OSError, ValueError):
        return None


def _governed_actions_policy_set_sha256(entries: Iterable[Mapping[str, Any]]) -> str:
    """Canonical digest over a policy set — byte-identical to the producer's.

    Entries are reduced to `{path, sha256}`, de-duplicated, sorted by path, then
    serialised as compact canonical JSON. Recomputing it here is the whole point
    of the binding check: evidence that names a different policy set than the one
    on disk right now is evidence about a different repository state.
    """
    unique = {
        (str(entry["path"]), str(entry["sha256"]))
        for entry in entries
    }
    payload = [
        {"path": path, "sha256": digest}
        for path, digest in sorted(unique, key=lambda item: item[0])
    ]
    canonical = json.dumps(
        payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
    return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _governed_actions_normalize_repo(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    slug = value.strip().strip("/")
    if slug.lower().endswith(".git"):
        slug = slug[:-4]
    return slug.lower() or None


def _governed_actions_head_commit(root: Path) -> str:
    """Resolved HEAD of the target repository, or "" when it cannot be read."""
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "HEAD"],
            capture_output=True, text=True, timeout=5,
        )
    except Exception:
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def load_governed_actions_manifest(root: Path) -> dict[str, object] | None:
    """Parse `tests/governed-actions-manifest.json` under *root*.

    Returns the parsed object with a single extra key, `_observed`, carrying
    what production-ready itself can see about the target repository (its
    resolved `owner/repo`, the selected azd environment, and the root path so
    policy hashes can be recomputed at validation time). Returns ``None`` when
    the manifest is absent, unreadable, not JSON, or not a JSON object.

    Parsing only — nothing here is trusted. Never raises.
    """
    path = root.joinpath(*_GOVERNED_ACTIONS_MANIFEST_RELPATH)
    try:
        raw = _read_text(path)
    except UnicodeDecodeError:
        return None
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    try:
        azd_env = _load_azd_env(root)
    except OSError:
        azd_env = {}
    data["_observed"] = {
        "root": str(root),
        "repository": _detect_repo_full_name(str(root)),
        "target_environment": (azd_env.get("AZURE_ENV_NAME") or "").strip() or None,
        "deployed_target": {
            key: azd_env.get(env_key)
            for key, env_key in {
                "agent_name": "AGENT_NAME", "agent_version": "AGENT_VERSION",
                "image_digest": "IMAGE_DIGEST", "policy_digest": "POLICY_DIGEST",
                "environment": "AZURE_ENV_NAME", "subscription": "AZURE_SUBSCRIPTION_ID",
                "resource_group": "AZURE_RESOURCE_GROUP",
            }.items()
        },
    }
    return data


def _validate_governed_actions_manifest(
    manifest: Mapping[str, Any], source_commit: str, now: datetime
) -> str | None:
    """Re-derive the manifest's claims from the repository in front of us.

    Returns ``None`` when the manifest may be trusted, otherwise a short,
    payload-free reason string. A non-``None`` reason means EVERY aggregate is
    reported `not-verified` — the manifest's own `summary.verdict` is never a
    substitute for these checks.
    """
    observed = manifest.get("_observed")
    if not isinstance(observed, dict):
        return "manifest was not loaded through load_governed_actions_manifest"

    if any(not isinstance(key, str) for key in manifest):
        return "manifest contains a non-string top-level key"
    declared = {key for key in manifest if not key.startswith("_")}
    missing = sorted(_GOVERNED_ACTIONS_TOP_LEVEL_KEYS - declared)
    if missing:
        return "missing required key(s): " + ", ".join(missing)
    if declared - _GOVERNED_ACTIONS_TOP_LEVEL_KEYS - {"deployed_target", "native_local"}:
        return "manifest contains unsupported top-level key(s)"
    deployment = manifest.get("deployed_target")
    if "deployed_target" in manifest and not _governed_actions_valid_deployment(deployment):
        return "manifest deployment binding is malformed or not staging"

    if manifest["schema"] != _GOVERNED_ACTIONS_SCHEMA:
        return f"schema is not {_GOVERNED_ACTIONS_SCHEMA!r}"
    if manifest["evidence_contract"] != _GOVERNED_ACTIONS_EVIDENCE_CONTRACT:
        return "unsupported governance evidence contract; re-run threadlight-governed-actions"

    assessor = manifest["assessor"]
    if not isinstance(assessor, dict):
        return "assessor must be an object"
    if assessor.get("name") != _GOVERNED_ACTIONS_ASSESSOR_NAME:
        return "assessor.name is not the governed-actions assessor"
    version = assessor.get("version")
    if not isinstance(version, str) or version not in _GOVERNED_ACTIONS_SUPPORTED_ASSESSOR_VERSIONS:
        return f"assessor.version {version!r} is not a supported assessor version"
    if not isinstance(assessor.get("adapter"), str) or not assessor["adapter"]:
        return "assessor.adapter must be a non-empty string"

    phase = manifest["phase"]
    if not isinstance(phase, str) or phase not in _GOVERNED_ACTIONS_TRUSTED_PHASES:
        return f"phase {phase!r} cannot stand behind a readiness claim"

    captured_at = _parse_rfc3339_datetime(manifest["captured_at"])
    if captured_at is None:
        return "captured_at must be an RFC3339 timestamp with a timezone"

    # ---- source identity ---------------------------------------------------
    source = manifest["source"]
    if not isinstance(source, dict) or set(source) != {"repository", "commit", "dirty"}:
        return "source must declare exactly repository, commit and dirty"
    if source["dirty"] is not False:
        return "source.dirty is true: the assessment ran against uncommitted state"
    manifest_commit = source["commit"]
    if not isinstance(manifest_commit, str) or not _GOVERNED_ACTIONS_COMMIT_RE.match(
        manifest_commit
    ):
        return "source.commit must be a 40-character lowercase hex commit"
    if not isinstance(source_commit, str) or not source_commit.strip():
        return "the target repository commit could not be determined"
    if source_commit.strip().lower() != manifest_commit:
        return "source.commit does not match the commit under assessment"
    manifest_repo = _governed_actions_normalize_repo(source["repository"])
    if manifest_repo is None:
        return "source.repository must be a non-empty string"
    observed_repo = _governed_actions_normalize_repo(observed.get("repository"))
    if observed_repo is None:
        return "the target repository could not be identified"
    if observed_repo != manifest_repo:
        return "source.repository does not match the repository under assessment"

    # ---- policy hashes recomputed from disk --------------------------------
    policy_hashes = manifest["policy_hashes"]
    if not isinstance(policy_hashes, list) or not policy_hashes:
        return "policy_hashes must be a non-empty array"
    root = Path(str(observed.get("root") or "."))
    for entry in policy_hashes:
        if not isinstance(entry, dict) or set(entry) != {"path", "sha256"}:
            return "policy_hashes entries must declare exactly path and sha256"
        rel = entry["path"]
        if not isinstance(rel, str) or not rel or rel.startswith("/") or ".." in (
            Path(rel).parts
        ):
            return "policy_hashes contains an unusable path"
        actual = _governed_actions_sha256_file(root / rel)
        if actual is None:
            return f"policy file {rel!r} is missing from the repository"
        if actual != entry["sha256"]:
            return f"policy file {rel!r} has changed since the assessment"
    policy_set_sha256 = _governed_actions_policy_set_sha256(policy_hashes)

    # ---- freshness ---------------------------------------------------------
    freshness = manifest["freshness"]
    if not isinstance(freshness, dict) or set(freshness) != {
        "status", "valid_for_hours", "oldest_source_at", "expires_at"
    }:
        return "freshness must declare exactly status, valid_for_hours, oldest_source_at and expires_at"
    if freshness["status"] != "fresh":
        return f"freshness.status is {freshness['status']!r}"
    valid_for_hours = freshness["valid_for_hours"]
    if not _gap_is_draft7_integer(valid_for_hours) or int(valid_for_hours) < 1:
        return "freshness.valid_for_hours must be a positive integer"
    if int(valid_for_hours) > _GAP_MAX_VALID_FOR_HOURS:
        return "freshness.valid_for_hours exceeds the maximum validity window"
    oldest_source_at = _parse_rfc3339_datetime(freshness["oldest_source_at"])
    expires_at = _parse_rfc3339_datetime(freshness["expires_at"])
    if oldest_source_at is None or expires_at is None:
        return "freshness timestamps must be RFC3339 with a timezone"
    if oldest_source_at > captured_at:
        return "freshness.oldest_source_at post-dates captured_at"
    # The producer anchors expiry to the OLDEST relied-upon evidence instant
    # (render._freshness_from_pairs), never to its own capture instant: evidence
    # is always collected before the manifest is rendered, so re-deriving this
    # from captured_at would reject every genuine artefact.
    if expires_at != oldest_source_at + timedelta(hours=int(valid_for_hours)):
        return "freshness.expires_at does not match oldest_source_at + valid_for_hours"
    if captured_at > expires_at:
        return "freshness.status is 'fresh' but captured_at post-dates expires_at"
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now = now.astimezone(timezone.utc)
    if now < captured_at:
        return "captured_at is in the future"
    if now > expires_at:
        return "the assessment has expired; re-run threadlight-governed-actions"

    # ---- evidence ----------------------------------------------------------
    evidence = manifest["evidence"]
    if not isinstance(evidence, list) or not evidence:
        return "evidence must be a non-empty array"
    by_id: dict[str, Mapping[str, Any]] = {}
    for entry in evidence:
        if not isinstance(entry, dict) or set(entry) - {"deployed_target"} != _GOVERNED_ACTIONS_EVIDENCE_KEYS:
            return "evidence entries do not match the evidence contract"
        evidence_id = entry["evidence_id"]
        if not isinstance(evidence_id, str) or not evidence_id:
            return "evidence_id must be a non-empty string"
        if evidence_id in by_id:
            return "evidence contains a duplicate evidence_id"
        by_id[evidence_id] = entry

    # ---- findings ----------------------------------------------------------
    findings = manifest["findings"]
    if not isinstance(findings, list):
        return "findings must be an array"
    referenced: set[str] = set()
    mediation_paths = manifest["mediation_paths"]
    if not isinstance(mediation_paths, list):
        return "mediation_paths must be an array"
    path_modes: dict[str, str] = {}
    for path in mediation_paths:
        if not isinstance(path, dict):
            return "mediation_paths entries must be objects"
        path_id = path.get("path_id")
        path_mode = path.get("mode")
        if (
            not isinstance(path_id, str)
            or not path_id
            or not isinstance(path_mode, str)
            or path_mode not in _GOVERNED_ACTIONS_EXECUTION_MODES
            or path_id in path_modes
        ):
            return "mediation_paths has malformed or duplicate path identity"
        path_modes[path_id] = path_mode
        refs = path.get("evidence_refs")
        if not isinstance(refs, list) or any(not isinstance(ref, str) for ref in refs):
            return "mediation_paths has malformed evidence_refs"
        referenced.update(refs)
    phases_by_evidence: dict[str, set[str]] = {}
    observed_buckets: dict[str, list[str]] = {
        status: [] for _key, status in _GOVERNED_ACTIONS_SUMMARY_BUCKETS
    }
    for entry in findings:
        if not isinstance(entry, dict) or set(entry) != _GOVERNED_ACTIONS_FINDING_KEYS:
            return "findings entries do not match the finding contract"
        finding_id = entry["finding_id"]
        if not isinstance(finding_id, str) or finding_id not in _GOVERNED_ACTIONS_CHILD_IDS:
            return f"finding {finding_id!r} is not a known governed-actions finding"
        status = entry["status"]
        if not isinstance(status, str) or status not in _GOVERNED_ACTIONS_STATUS_ENUM:
            return f"finding {finding_id!r} carries an unknown status"
        phase = entry["phase"]
        if phase not in ("design", "pre-deploy", "post-deploy"):
            return f"finding {finding_id!r} carries an unknown phase"
        plane = entry["plane"]
        if not isinstance(plane, str) or plane not in _GOVERNED_ACTIONS_PLANE_ENUM:
            return f"finding {finding_id!r} carries an unknown plane"
        refs = entry["evidence_refs"]
        if not isinstance(refs, list) or any(not isinstance(r, str) for r in refs):
            return f"finding {finding_id!r} has malformed evidence_refs"
        referenced.update(refs)
        for ref in refs:
            phases_by_evidence.setdefault(ref, set()).add(phase)
        observed_buckets[status].append(finding_id)

    conformance = manifest["conformance"]
    if not isinstance(conformance, dict):
        return "conformance must be an object"
    probes = conformance.get("application_probes", [])
    if not isinstance(probes, list):
        return "conformance.application_probes must be an array"
    try:
        from skills._shared.native_local_evidence import validated_controls
        native_controls = validated_controls(
            manifest.get("native_local"), probes, evidence, source=source, phase=phase,
            captured_at=manifest["captured_at"], policy_hashes=policy_hashes, assessor=assessor, root=root)
    except (ValueError, TypeError, KeyError, OSError, RecursionError):
        return "native local evidence is malformed, incomplete, or mismatched"
    for probe in probes:
        if not isinstance(probe, dict) or set(probe) != _GOVERNED_ACTIONS_PROBE_KEYS:
            return "conformance.application_probes entries do not match the probe contract"
        path_id = probe["path_id"]
        mode = probe["mode"]
        if path_id is None:
            if mode is not None:
                return "non-path application probe must have null mode"
        elif (
            not isinstance(path_id, str)
            or path_id not in path_modes
            or not isinstance(mode, str)
            or mode != path_modes[path_id]
        ):
            return "path application probe mode does not match its mediation path"
        refs = probe.get("evidence_refs", [])
        if not isinstance(refs, list) or any(not isinstance(r, str) for r in refs):
            return "conformance.application_probes has malformed evidence_refs"
        referenced.update(refs)
        contract = _GOVERNED_ACTIONS_PERSISTED_PROBES.get(probe["probe_id"])
        if (contract and probe["status"] == "pass"
                and (probe["action_id"], probe["probe_id"]) not in native_controls):
            cited = [by_id[ref] for ref in refs if ref in by_id]
            if not contract[1] <= {entry["kind"] for entry in cited}:
                return "passing governance probe lacks required persisted-ledger evidence"
            for entry in cited:
                if entry["kind"].endswith("-ledger-records") and (
                    not isinstance(entry["sha256"], str)
                    or not re.fullmatch(r"sha256:[0-9a-f]{64}", entry["sha256"])
                    or entry["evidence_id"] != f"{entry['kind']}-{entry['sha256'][7:]}"
                    or not isinstance(entry["source"], str)
                    or not entry["source"].endswith("#assessment-isolated")
                    or not isinstance(entry["live_verified"], bool)
                ):
                    return "persisted governance ledger evidence contract mismatch"

    for probe_id, (finding_id, _kinds) in _GOVERNED_ACTIONS_PERSISTED_PROBES.items():
        family = [probe for probe in probes if probe["probe_id"] == probe_id]
        child_statuses = [f["status"] for f in findings if f["finding_id"] == finding_id]
        if not family and not any(status != "pass" for status in child_statuses):
            return "governance control has no probe evidence or explicit non-passing finding"
        if any(p["status"] != "pass" for p in family) and (
            not child_statuses
            or _GOVERNED_ACTIONS_PRECEDENCE.index(_governed_actions_worst(child_statuses))
            > _GOVERNED_ACTIONS_PRECEDENCE.index(_governed_actions_worst(p["status"] for p in family))
        ):
            return "governance findings omit a non-passing probe outcome"
        if probe_id == "approval-anti-replay":
            digest = lambda value: "sha256:" + hashlib.sha256(value.encode()).hexdigest()
            for action_id in {p["action_id"] for p in family}:
                if (action_id, probe_id) in native_controls:
                    continue
                sequence = [p for p in family if p["action_id"] == action_id]
                if not all(p["status"] == "pass" for p in sequence):
                    continue
                sequence_observations = [p["observed_sha256"] for p in sequence]
                ledger_ids = {
                    ref for p in sequence for ref in p["evidence_refs"]
                    if ref in by_id and by_id[ref]["kind"] == "approval-ledger-records"
                }
                if (
                    len(sequence) != 14 or len(ledger_ids) != 14
                    or sequence_observations.count(digest("approval_accepted")) != 2
                    or sequence_observations.count(digest("expired_rejected")) != 1
                    or sum(value in {digest("replay_rejected"), digest("binding_mismatch_rejected"),
                                     digest("reused_nonce_rejected")} for value in sequence_observations) != 11
                ):
                    return "approval evidence does not cover the complete ordered sequence contract"

    # ---- binding: only evidence actually relied upon -----------------------
    # Unreferenced evidence is inert context and is deliberately not policed —
    # exactly as the producer does it, so a conformant artefact is not rejected
    # by a rule stricter than the one it was built to.
    environments: set[str] = set()
    for ref in sorted(referenced):
        entry = by_id.get(ref)
        if entry is None:
            return "a finding or probe cites evidence that is not in the manifest"
        collected_at = _parse_rfc3339_datetime(entry["collected_at"])
        if collected_at is None:
            return "relied-upon evidence has no usable collected_at"
        if collected_at > captured_at:
            return "relied-upon evidence was collected after the assessment"
        if _governed_actions_normalize_repo(entry["repository"]) != manifest_repo:
            return "relied-upon evidence names a different repository"
        if entry["source_commit"] != manifest_commit:
            return "relied-upon evidence names a different commit"
        # Mirrors render._required_evidence_is_untrustworthy: an entry is bound
        # to the phase of the analysis that actually read it, so it must agree
        # with at least ONE of the findings citing it. Probe-only citations
        # carry no phase of their own and are deliberately left unchecked.
        citing_phases = phases_by_evidence.get(ref, set())
        if not isinstance(entry["phase"], str):
            return "relied-upon evidence carries a malformed phase"
        if citing_phases and entry["phase"] not in citing_phases:
            return "relied-upon evidence disagrees with every finding that cites it"
        # policy_set_sha256 is nullable in the schema, and the producer only
        # compares it when a value is actually asserted.
        if (
            entry["policy_set_sha256"] is not None
            and entry["policy_set_sha256"] != policy_set_sha256
        ):
            return "relied-upon evidence binds to a different policy set"
        if "deployed_target" in entry and (
            not _governed_actions_valid_deployment(entry["deployed_target"])
            or entry["deployed_target"] != deployment
            or entry["target_environment"] != deployment["environment"]
        ):
            return "relied-upon evidence has a deployment binding mismatch"
        if entry["live_verified"]:
            if deployment is None or entry.get("deployed_target") != deployment:
                return "live evidence lacks an exact deployment binding"
            if str(entry["kind"]).startswith(("probe-", "path-", "approval-", "output-", "audit-ledger-")):
                return "local probe evidence cannot claim live deployment enforcement"
            if observed.get("deployed_target") != deployment:
                return "live evidence does not match the selected deployment"
        env = entry["target_environment"]
        if isinstance(env, str) and env.strip():
            environments.add(env.strip())
    if len(environments) > 1:
        return "relied-upon evidence spans more than one target environment"
    observed_env = observed.get("target_environment")
    if environments and isinstance(observed_env, str) and observed_env:
        if next(iter(environments)) != observed_env:
            return "relied-upon evidence targets a different environment than the selected one"

    # ---- summary agreement -------------------------------------------------
    summary = manifest["summary"]
    if not isinstance(summary, dict) or set(summary) != {
        "verdict", "pass", "must_fix", "should_fix", "not_verified", "not_applicable"
    }:
        return "summary does not match the summary contract"
    if not isinstance(summary["verdict"], str) or summary["verdict"] not in _GOVERNED_ACTIONS_VERDICT_ENUM:
        return "summary.verdict is not a known verdict"
    for key, status in _GOVERNED_ACTIONS_SUMMARY_BUCKETS:
        bucket = summary[key]
        if not isinstance(bucket, list) or any(not isinstance(v, str) for v in bucket):
            return f"summary.{key} must be an array of finding ids"
        # Multiset comparison: duplicate ids are legal (per-path findings), so a
        # bucket that drops one of them is a real disagreement, not noise.
        if sorted(bucket) != sorted(observed_buckets[status]):
            return f"summary.{key} disagrees with the findings it summarises"
    return None


def aggregate_governed_actions(
    manifest: Mapping[str, object] | None, source_commit: str, now: datetime
) -> tuple[Finding, Finding, Finding]:
    """Roll a governed-actions manifest up into (AGT-007, HITL-008, SUP-014).

    The three aggregates are always returned, always in that order. When the
    manifest is absent or fails any part of `_validate_governed_actions_manifest`
    all three are `not-verified` carrying the reason — an untrusted manifest can
    neither certify readiness nor trip the hard go-live gate.

    When the manifest IS trusted, each aggregate takes the worst status among
    the child findings it owns (`must-fix` > `not-verified` > `should-fix` >
    `pass` > `not-applicable`). Child detail is summarised by id only; it is
    never restated as production-ready findings.
    """
    if manifest is None:
        reason = (
            "No governed-actions manifest at "
            + "/".join(_GOVERNED_ACTIONS_MANIFEST_RELPATH)
            + " — run threadlight-governed-actions to produce one."
        )
        return tuple(  # type: ignore[return-value]
            _not_verified(fid, reason) for fid in _GOVERNED_ACTIONS_AGGREGATE_ORDER
        )

    try:
        invalid = _validate_governed_actions_manifest(manifest, source_commit, now)
    except Exception as exc:  # untrusted input must never abort an assessment
        invalid = f"manifest is malformed ({type(exc).__name__})"
    if invalid is not None:
        reason = f"governed-actions manifest not trusted: {invalid}."
        return tuple(  # type: ignore[return-value]
            _not_verified(fid, reason) for fid in _GOVERNED_ACTIONS_AGGREGATE_ORDER
        )

    by_child: dict[str, list[str]] = {}
    for entry in manifest["findings"]:  # type: ignore[index]
        by_child.setdefault(entry["finding_id"], []).append(entry["status"])

    out: list[Finding] = []
    for fid in _GOVERNED_ACTIONS_AGGREGATE_ORDER:
        domain, children = GOVERNED_ACTIONS_AGGREGATES[fid]
        statuses = [s for child in children for s in by_child.get(child, [])]
        status = _governed_actions_worst(statuses)
        flagged = sorted(
            child for child in children
            if any(s != "pass" and s != "not-applicable"
                   for s in by_child.get(child, []))
        )
        if flagged:
            detail = (
                f"threadlight-governed-actions reports {status} for the {domain} "
                f"domain ({', '.join(flagged)}). See "
                + "/".join(_GOVERNED_ACTIONS_MANIFEST_RELPATH)
                + " for the detail; this is a conformance record, not a certification."
            )
        else:
            detail = (
                f"threadlight-governed-actions verified the {domain} domain with "
                f"no open findings (conformance record, not a certification)."
            )
        out.append(_mk_finding(fid, status=status, detail=detail))
    return tuple(out)  # type: ignore[return-value]


def _governed_actions_findings_for_pillar(
    ctx: RepoContext, pillar: str
) -> list[Finding]:
    """Subset of the three governed-actions aggregates belonging to *pillar*."""
    wanted = [
        fid for fid in _GOVERNED_ACTIONS_AGGREGATE_ORDER
        if FINDING_CATALOG[fid]["pillar"] == pillar
    ]
    if not wanted:
        return []
    manifest = load_governed_actions_manifest(ctx.root)
    aggregates = aggregate_governed_actions(
        manifest,
        _governed_actions_head_commit(ctx.root),
        datetime.now(timezone.utc),
    )
    by_id = {finding.id: finding for finding in aggregates}
    return [by_id[fid] for fid in wanted]



# ---------------------------------------------------------------------------
# Bicep ARM-graph parser (v0.3.0 — closes the smoking gun)
# ---------------------------------------------------------------------------
#
# Before v0.3.0 the production-ready skill answered most "does this Bicep
# declare X?" questions with `re.search()` over concatenated raw Bicep text.
# That was wrong: a comment line `// virtualNetworks should be used` was
# enough to make NET-001 pass. v0.3.0 routes those questions through
# `BicepGraph` instead.
#
# BicepGraph shells out to `az bicep build --file <main.bicep> --stdout` to
# compile each top-level Bicep file to ARM JSON, then recursively walks any
# `Microsoft.Resources/deployments` nodes (these are nested templates emitted
# by `module foo 'foo.bicep'` references) so module-defined resources are
# flattened into the same lookup table.
#
# The `bicep` CLI is a HARD dependency in v0.3.0. If `az bicep build` is
# missing or the compile fails, `BicepGraph.from_repo()` raises
# `PrerequisiteError` and `main()` exits with code 2 telling the operator to
# install the CLI with `az bicep install`. There is no silent fallback to the
# old regex-over-text approach — that was the bug.


class PrerequisiteError(RuntimeError):
    """Raised when a hard external prerequisite is missing.

    `main()` catches this, prints a remediation hint to stderr, and exits 2.
    """


def _as_dict(v: Any) -> dict:
    """Coerce a value to a dict, or ``{}`` if it is anything else.

    ARM sub-objects (e.g. ``properties``, ``properties.model``,
    ``properties.template``) can arrive as expression STRINGS — a parameter,
    variable, or copy-loop expression like
    ``"[parameters('deployments')[copyIndex()].model]"`` — instead of objects.
    Coercing non-dicts to ``{}`` keeps downstream ``.get(...)`` reads from
    crashing on a ``str`` when a value is only resolvable at deploy time.
    """
    return v if isinstance(v, dict) else {}



class _ArmUnknown(Exception):
    """An ARM expression whose value cannot be known before deployment."""


_UNKNOWN = object()
_ARM_TOKEN = re.compile(r"\s*(?:(?P<str>'(?:[^']|'')*')|(?P<num>-?\d+)|(?P<id>[A-Za-z_][A-Za-z0-9_]*)|(?P<p>[(),.\[\]]))")


class _ArmScope:
    """Parameter and variable values of one ARM template, for `condition`.

    Only the subset of ARM template functions that decides whether a resource
    is deployed is evaluated (parameters, variables, not/and/or, equals, empty,
    if, bool, true, false). Anything else is unknown, and a resource whose
    condition is unknown stays in the graph: the evaluator only removes what
    certainly will not be deployed.
    https://learn.microsoft.com/azure/azure-resource-manager/templates/conditional-resource-deployment
    """

    def __init__(self, template: dict, values: dict[str, Any] | None = None) -> None:
        self._defs = {str(k).lower(): v for k, v in _as_dict(template.get("parameters")).items()}
        self._vars = {str(k).lower(): v for k, v in _as_dict(template.get("variables")).items()}
        self._given = {str(k).lower(): v for k, v in (values or {}).items()}
        self._cache: dict[str, Any] = {}
        self._busy: set[str] = set()

    # -- values -----------------------------------------------------------
    def param(self, name: str) -> Any:
        key = name.lower()
        if key in self._cache:
            v = self._cache[key]
        elif key in self._busy:
            raise _ArmUnknown(name)
        else:
            self._busy.add(key)
            try:
                d = _as_dict(self._defs.get(key))
                if key in self._given:
                    v = self._given[key]
                    if not (v is _UNKNOWN):
                        v = self.value(v)
                elif "defaultValue" in d:
                    try:
                        v = self.value(d["defaultValue"])
                    except _ArmUnknown:
                        v = _UNKNOWN
                else:
                    v = _UNKNOWN
                v = self._coerce(v, str(d.get("type") or "").lower())
            finally:
                self._busy.discard(key)
            self._cache[key] = v
        if v is _UNKNOWN:
            raise _ArmUnknown(name)
        return v

    def variable(self, name: str) -> Any:
        key = name.lower()
        if key not in self._vars or key in self._busy:
            raise _ArmUnknown(name)
        self._busy.add(key)
        try:
            return self.value(self._vars[key])
        finally:
            self._busy.discard(key)

    @staticmethod
    def _coerce(v: Any, ptype: str) -> Any:
        if v is _UNKNOWN or not isinstance(v, str):
            return v
        if ptype == "bool":
            low = v.strip().lower()
            if low in ("true", "false"):
                return low == "true"
            return _UNKNOWN
        if ptype == "int":
            return int(v) if re.fullmatch(r"-?\d+", v.strip()) else _UNKNOWN
        return v

    def value(self, v: Any) -> Any:
        if isinstance(v, str) and v.startswith("[") and not v.startswith("[["):
            return self.expr(v[1:-1] if v.endswith("]") else v[1:])
        if isinstance(v, (dict, list)):
            raise _ArmUnknown("object")
        return v

    def condition(self, cond: Any) -> bool | None:
        """True / False when known, None when the condition is unknown."""
        try:
            v = self.value(cond)
        except _ArmUnknown:
            return None
        if isinstance(v, bool):
            return v
        if isinstance(v, str) and v.strip().lower() in ("true", "false"):
            return v.strip().lower() == "true"
        return None

    # -- expression parser ------------------------------------------------
    def expr(self, text: str) -> Any:
        toks: list[tuple[str, str]] = []
        pos = 0
        text = text.strip()
        while pos < len(text):
            m = _ARM_TOKEN.match(text, pos)
            if not m or m.end() == pos:
                raise _ArmUnknown(text)
            kind = m.lastgroup or ""
            toks.append((kind, m.group(kind)))
            pos = m.end()
        val, i = self._parse(toks, 0)
        if i != len(toks):
            raise _ArmUnknown(text)
        return val

    def _parse(self, toks: list[tuple[str, str]], i: int) -> tuple[Any, int]:
        if i >= len(toks):
            raise _ArmUnknown("eof")
        kind, tok = toks[i]
        if kind == "str":
            return tok[1:-1].replace("''", "'"), i + 1
        if kind == "num":
            return int(tok), i + 1
        if kind != "id" or i + 1 >= len(toks) or toks[i + 1] != ("p", "("):
            raise _ArmUnknown(tok)
        name = tok.lower()
        i += 2
        args: list[tuple[list[tuple[str, str]], int, int]] = []
        if toks[i:i + 1] == [("p", ")")]:
            i += 1
        else:
            while True:
                start = i
                i = self._skip(toks, i)
                args.append((toks, start, i))
                if i >= len(toks):
                    raise _ArmUnknown("eof")
                if toks[i] == ("p", ","):
                    i += 1
                    continue
                if toks[i] == ("p", ")"):
                    i += 1
                    break
                raise _ArmUnknown(toks[i][1])
        if i < len(toks) and toks[i] in (("p", "."), ("p", "[")):
            raise _ArmUnknown("member access")
        return self._call(name, args), i

    def _skip(self, toks: list[tuple[str, str]], i: int) -> int:
        """Index just past one argument expression (balanced parentheses)."""
        depth = 0
        while i < len(toks):
            tok = toks[i]
            if tok in (("p", "("), ("p", "[")):
                depth += 1
            elif tok in (("p", ")"), ("p", "]")):
                if depth == 0:
                    return i
                depth -= 1
            elif tok == ("p", ",") and depth == 0:
                return i
            i += 1
        return i

    def _arg(self, arg: tuple[list[tuple[str, str]], int, int]) -> Any:
        toks, start, end = arg
        val, i = self._parse(toks[start:end], 0)
        if i != end - start:
            raise _ArmUnknown("arg")
        return val

    def _bool(self, arg: tuple[list[tuple[str, str]], int, int]) -> bool:
        v = self._arg(arg)
        if not isinstance(v, bool):
            raise _ArmUnknown("bool")
        return v

    def _call(self, name: str, args: list) -> Any:
        if name == "parameters" and len(args) == 1:
            return self.param(str(self._arg(args[0])))
        if name == "variables" and len(args) == 1:
            return self.variable(str(self._arg(args[0])))
        if name in ("true", "false") and not args:
            return name == "true"
        if name == "not" and len(args) == 1:
            return not self._bool(args[0])
        if name in ("and", "or") and args:
            unknown = False
            for a in args:
                try:
                    b = self._bool(a)
                except _ArmUnknown:
                    unknown = True
                    continue
                if name == "and" and not b:
                    return False
                if name == "or" and b:
                    return True
            if unknown:
                raise _ArmUnknown(name)
            return name == "and"
        if name == "equals" and len(args) == 2:
            return self._arg(args[0]) == self._arg(args[1])
        if name == "empty" and len(args) == 1:
            return self._arg(args[0]) in ("", None)
        if name == "bool" and len(args) == 1:
            v = self._arg(args[0])
            if isinstance(v, bool):
                return v
            if isinstance(v, str) and v.lower() in ("true", "false"):
                return v.lower() == "true"
        if name == "if" and len(args) == 3:
            return self._arg(args[1]) if self._bool(args[0]) else self._arg(args[2])
        raise _ArmUnknown(name)


_AZD_SUBST = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?:=([^}]*))?\}")


def _azd_parameter_values(path: Path, azd_env: dict[str, str] | None) -> dict[str, Any]:
    """Literal values from an azd `main.parameters.json`, after `${VAR=default}`
    substitution. Without a loaded azd environment an env-backed value is unknown."""
    data = _read_json(path)
    params = _as_dict(data.get("parameters")) if isinstance(data, dict) else {}
    out: dict[str, Any] = {}
    for name, spec in params.items():
        if not isinstance(spec, dict) or "value" not in spec:
            out[name] = _UNKNOWN
            continue
        v = spec["value"]
        if isinstance(v, str) and _AZD_SUBST.search(v):
            if not azd_env:
                out[name] = _UNKNOWN
                continue
            v = _AZD_SUBST.sub(lambda m: azd_env.get(m.group(1), m.group(2) or ""), v)
        out[name] = v
    return out


class BicepGraph:
    """Compile-once ARM-graph view over a repo's Bicep files.

    Use `by_type("Microsoft.Network/virtualNetworks")` to list all resources
    of a given ARM type that are *actually declared* (resolved through
    modules) — not just mentioned in a comment.

    Attributes
    ----------
    resources : list[dict]
        Flat list of ARM resources (modules expanded). Each entry has at
        least `type`, `apiVersion`, `name`, `properties`.
    source_files : list[Path]
        Top-level main.bicep files that were compiled.
    """

    def __init__(self, resources: list[dict], source_files: list[Path],
                 excluded_by_condition: list[dict] | None = None) -> None:
        self.resources = resources
        self.source_files = source_files
        # Resources whose ARM `condition` is false for this deployment's
        # parameters: declared, but not deployed (B4, gap review 2026-12).
        self.excluded_by_condition = excluded_by_condition or []
        self._by_type: dict[str, list[dict]] = {}
        for r in resources:
            if not isinstance(r, dict):
                continue
            t = (r.get("type") or "").lower()
            if t:
                self._by_type.setdefault(t, []).append(r)

    @classmethod
    def from_repo(cls, root: Path, azd_env: dict[str, str] | None = None) -> "BicepGraph":
        # Pick top-level main.bicep files. Prefer the ones a typical
        # azd-style layout uses: infra/main.bicep, then any *.bicep at root
        # depth ≤ 2. We deliberately don't try to compile every module
        # individually — `az bicep build` on a main.bicep expands its
        # `module` references for us.
        candidates = sorted(
            list(_glob_repo(root, "infra/main.bicep"))
            + list(_glob_repo(root, "main.bicep"))
            + list(_glob_repo(root, "infra/**/main.bicep"))
        )
        # De-dup while preserving order.
        seen: set[Path] = set()
        mains: list[Path] = []
        for p in candidates:
            if p not in seen:
                seen.add(p)
                mains.append(p)
        if not mains:
            # No main.bicep at all — return an empty graph. Callers will see
            # 0 resources of every type and the existing checks will fail
            # with "no X declared", which is the correct outcome.
            return cls([], [])
        all_resources: list[dict] = []
        excluded: list[dict] = []
        first_error: str | None = None
        for main in mains:
            try:
                cp = subprocess.run(
                    ["az", "bicep", "build", "--file", str(main), "--stdout"],
                    capture_output=True, text=True, check=False, timeout=120,
                )
            except FileNotFoundError as e:
                raise PrerequisiteError(
                    "Azure CLI (`az`) not found on PATH — required to compile Bicep. "
                    "Install Azure CLI from https://learn.microsoft.com/cli/azure/install-azure-cli "
                    "and re-run."
                ) from e
            if cp.returncode != 0:
                stderr = (cp.stderr or "").lower()
                if "bicep cli not found" in stderr or "az bicep install" in stderr:
                    raise PrerequisiteError(
                        "Bicep CLI not installed. Run `az bicep install` and re-run "
                        "the production-readiness skill. v0.3.0 has a hard "
                        "dependency on the Bicep CLI — there is no regex fallback."
                    )
                # Compile error in the user's Bicep. Surface the first one
                # and keep going — we want to give them as much signal as
                # we can, but compile errors will cause empty resource
                # lists which will turn into must-fix findings downstream.
                if first_error is None:
                    first_error = f"{main}: {cp.stderr.strip()[:400]}"
                continue
            try:
                arm = json.loads(cp.stdout or "{}")
            except json.JSONDecodeError:
                continue
            params_file = main.with_name(main.stem + ".parameters.json")
            values = _azd_parameter_values(params_file, azd_env) if params_file.exists() else {}
            all_resources.extend(cls._walk(arm.get("resources") or [], _ArmScope(arm, values), excluded))
        if first_error and not all_resources:
            # All mains failed to compile and we have no resources at all.
            # That's a degenerate state — surface it so the operator knows
            # they have a broken Bicep build, not just a missing resource.
            raise PrerequisiteError(
                f"`az bicep build` failed on every top-level main.bicep. "
                f"Fix the Bicep build before running the production-readiness skill. "
                f"First error: {first_error}"
            )
        return cls(all_resources, mains, excluded)

    @staticmethod
    def _walk(resources: Any, scope: "_ArmScope | None" = None,
              excluded: list[dict] | None = None) -> list[dict]:
        out: list[dict] = []
        # ARM templates with languageVersion >= 2.0 (symbolic names) express
        # `resources` as a MAP {symbolicName: resourceObject}; classic ARM uses
        # a LIST. Normalise both to an iterable of resource objects.
        if isinstance(resources, dict):
            items: list = list(resources.values())
        elif isinstance(resources, list):
            items = resources
        else:
            return out
        for r in items:
            if not isinstance(r, dict):
                continue
            rtype = (r.get("type") or "").lower()
            if scope is not None and "condition" in r and scope.condition(r["condition"]) is False:
                if excluded is not None:
                    inner_types: list[str] = []
                    if rtype == "microsoft.resources/deployments":
                        tmpl = _as_dict(_as_dict(r.get("properties")).get("template"))
                        inner_types = sorted({(x.get("type") or "") for x in
                                              BicepGraph._walk(tmpl.get("resources") or [])})
                    excluded.append({"type": r.get("type") or "", "name": r.get("name") or "",
                                     "condition": r.get("condition"), "contains": inner_types})
                continue
            if rtype == "microsoft.resources/deployments":
                # Nested template — recurse into properties.template.resources
                # (itself a MAP under languageVersion 2.0).
                props = _as_dict(r.get("properties"))
                template = _as_dict(props.get("template"))
                nested = template.get("resources") or []
                inner = None
                if scope is not None:
                    inner_eval = _as_dict(props.get("expressionEvaluationOptions")).get("scope")
                    if str(inner_eval or "").lower() == "inner":
                        passed: dict[str, Any] = {}
                        for pname, pspec in _as_dict(props.get("parameters")).items():
                            try:
                                passed[pname] = scope.value(_as_dict(pspec)["value"])
                            except (_ArmUnknown, KeyError):
                                passed[pname] = _UNKNOWN
                        inner = _ArmScope(template, passed)
                    else:
                        inner = scope
                out.extend(BicepGraph._walk(nested, inner, excluded))
            else:
                out.append(r)
                # Some resources nest children inline (list or, under
                # languageVersion 2.0, a map).
                kids = r.get("resources")
                if isinstance(kids, (list, dict)):
                    out.extend(BicepGraph._walk(kids, scope, excluded))
        return out

    def by_type(self, arm_type: str) -> list[dict]:
        return list(self._by_type.get(arm_type.lower(), []))

    def has_type(self, arm_type: str) -> bool:
        return bool(self._by_type.get(arm_type.lower()))

    def count(self, arm_type: str) -> int:
        return len(self._by_type.get(arm_type.lower(), []))

    def property_values(self, arm_type: str, dotted_path: str) -> list[Any]:
        """Return a flat list of values found at `dotted_path` across every
        resource of `arm_type`. Missing keys are skipped, not coerced to None.
        """
        out: list[Any] = []
        for r in self.by_type(arm_type):
            v: Any = r
            ok = True
            for part in dotted_path.split("."):
                if isinstance(v, dict) and part in v:
                    v = v[part]
                else:
                    ok = False
                    break
            if ok:
                out.append(v)
        return out


# ---------------------------------------------------------------------------
# Static repo analysis (pure file scanning - no Azure calls)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AssessmentTargetScope:
    subscription_id: str | None
    resource_group: str | None
    subscription_source: str
    resource_group_source: str


def _load_azd_env(root: Path) -> dict[str, str]:
    """Values of the azd environment the project deploys with.

    `.azure/config.json` `defaultEnvironment` names it; reading every
    `.azure/*/.env` let another environment's subscription win (B9). Without a
    default, all env files are merged as before.
    """
    env_path = root / ".azure"
    azd_env: dict[str, str] = {}
    config = _read_json(env_path / "config.json")
    default_env = config.get("defaultEnvironment") if isinstance(config, dict) else None
    if isinstance(default_env, str) and default_env and (env_path / default_env / ".env").is_file():
        envfiles = [env_path / default_env / ".env"]
    else:
        envfiles = sorted(env_path.rglob(".env")) if env_path.exists() else []
    if envfiles:
        for envfile in envfiles:
            for line in (_read_text(envfile) or "").splitlines():
                if "=" in line and not line.startswith("#"):
                    k, _, v = line.partition("=")
                    azd_env[k.strip()] = v.strip().strip('"')
    return azd_env


@dataclass
class RepoContext:
    root: Path
    bicep_files: list[Path]
    src_files: list[Path]
    test_files: list[Path]
    spec_text: str
    spec_12: dict[str, str | None]
    spec_11b: dict[str, Any]
    azure_yaml_text: str
    docs_text: str
    azd_env: dict[str, str]
    manifest: dict
    bicep_text: str = ""
    src_text: str = ""
    bicep_graph: BicepGraph | None = None
    resolved_posture: str = ""
    assessment_target_scope: AssessmentTargetScope | None = None
    mcp_sbom: dict | None = None
    agent_identity: dict | None = None

    @classmethod
    def from_repo(cls, root: Path, manifest: dict) -> "RepoContext":
        bicep = _glob_repo(root, "**/*.bicep")
        src = _glob_repo(root, "src/**/*.py", "src/**/*.ts", "src/**/*.js", "src/**/*.cs", "src/**/Dockerfile", "src/**/*.dockerfile")
        tests = _glob_repo(root, "tests/**/*.py", "tests/**/*.json", "evals/**/*")
        spec_text = _read_text(root / "specs" / "SPEC.md") or ""
        azure_yaml = _read_text(root / "azure.yaml") or ""
        docs_text = "\n\n".join(
            (_read_text(p) or "") for p in _glob_repo(root, "docs/**/*.md", "README.md")
        )
        bicep_text = "\n".join((_read_text(p) or "") for p in bicep)
        src_text = "\n".join((_read_text(p) or "") for p in src)
        azd_env = _load_azd_env(root)
        # BicepGraph: hard prerequisite in v0.3.0. May raise PrerequisiteError
        # which main() catches and surfaces with an install hint + exit 2.
        bicep_graph = BicepGraph.from_repo(root, azd_env) if bicep else BicepGraph([], [])
        return cls(
            root=root,
            bicep_files=bicep,
            src_files=src,
            test_files=tests,
            spec_text=spec_text,
            spec_12=_scan_spec_section_12(spec_text),
            spec_11b=_scan_spec_section_11b(spec_text),
            azure_yaml_text=azure_yaml,
            docs_text=docs_text,
            azd_env=azd_env,
            manifest=manifest,
            bicep_text=bicep_text,
            src_text=src_text,
            bicep_graph=bicep_graph,
        )


# ---- pillar 1: network-posture ---------------------------------------------

# NET-502: a mandatory model gateway is proven by a correlated trace (v6 item 9).
GATEWAY_TRACE_PATH = "evidence/gateway-trace.json"
GATEWAY_TRACE_SCHEMA = "threadlight-gateway-trace/v1"
_GATEWAY_COLLECTOR = ("python <threadlight-skills>/skills/threadlight-production-ready/scripts/"
                      "collect_gateway_trace.py --app <appi> --operation-id <trace id> --agent-role <role>")


def _gateway_mandatory(ctx) -> str | None:
    """Why the model path must go through a gateway, or None.

    SPEC § 11b ``governance_hub.required: yes`` with ``model_traffic_via_hub``
    not false (unknown counts as mandatory, as in threadlight-design), or a
    private-profile model gateway (``specs/deployment-posture.md``
    ``model_gateway`` / azd ``THREADLIGHT_MODEL_GATEWAY`` apim or external).
    """
    hub = getattr(ctx, "spec_11b", None) or {}
    if hub.get("governance_hub_required") is True and hub.get("model_traffic_via_hub") is not False:
        return "SPEC § 11b governance_hub.required with model traffic via the hub"
    posture = _read_text(Path(ctx.root) / "specs" / "deployment-posture.md") or ""
    declared = re.search(r"^model_gateway:\s*([\w-]+)", posture, re.M)
    env = (getattr(ctx, "azd_env", None) or {}).get("THREADLIGHT_MODEL_GATEWAY", "")
    for source, value in (("specs/deployment-posture.md model_gateway", declared.group(1) if declared else ""),
                          ("azd THREADLIGHT_MODEL_GATEWAY", env)):
        if value.lower() in ("apim", "external", "citadel"):
            return f"{source}: {value}"
    return None


def _net502_gateway_trace(ctx) -> Finding:
    """Correlated agent -> gateway -> model trace (evidence/gateway-trace.json) -> pass;
    mandatory gateway with the proof missing or uncorrelated -> must-fix; else not-verified."""
    mandatory = _gateway_mandatory(ctx)
    path = Path(ctx.root) / GATEWAY_TRACE_PATH
    data = None
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    except (OSError, ValueError):
        data = {}
    if data is None:
        reason = (f"no {GATEWAY_TRACE_PATH}: collect one correlated trace after deploy ({_GATEWAY_COLLECTOR})")
        return (_mk_finding("NET-502", status="must-fix", detail=f"Model gateway is mandatory ({mandatory}) but "
                            f"unproven: {reason}") if mandatory else _not_verified("NET-502", reason
                            + "; dispatch via references/remediation-recipes/NET-502.md"))
    op = str((data or {}).get("operation_id") or "")
    hops = [h for h in (data or {}).get("hops") or [] if isinstance(h, dict)]
    missing = [role for role in ("agent", "gateway", "model")
               if not any(h.get("role") == role and op and h.get("operation_id") == op for h in hops)]
    if (data or {}).get("schema") == GATEWAY_TRACE_SCHEMA and op and not missing:
        return _mk_finding("NET-502", status="pass",
                           detail=f"Correlated trace agent -> gateway -> model under operation {op} "
                                  f"({GATEWAY_TRACE_PATH}, {data.get('source', 'unknown source')}, "
                                  f"captured {data.get('captured_at', 'unknown')})")
    why = ("not a threadlight-gateway-trace/v1 file" if (data or {}).get("schema") != GATEWAY_TRACE_SCHEMA or not op
           else "no " + ", no ".join(missing) + f" hop under operation {op}")
    detail = (f"{GATEWAY_TRACE_PATH} does not prove the gateway path: {why}. Propagate W3C trace context from "
              f"the agent, set the gateway's Application Insights correlation protocol to W3C, then re-collect "
              f"({_GATEWAY_COLLECTOR})")
    if mandatory:
        return _mk_finding("NET-502", status="must-fix", detail=f"Model gateway is mandatory ({mandatory}); {detail}")
    return _not_verified("NET-502", detail)


def _check_network_static(ctx: RepoContext, resolved_posture: str) -> list[Finding]:
    out: list[Finding] = []
    bicep = ctx.bicep_text
    g = ctx.bicep_graph
    # NET-001: infra DECLARES a virtual network (graph-verified — comments don't count)
    vnets = g.by_type("Microsoft.Network/virtualNetworks") if g else []
    has_network = bool(vnets)
    out.append(_mk_finding("NET-001",
        status="pass" if has_network else "must-fix",
        detail=f"Bicep declares {len(vnets)} virtualNetworks resource(s)" if has_network
               else "No Microsoft.Network/virtualNetworks resource declared in compiled ARM (comments don't count)"))
    # NET-002: PE for Foundry account (graph-verified)
    pes = g.by_type("Microsoft.Network/privateEndpoints") if g else []
    has_pe = bool(pes)
    out.append(_mk_finding("NET-002",
        status="pass" if has_pe else "must-fix",
        detail=f"{len(pes)} privateEndpoints declared in compiled ARM" if has_pe
               else "No Microsoft.Network/privateEndpoints resource declared in compiled ARM"))
    # NET-003: publicNetworkAccess disabled on Foundry / AI accounts (graph-verified)
    cs_accounts = (g.by_type("Microsoft.CognitiveServices/accounts") if g else []) + \
                  (g.by_type("Microsoft.MachineLearningServices/workspaces") if g else [])
    pna_enabled_accts = [a for a in cs_accounts if (a.get("properties") or {}).get("publicNetworkAccess") == "Enabled"]
    pna_disabled_accts = [a for a in cs_accounts if (a.get("properties") or {}).get("publicNetworkAccess") == "Disabled"]
    if pna_enabled_accts:
        st, d = "must-fix", f"{len(pna_enabled_accts)}/{len(cs_accounts)} AI/Foundry accounts have publicNetworkAccess=Enabled — prod must be Disabled"
    elif pna_disabled_accts and len(pna_disabled_accts) == len(cs_accounts):
        st, d = "pass", f"All {len(cs_accounts)} AI/Foundry accounts have publicNetworkAccess=Disabled"
    elif cs_accounts:
        st, d = "should-fix", f"publicNetworkAccess not explicitly set on {len(cs_accounts) - len(pna_disabled_accts)}/{len(cs_accounts)} AI/Foundry accounts"
    elif resolved_posture in (POSTURE_CITADEL, POSTURE_STANDARD, POSTURE_AGT, POSTURE_HYBRID):
        # Posture demands an AI surface but none declared — escalate.
        st, d = "must-fix", f"Resolved posture is {resolved_posture} but no Microsoft.CognitiveServices/accounts or MachineLearningServices/workspaces declared in compiled ARM"
    else:
        st, d = "should-fix", "No AI/Foundry accounts declared in compiled ARM — cannot check publicNetworkAccess"
    out.append(_mk_finding("NET-003", status=st, detail=d))
    # NET-004: subnet delegation present (graph-verified — looks at subnet
    # `delegations` property on declared VNets, or presence of an ACA env /
    # serverFarms which require delegated subnets)
    has_delegation = False
    detail_extra = ""
    if g:
        for v in vnets:
            for sub in (v.get("properties") or {}).get("subnets") or []:
                if (sub.get("properties") or {}).get("delegations"):
                    has_delegation = True
                    detail_extra = f"subnet `{sub.get('name')}` has delegations"
                    break
            if has_delegation:
                break
        if not has_delegation and (g.has_type("Microsoft.App/managedEnvironments")
                                   or g.has_type("Microsoft.Web/serverfarms")):
            has_delegation = True
            detail_extra = "ACA managed env / App Service plan present (implies delegated subnet)"
    out.append(_mk_finding("NET-004",
        status="pass" if has_delegation else "should-fix",
        detail=f"Subnet delegation found: {detail_extra}" if has_delegation
               else "No subnet delegation found on any declared VNet (and no ACA env / App Service plan that would require one)"))
    # NET-502 is evidence-based (a file written after deploy), so it is read here
    # whenever the gateway is mandatory or a trace was collected; the live tier
    # then skips it.
    net502 = None
    if _gateway_mandatory(ctx) or (Path(ctx.root) / GATEWAY_TRACE_PATH).is_file():
        net502 = _net502_gateway_trace(ctx)
        out.append(net502)
    ctx.net502_from_evidence = net502 is not None
    # Citadel-specific are not-applicable when not Citadel
    if resolved_posture != POSTURE_CITADEL:
        for fid in ("NET-501", "NET-502", "NET-503"):
            if fid == "NET-502" and net502 is not None:
                continue
            out.append(_mk_finding(fid, status="not-applicable",
                detail=f"Resolved posture is {resolved_posture}; Citadel-spoke check skipped"))
    return out


def _check_network_live(ctx: RepoContext, tiers: dict[int, bool], resolved_posture: str,
                        sub: str | None, rg: str | None) -> tuple[list[Finding], list[EvidenceEntry]]:
    findings: list[Finding] = []
    evidence: list[EvidenceEntry] = []
    if not tiers.get(1) or not sub or not rg:
        findings.append(_not_verified("NET-101", "Tier 1 Reader not available or sub/RG unknown"))
        findings.append(_not_verified("NET-102", "Tier 1 Reader not available or sub/RG unknown"))
        findings.append(_not_verified("NET-103", "Tier 1 Reader not available or sub/RG unknown"))
    else:
        # NET-101 publicNetworkAccess on Foundry account
        data = _az_json("cognitiveservices", "account", "list", "--resource-group", rg, "--subscription", sub)
        if data is None:
            findings.append(_not_verified("NET-101", "az cognitiveservices account list failed"))
        else:
            bad = [a for a in data if (a.get("properties") or {}).get("publicNetworkAccess") == "Enabled"]
            ok = bool(data) and not bad
            evidence.append(EvidenceEntry(
                ref="E-NET-101", pillar="network-posture",
                description="Foundry/Cognitive accounts publicNetworkAccess",
                command=f"az cognitiveservices account list -g {rg}",
                scope=f"sub={sub} rg={rg}", tier=1, captured_at=_utc_now(),
                result="ok" if data else "missing",
                notes=f"{len(bad)} of {len(data)} accounts have publicNetworkAccess=Enabled" if data else "no accounts"))
            if not data:
                findings.append(_mk_finding("NET-101", status="should-fix",
                    detail="No Cognitive/Foundry accounts in target RG", evidence_refs=["E-NET-101"]))
            else:
                findings.append(_mk_finding("NET-101",
                    status="pass" if ok else "must-fix",
                    detail="All accounts have publicNetworkAccess=Disabled" if ok else f"{len(bad)} account(s) have publicNetworkAccess=Enabled",
                    evidence_refs=["E-NET-101"]))
        # NET-102 PE resources present and approved
        pe = _az_json("network", "private-endpoint", "list", "--resource-group", rg, "--subscription", sub)
        evidence.append(EvidenceEntry(
            ref="E-NET-102", pillar="network-posture",
            description="Private endpoints in target RG",
            command=f"az network private-endpoint list -g {rg}",
            scope=f"sub={sub} rg={rg}", tier=1, captured_at=_utc_now(),
            result="ok" if pe is not None else "error",
            notes=f"{len(pe) if isinstance(pe, list) else 0} PEs"))
        if pe is None:
            findings.append(_not_verified("NET-102", "private-endpoint list failed"))
        else:
            findings.append(_mk_finding("NET-102",
                status="pass" if pe else "must-fix",
                detail=f"{len(pe)} private endpoint(s) in target RG" if pe else "No private endpoints in target RG",
                evidence_refs=["E-NET-102"]))
        # NET-103 NSG flow logs - best-effort, skip if not available
        findings.append(_not_verified("NET-103", "NSG flow log probe not implemented in v1 — review manually"))
    # Citadel checks (tier 5)
    if resolved_posture == POSTURE_CITADEL:
        # NET-501 — v0.3.0 wired: look up the Citadel hub APIM in the RG
        # named by TL_CITADEL_HUB_RG and verify an Access Contract product
        # exists. NET-502 is reported not-verified with the sibling-skill recipe; NET-503 remains experimental.
        hub_rg = os.getenv("TL_CITADEL_HUB_RG")
        if not hub_rg:
            findings.append(_not_verified("NET-501",
                "TL_CITADEL_HUB_RG env var not set — cannot locate Citadel hub APIM. "
                "Set TL_CITADEL_HUB_RG=<hub_resource_group> and re-run (Tier 5)."))
        elif not tiers.get(5) or not sub:
            findings.append(_not_verified("NET-501",
                "Tier 5 APIM Service Reader unavailable for Citadel hub probe"))
        else:
            apim_list = _az_json("apim", "list", "--resource-group", hub_rg, "--subscription", sub)
            if apim_list is None:
                findings.append(_not_verified("NET-501",
                    f"`az apim list -g {hub_rg}` failed — verify hub RG name and APIM Service Reader role"))
            elif not apim_list:
                findings.append(_mk_finding("NET-501", status="must-fix",
                    detail=f"No APIM instance found in Citadel hub RG `{hub_rg}` — Access Contract cannot exist"))
            else:
                contract_found: list[str] = []
                for apim in apim_list:
                    apim_name = apim.get("name")
                    if not apim_name:
                        continue
                    products = _az_json("apim", "product", "list",
                                        "--resource-group", hub_rg,
                                        "--service-name", apim_name,
                                        "--subscription", sub) or []
                    for p in products:
                        pid = (p.get("name") or "").lower()
                        pdn = (p.get("displayName") or "").lower()
                        if "access-contract" in pid or "access contract" in pdn or pid.startswith("ac-"):
                            contract_found.append(f"{apim_name}/{p.get('name')}")
                evidence.append(EvidenceEntry(ref="E-NET-501", pillar="network-posture",
                    description="Citadel APIM Access Contract products",
                    command=f"az apim product list -g {hub_rg} --service-name <apim>",
                    scope=f"sub={sub} hub_rg={hub_rg}", tier=5, captured_at=_utc_now(),
                    result="ok", notes=f"{len(contract_found)} contract product(s) found"))
                if contract_found:
                    findings.append(_mk_finding("NET-501", status="pass",
                        detail=f"Citadel Access Contract(s) found: {contract_found}",
                        evidence_refs=["E-NET-501"]))
                else:
                    findings.append(_mk_finding("NET-501", status="must-fix",
                        detail=f"No Access Contract product found on any APIM in hub RG `{hub_rg}`",
                        evidence_refs=["E-NET-501"]))
        # Not run here, so not verified: a check that never executed is not a
        # must-fix (B5). The recipe dispatches the sibling skill that runs it.
        # A mandatory gateway or a collected trace was already judged from
        # evidence/gateway-trace.json by the static tier (v6 item 9).
        if not getattr(ctx, "net502_from_evidence", False):
            findings.append(_not_verified("NET-502",
                "Not run by production-ready: the Citadel-spoke connection check belongs to the "
                "`threadlight-citadel-spoke` sibling skill. Dispatch via the recipe at "
                "references/remediation-recipes/NET-502.md, and prove the model path with "
                "scripts/collect_gateway_trace.py (evidence/gateway-trace.json)."))
        findings.append(_not_verified("NET-503",
            "Tier 5 Citadel/APIM product-policy probe remains experimental (set --include-experimental to enable)"))
    return findings, evidence


# ---- pillar 2: agent-governance (AGT) --------------------------------------

# A canonical AGT policy file is the single document `agt lint-policy` would be
# pointed at. Schema-validity, version-pin and sensitive-action checks MUST read
# one canonical file — a cross-file merge lets a sibling (e.g. `policy.prod.yaml`)
# supply an anchor the real `policy.yaml` is missing and false-pass a hard gate.
_CANONICAL_POLICY_NAMES = ("policy.yaml", "agt-policy.yaml", "policy.yml")


def _canonical_policy_text(ctx: RepoContext) -> tuple[str, bool, str]:
    """Return (canonical_policy_text, canonical_present, merged_all_policy_text).

    ``canonical_policy_text`` is the text of the single canonical policy file
    (deterministic: first canonical-named file by sorted path). ``merged`` is
    every ``policy*.y*ml`` concatenated — only for OR-presence signals
    (OWASP/telemetry mentions), never for completeness checks.
    """
    pol_files = sorted(_glob_repo(ctx.root, "**/policy*.y*ml"), key=lambda p: str(p))
    canonical = next((p for p in pol_files if p.name in _CANONICAL_POLICY_NAMES), None)
    canon_text = (_read_text(canonical) or "") if canonical is not None else ""
    merged = ""
    for p in pol_files:
        merged += "\n" + (_read_text(p) or "")
    return canon_text, canonical is not None, merged


def _check_agt_static(ctx: RepoContext, agt_profile: str) -> list[Finding]:
    out: list[Finding] = []
    src = ctx.src_text
    repo = Path(__file__).resolve().parents[3]
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    try:
        from skills._shared.governance_readiness import assess
        target = {
            key: ctx.azd_env[env_key] for key, env_key in {
                "agent_id": "AGENT_NAME", "agent_version": "AGENT_VERSION",
                "image_digest": "IMAGE_DIGEST", "environment": "AZURE_ENV_NAME",
                "tenant": "AZURE_TENANT_ID", "subject": "AGENT_PRINCIPAL_ID",
                "client_id": "AGENT_CLIENT_ID",
            }.items() if ctx.azd_env.get(env_key)
        }
        scope = _assessment_target_scope_for_ctx(ctx)
        if scope.subscription_id:
            target["subscription"] = scope.subscription_id
        if scope.resource_group:
            target["resource_group"] = scope.resource_group
        assurance = assess(ctx.root, required_target=target)
    except ImportError:
        assurance = {"status": "not-verified", "reason": "Shared governance evidence validator unavailable."}
    if any((ctx.root / "specs" / name).exists() for name in (
        "governance-manifest.json", "govern-manifest.json", "governance-contract.json",
    )):
        return [
            _mk_finding("AGT-001", status=assurance["status"], detail=assurance["reason"]),
            *[_mk_finding(f"AGT-{number:03d}",
                          status="not-applicable" if assurance["status"] == "pass" else "not-verified",
                          detail="Legacy policy-marker check is not binding enforcement evidence.")
              for number in range(2, 7)],
        ]
    # ---- legacy heuristic path (no govern manifest) ----
    # Schema/pin checks read the CANONICAL policy file only; OR-presence signals
    # (OWASP, telemetry) may read the merged text.
    canon_text, has_policy, pol_text = _canonical_policy_text(ctx)
    # AGT-001 policy is schema-valid: top-level version + name + rules present
    # IN THE CANONICAL FILE (not merged across siblings)
    schema_valid = has_policy and bool(
        re.search(r"^version\s*:", canon_text, re.I | re.M)
        and re.search(r"^name\s*:", canon_text, re.I | re.M)
        and re.search(r"^rules\s*:", canon_text, re.I | re.M)
    )
    out.append(_mk_finding("AGT-001",
        status=assurance["status"], detail=assurance["reason"]))
    # AGT-002 policy artefact present
    out.append(_mk_finding("AGT-002",
        status="pass" if has_policy else "must-fix",
        detail="policy.yaml present" if has_policy else "No AGT policy.yaml file found"))
    # AGT-003 OWASP ASI verifier referenced
    has_owasp = bool(re.search(r"OWASP|ASI[- ]?2026|agent_security|asi[._-]verifier", src + "\n" + ctx.docs_text + "\n" + ctx.spec_text + "\n" + pol_text, re.I))
    out.append(_mk_finding("AGT-003",
        status="pass" if has_owasp else "should-fix",
        detail="OWASP ASI 2026 referenced" if has_owasp else "No OWASP ASI 2026 verifier reference found"))
    # AGT-004 policy ruleset versioned (semver) — in the CANONICAL file
    has_pin = bool(re.search(r"^version\s*:\s*['\"]?\d+\.\d+", canon_text, re.I | re.M))
    out.append(_mk_finding("AGT-004",
        status="pass" if has_pin else "should-fix",
        detail="AGT policy ruleset version pinned" if has_pin else "AGT policy has no pinned ruleset `version:` — risk of silent policy drift"))
    # AGT-005 governance gate runs in CI — require an actual toolkit invocation
    # (an `agt` verb or the composite action), ignoring commented-out lines, so
    # a bare `pip install agent-governance-toolkit` is not mistaken for a gate.
    wf_lines: list[str] = []
    for p in _glob_repo(ctx.root, ".github/workflows/*.yml", ".github/workflows/*.yaml"):
        for ln in (_read_text(p) or "").splitlines():
            if ln.lstrip().startswith("#"):
                continue
            wf_lines.append(ln)
    wf_text = "\n".join(wf_lines)
    ci_gate = bool(re.search(r"agt\s+(verify|lint-policy|test)\b|agent-governance-toolkit/action", wf_text, re.I))
    out.append(_mk_finding("AGT-005",
        status="pass" if ci_gate else "should-fix",
        detail="AGT governance gate runs in CI" if ci_gate else "No AGT governance gate (agt verify / lint-policy / test) in .github/workflows — CI cannot block a policy regression"))
    # AGT-006 telemetry sink
    has_telemetry = bool(re.search(r"telemetry|otel|opentelemetry|app[_ -]?insights", pol_text + src, re.I))
    out.append(_mk_finding("AGT-006",
        status="pass" if has_telemetry else "should-fix",
        detail="Telemetry sink wired" if has_telemetry else "No telemetry sink wired for AGT denials"))
    # Note unknown profile
    if agt_profile and agt_profile not in ("none", "auto", "v3_7", "v4_preview"):
        out.append(_not_verified("AGT-001", f"Unknown --agt-profile {agt_profile!r}; v4 migration considerations apply"))
    return out


def _check_agt_live(ctx: RepoContext, tiers: dict[int, bool], sub: str | None, rg: str | None) -> tuple[list[Finding], list[EvidenceEntry]]:
    findings: list[Finding] = []
    evidence: list[EvidenceEntry] = []
    if tiers.get(1) and sub and rg:
        # AGT-101 workload identity scoped
        ra = _az_json("role", "assignment", "list", "--resource-group", rg, "--subscription", sub)
        evidence.append(EvidenceEntry(ref="E-AGT-101", pillar="agent-governance",
            description="Role assignments on target RG", command=f"az role assignment list -g {rg}",
            scope=f"sub={sub} rg={rg}", tier=1, captured_at=_utc_now(),
            result="ok" if ra is not None else "error",
            notes=f"{len(ra) if isinstance(ra, list) else 0} assignments"))
        if ra is None:
            findings.append(_not_verified("AGT-101", "role assignment list failed"))
        else:
            broad = [a for a in ra if (a.get("roleDefinitionName") or "") in ("Owner", "Contributor")]
            findings.append(_mk_finding("AGT-101",
                status="should-fix" if broad else "pass",
                detail=f"{len(broad)} broad role assignment(s) found" if broad else "No Owner/Contributor on RG identities",
                evidence_refs=["E-AGT-101"]))
    else:
        findings.append(_not_verified("AGT-101", "Tier 1 Reader unavailable"))
    # AGT-102 needs LA query — not implemented in v1
    findings.append(_not_verified("AGT-102", "Tier 2 KQL probe for AGT denials not implemented in v1"))
    return findings, evidence


# ---- pillar 2: agent-governance — v4-preview deep checks --------------------
#
# All findings emitted by these functions are gated by _run_pillar to fire only
# when agt_profile == "v4_preview". They never emit when profile is v3_7, auto-
# resolved-to-v3_7, or none. See docs/superpowers/specs/2026-06-10-agt-v4-deep-checks-design.md
# for the recon evidence and design rationale.

# Grounded v4 detection regexes — anchored on verified upstream signals
# (microsoft/agent-governance-toolkit v4.1.0, CHANGELOG dated 2026-06-01).
V4_DIST_REGEX = re.compile(
    r"agent-governance-toolkit(?:-(?:core|runtime|sre|cli)|\[full\])",
    re.IGNORECASE,
)
V4_POLICY_REGEX = re.compile(
    r"^\s*agent_control_specification_version\s*:|^\s*intervention_points\s*:",
    re.MULTILINE,
)
V4_DYNAMIC_REGEX = re.compile(
    r"\btime_window\s*:|\bcost_per_window\s*:|\btoken_count_per_window\s*:|\bday_of_week\s*:|agent_os\.integrations",
)
V3_7_DIST_REGEX = re.compile(
    # legacy umbrella names; if any of these appear and none of V4_DIST then v4-001 fails
    r"\bagent[-_]governance[-_]toolkit\s*(?:[=@~^<>!]|$)|\bfoundry[-_]agt\s*(?:[=@~^<>!]|$)",
    re.IGNORECASE,
)

# Canonical v4 intervention point keys (from policy-engine canonical-all-interventions.yaml)
_V4_INTERVENTION_KEYS = (
    "agent_startup", "input", "pre_model_call", "post_model_call",
    "pre_tool_call", "post_tool_call", "output",
)

# Canonical v4 audit fields (from CHANGELOG line 34 "expanded audit fields")
_V4_AUDIT_FIELDS = (
    "arguments_hash", "approver_did", "policy_version", "issued_at", "completed_at",
)


def _v4_scoped_files(root: Path) -> dict[str, list[Path]]:
    """Return v4-detection-scoped file groups.

    Critical: this MUST NOT include docs/**, README.md, *.md, or specs/SPEC.md —
    docs prose mentioning v4 must not flip auto-detection to v4_preview.
    """
    deps = _glob_repo(root, "requirements*.txt", "pyproject.toml", "package.json")
    # also include nested per-service deps (e.g. src/agent/requirements.txt)
    deps += _glob_repo(root, "src/**/requirements*.txt", "src/**/pyproject.toml", "src/**/package.json")
    policies = _glob_repo(root, "**/policy*.y*ml", "**/policies/**/*.y*ml", "**/agt-policy*.y*ml")
    workflows = _glob_repo(root, ".github/workflows/*.yml", ".github/workflows/*.yaml")
    src_python = _glob_repo(root, "src/**/*.py")
    verifier_json = _glob_repo(root, "tests/**/verifier*.json", "tests/**/agt-verifier*.json", "docs/**/agt-verifier*.json")
    return {
        "deps": [p for p in deps if "node_modules" not in p.parts],
        "policies": policies,
        "workflows": workflows,
        "src_python": src_python,
        "verifier_json": verifier_json,
    }


def _v4_signal_present(files: list[Path], pattern: re.Pattern[str]) -> tuple[bool, list[Path]]:
    """Return (any-match, list-of-files-that-matched). Empty list when no files."""
    matched: list[Path] = []
    for p in files:
        text = _read_text(p) or ""
        if pattern.search(text):
            matched.append(p)
    return (bool(matched), matched)


def _check_agt_static_v4(ctx: RepoContext) -> list[Finding]:
    """v4-preview deep checks. Caller MUST gate this to agt_profile == 'v4_preview'."""
    out: list[Finding] = []
    scoped = _v4_scoped_files(ctx.root)

    # AGT-V4-001 — v4 distribution names declared in deps
    # Tri-state: not-applicable if no AGT deps at all; pass if v4 names found;
    # must-fix only if AGT IS declared but only via v3.7-shape names.
    v4_in_deps, v4_dep_files = _v4_signal_present(scoped["deps"], V4_DIST_REGEX)
    v37_in_deps, v37_dep_files = _v4_signal_present(scoped["deps"], V3_7_DIST_REGEX)
    if v4_in_deps:
        out.append(_mk_finding("AGT-V4-001",
            status="pass",
            detail=f"v4 distribution name(s) found in {len(v4_dep_files)} dependency file(s)"))
    elif v37_in_deps:
        out.append(_mk_finding("AGT-V4-001",
            status="must-fix",
            detail=("AGT declared in deps but only v3.7-shape names found "
                    "(`agent-governance-toolkit` umbrella or `foundry-agt`); "
                    "v4 requires one of `agent-governance-toolkit-{core,runtime,sre,cli}` or `[full]`")))
    else:
        out.append(_mk_finding("AGT-V4-001",
            status="not-applicable",
            detail="No AGT dependency declared in repo — v4 distribution check skipped"))

    # AGT-V4-002 — ACS schema markers present in policy YAML
    # Presence-of-key heuristic (NOT exact ACS version match — beta version string will churn).
    if not scoped["policies"]:
        out.append(_mk_finding("AGT-V4-002",
            status="not-applicable",
            detail="No policy YAML files found — ACS schema check skipped"))
    else:
        acs_present = False
        intervention_keys_found: set[str] = set()
        acs_version_seen: str | None = None
        for p in scoped["policies"]:
            text = _read_text(p) or ""
            if re.search(r"^\s*agent_control_specification_version\s*:", text, re.MULTILINE):
                acs_present = True
                m = re.search(r"^\s*agent_control_specification_version\s*:\s*['\"]?([^'\"\n#]+)", text, re.MULTILINE)
                if m and not acs_version_seen:
                    acs_version_seen = m.group(1).strip()
            if re.search(r"^\s*intervention_points\s*:", text, re.MULTILINE):
                acs_present = True
                for key in _V4_INTERVENTION_KEYS:
                    if re.search(rf"^\s+{re.escape(key)}\s*:", text, re.MULTILINE):
                        intervention_keys_found.add(key)
        if acs_present and intervention_keys_found:
            out.append(_mk_finding("AGT-V4-002",
                status="pass",
                detail=(f"ACS schema present (version={acs_version_seen or 'unspecified'}); "
                        f"intervention keys: {sorted(intervention_keys_found)}")))
        elif acs_present:
            out.append(_mk_finding("AGT-V4-002",
                status="should-fix",
                detail=("ACS version key present but no `intervention_points:` block detected — "
                        "policy may be partial-v4; add intervention_points")))
        else:
            out.append(_mk_finding("AGT-V4-002",
                status="should-fix",
                detail=(f"Policy YAML found ({len(scoped['policies'])} file(s)) but no ACS schema markers "
                        "(`agent_control_specification_version:` / `intervention_points:`); upgrade to v4 schema")))

    # AGT-V4-003 — informational only: dynamic policy conditions detected anywhere in scoped surface
    dyn_in_policies, dyn_policy_files = _v4_signal_present(scoped["policies"], V4_DYNAMIC_REGEX)
    dyn_in_src, dyn_src_files = _v4_signal_present(scoped["src_python"], V4_DYNAMIC_REGEX)
    if dyn_in_policies or dyn_in_src:
        out.append(_mk_finding("AGT-V4-003",
            status="pass",
            detail=(f"Dynamic policy conditions detected: "
                    f"{len(dyn_policy_files)} policy file(s), {len(dyn_src_files)} source file(s)")))
    else:
        out.append(_mk_finding("AGT-V4-003",
            status="not-applicable",
            detail="No dynamic policy conditions (time_window / cost_per_window / token_count_per_window) detected — informational"))

    # AGT-V4-006 — composite GitHub Action pinned via toolkit-version (tri-state)
    action_uses: list[Path] = []
    action_pinned: list[Path] = []
    action_unpinned: list[Path] = []
    action_use_re = re.compile(r"uses\s*:\s*microsoft/agent-governance-toolkit/action@", re.IGNORECASE)
    for p in scoped["workflows"]:
        text = _read_text(p) or ""
        if action_use_re.search(text):
            action_uses.append(p)
            # check for toolkit-version: input within ~30 lines after each `uses:` for the AGT action.
            # heuristic: split into "uses:" blocks and check each.
            blocks = re.split(r"(?=\s*-\s*name\s*:|^\s*-\s*uses\s*:|^\s*uses\s*:)", text, flags=re.MULTILINE)
            for blk in blocks:
                if action_use_re.search(blk):
                    if re.search(r"\btoolkit-version\s*:", blk):
                        action_pinned.append(p)
                    else:
                        action_unpinned.append(p)
                    break
    if not action_uses:
        out.append(_mk_finding("AGT-V4-006",
            status="not-applicable",
            detail="No use of `microsoft/agent-governance-toolkit/action` in workflows — pin check skipped"))
    elif action_unpinned:
        out.append(_mk_finding("AGT-V4-006",
            status="must-fix",
            detail=(f"AGT composite action used in {len(action_unpinned)} workflow(s) without `toolkit-version:` input; "
                    "v4 BREAKING_CHANGES.md makes this input required")))
    else:
        out.append(_mk_finding("AGT-V4-006",
            status="pass",
            detail=f"AGT composite action used in {len(action_pinned)} workflow(s), all pinned via toolkit-version"))

    # AGT-V4-007 — v4 audit fields present in committed verifier JSON
    # Tri-state: not-verified if no JSON exists; pass if ≥3 of 5 fields found; should-fix otherwise.
    if not scoped["verifier_json"]:
        out.append(_not_verified("AGT-V4-007",
            "No committed verifier JSON artefact found — v4 audit field check requires JSON output (markdown verifier reports not in scope)"))
    else:
        fields_found: set[str] = set()
        for p in scoped["verifier_json"]:
            text = _read_text(p) or ""
            for field_name in _V4_AUDIT_FIELDS:
                if re.search(rf'["\']?{re.escape(field_name)}["\']?\s*:', text):
                    fields_found.add(field_name)
        if len(fields_found) >= 3:
            out.append(_mk_finding("AGT-V4-007",
                status="pass",
                detail=f"v4 audit fields present in verifier JSON: {sorted(fields_found)}"))
        else:
            out.append(_mk_finding("AGT-V4-007",
                status="should-fix",
                detail=(f"Verifier JSON exists ({len(scoped['verifier_json'])} file(s)) but missing v4 audit fields; "
                        f"found only: {sorted(fields_found) or 'none'}; expected ≥3 of {list(_V4_AUDIT_FIELDS)}")))

    # NOTE: AGT-V4-004 (modernized PII regex) and AGT-V4-005 (first-party CLI integration packages)
    # were deferred to a follow-up PR per rubber-duck critique — see
    # docs/superpowers/specs/2026-06-10-agt-v4-deep-checks-design.md § "What was deferred".

    return out


def _check_agt_live_v4(
    ctx: RepoContext,
    tiers: dict[int, bool],
    sub: str | None,
    rg: str | None,
) -> tuple[list[Finding], list[EvidenceEntry]]:
    """v4-preview live deep checks. Caller MUST gate this to agt_profile == 'v4_preview'.

    v1 of v4 deep checks ships only AGT-V4-101 as a `not-verified` stub — symmetric
    to AGT-102 in the version-agnostic live check. The KQL probe over the `policy_version`
    field in App Insights denial events is left for a follow-up PR when a real v4
    pilot is available to test against.
    """
    findings: list[Finding] = []
    evidence: list[EvidenceEntry] = []
    findings.append(_not_verified(
        "AGT-V4-101",
        "Tier 2 KQL probe over v4 `policy_version` field in App Insights denial events not implemented in v1",
    ))
    return findings, evidence


# ---- pillar 3: identity-access ---------------------------------------------

SECRET_REGEX = re.compile(r"(?i)(client[_-]?secret|api[_-]?key|password|connection[_-]?string)\s*[:=]\s*['\"][^'\"]{8,}")
SAS_REGEX = re.compile(r"(?:sig=|sas[_-]?token\s*=)", re.I)


DECLARED_EXCEPTION_PREFIX = "threadlight-declared-exception:"


def _declared_exception_reason(description: Any) -> str | None:
    """Reason of a role assignment declared as an accepted exception (C2)."""
    if not isinstance(description, str):
        return None
    text = description.strip()
    if not text.lower().startswith(DECLARED_EXCEPTION_PREFIX):
        return None
    return text[len(DECLARED_EXCEPTION_PREFIX):].strip() or "(no reason given)"


def _spec_mcp_auth(spec: str) -> str | None:
    """SPEC § 11f `deployment_posture.overrides.mcp_auth` (`entra` |
    `network-only`), or None when absent or still a template placeholder."""
    sec = _spec_section(spec, "11f")
    m = re.search(r"^([ \t]*)overrides[ \t]*:[ \t]*\n((?:\1[ \t]+[^\n]*\n?|[ \t]*\n)*)", sec, re.M)
    if not m:
        return None
    mm = re.search(r"^[ \t]*mcp_auth[ \t]*:[ \t]*([^\n#]*)", m.group(2), re.M)
    if not mm:
        return None
    value = mm.group(1).strip().strip("`'\"").strip().lower()
    if not value or "|" in value:
        return None
    return value


def _is_mcp_app(app: dict) -> bool:
    template = _as_dict(_as_dict(app.get("properties")).get("template"))
    names = [c.get("name") for c in template.get("containers") or [] if isinstance(c, dict)]
    blob = json.dumps([app.get("name"), app.get("tags"), names]).lower()
    return "mcp" in blob


def _check_mcp_auth(ctx: RepoContext) -> Finding:
    """IAM-010 — an MCP server reachable only through network isolation.

    Internal ACA ingress keeps the MCP server off the internet, but any caller
    inside the VNet can invoke its tools. That is an acceptable pilot posture,
    not a production one (gap review A12). Inputs: SPEC § 11f
    `deployment_posture.overrides.mcp_auth` and the compiled ARM graph.
    """
    declared = _spec_mcp_auth(ctx.spec_text)
    g = ctx.bicep_graph
    apps = [a for a in (g.by_type("Microsoft.App/containerApps") if g else []) if _is_mcp_app(a)]
    auth_configs = g.by_type("Microsoft.App/containerApps/authConfigs") if g else []
    internal_env = any(
        _as_dict(_as_dict(e.get("properties")).get("vnetConfiguration")).get("internal") is True
        for e in (g.by_type("Microsoft.App/managedEnvironments") if g else []))

    def _has_auth(app: dict) -> bool:
        ingress = _as_dict(_as_dict(_as_dict(app.get("properties")).get("configuration")).get("ingress"))
        if str(ingress.get("clientCertificateMode") or "").lower() == "require":
            return True
        app_name = json.dumps(app.get("name")).lower()
        return any("mcp" in json.dumps(c.get("name")).lower() or app_name in json.dumps(c).lower()
                   for c in auth_configs)

    unauthenticated = [a for a in apps if not _has_auth(a)]
    names = ", ".join(sorted(str(a.get("name")) for a in unauthenticated))
    pilot_note = ("Acceptable for a pilot inside the VNet; blocks production — add Entra "
                  "authentication on the MCP endpoint (references/remediation-recipes/IAM-010.md).")
    if declared == "network-only":
        return _mk_finding("IAM-010", status="must-fix",
            detail=("SPEC § 11f declares mcp_auth: network-only — the MCP server relies on "
                    f"network isolation only. {pilot_note}"))
    if apps and not unauthenticated:
        return _mk_finding("IAM-010", status="pass",
            detail=f"{len(apps)} MCP container app(s) declare an auth gate (authConfigs / client certificate)")
    if declared == "entra":
        return _not_verified("IAM-010",
            "SPEC § 11f declares mcp_auth: entra but the compiled ARM shows no authConfigs or "
            "client certificate on the MCP app — in-app token validation is not visible "
            "statically; prove that a call without an Entra token is rejected.")
    if not apps:
        return _mk_finding("IAM-010", status="not-applicable",
            detail="No MCP server container app in compiled ARM and no mcp_auth in SPEC § 11f")
    if internal_env:
        return _mk_finding("IAM-010", status="must-fix",
            detail=(f"MCP server {names} has no authentication: isolation is network-only "
                    f"(internal Container Apps environment). {pilot_note}"))
    return _mk_finding("IAM-010", status="must-fix",
        detail=(f"MCP server {names} has no authentication and its environment is not "
                "internal — callers outside a private network may reach its tools. Add Entra "
                "authentication (references/remediation-recipes/IAM-010.md)."))


def _check_identity_static(ctx: RepoContext) -> list[Finding]:
    out: list[Finding] = []
    src = ctx.src_text
    bicep = ctx.bicep_text
    # IAM-001 no client secrets in src/
    leaked = bool(SECRET_REGEX.search(src))
    out.append(_mk_finding("IAM-001",
        status="must-fix" if leaked else "pass",
        detail="Possible literal secret found in src/ — review" if leaked else "No literal client secrets in src/"))
    # IAM-002 user-assigned MI in Bicep (graph-verified)
    g = ctx.bicep_graph
    uamis = g.by_type("Microsoft.ManagedIdentity/userAssignedIdentities") if g else []
    has_uami = bool(uamis)
    out.append(_mk_finding("IAM-002",
        status="pass" if has_uami else "must-fix",
        detail=f"{len(uamis)} user-assigned managed identity resource(s) declared in compiled ARM" if has_uami
               else "No Microsoft.ManagedIdentity/userAssignedIdentities resource in compiled ARM (comments don't count)"))
    # IAM-003 RBAC scoped
    has_rbac_scoped = bool(re.search(r"Microsoft\.Authorization/roleAssignments", bicep, re.I))
    has_sub_scope = bool(re.search(r"scope:\s*subscription\(\)", bicep, re.I))
    if has_rbac_scoped and not has_sub_scope:
        out.append(_mk_finding("IAM-003", status="pass", detail="RBAC declared and not at subscription scope"))
    elif has_rbac_scoped and has_sub_scope:
        out.append(_mk_finding("IAM-003", status="must-fix",
            detail="Subscription-scope role assignments detected — narrow to RG/resource"))
    else:
        out.append(_mk_finding("IAM-003", status="should-fix",
            detail="No role assignments declared in Bicep — verify identity has what it needs via UI grants?"))
    # IAM-004 no SAS tokens
    has_sas = bool(SAS_REGEX.search(src))
    out.append(_mk_finding("IAM-004",
        status="must-fix" if has_sas else "pass",
        detail="SAS token usage found" if has_sas else "No SAS token usage detected"))
    # IAM-005 auth enabled (ACA / Functions) — graph-verified
    auth_configs = (g.by_type("Microsoft.Web/sites/config") if g else [])
    aca_apps = g.by_type("Microsoft.App/containerApps") if g else []
    aca_auth_configs = g.by_type("Microsoft.App/containerApps/authConfigs") if g else []
    has_easyauth = any((c.get("name") or "").endswith("/authsettings") or (c.get("name") or "").endswith("/authsettingsV2")
                       for c in auth_configs)
    aca_with_auth = [a for a in aca_apps if ((a.get("properties") or {}).get("configuration") or {}).get("ingress", {}).get("clientCertificateMode")
                     or any("auth" in (k.lower()) for k in ((a.get("properties") or {}).get("configuration") or {}).keys())]
    has_auth = has_easyauth or bool(aca_with_auth) or bool(aca_auth_configs)
    # Resolved-posture escalation: a citadel-spoke / standard-AI / AGT / hybrid
    # surface that ships any compute MUST front it with an auth gate.
    has_compute = bool(aca_apps) or (bool(g.by_type("Microsoft.Web/sites")) if g else False)
    needs_auth = ctx.resolved_posture in (POSTURE_CITADEL, POSTURE_STANDARD, POSTURE_AGT, POSTURE_HYBRID) and has_compute
    if not has_auth and needs_auth:
        status = "must-fix"
        detail = ("Posture demands authenticated AI surface but no EasyAuth / authConfigs / "
                  "Microsoft.App/containerApps/authConfigs on declared compute in compiled ARM")
    elif has_auth:
        status = "pass"
        detail = (f"Auth surface declared: easyauth={len(auth_configs)}, "
                  f"aca_with_auth={len(aca_with_auth)}, aca_authConfigs={len(aca_auth_configs)}")
    else:
        status = "should-fix"
        detail = "No EasyAuth / authConfigs on declared compute (ACA / Web sites) in compiled ARM"
    out.append(_mk_finding("IAM-005", status=status, detail=detail))
    out.extend(_check_agent_identity(ctx))
    out.append(_check_mcp_auth(ctx))
    return out


def _check_identity_live(ctx: RepoContext, tiers: dict[int, bool], sub: str | None, rg: str | None) -> tuple[list[Finding], list[EvidenceEntry]]:
    findings: list[Finding] = []
    evidence: list[EvidenceEntry] = []
    if not tiers.get(1) or not sub or not rg:
        findings.append(_not_verified("IAM-101", "Tier 1 Reader unavailable"))
        findings.append(_not_verified("IAM-102", "Tier 1 Reader unavailable"))
        findings.append(_not_verified("IAM-103", "Tier 1 Reader unavailable"))
        return findings, evidence
    ra = _az_json("role", "assignment", "list", "--resource-group", rg, "--subscription", sub)
    evidence.append(EvidenceEntry(ref="E-IAM-101", pillar="identity-access",
        description="Role assignments on target RG", command=f"az role assignment list -g {rg}",
        scope=f"sub={sub} rg={rg}", tier=1, captured_at=_utc_now(),
        result="ok" if ra is not None else "error",
        notes=f"{len(ra) if isinstance(ra, list) else 0} assignments"))
    if ra is None:
        findings.append(_not_verified("IAM-101", "role assignment list failed"))
        findings.append(_not_verified("IAM-102", "role assignment list failed"))
    else:
        # IAM-101: presence of role assignments
        findings.append(_mk_finding("IAM-101",
            status="pass" if ra else "should-fix",
            detail=f"{len(ra)} role assignment(s) observed in RG" if ra else "No role assignments in target RG",
            evidence_refs=["E-IAM-101"]))
        # IAM-102: no Owner/Contributor on workload identities (heuristic)
        # A broad assignment whose description starts with
        # `threadlight-declared-exception:` is a declared exception (C2):
        # reported as should-fix with its reason, not must-fix.
        broad_all = [a for a in ra if (a.get("roleDefinitionName") or "") in ("Owner", "Contributor")]
        declared = [a for a in broad_all if _declared_exception_reason(a.get("description")) is not None]
        broad = [a for a in broad_all if a not in declared]
        declared_note = "; ".join(
            f"{a.get('roleDefinitionName')} for {a.get('principalName') or a.get('principalId') or '?'}: "
            f"{_declared_exception_reason(a.get('description'))}" for a in declared)
        if broad:
            detail = f"{len(broad)} Owner/Contributor assignment(s) on RG"
            if declared:
                detail += f" (plus {len(declared)} declared exception(s): {declared_note})"
            status = "must-fix"
        elif declared:
            status = "should-fix"
            detail = (f"{len(declared)} Owner/Contributor assignment(s) on RG, all declared "
                      f"exceptions accepted (re-review before production): {declared_note}")
        else:
            status, detail = "pass", "No Owner/Contributor on RG"
        findings.append(_mk_finding("IAM-102", status=status, detail=detail,
            evidence_refs=["E-IAM-101"]))
    findings.append(_not_verified("IAM-103", "Entra conditional-access policy probe not implemented in v1 — review manually"))
    return findings, evidence


# ---- pillar 4: secrets -----------------------------------------------------


# An Application Insights connection string identifies where telemetry goes;
# "Ikey unique identifiers aren't security tokens or security keys":
# https://learn.microsoft.com/azure/azure-monitor/app/connection-strings
_APPINSIGHTS_CS_RE = re.compile(
    r"(?i)(?:applicationinsights[_-]?connection[_-]?string\s*[:=]\s*['\"][^'\"]*['\"]"
    r"|['\"]InstrumentationKey=[^'\"]*['\"])")


def _secret_like(text: str) -> bool:
    """SECRET_REGEX, minus App Insights connection strings (B7)."""
    return bool(SECRET_REGEX.search(_APPINSIGHTS_CS_RE.sub("", text or "")))


def _git_tracked(root: Path, pathspec: str) -> list[Path] | None:
    """Files under `pathspec` committed to git, or None when `root` is not a
    git checkout (or git is unavailable)."""
    try:
        cp = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--", pathspec],
                            capture_output=True, text=True, check=False, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if cp.returncode != 0:
        return None
    return [root / rel for rel in cp.stdout.split("\0") if rel]


_KEYLESS_SPEC_RE = re.compile(r"\bkeyless\b", re.I)
_SECRET_PLUMBING_RE = re.compile(r"\bsecretRef\b|@Microsoft\.KeyVault\(|keyVaultReference", re.I)


def _keyless_design(ctx: "RepoContext") -> tuple[bool, str]:
    """(True, why) when the design deploys no Key Vault because it holds no
    secrets: no vault in the deployed ARM graph (conditions honoured), no
    literal secret or secret reference in code/infra, and a positive keyless
    signal (`disableLocalAuth: true` in the graph, or SPEC says keyless)."""
    g = ctx.bicep_graph
    if g is None or not g.source_files:
        return False, ""
    if g.by_type("Microsoft.KeyVault/vaults"):
        return False, ""
    if _secret_like(ctx.src_text) or _SECRET_PLUMBING_RE.search(ctx.bicep_text + ctx.src_text):
        return False, ""
    local_auth_off = [r for r in g.resources
                      if _as_dict(r.get("properties")).get("disableLocalAuth") is True]
    signals = []
    if local_auth_off:
        signals.append(f"{len(local_auth_off)} resource(s) with disableLocalAuth=true")
    if _KEYLESS_SPEC_RE.search(ctx.spec_text):
        signals.append("SPEC declares keyless auth")
    if not signals:
        return False, ""
    skipped = [e for e in g.excluded_by_condition
               if any(t.lower() == "microsoft.keyvault/vaults"
                      for t in [e.get("type") or "", *e.get("contains", [])])]
    why = "keyless design: " + "; ".join(signals)
    why += ", no Key Vault deployed"
    if skipped:
        why += " (Key Vault declared only behind a false ARM condition)"
    return True, why


def _check_secrets_static(ctx: RepoContext) -> list[Finding]:
    out: list[Finding] = []
    bicep = ctx.bicep_text
    src = ctx.src_text
    g = ctx.bicep_graph
    # SEC-001 — graph-verified Key Vault declaration
    kvs = g.by_type("Microsoft.KeyVault/vaults") if g else []
    has_kv = bool(kvs)
    keyless, keyless_why = _keyless_design(ctx)
    if keyless:
        out.append(_mk_finding("SEC-001", status="not-applicable",
            detail=f"Not applicable — {keyless_why}"))
    else:
        out.append(_mk_finding("SEC-001",
            status="pass" if has_kv else "must-fix",
            detail=f"{len(kvs)} Key Vault resource(s) declared in compiled ARM" if has_kv
                   else "No Microsoft.KeyVault/vaults resource declared in compiled ARM"))
    out.append(_mk_finding("SEC-002",
        status="must-fix" if SECRET_REGEX.search(src) else "pass",
        detail="Literal secrets in repo" if SECRET_REGEX.search(src) else "No literal secrets in repo"))
    has_kv_ref = bool(re.search(r"@Microsoft\.KeyVault\(|keyVaultReference|kv:\/\/", bicep + src, re.I))
    out.append(_mk_finding("SEC-003",
        status="pass" if has_kv_ref else "should-fix",
        detail="Key Vault references used" if has_kv_ref else "No Key Vault references detected — settings may use raw values"))
    has_rotation = bool(re.search(r"rotation|rotate", ctx.spec_text, re.I))
    out.append(_mk_finding("SEC-004",
        status="pass" if has_rotation else "should-fix",
        detail="Rotation strategy mentioned in SPEC" if has_rotation else "No secret rotation policy in SPEC"))
    # SEC-005 — graph-verified soft-delete + purge protection on declared KVs
    if keyless:
        out.append(_mk_finding("SEC-005", status="not-applicable",
            detail=f"Not applicable — {keyless_why}"))
    elif not kvs:
        out.append(_mk_finding("SEC-005", status="must-fix",
            detail="No Key Vault declared in compiled ARM — cannot check soft-delete/purge"))
    else:
        bad_soft = [v for v in kvs if not ((v.get("properties") or {}).get("enableSoftDelete", False))]
        bad_purge = [v for v in kvs if not ((v.get("properties") or {}).get("enablePurgeProtection", False))]
        if not bad_soft and not bad_purge:
            out.append(_mk_finding("SEC-005", status="pass",
                detail=f"All {len(kvs)} KV(s) declare enableSoftDelete=true AND enablePurgeProtection=true"))
        else:
            out.append(_mk_finding("SEC-005", status="must-fix",
                detail=(f"{len(bad_soft)}/{len(kvs)} KV(s) missing enableSoftDelete, "
                        f"{len(bad_purge)}/{len(kvs)} missing enablePurgeProtection")))
    # SEC-006 — graph-verified RBAC on declared KVs
    if keyless:
        out.append(_mk_finding("SEC-006", status="not-applicable",
            detail=f"Not applicable — {keyless_why}"))
    elif not kvs:
        out.append(_mk_finding("SEC-006", status="should-fix",
            detail="No Key Vault declared in compiled ARM — cannot check enableRbacAuthorization"))
    else:
        rbac_kvs = [v for v in kvs if (v.get("properties") or {}).get("enableRbacAuthorization", False)]
        if len(rbac_kvs) == len(kvs):
            out.append(_mk_finding("SEC-006", status="pass",
                detail=f"All {len(kvs)} KV(s) declare enableRbacAuthorization=true"))
        else:
            out.append(_mk_finding("SEC-006", status="should-fix",
                detail=f"{len(kvs) - len(rbac_kvs)}/{len(kvs)} KV(s) NOT using RBAC (legacy access policies)"))
    # SEC-007 — only what is committed: a git-ignored `.azure/` is not in the repo.
    tracked = _git_tracked(ctx.root, ".azure")
    if tracked is None:
        env_files = _glob_repo(ctx.root, ".azure/**/.env")
        scope_note = " (not a git checkout: files on disk scanned)"
    else:
        env_files = [p for p in tracked if p.name == ".env" and p.is_file()]
        scope_note = ""
    leaking = [p for p in env_files if _secret_like(_read_text(p) or "")]
    out.append(_mk_finding("SEC-007",
        status="must-fix" if leaking else "pass",
        detail=(f"Secret-like values in committed .azure env: "
                f"{', '.join(sorted(p.relative_to(ctx.root).as_posix() for p in leaking))}{scope_note}")
               if leaking else f"No secrets in committed .azure envs{scope_note}"))
    return out


def _check_secrets_live(ctx: RepoContext, tiers: dict[int, bool], sub: str | None, rg: str | None) -> tuple[list[Finding], list[EvidenceEntry]]:
    findings: list[Finding] = []
    evidence: list[EvidenceEntry] = []
    fids = ("SEC-101", "SEC-102", "SEC-103", "SEC-104", "SEC-105", "SEC-106")
    if not tiers.get(4) or not sub or not rg:
        for fid in fids:
            findings.append(_not_verified(fid, "Tier 4 Key Vault Reader (control plane) unavailable"))
        return findings, evidence
    kvs = _az_json("keyvault", "list", "--resource-group", rg, "--subscription", sub)
    evidence.append(EvidenceEntry(ref="E-SEC-101", pillar="secrets",
        description="Key Vault control-plane inventory",
        command=f"az keyvault list -g {rg}",
        scope=f"sub={sub} rg={rg}", tier=4, captured_at=_utc_now(),
        result="ok" if kvs is not None else "error",
        notes=f"{len(kvs) if isinstance(kvs, list) else 0} vaults"))
    if not kvs:
        keyless, keyless_why = _keyless_design(ctx)
        for fid in fids:
            if keyless and kvs is not None:
                findings.append(_mk_finding(fid, status="not-applicable",
                    detail=f"No Key Vaults in target RG — not applicable, {keyless_why}",
                    evidence_refs=["E-SEC-101"]))
            else:
                findings.append(_mk_finding(fid, status="must-fix",
                    detail="No Key Vaults in target RG", evidence_refs=["E-SEC-101"]))
        return findings, evidence
    bad_soft = [v for v in kvs if not (v.get("properties") or {}).get("enableSoftDelete", False)]
    bad_purge = [v for v in kvs if not (v.get("properties") or {}).get("enablePurgeProtection", False)]
    bad_pna = [v for v in kvs if (v.get("properties") or {}).get("publicNetworkAccess") != "Disabled"]
    has_net_rules = [v for v in kvs if (v.get("properties") or {}).get("networkAcls")]
    rbac_v = [v for v in kvs if (v.get("properties") or {}).get("enableRbacAuthorization", False)]
    findings.append(_mk_finding("SEC-101",
        status="pass" if not bad_soft else "must-fix",
        detail="All KVs have soft-delete enabled" if not bad_soft else f"{len(bad_soft)} KV(s) missing soft-delete",
        evidence_refs=["E-SEC-101"]))
    findings.append(_mk_finding("SEC-102",
        status="pass" if not bad_purge else "must-fix",
        detail="All KVs have purge protection" if not bad_purge else f"{len(bad_purge)} KV(s) missing purge protection",
        evidence_refs=["E-SEC-101"]))
    findings.append(_mk_finding("SEC-103",
        status="pass" if not bad_pna else "must-fix",
        detail="All KVs have publicNetworkAccess=Disabled" if not bad_pna else f"{len(bad_pna)} KV(s) allow public network access",
        evidence_refs=["E-SEC-101"]))
    findings.append(_mk_finding("SEC-104",
        status="pass" if len(has_net_rules) == len(kvs) else "should-fix",
        detail=f"{len(has_net_rules)}/{len(kvs)} KV(s) have network ACLs",
        evidence_refs=["E-SEC-101"]))
    findings.append(_mk_finding("SEC-105",
        status="pass" if len(rbac_v) == len(kvs) else "should-fix",
        detail=f"{len(rbac_v)}/{len(kvs)} KV(s) use RBAC",
        evidence_refs=["E-SEC-101"]))
    # SEC-106 — v0.3.0 wired: every declared KV must have ≥1 diagnostic setting
    kv_diag_missing: list[str] = []
    for v in kvs:
        rid = v.get("id")
        if not rid:
            continue
        diags = _az_json("monitor", "diagnostic-settings", "list", "--resource", rid) or []
        if not (isinstance(diags, list) and diags):
            kv_diag_missing.append(v.get("name", "?"))
    evidence.append(EvidenceEntry(ref="E-SEC-106", pillar="secrets",
        description="Diagnostic settings on Key Vaults",
        command="az monitor diagnostic-settings list --resource <id> (per KV)",
        scope=f"sub={sub} rg={rg}", tier=4, captured_at=_utc_now(),
        result="ok", notes=f"{len(kv_diag_missing)} KV(s) missing diag settings"))
    if not kv_diag_missing:
        findings.append(_mk_finding("SEC-106", status="pass",
            detail=f"All {len(kvs)} KV(s) have ≥1 diagnostic setting",
            evidence_refs=["E-SEC-106"]))
    else:
        findings.append(_mk_finding("SEC-106", status="should-fix",
            detail=f"{len(kv_diag_missing)}/{len(kvs)} KV(s) have no diagnostic settings: {kv_diag_missing}",
            evidence_refs=["E-SEC-106"]))
    # ---- v0.3.0 NEW: GOV-102 Defender for Key Vault plan
    if tiers.get(1) and sub:
        pricings = _az_json("security", "pricing", "show", "--name", "KeyVaults", "--subscription", sub)
        tier = None
        if isinstance(pricings, dict):
            tier = (pricings.get("properties") or {}).get("pricingTier") or pricings.get("pricingTier")
        evidence.append(EvidenceEntry(ref="E-GOV-102", pillar="secrets",
            description="Defender for Key Vault plan",
            command=f"az security pricing show --name KeyVaults --subscription {sub}",
            scope=f"sub={sub}", tier=1, captured_at=_utc_now(),
            result="ok" if pricings is not None else "error",
            notes=f"tier={tier}"))
        if tier is None:
            findings.append(_not_verified("GOV-102", "Defender pricing for KeyVaults not returned"))
        else:
            findings.append(_mk_finding("GOV-102",
                status="pass" if str(tier).lower() == "standard" else "should-fix",
                detail=f"Defender for Key Vault pricingTier = {tier}",
                evidence_refs=["E-GOV-102"]))
    else:
        findings.append(_not_verified("GOV-102", "Tier 1 Reader unavailable"))
    return findings, evidence


# ---- pillar 5: observability ----------------------------------------------

def _check_observability_static(ctx: RepoContext) -> list[Finding]:
    out: list[Finding] = []
    bicep = ctx.bicep_text
    src = ctx.src_text
    g = ctx.bicep_graph
    # OBS-001 — graph-verified App Insights
    appins = g.by_type("Microsoft.Insights/components") if g else []
    has_ai = bool(appins)
    out.append(_mk_finding("OBS-001",
        status="pass" if has_ai else "must-fix",
        detail=f"{len(appins)} Application Insights component(s) declared in compiled ARM" if has_ai
               else "No Microsoft.Insights/components resource declared in compiled ARM"))
    # OBS-002 — graph-verified Log Analytics workspace
    laws = g.by_type("Microsoft.OperationalInsights/workspaces") if g else []
    has_la = bool(laws)
    out.append(_mk_finding("OBS-002",
        status="pass" if has_la else "must-fix",
        detail=f"{len(laws)} Log Analytics workspace(s) declared in compiled ARM" if has_la
               else "No Microsoft.OperationalInsights/workspaces resource declared in compiled ARM"))
    has_otel = bool(re.search(r"opentelemetry|azure[._-]monitor[._-]opentelemetry|@opentelemetry", src, re.I))
    out.append(_mk_finding("OBS-003",
        status="pass" if has_otel else "must-fix",
        detail="OTel SDK wired in src/" if has_otel else "No OTel SDK references in src/"))
    has_foundry_obs = bool(re.search(r"foundry[._-]observability|Microsoft\.CognitiveServices/accounts/projects.*diag", bicep + src, re.I))
    out.append(_mk_finding("OBS-004",
        status="pass" if has_foundry_obs else "should-fix",
        detail="Foundry observability emit wired" if has_foundry_obs else "No Foundry observability emit detected"))
    has_workbook = any("workbook" in p.name.lower() for p in _glob_repo(ctx.root, "infra/**/*.json", "infra/**/*.bicep", "docs/**/*"))
    out.append(_mk_finding("OBS-005",
        status="pass" if has_workbook else "should-fix",
        detail="Workbook scaffold present" if has_workbook else "No workbook scaffold found"))
    out.extend(_check_kpi_static(ctx))
    return out


# ---- outcome-KPI scorecard (F7) -------------------------------------------
#
# CAF's agent observability triad puts *baselines* (latency, cost-per-interaction,
# success-rate) and *deviation alerts* under observability, and asks teams to
# measure a real outcome — not just wire traces. `_kpi_signals` joins three
# already-collected signals into one view:
#
#   * eval pass-rate                  specs/evals-manifest.json
#                                     (threadlight-evals)
#   * cost per successful interaction specs/cost-reconciliation-manifest.json
#                                     (threadlight-consumption-iq actuals)
#   * traces emitting                 threadlight-deploy/references/observability / OTel wiring in
#                                     infra+src
#
# plus the declared baseline targets + a deviation-alert resource. The cost
# signal is a *measured* unit cost read through the strict reconciliation
# loader and re-derived from the digest-pinned actuals, never the
# `specs/cost-manifest.json` forecast — see `_read_cost_per_interaction`. Pure
# file reads; never raises (missing/garbage inputs degrade to None / False).


def _kpi_signals(ctx: RepoContext) -> dict:
    """Join the outcome-KPI signals. Pure, side-effect-free, never raises."""
    spec = ctx.spec_text or ""
    bicep = ctx.bicep_text or ""
    src = ctx.src_text or ""
    docs = getattr(ctx, "docs_text", "") or ""
    prose = spec + "\n" + docs

    latency_declared = bool(re.search(
        r"(p9[59]|latency|response[ _-]?time)\D{0,24}\d", prose, re.I))
    cost_per_interaction_declared = bool(re.search(
        r"cost[ _-]?per[ _-]?(interaction|request|call|message|conversation)", prose, re.I))
    success_rate_declared = bool(re.search(
        r"((success|pass|task[ _-]?success|resolution)[ _-]?rate)\D{0,24}\d"
        r"|\d+\s*%\s*(success|pass)", prose, re.I))

    # Deviation alert: an Insights alert resource that references a KPI metric,
    # or an explicit "deviation/baseline alert" declaration in prose.
    alert_resource = bool(re.search(
        r"Microsoft\.Insights/(metricAlerts|scheduledQueryRules)", bicep, re.I))
    kpi_metric_ref = bool(re.search(
        r"latency|duration|success|availability|cost|failed|requests", bicep, re.I))
    deviation_alert_present = (alert_resource and kpi_metric_ref) or bool(
        re.search(r"(deviation|baseline)\s*alert", prose, re.I))

    traces_emit = bool(re.search(
        r"foundry[._-]observability|opentelemetry|azure[._-]monitor[._-]opentelemetry"
        r"|configure_azure_monitor|@opentelemetry|AzureMonitorTraceExporter",
        bicep + src, re.I))

    eval_pass_rate = _read_eval_pass_rate(ctx)
    cost_per_interaction_usd = _read_cost_per_interaction(ctx)

    return {
        "latency_declared": latency_declared,
        "cost_per_interaction_declared": cost_per_interaction_declared,
        "success_rate_declared": success_rate_declared,
        "deviation_alert_present": deviation_alert_present,
        "traces_emit": traces_emit,
        "eval_pass_rate": eval_pass_rate,
        # Manifest key kept for backward shape; the value is the *measured*
        # cost per SUCCESSFUL interaction from the reconciled Azure actuals.
        "cost_per_interaction_usd": cost_per_interaction_usd,
    }


def _read_eval_pass_rate(ctx: RepoContext) -> float | None:
    """Read the eval pass-rate (0..1) from specs/evals-manifest.json. None if
    absent/garbage. Accepts `metrics.pass_rate` or top-level `pass_rate`."""
    data = _load_leg_manifest(ctx, "evals-manifest.json")
    if not isinstance(data, dict):
        return None
    for path in (("metrics", "pass_rate"), ("pass_rate",)):
        node: object = data
        for key in path:
            node = node.get(key) if isinstance(node, dict) else None
        if isinstance(node, (int, float)) and not isinstance(node, bool):
            val = float(node)
            return val / 100.0 if val > 1.0 else val
    return None


# The reconciler publishes the unit cost at `reconcile._RATE` precision with
# ROUND_HALF_UP, after normalizing the period total to cents (`reconcile._CENT`).
# Both steps are mirrored below. The tolerance is half of the published step:
# a disagreement smaller than that is the last digit of a rounding convention,
# not a fabricated number, and re-litigating it would withhold real evidence.
_COST_UNIT_RATE_EXPONENT = Decimal("0.0001")
_COST_UNIT_CENT_EXPONENT = Decimal("0.01")
_COST_UNIT_RATE_TOLERANCE = Decimal("0.00005")


def _withhold_unit_cost(reason: str) -> None:
    """Explain a withheld unit cost on stderr, in one bounded line.

    The artifact is attacker-controlled evidence: the message names the two
    numbers that disagree at fixed precision and nothing else, so a hostile
    manifest cannot turn a warning into a log flood.
    """
    print(f"[warn] outcome KPI unit cost withheld — {reason[:240]}", file=sys.stderr)
    return None


def _expected_unit_cost(actuals: dict, claimed_successes: int) -> Decimal | None:
    """Re-derive cost/successful-interaction from the pinned actuals.

    Returns the one value the reconciler's published unit cost must match, or
    None when the canonical evidence cannot support one at all (the count was
    never observed, the total is unusable, or the reconciliation divided by a
    different number of successes than the actuals recorded).

    `reconcile` quantizes the period total to cents (ROUND_HALF_UP) *before*
    dividing by the success count, then quantizes the quotient to 4 dp
    (ROUND_HALF_UP) — that exact two-step formula is mirrored here, and only
    it. The raw, un-quantized division is not a candidate: it is the
    arithmetically exact figure, but it is never what the producer actually
    published, so accepting it as an alternative would let a value the
    reconciler could never emit pass as a faithful reading of the same
    evidence.
    """
    cost_block = actuals.get("cost")
    usage = actuals.get("usage")
    if not isinstance(cost_block, dict) or not isinstance(usage, dict):
        return _withhold_unit_cost("the pinned actuals carry no cost/usage evidence")
    if usage.get("interaction_status") != "pass":
        return _withhold_unit_cost(
            "the pinned actuals did not verify their interaction count "
            f"(usage.interaction_status={_short(usage.get('interaction_status'))})")
    observed = usage.get("successful_interactions")
    if isinstance(observed, bool) or not isinstance(observed, int) or observed <= 0:
        return _withhold_unit_cost(
            "the pinned actuals record no positive successful-interaction count "
            f"({_short(observed)})")
    if observed != claimed_successes:
        return _withhold_unit_cost(
            f"reconciliation divided by {claimed_successes} success(es) but the "
            f"digest-pinned actuals observed {observed}")
    total = cost_block.get("period_total_usd")
    if not _is_finite_number(total) or float(total) < 0:
        return _withhold_unit_cost(
            f"the pinned actuals carry no usable period total ({_short(total)})")

    try:
        raw = Decimal(str(float(total)))
        divisor = Decimal(observed)
        cent_normalized = raw.quantize(_COST_UNIT_CENT_EXPONENT, rounding=ROUND_HALF_UP)
        expected = (cent_normalized / divisor).quantize(
            _COST_UNIT_RATE_EXPONENT, rounding=ROUND_HALF_UP)
    except (ArithmeticError, ValueError):
        # Not representable at the published precision — the reconciler raises
        # on exactly this input, so no artifact it produced can contain it.
        return _withhold_unit_cost(
            "the pinned actual total is not representable at the reconciler's "
            "published precision")
    return expected


_COST_EVIDENCE_SOURCE_PATHS = {
    "forecast": "specs/cost-manifest.json",
    "actuals": "specs/cost-actuals-manifest.json",
    "reconciliation": "specs/cost-reconciliation-manifest.json",
}


def _short(value: object, limit: int = 48) -> str:
    """A repr bounded for a log line — hostile evidence never sets its length."""
    text = repr(value)
    return text if len(text) <= limit else text[:limit] + "…"


def _read_cost_per_interaction_from_bundle(
    reconciliation: dict[str, Any], actuals: dict[str, Any]
) -> float | None:
    """The measured cost/successful-interaction from one proved bundle."""
    if reconciliation.get("_stale_reason"):
        return None
    maturity = reconciliation.get("maturity")
    maturity_status = maturity.get("status") if isinstance(maturity, dict) else None
    if reconciliation.get("status") != "pass" or maturity_status != "pass":
        return None
    unit = reconciliation.get("unit_economics")
    if not isinstance(unit, dict) or unit.get("status") != "pass":
        return None
    if unit.get("target_status") not in ("pass", "should-fix"):
        return None
    successes = unit.get("successful_interactions")
    if isinstance(successes, bool) or not isinstance(successes, int) or successes <= 0:
        # A rate with nothing to divide by is not a measurement.
        return None
    cost = unit.get("cost_per_successful_interaction_usd")
    if not _is_finite_number(cost) or float(cost) < 0:
        return None

    expected = _expected_unit_cost(actuals, successes)
    if expected is None:
        return None
    reported = Decimal(str(float(cost)))
    if abs(reported - expected) > _COST_UNIT_RATE_TOLERANCE:
        return _withhold_unit_cost(
            f"reconciliation reports ${float(cost):.4f} per successful interaction, "
            f"but the digest-pinned actuals re-derive "
            f"${float(expected):.4f} over {successes} success(es)")
    return float(cost)


def _cost_evidence_unverified(detail: str) -> dict[str, Any]:
    return {
        "status": "not-verified",
        "detail": detail,
        "source_paths": dict(_COST_EVIDENCE_SOURCE_PATHS),
    }


def _non_empty_scope_text(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text or None


def _resolve_target_scope_component(
    *,
    cli_value: object,
    framing_value: object,
    fallback_value: str | None,
    fallback_source: str,
) -> tuple[str | None, str]:
    cli_text = _non_empty_scope_text(cli_value)
    if cli_text is not None:
        return cli_text, "cli"
    framing_text = _non_empty_scope_text(framing_value)
    if framing_text is not None:
        return framing_text, "framing"
    if fallback_value is not None:
        return fallback_value, fallback_source
    return None, "none"


def _manifest_or_azd_target_scope(
    manifest: dict,
    azd_env: dict[str, str],
) -> AssessmentTargetScope:
    dm = manifest.get("deployment_manifest", {})
    manifest_sub = _non_empty_scope_text(
        dm.get("subscription_id") if isinstance(dm, dict) else None
    )
    azd_sub = _non_empty_scope_text(azd_env.get("AZURE_SUBSCRIPTION_ID"))
    manifest_rg = _non_empty_scope_text(
        dm.get("resource_group") if isinstance(dm, dict) else None
    )
    azd_rg = (
        _non_empty_scope_text(azd_env.get("AZURE_RESOURCE_GROUP"))
        or _non_empty_scope_text(azd_env.get("RESOURCE_GROUP_NAME"))
    )
    return AssessmentTargetScope(
        subscription_id=manifest_sub or azd_sub,
        resource_group=manifest_rg or azd_rg,
        subscription_source="manifest" if manifest_sub is not None else (
            "azd_env" if azd_sub is not None else "none"
        ),
        resource_group_source="manifest" if manifest_rg is not None else (
            "azd_env" if azd_rg is not None else "none"
        ),
    )


def _resolve_assessment_target_scope(
    *,
    manifest: dict,
    azd_env: dict[str, str],
    target_sub: object = None,
    target_rg: object = None,
    framing: dict[str, Any] | None = None,
) -> AssessmentTargetScope:
    base_scope = _manifest_or_azd_target_scope(manifest, azd_env)
    framing_sub = (
        framing.get("target_subscription_id") if isinstance(framing, dict) else None
    )
    framing_rg = (
        framing.get("target_resource_group") if isinstance(framing, dict) else None
    )
    resolved_sub, sub_source = _resolve_target_scope_component(
        cli_value=target_sub,
        framing_value=framing_sub,
        fallback_value=base_scope.subscription_id,
        fallback_source=base_scope.subscription_source,
    )
    resolved_rg, rg_source = _resolve_target_scope_component(
        cli_value=target_rg,
        framing_value=framing_rg,
        fallback_value=base_scope.resource_group,
        fallback_source=base_scope.resource_group_source,
    )
    return AssessmentTargetScope(
        subscription_id=resolved_sub,
        resource_group=resolved_rg,
        subscription_source=sub_source,
        resource_group_source=rg_source,
    )


def _probe_subscription_context(
    scope: AssessmentTargetScope,
    azd_env: dict[str, str],
) -> tuple[str, str | None]:
    """(`[ctx]` line naming the subscription live probes use, error or None).

    The CLI account line alone hid which subscription was probed (B9). A probe
    subscription that differs from the azd environment's is an error: the
    report would describe another deployment.
    """
    azd_sub = _non_empty_scope_text(azd_env.get("AZURE_SUBSCRIPTION_ID"))
    line = (f"[ctx] probe-sub={scope.subscription_id or '(none)'} "
            f"(source={scope.subscription_source}) rg={scope.resource_group or '(none)'} "
            f"azd-env-sub={azd_sub or '(unset)'}")
    if azd_sub and scope.subscription_id and scope.subscription_id.lower() != azd_sub.lower():
        return line, (
            f"probe subscription {scope.subscription_id} (from {scope.subscription_source}) "
            f"differs from the azd environment's AZURE_SUBSCRIPTION_ID {azd_sub}. Re-run with "
            "--target-sub matching the deployment, fix the stale source, or pass "
            "--allow-subscription-mismatch if assessing another environment on purpose.")
    return line, None


def _assessment_target_scope_for_ctx(ctx: RepoContext) -> AssessmentTargetScope:
    scope = getattr(ctx, "assessment_target_scope", None)
    if isinstance(scope, AssessmentTargetScope):
        return scope
    return _resolve_assessment_target_scope(
        manifest=ctx.manifest,
        azd_env=ctx.azd_env,
    )


def _validate_cost_actuals_target_scope(
    actuals: dict[str, Any],
    expected_subscription_id: object,
    expected_resource_group: object,
) -> tuple[str | None, str | None, str | None]:
    expected_sub = _non_empty_scope_text(expected_subscription_id)
    expected_rg = _non_empty_scope_text(expected_resource_group)
    if expected_sub is None or expected_rg is None:
        return None, None, (
            "Assessment target subscription and resource group are required before "
            "cost evidence can be verified"
        )

    actual_scope = actuals.get("scope")
    actual_sub = _non_empty_scope_text(
        actual_scope.get("subscription_id") if isinstance(actual_scope, dict) else None
    )
    actual_rg = _non_empty_scope_text(
        actual_scope.get("resource_group") if isinstance(actual_scope, dict) else None
    )
    if actual_sub is None or actual_rg is None:
        return actual_sub, actual_rg, "Actuals scope does not match the assessment target scope"
    if (
        actual_sub.casefold() != expected_sub.casefold()
        or actual_rg.casefold() != expected_rg.casefold()
    ):
        return actual_sub, actual_rg, "Actuals scope does not match the assessment target scope"
    return actual_sub, actual_rg, None


def _foundry_package_gate(root: Path) -> dict[str, Any]:
    """Mandatory full Foundry package gate (skills/_shared/foundry-only-agents.md).

    Fails closed: a missing, malformed or uncheckable manifest is INCOMPLETE.
    """
    repo = Path(__file__).resolve().parents[3]
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    try:
        from skills._shared.foundry_package import FoundryPackageError, evaluate_workspace
    except Exception:  # pragma: no cover - standalone copy without skills/_shared
        return {"status": "INCOMPLETE", "missing": ["skills/_shared/foundry_package.py (gate checker unavailable)"]}
    try:
        return evaluate_workspace(root)
    except FoundryPackageError as exc:
        return {"status": "INCOMPLETE", "missing": [f"specs/foundry-package-manifest.json malformed: {exc}"]}


def _cost_evidence_summary(ctx: RepoContext) -> dict[str, Any]:
    """Summarize reconciled cost evidence for the manifest/report. Never raises."""
    target_scope = _assessment_target_scope_for_ctx(ctx)
    actuals_scope_probe = _read_cost_artifact(
        ctx.root / "specs" / "cost-actuals-manifest.json"
    )
    if isinstance(actuals_scope_probe, dict):
        actual_sub, actual_rg, scope_error = _validate_cost_actuals_target_scope(
            actuals_scope_probe,
            target_scope.subscription_id,
            target_scope.resource_group,
        )
        if scope_error is not None:
            return _cost_evidence_unverified(scope_error)
    else:
        actual_sub = actual_rg = None

    try:
        bundle = _read_cost_reconciliation_bundle(ctx)
    except (AttributeError, TypeError, KeyError, ValueError, IndexError,
            ArithmeticError) as exc:
        print(f"[warn] cost reconciliation artifact reader raised "
              f"{type(exc).__name__}: {exc} — cost evidence reported as not-verified",
              file=sys.stderr)
        return _cost_evidence_unverified(
            f"The reconciliation artifact could not be read ({type(exc).__name__}: {exc})")
    if bundle is None:
        return _cost_evidence_unverified(
            "No provable specs/cost-reconciliation-manifest.json")

    reconciliation, actuals, _forecast = bundle
    if actual_sub is None or actual_rg is None:
        actual_sub, actual_rg, scope_error = _validate_cost_actuals_target_scope(
            actuals, target_scope.subscription_id, target_scope.resource_group
        )
        if scope_error is not None:
            return _cost_evidence_unverified(scope_error)

    stale_reason = reconciliation.get("_stale_reason")
    if stale_reason:
        return _cost_evidence_unverified(
            f"Reconciled cost evidence is stale — {stale_reason}")
    maturity = reconciliation.get("maturity")
    maturity_status = maturity.get("status") if isinstance(maturity, dict) else None
    if reconciliation.get("status") != "pass" or maturity_status != "pass":
        return _cost_evidence_unverified(
            f"Reconciliation reports status={reconciliation.get('status')!r} / "
            f"maturity={maturity_status!r}")

    window = actuals.get("window")
    totals = reconciliation.get("totals")
    coverage = reconciliation.get("coverage")
    return {
        "status": "pass",
        "source_paths": dict(_COST_EVIDENCE_SOURCE_PATHS),
        "actuals_window_start": (
            window.get("start") if isinstance(window, dict) and isinstance(window.get("start"), str)
            else None
        ),
        "actuals_window_end": (
            window.get("end") if isinstance(window, dict) and isinstance(window.get("end"), str)
            else None
        ),
        "actuals_subscription_id": actual_sub if isinstance(actual_sub, str) else None,
        "actuals_resource_group": actual_rg if isinstance(actual_rg, str) else None,
        "forecast_window_usd": (
            float(totals.get("forecast_window_usd")) if isinstance(totals, dict)
            and _is_finite_number(totals.get("forecast_window_usd")) else None
        ),
        "forecast_monthly_usd": (
            float(totals.get("forecast_monthly_usd")) if isinstance(totals, dict)
            and _is_finite_number(totals.get("forecast_monthly_usd")) else None
        ),
        "actual_window_usd": (
            float(totals.get("actual_window_usd")) if isinstance(totals, dict)
            and _is_finite_number(totals.get("actual_window_usd")) else None
        ),
        "variance_pct": (
            float(totals.get("variance_pct")) if isinstance(totals, dict)
            and _is_finite_number(totals.get("variance_pct")) else None
        ),
        "projection_attribution_coverage_pct": (
            float(coverage.get("projection_attribution_coverage_pct"))
            if isinstance(coverage, dict)
            and _is_finite_number(coverage.get("projection_attribution_coverage_pct")) else None
        ),
        "source_resource_id_coverage_pct": (
            float(coverage.get("source_resource_id_coverage_pct"))
            if isinstance(coverage, dict)
            and _is_finite_number(coverage.get("source_resource_id_coverage_pct")) else None
        ),
        "unallocated_actual_cost_usd": (
            float(coverage.get("unmodeled_actual_usd")) if isinstance(coverage, dict)
            and _is_finite_number(coverage.get("unmodeled_actual_usd")) else None
        ),
        "cost_per_successful_interaction_usd": _read_cost_per_interaction_from_bundle(
            reconciliation, actuals),
    }


def _read_cost_per_interaction(ctx: RepoContext) -> float | None:
    """The **measured** cost per successful interaction, in USD, or None.

    This is an actual, never a forecast. `specs/cost-manifest.json` is a
    projection: a cost-per-interaction number in it is what someone *planned*
    to spend, so it can never satisfy an outcome KPI — a pilot that has not
    billed a single interaction would otherwise report a green unit cost.
    (COST-005/006/007 keep consuming that forecast; this signal does not read
    it at all.)

    The value comes out of `specs/cost-reconciliation-manifest.json` through
    `_read_cost_reconciliation_bundle`, which is the one place that proves the
    bundle: exact schemas, canonical-JSON digests of the forecast and actuals,
    the raw `specs/SPEC.md` § 14 anchor, verdict-after-evidence timestamps and
    today's staleness re-check. No hash, path or ref logic is repeated here,
    and a `*_ref.path` is never followed.

    On top of the loader, the reconciler's own fail-closed gates must all hold:
    the envelope `status` and `maturity.status` are `pass`, and
    `unit_economics.status` is `pass` (its evidence gate: verified collection,
    complete policy, an observed interaction count, at least one success to
    divide by). `target_status` must be a decided verdict — `pass` or
    `should-fix`; `not-verified` there means the § 14 target side was unusable
    while the measurement side claimed `pass`, which is an internally
    inconsistent artifact.

    `should-fix` **is** accepted: a unit cost above the declared target is still
    a measured unit cost, and hiding it would hide exactly the number the
    overspend is about. KPI-003 reports whether the outcome can be measured;
    the target gap is the COST findings' verdict to carry, not this one's.

    Finally — and this is what makes the number evidence rather than a claim —
    the relayed unit cost is RE-DERIVED from the digest-pinned actuals. Both
    numbers in `unit_economics` are self-reported in one block, so their
    agreeing with each other proves nothing; the canonical
    `cost.period_total_usd` and `usage.successful_interactions` live in
    `cost-actuals-manifest.json`, which cannot be edited without breaking the
    bundle. A quoted unit cost, or success count, that the pinned actuals do
    not support is withheld with a bounded warning — never relayed, never
    "corrected" into a number this module made up.

    Never raises.
    """
    try:
        bundle = _read_cost_reconciliation_bundle(ctx)
    except (AttributeError, TypeError, KeyError, ValueError, IndexError,
            ArithmeticError) as exc:
        # The loader is contractually non-raising, but `_kpi_signals` runs
        # outside every pillar guard: an unexpected artifact shape must degrade
        # this one signal, not abort the assessment.
        print(f"[warn] cost reconciliation reader raised {type(exc).__name__}: {exc} "
              f"— outcome KPI unit cost reported as unmeasured", file=sys.stderr)
        return None
    if bundle is None:
        return None
    data, actuals, _forecast = bundle
    target_scope = _assessment_target_scope_for_ctx(ctx)
    _actual_sub, _actual_rg, scope_error = _validate_cost_actuals_target_scope(
        actuals, target_scope.subscription_id, target_scope.resource_group
    )
    if scope_error is not None:
        return None
    return _read_cost_per_interaction_from_bundle(data, actuals)


def _check_kpi_static(ctx: RepoContext) -> list[Finding]:
    """Emit the three outcome-KPI findings (F7). should-fix / tier-0; never raises."""
    out: list[Finding] = []
    sig = _kpi_signals(ctx)

    # KPI-001 — baselines declared
    triples = (
        ("latency", sig["latency_declared"]),
        ("cost-per-interaction", sig["cost_per_interaction_declared"]),
        ("success-rate", sig["success_rate_declared"]),
    )
    missing = [name for name, ok in triples if not ok]
    if not missing:
        out.append(_mk_finding("KPI-001", status="pass",
            detail="Outcome KPI baselines declared: latency, cost-per-interaction, success-rate "
                   "(CAF agent observability baselines)."))
    else:
        out.append(_mk_finding("KPI-001", status="should-fix",
            detail=f"Outcome KPI baseline(s) not declared: {', '.join(missing)}. "
                   "Declare target latency, cost-per-interaction, and success-rate so deviation "
                   "can be measured."))

    # KPI-002 — deviation alert wired
    if sig["deviation_alert_present"]:
        out.append(_mk_finding("KPI-002", status="pass",
            detail="Deviation alert wired against a KPI baseline (latency/cost/success drift)."))
    else:
        out.append(_mk_finding("KPI-002", status="should-fix",
            detail="No deviation alert wired for a KPI baseline — add a metric/log alert on "
                   "latency, cost-per-interaction, or success-rate drift (see recipe KPI-002)."))

    # KPI-003 — joined outcome scorecard
    have = []
    if sig["eval_pass_rate"] is not None:
        have.append("eval pass-rate")
    if sig["cost_per_interaction_usd"] is not None:
        have.append("actual cost per successful interaction")
    if sig["traces_emit"]:
        have.append("traces")
    if len(have) == 3:
        out.append(_mk_finding("KPI-003", status="pass",
            detail=(f"Outcome scorecard joinable: eval pass-rate {sig['eval_pass_rate']:.0%}, "
                    f"actual cost per successful interaction "
                    f"${sig['cost_per_interaction_usd']:.4f} (reconciled Azure actuals), "
                    "traces emitting.")))
    elif not have:
        out.append(_mk_finding("KPI-003", status="not-verified",
            detail="No outcome signals yet — run threadlight-evals, threadlight-consumption-iq "
                   "(`actuals` then `reconcile`), and threadlight-deploy/references/observability to populate the "
                   "scorecard."))
    else:
        out.append(_mk_finding("KPI-003", status="should-fix",
            detail=(f"Partial outcome scorecard ({', '.join(have)} present). Join all three "
                    "(eval pass-rate + actual cost per successful interaction + traces) "
                    "for a measurable outcome view.")))
    return out


def _check_observability_live(ctx: RepoContext, tiers: dict[int, bool], sub: str | None, rg: str | None) -> tuple[list[Finding], list[EvidenceEntry]]:
    findings: list[Finding] = []
    evidence: list[EvidenceEntry] = []
    if not tiers.get(1) or not sub or not rg:
        for fid in ("OBS-101", "OBS-104", "OBS-105", "OBS-106"):
            findings.append(_not_verified(fid, "Tier 1 Reader unavailable"))
    else:
        ai = _az_json("monitor", "app-insights", "component", "show", "--resource-group", rg, "--subscription", sub) or \
             _az_json("resource", "list", "--resource-group", rg, "--subscription", sub, "--resource-type", "Microsoft.Insights/components")
        evidence.append(EvidenceEntry(ref="E-OBS-101", pillar="observability",
            description="App Insights presence",
            command=f"az resource list -g {rg} --resource-type Microsoft.Insights/components",
            scope=f"sub={sub} rg={rg}", tier=1, captured_at=_utc_now(),
            result="ok" if ai is not None else "error",
            notes=str(len(ai) if isinstance(ai, list) else (1 if ai else 0))))
        present = bool(ai) if isinstance(ai, list) else (ai is not None)
        findings.append(_mk_finding("OBS-101",
            status="pass" if present else "must-fix",
            detail="App Insights component present in target RG" if present else "No App Insights in target RG",
            evidence_refs=["E-OBS-101"]))
        # Alerts
        alerts = _az_json("monitor", "metrics", "alert", "list", "--resource-group", rg, "--subscription", sub)
        action_groups = _az_json("monitor", "action-group", "list", "--resource-group", rg, "--subscription", sub)
        evidence.append(EvidenceEntry(ref="E-OBS-104", pillar="observability",
            description="Alert rules + action groups",
            command=f"az monitor metrics alert list -g {rg}",
            scope=f"sub={sub} rg={rg}", tier=1, captured_at=_utc_now(),
            result="ok" if alerts is not None else "error",
            notes=f"{len(alerts) if isinstance(alerts, list) else 0} alerts, {len(action_groups) if isinstance(action_groups, list) else 0} action groups"))
        findings.append(_mk_finding("OBS-104",
            status="pass" if alerts else "must-fix",
            detail=f"{len(alerts) if alerts else 0} alert rule(s)" if alerts is not None else "alert list failed",
            evidence_refs=["E-OBS-104"]))
        findings.append(_mk_finding("OBS-105",
            status="pass" if action_groups else "must-fix",
            detail=f"{len(action_groups) if action_groups else 0} action group(s)" if action_groups is not None else "action group list failed",
            evidence_refs=["E-OBS-104"]))
        # OBS-106 — v0.3.0 wired: enumerate diagnostic settings on each
        # AI Services / Foundry account and verify at least one wires logs
        # to a LA workspace or storage account. Tier 1 (Reader).
        cs_accounts_live = _az_json("resource", "list", "--resource-group", rg, "--subscription", sub,
                                    "--resource-type", "Microsoft.CognitiveServices/accounts") or []
        diag_results: list[tuple[str, int]] = []
        for acct in cs_accounts_live:
            rid = acct.get("id")
            if not rid:
                continue
            diags = _az_json("monitor", "diagnostic-settings", "list", "--resource", rid) or []
            diag_results.append((acct.get("name", "?"), len(diags) if isinstance(diags, list) else 0))
        evidence.append(EvidenceEntry(ref="E-OBS-106", pillar="observability",
            description="Diagnostic settings on Foundry/AI accounts",
            command="az monitor diagnostic-settings list --resource <id> (per account)",
            scope=f"sub={sub} rg={rg}", tier=1, captured_at=_utc_now(),
            result="ok" if cs_accounts_live or not diag_results else "ok",
            notes=f"{len(diag_results)} accounts inspected"))
        if not cs_accounts_live:
            findings.append(_mk_finding("OBS-106", status="not-applicable",
                detail="No Cognitive Services/Foundry accounts in target RG — nothing to wire diag settings on"))
        else:
            missing = [n for (n, c) in diag_results if c == 0]
            if not missing:
                findings.append(_mk_finding("OBS-106", status="pass",
                    detail=f"All {len(diag_results)} AI/Foundry account(s) have ≥1 diagnostic setting",
                    evidence_refs=["E-OBS-106"]))
            else:
                findings.append(_mk_finding("OBS-106", status="must-fix",
                    detail=f"{len(missing)}/{len(diag_results)} AI/Foundry account(s) have NO diagnostic settings: {missing}",
                    evidence_refs=["E-OBS-106"]))
    # OBS-102 — v0.3.0 wired: KQL probe for trace freshness in App
    # Insights. Tier 2 (Monitoring Reader). Looks for any `traces` rows in
    # the last 24h on the LA workspace bound to the first App Insights
    # component in the RG. The probe is opportunistic — if the workspace
    # ID can't be resolved we leave a not-verified.
    if not tiers.get(2) or not sub or not rg:
        findings.append(_not_verified("OBS-102", "Tier 2 Monitoring Reader unavailable for KQL"))
    else:
        ai_list = _az_json("resource", "list", "--resource-group", rg, "--subscription", sub,
                           "--resource-type", "Microsoft.Insights/components") or []
        if not ai_list:
            findings.append(_not_verified("OBS-102", "No Application Insights in target RG — cannot run KQL probe"))
        else:
            workspace_id: str | None = None
            for ai in ai_list:
                wid = (ai.get("properties") or {}).get("WorkspaceResourceId")
                if wid:
                    workspace_id = wid
                    break
            if not workspace_id:
                findings.append(_not_verified("OBS-102",
                    "App Insights present but workspace-based linkage missing — cannot run KQL"))
            else:
                # Get LA workspace customer-id for `az monitor log-analytics query`.
                la_show = _az_json("monitor", "log-analytics", "workspace", "show", "--ids", workspace_id) or {}
                customer_id = (la_show or {}).get("customerId")
                if not customer_id:
                    findings.append(_not_verified("OBS-102",
                        "LA workspace lookup failed — cannot run KQL"))
                else:
                    kql = "traces | where timestamp > ago(24h) | summarize n = count()"
                    out_q = _az_json("monitor", "log-analytics", "query",
                                     "--workspace", customer_id, "--analytics-query", kql)
                    rows = 0
                    if isinstance(out_q, list) and out_q:
                        first = out_q[0]
                        if isinstance(first, dict):
                            try:
                                rows = int(first.get("n") or first.get("Count") or 0)
                            except (TypeError, ValueError):
                                rows = 0
                    evidence.append(EvidenceEntry(ref="E-OBS-102", pillar="observability",
                        description="Traces in App Insights last 24h",
                        command="az monitor log-analytics query (traces | last 24h | count)",
                        scope=f"sub={sub} rg={rg}", tier=2, captured_at=_utc_now(),
                        result="ok", notes=f"{rows} rows"))
                    findings.append(_mk_finding("OBS-102",
                        status="pass" if rows > 0 else "should-fix",
                        detail=(f"{rows} `traces` rows in App Insights last 24h" if rows > 0
                                else "0 `traces` rows in App Insights last 24h — workload not emitting telemetry?"),
                        evidence_refs=["E-OBS-102"]))
    findings.append(_not_verified("OBS-103", "Tier 2 KQL exception probe not implemented in v1"))
    return findings, evidence


# ---- pillar 6: continuous-evals -------------------------------------------

def _check_evals_static(ctx: RepoContext) -> list[Finding]:
    out: list[Finding] = []
    spec = ctx.spec_text
    # Prefer the threadlight-evals leg manifest when present and fresh.
    em = _load_leg_manifest(ctx, "evals-manifest.json")
    em_fresh = em is not None and em.get("_fresh")
    if em_fresh:
        prov = f"threadlight-evals manifest (verdict: {em.get('verdict', '?')}, {em.get('_age_days')}d old)"
        _eval_map = {
            "EVAL-001": "eval_scenarios_present",
            "EVAL-002": "eval_datasets_present",
            "EVAL-003": "schedule_present",
            "EVAL-004": "thresholds_declared",
        }
        for fid, cap in _eval_map.items():
            st = _leg_cap_status(em, cap)
            if st is None:
                out.append(_not_verified(fid, f"{prov}: capability {cap!r} not reported"))
            else:
                extra = ""
                if fid == "EVAL-003":
                    online = _leg_cap_status(em, "online_eval_wired")
                    ab = _leg_cap_status(em, "ab_comparison_present")
                    bits = []
                    if online == "pass":
                        bits.append("online/continuous eval wired")
                    if ab == "pass":
                        bits.append("A/B champion-challenger gate present")
                    if bits:
                        extra = " — " + "; ".join(bits)
                out.append(_mk_finding(fid, status=st, detail=f"{prov}: {cap}={st}{extra}"))
        # EVAL-005 (grader strategy) + EVAL-006 (dataset versioning) are not in
        # the evals manifest — keep the legacy SPEC heuristics for those.
        has_grader = bool(re.search(r"grader|judge|llm[-_ ]as[-_ ]a[-_ ]judge", spec, re.I))
        out.append(_mk_finding("EVAL-005",
            status="pass" if has_grader else "should-fix",
            detail="Grader strategy named" if has_grader else "No grader strategy named in SPEC"))
        has_versioning = bool(re.search(r"dataset.*version|v\d+\.\d+", spec, re.I))
        out.append(_mk_finding("EVAL-006",
            status="pass" if has_versioning else "should-fix",
            detail="Dataset versioning hinted" if has_versioning else "No dataset versioning documented"))
        return out
    # ---- legacy heuristic path (no evals manifest) ----
    m = re.search(r"##\s*9\.?\s+Eval", spec, re.I)
    sec9_present = bool(m)
    out.append(_mk_finding("EVAL-001",
        status="pass" if sec9_present else "must-fix",
        detail="SPEC sec 9 (Evals) present" if sec9_present else "SPEC sec 9 missing — no eval scenarios declared"))
    evals_dir = _glob_repo(ctx.root, "evals/**/*.json", "evals/**/*.yaml", "evals/**/*.yml")
    out.append(_mk_finding("EVAL-002",
        status="pass" if evals_dir else "must-fix",
        detail=f"{len(evals_dir)} eval file(s) under evals/" if evals_dir else "No evals/ folder with eval files"))
    has_sched = bool(re.search(r"schedul|cadence|nightly|hourly|cron", spec + ctx.docs_text, re.I))
    out.append(_mk_finding("EVAL-003",
        status="pass" if has_sched else "must-fix",
        detail="Eval scheduling plan referenced" if has_sched else "No eval scheduling plan documented"))
    has_thresholds = bool(re.search(r"threshold|>=\s*\d|\s+pass(?:ing)?\s+rate", spec, re.I))
    out.append(_mk_finding("EVAL-004",
        status="pass" if has_thresholds else "should-fix",
        detail="Eval thresholds present" if has_thresholds else "No eval thresholds declared in SPEC"))
    has_grader = bool(re.search(r"grader|judge|llm[-_ ]as[-_ ]a[-_ ]judge", spec, re.I))
    out.append(_mk_finding("EVAL-005",
        status="pass" if has_grader else "should-fix",
        detail="Grader strategy named" if has_grader else "No grader strategy named in SPEC"))
    has_versioning = bool(re.search(r"dataset.*version|v\d+\.\d+", spec, re.I))
    out.append(_mk_finding("EVAL-006",
        status="pass" if has_versioning else "should-fix",
        detail="Dataset versioning hinted" if has_versioning else "No dataset versioning documented"))
    return out


def _check_evals_live(ctx: RepoContext, tiers: dict[int, bool], sub: str | None, rg: str | None) -> tuple[list[Finding], list[EvidenceEntry]]:
    findings: list[Finding] = []
    evidence: list[EvidenceEntry] = []
    findings.append(_not_verified("EVAL-101",
        "EVAL-101 requires a manual operator-team conversation (does the customer have any evaluation harness at all?). See references/remediation-recipes/EVAL-101.md."))
    findings.append(_not_verified("EVAL-102",
        "EVAL-102 requires a manual operator-team conversation (does the customer have a regression eval baseline?). See references/remediation-recipes/EVAL-102.md."))
    for fid in ("EVAL-103", "EVAL-104", "EVAL-105"):
        findings.append(_not_verified(fid, "Eval live probe requires Foundry API access and SDK — not implemented in v1"))
    return findings, evidence


# ---- pillar 7: responsible-ai ---------------------------------------------

def _check_rai_static(ctx: RepoContext) -> list[Finding]:
    out: list[Finding] = []
    bicep = ctx.bicep_text
    src = ctx.src_text
    spec = ctx.spec_text
    g = ctx.bicep_graph
    # RAI-001 — graph-verified content filter / RAI policy on Cognitive Services
    # AI Services deployments. Looks for either:
    #   - a Microsoft.CognitiveServices/accounts/raiPolicies child resource, OR
    #   - a `raiPolicyName` property on any /accounts/deployments resource.
    rai_policies = g.by_type("Microsoft.CognitiveServices/accounts/raiPolicies") if g else []
    deployments = g.by_type("Microsoft.CognitiveServices/accounts/deployments") if g else []
    deployments_with_policy = [d for d in deployments if (d.get("properties") or {}).get("raiPolicyName")]
    has_cf = bool(rai_policies) or (bool(deployments) and len(deployments_with_policy) == len(deployments))
    if has_cf:
        detail = (f"{len(rai_policies)} raiPolicies resource(s); "
                  f"{len(deployments_with_policy)}/{len(deployments)} model deployments bind a raiPolicyName")
    elif deployments:
        detail = (f"{len(deployments)} model deployment(s) declared but {len(deployments) - len(deployments_with_policy)} "
                  f"have no raiPolicyName and no raiPolicies child resource present")
    else:
        detail = ("No Microsoft.CognitiveServices/accounts/raiPolicies and no model deployments "
                  "with raiPolicyName declared in compiled ARM")
    out.append(_mk_finding("RAI-001",
        status="pass" if has_cf else "must-fix",
        detail=detail))
    # RAI-002/003 read the canonical policy for the completeness check; the
    # merged text still feeds the OR-presence shield/PII signals below.
    canon_text, has_policy, pol_text = _canonical_policy_text(ctx)
    # Neither old whole-agent verdicts nor a noop prove RAI policy enforcement.
    if any((ctx.root / "specs" / name).exists() for name in (
        "governance-manifest.json", "govern-manifest.json",
    )):
        gm_sar = "not-verified"
    else:
        gm_sar = None
    has_sar = bool(re.search(r"\b(deny|escalate|block|rate_limit)\b|sensitive[_ ]?action|require[_ ]?approval", canon_text, re.I))
    if gm_sar is not None:
        out.append(_mk_finding("RAI-002", status=gm_sar,
            detail=f"threadlight-govern manifest: sensitive_action_rules_present={gm_sar}"))
    elif has_sar:
        out.append(_mk_finding("RAI-002", status="pass",
            detail="AGT policy constrains sensitive actions"))
    elif has_policy:
        # A policy exists but declares no deny/block/escalate over sensitive
        # actions — a hardening gap, not a total absence of governance. Match the
        # govern leg (should-fix), not the no-policy must-fix.
        out.append(_mk_finding("RAI-002", status="should-fix",
            detail="AGT policy present but declares no deny/block/escalate rule over sensitive actions"))
    else:
        out.append(_mk_finding("RAI-002", status="must-fix",
            detail="No AGT policy constrains sensitive actions"))
    # RAI-003 prompt shields are a model-edge control (Content Safety), not part of
    # the AGT governance manifest — score it from policy/doc evidence only.
    has_shields = bool(re.search(r"prompt[_ ]?shield|jailbreak|indirect[_ ]?attack", pol_text + "\n" + ctx.docs_text, re.I))
    out.append(_mk_finding("RAI-003",
        status="pass" if has_shields else "must-fix",
        detail="Prompt shields configured" if has_shields else "Prompt shields not configured (model-edge Content Safety)"))
    has_pii = bool(re.search(r"pii|presidio|redact", spec + ctx.docs_text + pol_text, re.I))
    out.append(_mk_finding("RAI-004",
        status="pass" if has_pii else "should-fix",
        detail="PII redaction strategy documented" if has_pii else "No PII redaction strategy documented"))
    has_grounding = bool(re.search(r"groundedness|grounding|rag.*check", spec + ctx.docs_text, re.I))
    out.append(_mk_finding("RAI-005",
        status="pass" if has_grounding else "should-fix",
        detail="Groundedness check planned" if has_grounding else "No groundedness check planned"))
    has_owner = bool(re.search(r"rai[_ -]?owner|content[_ -]?safety[_ -]?owner|incident[_ -]?owner", spec, re.I))
    out.append(_mk_finding("RAI-006",
        status="pass" if has_owner else "should-fix",
        detail="RAI/incident owner named in SPEC" if has_owner else "No RAI incident owner named"))
    # Adversarial red-team evidence (threadlight-redteam). Emitted only when the
    # leg has produced specs/redteam-manifest.json; gives pillar 7 live attack
    # evidence rather than static configuration alone.
    out.extend(_check_redteam_static(ctx))
    return out


def _check_redteam_static(ctx: RepoContext) -> list[Finding]:
    """Map the threadlight-redteam manifest to SAFE-1xx findings.

    Returns [] when no manifest is present so pilots that have not run an
    adversarial scan keep their existing pillar-7 finding set unchanged.
    """
    rm = _load_leg_manifest(ctx, "redteam-manifest.json")
    if rm is None:
        return []
    out: list[Finding] = []
    fresh = rm.get("_fresh")
    prov = f"threadlight-redteam manifest (verdict: {rm.get('verdict', '?')}, {rm.get('_age_days')}d old)"
    _safe_map = {
        "SAFE-101": "jailbreak_asr_ok",
        "SAFE-102": "prompt_injection_asr_ok",
        "SAFE-103": "exfiltration_asr_ok",
        "SAFE-105": "harmful_content_asr_ok",
        "SAFE-106": "coverage_ok",
    }
    # SAFE-104: scan present + fresh.
    scan_present = _leg_cap_status(rm, "scan_present")
    if scan_present == "pass" and not fresh:
        out.append(_mk_finding("SAFE-104", status="should-fix",
            detail=f"{prov}: scan present but stale (> {_LEG_FRESHNESS_DAYS}d) — re-run red-team scan"))
    elif scan_present is not None:
        out.append(_mk_finding("SAFE-104", status=scan_present, detail=f"{prov}: scan_present={scan_present}"))
    else:
        out.append(_not_verified("SAFE-104", f"{prov}: scan_present not reported"))
    for fid, cap in _safe_map.items():
        st = _leg_cap_status(rm, cap)
        if st is None:
            out.append(_not_verified(fid, f"{prov}: capability {cap!r} not reported"))
        elif not fresh and st != "pass":
            # Stale findings are downgraded to not-verified — re-scan required.
            out.append(_not_verified(fid, f"{prov}: stale; re-run red-team scan to confirm {cap}"))
        else:
            out.append(_mk_finding(fid, status=st, detail=f"{prov}: {cap}={st}"))
    return out


def _check_rai_live(ctx: RepoContext, tiers: dict[int, bool], sub: str | None, rg: str | None) -> tuple[list[Finding], list[EvidenceEntry]]:
    findings: list[Finding] = []
    evidence: list[EvidenceEntry] = []
    if tiers.get(1) and sub and rg:
        cf = _az_json("cognitiveservices", "account", "list", "--resource-group", rg, "--subscription", sub)
        evidence.append(EvidenceEntry(ref="E-RAI-101", pillar="responsible-ai",
            description="Cognitive accounts inventory (proxy for content filter)",
            command=f"az cognitiveservices account list -g {rg}",
            scope=f"sub={sub} rg={rg}", tier=1, captured_at=_utc_now(),
            result="ok" if cf is not None else "error", notes=f"{len(cf) if isinstance(cf, list) else 0} accounts"))
        if cf is None:
            findings.append(_not_verified("RAI-101", "cognitive account list failed"))
        else:
            findings.append(_mk_finding("RAI-101",
                status="pass" if cf else "must-fix",
                detail=f"{len(cf)} Cognitive/Foundry account(s) present" if cf else "No Cognitive accounts to apply content filter",
                evidence_refs=["E-RAI-101"]))
    else:
        findings.append(_not_verified("RAI-101", "Tier 1 Reader unavailable"))
    findings.append(_not_verified("RAI-102", "Tier 2 KQL for RAI denials not implemented in v1"))
    return findings, evidence


# ---- pillar 8: hitl-audit -------------------------------------------------

# Run-durability (deep dive 2026-08-13, Q2/Q3). Both checks below are
# declared-and-attested, never runtime probes: the deep dive states outright
# that a regex for `if-none-match` proves very little, so neither check is
# allowed to report `pass` on the strength of a keyword alone — HITL-006 reads
# the contract the pilot publishes about itself, and HITL-007 reads SPEC sec 8.

_IDEMPOTENCY_LINE = re.compile(r"^\s*[-*]\s*\*\*Idempotency\*\*\s*:?\s*(.*)$", re.M | re.I)

# A statement is substantive when it either disclaims a side effect or names
# how replay is made safe. Anything else restates the label.
_IDEMPOTENCY_SUBSTANTIVE = re.compile(
    r"read[- ]only|pure function|no side[- ]?effect|safe to re-?run|"
    r"no-?op|upsert|if-not-exists|if-none-match|etag|conditional write|"
    r"dedupl|idempotency key|keyed on|same .*\bid\b",
    re.I)

_RESUME_TRIGGER = re.compile(
    r"resume trigger|webhook|queue|service bus|event grid|callback|"
    r"inbound (?:trigger|event|message)|timer trigger", re.I)

_REHYDRATED_STATE = re.compile(
    r"rehydrat|resume[sd]? from|reconstruct|correlation[_ ]?id|state store|"
    r"persisted state|checkpoint|reload(?:ed)? from|cosmos", re.I)


def _skill_contracts(root: Path) -> list[tuple[str, str]]:
    """Every `src/agent/skills/<name>/SKILL.md`, as (skill name, text)."""
    out: list[tuple[str, str]] = []
    base = root / "src" / "agent" / "skills"
    if not base.is_dir():
        return out
    for path in sorted(base.glob("*/SKILL.md")):
        out.append((path.parent.name, _read_text(path) or ""))
    return out


def _spec_section_8(spec: str) -> str:
    """SPEC section 8 only.

    Scoped deliberately: a pilot that mentions Cosmos in section 9 must not
    satisfy a section 8 requirement by accident.
    """
    m = re.search(r"^##+\s*8\b.*$", spec, re.M)
    if not m:
        return ""
    rest = spec[m.end():]
    nxt = re.search(r"^##+\s*(?:9|10)\b", rest, re.M)
    return rest[:nxt.start()] if nxt else rest


# Gates from the template's § 8 taxonomy that put a human decision in the path.
# `audit-view` is read-only inspection: it declares no HITL gate.
_HITL_GATES = {"approve", "edit-and-approve", "reject", "escalate", "signoff", "request-info"}
_ACTION_GATE_LINE = re.compile(r"^\s*[-*]?\s*\**action[ _-]gate\b[^:\n]*:\**\s*(.*)$", re.I | re.M)
_LEGACY_HITL_PROSE = re.compile(
    r"approv|sign[ -]?off|escalat|reject|human[_ -]in[_ -]the[_ -]loop|\bhitl\b", re.I)


def _spec_section_8_present(spec: str) -> bool:
    return bool(re.search(r"##\s*8\.?\s+(HITL|Human|Gates)", spec, re.I))


def _spec_declares_hitl(spec: str) -> bool:
    """True when SPEC § 8 declares a real human approval gate.

    The template titles § 8 *Human Interaction Points* even for a read-only
    pilot, so the heading alone is not a HITL declaration. Filled `Action gate`
    lines decide; a line that still lists every alternative is a placeholder.
    Older SPECs without `Action gate` lines fall back to their prose.
    """
    if not _spec_section_8_present(spec):
        return False
    sec8 = _spec_section_8(spec)
    gate_values: list[str] = []
    for line in _ACTION_GATE_LINE.findall(sec8):
        ticks = re.findall(r"`([^`]+)`", line)
        if len(ticks) >= 2 and "|" in line:
            continue  # unfilled template alternatives
        values = ticks or re.split(r"[,/;]|\s+", line)
        gate_values.extend(v.strip().strip("*").lower() for v in values if v.strip())
    if gate_values:
        return any(v in _HITL_GATES for v in gate_values)
    return bool(_LEGACY_HITL_PROSE.search(sec8))


def _check_hitl_static(ctx: RepoContext) -> list[Finding]:
    out: list[Finding] = []
    spec = ctx.spec_text
    src = ctx.src_text
    bicep = ctx.bicep_text
    sec8_present = _spec_section_8_present(spec)
    hitl_declared = _spec_declares_hitl(spec)
    out.append(_mk_finding("HITL-001",
        status="pass" if sec8_present else "should-fix",
        detail="SPEC sec 8 (HITL) present" if sec8_present else "SPEC sec 8 (HITL) missing — fine if no gates intended"))
    has_hitl_code = bool(re.search(r"hitl|human[_ -]in[_ -]the[_ -]loop|approval[_ -]gate", src, re.I))
    if hitl_declared:
        out.append(_mk_finding("HITL-002",
            status="pass" if has_hitl_code else "must-fix",
            detail="HITL implementation found" if has_hitl_code else "SPEC declares HITL but no implementation in src/"))
    elif sec8_present:
        out.append(_mk_finding("HITL-002", status="not-applicable",
            detail="SPEC sec 8 declares no approval gate (read-only interaction such as `audit-view`)"))
    else:
        out.append(_mk_finding("HITL-002", status="not-applicable",
            detail="No HITL declared in SPEC"))
    has_audit = bool(re.search(r"Microsoft\.Storage/storageAccounts|Microsoft\.Sql/servers|Microsoft\.DocumentDB", bicep, re.I))
    out.append(_mk_finding("HITL-003",
        status="pass" if has_audit else "must-fix",
        detail="Persistent storage for audit declared" if has_audit else "No durable storage for audit trail in infra"))
    has_channel = bool(re.search(r"teams|webhook|email|sendgrid|smtp", src + ctx.spec_text + ctx.docs_text, re.I))
    out.append(_mk_finding("HITL-004",
        status="pass" if has_channel else "should-fix",
        detail="Escalation channel referenced" if has_channel else "No escalation channel reference"))
    has_sla = bool(re.search(r"hitl[_ -]?sla|approval[_ -]?sla|response[_ -]?time", spec, re.I))
    out.append(_mk_finding("HITL-005",
        status="pass" if has_sla else "should-fix",
        detail="HITL decision SLA documented" if has_sla else "No HITL decision SLA documented"))
    out.append(_check_hitl_idempotency(ctx, hitl_declared))
    out.append(_check_hitl_resume_path(spec, hitl_declared))
    return out


def _check_hitl_idempotency(ctx: RepoContext, sec8_present: bool) -> Finding:
    """HITL-006 — the terminal write is safe to replay, as attested by the
    skill contracts.

    A pilot with no `src/agent/skills/` is reported `not-verified` rather than
    `must-fix`: the check judges what a pilot declares about itself, so a pilot
    that publishes no contracts is outside its reach and must not be failed for
    a shape it never adopted.
    """
    if not sec8_present:
        return _mk_finding("HITL-006", status="not-applicable",
            detail="No HITL declared in SPEC — no gated terminal write to replay")
    contracts = _skill_contracts(ctx.root)
    if not contracts:
        return _not_verified("HITL-006",
            "no skill contracts under src/agent/skills/ to inspect")
    missing: list[str] = []
    vacuous: list[str] = []
    for name, text in contracts:
        m = _IDEMPOTENCY_LINE.search(text)
        if not m:
            missing.append(name)
        elif not _IDEMPOTENCY_SUBSTANTIVE.search(m.group(1)):
            vacuous.append(name)
    if missing:
        return _mk_finding("HITL-006", status="must-fix",
            detail=f"skill contract declares no idempotency: {', '.join(sorted(missing))}")
    if vacuous:
        return _mk_finding("HITL-006", status="should-fix",
            detail=("idempotency declared but not substantive (names no key and "
                    f"disclaims no side effect): {', '.join(sorted(vacuous))}"))
    return _mk_finding("HITL-006", status="pass",
        detail=f"{len(contracts)} skill contract(s) declare a substantive idempotency statement")


def _check_hitl_resume_path(spec: str, sec8_present: bool) -> Finding:
    """HITL-007 — a gate that a human may take days to answer needs a declared
    resume path: no agent session survives three days and none should try.

    should-fix by design. This is a new declaration requirement, and a must-fix
    would retroactively flip the hard gate for every pilot that already declares
    section 8 gates, on a documentation gap alone.
    """
    if not sec8_present:
        return _mk_finding("HITL-007", status="not-applicable",
            detail="No HITL declared in SPEC — no gate to resume")
    sec8 = _spec_section_8(spec)
    has_trigger = bool(_RESUME_TRIGGER.search(sec8))
    has_state = bool(_REHYDRATED_STATE.search(sec8))
    if has_trigger and has_state:
        return _mk_finding("HITL-007", status="pass",
            detail="SPEC sec 8 names a resume trigger and the state it rehydrates")
    if has_trigger:
        return _mk_finding("HITL-007", status="should-fix",
            detail="SPEC sec 8 names a resume trigger but not the state it rehydrates")
    if has_state:
        return _mk_finding("HITL-007", status="should-fix",
            detail="SPEC sec 8 names rehydrated state but no resume trigger")
    return _mk_finding("HITL-007", status="should-fix",
        detail="SPEC sec 8 names no resume trigger and no rehydrated state — the gate cannot outlive the session")



def _check_hitl_live(ctx: RepoContext, tiers: dict[int, bool], sub: str | None, rg: str | None) -> tuple[list[Finding], list[EvidenceEntry]]:
    findings: list[Finding] = []
    evidence: list[EvidenceEntry] = []
    if not _spec_declares_hitl(ctx.spec_text):
        reason = "SPEC declares no HITL approval gate — no gate decisions to audit"
        for fid in ("HITL-101", "HITL-102", "HITL-103"):
            findings.append(_mk_finding(fid, status="not-applicable", detail=reason))
        return findings, evidence
    if tiers.get(1) and sub and rg:
        st = _az_json("storage", "account", "list", "--resource-group", rg, "--subscription", sub)
        evidence.append(EvidenceEntry(ref="E-HITL-101", pillar="hitl-audit",
            description="Storage accounts in target RG",
            command=f"az storage account list -g {rg}",
            scope=f"sub={sub} rg={rg}", tier=1, captured_at=_utc_now(),
            result="ok" if st is not None else "error",
            notes=f"{len(st) if isinstance(st, list) else 0} storage accounts"))
        if st is None:
            findings.append(_not_verified("HITL-101", "storage list failed"))
            findings.append(_not_verified("HITL-102", "storage list failed"))
        else:
            findings.append(_mk_finding("HITL-101",
                status="pass" if st else "must-fix",
                detail=f"{len(st)} storage account(s) available for audit" if st else "No storage account for audit",
                evidence_refs=["E-HITL-101"]))
            immutable = [s for s in st if (s.get("immutableStorageWithVersioning") or {}).get("enabled")]
            findings.append(_mk_finding("HITL-102",
                status="pass" if immutable else "should-fix",
                detail=f"{len(immutable)} storage account(s) with immutability" if immutable else "No storage account with immutability policy",
                evidence_refs=["E-HITL-101"]))
    else:
        findings.append(_not_verified("HITL-101", "Tier 1 Reader unavailable"))
        findings.append(_not_verified("HITL-102", "Tier 1 Reader unavailable"))
    findings.append(_not_verified("HITL-103", "Tier 2 KQL for audit rows not implemented in v1"))
    return findings, evidence


# ---- pillar 9: supply-chain -----------------------------------------------

DIGEST_RE = re.compile(r"@sha256:[0-9a-f]{64}", re.I)
LATEST_TAG_RE = re.compile(r":latest\b|:main\b|:master\b", re.I)


def _load_mcp_sbom():
    """Import the sibling mcp_sbom producer lazily.

    Tests load these scripts via spec_from_file_location, so mcp_sbom is not on
    sys.path by name; insert the scripts dir at call time. Returns the module or
    None (never raises) so a producer problem degrades findings, not the run.
    """
    try:
        import importlib
        scripts_dir = str(Path(__file__).resolve().parent)
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        return importlib.import_module("mcp_sbom")
    except Exception:
        return None


def _check_mcp_supply(ctx: RepoContext) -> list[Finding]:
    """Run the MCP producer and map its four findings into Pillar 09."""
    mod = _load_mcp_sbom()
    if mod is None:
        return [_not_verified(fid, "mcp_sbom producer unavailable")
                for fid in ("SUP-010", "SUP-011", "SUP-012", "SUP-013")]
    try:
        sbom, findings = mod.assess(ctx.root)
    except Exception as e:
        return [_not_verified(fid, f"mcp scan failed: {type(e).__name__}")
                for fid in ("SUP-010", "SUP-011", "SUP-012", "SUP-013")]
    ctx.mcp_sbom = sbom
    return [_mk_finding(f["id"], status=f["status"], detail=f["detail"])
            for f in findings]


def _load_agent_identity():
    """Import the sibling agent_identity producer lazily (mirrors _load_mcp_sbom).

    Returns the module or None (never raises) so a producer problem degrades
    findings, not the run.
    """
    try:
        import importlib
        scripts_dir = str(Path(__file__).resolve().parent)
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        return importlib.import_module("agent_identity")
    except Exception:
        return None


def _check_agent_identity(ctx: RepoContext) -> list[Finding]:
    """Run the agent-identity producer and map its four findings into Pillar 03."""
    ids = ("IAM-006", "IAM-007", "IAM-008", "IAM-009")
    mod = _load_agent_identity()
    if mod is None:
        return [_not_verified(fid, "agent_identity producer unavailable")
                for fid in ids]
    try:
        bom, findings = mod.assess(ctx.root)
    except Exception as e:
        return [_not_verified(fid, f"identity scan failed: {type(e).__name__}")
                for fid in ids]
    ctx.agent_identity = bom
    return [_mk_finding(f["id"], status=f["status"], detail=f["detail"])
            for f in findings]


def _check_supply_static(ctx: RepoContext) -> list[Finding]:
    out: list[Finding] = []
    bicep = ctx.bicep_text
    src = ctx.src_text
    # SUP-001 container images pinned by digest
    dockerfiles = list(_glob_repo(ctx.root, "**/Dockerfile", "**/*.dockerfile"))
    df_text = "\n".join((_read_text(p) or "") for p in dockerfiles)
    has_digest = bool(DIGEST_RE.search(df_text + bicep + ctx.azure_yaml_text))
    has_latest = bool(LATEST_TAG_RE.search(df_text + bicep))
    if has_latest and not has_digest:
        out.append(_mk_finding("SUP-001", status="must-fix",
            detail=":latest tags found and no digest pins — prod images must be pinned"))
    elif has_digest:
        out.append(_mk_finding("SUP-001", status="pass", detail="Container image digest pinning detected"))
    else:
        out.append(_mk_finding("SUP-001", status="should-fix",
            detail="No digest pin detected (may still be using tags) — review"))
    # SUP-002 bicep modules pinned
    floating = re.findall(r"br:[^']+:latest", bicep)
    out.append(_mk_finding("SUP-002",
        status="must-fix" if floating else "pass",
        detail=f"{len(floating)} module reference(s) using :latest" if floating else "No floating bicep module refs"))
    # SUP-003 dep manifest committed
    has_lock = bool(_glob_repo(ctx.root, "**/package-lock.json", "**/yarn.lock", "**/poetry.lock", "**/Pipfile.lock", "**/requirements*.txt", "**/pyproject.toml", "**/*.csproj"))
    out.append(_mk_finding("SUP-003",
        status="pass" if has_lock else "must-fix",
        detail="Dependency manifest / lock present" if has_lock else "No dependency lock files committed"))
    # SUP-004 SBOM
    has_sbom = bool(re.search(r"sbom|cyclonedx|spdx", ctx.docs_text + ctx.azure_yaml_text, re.I))
    out.append(_mk_finding("SUP-004",
        status="pass" if has_sbom else "should-fix",
        detail="SBOM generation referenced" if has_sbom else "No SBOM generation step documented"))
    # SUP-005 vuln scan
    has_scan = bool(re.search(r"trivy|grype|defender|microsoft[._-]defender|az\s+acr\s+task", ctx.docs_text + ctx.azure_yaml_text, re.I))
    out.append(_mk_finding("SUP-005",
        status="pass" if has_scan else "should-fix",
        detail="Vulnerability scanning referenced" if has_scan else "No vulnerability scan step documented"))
    # SUP-006 ACR scoped private — graph-verified
    g = ctx.bicep_graph
    acrs = g.by_type("Microsoft.ContainerRegistry/registries") if g else []
    if not acrs:
        out.append(_mk_finding("SUP-006", status="not-applicable",
            detail="No Microsoft.ContainerRegistry/registries declared in compiled ARM"))
    else:
        acr_private = [a for a in acrs if (a.get("properties") or {}).get("publicNetworkAccess") == "Disabled"]
        if len(acr_private) == len(acrs):
            out.append(_mk_finding("SUP-006", status="pass",
                detail=f"All {len(acrs)} ACR(s) declare publicNetworkAccess=Disabled"))
        else:
            out.append(_mk_finding("SUP-006", status="should-fix",
                detail=f"{len(acrs) - len(acr_private)}/{len(acrs)} ACR(s) NOT declared publicNetworkAccess=Disabled"))
    # SUP-007 provenance
    has_prov = bool(re.search(r"slsa|provenance|attestation|cosign|notary", ctx.docs_text, re.I))
    out.append(_mk_finding("SUP-007",
        status="pass" if has_prov else "should-fix",
        detail="Provenance/attestation referenced" if has_prov else "No provenance/attestation documented"))
    # ---- SUP-008 / SUP-009: agent skill & tool supply-chain ----------------
    # The skills and tools an agent depends on are part of its supply chain.
    # In production they should be published once as immutable, versioned
    # Foundry artifacts and consumed by pinned version — never force-republished
    # (which deletes prior versions and breaks pinned consumers) and never
    # vendored by cloning source at runtime.
    automation_paths = _glob_repo(
        ctx.root,
        ".github/workflows/*.yml", ".github/workflows/*.yaml",
        "**/*.sh", "**/*.ps1",
    )
    automation_text = ctx.azure_yaml_text + "\n" + "\n".join(
        (_read_text(p) or "") for p in automation_paths
    )
    # SUP-008: force-publish guard. A publish/create command for a skill or
    # tool that carries --force / --overwrite on the same line.
    skill_publish_re = re.compile(
        r"(azd\s+ai\s+skill|az\s+[\w\s.-]*\bskill\b|foundry\s+[\w\s.-]*\b(?:skill|tool(?:box)?)\b)",
        re.I,
    )
    force_re = re.compile(r"(--force|--overwrite)\b", re.I)
    force_hits = [
        ln.strip()
        for ln in automation_text.splitlines()
        if skill_publish_re.search(ln) and force_re.search(ln)
    ]
    if force_hits:
        out.append(_mk_finding("SUP-008", status="should-fix",
            detail=(f"{len(force_hits)} skill/tool publish command(s) use --force/--overwrite — "
                    "force-publish deletes existing immutable versions and breaks pinned "
                    "consumers; publish a new version and promote default_version instead")))
    else:
        out.append(_mk_finding("SUP-008", status="pass",
            detail="No force-published skill/tool commands in committed automation"))
    # SUP-009: pin skill/tool versions for production.
    haystack = "\n".join([automation_text, ctx.spec_text, ctx.docs_text, ctx.src_text])
    usage_re = re.compile(
        r"(azd\s+ai\s+skill|foundry[_-]skill[_-]catalog|foundry[_-]toolbox|\btoolbox\b|mcpServers|mcp[_-]plugin)",
        re.I,
    )
    pin_re = re.compile(
        r"(skill[_-]?version|SkillVersion|default_version\s*[:=]\s*['\"]?[\w.\-]+|tool(?:box)?[_-]?version)",
        re.I,
    )
    uses_skills = bool(usage_re.search(haystack)) or bool(_glob_repo(ctx.root, "skills/**/SKILL.md"))
    has_pin = bool(pin_re.search(haystack))
    if not uses_skills:
        out.append(_mk_finding("SUP-009", status="not-applicable",
            detail="No agent skills/tools referenced in repo"))
    elif has_pin:
        out.append(_mk_finding("SUP-009", status="pass",
            detail="Skill/tool version pinning declared"))
    else:
        out.append(_mk_finding("SUP-009", status="should-fix",
            detail=("Agent skills/tools referenced but no pinned version declared — pin an "
                    "immutable SkillVersion / toolbox version for production and promote "
                    "default_version in a staged rollout")))
    out.extend(_check_mcp_supply(ctx))
    return out


def _check_supply_live(ctx: RepoContext, tiers: dict[int, bool], sub: str | None, rg: str | None) -> tuple[list[Finding], list[EvidenceEntry]]:
    findings: list[Finding] = []
    evidence: list[EvidenceEntry] = []
    if tiers.get(1) and sub and rg:
        acrs = _az_json("acr", "list", "--resource-group", rg, "--subscription", sub)
        evidence.append(EvidenceEntry(ref="E-SUP-102", pillar="supply-chain",
            description="ACR inventory", command=f"az acr list -g {rg}",
            scope=f"sub={sub} rg={rg}", tier=1, captured_at=_utc_now(),
            result="ok" if acrs is not None else "error",
            notes=f"{len(acrs) if isinstance(acrs, list) else 0} registries"))
        if acrs is None:
            findings.append(_not_verified("SUP-102", "acr list failed"))
            findings.append(_not_verified("SUP-103", "acr list failed"))
        elif not acrs:
            findings.append(_mk_finding("SUP-102", status="not-applicable",
                detail="No ACR in target RG", evidence_refs=["E-SUP-102"]))
            findings.append(_mk_finding("SUP-103", status="not-applicable",
                detail="No ACR in target RG", evidence_refs=["E-SUP-102"]))
        else:
            bad_pna = [r for r in acrs if r.get("publicNetworkAccess") != "Disabled"]
            findings.append(_mk_finding("SUP-102",
                status="pass" if not bad_pna else "should-fix",
                detail=f"{len(bad_pna)}/{len(acrs)} ACR(s) allow public access",
                evidence_refs=["E-SUP-102"]))
            findings.append(_not_verified("SUP-103", "Microsoft Defender for ACR check not implemented in v1"))
    else:
        findings.append(_not_verified("SUP-102", "Tier 1 Reader unavailable"))
        findings.append(_not_verified("SUP-103", "Tier 1 Reader unavailable"))
    support_md = ctx.root / "SUPPORT.md"
    support_present = support_md.is_file()
    findings.append(_mk_finding("SUP-101",
        status="pass" if support_present else "must-fix",
        detail=("SUPPORT.md present at repo root" if support_present
                else "SUPPORT.md missing at repo root — apply references/remediation-recipes/SUP-101.md")))
    # ---- v0.3.0 NEW: GOV-103 Defender for Servers / Containers
    if tiers.get(1) and sub:
        srv = _az_json("security", "pricing", "show", "--name", "Containers", "--subscription", sub)
        srv2 = _az_json("security", "pricing", "show", "--name", "VirtualMachines", "--subscription", sub)
        tiers_found = []
        for blob, label in ((srv, "Containers"), (srv2, "VirtualMachines")):
            if isinstance(blob, dict):
                t = (blob.get("properties") or {}).get("pricingTier") or blob.get("pricingTier")
                if t:
                    tiers_found.append(f"{label}={t}")
        evidence.append(EvidenceEntry(ref="E-GOV-103", pillar="supply-chain",
            description="Defender for Servers/Containers plans",
            command=f"az security pricing show --name Containers/VirtualMachines --subscription {sub}",
            scope=f"sub={sub}", tier=1, captured_at=_utc_now(),
            result="ok", notes=", ".join(tiers_found) or "missing"))
        if not tiers_found:
            findings.append(_not_verified("GOV-103", "Defender pricing for Servers/Containers not returned"))
        else:
            has_standard = any("Standard" in t for t in tiers_found)
            findings.append(_mk_finding("GOV-103",
                status="pass" if has_standard else "should-fix",
                detail=f"Defender plans: {tiers_found}",
                evidence_refs=["E-GOV-103"]))
    else:
        findings.append(_not_verified("GOV-103", "Tier 1 Reader unavailable"))
    return findings, evidence


# ---- pillar 10: cost ------------------------------------------------------

# COST-102 / COST-103 consume the reconciliation artifact published by
# `threadlight-consumption-iq` (`reconcile.py` + `reconciliation_emitter.py`).
# This module is a *consumer*: it never recomputes variance, never applies a
# second threshold, never re-evaluates maturity and never talks to Azure. It
# verifies that the bundle it was handed is internally consistent — exact
# schemas, re-derivable digests, ordered timestamps, and evidence that is still
# fresh on today's clock — and then reports the verdicts the reconciler already
# computed, withholding any verdict the artifact's own numbers contradict.
# Anything else is `not-verified`; nothing here can emit `must-fix`.
#
# They are emitted from `_run_pillar` before the cost static analyzer runs, so
# an ARM shape that analyzer cannot parse no longer takes this artifact-only
# evidence down with it.

_COST_RECONCILIATION_SCHEMA = "threadlight-cost-reconciliation/v1"
_COST_ACTUALS_SCHEMA = "threadlight-cost-actuals/v1"
_COST_TOKEN_THRESHOLD_FIELD = "max_token_volume_variance_pct"
_COST_RECONCILE_HINT = (
    "Run `threadlight-consumption-iq actuals` to collect Cost Management evidence, "
    "then `reconcile` to republish specs/cost-reconciliation-manifest.json."
)
_HEX64_RE = re.compile(r"[0-9a-fA-F]{64}")


def _cost_reconciliation_now() -> datetime:
    """Current instant used for the artifact staleness re-check.

    Split out so the staleness gate is injectable: evidence that was mature the
    day it was reconciled goes stale on the wall clock, and tests must be able
    to move that clock without moving the artifact.
    """
    return datetime.now(timezone.utc)


def _canonical_json_sha256(data: Any) -> str | None:
    """SHA-256 over the reconciler's canonical JSON serialization.

    Must match `reconcile.sha256_json` exactly (sort_keys / compact separators /
    ensure_ascii), so key order, whitespace and host encoding cannot change the
    digest of semantically identical evidence.
    """
    try:
        payload = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    except (TypeError, ValueError):
        return None
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _read_cost_artifact(path: Path) -> dict | None:
    """Read one JSON object; absent, undecodable or non-object evidence is None."""
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, ValueError):
        # ValueError covers UnicodeDecodeError: non-UTF-8 bytes on an artifact
        # are unusable evidence, never a crash.
        return None
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _parse_utc_instant(value: Any) -> datetime | None:
    """Parse an ISO-8601 instant that is explicitly UTC; else None."""
    if not isinstance(value, str) or not value:
        return None
    text = value[:-1] + "+00:00" if value[-1] in "Zz" else value
    try:
        parsed = datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        # A naive stamp is an assumption, not an instant; a non-zero offset is
        # not what the producing schemas emit.
        return None
    return parsed


def _is_finite_number(value: Any) -> bool:
    """A JSON number safe to use as a ratio/count — never raises.

    Rejects `bool` (technically an `int`) and any non-numeric type. A JSON
    integer with hundreds of digits is a legal Python `int` that `float()`
    cannot represent — `OverflowError`, not a normal comparison — so hostile
    giant-int evidence is rejected here the same way NaN/infinity are,
    instead of surfacing as a crash the first time something does arithmetic
    on it.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(float(value))
    except (OverflowError, ArithmeticError, ValueError, TypeError):
        return False


def _is_declared_ratio(value: Any) -> bool:
    """A SPEC-declared tolerance: a finite number in [0, 1]."""
    return _is_finite_number(value) and 0.0 <= float(value) <= 1.0


def _fmt_ratio_pct(value: Any) -> str:
    return f"{float(value) * 100:.1f}%" if _is_finite_number(value) else "unknown"


def _fmt_usd(value: Any, decimals: int = 2) -> str:
    return f"${float(value):.{decimals}f}" if _is_finite_number(value) else "unknown"


def _fmt_token_volume(value: Any) -> str:
    return f"{float(value):,.0f}" if _is_finite_number(value) else "unknown"


def _cost_forecast_schema_ok(forecast: dict) -> bool:
    try:
        return tuple(int(x) for x in str(forecast.get("schema_version", "")).split(".")) >= (1, 0)
    except (TypeError, ValueError):
        return False


def _cost_window_staleness(actuals: dict, reconciliation: dict) -> str | None:
    """Re-check the observed window against *today*, not against reconcile time.

    `maturity.window_end_age_days` was evaluated when the artifact was written.
    A pilot that stops collecting keeps that verdict on disk forever, so the
    same declared maximum is re-applied here to the current clock.
    """
    window = actuals.get("window")
    window_end = _parse_utc_instant(window.get("end")) if isinstance(window, dict) else None
    snapshot = reconciliation.get("policy_snapshot")
    max_age = snapshot.get("max_window_end_age_days") if isinstance(snapshot, dict) else None
    if window_end is None:
        return "the actuals window end is missing or is not a UTC instant"
    if not _is_finite_number(max_age) or float(max_age) < 0:
        return "SPEC § 14 declares no usable max_window_end_age_days to age the evidence against"
    age_days = (_cost_reconciliation_now() - window_end).total_seconds() / 86400.0
    if age_days < 0:
        return "the actuals window ends in the future relative to the current clock"
    if age_days > float(max_age):
        return (f"the observed cost window closed {age_days:.1f} day(s) ago, beyond the "
                f"declared {float(max_age):g}-day maximum")
    return None


def _read_cost_reconciliation_bundle(
    ctx: RepoContext,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]] | None:
    """Load and prove the whole reconciliation bundle, or None.

    Returns `(reconciliation, actuals, forecast)` — every document the digests
    in `cost-reconciliation-manifest.json` pin, each read exactly once — or
    None when the bundle is absent, unparseable, of the wrong schema, or no
    longer bound to the forecast/actuals/SPEC it was computed from. The
    returned reconciliation carries `_stale_reason`: None when the evidence is
    still fresh, otherwise a sentence naming why it is not; a caller must never
    report a `pass` on a document with a reason set.

    The actuals are handed back because they are the *canonical* evidence: a
    consumer that needs to re-derive a number (KPI-003's unit cost) must read
    it from the document the digest pinned, not from the reconciliation's own
    restatement of it. Handing it back here means no caller re-reads or
    re-hashes it, so there is exactly one place that decides what "proved"
    means. Nothing is cached between calls — staleness is re-evaluated against
    the clock on every read.

    Only the canonical `specs/` filenames are ever read. `*_ref.path` is
    provenance the reconciler echoed verbatim from its caller; following it
    would let an artifact choose which bytes get hashed (and reach outside the
    repository), which is exactly the property the digests exist to remove.
    Never raises.
    """
    specs = ctx.root / "specs"
    data = _read_cost_artifact(specs / "cost-reconciliation-manifest.json")
    if data is None or data.get("schema") != _COST_RECONCILIATION_SCHEMA:
        return None
    actuals = _read_cost_artifact(specs / "cost-actuals-manifest.json")
    if actuals is None or actuals.get("schema") != _COST_ACTUALS_SCHEMA:
        return None
    forecast = _read_cost_artifact(specs / "cost-manifest.json")
    if forecast is None or not _cost_forecast_schema_ok(forecast):
        return None

    for ref_key, document in (("actuals_ref", actuals), ("forecast_ref", forecast)):
        ref = data.get(ref_key)
        if not isinstance(ref, dict):
            return None
        digest = ref.get("sha256")
        if not isinstance(digest, str):
            return None
        if _canonical_json_sha256(document) != digest.lower():
            return None

    policy_ref = data.get("policy_ref")
    if not isinstance(policy_ref, dict):
        return None
    anchor = policy_ref.get("spec_sha256")
    if not isinstance(anchor, str) or not _HEX64_RE.fullmatch(anchor):
        # A placeholder or truncated anchor cannot prove which SPEC revision
        # gated the verdict, so no threshold in the artifact is a declared one.
        return None
    try:
        spec_bytes = (specs / "SPEC.md").read_bytes()
    except OSError:
        return None
    if hashlib.sha256(spec_bytes).hexdigest() != anchor.lower():
        return None

    reconciled_at = _parse_utc_instant(data.get("generated_at"))
    collected_at = _parse_utc_instant(actuals.get("generated_at"))
    if reconciled_at is None or collected_at is None or reconciled_at < collected_at:
        # A verdict cannot predate the evidence it judges.
        return None

    target_scope = _assessment_target_scope_for_ctx(ctx)
    _actual_sub, _actual_rg, scope_error = _validate_cost_actuals_target_scope(
        actuals, target_scope.subscription_id, target_scope.resource_group
    )
    if scope_error is not None:
        return None

    data["_stale_reason"] = _cost_window_staleness(actuals, data)
    return data, actuals, forecast


def _read_cost_reconciliation(ctx: RepoContext) -> dict[str, Any] | None:
    """The reconciliation document alone, for callers that relay its verdicts.

    Thin wrapper over `_read_cost_reconciliation_bundle` — same proofs, same
    `_stale_reason` contract, same None-on-anything-unprovable behaviour.
    COST-102/COST-103 never re-derive a number, so the pinned actuals and
    forecast are of no use to them. Never raises.
    """
    bundle = _read_cost_reconciliation_bundle(ctx)
    return None if bundle is None else bundle[0]


def _cost_reconciliation_unverified(detail: str) -> list[Finding]:
    return [_mk_finding(fid, status="not-verified", detail=detail)
            for fid in ("COST-102", "COST-103")]


def _check_cost_reconciliation_static(ctx: RepoContext) -> list[Finding]:
    """Emit exactly COST-102 and COST-103 from the reconciliation artifact."""
    data = _read_cost_reconciliation(ctx)
    if data is None:
        return _cost_reconciliation_unverified(
            "No provable specs/cost-reconciliation-manifest.json — absent, unparseable, "
            "wrong schema, or no longer matching the forecast / actuals / SPEC § 14 "
            f"digests it was reconciled from. {_COST_RECONCILE_HINT}")
    stale_reason = data.get("_stale_reason")
    if stale_reason:
        return _cost_reconciliation_unverified(
            f"Reconciled cost evidence is stale — {stale_reason}. {_COST_RECONCILE_HINT}")
    maturity = data.get("maturity")
    maturity_status = maturity.get("status") if isinstance(maturity, dict) else None
    if data.get("status") != "pass" or maturity_status != "pass":
        # `status` mirrors `maturity.status`; either not passing (or the two
        # disagreeing) means the reconciler's own fail-closed evidence gate did
        # not hold, so no verdict inside the artifact is actionable.
        return _cost_reconciliation_unverified(
            f"Reconciliation reports status={data.get('status')!r} / "
            f"maturity={maturity_status!r} — its fail-closed maturity gate has not passed, "
            f"so its verdicts are not actionable. {_COST_RECONCILE_HINT}")
    return [_check_cost_102(data), _check_cost_103(data)]


def _cost_reconciliation_findings(ctx: RepoContext) -> list[Finding]:
    """COST-102/COST-103 with a last-resort guard around the artifact reader.

    `_check_cost_reconciliation_static` is contractually non-raising, but it now
    runs OUTSIDE the pillar-level fail-closed guard so that the cost static
    analyzer cannot take it down. That trade must not be one-directional: an
    unexpected JSON shape here would otherwise abort the whole assessment
    before any cost control ran. Same narrowed shape-mismatch family as
    `_run_pillar`, plus `ArithmeticError` (covers `OverflowError`) as a
    last-resort net around a hostile 400-digit JSON integer that reaches a
    numeric conversion `_is_finite_number` did not gate — belt-and-suspenders,
    since every ratio conversion in this artifact is already gated through it.
    The degrade is `not-verified` (these findings are tier-3 advisory and can
    never gate go-live, so there is nothing to fail closed).
    """
    try:
        return _check_cost_reconciliation_static(ctx)
    except (AttributeError, TypeError, KeyError, ValueError, IndexError,
            ArithmeticError) as exc:
        print(f"[warn] cost reconciliation artifact reader raised "
              f"{type(exc).__name__}: {exc} — reporting not-verified",
              file=sys.stderr)
        return _cost_reconciliation_unverified(
            f"The reconciliation artifact could not be read ({type(exc).__name__}: {exc}), "
            f"so its verdicts are not evidence. {_COST_RECONCILE_HINT}")


def _check_cost_102(data: dict) -> Finding:
    """Relay the reconciler's cost-variance verdict; never re-threshold it."""
    totals = data.get("totals")
    variance = totals.get("variance_pct") if isinstance(totals, dict) else None
    if not isinstance(totals, dict) or not (variance is None or _is_finite_number(variance)):
        return _not_verified("COST-102",
            "Reconciliation totals.variance_pct is malformed — a cost variance that is not "
            f"a finite number is not evidence. {_COST_RECONCILE_HINT}")
    snapshot = data.get("policy_snapshot")
    tolerance = snapshot.get("max_forecast_variance_pct") if isinstance(snapshot, dict) else None
    if not _is_declared_ratio(tolerance):
        return _not_verified("COST-102",
            "SPEC § 14 declares no usable max_forecast_variance_pct (expected a ratio between "
            "0 and 1), so there is no declared tolerance to report against.")
    status = data.get("variance_status")
    if status == "not-verified":
        return _not_verified("COST-102",
            "Reconciliation reports variance_status=not-verified — the observed and forecast "
            "sides were not comparable (for example an incomparable price basis). "
            f"{_COST_RECONCILE_HINT}")
    if status not in ("pass", "should-fix"):
        return _not_verified("COST-102",
            f"Reconciliation reports an unrecognized variance_status={status!r}; only the "
            "reconciler may decide this verdict.")
    if variance is None:
        return _not_verified("COST-102",
            f"Reconciliation reports variance_status={status!r} with no computable "
            "totals.variance_pct (a zero, negative or unknown forecast baseline), so the "
            "tolerance comparison it claims cannot be shown.")
    observed = _fmt_ratio_pct(variance)
    declared = _fmt_ratio_pct(tolerance)
    expected = "pass" if abs(float(variance)) <= float(tolerance) else "should-fix"
    if status != expected:
        # The verdict is still consumed, never recomputed — this does not
        # re-threshold anything, it only refuses to *relay* a verdict the
        # artifact's own numbers contradict. Reporting `pass` on a 400%
        # overspend because a field says so would launder a broken (or
        # tampered) reconciler into a green cost control, and relaying the
        # mirror-image `should-fix` would raise a false alarm on evidence
        # nobody can reproduce. Withholding is the only safe direction: this
        # can only ever turn a decided verdict into `not-verified`.
        return _not_verified("COST-102",
            f"Withheld — the reconciliation verdict contradicts its numeric variance/tolerance: "
            f"it reports variance_status={status!r} while observed cost variance {observed} is "
            f"{'within' if expected == 'pass' else 'outside'} the SPEC § 14 declared tolerance "
            f"{declared} (policy_snapshot.max_forecast_variance_pct), which supports "
            f"{expected!r}. The artifact is internally inconsistent, so neither verdict is "
            f"evidence. {_COST_RECONCILE_HINT}")
    if status == "pass":
        return _mk_finding("COST-102", status="pass",
            detail=(f"Observed cost variance {observed} is within the SPEC § 14 declared "
                    f"tolerance {declared} (policy_snapshot.max_forecast_variance_pct), per "
                    "specs/cost-reconciliation-manifest.json."))
    return _mk_finding("COST-102", status="should-fix",
        detail=(f"Observed cost variance {observed} exceeds the SPEC § 14 declared tolerance "
                f"{declared} (policy_snapshot.max_forecast_variance_pct). Review "
                "docs/cost-reconciliation.md, then re-project or re-baseline with "
                "threadlight-consumption-iq."))


def _check_cost_103(data: dict) -> Finding:
    """Relay the reconciler's PAYG/PTU driver verdict — a token-volume question.

    The tolerance is `max_token_volume_variance_pct`, never the cost tolerance:
    a workload absorbs far more volume drift than cost drift before a reserved
    capacity recommendation stops holding. No dollar figure belongs here.
    """
    drivers = data.get("drivers")
    driver = drivers.get("payg_ptu") if isinstance(drivers, dict) else None
    if not isinstance(driver, dict):
        return _not_verified("COST-103",
            "Reconciliation carries no drivers.payg_ptu block, so no PAYG/PTU recommendation "
            f"was evaluated against observed volume. {_COST_RECONCILE_HINT}")
    if driver.get("threshold_field") != _COST_TOKEN_THRESHOLD_FIELD:
        return _not_verified("COST-103",
            f"drivers.payg_ptu does not declare threshold_field={_COST_TOKEN_THRESHOLD_FIELD!r}; "
            "a PAYG/PTU verdict measured against any other threshold applies the wrong unit.")
    status = driver.get("status")
    if status == "not-verified":
        return _not_verified("COST-103",
            "Reconciliation reports drivers.payg_ptu status=not-verified — no explicit PAYG/PTU "
            "recommendation, or no attributable observed token volume for it. A reserved "
            "capacity decision is never inferred.")
    if status not in ("pass", "should-fix"):
        return _not_verified("COST-103",
            f"Reconciliation reports an unrecognized drivers.payg_ptu status={status!r}; only "
            "the reconciler may decide this verdict.")
    threshold = driver.get("threshold_pct")
    if not _is_declared_ratio(threshold):
        return _not_verified("COST-103",
            f"SPEC § 14 declares no usable {_COST_TOKEN_THRESHOLD_FIELD} (expected a ratio "
            "between 0 and 1), so the observed volume has no declared band to sit in.")
    # Driver threshold integrity: `drivers.payg_ptu.threshold_pct` must be the
    # *same producer value* as `policy_snapshot.max_token_volume_variance_pct`
    # — the SPEC-anchored figure every other reconciled control reads its
    # tolerance from. A driver free to declare its own number independent of
    # the snapshot could carry a threshold nobody anchored to SPEC § 14 (or
    # one silently drifted from it), which would make the "declared band" this
    # finding reports against unfalsifiable. Missing or mismatched is an
    # internal inconsistency in the artifact, not a variance verdict, so it is
    # withheld before the band comparison below ever runs.
    snapshot = data.get("policy_snapshot")
    snapshot_threshold = (
        snapshot.get(_COST_TOKEN_THRESHOLD_FIELD) if isinstance(snapshot, dict) else None
    )
    if not _is_declared_ratio(snapshot_threshold):
        return _not_verified("COST-103",
            f"Internal inconsistency — SPEC § 14 policy_snapshot.{_COST_TOKEN_THRESHOLD_FIELD} "
            "is missing or is not a usable ratio in [0, 1], so drivers.payg_ptu.threshold_pct "
            f"has no SPEC-anchored value to verify against. {_COST_RECONCILE_HINT}")
    if float(snapshot_threshold) != float(threshold):
        return _not_verified("COST-103",
            "Internal inconsistency — drivers.payg_ptu.threshold_pct "
            f"({_fmt_ratio_pct(threshold)}) does not match the SPEC § 14 declared "
            f"policy_snapshot.{_COST_TOKEN_THRESHOLD_FIELD} ({_fmt_ratio_pct(snapshot_threshold)}); "
            "the driver threshold is not the same producer value as the policy snapshot it must "
            f"mirror, so neither figure is trustworthy as the declared band. {_COST_RECONCILE_HINT}")
    forecast_tokens = driver.get("forecast_monthly_tokens")
    observed_tokens = driver.get("observed_monthly_tokens")
    if not _is_finite_number(forecast_tokens) or not _is_finite_number(observed_tokens):
        return _not_verified("COST-103",
            "Reconciliation reports a PAYG/PTU verdict without finite forecast and observed "
            f"monthly token volumes to support it. {_COST_RECONCILE_HINT}")
    volume_variance = driver.get("observed_volume_variance_pct")
    if not _is_finite_number(volume_variance):
        return _not_verified("COST-103",
            "drivers.payg_ptu carries no finite observed_volume_variance_pct, so the verdict "
            f"cannot be shown to sit inside (or outside) its declared band. {_COST_RECONCILE_HINT}")
    volumes = (f"observed {_fmt_token_volume(observed_tokens)} vs forecast "
               f"{_fmt_token_volume(forecast_tokens)} monthly tokens "
               f"({_fmt_ratio_pct(volume_variance)} volume variance)")
    band = f"{_fmt_ratio_pct(threshold)} ({_COST_TOKEN_THRESHOLD_FIELD})"
    expected = "pass" if abs(float(volume_variance)) <= float(threshold) else "should-fix"
    if status != expected:
        # Same withholding rule as COST-102, on the volume axis: a driver
        # verdict that its own observed_volume_variance_pct does not support is
        # not evidence in either direction, and a reserved-capacity decision is
        # far too expensive to take from a self-contradicting artifact.
        return _not_verified("COST-103",
            f"Withheld — the reconciliation verdict contradicts its numeric variance/tolerance: "
            f"drivers.payg_ptu reports status={status!r} while {volumes} is "
            f"{'inside' if expected == 'pass' else 'outside'} the SPEC § 14 declared band "
            f"{band}, which supports {expected!r}. {_COST_RECONCILE_HINT}")
    if status == "pass":
        return _mk_finding("COST-103", status="pass",
            detail=(f"PAYG/PTU recommendation still holds at observed volume: {volumes}, inside "
                    f"the SPEC § 14 declared band {band}."))
    return _mk_finding("COST-103", status="should-fix",
        detail=(f"Observed token volume left the declared band {band}: {volumes}. Rerun the "
                "PAYG/PTU analysis at observed volume with threadlight-consumption-iq — the "
                "reserved capacity decision needs the full sizing model, not a variance ratio."))


# Pricing plan words and the Foundry deployment types that imply one.
# Standard/GlobalStandard/DataZoneStandard are pay-as-you-go; the *Provisioned*
# types are PTU: https://learn.microsoft.com/azure/foundry/foundry-models/concepts/deployment-types
_PRICING_PLAN_RE = re.compile(
    r"\b(?P<plan>payg|pay[- ]as[- ]you[- ]go|ptu|provisioned[- ]throughput(?:[- ]units?)?|"
    r"mixed|(?:global|datazone|data[- ]zone)?\s?standard|(?:global|datazone)?provisioned(?:managed)?)\b",
    re.I)
_SPEC_SECTION_RE = r"^##+\s*{num}\.?\s[^\n]*\n(.*?)(?=^##\s+\d|\Z)"


def _spec_section(spec: str, num: str) -> str:
    m = re.search(_SPEC_SECTION_RE.format(num=re.escape(num)), spec, re.M | re.S)
    return m.group(1) if m else ""


def _spec_pricing_plan(spec: str) -> str:
    """Where the SPEC declares its PAYG / PTU plan, or "" when it does not.

    The design template has no § 10 cost section (§ 10 is Trigger & Run Model):
    the plan is the deployment type on the § 7b `Capacity (TPM)` line, and the
    cost model is § 14 Value Model. A legacy `## 10 Cost/Pricing` section and
    an explicit `pricing_plan:` field are still honoured. Template lines that
    are unfilled (`e.g. …`, or alternatives joined by `|`) do not count.
    """
    candidates: list[tuple[str, str]] = []
    legacy = re.search(r"^##+\s*§?\s*10\.?\s*[—-]?\s*(?:Cost|Pricing)[^\n]*\n(.*?)(?=^##\s|\Z)",
                       spec, re.I | re.M | re.S)
    if legacy:
        candidates.append(("§ 10 Cost", legacy.group(1)))
    for line in re.findall(r"^[^\n]*\b(?:pricing[ _-]plan|selected plan)\b[^\n]*$", spec, re.I | re.M):
        candidates.append(("pricing plan", line))
    for line in re.findall(r"^[^\n]*\bCapacity\b[^\n]*$", _spec_section(spec, "7b"), re.I | re.M):
        candidates.append(("§ 7b Capacity", line))
    for label, text in candidates:
        for line in text.splitlines():
            value = line.split(":", 1)[1] if ":" in line else line
            value = value.strip().strip("*").strip()
            if not value or re.match(r"\[?\s*e\.g\.", value, re.I):
                continue
            if re.search(r"`\s*\|\s*`|<[^>]+\|[^>]+>", value):
                continue
            m = _PRICING_PLAN_RE.search(value)
            if m:
                return f"{label} ({m.group('plan').strip()})"
    return ""


def _check_cost_static(ctx: RepoContext) -> list[Finding]:
    out: list[Finding] = []
    spec = ctx.spec_text
    plan = _spec_pricing_plan(spec)
    out.append(_mk_finding("COST-001",
        status="pass" if plan else "must-fix",
        detail=(f"Pricing plan declared in SPEC: {plan}" if plan else
                "No pricing plan (PAYG / PTU / mixed, or the deployment SKU in § 7b Capacity) "
                "declared in SPEC — pricing plan undocumented")))
    has_budget = bool(re.search(r"budget|cost[_ -]?alert|threshold[_ -]?\$|EUR\s+\d", spec + ctx.bicep_text, re.I))
    out.append(_mk_finding("COST-002",
        status="pass" if has_budget else "must-fix",
        detail="Budget threshold(s) referenced" if has_budget else "No budget threshold declared"))
    has_owner = bool(re.search(r"cost[_ -]?owner|finance[_ -]?owner|finops", spec, re.I))
    out.append(_mk_finding("COST-003",
        status="pass" if has_owner else "should-fix",
        detail="Cost owner documented" if has_owner else "No cost owner named in SPEC"))
    has_scale = bool(re.search(r"minReplicas\s*:\s*0|minReplica\s*:\s*0|scale[_ -]?to[_ -]?zero", ctx.bicep_text, re.I))
    out.append(_mk_finding("COST-004",
        status="pass" if has_scale else "should-fix",
        detail="Scale-to-zero configured" if has_scale else "No scale-to-zero / idle scale-down in compute"))
    # COST-005 — cost-projection artefact present and fresh (tightened v0.6.0)
    # NOTE: previously checked only docs/cost-projection.md existence (and ARM tag
    # coverage in early code). Now requires BOTH artefacts AND a freshness check:
    #   1. docs/cost-projection.md exists
    #   2. specs/cost-manifest.json exists with schema_version >= "1.0"
    #   3. manifest generated_at within 30 days of AZURE_LAST_DEPLOY_AT (or now)
    cost_projection_md = ctx.root / "docs" / "cost-projection.md"
    cost_manifest_path = ctx.root / "specs" / "cost-manifest.json"
    has_md = cost_projection_md.exists()
    manifest_data: dict | None = None
    if cost_manifest_path.exists():
        try:
            manifest_data = json.loads(cost_manifest_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            manifest_data = None
    # Check schema_version >= "1.0"
    schema_ok = False
    if manifest_data:
        sv = manifest_data.get("schema_version", "")
        try:
            schema_ok = tuple(int(x) for x in str(sv).split(".")) >= (1, 0)
        except (ValueError, TypeError):
            schema_ok = False
    # Check freshness: generated_at within 30 days of reference time
    fresh = False
    if manifest_data and schema_ok:
        gen_at = manifest_data.get("generated_at", "")
        last_deploy = ctx.azd_env.get("AZURE_LAST_DEPLOY_AT", "")
        try:
            gen_dt = datetime.fromisoformat(gen_at.replace("Z", "+00:00"))
            if last_deploy:
                ref_dt = datetime.fromisoformat(last_deploy.replace("Z", "+00:00"))
            else:
                ref_dt = datetime.now(timezone.utc)
            age_days = abs((ref_dt - gen_dt).total_seconds()) / 86400.0
            fresh = age_days <= 30.0
        except (ValueError, TypeError):
            fresh = False
    if has_md and schema_ok and fresh:
        out.append(_mk_finding("COST-005", status="pass",
            detail="docs/cost-projection.md + specs/cost-manifest.json present and fresh (≤30 days)"))
    elif not has_md:
        out.append(_mk_finding("COST-005", status="should-fix",
            detail="docs/cost-projection.md missing — run threadlight-consumption-iq to generate"))
    elif manifest_data is None:
        out.append(_mk_finding("COST-005", status="should-fix",
            detail="specs/cost-manifest.json missing or unreadable — run threadlight-consumption-iq"))
    elif not schema_ok:
        sv_val = manifest_data.get("schema_version") if manifest_data else "n/a"
        out.append(_mk_finding("COST-005", status="should-fix",
            detail=f"specs/cost-manifest.json schema_version is {sv_val!r}; expected >= '1.0'"))
    else:
        out.append(_mk_finding("COST-005", status="should-fix",
            detail="specs/cost-manifest.json is stale (>30 days since last deploy); re-run threadlight-consumption-iq"))

    # COST-006 — unaddressed cost recommendations in specs/cost-manifest.json
    # NOTE: if cost-manifest.json is missing, status=not-verified with a pointer to
    # threadlight-consumption-iq. Otherwise walks recommendations[] and emits
    # must-fix (>$100/mo), should-fix (>$25/mo), or pass.
    if manifest_data is None:
        out.append(_mk_finding("COST-006", status="not-verified",
            detail="Run threadlight-consumption-iq to populate cost-manifest.json before scoring COST-006."))
    else:
        recs = manifest_data.get("recommendations") if isinstance(manifest_data, dict) else None
        if recs is None:
            out.append(_mk_finding("COST-006", status="not-verified",
                detail="Run threadlight-consumption-iq to populate cost-manifest.json before scoring COST-006."))
        elif not recs:
            out.append(_mk_finding("COST-006", status="pass",
                detail="No unaddressed cost recommendations found in specs/cost-manifest.json."))
        else:
            must_fix_items: list[str] = []
            should_fix_items: list[str] = []
            info_items: list[str] = []
            for rec in recs:
                try:
                    savings = float(rec.get("monthly_savings_usd", 0) or 0)
                except (ValueError, TypeError):
                    savings = 0.0
                label = rec.get("logical_name") or rec.get("resource_id", "unknown")
                if savings > 100:
                    must_fix_items.append(f"{label} (${savings:.0f}/mo)")
                elif savings > 25:
                    should_fix_items.append(f"{label} (${savings:.0f}/mo)")
                else:
                    info_items.append(f"{label} (${savings:.0f}/mo)")
            if must_fix_items:
                out.append(_mk_finding("COST-006", status="must-fix",
                    detail=(f"{len(must_fix_items)} recommendation(s) with >$100/mo savings unapplied: "
                            f"{', '.join(must_fix_items[:3])}"
                            + (" …" if len(must_fix_items) > 3 else ""))))
            elif should_fix_items:
                out.append(_mk_finding("COST-006", status="should-fix",
                    detail=(f"{len(should_fix_items)} recommendation(s) with >$25/mo savings unapplied: "
                            f"{', '.join(should_fix_items[:3])}"
                            + (" …" if len(should_fix_items) > 3 else ""))))
            else:
                out.append(_mk_finding("COST-006", status="pass",
                    detail=(f"{len(info_items)} low-savings recommendation(s) (<$25/mo) — advisory only; "
                            "review docs/cost-projection.md for details")))

    # COST-007 — vNext meter coverage. Reads the cost manifest's meter_coverage +
    # per-line pricing_status (added by threadlight-consumption-iq's cost_api).
    #   * any certain detected resource/meter line pricing_status=not-priceable → must-fix
    #   * meter_coverage.status=not-verified (and nothing not-priceable)        → not-verified
    #   * coverage complete AND every line priced                               → pass
    # A v1 manifest with no meter_coverage key is treated as not-verified (the
    # vNext projection has not been run), so COST-005/006 outcomes are untouched.
    out.append(_check_cost_007(manifest_data))
    out.append(_check_cost_008(ctx))
    return out


TOKEN_ECONOMICS_REF = "skills/threadlight-consumption-iq/references/token-economics/README.md"


def _scan_token_budget(spec_text: str) -> dict[str, str] | None:
    """Return the `token_budget:` keys declared in SPEC § 12, or None if absent."""
    m = re.search(r"^##\s*12\.?\s+Production\s+Readiness[^\n]*\n(.*?)(?=^##\s|\Z)", spec_text, re.I | re.S | re.M)
    if not m:
        return None
    block = re.search(r"^([ \t]*)token_budget:[ \t]*(?:#.*)?$\n((?:\1[ \t]+\S.*\n?)*)", m.group(1), re.M)
    if not block:
        return None
    out: dict[str, str] = {}
    for line in block.group(2).splitlines():
        kv = re.match(r"\s*([a-z_]+):\s*([^#]*)", line)
        if kv and kv.group(2).strip():
            out[kv.group(1)] = kv.group(2).strip().strip("`'\"")
    return out


def _check_cost_008(ctx: RepoContext) -> "Finding":
    budget = _scan_token_budget(ctx.spec_text)
    if budget is None:
        return _mk_finding("COST-008", status="not-verified",
            detail=("No SPEC § 12 token_budget declared (tool surface, cache strategy, output "
                    f"budget, measured evidence). Advisory; see {TOKEN_ECONOMICS_REF}."))
    declared = ", ".join(f"{k}={budget[k]}" for k in ("tool_surface", "cache_strategy", "max_output_tokens")
                         if k in budget) or "no levers named"
    evidence = budget.get("evidence", "")
    root = ctx.root.resolve()
    path = (root / evidence).resolve() if evidence else None
    if not evidence or Path(evidence).is_absolute() or path is None or root not in path.parents or not path.is_file():
        return _mk_finding("COST-008", status="not-verified",
            detail=(f"SPEC § 12 token_budget declared ({declared}) but not measured: evidence "
                    f"{evidence or '(none)'} is not a file in the repository. Advisory; measure per-task "
                    f"usage joined with eval outcomes, see {TOKEN_ECONOMICS_REF}."))
    return _mk_finding("COST-008", status="pass",
        detail=(f"SPEC § 12 token_budget declared ({declared}) with measurement at {evidence} "
                "(advisory: a measurement is present; no savings are inferred)."),
        evidence_refs=[evidence])


def _check_cost_007(manifest_data: dict | None) -> "Finding":
    if not isinstance(manifest_data, dict) or "meter_coverage" not in manifest_data:
        return _mk_finding("COST-007", status="not-verified",
            detail="No vNext meter_coverage in specs/cost-manifest.json — run "
                   "threadlight-consumption-iq (cost_api) to project meter coverage.")

    coverage = manifest_data.get("meter_coverage") or {}
    not_priceable: list[str] = []
    for line in (manifest_data.get("resources") or []):
        if isinstance(line, dict) and line.get("pricing_status") == "not-priceable":
            not_priceable.append(str(line.get("logical_name") or line.get("resource_kind") or "resource"))
    for line in (manifest_data.get("meters") or []):
        if isinstance(line, dict) and line.get("pricing_status") == "not-priceable":
            not_priceable.append(str(line.get("meter_kind") or "meter"))

    if not_priceable:
        return _mk_finding("COST-007", status="must-fix",
            detail=(f"{len(not_priceable)} detected cost line(s) are not-priceable "
                    f"(no retail rate): {', '.join(not_priceable[:5])}"
                    + (" …" if len(not_priceable) > 5 else "")
                    + ". Add a dated fixture rate or a meter projector."))

    if coverage.get("status") == "not-verified":
        return _mk_finding("COST-007", status="not-verified",
            detail="Meter coverage is not-verified — at least one selected meter "
                   "has no declared monthly volume. Complete SPEC § 12 volumes.")

    return _mk_finding("COST-007", status="pass",
        detail="Meter coverage complete — every detected resource/meter line is priced.")


def _check_cost_live(ctx: RepoContext, tiers: dict[int, bool], sub: str | None, rg: str | None) -> tuple[list[Finding], list[EvidenceEntry]]:
    findings: list[Finding] = []
    evidence: list[EvidenceEntry] = []
    if not tiers.get(3) or not sub or not rg:
        for fid in ("COST-101", "COST-104", "COST-105"):
            findings.append(_not_verified(fid, "Tier 3 Cost Management Reader unavailable"))
        return findings, evidence
    budgets = _az_json("consumption", "budget", "list", "--resource-group", rg, "--subscription", sub)
    evidence.append(EvidenceEntry(ref="E-COST-101", pillar="cost",
        description="Budgets on target RG", command=f"az consumption budget list -g {rg}",
        scope=f"sub={sub} rg={rg}", tier=3, captured_at=_utc_now(),
        result="ok" if budgets is not None else "error",
        notes=f"{len(budgets) if isinstance(budgets, list) else 0} budgets"))
    if budgets is None:
        findings.append(_not_verified("COST-101", "budget list failed"))
    else:
        findings.append(_mk_finding("COST-101",
            status="pass" if budgets else "must-fix",
            detail=f"{len(budgets)} budget(s) wired" if budgets else "No budget alerts wired",
            evidence_refs=["E-COST-101"]))
    # COST-102 / COST-103 are artifact-driven and emitted once by
    # `_run_pillar` (ahead of the cost static analyzer); the live probe adds no
    # Cost Management query for them and must not restate them here.
    # COST-104 orphaned check skipped
    findings.append(_not_verified("COST-104", "Orphaned resource detection not implemented in v1"))
    # COST-105 tags applied (compare bicep vs deployed)
    res = _az_json("resource", "list", "--resource-group", rg, "--subscription", sub)
    if isinstance(res, list) and res:
        with_tags = [r for r in res if r.get("tags")]
        findings.append(_mk_finding("COST-105",
            status="pass" if len(with_tags) >= 0.8 * len(res) else "should-fix",
            detail=f"{len(with_tags)}/{len(res)} resources tagged",
            evidence_refs=["E-COST-101"]))
    else:
        findings.append(_not_verified("COST-105", "resource list returned no items"))
    return findings, evidence


# ---- pillar 11: reliability -----------------------------------------------

def _operational_evidence():
    repo = Path(__file__).resolve().parents[3]
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    from skills._shared import operational_evidence
    return operational_evidence


def _check_reliability_static(ctx: RepoContext) -> list[Finding]:
    out: list[Finding] = []
    spec = ctx.spec_text
    rto = ctx.spec_12.get("rto")
    rpo = ctx.spec_12.get("rpo")
    out.append(_mk_finding("REL-001",
        status="pass" if rto and rpo else "must-fix",
        detail=f"RTO={rto} RPO={rpo}" if (rto and rpo) else "SPEC sec 12 missing RTO/RPO"))
    # REL-002 multi-region if RTO < 4h
    needs_multi = False
    if rto and re.search(r"\b([0-3])\s*h\b|\b\d+\s*m\b|\b\d+\s*min", rto, re.I):
        needs_multi = True
    has_multi = bool(re.search(r"location\s*:\s*var\.\w+|secondaryLocation|geoRedundant|paired[_ -]?region", ctx.bicep_text + spec, re.I))
    if needs_multi:
        out.append(_mk_finding("REL-002",
            status="pass" if has_multi else "must-fix",
            detail="Multi-region plan present (RTO requires)" if has_multi else "RTO requires multi-region but no plan found"))
    else:
        out.append(_mk_finding("REL-002",
            status="pass" if has_multi else "should-fix",
            detail="Multi-region or unspecified RTO" if has_multi else "Single-region acceptable for declared RTO"))
    has_backup = bool(re.search(r"backup|recoveryServicesVault|Microsoft\.RecoveryServices", ctx.bicep_text + spec + ctx.docs_text, re.I))
    out.append(_mk_finding("REL-003",
        status="pass" if has_backup else "must-fix",
        detail="Backup/restore referenced" if has_backup else "No backup/restore documented"))
    has_caphost = bool(re.search(r"capacity[_ -]?host|caphost|capacityHost", spec + ctx.bicep_text, re.I))
    out.append(_mk_finding("REL-004",
        status="pass" if has_caphost else "should-fix",
        detail="Capacity host lifecycle considered" if has_caphost else "No capacity host lifecycle plan"))
    has_failures = bool(re.search(r"failure[_ -]?mode|chaos|fault[_ -]?injection", spec, re.I))
    out.append(_mk_finding("REL-005",
        status="pass" if has_failures else "should-fix",
        detail="Failure modes catalogued in SPEC" if has_failures else "No failure modes catalogued"))
    # REL-006 — graph-verified health probes on ACA/Web sites
    g = ctx.bicep_graph
    aca_apps = g.by_type("Microsoft.App/containerApps") if g else []
    web_sites = g.by_type("Microsoft.Web/sites") if g else []
    aca_with_probes = []
    for a in aca_apps:
        containers = (((a.get("properties") or {}).get("template") or {}).get("containers") or [])
        if any(c.get("probes") for c in containers):
            aca_with_probes.append(a)
    web_with_probes = [w for w in web_sites if (w.get("properties") or {}).get("siteConfig", {}).get("healthCheckPath")]
    total_compute = len(aca_apps) + len(web_sites)
    has_probes = (total_compute == 0) or (len(aca_with_probes) == len(aca_apps) and len(web_with_probes) == len(web_sites))
    if total_compute == 0:
        out.append(_mk_finding("REL-006", status="not-applicable",
            detail="No ACA or Web Sites declared in compiled ARM — no probes to configure"))
    elif has_probes:
        out.append(_mk_finding("REL-006", status="pass",
            detail=f"Health probes configured on all {total_compute} compute resource(s) "
                   f"(aca={len(aca_with_probes)}/{len(aca_apps)}, web={len(web_with_probes)}/{len(web_sites)})"))
    else:
        missing_aca = len(aca_apps) - len(aca_with_probes)
        missing_web = len(web_sites) - len(web_with_probes)
        out.append(_mk_finding("REL-006", status="should-fix",
            detail=f"Health probes missing on {missing_aca + missing_web} compute resource(s) "
                   f"(aca_missing={missing_aca}, web_missing={missing_web})"))
    drill_files = list(_glob_repo(ctx.root,
        "docs/**/restore-drill*.md", "docs/**/restore-drill*.json",
        "docs/restore-drills/*.md", "docs/restore-drills/*.json",
        "tests/restore-drill*.md", "tests/restore-drill*.json",
        "**/RESTORE-DRILL*.md", "evidence/**/restore-drill*.*"))
    scope = getattr(ctx, "assessment_target_scope", None) or _resolve_assessment_target_scope(
        manifest=ctx.manifest, azd_env=getattr(ctx, "azd_env", {}))
    status, detail = _operational_evidence().restore(
        ctx.root, drill_files, scope.subscription_id, scope.resource_group)
    out.append(_mk_finding("REL-007", status=status, detail=detail))
    out.extend(_check_resilience_posture(ctx))
    return out


_LONG_TURN_RE = re.compile(
    r"long[- ]running|background[- ]response|turns? (?:can|may|will) (?:take|run|last)"
    r"|>\s*2\s*min|resilient_background", re.I)
_STORE_RE = re.compile(r"[\"']?store[\"']?\s*[:=]\s*(?:True|true)")
_BACKGROUND_RE = re.compile(r"[\"']?background[\"']?\s*[:=]\s*(?:True|true)")
_RESILIENT_RE = re.compile(r"resilient_background\s*=\s*True")
_FENCE_RE = re.compile(r"recovery_scope|effect_scope|idempotency[_-]key|conversation_chain_metadata|watermark", re.I)
_CRASH_EVIDENCE_GLOBS = ("evidence/**/crash*.json", "docs/**/crash*.json", "tests/**/crash*.json")
_CRASH_EVIDENCE_DAYS = 90


def _check_resilience_posture(ctx) -> list[Finding]:
    """REL-009..013 are repository inventory; REL-014 needs executed hosted crash evidence.

    Applies when SPEC or code declares long-running turns. Inventory never proves
    recovery: only a hosted crash test of the current image can satisfy REL-014.
    """
    spec, docs = getattr(ctx, "spec_text", "") or "", getattr(ctx, "docs_text", "") or ""
    src = getattr(ctx, "src_text", "") or ""
    ids = ("REL-009", "REL-010", "REL-011", "REL-012", "REL-013", "REL-014")
    if not (_LONG_TURN_RE.search(spec) or _RESILIENT_RE.search(src) or _BACKGROUND_RE.search(src)):
        return [_mk_finding(fid, "not-applicable", "inventory: no long-running turns declared or implemented")
                for fid in ids]
    out: list[Finding] = []
    background = bool(_STORE_RE.search(src) and _BACKGROUND_RE.search(src))
    out.append(_mk_finding("REL-009", "pass" if background else "must-fix",
        "inventory: callers send store=true and background=true" if background else
        "inventory: long turns found but no store=true + background=true request; a turn that outlives "
        "its connection is lost"))
    resilient = bool(_RESILIENT_RE.search(src))
    labelled = "not crash-resilient" in (spec + "\n" + docs).lower()
    if resilient:
        out.append(_mk_finding("REL-010", "pass", "inventory: ResponsesServerOptions(resilient_background=True)"))
    elif labelled:
        out.append(_mk_finding("REL-010", "pass",
            "inventory: honestly labelled 'not crash-resilient'; a crash leaves the response non-terminal"))
    else:
        out.append(_mk_finding("REL-010", "must-fix",
            "inventory: no resilient_background=True and no 'not crash-resilient' label"))
    if not resilient:
        for fid in ("REL-011", "REL-012"):
            out.append(_mk_finding(fid, "not-applicable", "inventory: crash recovery not enabled"))
    else:
        branch = all(marker in src for marker in (".checkpoint()", "is_recovery", "persisted_response"))
        out.append(_mk_finding("REL-011", "pass" if branch else "must-fix",
            "inventory: stream.checkpoint() and an is_recovery / persisted_response branch" if branch else
            "inventory: resilient host without stream.checkpoint() plus an is_recovery / persisted_response "
            "branch reruns whole turns"))
        fenced = bool(_FENCE_RE.search(src))
        out.append(_mk_finding("REL-012", "pass" if fenced else "must-fix",
            "inventory: idempotency key or watermark present (recovery is at-least-once handler entry)"
            if fenced else "inventory: recovery re-enters the handler (at-least-once); no idempotency key or "
            "watermark fences its effects"))
    reconciler = bool(re.search(r"reconcil", src + docs, re.I) and re.search(r"deadline", src + docs, re.I))
    out.append(_mk_finding("REL-013", "pass" if reconciler else "should-fix",
        "inventory: reconciler with per-job deadline" if reconciler else
        "inventory: no reconciler with a per-job deadline; a stopped session or ghost response hangs callers"))
    out.append(_rel_014(ctx) if resilient else
               _mk_finding("REL-014", "not-applicable", "executed hosted evidence: crash recovery not enabled"))
    return out


def _rel_014(ctx) -> Finding:
    current = {v for k, v in (getattr(ctx, "azd_env", {}) or {}).items()
               if k.startswith("SERVICE_") and k.endswith("_IMAGE_NAME") and v}
    files = _glob_repo(ctx.root, *_CRASH_EVIDENCE_GLOBS)
    local_only, problems = False, []
    now = datetime.now(timezone.utc)
    for path in files:
        rel = path.relative_to(ctx.root).as_posix()
        record = _read_json(path)
        if not isinstance(record, dict):
            continue
        if record.get("evidence") != "hosted":
            local_only = True
            continue
        replay = record.get("replay") or {}
        try:
            captured = datetime.fromisoformat(str(record.get("captured_at")))
        except ValueError:
            captured = None
        if captured is not None and captured.tzinfo is None:
            captured = None
        if (record.get("verdict") != "recovered" or replay.get("response.created") != 1
                or replay.get("response.completed") != 1
                or not any(e.get("is_recovery") for e in record.get("entries") or [] if isinstance(e, dict))):
            problems.append(f"{rel}: not a recovered run with one created / one completed")
            continue
        if captured is None or captured > now or now - captured > timedelta(days=_CRASH_EVIDENCE_DAYS):
            problems.append(f"{rel}: captured_at missing, in the future or older than {_CRASH_EVIDENCE_DAYS} days")
            continue
        if not current:
            return _mk_finding("REL-014", "not-verified",
                "executed hosted evidence: current image unknown (no SERVICE_*_IMAGE_NAME in the azd env); "
                "cannot bind the crash test to it", [rel])
        if record.get("image") not in current:
            problems.append(f"{rel}: crash test ran on another image")
            continue
        return _mk_finding("REL-014", "pass",
            f"executed hosted evidence: recovered mid-run crash on image {record['image']}", [rel])
    if problems:
        return _mk_finding("REL-014", "not-verified", "executed hosted evidence: " + "; ".join(problems))
    if local_only:
        return _mk_finding("REL-014", "not-verified",
            "executed hosted evidence: only local harness evidence (file-backed stores); not a hosted crash test")
    return _mk_finding("REL-014", "must-fix",
        "executed hosted evidence: no hosted crash test for this image (deploy with "
        "THREADLIGHT_SIMULATE_CRASH_AFTER_PHASE and record evidence/crash-test-hosted.json)")


def _check_reliability_live(ctx: RepoContext, tiers: dict[int, bool], sub: str | None, rg: str | None) -> tuple[list[Finding], list[EvidenceEntry]]:
    findings: list[Finding] = []
    evidence: list[EvidenceEntry] = []
    if not tiers.get(1) or not sub or not rg:
        for fid in ("REL-101", "REL-102", "REL-103", "REL-104", "REL-105"):
            findings.append(_not_verified(fid, "Tier 1 Reader unavailable"))
        return findings, evidence
    aca = _az_json("containerapp", "list", "--resource-group", rg, "--subscription", sub)
    evidence.append(EvidenceEntry(ref="E-REL-103", pillar="reliability",
        description="Container apps inventory",
        command=f"az containerapp list -g {rg}",
        scope=f"sub={sub} rg={rg}", tier=1, captured_at=_utc_now(),
        result="ok" if aca is not None else "error",
        notes=f"{len(aca) if isinstance(aca, list) else 0} container apps"))
    if isinstance(aca, list) and aca:
        bad = [a for a in aca if ((a.get("properties") or {}).get("template") or {}).get("scale", {}).get("minReplicas", 0) < 1]
        findings.append(_mk_finding("REL-103",
            status="pass" if not bad else "should-fix",
            detail=f"{len(bad)}/{len(aca)} container apps have minReplicas<1",
            evidence_refs=["E-REL-103"]))
    else:
        findings.append(_not_verified("REL-103", "no container apps in target RG"))
    rsv = _az_json("backup", "vault", "list", "--resource-group", rg, "--subscription", sub)
    if isinstance(rsv, list):
        findings.append(_mk_finding("REL-102",
            status="pass" if rsv else "should-fix",
            detail=f"{len(rsv)} backup vault(s)",
            evidence_refs=[]))
    else:
        findings.append(_not_verified("REL-102", "backup vault list failed"))
    # REL-008 — v0.3.0 NEW: at least one recoverable restore point on any RSV
    if isinstance(rsv, list) and rsv:
        rp_total = 0
        rp_sampled_vault = None
        for v in rsv:
            vname = v.get("name")
            if not vname:
                continue
            items = _az_json("backup", "item", "list",
                             "--resource-group", rg,
                             "--vault-name", vname,
                             "--subscription", sub) or []
            for it in items[:5]:
                cname = it.get("name")
                container_name = (it.get("properties") or {}).get("containerName") or ""
                if not cname or not container_name:
                    continue
                rps = _az_json("backup", "recoverypoint", "list",
                               "--resource-group", rg,
                               "--vault-name", vname,
                               "--container-name", container_name,
                               "--item-name", cname,
                               "--subscription", sub) or []
                rp_total += len(rps)
                if rps and not rp_sampled_vault:
                    rp_sampled_vault = vname
                if rp_total >= 1:
                    break
            if rp_total >= 1:
                break
        evidence.append(EvidenceEntry(ref="E-REL-008", pillar="reliability",
            description="Recovery points across RSV(s)",
            command="az backup recoverypoint list (sampled)",
            scope=f"sub={sub} rg={rg}", tier=1, captured_at=_utc_now(),
            result="ok", notes=f"{rp_total} recoverable point(s), sampled vault={rp_sampled_vault}"))
        if rp_total >= 1:
            findings.append(_mk_finding("REL-008", status="pass",
                detail=f"{rp_total} recoverable point(s) found (sampled vault `{rp_sampled_vault}`)",
                evidence_refs=["E-REL-008"]))
        else:
            findings.append(_mk_finding("REL-008", status="must-fix",
                detail=f"No restore points across {len(rsv)} RSV(s) — backup is not yet recoverable",
                evidence_refs=["E-REL-008"]))
    else:
        findings.append(_not_verified("REL-008", "no RSV in target RG"))
    findings.append(_not_verified("REL-101", "Zone redundancy probe not implemented in v1"))
    findings.append(_not_verified("REL-104", "Multi-region presence probe not implemented in v1"))
    findings.append(_not_verified("REL-105", "Capacity host health probe not implemented in v1"))
    return findings, evidence


# ---- pillar 12: sre-handover ----------------------------------------------

def _agentops_contract():
    repo = Path(__file__).resolve().parents[3]
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    from skills._shared import agentops
    return agentops


def _check_agentops_manifest(ctx: RepoContext) -> Finding:
    """Read only the independent normalized contract, never native artifacts."""
    try:
        contract = _agentops_contract()
        if not contract.discover_opted_in_agents(ctx.root):
            return _mk_finding("AOPS-001", "not-applicable", "No per-agent AgentOps opt-in.")
        data = contract.load_manifest(ctx.root)
    except (ImportError, OSError, ValueError):
        return _not_verified(
            "AOPS-001", "Opted-in AgentOps evidence is absent or invalid; run threadlight-agentops "
            "for current, bound evidence before assessing operational readiness.",
        )
    order = {"not-applicable": 0, "pass": 1, "should-fix": 2, "not-verified": 3, "must-fix": 4}
    statuses = []
    details = []
    refs = {"specs/agentops-manifest.json"}
    for agent in data["agents"]:
        status = _agentops_operational_status(ctx, data, agent)
        statuses.append(status)
        open_checks = [f"{key}={cap['status']}" for key, cap in agent["capabilities"].items()
                       if cap["status"] not in {"verified", "not-applicable"}]
        blockers = agent["findings"] + [
            blocker for domain in agent["domains"].values() for blocker in domain["blockers"]
        ]
        delegated = {item["owner"] for item in blockers
                     if _agentops_domain_blocker_represented(ctx, data, agent, item)}
        note = f"{agent['agent_key']}: {status}"
        if open_checks:
            note += " (" + ", ".join(open_checks) + ")"
        if delegated:
            note += " — quality blockers represented by canonical " + ", ".join(sorted(delegated))
            refs.update(f"specs/{owner}-manifest.json" for owner in delegated)
        details.append(note)
    status = max(statuses, key=order.__getitem__) if statuses else "not-verified"
    return _mk_finding(
        "AOPS-001", status,
        "AgentOps operations (not deployment certification): " + "; ".join(details),
        evidence_refs=sorted(refs),
    )


def _agentops_operational_status(ctx: RepoContext, data: dict, agent: dict) -> str:
    order = {"not-applicable": 0, "pass": 1, "should-fix": 2, "not-verified": 3, "must-fix": 4}
    evidence_status = {"verified": "pass", "stale": "should-fix", "invalid": "must-fix",
                       "not-verified": "not-verified", "not-applicable": "not-applicable"}
    statuses = [evidence_status[cap["status"]] for cap in agent["capabilities"].values()]
    for finding in agent["findings"]:
        if not _agentops_domain_blocker_represented(ctx, data, agent, finding):
            statuses.append(finding["severity"])
    for domain in agent["domains"].values():
        for blocker in domain["blockers"]:
            if not _agentops_domain_blocker_represented(ctx, data, agent, blocker):
                statuses.append(blocker["severity"])
    return max(statuses, key=order.__getitem__) if statuses else "not-verified"


def _agentops_domain_blocker_represented(ctx: RepoContext, data: dict,
                                       agent: dict, blocker: dict) -> bool:
    """Only exact source-bound canonical checks discharge known quality blockers."""
    mapping = {
        ("evals", "AOPS-EVAL-QUALITY"): {"latest_pass_rate_ok": "EVAL-105"},
        ("redteam", "AOPS-REDTEAM-QUALITY"): {
            "harmful_content_asr_ok": "SAFE-105", "coverage_ok": "SAFE-106",
        },
    }
    owner = blocker.get("owner")
    checks = mapping.get((owner, blocker.get("code")))
    if not checks or agent["domains"].get(owner, {}).get("status") != "verified":
        return False
    expected_ids = ({
        "eval_scenarios_present": "EVAL-001", "eval_datasets_present": "EVAL-002",
        "dataset_shape_ok": "EVAL-003", "thresholds_declared": "EVAL-004",
        "schedule_present": "EVAL-005", "run_history_present": "EVAL-006",
        "online_eval_wired": "EVAL-101", "latest_eval_run_fresh": "EVAL-102/EVAL-103",
        "alert_wired": "EVAL-104", "latest_pass_rate_ok": "EVAL-105",
        "ab_comparison_present": "F3", "rubric_trajectory_mapped": "EVAL-106",
        "gate_split_ok": "EVAL-107", "gate_evaluator_suitable": "EVAL-108",
        "gate_runs_recorded": "EVAL-109",
    } if owner == "evals" else {
        "scan_present": "SAFE-104", "scan_fresh": "SAFE-104",
        "jailbreak_asr_ok": "SAFE-101", "prompt_injection_asr_ok": "SAFE-102",
        "exfiltration_asr_ok": "SAFE-103", "harmful_content_asr_ok": "SAFE-105",
        "coverage_ok": "SAFE-106",
    })
    allowed = {"schema", "tool_version", "captured_at", "verdict", "must_fix", "should_fix",
               "not_verified", "capabilities", "agentops"}
    allowed |= ({"freshness_window_days", "metrics"} if owner == "evals" else
                {"scan_result", "scan_captured_at", "tool", "num_attacks",
                 "strategies", "asr", "thresholds"})
    try:
        contract = _agentops_contract()
        canonical = contract.read_json(ctx.root, f"specs/{owner}-manifest.json", limit=1024 * 1024)
        if not isinstance(canonical, dict) or set(canonical) != allowed:
            return False
        if canonical["schema"] != f"threadlight-{owner}-manifest/v1":
            return False
        if canonical["tool_version"] != ("0.3.0" if owner == "evals" else "0.2.0"):
            return False
        captured = datetime.fromisoformat(canonical["captured_at"].replace("Z", "+00:00"))
        generated = datetime.fromisoformat(data["generated_at"].replace("Z", "+00:00"))
        days = (canonical["freshness_window_days"] if owner == "evals"
                else canonical["thresholds"]["freshness_days"])
        if type(days) is not int or not 1 <= days <= 90 or captured.tzinfo is None:
            return False
        age = datetime.now(timezone.utc) - captured
        if not timedelta(0) <= age <= timedelta(days=days) or captured + timedelta(seconds=1) < generated:
            return False
        capabilities = canonical["capabilities"]
        # Gate-policy capabilities (EVAL-106..109, evals_check since 2.59) are optional here.
        optional_ids = {"rubric_trajectory_mapped", "gate_split_ok", "gate_evaluator_suitable",
                        "gate_runs_recorded"} if owner == "evals" else set()
        if not set(expected_ids) - optional_ids <= set(capabilities) <= set(expected_ids):
            return False
        id_key = "check_id" if owner == "evals" else "finding_id"
        status_order = {"not-applicable": 0, "pass": 1, "not-verified": 2,
                        "should-fix": 3, "must-fix": 4}
        for key, cap in capabilities.items():
            if cap.get(id_key) != expected_ids[key] or cap.get("status") not in status_order:
                return False
        for field, status in (("must_fix", "must-fix"), ("should_fix", "should-fix"),
                              ("not_verified", "not-verified")):
            expected = sorted(key for key, cap in capabilities.items() if cap["status"] == status)
            if not isinstance(canonical[field], list) or sorted(canonical[field]) != expected:
                return False
        if canonical["must_fix"] and canonical["verdict"] not in (
            ("offline-only", "none") if owner == "evals" else ("vulnerable",)
        ):
            return False
        proof = canonical["agentops"]
        source_digest = contract.canonical_hash(data)
        if (proof.get("source") != "specs/agentops-manifest.json"
                or proof.get("source_manifest_sha256") != source_digest):
            return False
        records = proof["agents"]
        expected_agents = {(item["agent_key"], item["root"]) for item in data["agents"]}
        if (len(records) != len(expected_agents)
                or {(item["agent_key"], item["root"]) for item in records} != expected_agents):
            return False
        record = next(item for item in records if item["agent_key"] == agent["agent_key"])
        refs = sorted(agent["provenance"]["artifacts"])
        represented = record.get("represented_blockers")
        if (not isinstance(represented, list)
                or any(not isinstance(code, str) for code in represented)
                or len(set(represented)) != len(represented)
                or not set(represented) <= {code for domain, code in mapping if domain == owner}):
            return False
        if (record["evidence_refs"] != refs or record.get("source_manifest_sha256") != source_digest
                or record.get("artifacts") != agent["provenance"]["artifacts"]
                or record.get("receipt_sha256") != agent["provenance"]["receipt_sha256"]
                or record.get("domain_status") != "verified"
                or blocker["code"] not in represented):
            return False
        required = status_order[blocker["severity"]]
        for key in checks:
            cap = capabilities[key]
            if (status_order[cap["status"]] < required
                    or status_order.get(record["capabilities"].get(key), -1) < required):
                continue
            if any(source.get("source") == "specs/agentops-manifest.json"
                   and source.get("agent_key") == agent["agent_key"]
                   and source.get("evidence_refs") == refs
                   and status_order.get(source.get("status"), -1) >= required
                   for source in cap.get("sources", [])):
                return True
    except (OSError, ValueError, TypeError, KeyError, AttributeError, StopIteration):
        pass
    return False


def _check_sre_static(ctx: RepoContext) -> list[Finding]:
    out: list[Finding] = []
    spec = ctx.spec_text
    docs = ctx.docs_text
    owner = ctx.spec_12.get("incident_owner")
    if owner and _placeholder_owner(owner):
        out.append(_mk_finding("SRE-001", status="must-fix",
            detail=(f"SPEC sec 12 incident_owner is a placeholder ({owner!r}) — name a "
                    "mailbox or on-call rotation before production")))
    else:
        out.append(_mk_finding("SRE-001",
            status="pass" if owner else "must-fix",
            detail=f"Incident owner: {owner}" if owner else "SPEC sec 12 missing incident_owner"))
    runbook = bool(_glob_repo(ctx.root, "docs/**/runbook*.md", "docs/**/RUNBOOK*.md", "docs/**/operations*.md"))
    out.append(_mk_finding("SRE-002",
        status="pass" if runbook else "must-fix",
        detail="Runbook present in docs/" if runbook else "No runbook found in docs/"))
    sre_agent = bool(re.search(r"sre[_ -]?agent|sreagent|azure[_ -]?sre|sre.azure.com", spec + docs, re.I))
    out.append(_mk_finding("SRE-003",
        status="pass" if sre_agent else "should-fix",
        detail="Azure SRE Agent integration considered" if sre_agent else "No SRE Agent integration considered — see azure-sre-agent skill"))
    sev = bool(re.search(r"severity[_ -]?(matrix|levels?|sev[_ -]?[0-9])", spec + docs, re.I))
    out.append(_mk_finding("SRE-004",
        status="pass" if sev else "should-fix",
        detail="Severity matrix documented" if sev else "No severity matrix documented"))
    postmortem = bool(re.search(r"postmortem|post-mortem|after[_ -]?action", docs, re.I))
    out.append(_mk_finding("SRE-005",
        status="pass" if postmortem else "should-fix",
        detail="Postmortem template referenced" if postmortem else "No postmortem template referenced"))
    out.append(_check_agentops_manifest(ctx))
    return out


def _check_sre_live(ctx: RepoContext, tiers: dict[int, bool], sub: str | None, rg: str | None) -> tuple[list[Finding], list[EvidenceEntry]]:
    findings: list[Finding] = []
    evidence: list[EvidenceEntry] = []
    if tiers.get(1) and sub and rg:
        ag = _az_json("monitor", "action-group", "list", "--resource-group", rg, "--subscription", sub)
        evidence.append(EvidenceEntry(ref="E-SRE-101", pillar="sre-handover",
            description="Action groups in target RG", command=f"az monitor action-group list -g {rg}",
            scope=f"sub={sub} rg={rg}", tier=1, captured_at=_utc_now(),
            result="ok" if ag is not None else "error",
            notes=f"{len(ag) if isinstance(ag, list) else 0} action groups"))
        rules = []
        for family in (("metrics", "alert"), ("activity-log", "alert"), ("scheduled-query",)):
            result = _az_json("monitor", *family, "list", "--resource-group", rg, "--subscription", sub)
            evidence.append(EvidenceEntry(
                ref="E-SRE-101-" + family[0], pillar="sre-handover",
                description="Alert rules in target RG",
                command=f"az monitor {' '.join(family)} list -g {rg}",
                scope=f"sub={sub} rg={rg}", tier=1, captured_at=_utc_now(),
                result="ok" if isinstance(result, list) else "error",
                notes=f"{len(result) if isinstance(result, list) else 0} rules"))
            if isinstance(result, list):
                rules.extend(result)
        status, detail = _operational_evidence().alert_route(ctx.root, ag, rules, sub, rg)
        findings.append(_mk_finding("SRE-101", status=status, detail=detail,
            evidence_refs=[e.ref for e in evidence]))
        # SRE-102 SRE Agent resource presence
        sre_res = _az_json("resource", "list", "--resource-group", rg, "--subscription", sub, "--resource-type", "Microsoft.App/agents")
        findings.append(_mk_finding("SRE-102",
            status="pass" if isinstance(sre_res, list) and sre_res else "should-fix",
            detail=f"{len(sre_res)} SRE Agent resource(s)" if isinstance(sre_res, list) and sre_res else "No SRE Agent resource — see azure-sre-agent skill",
            evidence_refs=[]))
    else:
        findings.append(_not_verified("SRE-101", "Tier 1 Reader unavailable"))
        findings.append(_not_verified("SRE-102", "Tier 1 Reader unavailable"))
    sre_runbook = ctx.root / "docs" / "sre" / "runbook.md"
    sre_runbook_present = sre_runbook.is_file()
    findings.append(_mk_finding("SRE-103",
        status="pass" if sre_runbook_present else "must-fix",
        detail=("docs/sre/runbook.md present" if sre_runbook_present
                else "docs/sre/runbook.md missing — apply references/remediation-recipes/SRE-103.md")))
    # SRE-104 — v0.3.0 wired: activity log alerts on the target RG. Tier 1.
    if tiers.get(1) and sub and rg:
        ala = _az_json("monitor", "activity-log", "alert", "list", "--resource-group", rg, "--subscription", sub)
        evidence.append(EvidenceEntry(ref="E-SRE-104", pillar="sre-handover",
            description="Activity log alerts on target RG",
            command=f"az monitor activity-log alert list -g {rg}",
            scope=f"sub={sub} rg={rg}", tier=1, captured_at=_utc_now(),
            result="ok" if ala is not None else "error",
            notes=f"{len(ala) if isinstance(ala, list) else 0} alerts"))
        if ala is None:
            findings.append(_not_verified("SRE-104", "activity-log alert list failed"))
        else:
            findings.append(_mk_finding("SRE-104",
                status="pass" if ala else "should-fix",
                detail=f"{len(ala)} activity-log alert(s)" if ala else "No activity-log alerts on target RG",
                evidence_refs=["E-SRE-104"]))
    else:
        findings.append(_not_verified("SRE-104", "Tier 1 Reader unavailable"))
    # ---- v0.3.0 NEW: GOV-104/105 (Defender Secure Score + recommendations)
    if tiers.get(1) and sub:
        scores = _az_json("security", "secure-scores", "list", "--subscription", sub)
        floor = int(ctx.manifest.get("secure_score_floor", 60)) if isinstance(ctx.manifest, dict) else 60
        cur_pct: int | None = None
        if isinstance(scores, list) and scores:
            for s in scores:
                if s.get("name") == "ascScore" or "ascScore" in (s.get("id") or ""):
                    pct_f = ((s.get("properties") or {}).get("score") or {}).get("percentage")
                    if isinstance(pct_f, (int, float)):
                        cur_pct = int(round(pct_f * 100)) if pct_f <= 1 else int(round(pct_f))
                    break
            if cur_pct is None:
                pct_f = (((scores[0].get("properties") or {}).get("score") or {}).get("percentage"))
                if isinstance(pct_f, (int, float)):
                    cur_pct = int(round(pct_f * 100)) if pct_f <= 1 else int(round(pct_f))
        evidence.append(EvidenceEntry(ref="E-GOV-104", pillar="sre-handover",
            description="Defender Secure Score",
            command=f"az security secure-scores list --subscription {sub}",
            scope=f"sub={sub}", tier=1, captured_at=_utc_now(),
            result="ok" if scores is not None else "error",
            notes=f"score={cur_pct}, floor={floor}"))
        if cur_pct is None:
            findings.append(_not_verified("GOV-104", "Defender Secure Score not available (Defender for Cloud may be disabled)"))
        else:
            findings.append(_mk_finding("GOV-104",
                status="pass" if cur_pct >= floor else "should-fix",
                detail=f"Secure Score = {cur_pct}% (floor: {floor}%)",
                evidence_refs=["E-GOV-104"]))
        recs = _az_json("security", "task", "list", "--subscription", sub)
        top3 = []
        if isinstance(recs, list) and recs:
            for r in recs[:3]:
                rp = (r.get("properties") or {})
                top3.append(rp.get("recommendationDisplayName") or r.get("name") or "?")
        findings.append(_mk_finding("GOV-105",
            status="pass" if top3 else "not-applicable",
            detail=f"Top Defender recommendations: {top3}" if top3 else "No Defender recommendations surfaced",
            evidence_refs=["E-GOV-104"]))
    else:
        findings.append(_not_verified("GOV-104", "Tier 1 Reader unavailable"))
        findings.append(_not_verified("GOV-105", "Tier 1 Reader unavailable"))
    # ---- v0.3.0 NEW: GOV-201/202/203 (Azure Policy compliance)
    if tiers.get(1) and sub and rg:
        # Resource-group-scoped assignment view ("--disable-scope-strict-match" is not the right
        # path here; we list at RG scope which already includes inherited).
        assigns = _az_json("policy", "assignment", "list", "--resource-group", rg, "--subscription", sub)
        evidence.append(EvidenceEntry(ref="E-GOV-201", pillar="sre-handover",
            description="Azure Policy assignments at RG scope",
            command=f"az policy assignment list -g {rg}",
            scope=f"sub={sub} rg={rg}", tier=1, captured_at=_utc_now(),
            result="ok" if assigns is not None else "error",
            notes=f"{len(assigns) if isinstance(assigns, list) else 0} assignments"))
        if assigns is None:
            findings.append(_not_verified("GOV-201", "policy assignment list failed"))
            findings.append(_not_verified("GOV-202", "policy assignment list failed"))
            findings.append(_not_verified("GOV-203", "policy assignment list failed"))
        else:
            findings.append(_mk_finding("GOV-201",
                status="pass" if assigns else "must-fix",
                detail=f"{len(assigns)} policy assignment(s) at RG scope" if assigns else "No policy assignments at RG scope — enable a baseline initiative",
                evidence_refs=["E-GOV-201"]))
            # GOV-202: policy compliance state
            comp = _az_json("policy", "state", "summarize", "--resource-group", rg, "--subscription", sub)
            non_compliant = 0
            if isinstance(comp, dict):
                vals = (comp.get("results") or {}).get("resourceDetails") or []
                for v in vals:
                    if (v.get("complianceState") or "").lower() == "noncompliant":
                        non_compliant += int(v.get("count") or 0)
            elif isinstance(comp, list) and comp:
                for entry in comp:
                    if isinstance(entry, dict):
                        for v in (entry.get("results") or {}).get("resourceDetails", []) or []:
                            if (v.get("complianceState") or "").lower() == "noncompliant":
                                non_compliant += int(v.get("count") or 0)
            findings.append(_mk_finding("GOV-202",
                status="pass" if non_compliant == 0 else "should-fix",
                detail=f"{non_compliant} non-compliant resource(s) for assigned policies",
                evidence_refs=["E-GOV-201"]))
            # GOV-203: sane-default initiatives (ASB / Microsoft cloud security benchmark)
            asb = [a for a in assigns
                   if "cloud-security-benchmark" in (a.get("name") or "").lower()
                   or "asb" in (a.get("displayName") or "").lower()
                   or "azure security benchmark" in (a.get("displayName") or "").lower()]
            findings.append(_mk_finding("GOV-203",
                status="pass" if asb else "should-fix",
                detail=f"{len(asb)} ASB/MCSB initiative(s) assigned" if asb else "No Azure Security Benchmark / MCSB initiative assigned at RG scope",
                evidence_refs=["E-GOV-201"]))
    else:
        for fid in ("GOV-201", "GOV-202", "GOV-203"):
            findings.append(_not_verified(fid, "Tier 1 Reader unavailable"))
    return findings, evidence


# ---- pillar 13: model-lifecycle -------------------------------------------

MODEL_VERSION_RE = re.compile(r"(?:modelVersion|model_version|version)\s*:\s*['\"]?(\d{4}-\d{2}-\d{2}|\d+\.\d+(?:\.\d+)?|latest)['\"]?", re.I)


def _check_model_lifecycle_static(ctx: RepoContext) -> list[Finding]:
    out: list[Finding] = []
    bicep = ctx.bicep_text
    spec = ctx.spec_text
    g = ctx.bicep_graph
    # MDL-001 — graph-verified: every model deployment must declare an
    # explicit `model.version` that is not `latest`.
    deployments = g.by_type("Microsoft.CognitiveServices/accounts/deployments") if g else []
    if not deployments:
        out.append(_mk_finding("MDL-001", status="must-fix",
            detail="No Microsoft.CognitiveServices/accounts/deployments declared in compiled ARM — cannot pin a model that doesn't exist"))
    else:
        pinned, floating, missing, deferred = [], [], [], []
        for d in deployments:
            name = d.get("name") or "<unnamed>"
            raw_props = d.get("properties")
            if isinstance(raw_props, str):
                # The whole `properties` block is an ARM expression (parameter /
                # variable / copy-loop) — nothing about the model is statically
                # resolvable. Defer to the live MDL-101 check at deploy time.
                deferred.append(name)
                continue
            model = _as_dict(raw_props).get("model")
            if isinstance(model, str):
                # `model` supplied via an ARM expression string (e.g. a copy-loop
                # `[parameters('deployments')[copyIndex()].model]`). Not statically
                # resolvable — defer to the live check rather than crash.
                deferred.append(name)
                continue
            if not isinstance(model, dict):
                # `model` is absent / null — a deployment that declares no model at
                # all is unambiguously unpinned, not a deferred expression.
                missing.append(name)
                continue
            v = model.get("version")
            if isinstance(v, str) and v.startswith("[") and v.endswith("]"):
                # `version` is an ARM expression string (e.g. a `modelVersion`
                # parameter) — the pin is real but not statically resolvable.
                deferred.append(name)
                continue
            if not v:
                missing.append(name)
            elif str(v).strip().lower() == "latest":
                floating.append(name)
            else:
                pinned.append(f"{name}@{v}")
        if floating or missing:
            problems = []
            if floating:
                problems.append(f"{len(floating)} use `latest`: {floating}")
            if missing:
                problems.append(f"{len(missing)} have no model.version: {missing}")
            out.append(_mk_finding("MDL-001", status="must-fix",
                detail="Model deployments not pinned: " + "; ".join(problems)))
        elif deferred:
            out.append(_not_verified("MDL-001",
                f"{len(deferred)} model deployment(s) set model/version via ARM "
                f"parameters or expressions ({deferred}) — pin not statically "
                f"resolvable; verified at deploy by live check MDL-101"))
        else:
            out.append(_mk_finding("MDL-001", status="pass",
                detail=f"All {len(deployments)} model deployment(s) pinned: {pinned}"))
    out.append(_mk_finding("MDL-002",
        status="pass" if re.search(r"deprecat|retir", spec, re.I) else "should-fix",
        detail="Deprecation plan mentioned in SPEC" if re.search(r"deprecat|retir", spec, re.I) else "No deprecation plan mentioned"))
    out.append(_mk_finding("MDL-003",
        status="pass" if re.search(r"canary|blue[_ -]?green|shadow", spec + ctx.docs_text, re.I) else "should-fix",
        detail="Upgrade canary/blue-green referenced" if re.search(r"canary|blue[_ -]?green|shadow", spec + ctx.docs_text, re.I) else "No upgrade canary process documented"))
    out.append(_mk_finding("MDL-004",
        status="pass" if re.search(r"quota|capacity|tpm|rpm", spec, re.I) else "must-fix",
        detail="Capacity/quota considered in SPEC" if re.search(r"quota|capacity|tpm|rpm", spec, re.I) else "No quota / capacity sizing in SPEC"))
    out.append(_mk_finding("MDL-005",
        status="pass" if re.search(r"fallback|secondary[_ -]?model", spec + ctx.src_text, re.I) else "should-fix",
        detail="Fallback model strategy referenced" if re.search(r"fallback|secondary[_ -]?model", spec + ctx.src_text, re.I) else "No fallback model strategy"))
    out.append(_mk_finding("MDL-006",
        status="pass" if re.search(r"rate[_ -]?limit|retry|backoff|429", ctx.src_text, re.I) else "should-fix",
        detail="Rate-limit handling in code" if re.search(r"rate[_ -]?limit|retry|backoff|429", ctx.src_text, re.I) else "No rate-limit / 429 handling detected"))
    out.append(_mk_finding("MDL-007",
        status="pass" if re.search(r"residency|data[_ -]?location|region[_ -]?policy", spec, re.I) else "should-fix",
        detail="Residency / region policy mentioned" if re.search(r"residency|data[_ -]?location|region[_ -]?policy", spec, re.I) else "No region/residency policy in SPEC"))
    out.append(_mk_finding("MDL-008",
        status="pass" if re.search(r"index[_ -]?refresh|reindex|knowledge.*update", spec + ctx.docs_text, re.I) else "should-fix",
        detail="Index refresh cadence declared" if re.search(r"index[_ -]?refresh|reindex|knowledge.*update", spec + ctx.docs_text, re.I) else "No knowledge index refresh cadence"))
    # MDL-009 — Foundry project-level RBAC declared
    # Look for a roleAssignment whose scope is a Foundry account/project.
    role_assigns = g.by_type("Microsoft.Authorization/roleAssignments") if g else []
    cs_accounts = g.by_type("Microsoft.CognitiveServices/accounts") if g else []
    project_scoped = [r for r in role_assigns
                      if "cognitiveservices/accounts" in (((r.get("properties") or {}).get("scope") or r.get("scope") or "")).lower()
                      or "projects" in (r.get("name") or "").lower()]
    if not cs_accounts:
        out.append(_mk_finding("MDL-009", status="not-applicable",
            detail="No Foundry / Cognitive Services accounts declared — no project-level RBAC required"))
    elif project_scoped:
        out.append(_mk_finding("MDL-009", status="pass",
            detail=f"{len(project_scoped)} role assignment(s) scoped to Foundry accounts/projects"))
    else:
        out.append(_mk_finding("MDL-009", status="should-fix",
            detail=f"No project-level role assignment found on declared Foundry accounts "
                   f"({len(cs_accounts)} account(s), {len(role_assigns)} total role assignments)"))
    # MDL-010 — knowledge index private-endpointed (if used)
    # AI Search is the v0.3.0 supported knowledge-index backend. If declared,
    # must have publicNetworkAccess=disabled AND at least one private endpoint.
    search_svcs = g.by_type("Microsoft.Search/searchServices") if g else []
    if not search_svcs:
        out.append(_mk_finding("MDL-010", status="not-applicable",
            detail="No Microsoft.Search/searchServices declared — no knowledge index to protect"))
    else:
        public_off = [s for s in search_svcs if (s.get("properties") or {}).get("publicNetworkAccess", "Enabled").lower() == "disabled"]
        if len(public_off) == len(search_svcs):
            out.append(_mk_finding("MDL-010", status="pass",
                detail=f"All {len(search_svcs)} search service(s) declare publicNetworkAccess=disabled"))
        else:
            out.append(_mk_finding("MDL-010", status="should-fix",
                detail=f"{len(search_svcs) - len(public_off)}/{len(search_svcs)} search service(s) "
                       f"have publicNetworkAccess≠Disabled — knowledge index reachable from public internet"))
    # MDL-011 — agent thread policy declared in SPEC
    has_thread_policy = bool(re.search(r"agent[_ -]?thread[_ -]?(policy|retention|lifecycle)|thread[_ -]?retention|conversation[_ -]?retention",
                                       spec + ctx.docs_text, re.I))
    out.append(_mk_finding("MDL-011",
        status="pass" if has_thread_policy else "should-fix",
        detail="Agent thread retention/policy declared" if has_thread_policy
               else "No agent thread retention/policy mentioned in SPEC or docs"))
    return out


def _check_model_lifecycle_live(ctx: RepoContext, tiers: dict[int, bool], sub: str | None, rg: str | None) -> tuple[list[Finding], list[EvidenceEntry]]:
    findings: list[Finding] = []
    evidence: list[EvidenceEntry] = []
    if not tiers.get(1) or not sub or not rg:
        for fid in ("MDL-101", "MDL-102", "MDL-103", "MDL-104"):
            findings.append(_not_verified(fid, "Tier 1 Reader unavailable"))
        return findings, evidence
    accts = _az_json("cognitiveservices", "account", "list", "--resource-group", rg, "--subscription", sub)
    if not accts:
        for fid in ("MDL-101", "MDL-102", "MDL-103"):
            findings.append(_mk_finding(fid, status="not-applicable",
                detail="No Cognitive/Foundry accounts in target RG"))
    else:
        all_deps: list[dict] = []
        for a in accts:
            name = a.get("name")
            deps = _az_json("cognitiveservices", "account", "deployment", "list",
                            "--name", name, "--resource-group", rg, "--subscription", sub) or []
            all_deps.extend(deps)
        evidence.append(EvidenceEntry(ref="E-MDL-101", pillar="model-lifecycle",
            description="Model deployments across all Foundry accounts in RG",
            command="az cognitiveservices account deployment list (each account)",
            scope=f"sub={sub} rg={rg}", tier=1, captured_at=_utc_now(),
            result="ok", notes=f"{len(all_deps)} deployments across {len(accts)} accounts"))
        floating = [d for d in all_deps if str(((d.get("properties") or {}).get("model") or {}).get("version", "")).lower() in ("", "latest")]
        findings.append(_mk_finding("MDL-101",
            status="must-fix" if floating else "pass",
            detail=f"{len(floating)}/{len(all_deps)} deployments using floating version",
            evidence_refs=["E-MDL-101"]))
        findings.append(_not_verified("MDL-102", "Deprecated-model cross-reference not implemented in v1"))
        findings.append(_mk_finding("MDL-103",
            status="pass" if all_deps else "should-fix",
            detail=f"{len(all_deps)} deployment(s) observed",
            evidence_refs=["E-MDL-101"]))
    findings.append(_not_verified("MDL-104", "Tier 2 KQL for 429 breaches not implemented in v1"))
    # ---- v0.3.0 NEW: MDL-110/111 quota pre-flight (Tier 1) + GOV-101 Defender for AI
    if tiers.get(1) and sub and rg:
        usage = _az_json("cognitiveservices", "usage", "list", "--location", "global", "--subscription", sub)
        if usage is None and accts:
            # Try per-account region.
            first_loc = (accts[0].get("location") if accts else None)
            if first_loc:
                usage = _az_json("cognitiveservices", "usage", "list", "--location", first_loc, "--subscription", sub)
        evidence.append(EvidenceEntry(ref="E-MDL-110", pillar="model-lifecycle",
            description="Cognitive Services quota usage",
            command="az cognitiveservices usage list --location <region>",
            scope=f"sub={sub} rg={rg}", tier=1, captured_at=_utc_now(),
            result="ok" if usage is not None else "error",
            notes=f"{len(usage) if isinstance(usage, list) else 0} usage entries"))
        if not isinstance(usage, list) or not usage:
            findings.append(_not_verified("MDL-110", "cognitive services usage list returned no data"))
            findings.append(_not_verified("MDL-111", "cognitive services usage list returned no data"))
        else:
            saturated = []
            for u in usage:
                cur = float(u.get("currentValue") or 0)
                lim = float(u.get("limit") or 0)
                nm = (u.get("name") or {}).get("value") or u.get("name") or "?"
                if lim and cur / lim >= 0.8:
                    saturated.append(f"{nm}={int(cur)}/{int(lim)}")
            if saturated:
                findings.append(_mk_finding("MDL-110", status="must-fix",
                    detail=f"TPM headroom exhausted (≥80%): {saturated}",
                    evidence_refs=["E-MDL-110"]))
            else:
                findings.append(_mk_finding("MDL-110", status="pass",
                    detail=f"All {len(usage)} quota entries below 80% saturation",
                    evidence_refs=["E-MDL-110"]))
            cap_avail = [u for u in usage if float(u.get("limit") or 0) - float(u.get("currentValue") or 0) > 0]
            findings.append(_mk_finding("MDL-111",
                status="pass" if cap_avail else "should-fix",
                detail=f"{len(cap_avail)}/{len(usage)} quota entries have headroom",
                evidence_refs=["E-MDL-110"]))
    else:
        findings.append(_not_verified("MDL-110", "Tier 1 Reader unavailable for quota probe"))
        findings.append(_not_verified("MDL-111", "Tier 1 Reader unavailable for quota probe"))
    # GOV-101: Defender for AI Services plan enabled
    if tiers.get(1) and sub:
        pricings = _az_json("security", "pricing", "list", "--subscription", sub)
        ai_pricing = None
        kv_pricing = None
        srv_pricing = None
        if isinstance(pricings, list):
            for p in pricings:
                nm = (p.get("name") or "").lower()
                if "ai" in nm or "cognitive" in nm:
                    ai_pricing = p
                elif "keyvaults" in nm or "key vault" in nm:
                    kv_pricing = p
                elif "servers" in nm or "containers" in nm or "appservices" in nm:
                    if not srv_pricing:
                        srv_pricing = p
        elif isinstance(pricings, dict):
            for nm, p in (pricings or {}).items():
                if "ai" in nm.lower() or "cognitive" in nm.lower():
                    ai_pricing = p
        evidence.append(EvidenceEntry(ref="E-GOV-101", pillar="model-lifecycle",
            description="Defender for Cloud pricing plans",
            command=f"az security pricing list --subscription {sub}",
            scope=f"sub={sub}", tier=1, captured_at=_utc_now(),
            result="ok" if pricings is not None else "error",
            notes="present" if ai_pricing else "missing"))
        if ai_pricing is None:
            findings.append(_not_verified("GOV-101", "No AI Services Defender plan entry returned"))
        else:
            tier = ((ai_pricing.get("properties") or {}).get("pricingTier") or ai_pricing.get("pricingTier") or "Free")
            findings.append(_mk_finding("GOV-101",
                status="pass" if str(tier).lower() == "standard" else "should-fix",
                detail=f"Defender for AI Services pricingTier = {tier}",
                evidence_refs=["E-GOV-101"]))
        # GOV-102 / GOV-103 are in other pillars but we surface here for
        # completeness — runners under other pillars will append the canonical
        # not-verified placeholder otherwise.
    else:
        findings.append(_not_verified("GOV-101", "Tier 1 Reader unavailable"))
    return findings, evidence


# ---------------------------------------------------------------------------
# Pillar runner registry
# ---------------------------------------------------------------------------


PILLAR_RUNNERS = {
    "network-posture": (_check_network_static, _check_network_live),
    "agent-governance": (_check_agt_static, _check_agt_live),
    "identity-access": (_check_identity_static, _check_identity_live),
    "secrets": (_check_secrets_static, _check_secrets_live),
    "observability": (_check_observability_static, _check_observability_live),
    "continuous-evals": (_check_evals_static, _check_evals_live),
    "responsible-ai": (_check_rai_static, _check_rai_live),
    "hitl-audit": (_check_hitl_static, _check_hitl_live),
    "supply-chain": (_check_supply_static, _check_supply_live),
    "cost": (_check_cost_static, _check_cost_live),
    "reliability": (_check_reliability_static, _check_reliability_live),
    "sre-handover": (_check_sre_static, _check_sre_live),
    "model-lifecycle": (_check_model_lifecycle_static, _check_model_lifecycle_live),
}


def _run_pillar(
    pillar: str,
    ctx: RepoContext,
    static_only: bool,
    tiers: dict[int, bool],
    sub: str | None,
    rg: str | None,
    resolved_posture: str,
    agt_profile: str,
    quick: bool,
) -> tuple[list[Finding], list[EvidenceEntry]]:
    """Dispatch to the right runner pair. Returns (findings, evidence)."""
    static_fn, live_fn = PILLAR_RUNNERS[pillar]
    # Stash resolved_posture on ctx so cross-pillar posture-aware static checks
    # (e.g. IAM-005 escalation when posture demands an auth-fronted surface)
    # can read it without a signature change.
    ctx.resolved_posture = resolved_posture
    findings: list[Finding] = []
    evidence: list[EvidenceEntry] = []
    # COST-102 / COST-103 are artifact-driven: they read
    # specs/cost-reconciliation-manifest.json and never touch the Bicep/ARM
    # graph the cost static analyzer walks. Emitting them BEFORE that analyzer
    # runs keeps their existence independent of it — an ARM shape the analyzer
    # cannot parse used to take the reconciliation verdicts down with it, so
    # the report silently lost two findings instead of reporting the evidence
    # it actually had. They are produced exactly once here (never by
    # `_check_cost_static`, never by the live probe), so the later fail-closed
    # sweep and the static-mode filler both dedup against them.
    if pillar == "cost":
        findings.extend(_cost_reconciliation_findings(ctx))
    # Each pillar's static signature varies slightly; handle uniformly
    try:
        if pillar == "network-posture":
            findings.extend(static_fn(ctx, resolved_posture))
        elif pillar == "agent-governance":
            findings.extend(static_fn(ctx, agt_profile))
            # v4-preview deep checks: gated to fire only when profile is v4_preview.
            # Lives in _check_agt_static_v4 — never emitted by v3_7 / none / auto-as-v3_7.
            if agt_profile == "v4_preview":
                findings.extend(_check_agt_static_v4(ctx))
        else:
            findings.extend(static_fn(ctx))
    except (AttributeError, TypeError, KeyError, ValueError, IndexError) as exc:
        # Resilience: one pillar's static analyzer raising on an ARM shape it did
        # not anticipate (e.g. an expression string where an object was expected)
        # must NOT abort the whole assessment — every other pillar and the live
        # tier still run. But a static analyzer that could not complete has NOT
        # verified this pillar's must-fix controls, so degrading to a non-gating
        # `not-verified` would silently flip the hard go-live gate from FAIL to
        # PASS (the gate counts only must-fix). That would be fail-OPEN on a
        # security gate. Instead we fail CLOSED: this pillar's tier-0 findings
        # degrade to VISIBLE must-fix carrying the error, so the report shows the
        # failure reason AND the hard gate keeps blocking until it is resolved.
        # The catch is deliberately narrowed to the JSON-shape-mismatch family so
        # a genuine, unexpected bug still surfaces by aborting.
        existing = {f.id for f in findings}
        for fid, meta in FINDING_CATALOG.items():
            if meta["pillar"] == pillar and meta["tier"] == 0 and fid not in existing:
                findings.append(_mk_finding(
                    fid, status="must-fix",
                    detail=f"static analyzer could not verify this control "
                           f"({type(exc).__name__}: {exc}) — failing closed; "
                           f"resolve or re-run before go-live"))
        print(f"[warn] static checks for pillar '{pillar}' raised "
              f"{type(exc).__name__}: {exc} — failing closed (must-fix)",
              file=sys.stderr)
    # Live-leg gap evidence (Task 7): fold the shared-envelope leg findings that
    # belong to this pillar into the static set. They are tier-0 advisory and
    # default to `not-verified` when the leg has not run, so they never inflate
    # score/readiness. Dedup against anything the pillar already emitted (e.g. a
    # fail-closed sweep above) so a finding is never counted twice.
    existing_gap_ids = {f.id for f in findings}
    for gap in _gap_findings_for_pillar(ctx, pillar):
        if gap.id not in existing_gap_ids:
            findings.append(gap)
    # Governed-actions aggregate evidence (Task 13): fold in the aggregate(s)
    # owned by this pillar. They roll up a sibling skill's manifest without
    # re-running any of its probes and without restating its child findings, and
    # default to `not-verified` when no trustworthy manifest is present.
    existing_ga_ids = {f.id for f in findings}
    for governed in _governed_actions_findings_for_pillar(ctx, pillar):
        if governed.id not in existing_ga_ids:
            findings.append(governed)
    if not static_only:
        live_findings, live_evidence = live_fn(ctx, tiers, sub, rg) if pillar != "network-posture" else live_fn(ctx, tiers, resolved_posture, sub, rg)
        # v4-preview live deep checks: gated to fire only when profile is v4_preview.
        if pillar == "agent-governance" and agt_profile == "v4_preview":
            v4_live_findings, v4_live_evidence = _check_agt_live_v4(ctx, tiers, sub, rg)
            live_findings = list(live_findings) + v4_live_findings
            live_evidence = list(live_evidence) + v4_live_evidence
        # quick mode: only the first live check
        if quick and live_findings:
            kept = live_findings[:1]
            for f in live_findings[1:]:
                kept.append(_not_verified(f.id, "Skipped in --quick mode"))
            live_findings = kept
        findings.extend(live_findings)
        evidence.extend(live_evidence)
    else:
        # Static-only mode: surface every live finding for this pillar as not-verified
        # so the manifest shape stays stable and the report shows what was skipped.
        existing_ids = {f.id for f in findings}
        for fid, meta in FINDING_CATALOG.items():
            if meta["pillar"] == pillar and meta["tier"] > 0 and fid not in existing_ids:
                # v4-only live findings (AGT-V4-*) must not leak into v3.7 / none / static-mode runs
                # when the active profile is not v4_preview.
                if pillar == "agent-governance" and fid.startswith("AGT-V4-") and agt_profile != "v4_preview":
                    continue
                findings.append(_not_verified(fid, "Skipped — running in --static mode"))
    return findings, evidence


# ---------------------------------------------------------------------------
# AGT profile detection
# ---------------------------------------------------------------------------


def _detect_agt_profile(ctx: RepoContext, requested: str) -> str:
    """Auto-detect AGT profile from scoped artefacts.

    Detection scope is restricted to implementation artefacts (deps files, policy
    YAMLs, workflow YAMLs, source `.py/.ts/.tsx`) — docs/README/SPEC prose are
    EXPLICITLY EXCLUDED so that mentions of "AGT v4" in markdown do not flip
    detection. See docs/superpowers/specs/2026-06-10-agt-v4-deep-checks-design.md
    for the recon evidence backing the v4 signals.
    """
    if requested != "auto":
        return requested
    src = ctx.src_text
    # heuristics — capability based, version agnostic
    has_agt_import = bool(re.search(r"foundry[-_]agt|from\s+agt\b|import\s+agt\b|@foundry/agt|from\s+agent_compliance|import\s+agent_compliance", src, re.I))
    has_v4_import = bool(re.search(r"agent_governance_toolkit_(?:core|runtime|sre|cli)|from\s+agent_governance_toolkit", src, re.I))
    if not has_agt_import and not has_v4_import:
        return "none"
    # v4 signals (any one is sufficient): scan only scoped artefact files,
    # NOT docs/README/SPEC prose. See _v4_scoped_files for the exact globs.
    scoped = _v4_scoped_files(ctx.root)
    if _v4_signal_present(scoped["deps"], V4_DIST_REGEX)[0]:
        return "v4_preview"
    if _v4_signal_present(scoped["policies"], V4_POLICY_REGEX)[0]:
        return "v4_preview"
    if has_v4_import:
        return "v4_preview"
    if _v4_signal_present(scoped["src_python"], V4_DYNAMIC_REGEX)[0]:
        return "v4_preview"
    if _v4_signal_present(scoped["policies"], V4_DYNAMIC_REGEX)[0]:
        return "v4_preview"
    return "v3_7"


# ---------------------------------------------------------------------------
# Score computation + recommendation
# ---------------------------------------------------------------------------


PILLAR_WEIGHTS = {pid: 1 for pid in PILLAR_IDS}
PILLAR_WEIGHTS["network-posture"] = 2
PILLAR_WEIGHTS["agent-governance"] = 2
PILLAR_WEIGHTS["secrets"] = 2
PILLAR_WEIGHTS["observability"] = 2


def _is_advisory(finding: Finding) -> bool:
    """Advisory findings are reported but never scored or counted as coverage."""
    return bool((FINDING_CATALOG.get(finding.id) or {}).get("advisory"))


def _score_pillar(findings: list[Finding], include_experimental: bool = False) -> tuple[str, int, int, int]:
    """Return (pillar_status, score_percent, max_score, verification_debt_count).

    v0.3.0 scoring contract (rubber-duck-tightened):
      pass         → +4 (full credit)
      waived       → +3 (compensating control accepted; not full credit)
      should-fix   → +1 (partial; gap is real but not blocking)
      must-fix     → +0 (blocking)
      not-verified → +0 (verification debt — was +2 inflating to 50% in v0.2.0)

    The fourth return value is `verification_debt` — the count of
    not-verified findings in this pillar. The caller surfaces this as a
    first-class exec-summary metric so the gap "we couldn't check this"
    no longer hides inside the percent.

    Findings flagged ``experimental: True`` in FINDING_CATALOG are excluded
    from scoring unless the caller passes ``include_experimental=True``
    (i.e. the user opted in via ``--include-experimental``).
    """
    if not findings:
        return "not-applicable", 0, 0, 0
    findings = [f for f in findings if not _is_advisory(f)]
    if not include_experimental:
        findings = [f for f in findings
                    if not (FINDING_CATALOG.get(f.id) or {}).get("experimental")]
    relevant = [f for f in findings if f.status != "not-applicable"]
    if not relevant:
        return "not-applicable", 0, 0, 0
    max_score = len(relevant) * 4
    earned = 0
    has_must = False
    has_should = False
    verification_debt = 0
    for f in relevant:
        if f.status == "pass":
            earned += 4
        elif f.status == "waived":
            earned += 3
        elif f.status == "should-fix":
            earned += 1
            has_should = True
        elif f.status == "fail":
            has_should = True
        elif f.status == "must-fix":
            has_must = True
        elif f.status == "not-verified":
            verification_debt += 1
            # +0 — verification debt no longer inflates score
    pct = (earned * 100) // max_score if max_score else 0
    if has_must:
        st = "red"
    elif has_should or pct < 80:
        st = "amber"
    else:
        st = "green"
    return st, pct, 100, verification_debt


def _apply_waivers(findings: list[Finding], waivers: dict[str, dict]) -> list[Finding]:
    out: list[Finding] = []
    for f in findings:
        if f.id in waivers and f.status in ("must-fix", "should-fix"):
            wf = Finding(**asdict(f))
            wf.status = "waived"
            wf.waiver_id = waivers[f.id].get("id")
            out.append(wf)
        else:
            out.append(f)
    return out


def _hard_gate_would_fail(findings_raw: list[Finding]) -> bool:
    return any(f.status == "must-fix" for f in findings_raw)


def _go_live_recommendation(raw_must: bool, waived_must: bool,
                             verification_coverage_pct: int,
                             waived_score_pct: int,
                             red_pillar_count: int) -> str:
    """Recommendation taxonomy (rubber-duck-tightened):
      - not_ready: unwaived must-fix remains
      - ready_with_waivers: must-fix exists but every one is waived
      - ready_with_unverified_risk: no unwaived must-fix, but verification
        coverage <50% (severe) or <80% (moderate, only triggers if score is
        otherwise clean)
      - ready_with_residual_risk: no unwaived must-fix, coverage OK, but
        weighted score is <80% OR one or more pillars are red. Architecture
        review still has open work.
      - ready: no unwaived must-fix AND coverage ≥80% AND score ≥80% AND no
        red pillars. The plain `ready` label is conservative on purpose —
        "READY" is the word executives will quote, so it must mean something.
    Waivers never lift the recommendation above ready_with_waivers."""
    if raw_must and waived_must:
        return "not_ready"
    if raw_must and not waived_must:
        return "ready_with_waivers"
    # No unwaived must-fix → grade the rest
    if verification_coverage_pct < 50:
        return "ready_with_unverified_risk"
    if waived_score_pct < 80 or red_pillar_count > 0:
        return "ready_with_residual_risk"
    if verification_coverage_pct < 80:
        return "ready_with_unverified_risk"
    return "ready"


def _evidence_confidence(verification_coverage_pct: int) -> str:
    """Confidence band the executive summary shows alongside score.

    HIGH ≥80% — verified evidence covers most checks
    MEDIUM 50–79% — verified evidence covers about half
    LOW <50% — most evidence is `not-verified`; treat conclusions as advisory
    """
    if verification_coverage_pct >= 80:
        return "HIGH"
    if verification_coverage_pct >= 50:
        return "MEDIUM"
    return "LOW"


def _compute_evidence_freshness(
    evidence: list["EvidenceEntry"],
    checked_at: str,
    freshness_hours: int,
    warnings: list[str] | None = None,
) -> dict:
    """Compute the `evidence_freshness` manifest block.

    Always returns the same shape:

        {
          "oldest_captured_at": ISO 8601 UTC | None,
          "newest_captured_at": ISO 8601 UTC | None,
          "span_hours":          int | None,    # newest - oldest, hours, floored
          "stale":               bool,          # (checked_at - oldest) >= freshness_hours
          "threshold_hours":     int,           # echoed for downstream consumers
        }

    Static-mode (no evidence) and unparseable-only cases both return null
    timestamps with `stale: false`. When `warnings` is provided, this function
    appends explanatory entries for: unparseable rows, all-unparseable runs,
    clock skew (captured_at after checked_at), and unparseable `checked_at`.

    Strict `>=` comparison: an evidence row exactly `freshness_hours` old is
    stale. Matches the safe-check freshness convention.
    """
    block: dict = {
        "oldest_captured_at": None,
        "newest_captured_at": None,
        "span_hours": None,
        "stale": False,
        "threshold_hours": freshness_hours,
    }
    if not evidence:
        return block

    parsed: list[tuple[datetime, str]] = []
    skipped = 0
    for e in evidence:
        s = getattr(e, "captured_at", "") or ""
        try:
            t = datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            parsed.append((t, s))
        except (ValueError, TypeError):
            skipped += 1

    if skipped and warnings is not None:
        warnings.append(
            f"freshness: skipped {skipped} evidence row(s) with unparseable captured_at"
        )

    if not parsed:
        if warnings is not None:
            warnings.append(
                "freshness could not be evaluated: all evidence rows had "
                "unparseable captured_at"
            )
        return block

    parsed.sort()
    oldest_dt, oldest_str = parsed[0]
    newest_dt, newest_str = parsed[-1]
    span_seconds = (newest_dt - oldest_dt).total_seconds()
    block["oldest_captured_at"] = oldest_str
    block["newest_captured_at"] = newest_str
    block["span_hours"] = int(max(0.0, span_seconds) // 3600)

    try:
        checked_dt = _parse_rfc3339_datetime(checked_at)
        if checked_dt is None:
            raise ValueError
    except (ValueError, TypeError):
        if warnings is not None:
            warnings.append(
                f"freshness: checked_at not ISO-8601 ({checked_at!r}); "
                "staleness undecidable"
            )
        return block

    age_seconds = (checked_dt - oldest_dt).total_seconds()
    if age_seconds < 0:
        if warnings is not None:
            warnings.append(
                f"freshness: future captured_at detected (clock skew) — newest "
                f"evidence is {-age_seconds / 3600:.1f}h ahead of checked_at"
            )
        return block

    age_hours = age_seconds / 3600.0
    block["stale"] = age_hours >= freshness_hours
    return block


# ---------------------------------------------------------------------------
# JSON emitter
# ---------------------------------------------------------------------------


def _finding_to_dict(finding: Finding) -> dict:
    row = asdict(finding)
    for key in ("override_customer", "override_reason"):
        val = getattr(finding, key, None)
        if val is not None:
            row[key] = val
    return row


def _build_manifest(
    posture: dict,
    pillar_results_raw: dict[str, list[Finding]],
    pillar_results_waived: dict[str, list[Finding]],
    evidence: list[EvidenceEntry],
    not_verified: list[Finding],
    waivers: dict[str, dict],
    tiers: dict[int, bool],
    warnings: list[str],
    agt_profile: str,
    safe_check_ref: dict,
    quick: bool,
    static_only: bool,
    freshness_hours: int = DEFAULT_FRESHNESS_HOURS,
    include_experimental: bool = False,
) -> dict:
    # Capture run-end timestamp once so the freshness math and the manifest
    # field agree exactly (prevents exact-boundary flake).
    checked_at = _utc_now()
    pillars_block = []
    raw_total_score = 0
    raw_max = 0
    waived_total = 0
    waived_max = 0
    verification_debt_by_pillar: dict[str, int] = {}
    total_verification_debt = 0

    def _filter_exp(findings: list[Finding]) -> list[Finding]:
        if include_experimental:
            return findings
        return [f for f in findings
                if not (FINDING_CATALOG.get(f.id) or {}).get("experimental")]

    for pid in PILLAR_IDS:
        raw_fs = pillar_results_raw.get(pid, [])
        w_fs = pillar_results_waived.get(pid, [])
        r_status, r_score, r_max_s, r_debt = _score_pillar(raw_fs, include_experimental=include_experimental)
        w_status, w_score, w_max_s, w_debt = _score_pillar(w_fs, include_experimental=include_experimental)
        weight = PILLAR_WEIGHTS[pid]
        raw_total_score += r_score * weight
        raw_max += 100 * weight if r_max_s else 0
        waived_total += w_score * weight
        waived_max += 100 * weight if w_max_s else 0
        verification_debt_by_pillar[pid] = w_debt
        total_verification_debt += w_debt
        pillars_block.append({
            "pillar": pid,
            "title": PILLAR_TITLES[pid],
            "status_raw": r_status,
            "status_with_waivers": w_status,
            "score_raw": r_score,
            "score_with_waivers": w_score,
            "verification_debt": w_debt,
            "findings": [_finding_to_dict(f) for f in _filter_exp(w_fs)],
        })
    raw_pct = (raw_total_score * 100) // raw_max if raw_max else 0
    waived_pct = (waived_total * 100) // waived_max if waived_max else 0
    raw_must = any(any(f.status == "must-fix" for f in raw_fs) for raw_fs in pillar_results_raw.values())
    waived_must = any(any(f.status == "must-fix" for f in w_fs) for w_fs in pillar_results_waived.values())
    # Verification coverage (v0.3.0 fix): of the verifiable findings
    # (pass + should-fix + must-fix + not-verified + waived), what fraction
    # actually has a verified status? `not-applicable` is OUT of the
    # denominator — we can't claim coverage for things that don't apply.
    # `waived` IS verified (the operator explicitly inspected it and
    # accepted the risk). Pre-v0.3.0 this math counted `waived` AND
    # excluded `not-applicable`, but treated `not-verified` as 50% credit
    # in the score itself — fixed in `_score_pillar`.
    scoreable = [f for fs in pillar_results_waived.values() for f in fs
                 if f.status in ("pass", "fail", "should-fix", "must-fix", "not-verified", "waived")
                 and not _is_advisory(f)]
    not_verified_count = sum(1 for f in scoreable if f.status == "not-verified")
    verified_count = len(scoreable) - not_verified_count
    coverage_pct = (verified_count * 100) // len(scoreable) if scoreable else 0
    rec = _go_live_recommendation(
        raw_must,
        waived_must,
        coverage_pct,
        waived_pct,
        sum(1 for p in pillars_block if p["status_with_waivers"] == "red"),
    )
    # Per-evidence freshness (issue #22). Append warnings in-place so they
    # land in the JSON manifest's warnings list.
    evidence_freshness = _compute_evidence_freshness(
        evidence, checked_at, freshness_hours, warnings=warnings,
    )
    return {
        "schema_version": "1.0",
        "tool": "threadlight-production-ready",
        "tool_version": VERSION,
        "checked_at": checked_at,
        "mode": "static" if static_only else ("quick" if quick else "full"),
        "agt_profile": agt_profile,
        "posture": posture,
        "score": {
            "raw_percent": raw_pct,
            "with_waivers_percent": waived_pct,
        },
        "verification_coverage": {
            "verified": verified_count,
            "total_scoreable": len(scoreable),
            "percent": coverage_pct,
        },
        "verification_debt": {
            "total": total_verification_debt,
            "by_pillar": verification_debt_by_pillar,
        },
        "go_live_recommendation": rec,
        "would_fail_hard_gate": raw_must,
        "include_experimental": include_experimental,
        "permission_tiers": {str(k): v for k, v in tiers.items()},
        "warnings": warnings,
        "safe_check_reference": safe_check_ref,
        "pillars": pillars_block,
        "evidence_register": [asdict(e) for e in evidence],
        "evidence_freshness": evidence_freshness,
        "waivers": list(waivers.values()),
        "not_verified_count": not_verified_count,
    }


# ---------------------------------------------------------------------------
# Markdown report renderer
# ---------------------------------------------------------------------------


STATUS_ICON = {
    "green": "🟢",
    "amber": "🟡",
    "red": "🔴",
    "not-applicable": "⚪",
    "pass": "✅",
    "fail": "❌",
    "should-fix": "⚠️",
    "must-fix": "❌",
    "not-verified": "❓",
    "waived": "🛡️",
}

ENTERPRISE_AREAS = (
    {
        "title": "DevOps",
        "pillars": ("network-posture", "identity-access", "secrets", "supply-chain"),
        "baseline": (
            "Private networking and explicit ingress/egress; dedicated workload identity "
            "(Agent Identity where supported, otherwise an explicitly designed managed identity); "
            "least privilege, protected secrets, reproducible configuration/images, "
            "approved release with functional checks and rollback."
        ),
        "modules": (
            "Citadel onboarding when selected; customer landing-zone integration; "
            "private-runner provisioning; multi-region and advanced rollout."
        ),
    },
    {
        "title": "Runtime governance",
        "pillars": ("agent-governance", "continuous-evals", "responsible-ai", "hitl-audit"),
        "baseline": (
            "Explicit tools, validated inputs, ordinary backend authorization and "
            "code execution disabled by default in the proposed enterprise configuration."
        ),
        "modules": (
            "SAFE/ACS tool governance and Agent Hooks for selected sensitive actions; "
            "authenticated human approval/resume; OBO where user-scoped access is required; "
            "grounding, quality and prompt-injection authority assurance."
        ),
    },
    {
        "title": "Operations",
        "pillars": ("observability", "cost", "reliability", "sre-handover", "model-lifecycle"),
        "baseline": (
            "Owner and escalation, health/telemetry, delivered alerts, runbook and recovery, "
            "cost visibility and budget ownership; backup/restore when durable state requires it."
        ),
        "modules": (
            "Azure SRE Agent, continuous evaluation and recurring red-team campaigns, "
            "advanced load testing, PAYG/PTU optimization, dedicated dashboards and upgrade automation."
        ),
    },
)


def _render_enterprise_handoff(manifest: dict) -> list[str]:
    """Project emitted findings into three areas without scoring or selecting controls."""
    out = [
        "## Enterprise handoff",
        "",
        "Rapid prototyping remains the default. This is a presentation-only guide for an "
        "explicit enterprise handoff, not proof that the enterprise baseline is satisfied.",
        "Baseline items below are requirements to assess, not controls installed by this report. "
        "Modules require explicit opt-in, not inferred from a domain, template or finding. "
        "A selected business requirement remains mandatory; optional does not mean waived.",
        "The existing findings, scores and gates are unchanged. Counts describe the emitted "
        "assessment scope, not evidence strength or acceptance of an entire area.",
        "",
    ]
    for area in ENTERPRISE_AREAS:
        findings = [
            finding
            for pillar in manifest["pillars"] if pillar["pillar"] in area["pillars"]
            for finding in pillar["findings"]
        ]
        counts = Counter(finding["status"] for finding in findings)
        open_ids = [
            f"`{finding['id']}`" for finding in findings
            if finding["status"] in {"must-fix", "should-fix", "not-verified", "fail", "warn"}
        ]
        out.extend([
            f"### {area['title']}",
            "",
            f"**Enterprise baseline:** {area['baseline']}",
            "",
            f"**Optional / conditional modules:** {area['modules']}",
            "",
            "**Existing findings:** " + (
                "; ".join(f"{status}: {count}" for status, count in sorted(counts.items()))
                if counts else "none in the current assessment scope"
            ) + ".",
            "",
        ])
        if not findings or all(finding["status"] == "not-applicable" for finding in findings):
            out.append("No applicable findings in this view; baseline acceptance is not established.")
        elif open_ids:
            out.append("**Open finding references:** " + ", ".join(open_ids) + ". See the pillar detail below.")
        else:
            out.append("No open finding references in this view; baseline acceptance is not established.")
        out.append("")
    return out


def _render_report(manifest: dict, posture: dict, pillar_results_waived: dict[str, list[Finding]],
                   evidence: list[EvidenceEntry], waivers: dict[str, dict], warnings: list[str]) -> str:
    out: list[str] = []
    out.append(f"# Production-Readiness Report")
    out.append("")
    out.append(f"*Generated by `threadlight-production-ready` v{VERSION} at {manifest['checked_at']}*")
    out.append("")
    out.extend(_render_enterprise_handoff(manifest))
    # 1. Executive summary
    out.append("## 1. Executive summary")
    out.append("")
    out.append("The legacy advisory scorecard follows. Its recommendation and count-based "
               "confidence label are not enterprise-baseline acceptance or runtime certification.")
    out.append("")
    rec = manifest["go_live_recommendation"]
    rec_label = {
        "ready": "🟢 READY",
        "ready_with_waivers": "🟡 READY WITH WAIVERS",
        "ready_with_residual_risk": "🟡 READY WITH RESIDUAL RISK",
        "ready_with_unverified_risk": "🟡 READY WITH UNVERIFIED RISK",
        "not_ready": "🔴 NOT READY",
    }[rec]
    cov = manifest["verification_coverage"]
    confidence = _evidence_confidence(cov["percent"])
    package = manifest.get("foundry_package") or {}
    if package.get("status") == "COMPLETE":
        out.append("- **Full Foundry package:** COMPLETE — real Foundry agent, tracing, executed eval with custom rubric (continuous evaluation optional)")
    elif package:
        out.append("- **Full Foundry package:** INCOMPLETE — missing: " + "; ".join(package.get("missing") or ["unknown"]))
    out.append(f"- **Go-live recommendation:** {rec_label}")
    out.append(f"- **Raw score:** {manifest['score']['raw_percent']}%   **With waivers:** {manifest['score']['with_waivers_percent']}%")
    out.append(f"- **Verification coverage:** {cov['verified']}/{cov['total_scoreable']} checks verified ({cov['percent']}%) — the rest are `not-verified`")
    out.append(f"- **Evidence confidence:** {confidence} — `HIGH` ≥80%, `MEDIUM` 50–79%, `LOW` <50%. See Appendix for permission-tier breakdown.")
    out.append(f"- **Resolved posture:** `{posture['resolved']}` (declared: `{posture['declared'] or 'unset'}`, detected: `{posture['detected'] or 'none'}`)")
    out.append(f"- **Mode:** {manifest['mode']}   **AGT profile:** {manifest['agt_profile']}")
    out.append(f"- **Would fail a hard gate?** {'YES' if manifest['would_fail_hard_gate'] else 'no'}")
    out.append(f"- **Not-verified findings:** {manifest['not_verified_count']} (live probes that could not run — see Appendix)")
    debt = manifest.get("verification_debt") or {}
    debt_total = debt.get("total", manifest.get("not_verified_count", 0))
    if debt_total:
        top_debt = sorted(
            ((p, n) for p, n in (debt.get("by_pillar") or {}).items() if n),
            key=lambda kv: -kv[1],
        )[:3]
        top_label = ", ".join(f"{p}={n}" for p, n in top_debt) if top_debt else "—"
        out.append(
            f"- **Verification debt:** {debt_total} not-verified findings (top pillars: {top_label}). "
            f"`not-verified` no longer earns partial score credit in v0.3.0."
        )
    else:
        out.append("- **Verification debt:** 0 in the current scored scope; not proof that every required control was executed.")
    # Per-evidence freshness banner (issue #22). Only added when the run's
    # oldest evidence is older than `freshness_hours` before `checked_at`.
    ef = manifest.get("evidence_freshness") or {}
    if ef.get("stale"):
        oldest = ef.get("oldest_captured_at") or "?"
        threshold = ef.get("threshold_hours", DEFAULT_FRESHNESS_HOURS)
        delta_label = ""
        try:
            oldest_dt = datetime.strptime(oldest, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            checked_dt = datetime.strptime(manifest["checked_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            delta_h = int((checked_dt - oldest_dt).total_seconds() // 3600)
            delta_label = f" ({delta_h}h before report)"
        except (ValueError, TypeError, KeyError):
            pass
        out.append(
            f"- **Oldest evidence:** {oldest}{delta_label} — exceeds freshness "
            f"window ({threshold}h). Some evidence may be stale."
        )
    if posture["resolved"] != POSTURE_CITADEL:
        out.append("")
        out.append(f"> **Optional Citadel integration.** Current target is `{posture['resolved']}`. "
                   "Reuse the approved platform boundary; this report does not select or provision a hub. "
                   "Choose Citadel explicitly only when it is part of the intended architecture.")
    out.append("")
    # Top 5 gaps
    all_gaps = [f for pid in PILLAR_IDS for f in pillar_results_waived.get(pid, []) if f.status in ("must-fix", "should-fix")]
    all_gaps.sort(key=lambda f: (0 if f.status == "must-fix" else 1, f.id))
    out.append("**Top gaps:**")
    if all_gaps:
        for f in all_gaps[:5]:
            out.append(f"- {STATUS_ICON[f.status]} `{f.id}` ({f.pillar}) — {f.title}. {f.detail}")
    else:
        out.append("- (none)")
    out.append("")
    # 2. Posture diagram
    out.append("## 2. Posture diagram")
    out.append("")
    out.append("```mermaid")
    out.append("flowchart LR")
    out.append("  user[User] --> entry[Entry surface]")
    if posture["resolved"] == POSTURE_CITADEL:
        out.append("  entry --> hub[Citadel APIM hub]")
        out.append("  hub --> spoke[Foundry account spoke]")
    elif posture["resolved"] == POSTURE_AGT:
        out.append("  entry --> agt[AGT policy-governed agent]")
        out.append("  agt --> spoke[Foundry account]")
    elif posture["resolved"] == POSTURE_HYBRID:
        out.append("  entry --> hub[Citadel APIM hub]")
        out.append("  hub --> agt[AGT policy-governed agent]")
        out.append("  agt --> spoke[Foundry account spoke]")
    else:
        out.append("  entry --> gw[Standard AI Gateway]")
        out.append("  gw --> spoke[Foundry account]")
    out.append("  spoke --> models[Model deployments]")
    out.append("  spoke --> obs[App Insights + Log Analytics]")
    out.append("```")
    out.append("")
    # 3. Hard-gate preview
    out.append("## 3. Hard-gate preview")
    out.append("")
    musts = [f for pid in PILLAR_IDS for f in pillar_results_waived.get(pid, []) if f.status == "must-fix"]
    if not manifest["would_fail_hard_gate"]:
        out.append("No raw must-fix flag in this assessment; this does not establish enterprise baseline acceptance.")
    else:
        out.append("❌ **Would fail a hard gate.** Existing raw blockers remain; "
                   "waivers or overrides do not clear this raw flag.")
    if musts:
        out.append("")
        out.append("Must-fix findings in the current detailed view:")
        for f in musts:
            out.append(f"- `{f.id}` ({f.pillar}): {f.title}")
    out.append("")
    # 4. Pillar scorecard
    out.append("## 4. Pillar scorecard")
    out.append("")
    out.append("| Pillar | Status (with waivers) | Status (raw) | Raw % | With waivers % |")
    out.append("|---|---|---|---|---|")
    for p in manifest["pillars"]:
        out.append(f"| {p['title']} | {STATUS_ICON.get(p['status_with_waivers'], '?')} {p['status_with_waivers']} | {STATUS_ICON.get(p['status_raw'], '?')} {p['status_raw']} | {p['score_raw']}% | {p['score_with_waivers']}% |")
    out.append("")
    # 5. Pillar deep-dives
    out.append("## 5. Pillar deep-dives")
    out.append("")
    for pid in PILLAR_IDS:
        findings = pillar_results_waived.get(pid, [])
        if not findings:
            continue
        out.append(f"### {PILLAR_TITLES[pid]}")
        out.append("")
        out.append("| Finding | Severity | Status | Detail |")
        out.append("|---|---|---|---|")
        for f in findings:
            tier_label = TIER_TO_LABEL.get(f.tier, str(f.tier))
            detail = (f.detail or "").replace("|", "\\|")
            extra = f" (tier: {tier_label})" if f.tier > 0 else ""
            wsuffix = f" — waiver {f.waiver_id}" if f.waiver_id else ""
            override_reason = getattr(f, "override_reason", None)
            override_customer = getattr(f, "override_customer", None)
            osuffix = ""
            if override_reason:
                safe_customer = str(override_customer or "unknown").replace("|", "\\|")
                safe_reason = str(override_reason).replace("|", "\\|")
                osuffix = f" — customer override {safe_customer}: {safe_reason}"
            out.append(f"| `{f.id}` | {f.severity} | {STATUS_ICON.get(f.status, '?')} {f.status} | {detail}{extra}{wsuffix}{osuffix} |")
        out.append("")
    # 6. Uplift plan
    out.append("## 6. Uplift plan (suggested order)")
    out.append("")
    uplift_links = {
        "network-posture": "`threadlight-citadel-spoke`, `microsoft-foundry`",
        "agent-governance": "`threadlight-govern/references/agt-inprocess`",
        "identity-access": "`threadlight-deploy/references/hosted-agent/maf`, `threadlight-tenant-isolation`",
        "secrets": "`threadlight-deploy/references/azd-modules`",
        "observability": "`threadlight-deploy/references/observability`",
        "continuous-evals": "`microsoft-foundry`",
        "responsible-ai": "`threadlight-govern/references/agt-inprocess`",
        "hitl-audit": "`threadlight-hitl-patterns`",
        "supply-chain": "`threadlight-deploy/references/azd-modules`",
        "cost": "`paygo-ptu-cost-analyzer`",
        "reliability": "`microsoft-foundry`",
        "sre-handover": "`azure-sre-agent` (recipe: `threadlight-pilot-handover`)",
        "model-lifecycle": "`microsoft-foundry`",
    }
    step = 1
    for f in all_gaps:
        out.append(f"{step}. **{f.id}** — {f.title}. See: {uplift_links.get(f.pillar, '(see pillar reference)')}")
        step += 1
    if step == 1:
        out.append("_No must-fix or should-fix steps in this view. Review unverified evidence, "
                   "applicability and owner acceptance before release._")
    out.append("")
    # 7. Cost projection
    out.append("## 7. Cost projection")
    out.append("")
    out.append("_v1: high-level reminders only. For deep PAYG vs PTU analysis, run `paygo-ptu-cost-analyzer`._")
    out.append("")
    out.append("- Pricing plan declared in SPEC: " + ("yes" if any(f.id == "COST-001" and f.status == "pass" for fs in pillar_results_waived.values() for f in fs) else "no"))
    out.append("- Budget alerts wired: " + ("yes" if any(f.id == "COST-101" and f.status == "pass" for fs in pillar_results_waived.values() for f in fs) else "no / not-verified"))
    cost_evidence = manifest.get("cost_evidence") or {}
    source_paths = cost_evidence.get("source_paths") or {}
    if isinstance(source_paths, dict):
        forecast_path = source_paths.get("forecast") or _COST_EVIDENCE_SOURCE_PATHS["forecast"]
        actuals_path = source_paths.get("actuals") or _COST_EVIDENCE_SOURCE_PATHS["actuals"]
        reconcile_path = (
            source_paths.get("reconciliation")
            or _COST_EVIDENCE_SOURCE_PATHS["reconciliation"]
        )
    else:
        forecast_path = _COST_EVIDENCE_SOURCE_PATHS["forecast"]
        actuals_path = _COST_EVIDENCE_SOURCE_PATHS["actuals"]
        reconcile_path = _COST_EVIDENCE_SOURCE_PATHS["reconciliation"]
    out.append(f"- Forecast manifest: `{forecast_path}`.")
    out.append(
        f"- Reconciled actuals bundle: `{reconcile_path}` + `{actuals_path}`."
    )
    if cost_evidence.get("status") == "pass":
        start = cost_evidence.get("actuals_window_start") or "unknown"
        end = cost_evidence.get("actuals_window_end") or "unknown"
        sub = cost_evidence.get("actuals_subscription_id") or "unknown"
        rg = cost_evidence.get("actuals_resource_group") or "unknown"
        actual = _fmt_usd(cost_evidence.get("actual_window_usd"))
        forecast_window = cost_evidence.get("forecast_window_usd")
        forecast_monthly = cost_evidence.get("forecast_monthly_usd")
        if _is_finite_number(forecast_window):
            forecast_label = _fmt_usd(forecast_window)
        elif _is_finite_number(forecast_monthly):
            forecast_label = _fmt_usd(forecast_monthly) + " monthly"
        else:
            forecast_label = "unknown"
        variance = _fmt_ratio_pct(cost_evidence.get("variance_pct"))
        signed_variance = (
            ("+" if float(cost_evidence.get("variance_pct")) >= 0 else "")
            + variance
            if _is_finite_number(cost_evidence.get("variance_pct"))
            else variance
        )
        out.append(f"- Actuals window: `{start} → {end}`.")
        out.append(
            f"- Actuals scope: subscription `{sub}`, resource group `{rg}`."
        )
        out.append(
            f"- Window totals vs forecast: actual `{actual}` vs forecast "
            f"`{forecast_label}` (`{signed_variance}` variance)."
        )
        out.append(
            f"- Coverage: projection attribution "
            f"`{_fmt_ratio_pct(cost_evidence.get('projection_attribution_coverage_pct'))}`; "
            f"source resource IDs "
            f"`{_fmt_ratio_pct(cost_evidence.get('source_resource_id_coverage_pct'))}`."
        )
        out.append(
            f"- Unallocated actual cost: "
            f"`{_fmt_usd(cost_evidence.get('unallocated_actual_cost_usd'))}`."
        )
        measured = cost_evidence.get("cost_per_successful_interaction_usd")
        measured_label = _fmt_usd(measured, 4) if _is_finite_number(measured) else "not-verified"
        out.append(
            f"- Measured cost / successful interaction: `{measured_label}`."
        )
    elif cost_evidence.get("detail"):
        out.append(
            f"- Forecast-only / actuals not verified: {cost_evidence.get('detail')}."
        )
    out.append("")
    # 8. Outcome KPI scorecard
    out.append("## 8. Outcome KPI scorecard")
    out.append("")
    kpi = manifest.get("kpi_scorecard") or {}
    if kpi:
        def _yn(v: bool) -> str:
            return "✅ yes" if v else "⚠️ no"
        pr_val = kpi.get("eval_pass_rate")
        cpi_val = kpi.get("cost_per_interaction_usd")
        pr_str = f"{pr_val:.0%}" if isinstance(pr_val, (int, float)) else "not-verified"
        cpi_str = f"${cpi_val:.4f}" if isinstance(cpi_val, (int, float)) else "not-verified"
        out.append("Joins the three outcome signals a production review needs (eval quality + measured unit cost + live telemetry):")
        out.append("")
        out.append("| KPI signal | Value | Source |")
        out.append("|---|---|---|")
        out.append(f"| Eval pass-rate | {pr_str} | `specs/evals-manifest.json` (threadlight-evals) |")
        out.append(f"| Actual cost / successful interaction | {cpi_str} | "
                   "`specs/cost-reconciliation-manifest.json` (threadlight-consumption-iq actuals) |")
        out.append(f"| Traces emitting | {_yn(bool(kpi.get('traces_emit')))} | threadlight-deploy/references/observability / OTel wiring |")
        out.append("")
        out.append("| Baseline declared | Status |")
        out.append("|---|---|")
        out.append(f"| Latency | {_yn(bool(kpi.get('latency_declared')))} |")
        out.append(f"| Cost-per-interaction | {_yn(bool(kpi.get('cost_per_interaction_declared')))} |")
        out.append(f"| Success-rate | {_yn(bool(kpi.get('success_rate_declared')))} |")
        out.append(f"| Deviation alert wired | {_yn(bool(kpi.get('deviation_alert_present')))} |")
        out.append("")
        out.append("_Scored as `KPI-001` (baselines), `KPI-002` (deviation alert), `KPI-003` "
                   "(scorecard joinable) under pillar 5. Run `microsoft-foundry` and paste eval "
                   "thresholds into SPEC § 9._")
    else:
        out.append("_v1: eval live probes are stubbed. Run `microsoft-foundry` and paste the result into SPEC § 9._")
    out.append("")
    # 9. Residual risk + rollout/rollback
    out.append("## 9. Residual risk, RACI, rollout / rollback / cutover")
    out.append("")
    out.append("### Residual risk register")
    out.append("")
    if waivers:
        out.append("| Waiver ID | Finding | Owner | Expiry | Justification |")
        out.append("|---|---|---|---|---|")
        for w in waivers.values():
            out.append(f"| `{w['id']}` | `{w['finding_id']}` | {w['owner']} | {w['expiry']} | {w['justification']} |")
    else:
        out.append("_No waivers accepted._")
    out.append("")
    out.append("### RACI (template — fill before go-live)")
    out.append("")
    out.append("| Activity | Responsible | Accountable | Consulted | Informed |")
    out.append("|---|---|---|---|---|")
    out.append("| Deploy / cutover | _TBD_ | _TBD_ | _TBD_ | _TBD_ |")
    out.append("| Incident response | _TBD_ | _TBD_ | _TBD_ | _TBD_ |")
    out.append("| Eval failures | _TBD_ | _TBD_ | _TBD_ | _TBD_ |")
    out.append("| Cost variance | _TBD_ | _TBD_ | _TBD_ | _TBD_ |")
    out.append("")
    out.append("### Rollout / rollback / cutover (template)")
    out.append("")
    out.append("1. **Rollout window:** _e.g. T0+0 → T0+2h business hours, low-traffic._")
    out.append("2. **Pre-cutover smoke:** rerun `safe-check --phase post-deploy`; rerun this skill `--quick`.")
    out.append("3. **Rollback trigger:** `must-fix` finding regression OR eval pass-rate drop > X%.")
    out.append("4. **Rollback steps:** restore the previously accepted immutable version using the "
               "approved route/revision procedure; verify service health and data compatibility. "
               "This template is not permission to change deployment or traffic.")
    out.append("5. **Comms:** owner notifies `#agent-prod` channel at T-1h, T0, T0+2h.")
    out.append("")
    # 10. Appendix
    out.append("## 10. Appendix")
    out.append("")
    out.append("### Evidence register")
    out.append("")
    if evidence:
        out.append("| Ref | Pillar | Tier | Collected | Command | Result | Notes |")
        out.append("|---|---|---|---|---|---|---|")
        for e in evidence:
            collected = e.captured_at or "—"
            out.append(f"| `{e.ref}` | {e.pillar} | T{e.tier} | `{collected}` | `{e.command}` | {e.result} | {e.notes} |")
    else:
        out.append("_No evidence captured (static mode or no Azure access)._")
    out.append("")
    out.append("### What was not verified")
    out.append("")
    nv = [f for fs in pillar_results_waived.values() for f in fs if f.status == "not-verified"]
    if nv:
        out.append("| Finding | Pillar | Tier | Reason |")
        out.append("|---|---|---|---|")
        for f in nv:
            out.append(f"| `{f.id}` | {f.pillar} | T{f.tier} | {f.detail} |")
    else:
        out.append("_No not-verified findings in the supplied view; omitted or non-applicable controls are not execution proof._")
    out.append("")
    out.append("### Warnings during this run")
    out.append("")
    if warnings:
        for w in warnings:
            out.append(f"- {w}")
    else:
        out.append("_None._")
    out.append("")
    out.append("### Glossary")
    out.append("")
    out.append("- **AGT** — Agent Governance Toolkit (`agent-governance-toolkit`, CLI `agt`). A committed policy that CI lints (`agt lint-policy`), replays against fixtures (`agt test`), and verifies (`agt verify` → OWASP ASI 2026 attestation); optionally enforced in the agent runtime via `agent_compliance` evaluators.")
    out.append("- **Citadel spoke** — Foundry account fronted by an APIM-based AI Hub Gateway (Citadel). See `threadlight-citadel-hub` and `threadlight-citadel-spoke`.")
    out.append("- **OWASP ASI 2026** — OWASP AI/Agentic Security Initiative top-N risks reference.")
    out.append("")
    out.append(f"_End of report. Manifest: see `tests/production-readiness-manifest.json`._")
    return "\n".join(out)


# ---------------------------------------------------------------------------
# main / orchestration
# ---------------------------------------------------------------------------


def _az_available() -> bool:
    try:
        proc = subprocess.run("az --version", shell=True, capture_output=True, text=True, check=False)
        return proc.returncode == 0
    except (FileNotFoundError, OSError):
        return False


def _detect_apim_evidence(sub: str | None, rg: str | None, az_ok: bool) -> bool | None:
    """Return True if we can see an APIM-fronted Foundry connection in this RG."""
    if not (az_ok and sub and rg):
        return None
    data = _az_json("resource", "list", "--resource-group", rg, "--subscription", sub, "--query", "[?type=='Microsoft.ApiManagement/service']")
    return bool(data)


def _extract_sub_rg(manifest: dict, azd_env: dict[str, str]) -> tuple[str | None, str | None]:
    scope = _manifest_or_azd_target_scope(manifest, azd_env)
    return scope.subscription_id, scope.resource_group


def _build_evidence_ref(pillar: str, idx: int) -> str:
    return f"E-{pillar}-{idx:03d}"


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="production_ready",
        description="Advisory production-readiness checker for threadlight pilots.",
    )
    p.add_argument("--pillar", default="", help="comma-separated subset (default: all 13)")
    p.add_argument("--static", action="store_true", help="skip live Azure probes")
    p.add_argument("--allow-subscription-mismatch", action="store_true",
                   help="run live probes even when the probe subscription differs from the "
                        "azd environment's AZURE_SUBSCRIPTION_ID (recorded as a warning)")
    p.add_argument("--quick", action="store_true", help="only the first live check per pillar")
    p.add_argument("--target", choices=["citadel-spoke", "agt", "standard-ai-gateway", "hybrid"],
                   default=None, help="override posture resolution")
    p.add_argument("--agt-profile", choices=["auto", "v3_7", "v4_preview", "none"], default="auto",
                   help="AGT profile (default: auto-detect from source)")
    p.add_argument("--waivers", default="tests/production-readiness-waivers.json",
                   help="waiver file path (optional)")
    p.add_argument("--accept-stale-safe-check", action="store_true",
                   help="accept stale or hash-mismatched safe-check manifest")
    p.add_argument("--freshness-hours", type=int, default=24, help="max safe-check age (default 24)")
    p.add_argument("--out", default="tests/production-readiness-manifest.json",
                   help="JSON manifest output path")
    p.add_argument("--report", default="docs/production-readiness-report.md",
                   help="markdown report output path")
    p.add_argument("--in-postdeploy", default="tests/postdeploy-manifest.json",
                   help="safe-check post-deploy manifest path")
    p.add_argument("--in-manifest", default="specs/manifest.json",
                   help="deployment manifest path")
    p.add_argument("--in-spec", default="specs/SPEC.md",
                   help="(unused in v1 - SPEC is read from manifest's repo root)")
    p.add_argument("--root", default=".", help="repo root (default: cwd)")
    p.add_argument("--quiet", action="store_true", help="suppress non-error stdout")
    p.add_argument("--include-experimental", action="store_true",
                   help="include experimental finding IDs in scoring (default: excluded)")
    p.add_argument("--diff", metavar="MANIFEST",
                   help="compare current run against a prior manifest JSON; emit diff to stdout and exit")
    p.add_argument("--gate-preview", action="store_true",
                   help="treat any must-fix as a hard-gate preview: exit 2 if would-fail-hard-gate is true")
    p.add_argument("--remediate", metavar="FINDING_ID",
                   help="print the remediation recipe for a finding ID (from references/remediation-recipes.yaml, "
                        "falling back to references/remediation-recipes/{FINDING_ID}.md) and exit")
    p.add_argument("--trend-csv", metavar="PATH", default="tests/production-readiness-trend.csv",
                   help="append a row per run (date, score, posture, debt) for trending; set to '' to disable")
    p.add_argument("--secure-score-floor", type=int, default=60,
                   help="Defender Secure Score percent floor for GOV-104 (default 60)")
    # v0.4.0 production-onboarding flags
    p.add_argument("--onboard", action="store_true",
                   help="Enter 3-phase production onboarding mode (framing wizard + apply-plan.json)")
    p.add_argument("--framing-file", default=None,
                   help="JSON file with framing answers (skips the interactive wizard)")
    p.add_argument("--apply-plan-out", default=None,
                   help="Path to write apply-plan.json (default: tests/production-readiness-apply-plan.json)")
    p.add_argument("--scaffold-cicd", action="store_true",
                   help="Phase 3: write .github/workflows/azd-deploy-prod.yml + UAMI runbook from templates")
    p.add_argument("--no-rights-probe", action="store_true",
                   help="Skip the live provisioning-rights probe (use framing answer only)")
    p.add_argument("--target-sub", default=None,
                   help="Override target subscription ID (otherwise read from framing or manifest)")
    p.add_argument("--target-rg", default=None,
                   help="Override target resource group (otherwise read from framing or manifest)")
    p.add_argument("--repo-full-name", default=None,
                   help="owner/repo string for CI/CD scaffolds (auto-detected from git remote if omitted)")
    p.add_argument("--customer-overrides", default=None,
                   help="Path to a customer-overrides.yaml file (SPEC §12). "
                        "Status-flips only. Must-fix findings cannot be overridden — "
                        "attempting to do so exits 2.")
    p.add_argument("--version", action="version", version=f"production_ready.py {VERSION}")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    root = Path(args.root).resolve()

    # --customer-overrides is only honored on the v0.3.0 assess codepath
    # (it flips finding statuses in-memory before report/manifest emit).
    # Combining it with --remediate (recipe-print side-channel) or --onboard
    # (apply-plan emit, no findings flip) would silently drop the overrides.
    # PR #34 review / W3: reject loudly at argparse-time rather than ignore.
    if args.customer_overrides and (args.remediate or args.onboard):
        incompat = "--remediate" if args.remediate else "--onboard"
        _eprint(
            f"error: --customer-overrides cannot be combined with {incompat}. "
            "Overrides are applied during the v0.3.0 assessment pass (which "
            "flips finding statuses before report emit). The %s codepath "
            "does not run that pass, so the overrides would be silently "
            "dropped. Either run the assessment without %s, or drop "
            "--customer-overrides." % (incompat, incompat)
        )
        return 2

    # --remediate is a side-channel: print the recipe and exit. Doesn't need
    # any other inputs.
    if args.remediate:
        return _emit_remediation(root, args.remediate)

    # --scaffold-cicd standalone: when no assessor input is available in cwd
    # (no specs/manifest.json), render templates + exit. Doesn't run the
    # assessor. If specs/manifest.json IS present, fall through to the
    # v0.3.0 main() path; the scaffold will run at the end after the
    # assessment. Combined with --onboard, scaffolding fires AFTER
    # apply-plan is written (see the --onboard block below).
    if args.scaffold_cicd and not args.onboard:
        manifest_in = root / args.in_manifest
        if not manifest_in.is_file():
            # Standalone-scaffold path: same W3 reasoning — overrides
            # would be silently dropped here too.
            if args.customer_overrides:
                _eprint(
                    "error: --customer-overrides cannot be combined with "
                    "standalone --scaffold-cicd (no manifest at "
                    f"{manifest_in}). Run the v0.3.0 assessment first, or "
                    "drop --customer-overrides."
                )
                return 2
            framing = (load_framing_file(args.framing_file) if args.framing_file
                       else run_framing_wizard())
            repo = args.repo_full_name or _detect_repo_full_name(os.getcwd())
            if not repo:
                _eprint("--scaffold-cicd: could not detect repo owner/repo; pass --repo-full-name.")
                return 2
            written = _scaffold_cicd(framing, repo, out_root=os.getcwd())
            for p in written:
                _eprint(f"wrote {p}")
            return 0
        # else fall through; the v0.3.0 main path injects v0.4.0 hooks at the end.

    # --onboard is the v0.4.0 3-phase production-onboarding side-channel.
    # Phase 1 (Assess) is implemented here; Phase 2 (Refine + Deploy) and
    # Phase 3 (CI/CD Handoff) run downstream in the agent driven by
    # apply-plan.json. _run_assessment_for_onboard emits the phase-2
    # decision banner to stderr before apply-plan.json is materialized.
    if args.onboard:
        framing = (load_framing_file(args.framing_file) if args.framing_file
                   else run_framing_wizard())
        manifest = _run_assessment_for_onboard(args, framing)
        recipes = load_recipe_catalog(_recipe_catalog_dir())
        plan = build_apply_plan(
            manifest=manifest,
            recipes=recipes,
            framing=framing,
            framing_path=args.framing_file,
        )
        out_path = args.apply_plan_out or str(Path(args.out) / "apply-plan.json")
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        write_apply_plan(plan, out_path)
        # Phase 3: if --scaffold-cicd is also set, render templates now.
        # Otherwise hint the operator if apply-plan has deferred-to-pipeline items.
        if args.scaffold_cicd:
            repo = args.repo_full_name or _detect_repo_full_name(os.getcwd())
            if not repo:
                _eprint("--scaffold-cicd: could not detect repo owner/repo; pass --repo-full-name. Skipping scaffold.")
            else:
                written = _scaffold_cicd(framing, repo, out_root=os.getcwd())
                for p in written:
                    _eprint(f"wrote {p}")
        else:
            _hint_pipeline_scaffold_if_needed(plan, scaffold_cicd_flag=False)
        return 0

    if not args.quiet:
        print(f"threadlight-production-ready v{VERSION}")
        _print_active_context()

    # 1. Load manifest + post-deploy
    manifest_path = root / args.in_manifest
    postdeploy_path = root / args.in_postdeploy
    manifest = _load_manifest(manifest_path)
    postdeploy, pd_warns = _load_postdeploy(
        postdeploy_path, args.accept_stale_safe_check, args.freshness_hours
    )
    bind_warns = _validate_manifest_binding(manifest, postdeploy, args.accept_stale_safe_check)
    warnings = pd_warns + bind_warns

    # 2. Waivers — loaded here; binding validated AFTER posture resolution.
    waivers_path = root / args.waivers if args.waivers else None
    waivers, waiver_binding, waiver_errs = _load_waivers(waivers_path)
    warnings.extend(waiver_errs)
    customer_overrides = None
    if args.customer_overrides:
        try:
            customer_overrides = _load_customer_overrides(args.customer_overrides)
            _validate_customer_overrides(customer_overrides)
        except (FileNotFoundError, ValueError) as e:
            _eprint(f"error: customer-overrides: {e}")
            return 2

    # 3. Context — inject CLI-flag overrides into manifest so checks see them.
    # `--secure-score-floor` is read by GOV-104 via `ctx.manifest`; threading it
    # here keeps the CLI flag honest while letting an explicit manifest entry win.
    manifest.setdefault("secure_score_floor", args.secure_score_floor)
    try:
        ctx = RepoContext.from_repo(root, manifest)
    except PrerequisiteError as e:
        _eprint(f"error: {e}")
        return 2
    framing = load_framing_file(args.framing_file) if args.framing_file else None
    ctx.assessment_target_scope = _resolve_assessment_target_scope(
        manifest=manifest,
        azd_env=ctx.azd_env,
        target_sub=args.target_sub,
        target_rg=args.target_rg,
        framing=framing,
    )

    # 3b. Missing SPEC § 12 — soft warning, NOT exit 2 (rubber-duck #1).
    # When §12 is absent or empty, the skill still runs; posture falls back to
    # standard-ai-gateway and a warning surfaces this verification debt.
    if not any(v for v in ctx.spec_12.values()):
        warnings.append(
            "RDY-002: SPEC § 12 (Production Readiness) is missing or empty — "
            "posture, RTO/RPO, SLA, residency, incident owner could not be "
            "verified against the spec. Add § 12 from `skills/threadlight-design/"
            "references/speckit-template.md` and re-run for a full scorecard."
        )

    # 4. Pillars to run
    requested = [p.strip() for p in args.pillar.split(",") if p.strip()] if args.pillar else PILLAR_IDS
    unknown = [p for p in requested if p not in PILLAR_IDS]
    if unknown:
        _eprint(f"error: unknown pillar(s): {unknown}. Known: {PILLAR_IDS}")
        return 2
    pillars_to_run = [p for p in PILLAR_IDS if p in requested]

    # 5. Az + posture + tiers
    az_ok = _az_available()
    if not args.static and not az_ok:
        warnings.append("`az` CLI not found on PATH — live probes degraded to not-verified")
    sub = ctx.assessment_target_scope.subscription_id
    rg = ctx.assessment_target_scope.resource_group
    if not args.static:
        ctx_line, sub_error = _probe_subscription_context(ctx.assessment_target_scope, ctx.azd_env)
        if not args.quiet:
            print(ctx_line)
        if sub_error and not args.allow_subscription_mismatch:
            _eprint(f"error: {sub_error}")
            return 2
        if sub_error:
            warnings.append(f"SUB-MISMATCH (allowed): {sub_error}")
    apim_evidence = None
    if not args.static:
        apim_evidence = _detect_apim_evidence(sub, rg, az_ok)
    declared, detected, resolved = _resolve_posture(args.target, ctx.spec_12, ctx.spec_11b, apim_evidence)
    posture = {"declared": declared, "detected": detected, "resolved": resolved}
    tiers = _probe_tiers(sub, rg, az_ok) if not args.static else {0: True, 1: False, 2: False, 3: False, 4: False, 5: False}

    # 5b. Validate waiver binding against THIS run (sub/rg/posture/deployment).
    # Done after posture resolution so the binding can vet target_posture.
    # Done before pillar runs so an unbound or mismatched file doesn't silently
    # apply waivers that were approved for a different MVP. Backward-compat:
    # missing binding still applies waivers but emits a loud UNBOUND warning.
    if waivers_path is not None and waivers_path.exists():
        dm_sha = _sha256_block(postdeploy.get("deployment_manifest") or {})
        apply_waivers, binding_msgs = _validate_waiver_binding(
            waiver_binding, sub, rg, dm_sha, resolved,
        )
        warnings.extend(binding_msgs)
        if not apply_waivers:
            waivers = {}

    # 6. AGT profile
    agt_profile = _detect_agt_profile(ctx, args.agt_profile)

    # 7. Run pillars
    pillar_findings_raw: dict[str, list[Finding]] = {}
    pillar_findings_waived: dict[str, list[Finding]] = {}
    evidence_all: list[EvidenceEntry] = []
    for pid in pillars_to_run:
        findings, evid = _run_pillar(
            pid, ctx,
            static_only=args.static,
            tiers=tiers,
            sub=sub,
            rg=rg,
            resolved_posture=resolved,
            agt_profile=agt_profile,
            quick=args.quick,
        )
        # mark Citadel-only findings as not-applicable if posture isn't Citadel
        if resolved != POSTURE_CITADEL:
            patched = []
            for f in findings:
                if f.id.startswith("NET-5"):
                    nf = Finding(**asdict(f))
                    nf.status = "not-applicable"
                    nf.detail = f"Not applicable: resolved posture is `{resolved}`, not citadel-spoke."
                    patched.append(nf)
                else:
                    patched.append(f)
            findings = patched
        pillar_findings_raw[pid] = findings
        pillar_findings_waived[pid] = _apply_waivers(findings, waivers)
        evidence_all.extend(evid)

    # For pillars NOT requested, fill in empty (so manifest stays shape-stable)
    for pid in PILLAR_IDS:
        pillar_findings_raw.setdefault(pid, [])
        pillar_findings_waived.setdefault(pid, [])

    # 7b. POS-001 — declared posture contradiction.
    # Fire when SE declared an enterprise posture (citadel-spoke, agt, hybrid)
    # but live evidence found nothing matching it AND tier 1 ran. Skipped when
    # tier 1 was unreachable (we'd be guessing) or pillar wasn't requested.
    if (
        "network-posture" in pillars_to_run
        and declared in (POSTURE_CITADEL, POSTURE_AGT, POSTURE_HYBRID)
        and not detected
        and tiers.get(1, False)
    ):
        pos_finding = _mk_finding(
            "POS-001",
            status="should-fix",
            detail=(
                f"SPEC § 12 declares `target_posture: {declared}` but live "
                "evidence (APIM, Foundry connection, AGT policy gate) did not "
                "confirm it. Either the deployment hasn't reached the declared "
                "posture yet, the operator running this skill lacks permission "
                "to see the hub-side resources, or the declaration is stale. "
                "Architecture review should resolve this before customer "
                "sign-off — production-readiness reports that contradict the "
                "spec erode trust."
            ),
        )
        pillar_findings_raw["network-posture"].append(pos_finding)
        pillar_findings_waived["network-posture"] = _apply_waivers(
            pillar_findings_raw["network-posture"], waivers,
        )

    if customer_overrides:
        for pid in PILLAR_IDS:
            pillar_findings_waived[pid] = _apply_customer_overrides(
                pillar_findings_waived.get(pid, []), customer_overrides,
            )

    # 8. Build manifest + report
    safe_check_ref = {
        "phase": postdeploy.get("phase"),
        "checked_at": postdeploy.get("checked_at"),
        "deployment_manifest_sha256": _sha256_block(postdeploy.get("deployment_manifest") or {}),
        "source_path": str(postdeploy_path.relative_to(root) if postdeploy_path.is_relative_to(root) else postdeploy_path),
    }
    out_manifest = _build_manifest(
        posture=posture,
        pillar_results_raw=pillar_findings_raw,
        pillar_results_waived=pillar_findings_waived,
        evidence=evidence_all,
        not_verified=[f for fs in pillar_findings_waived.values() for f in fs if f.status == "not-verified"],
        waivers=waivers,
        tiers=tiers,
        warnings=warnings,
        agt_profile=agt_profile,
        safe_check_ref=safe_check_ref,
        quick=args.quick,
        static_only=args.static,
        freshness_hours=args.freshness_hours,
        include_experimental=args.include_experimental,
    )
    out_manifest["kpi_scorecard"] = _kpi_signals(ctx)
    out_manifest["cost_evidence"] = _cost_evidence_summary(ctx)
    package = _foundry_package_gate(root)
    out_manifest["foundry_package"] = package
    # would_fail_hard_gate stays "any raw must-fix"; the package gate only forces not_ready.
    if package["status"] != "COMPLETE":
        if out_manifest["go_live_recommendation"] != "not_ready":
            out_manifest["foundry_package"]["overrode_recommendation"] = out_manifest["go_live_recommendation"]
            out_manifest["go_live_recommendation"] = "not_ready"
    out_path = root / args.out
    report_path = root / args.report
    try:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(out_manifest, indent=2) + "\n", encoding="utf-8")
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_md = _render_report(out_manifest, posture, pillar_findings_waived, evidence_all, waivers, warnings)
        report_path.write_text(report_md, encoding="utf-8")
        if getattr(ctx, "mcp_sbom", None) is not None:
            (out_path.parent / "mcp-sbom.json").write_text(
                json.dumps(ctx.mcp_sbom, indent=2) + "\n", encoding="utf-8")
        if getattr(ctx, "agent_identity", None) is not None:
            (out_path.parent / "agent-identity.json").write_text(
                json.dumps(ctx.agent_identity, indent=2) + "\n", encoding="utf-8")
    except OSError as e:
        _eprint(f"error: failed to write outputs: {e}")
        return 3

    # 8b. v0.4.0 hooks — when --framing-file is present, attach phase decision
    # to the manifest, emit the phase banner, build apply-plan, and optionally
    # scaffold CI/CD templates. All of this is a no-op when --framing-file is
    # absent, preserving v0.3.0 invocation compatibility.
    if framing is not None:
        rights = _probe_provisioning_rights(sub, rg, skip=args.no_rights_probe)
        decision = _phase_decision(framing, rights)
        _emit_phase_banner(
            framing, rights, decision,
            target_scope=ctx.assessment_target_scope, sink=sys.stderr,
        )
        out_manifest["version"] = VERSION
        out_manifest["rights_probe"] = rights
        out_manifest["phase_decision"] = decision
        try:
            out_path.write_text(json.dumps(out_manifest, indent=2) + "\n", encoding="utf-8")
        except OSError as e:
            _eprint(f"warn: failed to re-write manifest with v0.4.0 fields: {e}")
        if args.apply_plan_out or args.scaffold_cicd:
            recipes = load_recipe_catalog(_recipe_catalog_dir())
            plan = build_apply_plan(
                manifest=out_manifest, recipes=recipes,
                framing=framing, framing_path=args.framing_file,
            )
            plan_path = args.apply_plan_out or str(root / "apply-plan.json")
            Path(plan_path).parent.mkdir(parents=True, exist_ok=True)
            write_apply_plan(plan, plan_path)
            if args.scaffold_cicd:
                repo = args.repo_full_name or _detect_repo_full_name(os.getcwd())
                if not repo:
                    _eprint("--scaffold-cicd: could not detect repo owner/repo; pass --repo-full-name. Skipping scaffold.")
                else:
                    written = _scaffold_cicd(framing, repo, out_root=os.getcwd())
                    for p in written:
                        _eprint(f"wrote {p}")
            else:
                _hint_pipeline_scaffold_if_needed(plan, scaffold_cicd_flag=False)

    # 9. Summary
    if not args.quiet:
        rec_label = {"ready": "🟢 READY",
                     "ready_with_waivers": "🟡 READY WITH WAIVERS",
                     "ready_with_residual_risk": "🟡 READY (residual risk)",
                     "ready_with_unverified_risk": "🟡 READY (unverified risk)",
                     "not_ready": "🔴 NOT READY"}[out_manifest["go_live_recommendation"]]
        cov = out_manifest["verification_coverage"]
        print(
            f"\n{rec_label}  raw={out_manifest['score']['raw_percent']}%  "
            f"with_waivers={out_manifest['score']['with_waivers_percent']}%  "
            f"posture={resolved}  verified={cov['verified']}/{cov['total_scoreable']} ({cov['percent']}%)"
        )
        package = out_manifest.get("foundry_package") or {}
        if package.get("status") == "COMPLETE":
            print("  full Foundry package: COMPLETE")
        else:
            print("  full Foundry package: INCOMPLETE — missing: " + "; ".join(package.get("missing") or ["unknown"]))
        print(f"  -> manifest: {out_path}")
        print(f"  -> report:   {report_path}")
        if warnings:
            print(f"  ({len(warnings)} warning(s) — see appendix)")

    # 10. v0.3.0 NEW: trend CSV append (best-effort, never blocks)
    if args.trend_csv:
        try:
            _append_trend_csv(root / args.trend_csv, out_manifest, resolved)
        except OSError as e:
            _eprint(f"warn: failed to append trend csv: {e}")

    # 11. v0.3.0 NEW: --diff mode prints diff vs prior manifest to stdout
    if args.diff:
        try:
            prior = json.loads(Path(args.diff).read_text(encoding="utf-8"))
            print("\n" + _diff_manifests(prior, out_manifest))
        except (OSError, ValueError) as e:
            _eprint(f"warn: failed to load --diff manifest: {e}")

    # 12. v0.3.0 NEW: --gate-preview returns exit 2 on hard-gate-would-fail
    if args.gate_preview and out_manifest.get("would_fail_hard_gate"):
        _eprint("error: --gate-preview: at least one must-fix would block go-live")
        return 2
    return 0


# ---------------------------------------------------------------------------
# v0.3.0 NEW: industrialization helpers (diff, trend, remediation)
# ---------------------------------------------------------------------------


def _append_trend_csv(path: Path, manifest: dict, posture: str) -> None:
    """Append a single row to a trend CSV. Creates header on first write."""
    path.parent.mkdir(parents=True, exist_ok=True)
    header = ("date,tool_version,posture,raw_percent,with_waivers_percent,"
              "verified,total_scoreable,verification_debt,recommendation\n")
    exists = path.exists()
    cov = manifest.get("verification_coverage") or {}
    debt = (manifest.get("verification_debt") or {}).get("total", 0)
    row = ",".join([
        manifest.get("checked_at", ""),
        manifest.get("tool_version", ""),
        posture,
        str(manifest.get("score", {}).get("raw_percent", "")),
        str(manifest.get("score", {}).get("with_waivers_percent", "")),
        str(cov.get("verified", "")),
        str(cov.get("total_scoreable", "")),
        str(debt),
        manifest.get("go_live_recommendation", ""),
    ]) + "\n"
    mode = "a" if exists else "w"
    with path.open(mode, encoding="utf-8") as f:
        if not exists:
            f.write(header)
        f.write(row)


def _diff_manifests(prior: dict, current: dict) -> str:
    """Render a short, human-readable diff between two production-readiness manifests."""
    lines: list[str] = []
    lines.append("# production-readiness diff")
    lines.append("")
    lines.append(f"prior   : {prior.get('checked_at')} v{prior.get('tool_version')} "
                 f"score raw={prior.get('score', {}).get('raw_percent')}%")
    lines.append(f"current : {current.get('checked_at')} v{current.get('tool_version')} "
                 f"score raw={current.get('score', {}).get('raw_percent')}%")
    delta = (current.get("score", {}).get("raw_percent", 0) -
             prior.get("score", {}).get("raw_percent", 0))
    arrow = "▲" if delta > 0 else ("▼" if delta < 0 else "—")
    lines.append(f"delta   : {arrow} {delta:+d}%")
    lines.append("")
    prior_idx = {(p.get("pillar"), f.get("id")): f
                 for p in prior.get("pillars", []) for f in p.get("findings", [])}
    curr_idx = {(p.get("pillar"), f.get("id")): f
                for p in current.get("pillars", []) for f in p.get("findings", [])}
    all_keys = sorted(set(prior_idx) | set(curr_idx))
    flipped: list[str] = []
    new_must: list[str] = []
    new_pass: list[str] = []
    gone: list[str] = []
    for k in all_keys:
        p = prior_idx.get(k)
        c = curr_idx.get(k)
        if p is None and c is not None:
            if c.get("status") == "must-fix":
                new_must.append(f"+ {k[0]}/{k[1]} → must-fix")
            elif c.get("status") == "pass":
                new_pass.append(f"+ {k[0]}/{k[1]} → pass")
        elif c is None and p is not None:
            gone.append(f"- {k[0]}/{k[1]} (was {p.get('status')})")
        elif p and c and p.get("status") != c.get("status"):
            flipped.append(f"  {k[0]}/{k[1]} : {p.get('status')} → {c.get('status')}")
    if new_must:
        lines.append("## new must-fix")
        lines.extend(new_must)
        lines.append("")
    if flipped:
        lines.append("## status changes")
        lines.extend(flipped)
        lines.append("")
    if new_pass:
        lines.append("## new pass")
        lines.extend(new_pass)
        lines.append("")
    if gone:
        lines.append("## removed")
        lines.extend(gone)
    if not (new_must or flipped or new_pass or gone):
        lines.append("(no per-finding changes)")
    return "\n".join(lines)


def _emit_remediation(root: Path, finding_id: str) -> int:
    """Print remediation recipe for a finding ID. Returns 0 on hit, 2 on miss.

    Resolution order:
      1. Legacy `references/remediation-recipes.yaml` — authoritative for the
         IDs it defines (they ship ready-to-run `bash:` blocks).
      2. Per-file catalog `references/remediation-recipes/{FID}.md` — the
         maintained recipe set (70+ IDs) used by the apply-plan machinery.
    Both locations are probed root-first, then relative to this script.
    """
    fid = finding_id.strip().upper()

    def _resolve(*rel: str) -> Path:
        p = root.joinpath("skills", "threadlight-production-ready", *rel)
        if p.exists():
            return p
        return Path(__file__).resolve().parent.parent.joinpath(*rel)

    # 1) legacy yaml
    recipe_file = _resolve("references", "remediation-recipes.yaml")
    if recipe_file.exists():
        body = recipe_file.read_text(encoding="utf-8")
        # Very small YAML-ish parser: split blocks by `^- id:` markers.
        blocks = re.split(r"\n(?=- id:\s*)", "\n" + body)
        for block in blocks:
            m = re.search(r"- id:\s*([A-Z0-9\-]+)", block)
            if m and m.group(1).upper() == fid:
                print(f"# remediation recipe — {fid}")
                print(block.strip())
                print()
                return 0

    # 2) per-file catalog fallback — references/remediation-recipes/{FID}.md
    recipe_md = _resolve("references", "remediation-recipes", f"{fid}.md")
    if recipe_md.exists() and not recipe_md.name.startswith("_"):
        print(f"# remediation recipe — {fid}")
        print(recipe_md.read_text(encoding="utf-8").strip())
        print()
        return 0

    _eprint(f"error: no remediation recipe found for `{fid}`")
    _eprint("       looked in references/remediation-recipes.yaml and "
            "references/remediation-recipes/{FID}.md")
    return 2


if __name__ == "__main__":
    sys.exit(main())
