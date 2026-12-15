#!/usr/bin/env python3
"""threadlight-auto orchestrator — decides which stages to skip / run / re-run.

This is NOT the worker. It's the state machine that the `threadlight-auto` SKILL
instructs the agent to run BEFORE each stage to figure out what to do next.

The orchestrator:
  1. Reads `.threadlight/auto-state.json` (if present)
  2. Checks each stage's artifact-freshness conditions
  3. Returns a JSON decision tree:
       - which stages will skip + why
       - which stages will run
       - any HARD STOPs that block forward progress
  4. With `--dry-run`, ONLY reports the decision tree (no side effects)
  5. With `--commit`, also writes the next-action JSON to
     `.threadlight/auto-next.json` for the agent to consume
  6. With `--run`, runs the executable preflight (`preflight.py`) while nothing
     is deployed, then hands the first runnable stage to the agent through
     `.threadlight/auto-next.json` and prints one STATUS line; the agent runs
     that skill and calls `--run` again until done

Usage (from a workspace root):
  python3 .github/skills/threadlight-auto/references/orchestrator.py [--dry-run]
  python3 .github/skills/threadlight-auto/references/orchestrator.py --state-file <path>
  python3 .github/skills/threadlight-auto/references/orchestrator.py --run [--region R]

Exit codes:
  0 — decision tree printed; agent should proceed (with --run: done)
  1 — HARD STOP detected; agent must abort (with --run: blocked, fix printed)
  3 — with --run only: waiting on the agent to run the handed-off stage

Reference: skills/threadlight-auto/SKILL.md § Stage-to-skill mapping +
§ Smart-recovery table.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

# -----------------------------------------------------------------------------
# Stage definitions — lockstep with SKILL.md § Resumption table
# -----------------------------------------------------------------------------

STAGES = ["preflight", "design", "deploy", "safe_check", "cost_projection", "invoke", "agentops", "evals", "redteam", "govern"]
GOVERNANCE_STAGES = ["preflight", "design", "govern", "governed_actions_gate", "deploy",
                     "governance_probe", "safe_check", "cost_projection", "invoke", "agentops", "evals", "redteam"]

DEFAULT_STATE_PATH = ".threadlight/auto-state.json"
DEFAULT_NEXT_PATH = ".threadlight/auto-next.json"
PREFLIGHT_MARKER = ".threadlight/preflight-passed.json"

FRESHNESS_SECONDS = 24 * 60 * 60
POSTDEPLOY_MANIFEST = "tests/postdeploy-manifest.json"
RFC3339_UTC_OR_OFFSET = re.compile(
    r"^\d{4}-\d{2}-\d{2}[Tt](?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d+)?(?:[Zz]|[+-](?:[01]\d|2[0-3]):[0-5]\d)$"
)
_CAPABILITY_STATUSES = frozenset({"pass", "must-fix", "should-fix", "not-verified", "not-applicable"})
_REDTEAM_FINDING_IDS = frozenset({"SAFE-101", "SAFE-102", "SAFE-103", "SAFE-104", "SAFE-105", "SAFE-106"})

LEG_CONTRACTS = {
    "evals": {
        "manifest": "specs/evals-manifest.json",
        "skill": "threadlight-evals",
        "schema": "threadlight-evals-manifest/v1",
        "known_verdicts": frozenset({"comprehensive", "partial", "offline-only", "none"}),
        "required_capabilities": frozenset({
            "eval_scenarios_present",
            "eval_datasets_present",
            "dataset_shape_ok",
            "thresholds_declared",
            "schedule_present",
            "run_history_present",
            "online_eval_wired",
            "latest_eval_run_fresh",
            "alert_wired",
            "latest_pass_rate_ok",
            "ab_comparison_present",
        }),
        # Gate policy (EVAL-106..109) that evals_check.py always emits; validated
        # when present, mirroring production-ready's evidence gate.
        "optional_capabilities": frozenset({
            "rubric_trajectory_mapped",
            "gate_split_ok",
            "gate_evaluator_suitable",
            "gate_runs_recorded",
        }),
        "require_check_id": True,
    },
    "redteam": {
        "manifest": "specs/redteam-manifest.json",
        "skill": "threadlight-redteam",
        "schema": "threadlight-redteam-manifest/v1",
        "known_verdicts": frozenset({"hardened", "partial", "vulnerable"}),
        "required_capabilities": frozenset({
            "scan_present",
            "scan_fresh",
            "jailbreak_asr_ok",
            "prompt_injection_asr_ok",
            "exfiltration_asr_ok",
            "harmful_content_asr_ok",
            "coverage_ok",
        }),
        "allow_finding_id": True,
        "forbid_extra_fields": True,
    },
    "govern": {
        "manifest": "specs/governance-manifest.json",
        "skill": "threadlight-govern",
        "schema": "threadlight-governance-manifest/v1",
    },
}

# -----------------------------------------------------------------------------
# Manual handoffs — the four executable live legs (Task 7)
# -----------------------------------------------------------------------------
#
# These legs are NEVER dispatched by the stage runner and are NEVER added to
# STAGES. They are visible, manual/advisory recommendations only: the agent (or
# operator) invokes the named skill in chat, which writes a shared-envelope
# manifest under specs/. `decide()` surfaces each one's status so the Canvas /
# CLI can show "ready to run" vs "complete/partial/aborted" without ever taking
# a live, cost-bearing action automatically. Ordered connect -> ground ->
# loadtest -> upgrade.
MANUAL_HANDOFFS = {
    "threadlight-connect": "specs/connect-manifest.json",
    "threadlight-ground": "specs/ground-manifest.json",
    "threadlight-loadtest": "specs/load-manifest.json",
    "threadlight-upgrade": "specs/upgrade-manifest.json",
}

_ENVELOPE_STATUSES = frozenset({"complete", "partial", "aborted"})
_ENVELOPE_REQUIRED_KEYS = frozenset(
    {"schema", "tool_version", "generated_at", "freshness", "status", "findings"}
)

# Reuse the canonical shared-envelope validator when this orchestrator is run
# from the threadlight-skills repo; fall back to a self-contained shape check so
# a copy dropped into a pilot workspace (without skills/_shared/) still works.
try:  # pragma: no cover - import wiring
    _REPO_ROOT = Path(__file__).resolve().parents[3]
    if str(_REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(_REPO_ROOT))
    from skills._shared.manifest import validate_envelope as _validate_envelope  # noqa: E402
except Exception:  # pragma: no cover - standalone fallback
    _validate_envelope = None

try:  # pragma: no cover - import wiring
    _EVIDENCE_GATE_DIR = _REPO_ROOT / "skills" / "threadlight-production-ready" / "scripts"
    if str(_EVIDENCE_GATE_DIR) not in sys.path:
        sys.path.insert(0, str(_EVIDENCE_GATE_DIR))
    from evidence_gate import (  # noqa: E402
        EvidenceGateError as _EvidenceGateError,
        _validate_evals_manifest as _validate_evals_manifest_contract,
        _validate_redteam_manifest as _validate_redteam_manifest_contract,
    )
except Exception:  # pragma: no cover - standalone fallback
    _EvidenceGateError = ValueError
    _validate_evals_manifest_contract = None
    _validate_redteam_manifest_contract = None

_ASSURANCE_MANIFEST_VALIDATORS = {
    "evals": _validate_evals_manifest_contract,
    "redteam": _validate_redteam_manifest_contract,
}


def _is_valid_envelope(data: Any) -> bool:
    """True when *data* is a valid shared-envelope manifest.

    Prefers the canonical validator; otherwise checks the required keys and a
    recognized status. An unrecognized / malformed manifest is NOT valid, so it
    can never be surfaced as `complete`.
    """
    if not isinstance(data, dict):
        return False
    if _validate_envelope is not None:
        try:
            _validate_envelope(data)
            return True
        except Exception:
            return False
    if not _ENVELOPE_REQUIRED_KEYS.issubset(data):
        return False
    return data.get("status") in _ENVELOPE_STATUSES


def _manifest_handoff_status(workspace: Path, manifest_rel: str) -> str:
    """Classify a manual-handoff leg strictly from its manifest envelope:

      ready    -> manifest absent (skill not run yet)
      complete -> a valid, `complete` envelope
      partial  -> a valid `partial` envelope, OR any invalid/unrecognized
                  manifest (never surfaced as complete)
      aborted  -> a valid `aborted` envelope
    """
    path = workspace / manifest_rel
    if not path.exists():
        return "ready"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return "partial"
    if not _is_valid_envelope(data):
        return "partial"
    status = data.get("status")
    if status == "complete":
        return "complete"
    if status == "aborted":
        return "aborted"
    return "partial"


def _manual_handoffs(workspace: Path) -> list[dict[str, Any]]:
    """Ordered manual-handoff recommendations with per-leg status. Advisory and
    visible only — never dispatched, never a live action."""
    return [
        {
            "skill": skill,
            "manifest": manifest_rel,
            "status": _manifest_handoff_status(workspace, manifest_rel),
            "next_intent": (
                f"Ask chat to run the {skill} skill manually; it writes "
                f"{manifest_rel}. Advisory only — no live or cost-bearing action "
                f"is dispatched automatically."
            ),
        }
        for skill, manifest_rel in MANUAL_HANDOFFS.items()
    ]


@dataclass
class StageDecision:
    name: str
    decision: str  # "run" / "skip" / "hard_stop"
    reason: str
    artifacts_seen: list[str] = field(default_factory=list)
    artifacts_missing: list[str] = field(default_factory=list)
    hard_stop_signature: str | None = None


# -----------------------------------------------------------------------------
# Governed-actions lifecycle — recommendation only (Task 14)
# -----------------------------------------------------------------------------
#
# `threadlight-governed-actions` owns the consequential-action assessment and
# every high-impact change that follows from it (enforcement scaffolding,
# policy application, production rollout). None of that is auto's to take.
#
# So this module does exactly two things and nothing else:
#
#   1. It RECOMMENDS the three explicit lifecycle steps, verbatim, when the
#      workspace shows a consequential action or already carries an assessment.
#   2. It SUMMARISES an already committed manifest — a read of committed JSON,
#      never an execution or import of the producer, its probes, or its
#      scaffold — and recommends a re-run when that manifest cannot be trusted.
#
# The skill is deliberately absent from `STAGES`, `STAGE_PROBES`,
# `LEG_CONTRACTS`, and `MANUAL_HANDOFFS`: it is never dispatched, never
# scheduled, and never cascaded into. Ownership stays manual and explicit.

GOVERNED_ACTIONS_MANIFEST = "tests/governed-actions-manifest.json"

# Exact, approved wording. Auto never authors any other governed-actions
# instruction — no enforcement, no policy application, no rollout.
GOVERNED_ACTIONS_HANDOFF = {
    "execution": "manual-explicit",
    "design": (
        "run threadlight-governed-actions --phase design "
        "after threadlight-design"
    ),
    "pre_deploy": (
        "run threadlight-governed-actions --phase pre-deploy before deploy"
    ),
    "post_deploy": (
        "run threadlight-governed-actions --phase post-deploy "
        "against staging only"
    ),
    "manifest": GOVERNED_ACTIONS_MANIFEST,
}

_GOVERNED_ACTIONS_SCHEMA = "threadlight-governed-actions-manifest/v1"
_GOVERNED_ACTIONS_PHASE_KEYS = {
    "design": "design",
    "pre-deploy": "pre_deploy",
    "post-deploy": "post_deploy",
}
_GOVERNED_ACTIONS_VERDICTS = frozenset({"governed", "partial", "ungoverned"})
_GOVERNED_ACTIONS_SUMMARY_BUCKETS = (
    ("pass", "pass"),
    ("must_fix", "must-fix"),
    ("should_fix", "should-fix"),
    ("not_verified", "not-verified"),
    ("not_applicable", "not-applicable"),
)
_GOVERNED_ACTIONS_COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
_ZERO_GOVERNED_ACTIONS_COUNTS = {key: 0 for key, _status in _GOVERNED_ACTIONS_SUMMARY_BUCKETS}

# The signals auto can read for itself, without an assessor: a declared
# consequence class in a root action registry, or an explicit SPEC-side
# declaration. Auto never infers a consequence from a name or a verb — an
# undeclared workspace simply produces no recommendation.
_CONSEQUENTIAL_REGISTRY_FILENAMES = (
    "agent.yaml",
    "agent.yml",
    "tool-registry.json",
    "tool_registry.json",
)
_CONSEQUENCE_DECLARATION_RE = re.compile(
    r"[\"']?consequence[\"']?\s*[:=]\s*[\"']?([A-Za-z0-9_.-]+)", re.IGNORECASE
)
_READ_ONLY_CONSEQUENCES = frozenset({"read", "read-only", "readonly", "none", "null"})


def detect_consequential_actions(workspace: Path) -> bool:
    """True when the workspace *declares* a non-read consequential action.

    Two explicit declarations are honoured, in this order:

      * `specs/manifest.json` with `"consequential_actions": true`;
      * a root action registry (`agent.yaml|yml`, `tool-registry.json`,
        `tool_registry.json`) declaring any `consequence` other than a
        read-only class.

    Never infers, never guesses, never raises.
    """
    spec_manifest = _parse_json_object(workspace / "specs" / "manifest.json")
    if spec_manifest is not None and spec_manifest.get("consequential_actions") is True:
        return True
    for filename in _CONSEQUENTIAL_REGISTRY_FILENAMES:
        candidate = workspace / filename
        if not candidate.is_file():
            continue
        try:
            text = candidate.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for value in _CONSEQUENCE_DECLARATION_RE.findall(text):
            if value.strip().casefold() not in _READ_ONLY_CONSEQUENCES:
                return True
    return False


def _governed_actions_rerun_recommendation(phase: str | None) -> list[str]:
    """Approved lifecycle wording to re-run, given a trustworthy *phase*.

    An unreadable or untrustworthy phase gets the whole ordered lifecycle
    rather than a guess at which single step to repeat.
    """
    key = _GOVERNED_ACTIONS_PHASE_KEYS.get(phase or "")
    if key is None:
        return [
            GOVERNED_ACTIONS_HANDOFF["design"],
            GOVERNED_ACTIONS_HANDOFF["pre_deploy"],
            GOVERNED_ACTIONS_HANDOFF["post_deploy"],
        ]
    return [GOVERNED_ACTIONS_HANDOFF[key]]


def _parse_rfc3339(value: Any) -> datetime | None:
    """`_parse_iso` for untrusted input: a non-string is simply unusable."""
    return _parse_iso(value) if isinstance(value, str) else None


def _governed_actions_untrusted(reason: str, phase: str | None = None) -> dict[str, Any]:
    return {
        "manifest": GOVERNED_ACTIONS_MANIFEST,
        "status": "rerun-recommended",
        "trusted": False,
        "reason": reason,
        "phase": phase,
        "verdict": None,
        "counts": dict(_ZERO_GOVERNED_ACTIONS_COUNTS),
        "recommendation": _governed_actions_rerun_recommendation(phase),
    }


def summarize_governed_actions_manifest(
    path: Path,
    source_commit: str,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Summarise a committed governed-actions manifest, or recommend a re-run.

    Reads `path` as JSON and checks only what auto can check on its own:
    schema version, lifecycle phase, a clean source bound to *source_commit*,
    freshness against *now*, and summary counts that agree with the findings
    they claim to summarise. Nothing here executes or imports
    `threadlight-governed-actions`, its probes, or its scaffold — the manifest
    is untrusted input and a failed check only ever produces a recommendation
    to re-run the skill manually.

    Returns a dict; never raises.
    """
    moment = (now or datetime.now(timezone.utc))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    moment = moment.astimezone(timezone.utc)

    manifest = _parse_json_object(path)
    if manifest is None:
        return _governed_actions_untrusted(
            "the manifest is absent, unreadable, or not a JSON object"
        )
    if manifest.get("schema") != _GOVERNED_ACTIONS_SCHEMA:
        return _governed_actions_untrusted(
            f"the manifest schema is not {_GOVERNED_ACTIONS_SCHEMA}"
        )
    if manifest.get("evidence_contract") != "governance-ledger/v2":
        return _governed_actions_untrusted("unsupported governance evidence contract")
    evidence = manifest.get("evidence")
    conformance = manifest.get("conformance")
    if not isinstance(evidence, list) or not isinstance(conformance, dict):
        return _governed_actions_untrusted("missing governance evidence")
    probes = conformance.get("application_probes")
    if not isinstance(probes, list):
        return _governed_actions_untrusted("missing governance probes")
    by_id = {}
    for entry in evidence:
        if (not isinstance(entry, dict) or not isinstance(entry.get("evidence_id"), str)
                or not isinstance(entry.get("kind"), str)):
            return _governed_actions_untrusted("malformed governance evidence")
        if entry["evidence_id"] in by_id:
            return _governed_actions_untrusted("duplicate governance evidence")
        by_id[entry["evidence_id"]] = entry
    required_kinds = {
        "approval-anti-replay": {"approval-ledger-records", "approval-binding-digest"},
        "output-mediation": {"output-ledger-records"},
        "payload-free-audit": {"audit-ledger-records", "probe-audit-record"},
    }
    try:
        from skills._shared.native_local_evidence import validated_controls
        native_controls = validated_controls(
            manifest.get("native_local"), probes, evidence, source=manifest.get("source"),
            phase=manifest.get("phase"), captured_at=manifest.get("captured_at"),
            policy_hashes=manifest.get("policy_hashes"), assessor=manifest.get("assessor"),
            root=path.parent.parent)
    except (ValueError, TypeError, KeyError, OSError, RecursionError):
        return _governed_actions_untrusted("native local evidence is malformed, incomplete, or mismatched")
    for probe in probes:
        if not isinstance(probe, dict) or not isinstance(probe.get("probe_id"), str):
            return _governed_actions_untrusted("malformed governance probe")
        if (probe.get("status") not in ("pass", "must-fix", "should-fix", "not-verified", "not-applicable")
                or "action_id" not in probe
                or not isinstance(probe["action_id"], (str, type(None)))):
            return _governed_actions_untrusted("malformed governance probe status or identity")
        kinds = required_kinds.get(probe["probe_id"])
        if (not kinds or probe.get("status") != "pass"
                or (probe["action_id"], probe["probe_id"]) in native_controls):
            continue
        refs = probe.get("evidence_refs")
        if not isinstance(refs, list) or any(not isinstance(ref, str) for ref in refs):
            return _governed_actions_untrusted("malformed governance probe references")
        cited = [by_id[ref] for ref in refs if ref in by_id]
        if not kinds <= {entry.get("kind") for entry in cited}:
            return _governed_actions_untrusted("passing probe lacks persisted ledger evidence")
        for entry in cited:
            if entry.get("kind") in kinds and entry["kind"].endswith("-ledger-records"):
                digest = entry.get("sha256")
                if (
                    not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
                    or entry["evidence_id"] != f"{entry['kind']}-{digest[7:]}"
                    or not isinstance(entry.get("source"), str)
                    or not entry["source"].endswith("#assessment-isolated")
                    or entry.get("live_verified") is not False
                ):
                    return _governed_actions_untrusted("invalid persisted ledger evidence")

    phase = manifest.get("phase")
    if not isinstance(phase, str) or phase not in _GOVERNED_ACTIONS_PHASE_KEYS:
        return _governed_actions_untrusted("the manifest declares an unknown phase")

    source = manifest.get("source")
    if not isinstance(source, dict):
        return _governed_actions_untrusted("the manifest declares no source", phase)
    commit = source.get("commit")
    if not isinstance(commit, str) or not _GOVERNED_ACTIONS_COMMIT_RE.match(commit):
        return _governed_actions_untrusted(
            "the manifest source commit is not a resolved commit sha", phase
        )
    if source.get("dirty") is not False:
        return _governed_actions_untrusted(
            "the assessment was captured from a dirty working tree", phase
        )
    if not isinstance(source_commit, str) or commit != source_commit:
        return _governed_actions_untrusted(
            "the manifest was captured from a different commit than the one checked out",
            phase,
        )

    captured_at = _parse_rfc3339(manifest.get("captured_at"))
    if captured_at is None:
        return _governed_actions_untrusted(
            "captured_at is not an RFC3339 timestamp with a timezone", phase
        )
    freshness = manifest.get("freshness")
    if not isinstance(freshness, dict):
        return _governed_actions_untrusted("the manifest declares no freshness", phase)
    if freshness.get("status") != "fresh":
        return _governed_actions_untrusted(
            "the assessment did not report itself fresh when it was captured", phase
        )
    expires_at = _parse_rfc3339(freshness.get("expires_at"))
    if expires_at is None:
        return _governed_actions_untrusted(
            "freshness.expires_at is not an RFC3339 timestamp with a timezone", phase
        )
    if moment < captured_at:
        return _governed_actions_untrusted("captured_at is in the future", phase)
    if moment > expires_at:
        return _governed_actions_untrusted("the assessment has expired", phase)

    findings = manifest.get("findings")
    if not isinstance(findings, list):
        return _governed_actions_untrusted("findings is not an array", phase)
    observed: dict[str, list[str]] = {status: [] for _key, status in _GOVERNED_ACTIONS_SUMMARY_BUCKETS}
    for finding in findings:
        if not isinstance(finding, dict):
            return _governed_actions_untrusted("a finding is not an object", phase)
        finding_id = finding.get("finding_id")
        status = finding.get("status")
        if (
            not isinstance(finding_id, str)
            or not isinstance(status, str)
            or status not in observed
        ):
            return _governed_actions_untrusted(
                "a finding carries an unknown id or status", phase
            )
        observed[status].append(finding_id)

    precedence = ("must-fix", "not-verified", "should-fix", "pass", "not-applicable")
    for probe_id, finding_id in (
        ("approval-anti-replay", "APR-001"), ("output-mediation", "OUT-001"),
        ("payload-free-audit", "AUD-001"),
    ):
        family = [p for p in probes if p["probe_id"] == probe_id]
        statuses = [f["status"] for f in findings if f["finding_id"] == finding_id]
        if not family and not any(status != "pass" for status in statuses):
            return _governed_actions_untrusted("governance control evidence is missing", phase)
        if any(p["status"] != "pass" for p in family) and (
            not statuses or min(precedence.index(status) for status in statuses)
            > min(precedence.index(p["status"]) for p in family)
        ):
            return _governed_actions_untrusted("governance probe outcome is missing from findings", phase)
        if probe_id == "approval-anti-replay":
            digest = lambda value: "sha256:" + hashlib.sha256(value.encode()).hexdigest()
            for action_id in {p["action_id"] for p in family}:
                if (action_id, probe_id) in native_controls:
                    continue
                sequence = [p for p in family if p["action_id"] == action_id]
                if not all(p["status"] == "pass" for p in sequence):
                    continue
                sequence_observations = [p.get("observed_sha256") for p in sequence]
                ledger_ids = {
                    ref for p in sequence for ref in p["evidence_refs"]
                    if ref in by_id and by_id[ref]["kind"] == "approval-ledger-records"
                }
                rejections = {digest("replay_rejected"), digest("binding_mismatch_rejected"),
                              digest("reused_nonce_rejected")}
                if (
                    len(sequence) != 14 or len(ledger_ids) != 14
                    or sequence_observations.count(digest("approval_accepted")) != 2
                    or sequence_observations.count(digest("expired_rejected")) != 1
                    or sum(isinstance(value, str) and value in rejections
                           for value in sequence_observations) != 11
                ):
                    return _governed_actions_untrusted("approval sequence evidence is incomplete", phase)

    summary = manifest.get("summary")
    expected_summary_keys = {"verdict"} | {key for key, _status in _GOVERNED_ACTIONS_SUMMARY_BUCKETS}
    if not isinstance(summary, dict) or set(summary) != expected_summary_keys:
        return _governed_actions_untrusted(
            "summary does not match the summary contract", phase
        )
    verdict = summary["verdict"]
    if not isinstance(verdict, str) or verdict not in _GOVERNED_ACTIONS_VERDICTS:
        return _governed_actions_untrusted("summary.verdict is not a known verdict", phase)
    counts: dict[str, int] = {}
    for key, status in _GOVERNED_ACTIONS_SUMMARY_BUCKETS:
        bucket = summary[key]
        if not isinstance(bucket, list) or any(not isinstance(v, str) for v in bucket):
            return _governed_actions_untrusted(
                f"summary.{key} is not an array of finding ids", phase
            )
        # Multiset comparison: duplicate ids are legal, so a dropped one is a
        # real disagreement rather than noise.
        if sorted(bucket) != sorted(observed[status]):
            return _governed_actions_untrusted(
                f"summary.{key} disagrees with the findings it summarises", phase
            )
        counts[key] = len(bucket)

    return {
        "manifest": GOVERNED_ACTIONS_MANIFEST,
        "status": "summarized",
        "trusted": True,
        "reason": "schema-valid, commit-bound, and still fresh",
        "phase": phase,
        "verdict": verdict,
        "counts": counts,
        "recommendation": [],
    }


