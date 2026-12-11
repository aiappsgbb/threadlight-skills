#!/usr/bin/env python3
"""Isolated exact-pin ACS/OPA/MAF gate; skipped tests can never yield PASS.

The published ACS b0 wheel targets Linux amd64. On other hosts use Docker's
linux/amd64 platform, not a cached locally built wheel or an upgraded SDK.
All writable scratch, package caches and virtualenvs remain in the worktree.
"""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tomllib
import urllib.request
import uuid
import venv
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[2]
SCRATCH = ROOT / ".governance-validation"
# Copilot SDK line under test. The two distributions share the ``copilot`` import
# package, so each line gets its own wheelhouse and virtualenv. v1 runs the full
# deployment gate; v2 (microsoft-copilot-sdk) runs every Copilot/GHCP case of it.
COPILOT_SDK_LINES = {"v1": ("github-copilot-sdk", "1.0.1"), "v2": ("microsoft-copilot-sdk", "2.0.6")}
COPILOT_LINE = os.environ.get("THREADLIGHT_COPILOT_SDK_LINE", "v1")
if COPILOT_LINE not in COPILOT_SDK_LINES:
    raise SystemExit("THREADLIGHT_COPILOT_SDK_LINE must be v1 or v2")
COPILOT_DIST, COPILOT_VERSION = COPILOT_SDK_LINES[COPILOT_LINE]
COPILOT_REQUIREMENT = f"{COPILOT_DIST}=={COPILOT_VERSION}"
LINE_SUFFIX = "" if COPILOT_LINE == "v1" else "-copilot-v2"
VENV = SCRATCH / ("linux-venv" + LINE_SUFFIX)
DEPLOYMENT_WHEELS = "deployment-wheels" + LINE_SUFFIX
COPILOT_RUNTIME = SCRATCH / "copilot-runtime-v2"
COPILOT_V2_SELECTION = "ghcp or copilot or sdk2 or jsonrpc"
COPILOT_V2_REQUIRED_CASES = {
    "test_template_real_sdk_tool_call_and_multi_turn_memory",
    "test_template_real_sdk2_gate_journal_and_runtime_spans",
    "test_ghcp_native_host_and_actual_hook_schema",
    "test_governed_ghcp_session_options_match_the_installed_sdk_line[v2]",
    *(f"test_collector_actual_copilot_invocations_mcp_gateway_fixture[{case}]"
      for case in ("False", "True", "signature", "self-blessed", "receipt", "live-digest")),
    *(f"test_quality_native_jsonrpc_disconnect_diagnostics[{case}]"
      for case in ("error", "timeout", "cancel", "normal")),
    "test_ghcp_relay_returns_host_owned_pending_and_resumes_the_same_operation",
    "test_ghcp_deferred_policy_review_generates_and_binds_with_its_resume_adapter",
    "test_client_disconnect_keeps_one_retrievable_turn",
    "test_crash_mid_turn_recovers_without_sending_the_user_message_twice[False]",
    "test_crash_mid_turn_recovers_without_sending_the_user_message_twice[True]",
    "test_reference_invoker_records_the_durable_id_and_reconnects_after_a_crash",
}
PIN_FILE = ROOT / "skills/_shared/governance-upstream-pin.json"
IMAGE = "python:3.12-slim"
GATEWAY = ROOT / "skills/threadlight-govern/references/gateway"
CONTROL_PLANE = ROOT / "skills/threadlight-govern/references/control-plane"
MCP_REQUIRED_CASES = {
    "test_maf_gateway_accepts_only_fixed_canonical_configured_paths",
    "test_gateway_file_host_defaults_to_loopback_outside_foundry",
    "test_maf_function_calls_actual_governed_mcp[allow-1]",
    "test_maf_function_calls_actual_governed_mcp[deny-0]",
    "test_maf_gateway_rechecks_after_credentials_and_preserves_unselected_tools",
    "test_maf_mcp_refresh_cannot_extend_an_inflight_session_lease",
    *(f"test_maf_gateway_requires_exact_selected_inventory[selected{i}]" for i in range(4)),
    "test_real_maf_agent_dispatches_only_selected_gateway_actions[allow-1]",
    "test_real_maf_agent_dispatches_only_selected_gateway_actions[deny-0]",
    "test_native_responses_host_uses_signed_authority_and_mcp[False]",
    "test_native_responses_host_uses_signed_authority_and_mcp[True]",
    "test_maf_gateway_uses_authenticated_one_use_human_decision[True]",
    "test_maf_gateway_uses_authenticated_one_use_human_decision[False]",
    "test_maf_gateway_does_not_label_post_effect_failure_as_authorization_deny[output-threadlight:gateway_output_denied]",
    "test_maf_gateway_does_not_label_post_effect_failure_as_authorization_deny[lost-outcome-threadlight:gateway_outcome_unknown]",
    "test_maf_mcp_actual_tls_send_rechecks_authority[False]",
    "test_maf_mcp_actual_tls_send_rechecks_authority[True]",
    "test_maf_gateway_generate_stage_bind_preserves_responses_and_remote_policy",
    "test_generated_maf_gateway_imports_without_catalog_namespace",
    "test_maf_gateway_remote_bootstrap_stages_final_policy_without_agent_rewrite",
    "test_generated_maf_gateway_collector_loads_gateway_configuration",
    "test_collector_maf_gateway_real_responses_noop_allow_deny[None]",
    "test_collector_maf_gateway_real_responses_noop_allow_deny[receipt]",
    "test_collector_maf_gateway_real_responses_noop_allow_deny[business-binding]",
    "test_recovered_phase_after_dispatch_has_one_effect_approval_and_audit[False]",
    "test_recovered_phase_after_dispatch_has_one_effect_approval_and_audit[True]",
    "test_recovered_phase_before_dispatch_runs_the_effect_once",
    "test_recovered_phase_never_replays_an_unknown_outcome",
    "test_recovery_scope_keys_are_stable_distinct_and_do_not_change_unscoped_calls",
    "test_operation_key_is_deterministic_and_a_valid_identifier",
}
DEFERRED_REQUIRED_CASES = {
    "test_deferred_approval_survives_dispatcher_restart_and_consumes_once[True]",
    "test_deferred_approval_survives_dispatcher_restart_and_consumes_once[False]",
    "test_deferred_changed_arguments_or_trusted_facts_cannot_reuse_approval",
    "test_deferred_concurrent_resume_has_one_effect",
    "test_native_outlook_channel_through_real_gateway_resume_and_one_use_receipts[True]",
    "test_native_outlook_channel_through_real_gateway_resume_and_one_use_receipts[False]",
    "test_deferred_expiry_does_not_extend_on_resume",
    "test_policy_controlled_approval_keeps_low_risk_calls_autonomous",
    "test_deferred_mcp_client_returns_pending_and_resumes_with_the_same_operation",
    "test_deferred_health_requires_nonblocking_approval_protocol",
    "test_operator_review_uses_authenticated_human_protocol_not_workload_token[True]",
    "test_operator_review_uses_authenticated_human_protocol_not_workload_token[False]",
    "test_operator_review_rejects_changed_display_before_authentication",
    "test_operator_cli_refuses_unattended_approval_before_opening_inputs",
    "test_deferred_facts_are_rechecked_before_send_not_after_the_effect[True]",
    "test_deferred_facts_are_rechecked_before_send_not_after_the_effect[False]",
    "test_deferred_approval_expiring_after_dispatch_does_not_lose_completed_effect",
    "test_deferred_window_reaches_both_real_service_configurations",
    "test_deferred_window_above_service_limit_rejects_before_writes",
    "test_policy_condition_cannot_weaken_an_always_required_approval",
    "test_bind_cannot_change_the_frozen_review_window",
    "test_ghcp_deferred_policy_review_generates_and_binds_with_its_resume_adapter",
    "test_ghcp_deferred_cannot_weaken_an_always_required_approval",
    "test_ghcp_relay_returns_host_owned_pending_and_resumes_the_same_operation",
    "test_ghcp_relay_rejects_operation_selector_on_non_deferred_action",
}


def requirements(pins):
    return [
        *(f"{pins[key]['distribution']}=={pins[key]['version']}"
          for key in ("agt", "acs", "agent_hooks")),
        *(f"{name}=={version}" for name, version in pins["maf"].items()),
    ]


def runtime_companions():
    """Exact Agent Server pins of the generated MAF cohort.

    The hosting beta declares Responses ``>=2.2.0b1``, which lets pip pick a
    prerelease that drags a prerelease core in; pin the GA line explicitly.
    """
    reference = ROOT / "skills/threadlight-deploy/references/governance/pyproject-maf.toml"
    deps = tomllib.loads(reference.read_text())["project"]["dependencies"]
    return sorted(item for item in deps if item.startswith("azure-ai-agentserver-"))


