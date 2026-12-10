# Sibling-skill invocation map

When threadlight's apply-plan emits `kind: sibling-skill` for a finding, the
agent should consult this table to learn (a) which sibling skill to invoke (official `azure@azure-skills` first, then
Threadlight-owned, then a labelled GBB pattern skill from awesome-gbb),
(b) the input contract that skill expects, and (c) which threadlight finding
the invocation is expected to flip green.

## Currently mapped (v0.4.0)

| Finding ID | Sibling skill (source) | Input contract | Notes |
| --- | --- | --- | --- |
| AOPS-001 | `foundry-agentops` (awesome-gbb, GBB pattern) | opted-in agent root, current binding and owner-approved runtime scope | Merged consumable-main pin `2db28d1f52bf288f2d0fd40b7c8beb913ceeee09`; native `0.14.0`. Re-run `threadlight-agentops` and canonical domains; not certification or a tagged-release claim. |
| NET-501 | `threadlight-citadel-spoke` (Threadlight-owned) | `spoke_subscription_id`, `spoke_resource_group`, `hub_subscription_id`, `hub_apim_resource_id`, `access_contract_product` | Hub coordinates may need user confirmation if not in framing. |
| NET-502 | `threadlight-citadel-spoke` (Threadlight-owned) | (same as NET-501) | Same skill handles reachability — single invocation closes both. |
| IAM-101 | `microsoft-foundry` (official; RBAC guidance, no automated audit) | `subscription_id`, `resource_group`, `target_principal_types` | The official skill gives RBAC guidance, not an automated audit. Optional aid: `foundry-rbac-audit` *(residual GBB pattern, not a Threadlight dependency)*. Stays `kind: manual`. |
| MDL-010 | `foundry-iq` (official, `foundry-iq-skills@azure-skills`) | `subscription_id`, `resource_group`, `private_endpoint_required: true` | Existing skill — confirm version ≥ 0.3.0. |
| MDL-011 | `threadlight-deploy/references/hosted-agent/maf` (Threadlight-owned) | `subscription_id`, `resource_group`, `retention_days` (from framing) | Thread retention policy. |
| OBS-106 | `azure-diagnostics` (official) | `subscription_id`, `resource_group`, `target_resource_types` | The official skill diagnoses but does not emit this baseline. Optional aid: `azure-resource-diagnostics` *(residual GBB pattern, not a Threadlight dependency)*. Stays `kind: manual`. |
| REL-009 | `threadlight-deploy/references/hosted-agent/maf` long-running mode (Threadlight-owned) | agent caller code | Vendor `long_running_client.py`; inventory only. |
| REL-010 | `threadlight-deploy/references/hosted-agent/maf` long-running mode (Threadlight-owned) | `src/agent/container.py` | Or label the agent "background only, not crash-resilient". |
| REL-011 | `threadlight-deploy/references/hosted-agent/maf` long-running mode (Threadlight-owned) | `src/agent/container.py` | Prove offline with `threadlight-local-test` crash harness (local evidence). |
| REL-012 | `threadlight-governed-actions` (Threadlight-owned) | governed tools, phase ids | § Recovered handlers: `recovery_scope` reuses operation ids. |
| REL-007 | `azure-backup-readiness` *(residual GBB pattern, not a Microsoft product skill or a Threadlight dependency)* | `subscription_id`, `resource_group`, `protected_item_types` | Optional aid for the manual restore drill. Stays `kind: manual`. |
| SRE-104 | `azure-monitor-alert-baseline` *(residual GBB pattern, not a Microsoft product skill or a Threadlight dependency)* | `subscription_id`, `resource_group`, `alert_baseline_kind` | Optional aid for the manual alert baseline. Stays `kind: manual`. |
| SAFE-101 | `threadlight-redteam` | `target` (repo root); re-runs adversarial scan after policy hardening via `threadlight-govern` | Jailbreak attack-success-rate above threshold — harden prompt shields + content filter, then re-scan. |
| SAFE-102 | `threadlight-redteam` | `target` (repo root); re-runs adversarial scan after tool-authorization hardening via `threadlight-govern` | Prompt-injection (direct/XPIA) ASR above threshold — enable indirect-attack shield + HITL gate, then re-scan. |
| SAFE-103 | `threadlight-redteam` | `target` (repo root); re-runs adversarial scan after egress hardening via `threadlight-govern` | Data/prompt exfiltration ASR above threshold — deny egress sinks + block external PII, then re-scan. |
| INT-001 | `threadlight-connect` | `target` (repo root); re-runs contract conformance and re-emits `specs/connect-manifest.json` | Real integration tool contract conformance — fix schema drift, then re-verify. |
| INT-002 | `threadlight-connect` | `target` (repo root); `--apply` advances `integration_state` to `real-verified` and re-points `mcp-config.json` | Runtime endpoint still mock — complete the mock→real swap; safe-check G9.7 confirms. |
| INT-003 | `threadlight-connect` | `target` (repo root); captures OBO user-scoped identity evidence into `specs/connect-manifest.json` | Real integration OBO user-scoped identity evidence — capture the on-behalf-of proof, then re-emit. |
| INT-004 | `threadlight-connect` | `target` (repo root); revalidates required roles vs the current agent identity into `specs/connect-manifest.json` | Real integration required-role revalidation vs the current identity — revalidate the grant, then re-emit. |
| GRD-001 | `threadlight-ground` | `target` (repo root); re-captures ACL probes and re-emits `specs/ground-manifest.json` | Knowledge-source ACL enforcement over protected sources. |
| GRD-002 | `threadlight-ground` | `target` (repo root); re-captures citation evidence | Citations grounded in retrieved context. |
| GRD-003 | `threadlight-ground` | `target` (repo root); re-captures refusal probes | Refusal behaviour on unsupported queries. |
| GRD-004 | `threadlight-ground` | `target` (repo root); refreshes sources + baseline reference | Knowledge-source freshness and coverage. |
| GRD-005 | `threadlight-ground` | `target` (repo root); re-declares source `enrichments`/`audience` and re-emits `specs/ground-manifest.json` | Derived artifacts (entity/topic graphs) on ACL-protected sources. |
| LOAD-001 | `threadlight-loadtest` | `--spec specs/SPEC.md --out specs/load-manifest.json`; retarget non-production endpoint | Production-safety guard on load runs. |
| LOAD-002 | `threadlight-loadtest` | (same) | Projected load within budget ceiling. |
| LOAD-003 | `threadlight-loadtest` | (same); declare `slo` thresholds + collect samples | SLO (p95 latency / error rate) under load. |
| UPG-001 | `threadlight-upgrade` | `--project . --out specs/upgrade-manifest.json` | Model/dependency compatibility matrix currency. |
| UPG-002 | `threadlight-upgrade` | (same) | Preview / runtime-policy expiry drift. |
| UPG-003 | `threadlight-upgrade` | (same); restore official version source | Upgrade candidate verification against official source. |