def _git_head_commit(workspace: Path) -> str:
    """Resolved HEAD of *workspace*, or "" when it cannot be read."""
    try:
        result = subprocess.run(
            ["git", "-C", str(workspace), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except Exception:  # noqa: BLE001 - a missing/unusable git is just "unknown"
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def _governed_actions_projection(workspace: Path) -> tuple[dict[str, str] | None, dict[str, Any] | None]:
    """`(handoff, manifest_summary)` for the workspace.

    The handoff appears only when the workspace declares a consequential
    action or already carries an assessment — an unrelated pilot is never
    nagged. Both halves are advisory: nothing is dispatched, scheduled, or
    applied here.
    """
    manifest_path = workspace / GOVERNED_ACTIONS_MANIFEST
    manifest_present = manifest_path.is_file()
    if not manifest_present and not detect_consequential_actions(workspace):
        return None, None
    summary = (
        summarize_governed_actions_manifest(manifest_path, _git_head_commit(workspace))
        if manifest_present
        else None
    )
    return dict(GOVERNED_ACTIONS_HANDOFF), summary


# -----------------------------------------------------------------------------
# Freshness probes — one per stage
# -----------------------------------------------------------------------------


def _file_age_seconds(p: Path) -> float | None:
    if not p.exists():
        return None
    return (datetime.now(timezone.utc) - datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc)).total_seconds()


def _sha256(p: Path) -> str | None:
    if not p.exists():
        return None
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _check_preflight(workspace: Path, _: dict[str, Any]) -> StageDecision:
    marker = workspace / PREFLIGHT_MARKER
    age = _file_age_seconds(marker)
    if age is None:
        return StageDecision(
            "preflight",
            "run",
            "No preflight marker; bootstrap must run.",
            artifacts_missing=[str(PREFLIGHT_MARKER)],
        )
    if age > FRESHNESS_SECONDS:
        return StageDecision(
            "preflight",
            "run",
            f"Preflight marker is {int(age/3600)} h old (> 24 h); re-running.",
            artifacts_seen=[str(PREFLIGHT_MARKER)],
        )

    try:
        marker_data = json.loads(marker.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        return StageDecision(
            "preflight",
            "run",
            f"Preflight marker is unreadable ({exc}); re-running.",
            artifacts_seen=[str(PREFLIGHT_MARKER)],
        )
    if not isinstance(marker_data, dict):
        return StageDecision(
            "preflight",
            "run",
            "Preflight marker is not a JSON object; re-running.",
            artifacts_seen=[str(PREFLIGHT_MARKER)],
        )

    foundation = workspace / "specs" / "foundation.md"
    current_foundation_hash = _sha256(foundation)
    if "foundation_sha256" not in marker_data:
        return StageDecision(
            "preflight",
            "run",
            "Legacy preflight marker is not bound to Foundation state; re-running.",
            artifacts_seen=[str(PREFLIGHT_MARKER)],
        )
    if marker_data["foundation_sha256"] != current_foundation_hash:
        return StageDecision(
            "preflight",
            "run",
            "Foundation was created, edited, or removed after preflight; re-running runtime-policy validation.",
            artifacts_seen=[str(PREFLIGHT_MARKER)],
        )

    return StageDecision(
        "preflight",
        "skip",
        f"Preflight marker is {int(age/60)} m old (< 24 h) and Foundation hash is unchanged.",
        artifacts_seen=[str(PREFLIGHT_MARKER)],
    )


GOVERNANCE_CONTRACT_REPAIR = "incomplete-governance-contract"


def _spec_contract_gaps(workspace: Path) -> list[str]:
    try:
        from skills._shared.governance_selection import spec_contract_gaps
        return spec_contract_gaps(workspace) or []
    except ImportError:
        return []


def _recommend_only_gaps(workspace: Path) -> list[str]:
    try:
        from skills._shared.action_mode import recommend_only_gaps
        return recommend_only_gaps(workspace)
    except ImportError:
        return []
    except ValueError as exc:
        return [f"action-mode: {exc}"]


def _governed_write_gaps(workspace: Path) -> list[str]:
    try:
        from skills._shared.action_mode import governed_write_gaps
        return governed_write_gaps(workspace)
    except ImportError:
        return []
    except ValueError as exc:
        return [f"action-mode: {exc}"]


def _is_contract_repair(decision: "StageDecision") -> bool:
    return (decision.name == "design" and decision.decision == "run"
            and decision.reason.startswith(GOVERNANCE_CONTRACT_REPAIR))


def _check_design(workspace: Path, state: dict[str, Any]) -> StageDecision:
    spec = workspace / "specs" / "SPEC.md"
    if not spec.exists():
        return StageDecision(
            "design", "run", "specs/SPEC.md does not exist.", artifacts_missing=["specs/SPEC.md"]
        )

    text = spec.read_text(encoding="utf-8")
    if "[NEEDS CLARIFICATION:" in text:
        return StageDecision(
            "design",
            "hard_stop",
            "specs/SPEC.md contains unresolved [NEEDS CLARIFICATION:] markers.",
            artifacts_seen=["specs/SPEC.md"],
            hard_stop_signature="NEEDS CLARIFICATION marker in SPEC.md",
        )

    gaps = _spec_contract_gaps(workspace)
    if gaps:
        return StageDecision(
            "design",
            "run",
            f"{GOVERNANCE_CONTRACT_REPAIR}: SPEC §11a is missing {', '.join(gaps)}. Re-run "
            "threadlight-design to emit the complete block, then check it with "
            "`python3 skills/threadlight-design/scripts/validate_governance_contract.py <workspace>`.",
            artifacts_seen=["specs/SPEC.md"],
        )

    action_gaps = _recommend_only_gaps(workspace)
    if action_gaps:
        # A recommend-only pilot (Fast-PoC) runs without threadlight-govern, so a
        # consequential tool there would run unbound: design must remove it.
        return StageDecision(
            "design",
            "run",
            "recommend-only design exposes a consequential tool: " + "; ".join(action_gaps)
            + ". Re-run threadlight-design (move the write to a human step in SPEC § 8, or take the "
            "Production path in Full mode) and check it with "
            "`python3 skills/threadlight-design/scripts/validate_governance_contract.py <workspace>`.",
            artifacts_seen=["specs/SPEC.md", "specs/manifest.json"],
        )

    governed_gaps = _governed_write_gaps(workspace)
    if governed_gaps:
        # A governed-write pilot binds exactly one write to the governed tool
        # gateway (threadlight-govern packages it); anything else goes back to design.
        return StageDecision(
            "design",
            "run",
            "governed-write design is not consistent: " + "; ".join(governed_gaps)
            + ". Re-run threadlight-design (one gateway-bound write, every other tool an unbound read, "
            "policy rules, downstream service and governance foundation recorded) and check it with "
            "`python3 skills/threadlight-design/scripts/validate_governance_contract.py <workspace>`.",
            artifacts_seen=["specs/SPEC.md", "specs/manifest.json"],
        )

    current_hash = _sha256(spec)
    last_hash = state.get("design", {}).get("artifact_hash")
    if last_hash and current_hash == last_hash:
        return StageDecision(
            "design",
            "skip",
            "specs/SPEC.md unchanged since last run (hash match).",
            artifacts_seen=["specs/SPEC.md"],
        )
    return StageDecision(
        "design",
        "skip" if last_hash is None else "run",
        (
            "specs/SPEC.md exists; no prior hash recorded — assume manual write, skip."
            if last_hash is None
            else f"specs/SPEC.md hash changed (was {last_hash[:8]}, now {current_hash[:8]}); re-run."
        ),
        artifacts_seen=["specs/SPEC.md"],
    )


def _parse_env_assignment(value: str) -> str:
    candidate = value.strip()
    if candidate.startswith(("'", '"')):
        quoted = re.fullmatch(r"""("(?:\\.|[^"\\])*"|'[^']*')\s*(?:#.*)?""", candidate)
        if quoted is None:
            raise ValueError("invalid-azd-environment")
        return quoted.group(1)[1:-1]
    if candidate.startswith("#"):
        return ""
    return re.split(r"\s+#", candidate, maxsplit=1)[0].strip()


def _deployment_manifest_binding_matches(workspace: Path, manifest_data: dict[str, Any]) -> bool:
    snapshot = manifest_data.get("deployment_manifest")
    current = _parse_json_object(workspace / "specs" / "manifest.json")
    if not isinstance(snapshot, dict) or not isinstance(current, dict):
        return False
    current_snapshot = current.get("deployment_manifest")
    if not isinstance(current_snapshot, dict):
        return False
    return json.dumps(snapshot, sort_keys=True, separators=(",", ":")) == json.dumps(
        current_snapshot, sort_keys=True, separators=(",", ":")
    )


def _check_deploy(workspace: Path, _: dict[str, Any]) -> StageDecision:
    if _deploy_retry_required(workspace):
        return StageDecision("deploy", "run", "Previous deployment did not complete; retry before any live probe.")
    main_bicep = workspace / "infra" / "main.bicep"
    azure_yaml = workspace / "azure.yaml"
    missing = []
    if not main_bicep.exists():
        missing.append("infra/main.bicep")
    if not azure_yaml.exists():
        missing.append("azure.yaml")
    if missing:
        return StageDecision(
            "deploy",
            "run",
            "Deploy artifacts missing; threadlight-deploy must scaffold + run azd up.",
            artifacts_missing=missing,
        )

    azure_dir = workspace / ".azure"
    if azure_dir.exists():
        if azure_dir.is_symlink():
            return StageDecision(
                "deploy",
                "run",
                "infra + azure.yaml exist but .azure is symlinked — deploy evidence is not trusted.",
                artifacts_seen=["infra/main.bicep", "azure.yaml"],
            )
        if not azure_dir.is_dir():
            return StageDecision(
                "deploy",
                "run",
                "infra + azure.yaml exist but no AGENT_FQDN in azd env — `azd up` hasn't completed.",
                artifacts_seen=["infra/main.bicep", "azure.yaml"],
            )
        try:
            env_dirs = [entry for entry in azure_dir.iterdir() if entry.is_dir()]
        except OSError:
            return StageDecision(
                "deploy",
                "run",
                "infra + azure.yaml exist but no AGENT_FQDN in azd env — `azd up` hasn't completed.",
                artifacts_seen=["infra/main.bicep", "azure.yaml"],
            )
        if len(env_dirs) > 1:
            return StageDecision(
                "deploy",
                "run",
                "infra + azure.yaml exist but multiple azd envs are present — current deploy evidence is ambiguous.",
                artifacts_seen=["infra/main.bicep", "azure.yaml", ".azure/<env>/.env"],
            )
        env_files = [env_dirs[0] / ".env"] if len(env_dirs) == 1 else []
        has_fqdn = False
        for env_file in env_files:
            if env_file.parent.is_symlink() or env_file.is_symlink() or not env_file.is_file():
                if not env_file.exists() and not (env_file.parent.is_symlink() or env_file.is_symlink()):
                    continue
                return StageDecision(
                    "deploy",
                    "run",
                    "infra + azure.yaml exist but azd env evidence is symlinked — deploy evidence is not trusted.",
                    artifacts_seen=["infra/main.bicep", "azure.yaml"],
                )
            if not env_file.exists():
                continue
            try:
                text = env_file.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            for line in text.splitlines():
                if line.lstrip().startswith("#"):
                    continue
                match = re.match(r"^\s*AGENT_FQDN\s*=\s*(.*)$", line)
                if match:
                    try:
                        has_fqdn = bool(_parse_env_assignment(match.group(1)).strip())
                    except ValueError:
                        continue
                    if has_fqdn:
                        break
            if has_fqdn:
                break
        if has_fqdn:
            return StageDecision(
                "deploy",
                "skip",
                "infra + azure.yaml exist + azd env has AGENT_FQDN. (azd ai agent show will verify status=active at run-time.)",
                artifacts_seen=["infra/main.bicep", "azure.yaml", ".azure/<env>/.env"],
            )
    return StageDecision(
        "deploy",
        "run",
        "infra + azure.yaml exist but no AGENT_FQDN in azd env — `azd up` hasn't completed.",
        artifacts_seen=["infra/main.bicep", "azure.yaml"],
    )


def _check_safe_check(workspace: Path, _: dict[str, Any]) -> StageDecision:
    safe_doc = workspace / "docs" / "safe-check-post.md"
    manifest = workspace / POSTDEPLOY_MANIFEST
    if not manifest.exists():
        return StageDecision(
            "safe_check",
            "run",
            f"{POSTDEPLOY_MANIFEST} missing; safe-check requires manifest evidence, not docs alone.",
            artifacts_missing=[POSTDEPLOY_MANIFEST],
        )
    manifest_data = _parse_json_object(manifest)
    seen = [POSTDEPLOY_MANIFEST]
    if safe_doc.exists():
        seen.insert(0, "docs/safe-check-post.md")
    if manifest_data is None:
        return StageDecision(
            "safe_check",
            "run",
            f"{POSTDEPLOY_MANIFEST} is unreadable or malformed; safe-check evidence is not trustworthy.",
            artifacts_seen=seen,
        )
    if manifest_data.get("phase") == "pending-deploy":
        # threadlight-deploy generate-only writes this placeholder before any
        # deploy; it records that nothing was verified, so it is not evidence.
        return StageDecision(
            "safe_check",
            "run",
            f"{POSTDEPLOY_MANIFEST} is a generate-only placeholder (phase pending-deploy), "
            "not post-deploy evidence; run threadlight-safe-check after the deploy.",
            artifacts_missing=[POSTDEPLOY_MANIFEST],
        )
    if manifest_data.get("phase") != "post-deploy":
        return StageDecision(
            "safe_check",
            "run",
            f"{POSTDEPLOY_MANIFEST} phase must be post-deploy; re-running threadlight-safe-check.",
            artifacts_seen=seen,
        )
    if manifest_data.get("gaps") != []:
        return StageDecision(
            "safe_check",
            "run",
            f"{POSTDEPLOY_MANIFEST} reports unresolved gaps; re-running threadlight-safe-check.",
            artifacts_seen=seen,
        )
    if not _deployment_manifest_binding_matches(workspace, manifest_data):
        return StageDecision(
            "safe_check",
            "run",
            f"{POSTDEPLOY_MANIFEST} no longer matches specs/manifest.json; re-running threadlight-safe-check.",
            artifacts_seen=seen,
        )
    age = _postdeploy_age_seconds(manifest, manifest_data)
    if age is None or age < 0 or age >= FRESHNESS_SECONDS:
        reason = (
            f"{POSTDEPLOY_MANIFEST} has no fresh checked_at evidence; re-running threadlight-safe-check."
            if age is None
            else f"{POSTDEPLOY_MANIFEST} checked_at is in the future; re-running threadlight-safe-check."
            if age < 0
            else f"{POSTDEPLOY_MANIFEST} is {int(age/3600)} h old (>= 24 h); re-running threadlight-safe-check."
        )
        return StageDecision(
            "safe_check",
            "run",
            reason,
            artifacts_seen=seen,
        )
    return StageDecision(
        "safe_check",
        "skip",
        f"{POSTDEPLOY_MANIFEST} is green and {int(age/60)} m old (< 24 h).",
        artifacts_seen=seen,
    )


def _check_invoke(workspace: Path, _: dict[str, Any]) -> StageDecision:
    invoke_doc = workspace / "docs" / "invoke-results.md"
    age = _file_age_seconds(invoke_doc)
    if age is None:
        return StageDecision(
            "invoke",
            "run",
            "docs/invoke-results.md missing — demo scenarios not yet run.",
            artifacts_missing=["docs/invoke-results.md"],
        )
    if age > FRESHNESS_SECONDS:
        return StageDecision(
            "invoke",
            "run",
            f"docs/invoke-results.md is {int(age/3600)} h old (> 24 h); re-running.",
            artifacts_seen=["docs/invoke-results.md"],
        )
    return StageDecision(
        "invoke",
        "skip",
        f"docs/invoke-results.md is {int(age/60)} m old (< 24 h).",
        artifacts_seen=["docs/invoke-results.md"],
    )


# NOTE: cost_projection phase sits between safe_check and invoke.
# It runs threadlight-consumption-iq to generate docs/cost-projection.md
# and specs/cost-manifest.json. It is advisory — exit codes other than 0
# are handled gracefully (see SKILL.md § cost-projection phase).
# Resumability: skip when SPEC § 12 load_profile{} is complete AND
# cost-manifest.json.generated_at > AZURE_LAST_DEPLOY_AT.

_LOAD_PROFILE_REQUIRED_KEYS = {
    "workload_class",
    "peak_concurrent_sessions",
    "avg_requests_per_session",
    "avg_tokens_per_request",
    "peak_requests_per_second",
    "business_hours_only",
    "cosmos_gb_year_one",
    "storage_gb_year_one",
    "ai_search_documents",
    "monthly_growth_rate",
}


def _load_profile_complete(spec_text: str) -> bool:
    """Return True if SPEC § 12 load_profile{} has all required keys filled in."""
    import re as _re
    m = _re.search(r"load_profile\s*:\s*\n((?:[ \t]+\S[^\n]*\n)*)", spec_text)
    if not m:
        return False
    block = m.group(1)
    found: set[str] = set()
    for line in block.splitlines():
        kv = line.strip()
        if ":" in kv and not kv.startswith("#"):
            key = kv.split(":")[0].strip()
            val = kv.split(":", 1)[1].strip()
            if val and not val.startswith("#") and "TBD" not in val.upper():
                found.add(key)
    return _LOAD_PROFILE_REQUIRED_KEYS.issubset(found)


def _parse_iso(ts: str) -> datetime | None:
    """Parse ISO-8601 UTC timestamp, return None on failure."""
    if not ts or not RFC3339_UTC_OR_OFFSET.fullmatch(ts):
        return None
    try:
        parsed = datetime.fromisoformat(ts.replace("Z", "+00:00").replace("z", "+00:00"))
    except (ValueError, TypeError):
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def _parse_json_object(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _capability_error(
    manifest_rel: str,
    capability_name: str,
    message: str,
) -> str:
    return f"{manifest_rel} capability {capability_name!r} {message}"


def _validate_leg_capabilities(
    manifest_rel: str,
    capabilities: dict[str, Any],
    contract: dict[str, Any],
) -> str | None:
    optional = contract.get("optional_capabilities", frozenset()) & set(capabilities)
    for capability_name in sorted(contract["required_capabilities"] | optional):
        capability = capabilities.get(capability_name)
        if not isinstance(capability, dict):
            return _capability_error(manifest_rel, capability_name, "must be an object")
        if capability.get("status") not in _CAPABILITY_STATUSES:
            return _capability_error(manifest_rel, capability_name, "has invalid status")
        for field in ("evidence", "hint"):
            if field in capability and capability[field] is not None and not isinstance(capability[field], str):
                return _capability_error(manifest_rel, capability_name, f"has invalid {field!r}")
        if contract.get("require_check_id") and not isinstance(capability.get("check_id"), str):
            return _capability_error(manifest_rel, capability_name, "missing or invalid check_id")
        if "finding_id" in capability:
            if not contract.get("allow_finding_id") or capability["finding_id"] not in _REDTEAM_FINDING_IDS:
                return _capability_error(manifest_rel, capability_name, "has invalid finding_id")
        if contract.get("forbid_extra_fields"):
            allowed_fields = {"status", "evidence", "hint"}
            if contract.get("require_check_id"):
                allowed_fields.add("check_id")
            if contract.get("allow_finding_id"):
                allowed_fields.add("finding_id")
            extras = sorted(set(capability) - allowed_fields)
            if extras:
                return _capability_error(manifest_rel, capability_name, f"has unsupported fields {extras}")
    return None


def _postdeploy_age_seconds(path: Path, payload: dict[str, Any]) -> float | None:
    checked_at = _parse_iso(payload.get("checked_at", ""))
    if checked_at is None:
        return None
    return (datetime.now(timezone.utc) - checked_at).total_seconds()


def _check_cost_projection(workspace: Path, state: dict[str, Any]) -> StageDecision:
    cost_manifest = workspace / "specs" / "cost-manifest.json"
    spec_path = workspace / "specs" / "SPEC.md"

    # --- read relevant inputs ---
    spec_text = ""
    if spec_path.exists():
        try:
            spec_text = spec_path.read_text(encoding="utf-8")
        except OSError:
            pass

    manifest_generated_at: datetime | None = None
    if cost_manifest.exists():
        try:
            import json as _json
            data = _json.loads(cost_manifest.read_text(encoding="utf-8"))
            schema_version = data.get("schema_version")
            if isinstance(schema_version, str) and schema_version.startswith("1."):
                manifest_generated_at = _parse_iso(data.get("generated_at", ""))
        except (OSError, ValueError):
            pass

    # --- resumability check ---
    # Skip if: load_profile{} complete AND manifest generated after last deploy
    last_deploy_ts: str = state.get("cost_projection", {}).get("last_deploy_at", "") or ""
    if not last_deploy_ts:
        # Fall back to reading azd env AZURE_LAST_DEPLOY_AT
        azure_dir = workspace / ".azure"
        if azure_dir.exists():
            for envfile in azure_dir.glob("*/.env"):
                for line in (envfile.read_text(encoding="utf-8", errors="ignore")).splitlines():
                    if line.startswith("AZURE_LAST_DEPLOY_AT="):
                        last_deploy_ts = line.split("=", 1)[1].strip().strip('"')
                        break

    last_deploy_dt = _parse_iso(last_deploy_ts)

    if (
        _load_profile_complete(spec_text)
        and manifest_generated_at is not None
        and last_deploy_dt is not None
        and manifest_generated_at > last_deploy_dt
    ):
        passed_at = state.get("cost_projection", {}).get("passed_at", "")
        return StageDecision(
            "cost_projection",
            "skip",
            (
                f"cost-projection: load_profile complete + manifest fresh (generated_at "
                f"{manifest_generated_at.isoformat()} > last_deploy_at {last_deploy_dt.isoformat()})."
                + (f" Previously passed at {passed_at}." if passed_at else "")
            ),
            artifacts_seen=["specs/SPEC.md", "specs/cost-manifest.json"],
        )

    # --- decide whether to run ---
    if not spec_path.exists():
        return StageDecision(
            "cost_projection",
            "run",
            "specs/SPEC.md missing — prerequisite for cost-projection. "
            "Missing prereq treated same as other prereq cases; stage will attempt and degrade.",
            artifacts_missing=["specs/SPEC.md"],
        )

    if not _load_profile_complete(spec_text):
        return StageDecision(
            "cost_projection",
            "run",
            "SPEC § 12 load_profile{} incomplete or absent — threadlight-consumption-iq wizard "
            "will prompt for values (exit 4 sets state cost-projection: needs-wizard; advisory, "
            "does not block chain).",
            artifacts_seen=["specs/SPEC.md"],
            artifacts_missing=["specs/SPEC.md#load_profile"],
        )

    artifacts_seen = ["specs/SPEC.md"]
    artifacts_missing: list[str] = []
    reason = "specs/cost-manifest.json missing or stale — running threadlight-consumption-iq."
    if cost_manifest.exists():
        artifacts_seen.append("specs/cost-manifest.json")
        reason = (
            "specs/cost-manifest.json is stale or lacks a trusted 1.x schema_version/generated_at pair "
            "— running threadlight-consumption-iq."
        )
    else:
        artifacts_missing.append("specs/cost-manifest.json")

    return StageDecision(
        "cost_projection",
        "run",
        reason,
        artifacts_seen=artifacts_seen,
        artifacts_missing=artifacts_missing,
    )


def _check_leg_manifest(workspace: Path, stage: str) -> StageDecision:
    """Generic resumability probe for a Discover/Protect leg.

    The leg is re-run when its manifest is missing, malformed, stale by
    `captured_at`, or outside the known schema/verdict contract. Fresh valid
    non-passing verdicts still skip: threadlight-auto plans which executed legs
    to resume, it does not reinterpret advisory readiness outcomes.
    """
    if stage == "govern":
        return _check_govern(workspace, {})
    contract = LEG_CONTRACTS[stage]
    manifest_rel = contract["manifest"]
    skill = contract["skill"]
    manifest = workspace / manifest_rel
    if not manifest.exists():
        return StageDecision(
            stage,
            "run",
            f"{manifest_rel} missing — {skill} has not produced its leg manifest yet.",
            artifacts_missing=[manifest_rel],
        )
    manifest_data = _parse_json_object(manifest)
    if manifest_data is None:
        return StageDecision(
            stage,
            "run",
            f"{manifest_rel} is unreadable or malformed — re-running {skill}.",
            artifacts_seen=[manifest_rel],
        )
    if manifest_data.get("schema") != contract["schema"]:
        return StageDecision(
            stage,
            "run",
            f"{manifest_rel} schema mismatch (expected {contract['schema']}); re-running {skill}.",
            artifacts_seen=[manifest_rel],
        )
    captured_at = _parse_iso(manifest_data.get("captured_at", ""))
    if captured_at is None:
        return StageDecision(
            stage,
            "run",
            f"{manifest_rel} has no parseable captured_at; re-running {skill}.",
            artifacts_seen=[manifest_rel],
        )
    verdict = manifest_data.get("verdict")
    if verdict not in contract["known_verdicts"]:
        return StageDecision(
            stage,
            "run",
            f"{manifest_rel} verdict is unknown; re-running {skill}.",
            artifacts_seen=[manifest_rel],
        )
    if not isinstance(manifest_data.get("tool_version"), str):
        return StageDecision(
            stage,
            "run",
            f"{manifest_rel} is missing or has invalid tool_version; re-running {skill}.",
            artifacts_seen=[manifest_rel],
        )
    capabilities = manifest_data.get("capabilities")
    if not isinstance(capabilities, dict):
        return StageDecision(
            stage,
            "run",
            f"{manifest_rel} capabilities are missing or invalid; re-running {skill}.",
            artifacts_seen=[manifest_rel],
        )
    validator = _ASSURANCE_MANIFEST_VALIDATORS.get(stage)
    if validator is not None:
        try:
            validator(manifest, manifest_data)
        except _EvidenceGateError as error:
            return StageDecision(
                stage,
                "run",
                f"{manifest_rel} failed assurance contract validation ({error}); re-running {skill}.",
                artifacts_seen=[manifest_rel],
            )
    required_capabilities = contract.get("required_capabilities")
    if required_capabilities is not None:
        capability_names = set(capabilities)
        missing_capabilities = sorted(required_capabilities - capability_names)
        extra_capabilities = sorted(
            capability_names - required_capabilities - contract.get("optional_capabilities", frozenset())
        )
        if missing_capabilities or extra_capabilities:
            mismatch = []
            if missing_capabilities:
                mismatch.append(f"missing capabilities {missing_capabilities}")
            if extra_capabilities:
                mismatch.append(f"unsupported capabilities {extra_capabilities}")
            return StageDecision(
                stage,
                "run",
                f"{manifest_rel} has {' and '.join(mismatch)}; re-running {skill}.",
                artifacts_seen=[manifest_rel],
            )
        capability_error = _validate_leg_capabilities(manifest_rel, capabilities, contract)
        if capability_error is not None:
            return StageDecision(
                stage,
                "run",
                f"{capability_error}; re-running {skill}.",
                artifacts_seen=[manifest_rel],
            )
    age = (datetime.now(timezone.utc) - captured_at).total_seconds()
    if age > FRESHNESS_SECONDS:
        return StageDecision(
            stage,
            "run",
            f"{manifest_rel} captured_at is {int(age/3600)} h old (> 24 h); re-running {skill}.",
            artifacts_seen=[manifest_rel],
        )
    return StageDecision(
        stage,
        "skip",
        f"{manifest_rel} captured_at is {int(max(age, 0)/60)} m old (< 24 h) with verdict={verdict}.",
        artifacts_seen=[manifest_rel],
    )


# Discover leg — offline + online (Foundry Continuous Evaluation) + A/B evals.
# Runs threadlight-evals; emits specs/evals-manifest.json consumed by
# production-ready pillar 6 (EVAL-001..004).
def _check_evals(workspace: Path, _: dict[str, Any]) -> StageDecision:
    return _check_leg_manifest(workspace, "evals")


# Discover leg — AI Red Teaming Agent adversarial scan. Runs threadlight-redteam;
# emits docs/redteam-report.md + specs/redteam-manifest.json mapped to
# production-ready pillar 7 (SAFE-101..106).
def _check_redteam(workspace: Path, _: dict[str, Any]) -> StageDecision:
    return _check_leg_manifest(workspace, "redteam")


# Protect leg — agent-runtime governance (AGT). Runs threadlight-govern; emits
# the binding inventory + specs/governance-manifest.json, not whole-agent proof.
def _check_agentops(workspace: Path, _: dict[str, Any]) -> StageDecision:
    from skills._shared.agentops import (
        AgentOpsValidationError, discover_opted_in_agents, load_manifest,
    )
    artifact = "specs/agentops-manifest.json"
    try:
        if not discover_opted_in_agents(workspace):
            return StageDecision("agentops", "skip", "AgentOps not opted in.")
        value = load_manifest(workspace)
    except (AgentOpsValidationError, OSError):
        return StageDecision(
            "agentops", "run",
            "AgentOps evidence missing, invalid, stale or changed; run read-only threadlight-agentops.",
            artifacts_missing=[artifact],
        )
    return StageDecision(
        "agentops", "skip",
        f"Current AgentOps evidence; verdict={value['verdict']}. Not production certification.",
        artifacts_seen=[artifact],
    )


def _check_govern(workspace: Path, _: dict[str, Any]) -> StageDecision:
    try:
        from skills._shared.governance_readiness import load_contract, read_json, inventory_matches
        from skills._shared.governance_selection import source_digest
        document = load_contract(workspace)
        manifest = read_json(workspace / LEG_CONTRACTS["govern"]["manifest"])
        inventory_matches(manifest, document)
        if "offline_evidence" in manifest:
            for evidence in manifest["offline_evidence"]:
                source = evidence["source"]
                if source in {"specs/governance-contract.json", "specs/SPEC.md", "specs/manifest.json"}:
                    if evidence["sha256"] != source_digest(workspace, source):
                        raise ValueError("inventory-source-changed")
                elif source:
                    from govern_bundle.policy_bundle import verify_bundle
                    verify_bundle(workspace / source, expected_digest=evidence["sha256"])
                else:
                    raise ValueError("inventory-source-missing")
        return StageDecision("govern", "skip", "Current binding inventory; not live enforcement.")
    except (OSError, ValueError, TypeError, KeyError, ImportError):
        return StageDecision("govern", "run",
                             "Binding inventory missing, invalid or changed; legacy capabilities are not evidence.")


# Only outputs consumed by deploy/cost_projection or emitted by Task10's
# compose_infra / agent_environment / agent_image contracts. No prefix exclusions:
# scopes, secrets, network posture and explicit expected-image/policy pins are inputs.
AZD_DEPLOYMENT_OUTPUTS = frozenset({
    "AGENT_FQDN", "AZURE_LAST_DEPLOY_AT", "GOV_CONTROL_PLANE_URL", "GOVERNED_TOOL_GATEWAY_URL",
    "TL_GOV_FOUNDATION", "TL_GOV_AGENT_IMAGE", "TL_GOV_IMAGE_DIGEST",
})


def _gate_source_path(workspace, relative, *, outside="governance-input-outside-workspace"):
    """Canonicalize only after checking every lexical parent, without following links."""
    relative = Path(relative)
    if relative.is_absolute():
        try:
            relative = relative.relative_to(workspace)
        except ValueError:
            raise ValueError(outside) from None
    parts = []
    if workspace.is_symlink():
        raise ValueError("governance-source-symlink")
    for part in relative.parts:
        if part == "..":
            if not parts:
                raise ValueError(outside)
            if not workspace.joinpath(*parts).is_dir():
                raise ValueError("governance-source-parent-missing")
            parts.pop()
        else:
            parts.append(part)
            if workspace.joinpath(*parts).is_symlink():
                raise ValueError("governance-source-symlink")
    return workspace.joinpath(*parts)


def _gate_source_files(workspace, directory, *, prune_caches=True):
    """Traverse contained files, pruning caches only for application source."""
    base = _gate_source_path(workspace, directory)
    for current, children, names in os.walk(base):
        children[:] = sorted(name for name in children
                             if not prune_caches or (
                                 name not in {".git", ".pytest_cache", "__pycache__", "build", "dist"}
                                 and not name.endswith(".egg-info")
                                 and not (Path(current) == workspace and name == ".azure")))
        if any((Path(current) / name).is_symlink() for name in children):
            raise ValueError("governance-source-symlink")
        for name in sorted(names):
            if prune_caches and name == ".git":  # Worktrees use a pointer file rather than a directory.
                continue
            path = Path(current) / name
            if path.is_symlink():
                raise ValueError("governance-source-symlink")
            if path.is_file():
                yield path


def _azd_fingerprint_projection(workspace, *, outputs=False):
    """Separate generated azd observations from canonical, unexpanded input values."""
    from skills._shared.governance_selection import read_json
    base = _gate_source_path(workspace, ".azure")
    environments, configuration = {}, {}
    if base.exists():
        if not base.is_dir():
            raise ValueError("invalid-azd-environment")
        for entry in sorted(base.iterdir()):
            entry = _gate_source_path(workspace, entry)
            if entry.is_dir():
                environments[entry.name] = {}
    for path in _gate_source_files(workspace, ".azure", prune_caches=False):
        relative = path.relative_to(base)
        if len(relative.parts) == 2 and relative.name == ".env":
            values = {}
            for line in path.read_text(encoding="utf-8").splitlines():
                if not line.strip() or line.lstrip().startswith("#"):
                    continue
                match = re.fullmatch(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)", line)
                if match is None or match[1] in values:
                    raise ValueError("invalid-azd-environment")
                values[match[1]] = _parse_env_assignment(match[2])
            selected = {
                key: value for key, value in values.items()
                if (key in AZD_DEPLOYMENT_OUTPUTS) == outputs
            }
            # The selected environment is an input even before its .env exists.
            # Creating an output-only .env does not change that input projection.
            environments[relative.parts[0]] = selected
        elif not outputs:
            configuration[relative.as_posix()] = read_json(path) if path.suffix == ".json" else _sha256(path)
    return {"environments": environments, "configuration": configuration}


def _gate_fingerprint(workspace):
    """Freeze declared inputs and effect-bearing source, not deployment outputs."""
    from skills._shared.governance_selection import load_contract, read_json
    from skills._shared.governance_readiness import MANIFEST, COLLECTION
    from skills._shared.governance import validate_governance_contract
    document = load_contract(workspace, required=False)
    payload = {"contract": validate_governance_contract(document, deployment_target="demo-sandbox")
               if document is not None else None}
    payload["azd_inputs"] = _azd_fingerprint_projection(workspace)
    paths = ["specs/SPEC.md", ".threadlight/governance-package.json", GOVERNED_ACTIONS_MANIFEST,
             "tool-registry.json", "pyproject.toml", "requirements.txt", "Dockerfile",
             ".threadlight/governance-probe.json", ".threadlight/fixture.json"]
    payload.update({path: _sha256(_gate_source_path(workspace, path)) for path in paths})
    parent = _gate_source_path(workspace, "specs/manifest.json")
    if parent.exists():
        value = read_json(parent)
        deployment = value.get("deployment_manifest", {})
        if not isinstance(deployment, dict):
            raise ValueError("invalid-deployment-manifest")
        value["deployment_manifest"] = {k: v for k, v in deployment.items()
                                       if k not in {"agent_fqdn", "runtime_fqdn", "agent_version", "image_digest"}}
        payload["parent"] = value
    # Task10 agent_image writes only image/digest into hosted definitions.
    # The spool directory, tools, scopes, mounts and all other wiring remain inputs.
    import yaml
    directories = {"src", "policies", "infra", "config"}
    definitions = {"azure.yaml", "agent.yaml"}
    for path in _gate_source_files(workspace, "src"):
        if path.match("agent*.yaml"):
            definitions.add(path.relative_to(workspace).as_posix())
    for name in sorted(definitions):
        path = _gate_source_path(workspace, name)
        if path.exists():
            try:
                value = yaml.safe_load(path.read_text())
            except yaml.YAMLError:
                raise ValueError("invalid-host-definition") from None
            if isinstance(value, dict):
                services = value.get("services", {"agent": value})
                if not isinstance(services, dict):
                    raise ValueError("invalid-host-services")
                for service in services.values():
                    if isinstance(service, dict):
                        project = service.get("project")
                        if name == "azure.yaml" and isinstance(project, str):
                            project_path = _gate_source_path(
                                workspace, project, outside="host-project-outside-workspace")
                            directories.add(project_path.relative_to(workspace).as_posix())
                        service.pop("image", None)
                        for field in ("env", "environmentVariables", "environment_variables"):
                            env = service.get(field)
                            if isinstance(env, dict):
                                env.pop("TL_GOV_IMAGE_DIGEST", None)
                            elif isinstance(env, list):
                                if any(not isinstance(e, dict) or not isinstance(e.get("name"), str) for e in env):
                                    raise ValueError("invalid-host-environment")
                                service[field] = [e for e in env if e.get("name") != "TL_GOV_IMAGE_DIGEST"]
                            if service.get(field) in ({}, []):
                                service.pop(field)
            payload[name] = value
    files = set()
    options = workspace / ".threadlight/governance-probe.json"
    if options.exists():
        value = read_json(options)
        for field in ("bundle_path", "signed_envelope_path", "fixture_configuration_file"):
            if field in value:
                path = _gate_source_path(workspace, value[field])
                relative = path.relative_to(workspace).as_posix()
                if path.is_dir():
                    directories.add(relative)
                else:
                    files.add(relative)
    # Exact workspace outputs only: their validators/attempt bindings still apply.
    # In particular, specs/manifest.json is already projected above; hashing its
    # raw bytes again would turn deployment outputs back into gate inputs.
    excluded = definitions | {
        "specs/manifest.json", MANIFEST, COLLECTION,
        GOVERNANCE_GATE_STATE, GOVERNANCE_EXECUTION_STATE,
        DEFAULT_STATE_PATH, DEFAULT_NEXT_PATH, PREFLIGHT_MARKER,
        ".threadlight/governance-deployment.json", "docs/agt-governance-report.md",
    }
    for directory in sorted(directories):
        for path in _gate_source_files(workspace, directory):
            relative = path.relative_to(workspace).as_posix()
            files.add(relative)
    payload["source_files"] = {
        relative: _sha256(workspace / relative) for relative in sorted(files)
        if relative not in excluded and not Path(relative).is_relative_to(".azure")
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def _deployment_fingerprint(workspace):
    payload = {"inputs": _gate_fingerprint(workspace),
               "azd_outputs": _azd_fingerprint_projection(workspace, outputs=True)}
    for name in ("specs/manifest.json", ".threadlight/governance-deployment.json", "azure.yaml", "agent.yaml"):
        payload[name] = _sha256(workspace / name)
    for path in _gate_source_files(workspace, "src"):
        if path.match("agent*.yaml"):
            payload[path.relative_to(workspace).as_posix()] = _sha256(path)
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


GOVERNANCE_GATE_STATE = ".threadlight/governance-gate-state.json"
GOVERNANCE_EXECUTION_STATE = ".threadlight/governance-execution-state.json"


def _deploy_retry_required(workspace):
    from skills._shared.governance_selection import read_json
    path = workspace / GOVERNANCE_EXECUTION_STATE
    if not path.exists():
        return False
    try:
        if "governance_probe" not in _stages_for(workspace):
            return False
        state = read_json(path)
        attempt = state["deploy"]
        start, finish = (_parse_rfc3339(attempt[k]) for k in ("started_at", "finished_at"))
        return not (state["schema"] == "threadlight-governance-execution/v1"
                    and attempt["status"] == "succeeded" and start and finish
                    and start <= finish <= datetime.now(timezone.utc)
                    and attempt["authorized_fingerprint"] == _gate_fingerprint(workspace)
                    and attempt["fingerprint"] == _deployment_fingerprint(workspace))
    except (OSError, ValueError, TypeError, KeyError):
        return True


def _write_execution_state(workspace, state):
    path = workspace / GOVERNANCE_EXECUTION_STATE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2) + "\n")


def record_deploy_started(workspace):
    """Invalidate prior proof before a worker runs, including interrupted attempts."""
    try:
        selected = "governance_probe" in _stages_for(workspace)
        authorized = (not selected or _check_governed_actions_gate(workspace, {}).decision == "skip")
        fingerprint = _gate_fingerprint(workspace) if authorized else None
    except (OSError, ValueError, TypeError, KeyError, ImportError):
        fingerprint = None
    _write_execution_state(workspace, {
        "schema": "threadlight-governance-execution/v1",
        "deploy": {"attempt_id": str(uuid4()), "status": "started",
                   "started_at": datetime.now(timezone.utc).isoformat(), "finished_at": None,
                   "authorized_fingerprint": fingerprint,
                   "fingerprint": None,
                   "prior_collection_sha256": _sha256(workspace / ".threadlight/governance-live.json")},
        "probe": None,
    })
    return fingerprint is not None


def record_deploy_completed(workspace):
    from skills._shared.governance_readiness import read_json
    try:
        state = read_json(workspace / GOVERNANCE_EXECUTION_STATE)
        if state["schema"] != "threadlight-governance-execution/v1" or state["deploy"]["status"] != "started":
            return False
        if state["deploy"]["authorized_fingerprint"] != _gate_fingerprint(workspace):
            return False
        state["deploy"].update(status="succeeded", finished_at=datetime.now(timezone.utc).isoformat(),
                               fingerprint=_deployment_fingerprint(workspace))
        _write_execution_state(workspace, state)
        return True
    except (OSError, ValueError, TypeError, KeyError):
        return False


def _deployment_proof(workspace, *, recording=False):
    """Match collection chronology and bytes to the exact successful worker attempt."""
    from skills._shared.governance_readiness import read_json
    path = workspace / GOVERNANCE_EXECUTION_STATE
    if not path.exists():
        return None
    state = read_json(path)
    attempt = state["deploy"]
    started = _parse_rfc3339(attempt["started_at"])
    finished = _parse_rfc3339(attempt["finished_at"])
    collection = read_json(workspace / ".threadlight/governance-live.json")
    evidence = collection["governance_manifest"]["collection_evidence"]
    probe_started = _parse_rfc3339(evidence["started_at"])
    probe_finished = _parse_rfc3339(evidence["finished_at"])
    digest = _sha256(workspace / ".threadlight/governance-live.json")
    fingerprint = _deployment_fingerprint(workspace)
    if (state["schema"] != "threadlight-governance-execution/v1"
            or attempt["status"] != "succeeded"
            or not all((started, finished, probe_started, probe_finished))
            or not started <= finished < probe_started <= probe_finished <= datetime.now(timezone.utc)
            or attempt["fingerprint"] != fingerprint
            or attempt["authorized_fingerprint"] != _gate_fingerprint(workspace)
            or attempt["prior_collection_sha256"] == digest):
        raise ValueError("post-deployment-attempt-proof-required")
    checkpoint = {"attempt_id": attempt["attempt_id"], "fingerprint": fingerprint,
                  "collection_sha256": digest}
    if not recording and state["probe"] != checkpoint:
        raise ValueError("deployment-attempt-probe-not-recorded")
    return {**state, "probe": checkpoint}


def record_governance_probe(workspace):
    from skills._shared.governance_readiness import publish_collection
    try:
        state = _deployment_proof(workspace, recording=True)
        if not publish_collection(workspace):
            return False
        if state is not None:
            _write_execution_state(workspace, state)
        return True
    except (OSError, ValueError, TypeError, KeyError):
        return False


def _check_governed_actions_gate(workspace: Path, _: dict[str, Any], *, recording=False) -> StageDecision:
    """Reuse Task5's entire strict ledger validator, not Auto's advisory summary."""
    try:
        fingerprint = _gate_fingerprint(workspace)
        import production_ready as readiness
        manifest = readiness.load_governed_actions_manifest(workspace)
        if manifest is None or manifest.get("phase") != "pre-deploy":
            raise ValueError("current-pre-deploy-assessment-required")
        invalid = readiness._validate_governed_actions_manifest(
            manifest, readiness._governed_actions_head_commit(workspace), datetime.now(timezone.utc))
        if invalid is not None:
            raise ValueError(invalid)
        if any(f["status"] not in {"pass", "not-applicable"} for f in manifest["findings"]):
            raise ValueError("pre-deploy-governed-actions-not-passing")
        from skills._shared.governance_readiness import load_contract, read_json
        from skills._shared.governance import validate_governance_contract
        contract = validate_governance_contract(load_contract(workspace), deployment_target="production-bound")
        consequential = {t["id"] for t in contract["tools"] if t["consequence"] != "read"}
        if not consequential <= {a["action_id"] for a in manifest["action_inventory"]}:
            raise ValueError("selected-consequential-actions-missing-from-gate")
        if not recording:
            checkpoint = read_json(workspace / GOVERNANCE_GATE_STATE)
            if checkpoint != {"schema": "threadlight-governance-gate/v1", "fingerprint": fingerprint}:
                raise ValueError("pre-deploy-inputs-changed")
            execution = workspace / GOVERNANCE_EXECUTION_STATE
            if execution.exists():
                attempt = read_json(execution)["deploy"]
                if (attempt["status"] == "succeeded"
                        and attempt.get("authorized_fingerprint") == checkpoint["fingerprint"]
                        and attempt["fingerprint"] != _deployment_fingerprint(workspace)):
                    raise ValueError("completed-deployment-changed")
        return StageDecision("governed_actions_gate", "skip", "Strict current governance-ledger/v2 gate passed.")
    except (OSError, ValueError, TypeError, KeyError, ImportError) as error:
        gap = str(error) if str(error) in {
            "host-project-outside-workspace", "governance-input-outside-workspace",
            "governance-source-symlink", "governance-source-parent-missing",
            "invalid-azd-environment",
        } else None
        return StageDecision("governed_actions_gate", "run",
                             "Mandatory pre-deploy governed-actions gate unverified; deployment blocked until validated."
                             + (f" Gap: {gap}." if gap else ""))


def record_governed_actions_gate(workspace):
    decision = _check_governed_actions_gate(workspace, {}, recording=True)
    if decision.decision != "skip":
        return False
    from skills._shared.governance_selection import read_json
    execution = workspace / GOVERNANCE_EXECUTION_STATE
    if execution.exists():
        try:
            state = read_json(execution)
            if (state["deploy"]["status"] == "succeeded"
                    and state["deploy"]["fingerprint"] != _deployment_fingerprint(workspace)):
                state["deploy"]["status"] = "superseded"
                state["probe"] = None
                _write_execution_state(workspace, state)
        except (OSError, ValueError, TypeError, KeyError):
            return False
    path = workspace / GOVERNANCE_GATE_STATE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"schema": "threadlight-governance-gate/v1",
                                "fingerprint": _gate_fingerprint(workspace)}, indent=2) + "\n")
    return True