def run(args, **kwargs):
    subprocess.run([str(arg) for arg in args], cwd=ROOT, check=True, **kwargs)


def verify_named_junit(path, required, label):
    cases = ET.parse(path).findall(".//testcase")
    if (not cases or any(case.find(tag) is not None for case in cases
                         for tag in ("skipped", "failure", "error"))
            or not required <= {case.attrib.get("name") for case in cases}):
        raise RuntimeError(f"Required native {label} controls missing, skipped, failed, or errored")
    return len(cases)


def verify_mcp_junit(path):
    return verify_named_junit(path, MCP_REQUIRED_CASES, "MCP")


def verify_deferred_junit(path):
    return verify_named_junit(path, DEFERRED_REQUIRED_CASES, "deferred approval")


def mcp_prepared(*, deferred=False):
    """Bounded inner loop in an already prepared Linux runtime; never installs or deploys."""
    from skills._shared.native_validation import observe
    pins = json.loads(PIN_FILE.read_text())
    wheelhouse = next((path for path in (
        SCRATCH / "native-pin-wheels", SCRATCH / "deployment-wheels", SCRATCH / "wheels"
    ) if all((path / record["filename"]).is_file() for record in pins["wheels"].values())), None)
    if wheelhouse is None:
        raise RuntimeError("MCP validation requires the exact published wheels; prepare the runtime first")
    if sys.prefix == sys.base_prefix:
        raise RuntimeError("MCP validation requires an isolated Python environment")
    observe(pins, wheelhouse, root=ROOT)
    report = SCRATCH / ("deferred-approval-tests.xml" if deferred else "mcp-client-tests.xml")
    report.unlink(missing_ok=True)
    env = {**os.environ, "THREADLIGHT_GOVERNANCE_RUNTIME": "1",
           "ACS_OPA_PATH": str(SCRATCH / "opa-linux-amd64"), "OTEL_SDK_DISABLED": "true"}
    env.pop("PYTEST_ADDOPTS", None)
    tests = ([
        "skills/threadlight-govern/tests/test_deferred_gateway_approval.py",
        "skills/threadlight-deploy/tests/test_deferred_gateway_generation.py",
    ] if deferred else [
        "skills/threadlight-deploy/tests/test_maf_gateway_client.py",
        "skills/threadlight-deploy/tests/test_maf_gateway_generation.py",
        "skills/threadlight-safe-check/tests/test_maf_gateway_collection.py",
    ])
    run([sys.executable, "-m", "pytest", *tests,
         "-p", "no:agent_hooks_ctk", "-q", "--tb=short",
         "-o", "markers=governance_runtime: exact published native runtime",
         "-o", f"cache_dir={SCRATCH / 'pytest-cache'}", f"--junitxml={report}"],
        env=env, timeout=120)
    count = verify_deferred_junit(report) if deferred else verify_mcp_junit(report)
    observe(pins, wheelhouse, root=ROOT)
    label = "Deferred approval" if deferred else "MCP client/host/generation"
    print(f"{label} native controls: {count} passed; "
          "local proof only, not Azure, full CTK or business deployment acceptance.")


def install_reference_wheels(python, wheels):
    # Source and portable reference wheels share some namespaces. Remove the
    # previous reference owners before installing any replacement; otherwise a
    # later uninstall can delete a freshly installed collector module.
    run([python, "-m", "pip", "uninstall", "--quiet", "--yes",
         "threadlight-govern-control-plane", "threadlight-govern-gateway",
         "threadlight-govern-probe-fixture", "threadlight-governance-safe-check"])
    run([python, "-m", "pip", "install", "--quiet", "--no-deps", *wheels])


def verify_wheels(wheelhouse, pins):
    """A configured package mirror is transport, not package provenance."""
    records = []
    for requirement in requirements(pins):
        name, version = requirement.split("==")
        with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/{version}/json", timeout=60) as response:
            published = json.load(response)
        matches = [
            item for item in published["urls"]
            if item["filename"].endswith(".whl") and (wheelhouse / item["filename"]).exists()
        ]
        if len(matches) != 1:
            raise RuntimeError(f"expected one published wheel for {requirement}")
        item = matches[0]
        digest = hashlib.sha256((wheelhouse / item["filename"]).read_bytes()).hexdigest()
        if digest != item["digests"]["sha256"]:
            raise RuntimeError(f"public wheel checksum mismatch: {requirement}")
        if pins.get("wheels") and pins["wheels"].get(name) != {
                "filename": item["filename"], "sha256": digest}:
            raise RuntimeError(f"shared exact wheel pin mismatch: {requirement}")
        records.append({"distribution": name, "version": version,
                        "filename": item["filename"], "sha256": digest})
    (SCRATCH / "wheel-provenance.json").write_text(json.dumps(records, indent=2) + "\n")


def verify_junit(path):
    cases = ET.parse(path).findall(".//testcase")
    if not cases or any(case.find(tag) is not None
                        for case in cases for tag in ("skipped", "failure", "error")):
        raise RuntimeError("runtime tests missing, skipped, failed, or errored")
    names = [case.attrib.get("name", "") for case in cases]
    required = [
        "test_real_native_loader_accepts_generated_bundle",
        "test_missing_opa_is_not_a_valid_policy_decision",
        "test_digest_is_deterministic_and_metadata_is_unsigned",
        "test_invalid_native_manifest_not_published",
        "test_publication_race_is_no_replace",
    ]
    if not all(name in names for name in required):
        raise RuntimeError("required native loader/integrity cases did not run")
    for case in ("missing-evidence", "refund-allow", "large-refund",
                 "approved-refund", "post-tool-transform", "output-transform"):
        if not any(name.startswith(f"test_real_policy_decisions[{case}-") for name in names):
            raise RuntimeError(f"required real policy decision did not run: {case}")
    for name in (
        "test_bound_deny_zero_effects", "test_bound_allow_positive_control",
        "test_unbound_tool_never_evaluates_acs", "test_native_argument_transform",
        "test_durable_payload_free_receipt_precedes_effect_and_retries",
        "test_audit_disk_failure_denies_selected_tool",
        "test_post_tool_deny_discards_tainted_result",
        "test_model_cannot_forge_safe_evidence_or_approval",
        "test_nested_agents_require_independent_bundles",
    ):
        if name not in names:
            raise RuntimeError(f"required provider control did not run: {name}")
    for case in ("allow", "deny", "transform", "limit"):
        if f"test_native_buffered_stream[{case}]" not in names:
            raise RuntimeError("buffered output controls missing")
    from governance_ctk import BASE, PIN
    ctk = json.loads(PIN.read_text())
    vectors = sorted((BASE / "upstream/sdk/python/python/agent_hooks/ctk/vectors").glob("AH*.json"))
    declared = [json.loads(path.read_text()) for path in vectors
                if not set(json.loads(path.read_text()).get("capabilities", []))
                & set(ctk["undeclared_capabilities"])]
    if len(declared) != ctk["declared_vector_count"]:
        raise RuntimeError("CTK declared vector set changed")
    for vector in declared:
        if f"test_corrected_official_ctk[{vector['id']}]" not in names:
            raise RuntimeError(f"CTK vector missing: {vector['id']}")
    return len(cases)


def verify_gateway_junit(path):
    cases = ET.parse(path).findall(".//testcase")
    if not cases or any(case.find(tag) is not None
                        for case in cases for tag in ("skipped", "failure", "error")):
        raise RuntimeError("gateway controls missing, skipped, failed, or errored")
    names = {case.attrib.get("name") for case in cases}
    required = {
        "test_gateway_native_deny_receipt_zero_effects",
        "test_gateway_native_duplicate_same_outcome_one_effect",
        "test_gateway_native_actual_mcp_authenticated_protocol",
        "test_gateway_native_transform_and_post_deny",
        "test_gateway_native_concurrent_reservation_single_winner",
        "test_gateway_native_approval_consume_replay_and_fresh_positive",
        "test_gateway_native_transformed_approval_binds_actual_effect",
        "test_gateway_native_transport_wait_expiry_and_no_redirect",
        "test_gateway_native_post_transform_duplicate_uses_same_enforced_arguments",
        "test_citadel_native_sdk_mcp_and_rest_share_exact_operation",
        "test_citadel_native_confirmation_and_reviewer_both_bind_effective_generation",
        "test_citadel_native_assembler_and_mixed_generation_fail_closed",
        "test_citadel_native_example_builds_three_bundles_without_authority",
        "test_final_bundle_registry_selects_policy_deferred_review",
        "test_harness_denied_write_returns_a_denial_receipt_with_no_effect",
        "test_harness_approved_write_executes_once_and_a_replay_is_idempotent",
        "test_harness_internal_function_calls_are_never_answered",
        "test_harness_failed_turn_is_reconciled_before_replay[recorded]",
        "test_harness_failed_turn_is_reconciled_before_replay[lost]",
        *(f"test_four_business_rules_under_native_acs[{case}]" for case in (
            "RMA-W01-A-approve_refund-expected0", "RMA-W01-B-approve_refund-expected3",
            "RMA-W01-C-escalate_to_supervisor-expected5", "RMA-UNKNOWN-approve_refund-expected7")),
    }
    if not required <= names:
        raise RuntimeError("required native gateway controls did not run")
    return len(cases)


