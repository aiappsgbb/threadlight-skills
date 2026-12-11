# Foundry autopilots (preview) in Threadlight

An **autopilot** is a Foundry hosted agent published as a **blueprint**; every
instance a team hires from it gets its own Entra agent identity **and** its own
Entra **agent user account**, and acts as itself in Microsoft 365. Threadlight
treats it as a publishing overlay on its hosted agent, never as a default:
[`foundry-only-agents.md`](foundry-only-agents.md) item 2e sets the opt-in rule,
and [`runtime-policy.json`](../threadlight-design/references/runtime-policy.json)
(`autopilot_*`) holds the machine-checked fit, prerequisites and publish API.

Labels used below: **Documented** = official Microsoft Learn or SDK reference,
fetched 10 Dec 2026; **Sample** = the official
[`foundry-autopilot-agent`](https://github.com/microsoft-foundry/foundry-samples/tree/main/samples/python/foundry-autopilot-agent)
sample only; **Threadlight** = house policy; **Not documented** (non documentato) =
no official source, never filled by inference.

Sources:
[autopilot overview](https://learn.microsoft.com/azure/foundry/agents/concepts/autopilot-overview),
[quickstart](https://learn.microsoft.com/azure/foundry/agents/how-to/agent-365),
[lifecycle](https://learn.microsoft.com/azure/foundry/agents/concepts/autopilot-lifecycle),
[Agent 365 integration](https://learn.microsoft.com/azure/foundry/agents/concepts/agent-365-integration),
[native Activity](https://learn.microsoft.com/azure/foundry/agents/concepts/native-activity-adapter),
[token service](https://learn.microsoft.com/azure/foundry/agents/concepts/hosted-agent-token-service#blueprint-exchange-for-autopilot-agents),
[`digitalWorkerType`](https://learn.microsoft.com/javascript/api/@azure/ai-projects/agentscreateversionoptionalparams).

## When it fits (qualify and design)

| Agent kind (Documented) | Identity | Use when |
| --- | --- | --- |
| Assistive | agent identity with signed-in user context | it acts on behalf of one user, within that user's permissions |
| Background service | agent identity, app-only | it runs on its own (event, schedule) but takes no Microsoft 365 actions |
| Autopilot | agent identity + agent user account | it must act as itself in Microsoft 365: group chats, mail, calendar, with no signed-in user |

Only the third needs an autopilot. Patterns (Documented): **group** (works for a
team), **company-wide** (one central instance per business process),
**personal** (one person's isolated instance). Record the answers in
`autopilot_fit` (SPEC § 11e) or in the qualify profile; `agent_type_policy.py
--autopilot-verdict-md` renders the verdict. A `fit` verdict is never an opt-in.

Tenant prerequisites (Documented, quickstart): Frontier preview enrollment and
the Agent 365 terms; at least one Microsoft 365 Copilot or Agent 365 licence; a
Microsoft Agent 365 Frontier licence per instance (eligible tenants get a
25-seat preview subscription, each instance consumes one); a Global
Administrator or AI Administrator to approve. Seat pricing after the preview:
not documented. Unknown prerequisites keep the blueprint not tenant-ready
without refusing the design (Threadlight).

## Identity model

- **Documented:** every Foundry agent has an agent identity (a service
  principal). An autopilot instance also has an agent user account (a user
  object with mailbox, Teams presence, organisation-chart place and manager).
  For an autopilot the agent identity secures the infrastructure; the agent
  user account acts in Microsoft 365.
- **Documented:** the identity is set when the agent is created, not when it is
  published: the create-version request carries `digital_worker_type: m365`
  (Preview; "previously known as autopilot"). Only hosted agents support
  autopilot publishing; prompt agents do not.
- **Documented:** to act as the agent user, the hosted runtime obtains a
  blueprint exchange token bound to the current instance's agent identity from
  the hosted agent token service; general hosted agents do not need it.

## Runtime path

- **Documented:** Microsoft 365 messages reach a hosted agent through **native
  Activity** (the `azure-ai-agentserver-activity` adapter with Microsoft 365
  Agents SDK handlers) or through **Responses with channel translation**.
  Invocations has no documented Teams or Microsoft 365 channel path, so the
  GHCP default (Invocations) is refused by `channel-path-not-documented`.
- **Sample:** the only documented end-to-end autopilot path is the official
  sample: a hosted agent version with `container_protocol_versions`
  `activity_protocol` 2.0.0, an `agent_endpoint` with the `activity` protocol and
  `BotServiceRbac` authorization, `digital_worker_type: m365`, the Microsoft 365
  Agents SDK and the Agent 365 SDK.
- **Not documented (non documentato):** whether a Threadlight MAF (Responses) or
  GHCP Copilot SDK (Invocations) hosted agent can be published as an autopilot
  blueprint as it is. `channel_path: responses-channel` resolves with a "not
  documented" advisory; treat it as unverified until it is published and hired
  in a Frontier tenant. Threadlight generates neither the Activity adapter nor
  the Agent 365 SDK wiring; the native Activity handler can still call the
  agent's model and tools (Documented: the channel path is independent of the
  model API).

## Governance

What changes with an agent user account, and what Threadlight governance still owns:

- **Documented:** consent governs the token (what kinds of calls are ever
  allowed); group memberships and roles govern the account (what data those
  calls reach). Admin consent grants no team's data. Every widened scope
  re-enters the consent gate. Tools are not access: a SharePoint tool grants no
  SharePoint site.
- **Documented:** publishing declares two ceilings, who can hire and the widest
  access any manager can grant; each manager onboards an instance (audience,
  listening scope, messaging scope, access, source of truth) up to the ceiling.
- **Documented:** blocking is asymmetric. Anyone close to the work can block an
  instance; only a tenant administrator can start it again. The developer can
  block the blueprint but cannot unblock it. Blocking the blueprint stops every
  instance. Offboarding an instance and deleting a blueprint are irreversible;
  retiring stops new hires only.
- **Threadlight:** actions are attributed to the agent user, not to whoever
  asked in the chat, so the ACS policy, approval and audit must key on the
  instance identity and the requesting person separately. Consequential
  Microsoft 365 writes (send mail, post, edit documents) go through a governed
  MCP tool with approval (`m365_write_seam: governed-mcp`), never a direct call
  from agent code. The blueprint carries one policy for every instance: a
  defect is systemic, so the kill switch is the blueprint block, and the
  incident runbook names who holds it.

## Human in the loop

- **Documented:** a manager answers for each instance and alone coaches it;
  teammates assign routines; objective corrections from anyone update its
  grounding. The developer can iterate on a development instance without
  re-entering tenant approval.
- **Threadlight:** an approval request from an autopilot goes to a named
  approver (the manager or a role from the SPEC), never "whoever is in the chat";
  group chats can include people who may not see the data. The authenticated
  one-use approval rules of `threadlight-hitl-patterns` and `threadlight-govern`
  apply unchanged; how Teams approval cards bind to an instance identity is not
  documented and stays unverified until tested.

## Evidence a reviewer should expect

Offline (this repository can check it):

1. SPEC § 11e with `autopilot_publish: blueprint`, the user opt-in, `preview_acknowledged: true` and an `autopilot_fit` record whose verdict is `fit`.
2. `autopilot/publish-request.json` from `threadlight-deploy`, passing `python skills/threadlight-deploy/scripts/autopilot_publish.py --check` (`publishAsAutopilot: true`, `publishScope: Tenant`, `appVersion`, https URLs, no secrets in display fields).
3. The governed MCP binding for every consequential Microsoft 365 write and the named approver.

Live (needs a Frontier tenant; never inferred from the offline checks):

1. The agent version created with `digital_worker_type: m365` and its blueprint client ID.
2. The publish response, the request in the Microsoft 365 admin center, and the approval record (approver role, hiring scope, policy template, consented scopes).
3. One hired instance (manager, alias), its onboarding settings, and one Teams exchange attributed to the agent user.
4. A blueprint or instance block test and its unblock by a tenant administrator.
5. Foundry traces filtered by version and instance, and the Full Foundry package of the hosted agent itself.