def _check_governance_probe(workspace: Path, _: dict[str, Any]) -> StageDecision:
    try:
        from skills._shared.governance_readiness import assess
        _deployment_proof(workspace)
        result = assess(workspace)
        if result["status"] == "pass" and result["live"]:
            return StageDecision("governance_probe", "skip", result["reason"])
    except (ImportError, OSError, ValueError, TypeError, KeyError):
        pass
    return StageDecision("governance_probe", "run",
                         "Mandatory current exact live binding proof required; only explicit staging noop may run.")


GOVERNANCE_PROBES = {
    "governed_actions_gate": _check_governed_actions_gate,
    "governance_probe": _check_governance_probe,
}

# -----------------------------------------------------------------------------
# NET-502: a mandatory model gateway is proven after deploy by one correlated
# trace agent -> gateway -> model (threadlight-production-ready
# scripts/collect_gateway_trace.py). Only when SPEC § 11b routes model traffic
# through the hub, or a private-profile model gateway is declared; the stage then
# runs after invoke (which produced the agent turn) and before evals.
# -----------------------------------------------------------------------------
GATEWAY_TRACE_PATH = "evidence/gateway-trace.json"
GATEWAY_TRACE_SCHEMA = "threadlight-gateway-trace/v1"


def _production_ready_module():
    name = "threadlight_production_ready_for_auto"
    if name not in sys.modules:
        import importlib.util
        path = Path(__file__).resolve().parents[2] / "threadlight-production-ready" / "scripts" / "production_ready.py"
        spec = importlib.util.spec_from_file_location(name, str(path))
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            sys.modules.pop(name, None)
            raise
    return sys.modules[name]