def gateway_requirements():
    result = {"pytest==9.0.3"}
    for directory in (GATEWAY, CONTROL_PLANE):
        project = tomllib.loads((directory / "pyproject.toml").read_text())
        result.update(project["build-system"]["requires"])
        result.update(item for item in project["project"]["dependencies"]
                      if not item.startswith("threadlight-govern-"))
    return sorted(result)


def native_local_cases():
    return {
        "test_real_native_controls_render_fresh_and_are_consumed",
        "test_real_materialized_assessment_emits_consumable_native_envelope",
        *(f"test_native_recorder_rejects_incomplete_or_malformed_evidence[{fault}]"
          for fault in ("action-scope", "bool-effect", "approval-consume", "payload-field",
                        "python-version", "import-names")),
        *(f"test_each_consumer_rejects_corrupt_native_evidence[{fault}]"
          for fault in (
              "missing", "empty", "schema", "phase", "source", "capture", "policy",
              "events-empty", "event-scope", "event-order", "receipt-payload", "receipt-replay",
              "ack-after-effect", "consumption-missing", "nonce-reuse", "approval-replay-accepted",
              "approval-changed-accepted", "approval-expired-accepted", "audit-failure-missing",
              "source-digest", "live-evidence", "output-promoted",
          )),
        *(f"test_native_contract_requires_its_reviewed_assessor[{assessor}]"
          for assessor in ("None", "assessor1", "assessor2", "assessor3")),
    }


def verify_native_local_junit(path):
    cases = ET.parse(path).findall(".//testcase")
    if not cases or any(case.find(tag) is not None for case in cases
                        for tag in ("skipped", "failure", "error")):
        raise RuntimeError("native local evidence tests missing, skipped, failed, or errored")
    if not native_local_cases() <= {case.attrib.get("name") for case in cases}:
        raise RuntimeError("required native local evidence cases did not run")
    return len(cases)


def native_local_runtime():
    """Use the prepared exact wheels; Git is only for fresh fixture repositories."""
    report = SCRATCH / "native-local-tests.xml"
    proof = SCRATCH / "native-local-proof.json"
    report.unlink(missing_ok=True)
    proof.unlink(missing_ok=True)
    if not (VENV / "pyvenv.cfg").is_file() or not (SCRATCH / "wheels").is_dir():
        raise RuntimeError("run the exact-pin runtime and --prepare-local before --native-local")
    run([
        "docker", "run", "--rm", "--network", "none", "--platform", "linux/amd64",
        "--user", f"{os.getuid()}:{os.getgid()}",
        "-v", f"{ROOT}:/work:ro", "-v", f"{SCRATCH}:/work/.governance-validation",
        "-v", f"{VENV}:/work/.governance-validation/linux-venv:ro",
        "-w", "/work", "-e", "THREADLIGHT_GOVERNANCE_RUNTIME=1",
        "-e", "ACS_OPA_PATH=/work/.governance-validation/opa-linux-amd64",
        "-e", "TMPDIR=/work/.governance-validation/tmp",
        "-e", "PYTHONPYCACHEPREFIX=/work/.governance-validation/pycache",
        "-e", "HOME=/work/.governance-validation/runtime-home",
        "-e", "OTEL_SDK_DISABLED=true", "-e", "PYTHONNOUSERSITE=1",
        "python:3.12-bookworm", ".governance-validation/linux-venv/bin/python",
        "-m", "pytest", "skills/threadlight-governed-actions/tests/test_native_local_evidence.py",
        "-q", "--junitxml=/work/.governance-validation/native-local-tests.xml",
        "--basetemp=/work/.governance-validation/native-local-fixtures",
        "-o", "cache_dir=/work/.governance-validation/native-local-cache",
        "-o", "markers=governance_runtime: exact native runtime",
    ])
    count = verify_native_local_junit(report)
    proof.write_text(json.dumps({
        "tests_passed": count, "junit": report.name,
        "scope": "executed local native ledger, exported assessor and strict consumers; no live Azure",
    }, indent=2) + "\n")


def prepare_service_runtime(python):
    """Install real service packages from writable copies, preserving read-only source."""
    if not python.exists():
        venv.EnvBuilder(with_pip=True).create(python.parent.parent)
    wheelhouses = [SCRATCH / name for name in ("gateway-wheels", "wheels", "task8-wheelhouse")]
    links = [arg for path in wheelhouses if path.exists() for arg in ("--find-links", str(path))]
    required = gateway_requirements()
    probe = (
        "import importlib.metadata as m; "
        f"assert all(m.version(p.split('==')[0].split('[')[0]) == p.split('==')[1] for p in {required!r})")
    if subprocess.run([str(python), "-c", probe], cwd=ROOT).returncode:
        run([python, "-m", "pip", "install", "--quiet", "--no-index", *links, *required])
    # Read-only checkout compatible wheel builds: copy only portable source, never SDKs.
    staging = SCRATCH / f"gateway-build-{uuid.uuid4().hex}"
    for directory in (GATEWAY, CONTROL_PLANE):
        dest = staging / directory.relative_to(ROOT)
        dest.mkdir(parents=True, exist_ok=True)
        for source in (*directory.glob("*.py"), directory / "pyproject.toml"):
            shutil.copyfile(source, dest / source.name)
    for relative in (
        "skills/threadlight-govern/scripts/policy_bundle.py",
        "skills/threadlight-governed-actions/scripts/__init__.py",
        "skills/threadlight-governed-actions/scripts/canonical.py",
        "skills/_shared/governance-upstream-pin.json",
    ):
        dest = staging / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / relative, dest)
    wheelhouse = staging / "wheels"
    try:
        run([python, "-m", "pip", "wheel", "--quiet", "--no-deps", "--no-build-isolation",
             "--wheel-dir", wheelhouse,
             staging / CONTROL_PLANE.relative_to(ROOT), staging / GATEWAY.relative_to(ROOT)])
        run([python, "-m", "pip", "install", "--quiet", "--no-deps", "--force-reinstall",
             *sorted(wheelhouse.glob("*.whl"))])
        run([python, "-m", "pip", "check"])
        run([python, "-I", "-c",
             "import govern_control_plane.storage; "
             "from govern_control_plane.bootstrap import BootstrapGate; "
             "import govern_gateway"])
    finally:
        shutil.rmtree(staging)


def gateway_runtime(pins):
    """Separate service proof environment; never execute gateway tests in the MAF environment."""
    python = SCRATCH / "task9-linux-venv/bin/python"
    prepare_service_runtime(python)
    # Compare every installed ACS/AGT/Hooks execution byte to the same published wheels.
    verification = """
import hashlib, importlib.metadata as m, json, pathlib, zipfile
scratch = pathlib.Path('.governance-validation')
pins = json.loads(pathlib.Path('skills/_shared/governance-upstream-pin.json').read_text())
names = {pins[key]['distribution'] for key in ('agt', 'acs', 'agent_hooks')}
records = [r for r in json.loads((scratch / 'wheel-provenance.json').read_text()) if r['distribution'] in names]
assert len(records) == 3
for record in records:
    artifact = scratch / 'wheels' / record['filename']
    assert hashlib.sha256(artifact.read_bytes()).hexdigest() == record['sha256']
    dist = m.distribution(record['distribution'])
    assert dist.version == record['version']
    with zipfile.ZipFile(artifact) as archive:
        for name in archive.namelist():
            if name.endswith(('.py', '.so')) and '.data/' not in name:
                assert dist.locate_file(name).read_bytes() == archive.read(name), name
"""
    run([python, "-c", verification])
    report = SCRATCH / f"gateway-{uuid.uuid4().hex}.xml"
    env = {**os.environ, "THREADLIGHT_GOVERNANCE_RUNTIME": "1",
           "ACS_OPA_PATH": str(SCRATCH / "opa-linux-amd64")}
    env.pop("PYTEST_ADDOPTS", None)
    run([python, "-m", "pytest", "skills/threadlight-govern/tests/test_gateway.py",
         "skills/threadlight-govern/tests/test_citadel.py",
         "skills/threadlight-govern/tests/test_operator_recovery.py",
         "skills/threadlight-govern/tests/test_harness_function_bridge.py",
         "examples/governed-write-ghcp/tests/test_policy.py",
         "-k", "not test_citadel_native_returns_producer_authenticates_and_records_once",
         "-q", f"--junitxml={report}", "-o", f"cache_dir={SCRATCH / 'pytest-cache'}"], env=env)
    count = verify_gateway_junit(report)
    run([python, "-c", verification])
    proof = {"tests_passed": count, "junit": report.name,
             "scope": "native ACS/OPA + real MCP protocol, external HTTP/storage doubles; no live Azure"}
    (SCRATCH / "gateway-proof.json").write_text(json.dumps(proof, indent=2) + "\n")
    return proof


