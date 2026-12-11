
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { execFileSync } = require('node:child_process');

// A Foundry autopilot (preview) is a hosted agent published as a blueprint whose
// hired instances get their own Entra agent user account and act as themselves in
// Microsoft 365. Threadlight treats it like the other previews: only on the
// user's explicit, preview-acknowledged opt-in, never on the agent's initiative.
// https://learn.microsoft.com/azure/foundry/agents/concepts/autopilot-overview
// https://learn.microsoft.com/azure/foundry/agents/how-to/agent-365

const root = path.resolve(__dirname, '../..');
const read = (file) => fs.readFileSync(path.join(root, file), 'utf8');
const collapse = (text) => text.replace(/\n>\s?/g, ' ').replace(/\s+/g, ' ');
const canonicalPath = 'skills/_shared/foundry-only-agents.md';
const autopilotPath = 'skills/_shared/foundry-autopilot.md';
const policyPath = 'skills/threadlight-design/references/runtime-policy.json';
const MARKER = '<!-- threadlight:foundry-only-agents -->';
const ruleSkills = [
  'threadlight-deploy', 'threadlight-auto', 'threadlight-design',
  'threadlight-qualify', 'threadlight-workspace-ui', 'threadlight-local-test',
];

const AUTOPILOT_OPT_IN = /`autopilot_publish: blueprint`[^.]{0,200}`autopilot_opt_in_source: user`/i;
const AGENT_WRITTEN = /agent[- ]written `autopilot_publish`[^.]{0,80}not an opt-in/i;
const NEVER_OWN = /never (pick|offer|choose|publish)s? (an |a )?(Foundry )?autopilot[^.]{0,80}own initiative/i;
const DISQUALIFIERS = [
  'not-acting-as-itself-in-m365',
  'pattern-unknown',
  'channel-path-not-documented',
  'm365-write-without-governed-seam',
  'manager-not-named',
];
const PREREQUISITES = [
  'frontier-enrolled',
  'agent365-terms-accepted',
  'copilot-or-agent365-license',
  'frontier-seat-available',
  'tenant-admin-approver',
];

const shortBlock = () => {
  const rule = read(canonicalPath);
  const start = rule.indexOf('```markdown\n' + MARKER);
  const body = rule.slice(start + '```markdown\n'.length);
  return body.slice(0, body.indexOf('\n```'));
};

const FIT_OK = `autopilot_fit:
  acts_as_itself_in_m365: true
  pattern: group
  channel_path: native-activity
  m365_write_seam: governed-mcp
  manager_named: true
  frontier_enrolled: true
  agent365_terms_accepted: true
  m365_copilot_or_agent365_license: true
  frontier_seat_available: true
  tenant_admin_approver: ai-administrator
`;
const OPT_IN_OK = `agent_type: hosted
autopilot_publish: blueprint
autopilot_opt_in_source: user
autopilot_opt_in_evidence: "User: the release coordinator must work in our Teams group chat as its own member (preview accepted)"
preview_acknowledged: true
${FIT_OK}`;

const runPolicy = (yaml, flag) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'autopilot-spec-'));
  const spec = path.join(dir, 'SPEC.md');
  fs.writeFileSync(spec, `# SPEC\n\n## 11e. Workflow Model\n\n\`\`\`yaml\n${yaml}workflow_model: agent\n\`\`\`\n`);
  try {
    const out = execFileSync('python3', ['skills/_shared/agent_type_policy.py', '--spec', spec, flag],
      { cwd: root, encoding: 'utf8' });
    return flag.endsWith('json') ? JSON.parse(out) : out;
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
};
const resolve = (yaml) => runPolicy(yaml, '--autopilot-json');

test('canonical rule allows an autopilot blueprint only on an explicit, preview-acknowledged user opt-in (item 2e)', () => {
  const rule = collapse(read(canonicalPath));
  assert.match(rule, /2e\./);
  assert.match(rule, AUTOPILOT_OPT_IN);
  assert.match(rule, /autopilot_opt_in_evidence/);
  assert.match(rule, /preview_acknowledged: true/);
  assert.match(rule, /`autopilot_fit`/);
  assert.match(rule, AGENT_WRITTEN);
  assert.match(rule, NEVER_OWN);
  assert.match(rule, /keeps `agent_type: hosted`/);
  assert.match(rule, /autopilot-overview/);
  assert.match(rule, /how-to\/agent-365/);
  assert.match(rule, /foundry-autopilot\.md/);
});

test('short block carries the autopilot opt-in and stays verbatim in every rule SKILL.md', () => {
  const block = shortBlock();
  const flat = collapse(block);
  assert.match(flat, /autopilot/i);
  assert.match(flat, /`autopilot_publish: blueprint`/);
  assert.match(flat, /autopilot_opt_in_source: user/);
  for (const skill of ruleSkills) {
    assert.ok(read(`skills/${skill}/SKILL.md`).includes(block), `${skill}: short block must match verbatim`);
  }
});

