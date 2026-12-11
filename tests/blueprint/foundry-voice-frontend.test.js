const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

// Opt-in voice FRONT-END on a Threadlight hosted agent (Foundry Hosted Voice, preview):
// a managed `kind: voice` wrapper uses the GHCP hosted agent as its conversation
// engine through Voice Live Bridge Protocol 1.0 on /invocations_ws. Same explicit,
// preview-acknowledged user opt-in as `agent_type: voice`; tools and governance stay
// in the text agent. Learn: https://learn.microsoft.com/azure/foundry/how-to/voice-first-with-hosted-agent

const root = path.resolve(__dirname, '../..');
const read = (file) => fs.readFileSync(path.join(root, file), 'utf8');
const collapse = (text) => text.replace(/\n>\s?/g, ' ').replace(/\s+/g, ' ');
const LEARN = 'https://learn.microsoft.com/azure/foundry/how-to/voice-first-with-hosted-agent';

test('canonical rule adds the hosted-voice front-end with the same user opt-in', () => {
  const rule = collapse(read('skills/_shared/foundry-only-agents.md'));
  assert.match(rule, /`agent_type: hosted`[^.]{0,200}`voice_frontend: hosted-voice`/i);
  assert.match(rule, /`voice_frontend: hosted-voice`[^.]{0,400}`voice_opt_in_source: user`/i);
  assert.match(rule, /agent[- ]written `voice_frontend`[^.]{0,120}not an opt-in/i);
  assert.match(rule, /tools[^.]{0,80}(governance|MCP)[^.]{0,80}(stay|remain) in the (hosted|text) agent/i);
  assert.ok(rule.includes(LEARN));
  assert.match(rule, /items 2b and 2c, the Copilot harness opt-in in item 2d and the autopilot opt-in in item 2e are the only exceptions/i);
  assert.match(rule, /Why \(2\.33\.0\)/);
});

test('runtime-policy.json encodes the voice front-end opt-in', () => {
  const policy = JSON.parse(read('skills/threadlight-design/references/runtime-policy.json'));
  const hosting = policy.agent_hosting;
  assert.equal(policy.contract_version, '2.2.0');
  assert.deepEqual(hosting.voice_frontend_values, ['none', 'hosted-voice']);
  assert.equal(hosting.voice_frontend_default, 'none');
  assert.equal(hosting.voice_frontend_requires_agent_type, 'hosted');
  assert.deepEqual(hosting.voice_frontend_runtimes, ['ghcp']);
  assert.deepEqual(hosting.voice_frontend_opt_in_required_fields,
    ['voice_opt_in_source', 'voice_opt_in_evidence', 'preview_acknowledged']);
  assert.equal(hosting.agent_may_select_voice_frontend_on_own_initiative, false);
  assert.match(hosting.voice_frontend_build_route, /generate_only/);
});

