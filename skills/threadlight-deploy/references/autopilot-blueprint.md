# Foundry autopilot blueprint (preview): deploy step

Read this only when SPEC § 11e sets `autopilot_publish: blueprint` with the
user opt-in of [`foundry-only-agents.md`](../../_shared/foundry-only-agents.md)
item 2e. The identity model, governance, human-in-the-loop and reviewer evidence
live in [`foundry-autopilot.md`](../../_shared/foundry-autopilot.md); this page
covers only what `threadlight-deploy` produces and what stays for a tenant.

## What runs offline

| Step | Command | Proves |
| --- | --- | --- |
| Resolve the opt-in | `python skills/_shared/agent_type_policy.py --spec specs/SPEC.md --autopilot-json` | `autopilot_publish: blueprint` only with user provenance, preview acknowledged, a hosted agent and no disqualifier; lists pending prerequisites |
| Generate | `python skills/threadlight-deploy/scripts/generate_only.py --project <pilot>` | writes `autopilot/publish-request.json`, `autopilot/README.md`, a deferred-steps row and a `tests/postdeploy-manifest.json` gap; an agent-written opt-in writes nothing and logs `autopilot_publish ignored` |
| Build only | `python skills/threadlight-deploy/scripts/autopilot_publish.py --spec specs/SPEC.md --manifest specs/manifest.json --out autopilot/publish-request.json` | the body from SPEC `autopilot_publish_details` (display name defaults to the manifest name, `appVersion` 1.0.0, `canRespondWithoutMention` false) |
| Check | `python skills/threadlight-deploy/scripts/autopilot_publish.py --check autopilot/publish-request.json` | `publishAsAutopilot: true`, `publishScope: Tenant`, `appVersion` of digits and periods not starting with 0, only documented fields, https URLs with a host, no secret-like values (metadata is visible to users); generation fails on any problem and a withdrawn opt-in removes the generated `autopilot/` files |

These are offline document checks. They are not evidence that the blueprint was
published, approved or hired.

## What needs a Frontier tenant (Documented, [quickstart](https://learn.microsoft.com/azure/foundry/agents/how-to/agent-365))

1. **Create the agent version as a digital worker.** The identity is set at
   creation: `digital_worker_type: m365`
   ([SDK reference](https://learn.microsoft.com/javascript/api/@azure/ai-projects/agentscreateversionoptionalparams)).
   The official sample also declares `activity_protocol` 2.0.0 and an
   `agent_endpoint` with the `activity` protocol and `BotServiceRbac`.
2. **Close the runtime gap.** The generated GHCP container serves Invocations
   by default, which has no documented Teams or Microsoft 365 path. Add the
   native Activity adapter (`azure-ai-agentserver-activity`), or generate with
   `--protocol responses` (it adds `/responses`) and verify the Responses
   channel path in the tenant: autopilot publishing of a Responses hosted agent
   is not documented.
3. **Publish.** `POST {project_endpoint}/agents/<agent>/microsoft365/publish?api-version=2025-11-15-preview`
   with a token for `https://ai.azure.com` (role: Foundry User at project scope)
   and `autopilot/publish-request.json`. `version already exists` means the
   store holds this or a higher `appVersion`: raise it. Ship new behaviour as a
   new agent version; republishing uses the higher of `appVersion` and the next
   version.
4. **Approve.** A Global Administrator or AI Administrator in the Microsoft 365
   admin center: hiring scope (None, All users, specific users or groups),
   policy template, admin consent, publish. Reader roles cannot approve.
5. **Hire.** Someone in the hiring scope creates an instance from Teams or
   Microsoft Copilot (*Agents for your team*); it consumes one Frontier seat and
   the creator becomes its manager. Creation is asynchronous.
6. **Clean up.** `azd down` removes Azure resources, not hired instances: retire
   or delete the blueprint with the tenant administrator (delete is irreversible).

No Azure resource, publish call or tenant change is made by this skill without
the user's authorization for that tenant.