def _gateway_mandatory(workspace: Path) -> str | None:
    """production-ready's own NET-502 rule (one source of truth), on this workspace."""
    import types
    spec_path = workspace / "specs" / "SPEC.md"
    spec = spec_path.read_text(encoding="utf-8", errors="ignore") if spec_path.is_file() else ""
    try:
        pr = _production_ready_module()
        ctx = types.SimpleNamespace(root=workspace, spec_text=spec, spec_11b=pr._scan_spec_section_11b(spec),
                                    azd_env=_preflight_module().azd_env(workspace))
        return pr._gateway_mandatory(ctx)
    except Exception:  # noqa: BLE001 - a missing sibling skill never blocks the plan
        return None


def _last_deploy_at(workspace: Path, state: dict[str, Any]) -> datetime | None:
    value = (state.get("cost_projection") or {}).get("last_deploy_at") or \
        _preflight_module().azd_env(workspace).get("AZURE_LAST_DEPLOY_AT", "")
    return _parse_iso(str(value))


def _check_gateway_trace(workspace: Path, state: dict[str, Any]) -> StageDecision:
    path = workspace / GATEWAY_TRACE_PATH
    data = _parse_json_object(path) if path.is_file() else None
    if data is None:
        return StageDecision("gateway_trace", "run", f"{GATEWAY_TRACE_PATH} missing: the mandatory model gateway "
                             "(NET-502) is not proven yet.", artifacts_missing=[GATEWAY_TRACE_PATH])
    op = str(data.get("operation_id") or "")
    captured = _parse_iso(str(data.get("captured_at") or ""))
    deployed_at = _last_deploy_at(workspace, state)
    if data.get("schema") != GATEWAY_TRACE_SCHEMA or not op or captured is None:
        return StageDecision("gateway_trace", "run", f"{GATEWAY_TRACE_PATH} is not a {GATEWAY_TRACE_SCHEMA} file; "
                             "collect it again.", artifacts_seen=[GATEWAY_TRACE_PATH])
    if deployed_at is not None and captured < deployed_at:
        return StageDecision("gateway_trace", "run", f"{GATEWAY_TRACE_PATH} predates the last deploy; collect it "
                             "again for this deployment.", artifacts_seen=[GATEWAY_TRACE_PATH])
    hops = [h for h in data.get("hops") or [] if isinstance(h, dict)]
    missing = [role for role in ("agent", "gateway", "model")
               if not any(h.get("role") == role and h.get("operation_id") == op for h in hops)]
    if missing:
        # Collected: the uncorrelated result is the finding (production-ready NET-502 must-fix), not a stall.
        return StageDecision("gateway_trace", "skip", f"{GATEWAY_TRACE_PATH} collected, NOT correlated (no "
                             + ", no ".join(missing) + f" hop under {op}): NET-502 stays must-fix until the agent "
                             "propagates W3C trace context and the gateway diagnostic uses W3C.",
                             artifacts_seen=[GATEWAY_TRACE_PATH])
    return StageDecision("gateway_trace", "skip", f"agent -> gateway -> model correlated under {op} "
                         f"({GATEWAY_TRACE_PATH}).", artifacts_seen=[GATEWAY_TRACE_PATH])


