---
kind: repo-edit
summary: Declare the pricing plan (PAYG / PTU / mixed) in the SPEC
target_file: specs/SPEC.md
edit_type: insert
---

## Target file

`specs/SPEC.md` (the design template's SPEC). In the template, § 10 is
"Trigger & Run Model" and the cost model is § 14 Value Model; the pricing plan
is the deployment type on the § 7b `Capacity (TPM)` line.

## Edit type

`insert` — fill the § 7b `Capacity (TPM)` line (or add a `pricing_plan:` line); older SPECs may instead carry a `## 10 Cost` section.

## Edit recipe

1. Locate the SPEC file (commonly `specs/SPEC.md`).
2. In § 7b, replace the template's `e.g.` text with the chosen deployment type,
   for example `- **Capacity (TPM)**: \`300K\` GlobalStandard per model deployment`.
   `GlobalStandard` / `DataZoneStandard` / `Standard` are pay-per-token (PAYG);
   `GlobalProvisioned` / `DataZoneProvisioned` / `ProvisionedManaged` are PTU
   (https://learn.microsoft.com/azure/foundry/foundry-models/concepts/deployment-types).
   Keep budget and baseline in § 14 Value Model.
3. For a SPEC that does not follow the template, a cost section such as the one
   below also satisfies COST-001:

```markdown
## § 10 — Cost & Capacity Planning

### Pricing plan

Select one:
- **PAYG (Pay-As-You-Go):** Consumption-based, no commitment. Suitable for variable or low-volume workloads.
- **PTU (Provisioned Throughput Units):** Fixed capacity reservation. Suitable for predictable, sustained workloads (≥ 60% of capacity utilization).
- **Mixed:** Baseline PTU + PAYG overflow. Suitable for predictable baseline + bursty peaks.

**Selected plan:** <PAYG | PTU | Mixed>

### Capacity (if PTU or Mixed)

| Region | Model | PTU count | Notes |
|--------|-------|-----------|-------|
| <region> | <model, e.g., gpt-4o> | <N> | <e.g., baseline + 20% headroom> |

### Fallback for overflow (if PTU)

If PTU capacity is exceeded: <switch to PAYG | reject request | queue and retry>

### Budget threshold

- **Monthly budget cap:** EUR <amount> (or equivalent in local currency)
- **Alert threshold:** Fires at 80% utilization
- **Owner:** <team or email>

### Cost projection

- **Estimated monthly cost (baseline):** EUR <amount>
- **Peak-case cost (150% load):** EUR <amount>
- **Projection source:** <e.g., paygo-ptu-cost-analyzer, manual load testing>
```

4. Fill in:
   - The chosen plan (PAYG, PTU, or Mixed)
   - PTU capacity per region (if applicable)
   - Budget cap in local currency
   - Estimated costs based on load testing or the `paygo-ptu-cost-analyzer` skill

## Verification

Re-run threadlight: `python3 scripts/production_ready.py --target-rg <RG> --target-sub <SUB>`.

COST-001 should flip from `fail` to `pass` once:
- the § 7b `Capacity (TPM)` line names a deployment type (not the `e.g.` placeholder), or
- a `pricing_plan:` / `Selected plan:` line, or a `## 10 Cost` / `## 10 Pricing` section, declares PAYG, PTU or mixed.