def deployment_runtime(pins, *, local_only=False):
    """Separate environment; generated contexts never depend on catalog package installation."""
    import importlib.util
    reference = ROOT / "skills/threadlight-deploy/references/governance"
    deps = tomllib.loads((reference / "pyproject-maf.toml").read_text())["project"]["dependencies"]
    required = sorted(set(requirements(pins) + gateway_requirements() + [
        item for item in deps if not item.startswith("threadlight-govern-")
    ] + collector_requirements() + [COPILOT_REQUIREMENT]))
    wheelhouse = SCRATCH / DEPLOYMENT_WHEELS
    python = VENV / "bin/python"
    if not python.exists():
        venv.EnvBuilder(with_pip=True).create(python.parent.parent)
    probe = ("import importlib.metadata as m; "
             f"assert all(m.version(p.split('==')[0].split('[')[0]) == p.split('==')[1] for p in {required!r})")
    if subprocess.run([str(python), "-c", probe], cwd=ROOT).returncode:
        run([python, "-m", "pip", "install", "--quiet", "--no-index",
             "--find-links", wheelhouse, *required])
    spec = importlib.util.spec_from_file_location("deployment_generator", reference / "generate.py")
    generator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(generator)
    staging = SCRATCH / f"deployment-packages-{uuid.uuid4().hex}"
    staging.mkdir()
    try:
        generator.vendor_control_plane(staging)
        generator.vendor_gateway(staging)
        fixture = ROOT / "skills/threadlight-safe-check/references/probe-fixture"
        fixture_staging = staging / "probe-fixture"
        fixture_staging.mkdir()
        for source in (*fixture.glob("*.py"), fixture / "pyproject.toml"):
            shutil.copyfile(source, fixture_staging / source.name)
        collector_skills = staging / "collector/skills"
        for relative in ("threadlight-safe-check", "threadlight-deploy/references/governance",
                        "threadlight-govern/references/runtime", "threadlight-governed-actions/scripts", "_shared"):
            shutil.copytree(ROOT / "skills" / relative, collector_skills / relative,
                           ignore=shutil.ignore_patterns("__pycache__", "*.egg-info", "build", "dist"))
        run([python, "-m", "pip", "wheel", "--quiet", "--no-deps", "--no-build-isolation",
             "--wheel-dir", staging / "wheels", staging / "vendor/control-plane", staging / "vendor/gateway",
             fixture_staging, collector_skills / "threadlight-safe-check"])
        install_reference_wheels(python, sorted((staging / "wheels").glob("*.whl")))
        run([python, "-m", "pip", "check"])
        # Includes exact shared MAF/Hooks/ACS execution bytes, not just versions.
        records = json.loads((SCRATCH / "wheel-provenance.json").read_text())
        verification = """
import importlib.metadata as m, json, pathlib, zipfile
scratch = pathlib.Path('.governance-validation')
for record in json.loads((scratch / 'wheel-provenance.json').read_text()):
    dist = m.distribution(record['distribution'])
    assert dist.version == record['version']
    artifact = scratch / '__WHEELS__' / record['filename']
    with zipfile.ZipFile(artifact) as archive:
        for name in archive.namelist():
            if name.endswith(('.py', '.so')) and '.data/' not in name:
                assert dist.locate_file(name).read_bytes() == archive.read(name), name
"""
        sdk_wheels = {}
        for name, version in (("azure-ai-projects", "2.3.0"), ("openai", "2.54.0"), (COPILOT_DIST, COPILOT_VERSION)):
            matches = list(wheelhouse.glob(f"{name.replace('-', '_')}-{version}-*.whl"))
            if len(matches) != 1:
                raise RuntimeError("required pinned collector SDK wheel missing")
            sdk_wheels[name] = {"filename": matches[0].name, "version": version,
                                "sha256": hashlib.sha256(matches[0].read_bytes()).hexdigest()}
        verification += f"""
import hashlib
for name, record in {sdk_wheels!r}.items():
    artifact = scratch / '__WHEELS__' / record['filename']
    assert hashlib.sha256(artifact.read_bytes()).hexdigest() == record['sha256']
    dist = m.distribution(name)
    assert dist.version == record['version']
    with zipfile.ZipFile(artifact) as archive:
        for member in archive.namelist():
            if not member.endswith('/') and '.dist-info/' not in member and '.data/' not in member:
                assert dist.locate_file(member).read_bytes() == archive.read(member), member
"""
        verification = verification.replace("__WHEELS__", DEPLOYMENT_WHEELS)
        run([python, "-c", verification])
        runtime_env = {}
        if COPILOT_LINE == "v2":
            # 2.x wheels do not bundle the native runtime: stage the release the SDK pins
            # (verified by the SDK against the release SHA256SUMS) and never download at test time.
            runtime_env = {"COPILOT_CLI_EXTRACT_DIR": str(COPILOT_RUNTIME), "COPILOT_SKIP_CLI_DOWNLOAD": "1"}
            run([python, "-m", "copilot", "download-runtime", "--in-process"],
                env={**os.environ, "COPILOT_CLI_EXTRACT_DIR": str(COPILOT_RUNTIME)})
        if local_only:
            run([python, "-c",
                 "import json; from pathlib import Path; from skills._shared.native_validation import observe; "
                 "root=Path.cwd(); pins=json.loads((root/'skills/_shared/governance-upstream-pin.json').read_text()); "
                 "result=observe(pins,root/'.governance-validation/deployment-wheels',root=root); "
                 "(root/'.governance-validation/installed-native-local.json').write_text(json.dumps(result,indent=2)+'\\n')"])
            return
        # Installed collector must import outside the checkout, without PYTHONPATH.
        subprocess.run([str(python), "-I", "-c",
             "from governance_references.governance_probe import main; "
             "from govern_canonical.ghcp import resolve_subscription_id; "
             "from skills._shared.probe_evidence import evaluate_pair; "
             "main(['--help'])"], cwd=staging, check=True)
        report = SCRATCH / f"deployment-tests{LINE_SUFFIX}.xml"
        env = {
            **os.environ, "THREADLIGHT_GOVERNANCE_RUNTIME": "1",
            "THREADLIGHT_READINESS_SDK": "1",
            "THREADLIGHT_GOVERNANCE_BICEP": str(SCRATCH / "deployment-bicep.json"),
            "THREADLIGHT_USER_CONFIRMATION_APPROVAL_BICEP": str(SCRATCH / "user-confirmation-approval-bicep.json"),
            "ACS_OPA_PATH": str(SCRATCH / "opa-linux-amd64"), "OTEL_SDK_DISABLED": "true",
            **runtime_env,
        }
        env.pop("PYTEST_ADDOPTS", None)
        run([python, "-m", "pytest", "skills/threadlight-govern/tests/test_probe_telemetry.py",
             "skills/threadlight-govern/tests/test_bootstrap_assets.py",
             "skills/threadlight-govern/tests/test_remote_bootstrap.py",
             "skills/threadlight-govern/tests/test_bootstrap_transport.py",
             "skills/threadlight-deploy/tests/test_native_bootstrap_assets.py",
             "skills/threadlight-deploy/tests/test_remote_bootstrap_hosts.py",
             "skills/threadlight-deploy/tests/test_ghcp_relay_transport.py",
             "skills/threadlight-deploy/tests/test_ghcp_sdk2_native.py",
             "skills/threadlight-deploy/tests/test_ghcp_durable_turns.py",
             "skills/threadlight-deploy/tests/test_ghcp_sdk2_template.py",
             "skills/threadlight-deploy/tests/test_public_authenticated_proof.py",
             "skills/threadlight-deploy/tests/test_returns_read_audit.py",
             "skills/threadlight-deploy/tests/test_returns_recovery_wire.py",
             "skills/threadlight-deploy/tests/test_hosted_cohort.py",
             "skills/threadlight-deploy/tests/test_returns_mcp_backend.py",
             "skills/threadlight-deploy/tests/test_returns_evidence.py",
             "skills/threadlight-deploy/tests/test_evidence_generation.py",
             "skills/threadlight-deploy/tests/test_returns_reconcile.py",
             "skills/threadlight-govern/tests/test_evidence_attestations.py",
             "skills/threadlight-govern/tests/test_evidence_gateway.py",
             "skills/threadlight-govern/tests/test_user_confirmation.py",
             "skills/threadlight-govern/tests/test_confirmation_gateway.py",
             "skills/threadlight-govern/tests/test_citadel.py",
             "skills/threadlight-govern/tests/test_confirmation_providers.py",
             "skills/threadlight-govern/tests/test_confirmation_integration_fixes.py",
             "skills/threadlight-govern/tests/test_native_user_confirmation.py",
             "skills/threadlight-govern/tests/test_confirmation_user_client.py",
             "skills/threadlight-govern/tests/test_adversarial_evidence.py",
             "tests/ci/test_hosted_bootstrap_lifecycle.py",
              "skills/threadlight-safe-check/tests",
               "skills/_shared/tests/test_governance.py",
             "skills/threadlight-deploy/tests/test_governance_wiring.py",
             "skills/threadlight-deploy/tests/test_maf_gateway_client.py",
             "skills/threadlight-deploy/tests/test_user_confirmation_client.py",
             "skills/threadlight-deploy/tests/test_user_confirmation_generation.py",
             "skills/threadlight-deploy/tests/test_confirmation_identity_generation.py",
             "skills/threadlight-deploy/tests/test_confirmation_descriptor_selection.py",
             "skills/threadlight-deploy/tests/test_returns_confirmation.py",
             "skills/threadlight-deploy/tests/test_returns_source_closure.py",
             "skills/threadlight-deploy/tests/test_user_confirmation_approval.py",
             "skills/threadlight-deploy/tests/test_maf_gateway_generation.py",
             "skills/threadlight-deploy/tests/test_deferred_gateway_generation.py",
             "skills/threadlight-govern/tests/test_deferred_gateway_approval.py",
             "skills/threadlight-deploy/tests/test_maf_gateway_bicep.py",
             "skills/threadlight-deploy/tests/test_governance_quality.py",
             "skills/threadlight-deploy/tests/test_azd_cli_contract.py",
             "examples/returns-triage-governed/tests",
             "--ignore=examples/returns-triage-governed/tests/test_local_assessment.py",
             # The 2.x-only case is excluded by name: node-id deselection depends on the rootdir.
             "-k", COPILOT_V2_SELECTION if COPILOT_LINE == "v2"
             else "not test_template_real_sdk2_gate_journal_and_runtime_spans",
             "-q", f"--junitxml={report}", "--basetemp", SCRATCH / "deployment-fixtures",
             "-o", "markers=governance_runtime: exact native runtime",
             "-o", f"cache_dir={SCRATCH / 'pytest-cache'}"], env=env)
        cases = ET.parse(report).findall(".//testcase")
        if not cases or any(case.find(tag) is not None for case in cases
                            for tag in ("skipped", "failure", "error")):
            raise RuntimeError("deployment tests missing, skipped, or failed")
        if COPILOT_LINE == "v2":
            if not COPILOT_V2_REQUIRED_CASES <= {case.attrib["name"] for case in cases}:
                raise RuntimeError("required Copilot SDK 2.x cases did not run")
            run([python, "-c", verification])
            (SCRATCH / "deployment-proof-copilot-v2.json").write_text(json.dumps({
                "tests_passed": len(cases), "junit": report.name, "copilot_sdk": COPILOT_REQUIREMENT,
                "collector_sdk_wheels": sdk_wheels,
                "scope": "Copilot/GHCP cases of the generated-deployment gate on the 2.x line; no live Azure",
            }, indent=2) + "\n")
            return
        required_cases = {
            "test_template_real_sdk_tool_call_and_multi_turn_memory",
            "test_citadel_native_returns_producer_authenticates_and_records_once",
            "test_generation_emits_complete_frozen_cohort_without_changing_shared_pins",
            "test_native_server_uses_explicit_operator_state_directory",
            "test_unbound_read_uses_injected_host_credential_without_policy",
            "test_real_cosmos_guard_has_a_separate_create_only_audit_protocol",
            "test_real_cosmos_fence_blocks_late_original_writer[fence-first]",
            "test_real_cosmos_fence_blocks_late_original_writer[lost-fence-ack]",
            "test_bind_preserves_explicit_scoped_operation_controller",
            "test_publish_is_immutable_authorized_read_and_real_signature",
            "test_request_cannot_observe_partially_initialized_host",
            "test_assets_use_authenticated_create_only_chunked_blob_transport",
            "test_native_assets_reuse_frozen_code_exact_identity_and_registered_endpoints[None]",
            "test_generated_native_host_prepares_remote_data_without_mounts",
            "test_native_bootstrap_check_uses_actual_responses_sdk_without_inference",
            "test_real_sdk_version17_created_once_and_lost_reply_never_retries[False]",
            "test_real_sdk_version17_created_once_and_lost_reply_never_retries[True]",
            "test_real_generation_freezes_proof_disclosure_and_rejects_production_transactionally",
            "test_compiled_proof_network_is_public_but_authentication_remains_mandatory",
            "test_real_model_pool_wait_reauthorizes_before_any_http_bytes[expiry-False-False]",
            "test_real_model_pool_wait_reauthorizes_before_any_http_bytes[expiry-False-True]",
            "test_real_model_pool_wait_reauthorizes_before_any_http_bytes[expiry-True-False]",
            "test_real_model_pool_wait_reauthorizes_before_any_http_bytes[expiry-True-True]",
            "test_real_model_pool_wait_reauthorizes_before_any_http_bytes[revocation-False-False]",
            "test_real_model_pool_wait_reauthorizes_before_any_http_bytes[revocation-False-True]",
            "test_real_model_pool_wait_reauthorizes_before_any_http_bytes[revocation-True-False]",
            "test_real_model_pool_wait_reauthorizes_before_any_http_bytes[revocation-True-True]",
            "test_real_model_pool_wait_reauthorizes_before_any_http_bytes[valid-False-False]",
            "test_real_model_pool_wait_reauthorizes_before_any_http_bytes[valid-False-True]",
            "test_real_model_pool_wait_reauthorizes_before_any_http_bytes[valid-True-False]",
            "test_real_model_pool_wait_reauthorizes_before_any_http_bytes[valid-True-True]",
            "test_real_model_send_rechecks_after_handshake_credentials_and_caller_trace[expiry-tls-False]",
            "test_real_model_send_rechecks_after_handshake_credentials_and_caller_trace[expiry-tls-True]",
            "test_real_model_send_rechecks_after_handshake_credentials_and_caller_trace[expiry-credential-False]",
            "test_real_model_send_rechecks_after_handshake_credentials_and_caller_trace[expiry-credential-True]",
            "test_real_model_send_rechecks_after_handshake_credentials_and_caller_trace[expiry-caller-trace-False]",
            "test_real_model_send_rechecks_after_handshake_credentials_and_caller_trace[expiry-caller-trace-True]",
            "test_real_model_send_rechecks_after_handshake_credentials_and_caller_trace[revocation-tls-False]",
            "test_real_model_send_rechecks_after_handshake_credentials_and_caller_trace[revocation-tls-True]",
            "test_real_model_send_rechecks_after_handshake_credentials_and_caller_trace[revocation-credential-False]",
            "test_real_model_send_rechecks_after_handshake_credentials_and_caller_trace[revocation-credential-True]",
            "test_real_model_send_rechecks_after_handshake_credentials_and_caller_trace[revocation-caller-trace-False]",
            "test_real_model_send_rechecks_after_handshake_credentials_and_caller_trace[revocation-caller-trace-True]",
            "test_real_model_send_rechecks_after_handshake_credentials_and_caller_trace[valid-tls-False]",
            "test_real_model_send_rechecks_after_handshake_credentials_and_caller_trace[valid-tls-True]",
            "test_real_model_send_rechecks_after_handshake_credentials_and_caller_trace[valid-credential-False]",
            "test_real_model_send_rechecks_after_handshake_credentials_and_caller_trace[valid-credential-True]",
            "test_real_model_send_rechecks_after_handshake_credentials_and_caller_trace[valid-caller-trace-False]",
            "test_real_model_send_rechecks_after_handshake_credentials_and_caller_trace[valid-caller-trace-True]",
            "test_real_cosmos_batch_reauthorizes_after_tls_wait[True]",
            "test_native_sync_tool_reauthorizes_after_executor_queue[True]",
            "test_native_http2_is_rejected_before_model_headers_or_flow_control_body[False]",
            "test_native_http2_is_rejected_before_model_headers_or_flow_control_body[True]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[unchanged-headers-native]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[unchanged-headers-bootstrap]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[unchanged-body-native]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[unchanged-body-bootstrap]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[authorization-headers-native]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[authorization-headers-bootstrap]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[authorization-body-native]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[authorization-body-bootstrap]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[extra-header-headers-native]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[extra-header-headers-bootstrap]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[extra-header-body-native]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[extra-header-body-bootstrap]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[traceparent-headers-native]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[traceparent-headers-bootstrap]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[traceparent-body-native]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[traceparent-body-bootstrap]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[target-headers-native]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[target-headers-bootstrap]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[target-body-native]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[target-body-bootstrap]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[request-headers-native]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[request-headers-bootstrap]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[request-body-native]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[request-body-bootstrap]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[stream-headers-native]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[stream-headers-bootstrap]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[stream-body-native]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[stream-body-bootstrap]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[injected-authorization-headers-native]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[injected-authorization-headers-bootstrap]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[injected-authorization-body-native]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[injected-authorization-body-bootstrap]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[injected-extra-header-headers-native]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[injected-extra-header-headers-bootstrap]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[injected-extra-header-body-native]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[injected-extra-header-body-bootstrap]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[injected-baggage-headers-native]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[injected-baggage-headers-bootstrap]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[injected-baggage-body-native]",
            "test_native_h1_checks_actual_core_wire_after_retained_trace[injected-baggage-body-bootstrap]",
            "test_native_returns_safe_context_and_cosmos_effect[valid]",
            "test_native_returns_safe_context_and_cosmos_effect[forged]",
            "test_native_returns_safe_context_and_cosmos_effect[stale]",
            "test_native_supervisor_approval_remote_ack_and_one_use[complete-approved]",
            "test_native_supervisor_approval_remote_ack_and_one_use[complete-invalid-human]",
            "test_optional_native_probe_only_proves_reserved_noop[deny]",
            "test_optional_native_probe_only_proves_reserved_noop[allow]",
            "test_materialized_actual_module_closure_and_fail_closed_startup[False]",
            "test_generated_maf_native_constructor_host_and_failed_signature",
            "test_ghcp_native_host_and_actual_hook_schema",
            "test_ghcp_pre_mcp_bridge_refreshes_gateway_not_model_token",
            "test_actual_relay_pool_wait_rechecks_signing_authority[valid-True-False]",
            "test_actual_relay_pool_wait_rechecks_signing_authority[valid-True-True]",
            "test_actual_relay_pool_wait_rechecks_signing_authority[revoke-False-False]",
            "test_actual_relay_pool_wait_rechecks_signing_authority[revoke-True-False]",
            "test_actual_relay_pool_wait_rechecks_signing_authority[revoke-False-True]",
            "test_actual_relay_pool_wait_rechecks_signing_authority[revoke-True-True]",
            "test_actual_relay_pool_wait_rechecks_signing_authority[expire-True-True]",
            "test_actual_relay_reauthorizes_after_tls_handshake_wait[False-True]",
            "test_actual_relay_reauthorizes_after_tls_handshake_wait[True-True]",
            "test_relay_validates_actual_core_bytes_after_retained_trace[False-stream-body]",
            "test_relay_validates_actual_core_bytes_after_retained_trace[False-request-headers]",
            "test_relay_validates_actual_core_bytes_after_retained_trace[False-revoke-body]",
            "test_relay_validates_actual_core_bytes_after_retained_trace[True-none-headers]",
            "test_relay_validates_actual_core_bytes_after_retained_trace[True-authorization-headers]",
            "test_relay_validates_actual_core_bytes_after_retained_trace[True-traceparent-body]",
            "test_actual_relay_rejects_http2_before_mcp_request_frames[False-False]",
            "test_actual_relay_rejects_http2_before_mcp_request_frames[False-True]",
            "test_actual_relay_rejects_http2_before_mcp_request_frames[True-False]",
            "test_actual_relay_rejects_http2_before_mcp_request_frames[True-True]",
            "test_native_instrumented_relay_handshake[none-initialize]",
            "test_native_instrumented_relay_handshake[none-tools/call]",
            "test_native_instrumented_relay_handshake[authorization-tools/call]",
            "test_native_instrumented_relay_handshake[extra-header-initialize]",
            "test_native_instrumented_relay_handshake[baggage-initialize]",
            "test_native_relay_rejects_proxy_connect_before_wire[True]",
            "test_generation_off_is_byte_for_byte_noop",
            "test_bicep_compiles_and_has_separate_scoped_service_identities",
            "test_quality_bind_development_package_cannot_claim_production",
            "test_quality_bound_control_plane_accepts_frozen_approval_scope",
            "test_quality_generation_mid_publish_failure_rolls_back_only_our_writes",
            "test_probe_gateway_native_mcp_to_real_fixture_deny_and_positive",
            "test_probe_real_native_maf_hooks_and_fixture[host-allow]",
            "test_probe_real_native_maf_hooks_and_fixture[host-deny]",
            "test_probe_real_native_maf_hooks_and_fixture[host-unreached]",
            "test_probe_store_sdk_cas_adapter_strong_reads_and_failed_ack",
            "test_probe_late_fixture_is_not_completed_until_actual_await_finishes",
            "test_generated_native_probe_package_is_explicit_and_requires_external_signed_binding",
            "test_collector_actual_native_responses_deny_positive_and_binding_specific",
            "test_collector_actual_copilot_invocations_mcp_gateway_fixture[False]",
            "test_collector_actual_copilot_invocations_mcp_gateway_fixture[True]",
            "test_collector_actual_copilot_invocations_mcp_gateway_fixture[signature]",
            "test_collector_actual_copilot_invocations_mcp_gateway_fixture[self-blessed]",
            "test_collector_actual_copilot_invocations_mcp_gateway_fixture[receipt]",
            "test_collector_actual_copilot_invocations_mcp_gateway_fixture[live-digest]",
            "test_real_gateway_staging_static_gate[bootstrap]",
            "test_real_gateway_staging_static_gate[staged]",
            "test_real_gateway_staging_static_gate[bound]",
            "test_native_package_digest_cannot_be_replaced_by_deployment_digest",
            "test_postdeploy_runs_real_collector_and_retains_original_gaps[False]",
            "test_postdeploy_runs_real_collector_and_retains_original_gaps[True]",
            "test_noop_proof_cannot_certify_business_or_lifecycle_bindings",
        }
        required_cases.update(MCP_REQUIRED_CASES)
        required_cases.update(DEFERRED_REQUIRED_CASES)
        required_cases.update({
            "test_standard_jwt_and_semantic_renewal",
            "test_evidence_required_before_policy_and_automatic_allow",
            "test_renewal_preserves_consent_but_changed_evidence_does_not",
            "test_same_pep_and_native_rego_accept_loan_fixture_claims",
            "test_ghcp_relay_binds_and_hoists_evidence_without_resume_claim",
            "test_authenticated_provider_route_retains_result_and_backend_rejects_correction",
            "test_generator_preserves_signed_evidence_and_portable_verifier",
            "test_real_pep_adversarial_matrix_records_receipts_and_business_observations",
            "test_interrupted_model_conversation_cannot_make_overall_result_green",
        })
        required_cases.add("test_native_probe_permissions_require_an_actual_native_binding")
        if not required_cases <= {case.attrib["name"] for case in cases}:
            raise RuntimeError("required native generation probes did not run")
        run([python, "-c", verification])
        (SCRATCH / "deployment-proof.json").write_text(json.dumps({
            "tests_passed": len(cases), "junit": report.name,
            "packages": {r["distribution"]: r["version"] for r in records},
            "collector_sdk_wheels": sdk_wheels,
            "scope": "generated native hosts, installed portable wheels, HTTP relay, Bicep; no live Azure",
        }, indent=2) + "\n")
    finally:
        shutil.rmtree(staging)