GATEWAY_PROBES = {"gateway_trace": _check_gateway_trace}


def _all_probes() -> dict[str, Any]:
    return {**STAGE_PROBES, **GOVERNANCE_PROBES, **GATEWAY_PROBES}


def _stages_for(workspace):
    stages = _base_stages_for(workspace)
    if "invoke" in stages and _gateway_mandatory(workspace):
        stages.insert(stages.index("invoke") + 1, "gateway_trace")
    return stages


def _base_stages_for(workspace):
    from skills._shared.governance_readiness import load_contract, selected
    document = load_contract(workspace, required=False)
    if document is None:
        if (workspace / ".threadlight/governance-package.json").exists():
            raise ValueError("packaged-governance-contract-missing")
        return list(STAGES)
    if not selected(document):
        return [s for s in STAGES if s != "govern"]
    return list(GOVERNANCE_STAGES)


STAGE_PROBES = {
    "preflight": _check_preflight,
    "design": _check_design,
    "deploy": _check_deploy,
    "safe_check": _check_safe_check,
    "cost_projection": _check_cost_projection,
    "invoke": _check_invoke,
    "evals": _check_evals,
    "redteam": _check_redteam,
    "govern": _check_govern,
    "agentops": _check_agentops,
}


# -----------------------------------------------------------------------------
# Cascade — if an earlier stage runs, all later stages also run
# -----------------------------------------------------------------------------