test('runtime-policy.json encodes the autopilot blueprint as a user opt-in overlay on a hosted agent', () => {
  const hosting = JSON.parse(read(policyPath)).agent_hosting;
  assert.deepEqual(hosting.allowed_agent_types, ['hosted', 'prompt', 'voice', 'harness'],
    'an autopilot is a publishing overlay on a hosted agent, not a new agent_type');
  assert.deepEqual(hosting.autopilot_publish_values, ['none', 'blueprint']);
  assert.equal(hosting.autopilot_publish_default, 'none');
  assert.equal(hosting.autopilot_requires_agent_type, 'hosted');
  assert.equal(hosting.autopilot_requires_explicit_opt_in, true);
  assert.deepEqual(hosting.autopilot_opt_in_required_fields,
    ['autopilot_opt_in_source', 'autopilot_opt_in_evidence', 'preview_acknowledged', 'autopilot_fit']);
  assert.deepEqual(hosting.autopilot_opt_in_source_allowed, ['user']);
  assert.equal(hosting.agent_may_select_autopilot_on_own_initiative, false);
  assert.deepEqual(hosting.autopilot_disqualifiers.map((d) => d.id), DISQUALIFIERS);
  assert.deepEqual(hosting.autopilot_prerequisites.map((d) => d.id), PREREQUISITES);
  for (const d of [...hosting.autopilot_disqualifiers, ...hosting.autopilot_prerequisites]) {
    assert.ok(d.fit_field && d.reason, d.id);
  }
  const api = hosting.autopilot_publish_api;
  assert.equal(api.method, 'POST');
  assert.equal(api.path, '{project_endpoint}/agents/{agent_name}/microsoft365/publish');
  assert.equal(api.api_version, '2025-11-15-preview');
  assert.equal(api.token_audience, 'https://ai.azure.com');
  assert.deepEqual(api.required_body, { publishAsAutopilot: true, publishScope: 'Tenant' });
  assert.deepEqual(api.create_version, { digital_worker_type: 'm365' });
  assert.ok(hosting.prohibited.includes('autopilot-without-explicit-opt-in'));
  for (const url of hosting.autopilot_sources) assert.match(url, /^https:\/\/learn\.microsoft\.com\//);
});

test('SPEC and foundation templates record the autopilot opt-in fields and the fit record', () => {
  for (const file of [
    'skills/threadlight-design/references/speckit-template.md',
    'skills/threadlight-design/references/foundation-template.md',
  ]) {
    const text = read(file);
    assert.match(text, /autopilot_publish: none\s+#\s*none \| blueprint/, file);
    for (const field of ['autopilot_opt_in_source', 'autopilot_opt_in_evidence']) {
      assert.match(text, new RegExp(`${field}: null`), `${file}: ${field}`);
    }
    assert.match(text, /autopilot_fit:/, file);
    for (const fit of ['acts_as_itself_in_m365', 'pattern', 'channel_path', 'm365_write_seam', 'manager_named',
      'frontier_enrolled', 'agent365_terms_accepted', 'm365_copilot_or_agent365_license',
      'frontier_seat_available', 'tenant_admin_approver']) {
      assert.match(text, new RegExp(`\\n\\s+${fit}: null`), `${file}: autopilot_fit.${fit}`);
    }
    assert.match(collapse(text), AGENT_WRITTEN, file);
  }
});

test('resolver: a user-opted-in blueprint with a clean fit record resolves to blueprint and is tenant-ready', () => {
  const result = resolve(OPT_IN_OK);
  assert.equal(result.autopilot_publish, 'blueprint', JSON.stringify(result));
  assert.deepEqual(result.disqualifiers, []);
  assert.deepEqual(result.pending_prerequisites, []);
  assert.equal(result.publish_ready, true);
});

test('resolver: no opt-in means no autopilot, and an agent-written opt-in is not an opt-in', () => {
  assert.equal(resolve('agent_type: hosted\n').autopilot_publish, 'none');
  for (const yaml of [
    `agent_type: hosted\nautopilot_publish: blueprint\npreview_acknowledged: true\n${FIT_OK}`,
    OPT_IN_OK.replace('autopilot_opt_in_source: user', 'autopilot_opt_in_source: agent'),
    OPT_IN_OK.replace(/autopilot_opt_in_evidence: .*\n/, 'autopilot_opt_in_evidence: null\n'),
    OPT_IN_OK.replace('preview_acknowledged: true', 'preview_acknowledged: null'),
    OPT_IN_OK.replace(FIT_OK, ''),
  ]) {
    const result = resolve(yaml);
    assert.equal(result.autopilot_publish, 'none', yaml);
    assert.ok(result.reasons.length > 0, yaml);
  }
});

test('resolver: only a hosted agent can be published as a blueprint', () => {
  for (const kind of ['prompt', 'voice', 'harness']) {
    const result = resolve(OPT_IN_OK.replace('agent_type: hosted', `agent_type: ${kind}`));
    assert.equal(result.autopilot_publish, 'none', kind);
    assert.ok(result.reasons.some((r) => /hosted/.test(r)), JSON.stringify(result));
  }
});

test('resolver: any disqualifier (or an unknown fit answer) refuses the blueprint', () => {
  const cases = [
    ['acts_as_itself_in_m365: true', 'acts_as_itself_in_m365: false', 'not-acting-as-itself-in-m365'],
    ['acts_as_itself_in_m365: true', 'acts_as_itself_in_m365: null', 'not-acting-as-itself-in-m365'],
    ['pattern: group', 'pattern: departmental', 'pattern-unknown'],
    ['channel_path: native-activity', 'channel_path: invocations', 'channel-path-not-documented'],
    ['m365_write_seam: governed-mcp', 'm365_write_seam: direct-graph', 'm365-write-without-governed-seam'],
    ['manager_named: true', 'manager_named: false', 'manager-not-named'],
  ];
  for (const [from, to, id] of cases) {
    const result = resolve(OPT_IN_OK.replace(from, to));
    assert.equal(result.autopilot_publish, 'none', to);
    assert.ok(result.disqualifiers.includes(id), `${to}: ${JSON.stringify(result)}`);
  }
});

test('resolver: unknown tenant prerequisites keep the blueprint but block publishing', () => {
  const result = resolve(OPT_IN_OK
    .replace('frontier_enrolled: true', 'frontier_enrolled: null')
    .replace('tenant_admin_approver: ai-administrator', 'tenant_admin_approver: helpdesk'));
  assert.equal(result.autopilot_publish, 'blueprint', JSON.stringify(result));
  assert.deepEqual(result.pending_prerequisites, ['frontier-enrolled', 'tenant-admin-approver']);
  assert.equal(result.publish_ready, false);
});

test('resolver: the Responses channel path is allowed with a "not documented" advisory', () => {
  const result = resolve(OPT_IN_OK.replace('channel_path: native-activity', 'channel_path: responses-channel'));
  assert.equal(result.autopilot_publish, 'blueprint');
  assert.ok(result.advisories.some((a) => /not documented/i.test(a)), JSON.stringify(result));
});

test('fit verdict markdown is available for the design template', () => {
  const md = runPolicy(OPT_IN_OK.replace('frontier_seat_available: true', 'frontier_seat_available: null'),
    '--autopilot-verdict-md');
  assert.match(md, /\*\*Autopilot fit verdict: fit\*\*/);
  assert.match(md, /frontier-seat-available/);
});

test('shared autopilot guidance covers identity, governance, HITL and reviewer evidence from Learn', () => {
  const text = collapse(read(autopilotPath));
  for (const heading of ['Identity model', 'Governance', 'Human in the loop', 'Evidence a reviewer should expect',
    'Runtime path']) {
    assert.match(text, new RegExp(`## ${heading}`), heading);
  }
  assert.match(text, /agent user account/);
  assert.match(text, /[Cc]onsent governs the token/);
  assert.match(text, /only a tenant administrator can (start it again|unblock)/i);
  assert.match(text, /non documentato|not documented/i);
  assert.match(text, /digital_worker_type/);
  assert.match(text, /autopilot-lifecycle/);
  assert.match(text, /hosted-agent-token-service/);
  for (const skill of ['threadlight-govern', 'threadlight-hitl-patterns', 'threadlight-safe-check',
    'threadlight-production-ready', 'threadlight-qualify', 'threadlight-deploy']) {
    assert.match(read(`skills/${skill}/SKILL.md`), /_shared\/foundry-autopilot\.md/, skill);
  }
});

test('threadlight-auto no longer claims a bare "autopilot" trigger; Foundry autopilot routes to threadlight-deploy', () => {
  const desc = (skill) => {
    const front = read(`skills/${skill}/SKILL.md`).split('---')[1];
    return collapse(front.slice(front.indexOf('description:')));
  };
  const auto = desc('threadlight-auto');
  const useFor = auto.slice(auto.indexOf('USE FOR:'), auto.indexOf('DO NOT USE FOR:'));
  assert.doesNotMatch(useFor, /(^|[\s,:])autopilot([,.]|$)/i);
  assert.match(auto.slice(auto.indexOf('DO NOT USE FOR:')), /Foundry autopilot[^.]{0,80}threadlight-deploy/i);
  assert.match(desc('threadlight-deploy'), /Foundry autopilot blueprint/i);
});