def collector_requirements():
    project = tomllib.loads((ROOT / "skills/threadlight-safe-check/pyproject.toml").read_text())
    return [item for item in project["project"]["dependencies"] if not item.startswith("threadlight-")]


def generated_deployment_fixture():
    # pytest's "current" symlink aliases its numbered fixture; it is not a second artifact.
    base = SCRATCH / "deployment-fixtures"
    fixtures = {path.resolve(strict=True)
                for path in base.glob("test_generated_maf_native*/external-pilot")}
    if len(fixtures) != 1:
        raise RuntimeError("generated external fixture missing or ambiguous")
    fixture = fixtures.pop()
    if not fixture.is_relative_to(base.resolve()):
        raise RuntimeError("generated external fixture outside isolated test artifacts")
    return fixture


def prepare_deployment(pins, *, local_only=False):
    """Host downloads retain working TLS settings; Linux container executes published wheels."""
    (SCRATCH / "deployment-proof.json").unlink(missing_ok=True)
    reference = ROOT / "skills/threadlight-deploy/references/governance"
    output = SCRATCH / "deployment-bicep.json"
    compiler = shutil.which("bicep")
    bicep = [compiler, "build"] if compiler else ["az", "bicep", "build", "--file"]
    if not local_only:
        run([*bicep, reference / "governance.bicep", "--outfile", output])
        run([*bicep, reference / "user-confirmation-approval.bicep",
             "--outfile", SCRATCH / "user-confirmation-approval-bicep.json"])
    deps = tomllib.loads((reference / "pyproject-maf.toml").read_text())["project"]["dependencies"]
    requested = sorted(set(requirements(pins) + gateway_requirements() + [
        item for item in deps if not item.startswith("threadlight-govern-")
    ] + collector_requirements() + [COPILOT_REQUIREMENT]))
    wheelhouse = SCRATCH / DEPLOYMENT_WHEELS
    wheelhouse.mkdir(exist_ok=True)
    marker = wheelhouse / "requirements.json"
    if not marker.exists() or json.loads(marker.read_text()) != requested:
        run([sys.executable, "-m", "pip", "download", "--quiet", "--only-binary=:all:",
             "--platform", "manylinux_2_28_x86_64", "--platform", "manylinux2014_x86_64",
             "--python-version", "3.12", "--implementation", "cp", "--abi", "cp312",
             "--abi", "abi3", "--abi", "none", "--dest", wheelhouse, *requested])
        marker.write_text(json.dumps(requested))
    verify_wheels(wheelhouse, pins)
    opa = SCRATCH / "opa-linux-amd64"
    if not opa.exists():
        url = f"https://github.com/open-policy-agent/opa/releases/download/v{pins['opa']['version']}/opa_linux_amd64_static"
        with urllib.request.urlopen(url, timeout=120) as response:
            opa.write_bytes(response.read())
        opa.chmod(0o755)
    if hashlib.sha256(opa.read_bytes()).hexdigest() != pins["opa"]["linux_amd64_static_sha256"]:
        raise RuntimeError("OPA published checksum mismatch")
    (SCRATCH / "deployment-home").mkdir(exist_ok=True)
    run(["docker", "run", "--rm", "--platform", "linux/amd64",
         "--user", f"{os.getuid()}:{os.getgid()}",
         "-v", f"{ROOT}:/work:ro", "-v", f"{SCRATCH}:/work/.governance-validation",
         "-w", "/work", "-e", "TMPDIR=/work/.governance-validation/tmp",
         "-e", "HOME=/work/.governance-validation/deployment-home",
         "-e", "PYTHONPYCACHEPREFIX=/work/.governance-validation/pycache",
         "-e", "PIP_CACHE_DIR=/work/.governance-validation/pip-cache",
         "-e", f"THREADLIGHT_COPILOT_SDK_LINE={COPILOT_LINE}",
         IMAGE, "python", "scripts/ci/run-governance-pin-tests.py",
         "--local-prepared" if local_only else "--deployment-prepared"])
    if local_only or COPILOT_LINE == "v2":
        return
    fixture = generated_deployment_fixture()
    run([*bicep, fixture / "infra/main.bicep",
         "--outfile", SCRATCH / "deployment-main-bicep.json"])
    proof_dir = SCRATCH / "deployment-isolated-proof"
    proof_dir.mkdir(exist_ok=True)
    run(["docker", "run", "--rm", "--network", "none", "--platform", "linux/amd64",
         "--user", f"{os.getuid()}:{os.getgid()}",
         "-v", f"{fixture / 'src/agent'}:/app:ro",
         "-v", f"{VENV}:/validation:ro",
         "-v", f"{proof_dir}:/proof", "-w", "/app",
         "-e", "PYTHONDONTWRITEBYTECODE=1", "-e", "OTEL_SDK_DISABLED=true",
         IMAGE, "/validation/bin/python", "-B", "-c",
         "from pathlib import Path; import py_compile; "
         "assert not Path('/work').exists(); "
         "[py_compile.compile(str(p), cfile='/proof/compiled.pyc', doraise=True) for p in Path('.').rglob('*.py')]; "
         "import container, runtime, govern_bundle.policy_bundle, govern_control_plane.client; "
         "from skills._shared.governance import validate_governance_contract; "
         "print('Generated agent imports and compiles without catalog filesystem or network')"])
    proof_path = SCRATCH / "deployment-proof.json"
    proof = json.loads(proof_path.read_text())
    proof.update(composed_bicep=True, isolated_fixture_import_and_compile=True)
    proof_path.write_text(json.dumps(proof, indent=2) + "\n")