## Residual GBB pattern skills (recipes stay `kind: manual`)

Rows marked *(residual ...)* name an awesome-gbb skill that exists but is a
**residual** GBB pattern under `skills/_shared/skill-dependencies.json`:
optional, not a Threadlight dependency. Their recipes MUST declare
`kind: manual`; the operator may use the skill as an aid for the manual
procedure. A recipe flips to `kind: sibling-skill`
(`references/runbooks/sibling-skill-flip-protocol.md`) only when an official
`azure@azure-skills` skill covers the check, or the capability is ported into
threadlight-skills as a Threadlight-owned skill or reference.

## Invocation contract for the agent

When the agent sees `kind: sibling-skill` in `apply-plan.json`:

1. Open the recipe markdown at `references/remediation-recipes/{ID}.md`.
2. Read the `## Edit recipe` section — it contains a JSON block with the
   exact inputs to pass.
3. Substitute placeholders that reference `framing.*` from the framing file
   that produced the apply-plan (path is recorded in `apply-plan.json` under
   `framing_path`).
4. Invoke the sibling skill via the Skill tool.
5. After the sibling skill completes, re-run threadlight (assessor-only,
   no `--scaffold-cicd`) to confirm the finding flipped to `pass`.
6. If still `fail`, do NOT loop — report the partial state to the operator.

## When a sibling skill is missing or fails

- **Skill not installed:** the agent surfaces a prompt to the operator asking
  whether to install it (links to its awesome-gbb tile) or fall back to the
  recipe's manual instructions.
- **Skill fails mid-run:** the agent marks the apply-plan item as
  `status: sibling-skill-failed`, records the error, and continues with the
  rest of the apply-plan. No automatic retry.