test('SPEC and foundation templates carry voice_frontend off by default', () => {
  for (const file of [
    'skills/threadlight-design/references/speckit-template.md',
    'skills/threadlight-design/references/foundation-template.md',
  ]) {
    const text = read(file);
    assert.match(text, /voice_frontend: none\s+#\s*none \| hosted-voice/, file);
    assert.match(text, /voice_name: null/, file);
    assert.match(text, /voice_hold_text: null/, file);
    assert.match(text, /REQUIRED when agent_type: voice or voice_frontend: hosted-voice/, file);
  }
});

test('deploy skill and GHCP README document the generated voice front-end and its limits', () => {
  for (const file of ['skills/threadlight-deploy/SKILL.md', 'skills/threadlight-deploy/references/hosted-agent/ghcp/README.md',
    'skills/threadlight-deploy/references/generate-only-mode.md']) {
    const text = collapse(read(file));
    assert.match(text, /voice_frontend: hosted-voice/, file);
    assert.match(text, /kind: voice/, file);
    assert.match(text, /invocations_ws/, file);
    assert.match(text, /smoke_test_voice\.py/, file);
    assert.match(text, /barge-in/i, file);
    assert.match(text, /not validated/i, file);
  }
  const readme = collapse(read('skills/threadlight-deploy/references/hosted-agent/ghcp/README.md'));
  assert.match(readme, /THREADLIGHT_VOICE_BRIDGE/);
  assert.match(readme, /THREADLIGHT_VOICE_HOLD_TEXT/);
  assert.match(readme, /response_timeout:first_output/);
  assert.match(readme, /AZD_ALPHA_ENABLE_AGENTS_VOICE=true/);
  assert.match(readme, /MAF[^.]{0,80}not (supported|generated)/i);
  assert.ok(readme.includes(LEARN));
});

test('workshop quickstart has an optional, preview-labelled voice segment', () => {
  const text = read('docs/WORKSHOP-1H-QUICKSTART.md');
  const section = text.split(/^### 6\.[0-9a-z]+ Optional: talk to the agent/m)[1];
  assert.ok(section, 'missing "Optional: talk to the agent" section in chapter 6');
  const body = collapse(section.split(/^##/m)[0]);
  assert.match(body, /preview/i);
  assert.match(body, /voice_frontend: hosted-voice/);
  assert.match(body, /smoke_test_voice\.py/);
  assert.match(body, /explicit/i);
});

test('docs operations spine and Pages basics mention the opt-in voice front-end', () => {
  for (const file of ['docs/agent-operations.md', 'docs/basics.html']) {
    const text = collapse(read(file));
    assert.match(text, /voice front-end[^.]{0,200}(opt-in|explicit)/i, file);
  }
});

test('workshop has an advanced facilitator segment: text + voice + governed write on one pilot', () => {
  const text = read('docs/WORKSHOP-1H-QUICKSTART.md');
  const section = text.split(/^### 6\.6b Advanced \(optional\): text, voice and the governed write on one pilot/m)[1];
  assert.ok(section, 'missing § 6.6b');
  const body = collapse(section.split(/^###? /m)[0]);
  for (const term of ['voice_frontend: hosted-voice', 'AZD_ALPHA_ENABLE_AGENTS_VOICE=true', 'pending_approval',
    'approval panel', 'case-list', 'response.invocation.delta', 'demo_capacity.py warm', '--agent',
    'redeploy the voice wrapper', 'smoke_test_voice.py']) {
    assert.ok(body.includes(term), term);
  }
  assert.match(body, /measured live on 2026-11-10/i);
  assert.match(body, /synthetic[^.]{0,60}(TTS|text-to-speech)/i);
  assert.match(body, /not (a )?human voice|no human voice/i);
  assert.match(body, /\d+\s?s\b/);
  assert.match(body, /unknown outcome[^.]{0,120}(never retry|reconcile)/i);
});

test('governance runbook and kit README document the governed voice bridge', () => {
  const gov = collapse(read('skills/threadlight-deploy/references/governance/README.md'));
  for (const term of ['THREADLIGHT_VOICE_BRIDGE', 'invocations_ws', 'response.output_data.done', 'host record', 'barge-in']) {
    assert.ok(gov.includes(term), `governance README: ${term}`);
  }
  const kit = collapse(read('examples/governed-write-ghcp/README.md'));
  assert.match(kit, /voice_frontend: hosted-voice/);
  assert.match(kit, /WORKSHOP-1H-QUICKSTART\.md#66b/);
});

test('voice readiness: measured workload harness, readiness step and workshop step', () => {
  const skill = collapse(read('skills/threadlight-loadtest/SKILL.md'));
  for (const term of ['scripts/voice_eval.py', 'specs/voice-eval-manifest.json', 'g711', 'mai-transcribe-2',
    'WER', 'barge-in', 'Retail Prices API', 'VoiceLiveAudioInputTokens', 'time to first audio']) {
    assert.ok(skill.includes(term), `loadtest SKILL: ${term}`);
  }
  assert.match(skill, /not a substitute for (testing with )?human callers/i);
  assert.match(skill, /calculated, not billed|calculated \(not billed\)/i);
  assert.ok(skill.includes('https://learn.microsoft.com/azure/foundry/agents/concepts/voice-agent-observability'));
  assert.ok(skill.includes('https://learn.microsoft.com/azure/azure-monitor/reference/supported-metrics/microsoft-cognitiveservices-accounts-metrics'));

  const readiness = read('docs/production-readiness.md');
  const step = readiness.split(/^### Voice readiness/m)[1];
  assert.ok(step, 'missing "Voice readiness" step in production-readiness.md');
  const body = collapse(step.split(/^##/m)[0]);
  assert.match(body, /voice_eval\.py/);
  assert.match(body, /8 kHz/);
  assert.match(body, /human callers/i);
  assert.match(body, /measured live on 2026-11-11/i);

  const workshop = read('docs/WORKSHOP-1H-QUICKSTART.md');
  const ws = workshop.split(/^### 6\.6c /m)[1];
  assert.ok(ws, 'missing workshop § 6.6c voice readiness');
  const wsBody = collapse(ws.split(/^###? /m)[0]);
  assert.match(wsBody, /voice_eval\.py/);
  assert.match(wsBody, /synthetic/i);
});

test('voice bridges tell the agent that spoken identifiers may have lost separators', () => {
  for (const file of ['skills/threadlight-deploy/references/hosted-agent/ghcp/references/container.py',
    'skills/threadlight-deploy/references/governance/ghcp-container.py']) {
    const text = collapse(read(file));
    assert.match(text, /speech recognition[^"]{0,40}"?\s*"?[^"]{0,120}separators/i, file);
    assert.match(text, /spell the identifier/i, file);
  }
  const readme = collapse(read('skills/threadlight-deploy/references/hosted-agent/ghcp/README.md'));
  assert.match(readme, /separators/i);
});

test('voice answers in the caller language; human caller, billing actuals and telephony boundary documented', () => {
  const readme = collapse(read('skills/threadlight-deploy/references/hosted-agent/ghcp/README.md'));
  assert.match(readme, /same language as the caller/i);
  assert.match(readme, /en-US-AvaMultilingualNeural/);
  assert.ok(readme.includes('https://learn.microsoft.com/azure/ai-services/speech-service/language-support#text-to-speech-voices'));
  const skill = collapse(read('skills/threadlight-loadtest/SKILL.md'));
  for (const term of ['scripts/voice_human_caller.py', 'human-mic', '--ui-lang']) assert.ok(skill.includes(term), term);
  const readiness = collapse(read('docs/production-readiness.md').split(/^### Voice readiness/m)[1].split(/^##/m)[0]);
  assert.match(readiness, /Cost Management/);
  assert.match(readiness, /no Voice Live (or Speech )?meter/i);
  assert.match(readiness, /Teams Phone extensibility/);
  assert.match(readiness, /Twilio/);
  assert.ok(readiness.includes('https://learn.microsoft.com/azure/foundry/agents/how-to/voice-agent-telephony-channels'));
});