def runtime(pins):
    if Path(sys.prefix).resolve() != VENV.resolve() or sys.prefix == sys.base_prefix:
        raise RuntimeError("runtime proof requires the isolated validation virtualenv")
    installed = {}
    for requirement in requirements(pins):
        name, expected = requirement.split("==")
        actual = importlib.metadata.version(name)
        if actual != expected:
            raise RuntimeError(f"{name}: expected {expected}, installed {actual}")
        installed[name] = actual
    provenance = SCRATCH / "wheel-provenance.json"
    records = json.loads(provenance.read_text())
    if {r["distribution"]: r["version"] for r in records} != installed:
        raise RuntimeError("published wheel provenance must cover every exact runtime pin")
    for record in records:
        wheel_path = SCRATCH / "wheels" / record["filename"]
        if hashlib.sha256(wheel_path.read_bytes()).hexdigest() != record["sha256"]:
            raise RuntimeError("wheel artifact changed after provenance verification")
        distribution = importlib.metadata.distribution(record["distribution"])
        with zipfile.ZipFile(wheel_path) as archive:
            for name in archive.namelist():
                if name.endswith((".py", ".so")) and ".data/" not in name:
                    if distribution.locate_file(name).read_bytes() != archive.read(name):
                        raise RuntimeError(f"installed runtime differs from published wheel: {name}")
    wheel = importlib.metadata.distribution(pins["acs"]["distribution"]).read_text("WHEEL")
    if "manylinux" not in wheel or "x86_64" not in wheel:
        raise RuntimeError("ACS proof requires the published Linux amd64 wheel")
    run([sys.executable, "-m", "pip", "check"])
    opa = SCRATCH / "opa-linux-amd64"
    expected = pins["opa"]["linux_amd64_static_sha256"]
    if not opa.exists():
        url = (f"https://github.com/open-policy-agent/opa/releases/download/"
               f"v{pins['opa']['version']}/opa_linux_amd64_static")
        with urllib.request.urlopen(url, timeout=120) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != expected:
            raise RuntimeError("OPA release checksum mismatch")
        opa.write_bytes(data)
        opa.chmod(0o755)
    if opa.is_symlink() or hashlib.sha256(opa.read_bytes()).hexdigest() != expected:
        raise RuntimeError("OPA binary does not match shared exact SHA256")
    info = subprocess.check_output([str(opa), "version"], text=True)
    if f"Version: {pins['opa']['version']}\n" not in info:
        raise RuntimeError("OPA version mismatch")
    report = SCRATCH / f"runtime-{uuid.uuid4().hex}.xml"
    env = {**os.environ, "THREADLIGHT_GOVERNANCE_RUNTIME": "1", "ACS_OPA_PATH": str(opa)}
    env.pop("PYTEST_ADDOPTS", None)
    from governance_ctk import BASE
    results = BASE / "results"
    if results.exists():
        for path in results.glob("AH-CTK-*.json"):
            path.unlink()
    (BASE / "undeclared-capabilities.json").unlink(missing_ok=True)
    run([
        sys.executable, "-m", "pytest", "skills/threadlight-govern/tests/test_policy_bundle.py",
        "skills/threadlight-govern/tests/test_runtime_provider.py",
        "skills/threadlight-govern/tests/test_bootstrap_transport.py",
        "skills/threadlight-govern/tests/test_agent_hooks_ctk.py",
        "-p", "no:agent_hooks_ctk",
        "-m", "governance_runtime", "-q", f"--junitxml={report}",
        "-o", f"cache_dir={SCRATCH / 'pytest-cache'}",
    ], env=env)
    count = verify_junit(report)
    vector_results = [json.loads(path.read_text()) for path in sorted(results.glob("AH-CTK-*.json"))]
    if len(vector_results) != 47 or any(r["status"] != "pass" for r in vector_results):
        raise RuntimeError("declared CTK vectors missing or failed")
    optional = json.loads((BASE / "undeclared-capabilities.json").read_text())
    if len(optional) != 4 or any(r["status"] != "skip" or not r["detail"] for r in optional):
        raise RuntimeError("undeclared incremental capability report missing")
    # Recheck exact execution bytes after CTK activation, not just before pytest.
    for record in records:
        with zipfile.ZipFile(SCRATCH / "wheels" / record["filename"]) as archive:
            distribution = importlib.metadata.distribution(record["distribution"])
            for name in archive.namelist():
                if name.endswith((".py", ".so")) and ".data/" not in name:
                    if distribution.locate_file(name).read_bytes() != archive.read(name):
                        raise RuntimeError(f"runtime changed during conformance tests: {name}")
    gateway_proof = gateway_runtime(pins)
    proof = {
        "packages": installed, "opa_version": pins["opa"]["version"], "opa_sha256": expected,
        "runtime_tests_passed": count, "junit": report.name,
        "gateway": gateway_proof,
        "scope": "local native ACS/OPA + MAF enforcement; synthetic model/tools, no Azure calls",
        "ctk": {"declared_passed": len(vector_results), "declared_failed": 0,
                "tool_seam_host_error": "terminate", "undeclared": optional,
                "source_provenance": json.loads((BASE / "source-provenance.json").read_text()),
                "build_provenance": json.loads((BASE / "build-provenance.json").read_text())},
    }
    (SCRATCH / "runtime-proof.json").write_text(json.dumps(proof, indent=2) + "\n")
    print(f"Runtime controls: {count}; CTK: 47 passed, 0 failed; "
          "4 undeclared incremental-output vectors separately reported.")
    print("GOVERNANCE_RUNTIME_CONTRACT=PASS")