def _cascade_invalidations(decisions: list[StageDecision]) -> list[StageDecision]:
    seen_run = False
    out: list[StageDecision] = []
    for d in decisions:
        if d.name == "agentops" and d.reason == "AgentOps not opted in.":
            out.append(d)
            continue
        if seen_run and d.decision == "skip":
            out.append(
                StageDecision(
                    d.name,
                    "run",
                    "Cascade re-run: an earlier stage will re-run; downstream stage must follow.",
                    artifacts_seen=d.artifacts_seen,
                    artifacts_missing=d.artifacts_missing,
                )
            )
        else:
            out.append(d)
        if d.decision in ("run", "hard_stop"):
            seen_run = True
    return out


# -----------------------------------------------------------------------------
# Main driver
# -----------------------------------------------------------------------------


def _read_state(state_path: Path) -> dict[str, Any]:
    if not state_path.exists():
        return {}
    try:
        return json.loads(state_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        print(f"WARN: {state_path} is not valid JSON ({exc}); treating as empty.", file=sys.stderr)
        return {}


def record_last_deploy(state_path: Path, when: str | None = None) -> str:
    """Write the deploy completion time where _check_cost_projection reads it (cost_projection.last_deploy_at)."""
    when = when or datetime.now(timezone.utc).isoformat()
    state = _read_state(state_path) if state_path.exists() else {}
    state.setdefault("cost_projection", {})["last_deploy_at"] = when
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    return when


def decide(workspace: Path, state_path: Path | None = None) -> dict[str, Any]:
    state = _read_state(state_path) if state_path else {}
    from skills._shared.presenter import assess as assess_presenter
    presenter = assess_presenter(workspace)
    decisions: list[StageDecision] = []
    invalid_configuration = False
    try:
        stages = _stages_for(workspace)
    except (ImportError, OSError, ValueError, TypeError, KeyError):
        stages = list(GOVERNANCE_STAGES)
        invalid_configuration = True
    for stage in stages:
        probe = _all_probes()[stage]
        if stage == "govern" and invalid_configuration and any(map(_is_contract_repair, decisions)):
            # Completing SPEC §11a is design work, not an operator hard stop;
            # execute() blocks if the design run does not repair it.
            decisions.append(StageDecision(
                "govern", "run", "Governance contract incomplete; resolved by the design stage first."))
        elif stage == "govern" and invalid_configuration:
            decisions.append(StageDecision(
                "govern", "hard_stop", "Governance configuration invalid or unresolved; not verified. Deployment blocked.",
                hard_stop_signature="invalid-governance-configuration"))
        else:
            decisions.append(probe(workspace, state))
    # Legacy pilots retain the legacy cascade. The opt-in profile binds precise
    # dependencies; a script-only edit must not redeploy or replay a business write.
    if not presenter["enabled"]:
        decisions = _cascade_invalidations(decisions)

    if presenter["enabled"]:
        if presenter["states"]["source-ready"] != "blocked":
            for index, decision in enumerate(decisions):
                check = {"deploy": "deployment", "invoke": "backend"}.get(decision.name)
                if check:
                    result = presenter["checks"][check]
                    if decision.decision == "hard_stop":
                        continue
                    if (decision.name == "deploy" and result["status"] != "blocked"
                            and _deploy_retry_required(workspace)):
                        decisions[index] = StageDecision(
                            "deploy", "run", "Previous governed deployment is incomplete or invalidated; reconcile its attempt before retry.")
                        continue
                    outcome = ("hard_stop" if result["status"] == "blocked" else
                               "skip" if result["status"] == "verified"
                               or result.get("action") == "refresh-observation" else "run")
                    if decision.name == "invoke" and outcome == "run" and not presenter["source_usable"]:
                        decisions[index] = StageDecision(
                            "invoke", "hard_stop", "Source is not currently usable; explicitly prepare a new revision before new work.",
                            hard_stop_signature="presenter-source-not-current")
                        continue
                    decisions[index] = StageDecision(
                        decision.name, outcome, f"Presenter {check}: {result['reason']}",
                        hard_stop_signature="presenter-evidence-requires-reconciliation" if outcome == "hard_stop" else None)
            package = presenter["checks"]["package"]
            position = stages.index("deploy")
            stages.insert(position, "presenter_package")
            decisions.insert(position, StageDecision(
                "presenter_package", "skip" if package["status"] == "verified" else "run",
                f"Exact packaged integration: {package['reason']}"))
        stages.append("presenter_ready")
        invalid = presenter["states"]["source-ready"] == "blocked"
        decisions.append(StageDecision(
            "presenter_ready",
            "hard_stop" if invalid else "skip" if presenter["ready"] else "run",
            ("Presenter contract invalid: " + "; ".join(presenter["gaps"])) if invalid else
            "Presenter journey has bound recorded acceptance." if presenter["ready"] else
            f"Process owner must supply presenter check: {presenter['next_check']}; no automatic business replay.",
            hard_stop_signature="invalid-presenter-contract" if invalid else None,
        ))

    hard_stop = next((d for d in decisions if d.decision == "hard_stop"), None)
    governed_handoff, governed_manifest = _governed_actions_projection(workspace)
    if "governed_actions_gate" in stages:
        governed_handoff = {**GOVERNED_ACTIONS_HANDOFF, "execution": "mandatory-selected-bindings"}

    return {
        "workspace": str(workspace),
        "state_file": str(state_path) if state_path else None,
        "stages": stages,
        "dependencies": {stage: [stages[index - 1]] if index else []
                         for index, stage in enumerate(stages)},
        "manual_handoffs": _manual_handoffs(workspace),
        "presenter_ready": presenter,
        # Advisory for legacy pilots; selected bindings require the gate stage.
        "governed_actions": governed_handoff,
        "governed_actions_manifest": governed_manifest,
        "decisions": [
            {
                "stage": d.name,
                "decision": d.decision,
                "reason": d.reason,
                "artifacts_seen": d.artifacts_seen,
                "artifacts_missing": d.artifacts_missing,
                "hard_stop_signature": d.hard_stop_signature,
            }
            for d in decisions
        ],
        "next_action": (
            {
                "type": "hard_stop",
                "stage": hard_stop.name,
                "signature": hard_stop.hard_stop_signature,
                "reason": hard_stop.reason,
            }
            if hard_stop
            else {
                "type": "run",
                "stages_to_run": [d.name for d in decisions if d.decision == "run"],
                "stages_to_skip": [d.name for d in decisions if d.decision == "skip"],
            }
        ),
        "decided_at": datetime.now(timezone.utc).isoformat(),
    }


def foundry_package_status(workspace: Path) -> dict[str, Any]:
    """Mandatory full Foundry package gate; fails closed when unavailable or malformed."""
    try:
        from skills._shared.foundry_package import FoundryPackageError, evaluate_workspace
    except Exception:  # pragma: no cover - standalone copy without skills/_shared
        return {"status": "INCOMPLETE",
                "missing": ["skills/_shared/foundry_package.py (gate checker unavailable)"]}
    try:
        return evaluate_workspace(workspace)
    except FoundryPackageError as exc:
        return {"status": "INCOMPLETE", "missing": [f"specs/foundry-package-manifest.json malformed: {exc}"]}


def execute(workspace: Path, worker, state_path: Path | None = None) -> dict[str, Any]:
    """Drive the same DAG with a worker; a zero exit is not gate evidence."""
    executed = []
    while True:
        # Design can introduce selections; subsequent workers can change scope.
        report = decide(workspace, state_path)
        if report["next_action"]["type"] == "hard_stop":
            return {"status": "blocked", "stage": report["next_action"]["stage"], "executed": executed}
        if "design" in executed and any(
                d["stage"] == "design" and d["decision"] == "run"
                and d["reason"].startswith(GOVERNANCE_CONTRACT_REPAIR) for d in report["decisions"]):
            return {"status": "blocked", "stage": "design", "executed": executed}
        pending = [s for s in report["next_action"]["stages_to_run"] if s not in executed]
        if not pending:
            if (report["presenter_ready"]["enabled"]
                    and STAGE_PROBES["safe_check"](workspace, {}).decision != "skip"):
                return {"status": "blocked", "stage": "safe_check", "executed": executed}
            if report["presenter_ready"]["enabled"] and not report["presenter_ready"]["ready"]:
                return {"status": "blocked", "stage": "presenter_ready", "executed": executed}
            if "governance_probe" in report["stages"]:
                for guard in ("govern", "governed_actions_gate", "governance_probe"):
                    if _all_probes()[guard](workspace, {}).decision != "skip":
                        return {"status": "blocked", "stage": guard, "executed": executed}
            package = foundry_package_status(workspace)
            if package["status"] != "COMPLETE":
                return {"status": "incomplete", "stage": "foundry_package",
                        "missing": package["missing"], "executed": executed}
            return {"status": "complete", "executed": executed}
        stage = pending[0]
        if report["presenter_ready"]["enabled"] and stage in ("deploy", "invoke"):
            required = ("package",) if stage == "deploy" else ("package", "deployment")
            if any(report["presenter_ready"].get("checks", {}).get(check, {}).get("status") != "verified"
                   for check in required):
                return {"status": "blocked", "stage": "presenter_package" if stage == "deploy" else "deploy",
                        "executed": executed}
            if stage == "invoke" and STAGE_PROBES["safe_check"](workspace, {}).decision != "skip":
                return {"status": "blocked", "stage": "safe_check", "executed": executed}
        governed = "governance_probe" in report["stages"]
        if governed:
            guards = (["govern", "governed_actions_gate"] if stage == "deploy" else
                      ["governance_probe"] if stage in ("safe_check", "cost_projection", "invoke", "evals", "redteam", "agentops") else [])
            for guard in guards:
                if _all_probes()[guard](workspace, {}).decision != "skip":
                    return {"status": "blocked", "stage": guard, "executed": executed}
            if stage == "governance_probe" and _deploy_retry_required(workspace):
                return {"status": "blocked", "stage": "deploy", "executed": executed}
        prior_collection = _sha256(workspace / ".threadlight/governance-live.json") if stage == "governance_probe" else None
        if stage == "deploy" and governed and not record_deploy_started(workspace):
            return {"status": "blocked", "stage": stage, "executed": executed}
        code = worker(stage)
        if code == HANDOFF:
            # The coding agent runs the stage's skill; the next `--run` revalidates its evidence.
            return {"status": "waiting", "stage": stage, "executed": executed}
        executed.append(stage)
        if code != 0:
            if stage == "deploy" and governed:
                from skills._shared.governance_selection import read_json
                state = read_json(workspace / GOVERNANCE_EXECUTION_STATE)
                state["deploy"]["status"] = "failed"
                _write_execution_state(workspace, state)
            return {"status": "blocked", "stage": stage, "executed": executed}
        if stage in ("presenter_package", "presenter_ready"):
            from skills._shared.presenter import assess as assess_presenter
            result = assess_presenter(workspace)
            passed = (result.get("checks", {}).get("package", {}).get("status") == "verified"
                      if stage == "presenter_package" else result.get("ready"))
            if not passed:
                return {"status": "blocked", "stage": stage, "executed": executed}
        if report["presenter_ready"]["enabled"] and stage == "safe_check":
            if STAGE_PROBES["safe_check"](workspace, {}).decision != "skip":
                return {"status": "blocked", "stage": stage, "executed": executed}
        if stage == "deploy" and governed and not record_deploy_completed(workspace):
            return {"status": "blocked", "stage": stage, "executed": executed}
        if stage == "governed_actions_gate" and not record_governed_actions_gate(workspace):
            return {"status": "blocked", "stage": stage, "executed": executed}
        if stage == "governance_probe":
            if (prior_collection == _sha256(workspace / ".threadlight/governance-live.json")
                    or not record_governance_probe(workspace)):
                return {"status": "blocked", "stage": stage, "executed": executed}
        if stage in GOVERNANCE_PROBES or stage == "agentops" or (stage == "govern" and "governance_probe" in report["stages"]):
            probe = _all_probes()[stage]
            if probe(workspace, {}).decision != "skip":
                return {"status": "blocked", "stage": stage, "executed": executed}


# -----------------------------------------------------------------------------
# --run: one command that runs to the end
# -----------------------------------------------------------------------------
#
# Stages are skills the coding agent runs, not scripts. `--run` drives execute()
# with a handoff worker: it writes auto-next.json for the first runnable stage
# and returns; the agent runs that skill and calls `--run` again. Every call
# replans from the artifacts on disk, so a dropped session resumes where it
# stopped and a completed deployment is never provisioned again.

HANDOFF = "handoff"
TIMING_PATH = ".threadlight/auto-timing.json"
TIMING_SCHEMA = "threadlight-auto-timing/v1"
FIRST_ANSWER_SOURCES = ("invoke", "demo-check")
EXIT_WAITING = 3
MAX_HANDOFFS = 3
PREFLIGHT_CACHE_SECONDS = 60 * 60

STAGE_HANDOFFS = {
    "preflight": {"skill": "threadlight-auto", "do": "finish Stage 0 (tenant + subscription assertion, "
                  "runtime-policy readability, official companion skills) and write .threadlight/preflight-passed.json"},
    "design": {"skill": "threadlight-design", "do": "design from the brief (Step 1a Work IQ, Demo brief defaults); "
               "writes specs/SPEC.md and specs/manifest.json"},
    "govern": {"skill": "threadlight-govern", "do": "run with --emit; writes specs/governance-manifest.json"},
    "governed_actions_gate": {"skill": GOVERNED_ACTIONS_HANDOFF["pre_deploy"].split()[1],
                              "do": GOVERNED_ACTIONS_HANDOFF["pre_deploy"],  # the approved wording only
                              "complete_stage": "governed_actions_gate"},
    "presenter_package": {"skill": "threadlight-deploy", "do": "record the exact native package evidence "
                          "(docs/presenter-ready.md)"},
    "deploy": {"skill": "threadlight-deploy", "do": "generate and run azd up in the existing azd env "
               "(a resumed run reuses it; never create a second env; generate-only reuses the Foundry project, "
               "model deployment and AI Search named in SPEC § 11f); then ask one demo question "
               "(azd ai agent invoke) and record it with --run --first-answer invoke. If azd up fails with "
               "ManagedEnvironmentCapacityHeavyUsageError, or the Container Apps environment stays Updating past "
               "THREADLIGHT_ACA_STUCK_MINUTES (default 15; az resource list -g <rg> --resource-type "
               "Microsoft.App/managedEnvironments), stop azd, cancel the deployment (az deployment group cancel) "
               "and call --run: the region fallback policy moves only the environment (ACA_LOCATION) for "
               "demo-sandbox/customer-pilot and asks for production-bound", "complete_stage": "deploy"},
    "governance_probe": {"skill": "threadlight-safe-check", "do": "run the explicit collector with "
                         ".threadlight/governance-probe.json", "complete_stage": "governance_probe"},
    "safe_check": {"skill": "threadlight-safe-check", "do": "phase=post-deploy; writes tests/postdeploy-manifest.json"},
    "cost_projection": {"skill": "threadlight-consumption-iq", "do": "scripts/consumption_iq.py run --all "
                        "(demo-sandbox: the load_profile gets the wizard defaults, recorded in SPEC § 12, and "
                        "the SE is asked nothing; the wizard asks only for customer-pilot/production-bound, or "
                        "with --ask when the SE asks for a cost projection); writes specs/cost-manifest.json"},
    "invoke": {"skill": "threadlight-auto", "do": "Invoke stage: azd ai agent invoke the SPEC demo scenarios"},
    "agentops": {"skill": "threadlight-agentops", "do": "emit specs/agentops-manifest.json from existing artifacts"},
    "gateway_trace": {"skill": "threadlight-production-ready", "do": (
        "prove the mandatory model gateway (NET-502) with one correlated trace: after one azd ai agent invoke, "
        "azd env set THREADLIGHT_GATEWAY_APPINSIGHTS <the gateway's App Insights resource id: the Citadel hub's>, "
        "find the agent's cloud_RoleName with scripts/collect_gateway_trace.py --from-azd --list-roles and "
        "azd env set THREADLIGHT_AGENT_ROLE <role>, then run scripts/collect_gateway_trace.py --from-azd --latest "
        "(read-only KQL; writes evidence/gateway-trace.json; exit 1 = not correlated, the NET-502 finding)")},
    "evals": {"skill": "threadlight-evals", "do": "scripts/evals_check.py and one Foundry eval run with a custom "
              "rubric; writes specs/evals-manifest.json"},
    "redteam": {"skill": "threadlight-redteam", "do": "scripts/redteam_check.py; writes specs/redteam-manifest.json"},
    "presenter_ready": {"skill": "threadlight-auto", "do": "the process owner supplies the presenter check "
                        "(docs/presenter-ready.md); never auto-generated"},
}


def handoff_for(stage: str, governed: bool = False) -> dict[str, Any]:
    entry = dict(STAGE_HANDOFFS[stage])
    # Deploy always completes through --complete-stage deploy: it records the deploy time
    # cost_projection reads (and, when governed, the attempt record).
    complete = entry.pop("complete_stage", None)
    entry["complete_with"] = f"orchestrator.py --complete-stage {complete} --run" if complete else None
    return entry


def _preflight_module():
    name = "threadlight_auto_preflight"
    if name not in sys.modules:
        import importlib.util
        spec = importlib.util.spec_from_file_location(name, str(Path(__file__).with_name("preflight.py")))
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


# A DNS host name only: no scheme, port, path, credentials or spaces, so the demo
# link written to auto-next.json is always a plain https URL (the Canvas checks it again).
_FQDN = re.compile(r"(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
                   r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+")


def demo_link(workspace: Path) -> tuple[str | None, bool]:
    """The chat page URL from the azd env `WORKSPACE_FQDN`, and whether it is private."""
    fqdn = _preflight_module().azd_env(workspace).get("WORKSPACE_FQDN", "").strip()
    if not _FQDN.fullmatch(fqdn):
        return None, False
    return f"https://{fqdn}/", (workspace / "scripts" / "private").is_dir()


def demo_url(workspace: Path) -> str | None:
    url, private = demo_link(workspace)
    if url and private:
        url += " (private network: open it from the VNet, see DEPLOY.md)"
    return url


def _preflight(workspace: Path, options: dict[str, Any], fresh: bool = False) -> dict[str, Any]:
    """Run the executable preflight, reusing a passing report for the same inputs within the hour."""
    pf = _preflight_module()
    saved = None if fresh else _parse_json_object(workspace / pf.REPORT_PATH)
    if saved and saved.get("status") == "pass":
        checked = _parse_iso(str(saved.get("checked_at", "")))
        age = (datetime.now(timezone.utc) - checked).total_seconds() if checked else None
        if age is not None and 0 <= age < PREFLIGHT_CACHE_SECONDS and saved.get("inputs") == pf.fingerprint(workspace, **options):
            return {**saved, "reused": True}
    report = pf.run_preflight(workspace, **options)
    pf.write_report(workspace, report)
    return report


ACA_SIGNALS = ("capacity", "stuck")
ACA_LEARN = "https://learn.microsoft.com/azure/container-apps/troubleshoot-environment-capacity"


def _run_aca_region_hook(workspace: Path, env: dict[str, str]) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(["sh", "hooks/aca-region.sh"], cwd=workspace, env=env, capture_output=True,
                              text=True, timeout=600)
    except (OSError, subprocess.TimeoutExpired) as error:
        return 1, "", str(error)
    return proc.returncode, proc.stdout, proc.stderr


def _deployment_target(workspace: Path) -> str | None:
    for rel in ("specs/SPEC.md", "specs/deployment-posture.md"):
        path = workspace / rel
        text = path.read_text(encoding="utf-8", errors="ignore") if path.is_file() else ""
        match = re.search(r"^\s*deployment_target:\s*`?(demo-sandbox|customer-pilot|production-bound)`?\s*(?:#.*)?$",
                          text, re.M)
        if match:
            return match.group(1)
    return None


def _aca_fallback(workspace: Path, gap: dict[str, Any]) -> dict[str, Any]:
    """Region fallback policy (D3) for a Container Apps capacity signal: automatic for demo-sandbox and
    customer-pilot through the generated hooks/aca-region.sh (same residency, only the environment moves);
    production-bound or undeclared stops and asks."""
    target = _deployment_target(workspace)
    if target not in ("demo-sandbox", "customer-pilot"):
        return {"moved": False, "fix": (
            f"{gap['detail']}. deployment_target is {target or 'not declared'}: the region fallback is not "
            "automatic (production-bound or undeclared). Choose a region within the SPEC § 12 residency "
            f"(azd env set ACA_LOCATION <region>), or retry later in the same region ({ACA_LEARN})")}
    if not (workspace / "hooks" / "aca-region.sh").is_file():
        return {"moved": False, "fix": f"{gap['detail']}; hooks/aca-region.sh is missing: re-run generate-only, "
                                       f"then --run ({ACA_LEARN})"}
    pf = _preflight_module()
    before = pf.azd_env(workspace).get("ACA_LOCATION", "")
    env = {**os.environ, **pf.azd_env(workspace)}
    code, out, err = _run_aca_region_hook(workspace, env)
    after = pf.azd_env(workspace).get("ACA_LOCATION", "")
    if code == 0 and after and after != before:
        return {"moved": True, "line": (
            f"↻ region fallback (F-24, {target}): {gap['detail']} → ACA_LOCATION={after} (only the Container "
            f"Apps environment moves; recorded in specs/region-decisions.md). If azd up is still running, stop it "
            f"and cancel its deployment (az deployment group cancel), then run azd up again. {ACA_LEARN}")}
    last = (err.strip() or out.strip()).splitlines()[-1:] or [f"hooks/aca-region.sh exited {code}"]
    return {"moved": False, "fix": f"{gap['detail']}; region fallback not applied: {last[0]}"}


def run_to_end(workspace: Path, state_path: Path | None, *, preflight_options: dict[str, Any] | None = None,
               skip_preflight: bool = False, retry_stage: str | None = None, command: str = "orchestrator.py --run",
               first_answer: str | None = None) -> dict[str, Any]:
    next_path = workspace / DEFAULT_NEXT_PATH
    previous = (_parse_json_object(next_path) or {}).get("run") or {}
    report = decide(workspace, state_path)
    governed = "governance_probe" in report["stages"]
    run: dict[str, Any] = {"preflight": None, "_first_answer": first_answer}

    deploy_pending = any(d["stage"] == "deploy" and d["decision"] != "skip" for d in report["decisions"])
    if (previous.get("stage") == "deploy" and state_path is not None
            and STAGE_PROBES["deploy"](workspace, {}).decision == "skip"
            and not (_read_state(state_path).get("cost_projection") or {}).get("last_deploy_at")):
        # The deploy handoff came back done without --complete-stage deploy: record it here.
        record_last_deploy(state_path)
        report = decide(workspace, state_path)
    if skip_preflight:
        run["preflight"] = "skipped (--skip-preflight)"
    elif report["next_action"]["type"] == "hard_stop":
        run["preflight"] = "not run (hard stop first)"
    elif deploy_pending:
        probes_started = datetime.now(timezone.utc).isoformat()
        # After a deploy handoff the Container Apps state may have changed: probe again.
        probes = _preflight(workspace, preflight_options or {}, fresh=previous.get("stage") == "deploy")
        recovery = []
        blocking = [r for r in probes["results"] if r["blocking"]]
        if blocking and all(r.get("signal") in ACA_SIGNALS for r in blocking):
            fallback = _aca_fallback(workspace, blocking[0])
            if fallback["moved"]:
                recovery.append(fallback["line"])
                probes = _preflight(workspace, preflight_options or {}, fresh=True)
            else:
                probes["results"] = [{**r, "fix": fallback["fix"]} if r is blocking[0] else r
                                     for r in probes["results"]]
        if not probes.get("reused"):
            run["_probes"] = {"started_at": probes_started, "ended_at": datetime.now(timezone.utc).isoformat()}
        run["preflight"] = probes["status"] + (" (reused)" if probes.get("reused") else "")
        run["preflight_lines"] = recovery + _preflight_module().format_lines(probes)
        if recovery:
            run["recovery"] = recovery
        if probes["status"] == "blocked":
            fixes = [r["fix"] for r in probes["results"] if r["blocking"]]
            more = f" (+{len(fixes) - 1} more fixes above)" if len(fixes) > 1 else ""
            run.update(status="blocked", stage="preflight", executed=[], next_step=fixes[0] + more)
            return _finish(workspace, report, run)
    else:
        run["preflight"] = "not needed (deployment exists)"

    state = {"stage": None, "count": 0, "stalled": False}

    def worker(stage: str):
        same = previous.get("stage") == stage and retry_stage != stage
        count = (int(previous.get("handoff_count") or 0) if same else 0) + 1
        state.update(stage=stage, count=min(count, MAX_HANDOFFS))
        if count > MAX_HANDOFFS:
            state["stalled"] = True
            return 1
        return HANDOFF

    outcome = execute(workspace, worker, state_path)
    final = decide(workspace, state_path)
    stage = outcome.get("stage")
    run.update(stage=stage, executed=outcome["executed"])
    if outcome["status"] == "complete":
        run.update(status="done", next_step=None)
    elif outcome["status"] == "waiting":
        handoff = handoff_for(stage, governed)
        then = (handoff["complete_with"] + " after it succeeds") if handoff["complete_with"] else "call --run again"
        run.update(status="waiting", handoff_count=state["count"], **handoff, then=command,
                   next_step=f"{handoff['skill']}: {handoff['do']}; then {then}")
    elif outcome["status"] == "incomplete":
        run.update(status="blocked", next_step="record the missing Foundry package evidence: "
                   + "; ".join(outcome.get("missing", [])))
    else:
        reason = next((d["reason"] for d in final["decisions"] + report["decisions"]
                       if d["stage"] == stage and d["decision"] != "skip"), None)
        if state["stalled"] and state["stage"] == stage:
            run["handoff_count"] = MAX_HANDOFFS
            reason = (f"handed off {MAX_HANDOFFS} times and its evidence still does not pass ({reason}); "
                      f"fix it, then call --run --retry-stage {stage}")
        run.update(status="blocked", next_step=reason or f"see {DEFAULT_NEXT_PATH}")
    return _finish(workspace, final, run)


def _duration(seconds: float) -> str:
    minutes, rest = divmod(int(round(seconds)), 60)
    return f"{minutes // 60}h {minutes % 60:02d}m" if minutes >= 60 else f"{minutes}m {rest:02d}s"


def status_line(run: dict[str, Any]) -> str:
    head = {"done": "done", "waiting": f"waiting on {run['stage']}", "blocked": f"blocked at {run['stage']}"}[run["status"]]
    parts = [f"STATUS: {head}"]
    if run.get("next_step"):
        parts.append(f"next step: {run['next_step']}")
    if run.get("demo"):
        parts.append(f"demo: {run['demo']}")
    first = (run.get("timing") or {}).get("time_to_first_answer_seconds")
    if run["status"] == "done" and first is not None:
        parts.append(f"first answer after {_duration(first)} ({TIMING_PATH})")
    return " | ".join(parts)


def _elapsed(start: str | None, end: str | None) -> float | None:
    a, b = _parse_iso(start or ""), _parse_iso(end or "")
    return round((b - a).total_seconds(), 1) if a and b else None


def record_timing(workspace: Path, report: dict[str, Any], run: dict[str, Any], *,
                  first_answer: str | None = None, probes: dict[str, str] | None = None) -> dict[str, Any]:
    """The before/after metric of v6 item 5, in .threadlight/auto-timing.json.

    A stage starts when `--run` first hands it to the agent and ends at the first
    `--run` that finds its evidence passing. The first answer is the first
    `--first-answer invoke|demo-check`, else the invoke evidence (docs/invoke-results.md).
    """
    path = workspace / TIMING_PATH
    timing = _parse_json_object(path) or {}
    if timing.get("schema") != TIMING_SCHEMA or not isinstance(timing.get("stages", {}), dict):
        timing = {"schema": TIMING_SCHEMA}
    now = datetime.now(timezone.utc).isoformat()
    timing.setdefault("started_at", now)
    stages = timing.setdefault("stages", {})
    if probes:
        stages["preflight_probes"] = {**probes, "attempts": int((stages.get("preflight_probes") or {}).get("attempts") or 0) + 1}
    passing = {d["stage"] for d in report.get("decisions", []) if d["decision"] == "skip"}
    for name, entry in stages.items():
        if isinstance(entry, dict) and entry.get("started_at") and not entry.get("ended_at") and name in passing:
            entry["ended_at"] = now
    if run.get("status") == "waiting" and run.get("stage"):
        entry = stages.get(run["stage"]) if isinstance(stages.get(run["stage"]), dict) else None
        if not entry or entry.get("ended_at"):
            stages[run["stage"]] = {"started_at": now, "ended_at": None,
                                    "attempts": int((entry or {}).get("attempts") or 0) + 1}
    if run.get("demo") and not timing.get("demo_link_at"):
        timing["demo_link_at"] = now
    if not timing.get("first_answer"):
        if first_answer:
            timing["first_answer"] = {"at": now, "source": first_answer}
        elif "invoke" in passing and (workspace / "docs" / "invoke-results.md").is_file():
            written = datetime.fromtimestamp((workspace / "docs" / "invoke-results.md").stat().st_mtime, timezone.utc)
            start = _parse_iso(timing["started_at"])
            timing["first_answer"] = {"at": max(written, start).isoformat() if start else written.isoformat(),
                                      "source": "invoke"}
    if run.get("status") == "done" and not timing.get("finished_at"):
        timing["finished_at"] = now
    timing["time_to_demo_link_seconds"] = _elapsed(timing["started_at"], timing.get("demo_link_at"))
    timing["time_to_first_answer_seconds"] = _elapsed(timing["started_at"], (timing.get("first_answer") or {}).get("at"))
    timing["updated_at"] = now
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(timing, indent=2) + "\n", encoding="utf-8")
    return {"file": TIMING_PATH, "time_to_demo_link_seconds": timing["time_to_demo_link_seconds"],
            "time_to_first_answer_seconds": timing["time_to_first_answer_seconds"]}


def _finish(workspace: Path, report: dict[str, Any], run: dict[str, Any]) -> dict[str, Any]:
    run["demo"] = demo_url(workspace)
    run["demo_url"], run["demo_private"] = demo_link(workspace)
    run["timing"] = record_timing(workspace, report, run, first_answer=run.pop("_first_answer", None),
                                  probes=run.pop("_probes", None))
    run["line"] = status_line(run)
    run["updated_at"] = datetime.now(timezone.utc).isoformat()
    next_path = workspace / DEFAULT_NEXT_PATH
    next_path.parent.mkdir(parents=True, exist_ok=True)
    # Replaced in one rename: the Lifecycle Canvas watches this file and must never read half of it.
    partial = next_path.with_name(f".{next_path.name}.tmp")
    partial.write_text(json.dumps({**report, "run": run}, indent=2) + "\n", encoding="utf-8")
    os.replace(partial, next_path)
    return run


def _print_human(report: dict[str, Any]) -> None:
    print(f"=== threadlight-auto decision tree ({report['workspace']}) ===\n")
    for d in report["decisions"]:
        marker = {"skip": "⊘ SKIP", "run": "▶ RUN ", "hard_stop": "🛑 STOP"}[d["decision"]]
        print(f"  {marker}  {d['stage']:10} — {d['reason']}")
    print()
    na = report["next_action"]
    if na["type"] == "hard_stop":
        print(f"🛑 HARD STOP at stage '{na['stage']}': {na['signature'] or na['reason']}")
    else:
        skip = ", ".join(na["stages_to_skip"]) or "(none)"
        run = ", ".join(na["stages_to_run"]) or "(none — all stages complete)"
        print(f"Skip:  {skip}")
        print(f"Run:   {run}")
    _print_governed_actions(report)


def _print_governed_actions(report: dict[str, Any]) -> None:
    """Print the governed-actions recommendation, when there is one.

    Recommendation only — auto never runs the skill, and never prints an
    instruction beyond the approved lifecycle wording.
    """
    handoff = report.get("governed_actions")
    if not handoff:
        return
    print(f"\nGoverned actions (execution: {handoff['execution']}):")
    for key in ("design", "pre_deploy", "post_deploy"):
        print(f"  • {handoff[key]}")
    summary = report.get("governed_actions_manifest")
    if summary:
        print(f"  {summary['manifest']}: {summary['status']} — {summary['reason']}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workspace", default=".", help="Workspace root (default: cwd)")
    p.add_argument(
        "--state-file",
        default=DEFAULT_STATE_PATH,
        help=f"Path to state JSON (default: {DEFAULT_STATE_PATH}; relative to workspace)",
    )
    p.add_argument("--dry-run", action="store_true", help="Print the decision tree only")
    p.add_argument("--commit", action="store_true", help="Write auto-next.json to drive the agent's next step")
    stage_action = p.add_mutually_exclusive_group()
    stage_action.add_argument("--start-stage", choices=["deploy"],
                              help="Record an actual deployment attempt before starting its worker")
    stage_action.add_argument("--complete-stage", choices=["deploy", "governed_actions_gate", "governance_probe"],
                              help="Record deployment success or validate a mandatory gate artifact")
    p.add_argument("--output", choices=["human", "json"], default="human", help="Output format")
    p.add_argument("--run", action="store_true",
                   help="Drive the pipeline: preflight, then hand the first runnable stage to the agent "
                        "(auto-next.json) and print one STATUS line; call again until STATUS: done")
    p.add_argument("--skip-preflight", action="store_true", help="With --run: skip every preflight probe")
    p.add_argument("--retry-stage", metavar="STAGE",
                   help="With --run: hand a stalled stage to the agent again after fixing it")
    p.add_argument("--first-answer", choices=FIRST_ANSWER_SOURCES,
                   help="With --run: record the first successful answer (an agent invoke or the demo check) "
                        f"in {TIMING_PATH}; only the first one counts")
    _preflight_module().add_arguments(p)
    args = p.parse_args(argv)
    if args.run and args.dry_run:
        p.error("--run cannot be combined with --dry-run")
    if not args.run and (args.skip_preflight or args.retry_stage or args.skip_probe or args.first_answer
                         or args.region or args.model or args.subscription):
        p.error("--skip-preflight, --retry-stage, --first-answer, --skip-probe, --region, --model and "
                "--subscription need --run")

    workspace = Path(args.workspace).resolve()
    if not workspace.is_dir():
        print(f"ERROR: workspace {workspace} is not a directory", file=sys.stderr)
        return 1

    state_path = workspace / args.state_file
    if args.start_stage or args.complete_stage:
        if args.dry_run:
            p.error("stage execution records cannot be combined with --dry-run")
    if args.start_stage:
        if not record_deploy_started(workspace):
            print(json.dumps({"status": "blocked", "stage": "deploy"}))
            return 1
    if args.complete_stage:
        if args.complete_stage == "governance_probe":
            complete = record_governance_probe(workspace)
        elif args.complete_stage == "deploy":
            # An attempt record (--start-stage deploy, or governed) is completed; otherwise the deploy
            # probe must see a finished deployment (AGENT_FQDN in the azd env).
            attempt = ("governance_probe" in _stages_for(workspace)
                       or (workspace / GOVERNANCE_EXECUTION_STATE).exists())
            complete = record_deploy_completed(workspace) if attempt else STAGE_PROBES["deploy"](
                workspace, {}).decision == "skip"
            if complete:
                record_last_deploy(state_path)
        else:
            complete = record_governed_actions_gate(workspace)
        if not complete:
            print(json.dumps({"status": "blocked", "stage": args.complete_stage}))
            return 1
    if args.run:
        options = {"region": args.region, "model": args.model, "subscription": args.subscription,
                   "skip": set(args.skip_probe)}
        command = f"python3 {Path(__file__).resolve()} --workspace {workspace} --run"
        if args.state_file != DEFAULT_STATE_PATH:
            command += f" --state-file {args.state_file}"
        for flag in ("region", "model", "subscription"):
            if getattr(args, flag):
                command += f" --{flag} {getattr(args, flag)}"
        command += "".join(f" --skip-probe {probe}" for probe in args.skip_probe)
        command += " --skip-preflight" if args.skip_preflight else ""
        run = run_to_end(workspace, state_path, preflight_options=options, skip_preflight=args.skip_preflight,
                         retry_stage=args.retry_stage, command=command, first_answer=args.first_answer)
        if args.output == "json":
            print(json.dumps(run, indent=2))
            print(run["line"], file=sys.stderr)
        else:
            for line in run.get("preflight_lines", []):
                print(line)
            print(run["line"])
        return {"done": 0, "waiting": EXIT_WAITING}.get(run["status"], 1)
    report = decide(workspace, state_path)

    if args.output == "json":
        print(json.dumps(report, indent=2))
    else:
        _print_human(report)

    if args.commit and not args.dry_run:
        next_path = workspace / DEFAULT_NEXT_PATH
        next_path.parent.mkdir(parents=True, exist_ok=True)
        next_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        if args.output == "human":
            print(f"\nWrote {next_path}")

    if report["next_action"]["type"] == "hard_stop":
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