def main():
    SCRATCH.mkdir(exist_ok=True)
    if sys.argv[1:] in (["--mcp-prepared"], ["--deferred-prepared"]):
        sys.path.insert(0, str(ROOT))
        mcp_prepared(deferred=sys.argv[1] == "--deferred-prepared")
        return
    (SCRATCH / "runtime-proof.json").unlink(missing_ok=True)
    for child in ("tmp", "pip-cache", "runtime-home"):
        (SCRATCH / child).mkdir(exist_ok=True)
    os.environ.update(
        TMPDIR=str(SCRATCH / "tmp"), PIP_CACHE_DIR=str(SCRATCH / "pip-cache"),
        PYTHONPYCACHEPREFIX=str(SCRATCH / "pycache"), PYTHONNOUSERSITE="1",
    )
    os.environ.pop("PYTHONPATH", None)
    pins = json.loads(PIN_FILE.read_text())
    if sys.argv[1:] == ["--native-local"]:
        native_local_runtime()
        return
    if sys.argv[1:] == ["--prepare-local"]:
        prepare_deployment(pins, local_only=True)
        return
    if sys.argv[1:] == ["--local-prepared"]:
        deployment_runtime(pins, local_only=True)
        return
    if sys.argv[1:] == ["--deployment"]:
        prepare_deployment(pins)
        return
    if sys.argv[1:] == ["--deployment-prepared"]:
        deployment_runtime(pins)
        return
    if sys.argv[1:] == ["--gateway-prepared"]:
        gateway_runtime(pins)
        return
    if sys.argv[1:] == ["--runtime"]:
        runtime(pins)
        return
    if sys.argv[1:] != ["--prepared"]:
        from governance_ctk import build
        build()
        # Fetch published target wheels on the host; container networking may
        # not have the host's working TLS/proxy configuration. No source builds.
        wheelhouse = SCRATCH / "wheels"
        wheelhouse.mkdir(exist_ok=True)
        marker = wheelhouse / "requirements.json"
        requested = requirements(pins) + runtime_companions() + ["pytest", "jsonschema[format]"]
        if not marker.exists() or json.loads(marker.read_text()) != requested:
            run([
                sys.executable, "-m", "pip", "download", "--quiet", "--only-binary=:all:",
                "--platform", "manylinux_2_28_x86_64", "--platform", "manylinux2014_x86_64",
                "--python-version", "3.12", "--implementation", "cp", "--abi", "cp312",
                "--abi", "abi3", "--abi", "none", "--dest", wheelhouse, *requested,
            ])
            marker.write_text(json.dumps(requested))
        verify_wheels(wheelhouse, pins)
        gateway_wheels = SCRATCH / "gateway-wheels"
        gateway_wheels.mkdir(exist_ok=True)
        marker = gateway_wheels / "requirements.json"
        requested = gateway_requirements()
        if not marker.exists() or json.loads(marker.read_text()) != requested:
            run([
                sys.executable, "-m", "pip", "download", "--quiet", "--only-binary=:all:",
                "--platform", "manylinux_2_28_x86_64", "--platform", "manylinux2014_x86_64",
                "--python-version", "3.12", "--implementation", "cp", "--abi", "cp312",
                "--abi", "abi3", "--abi", "none", "--dest", gateway_wheels, *requested,
            ])
            marker.write_text(json.dumps(requested))
        opa = SCRATCH / "opa-linux-amd64"
        if not opa.exists():
            url = (f"https://github.com/open-policy-agent/opa/releases/download/"
                   f"v{pins['opa']['version']}/opa_linux_amd64_static")
            with urllib.request.urlopen(url, timeout=120) as response:
                data = response.read()
            if hashlib.sha256(data).hexdigest() != pins["opa"]["linux_amd64_static_sha256"]:
                raise RuntimeError("OPA release checksum mismatch")
            opa.write_bytes(data)
            opa.chmod(0o755)
        # Read-only source plus a dedicated writable artifact mount.
        run([
            "docker", "run", "--rm", "--platform", "linux/amd64",
            "--user", f"{os.getuid()}:{os.getgid()}",
            "--mount", f"type=bind,source={ROOT},target=/workspace,readonly",
            "--mount", f"type=bind,source={SCRATCH},target=/workspace/.governance-validation",
            "-w", "/workspace", "-e", "HOME=/workspace/.governance-validation/runtime-home", IMAGE,
            "python", "scripts/ci/run-governance-pin-tests.py", "--prepared",
        ])
        return
    python = VENV / "bin/python"
    if not python.exists():
        venv.EnvBuilder(with_pip=True).create(VENV)
    probe = (
        "import importlib.metadata as m; import pytest, jsonschema, yaml; "
        "assert 'date-time' in jsonschema.FormatChecker().checkers; "
        f"pins={requirements(pins)!r}; "
        "assert all(m.version(p.split('==')[0]) == p.split('==')[1] for p in pins)"
    )
    result = subprocess.run([str(python), "-c", probe], cwd=ROOT)
    wheelhouse = SCRATCH / "wheels"
    wheelhouse.mkdir(exist_ok=True)
    marker = wheelhouse / "requirements.json"
    requested = requirements(pins) + runtime_companions() + ["pytest", "jsonschema[format]"]
    if not marker.exists() or json.loads(marker.read_text()) != requested:
        run([python, "-m", "pip", "download", "--quiet", "--only-binary=:all:",
             "--dest", wheelhouse, *requested])
        marker.write_text(json.dumps(requested))
    verify_wheels(wheelhouse, pins)
    if result.returncode:
        # Only after missing/mismatched dependencies; never install globally or build source.
        run([python, "-m", "pip", "install", "--quiet", "--only-binary=:all:",
             "--no-index", "--find-links", wheelhouse,
             *requirements(pins), *runtime_companions(), "pytest", "jsonschema[format]"])
    prepare_service_runtime(python)
    run([python, __file__, "--runtime"])


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"GOVERNANCE_RUNTIME_CONTRACT=FAIL: {exc}", file=sys.stderr)
        raise SystemExit(1)
