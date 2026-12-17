// Look up a new model, pure helpers (docs/SPEC.md §6.13.13) against js/model-lookup-core.js.
// The slug and form → template cases are shared with tests/test_model_lookup.py (tests/fixtures/model_lookup_contract.json).
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  AI_LABEL, TAG, askErrors, askKey, blankPort, confidenceText, destinationText, formErrors, formFromDraft, lookupBody, portsSummary,
  shelfFieldsFromTemplate, slugId, templateFromForm, unavailableText,
} from '../../fathom/static/js/model-lookup-core.js';

const CONTRACT = JSON.parse(readFileSync(new URL('../fixtures/model_lookup_contract.json', import.meta.url), 'utf8'));
const OPTS = { kinds: ['console', 'switch', 'fixture', 'other'], media: ['analog', 'snake', 'network', 'dmx', 'other'], categories: ['av', 'network', 'lighting', 'other'] };

test('slugId matches the Python template id for every contract case', () => {
  for (const c of CONTRACT.slugs) assert.equal(slugId(c.manufacturer, c.model), c.id, JSON.stringify(c));
});

test('templateFromForm produces the contract template', () => {
  for (const c of CONTRACT.forms) assert.deepEqual(templateFromForm(c.form), c.template, c.name);
});

test('contract forms have no field errors', () => {
  for (const c of CONTRACT.forms) assert.deepEqual(formErrors(c.form, OPTS), {}, c.name);
});

test('formFromDraft → templateFromForm round-trips a lookup draft and keeps the provenance', () => {
  const draft = CONTRACT.forms[0].template;
  const res = { draft: Object.assign({}, draft, { ai_suggested: undefined }), ai_suggested: draft.ai_suggested };
  const f = formFromDraft(res);
  assert.equal(f.depth_mm, '730');
  assert.equal(f.ports[0].count, '8');
  assert.equal(f.ports[1].count, '1', 'a group without a count is one connector');
  assert.equal(f.ports[1].channels, '128');
  const back = templateFromForm(f);
  delete back.ai_suggested;
  const want = Object.assign({}, draft);
  delete want.ai_suggested;
  assert.deepEqual(back, want);
  assert.deepEqual(templateFromForm(f).ai_suggested, draft.ai_suggested);
});

test('the ai-suggested tag is always first and never doubled', () => {
  const f = formFromDraft({ draft: { id: 'a-b', manufacturer: 'A', model: 'B', kind: 'other', ports: [], tags: ['x', TAG, 'y'] } });
  assert.deepEqual(templateFromForm(f).tags, [TAG, 'x', 'y']);
  assert.equal(AI_LABEL, 'AI-suggested, verify');
});

test('formErrors mirrors validate_template', () => {
  const base = formFromDraft({ draft: CONTRACT.forms[1].template });
  const bad = Object.assign({}, base, {
    id: 'Bad ID', manufacturer: ' ', ru: '1.5', depth_mm: '-1', weight_kg: 'heavy', dmx_footprint: '600', source_url: 'file:///etc/passwd', kind: 'spaceship',
    category: 'boats', ports: [
      { group: '', dir: 'sideways', medium: 'telepathy', connector: '', count: '0', channels: 'x' },
      { group: 'A', dir: 'in', medium: 'analog', connector: '', count: '513', channels: '' },
      { group: 'a', dir: 'in', medium: 'analog', connector: '', count: '1', channels: '' },
    ],
  });
  const e = formErrors(bad, OPTS);
  for (const k of ['id', 'manufacturer', 'ru', 'depth_mm', 'weight_kg', 'dmx_footprint', 'source_url', 'kind', 'category',
    'port-0-group', 'port-0-dir', 'port-0-medium', 'port-0-count', 'port-0-channels', 'port-1-count', 'port-2-group']) {
    assert.ok(e[k], 'expected an error for ' + k + ' in ' + JSON.stringify(e));
  }
  assert.ok(!e.model);
  assert.deepEqual(formErrors(Object.assign({}, base, { ru: '', depth_mm: '' }), OPTS), {}, 'empty optional numbers are fine');
  const many = Object.assign({}, base, { ports: Array.from({ length: 41 }, (_, i) => Object.assign(blankPort(), { group: 'G' + i })) });
  assert.ok(formErrors(many, OPTS).ports);
});

test('ask step: both names required, request body carries only the names, note and flags', () => {
  assert.deepEqual(Object.keys(askErrors({ manufacturer: '', model: ' ', note: '' })).sort(), ['manufacturer', 'model']);
  assert.deepEqual(askErrors({ manufacturer: 'A', model: 'B', note: '' }), {});
  assert.ok(askErrors({ manufacturer: 'A', model: 'B', note: 'x'.repeat(501) }).note);
  assert.deepEqual(lookupBody({ manufacturer: ' Allen  & Heath ', model: 'dLive S7000', note: '' }), { manufacturer: 'Allen & Heath', model: 'dLive S7000' });
  assert.deepEqual(lookupBody({ manufacturer: 'A', model: 'B', note: ' surface ' }, { force: true, plainText: true }),
    { manufacturer: 'A', model: 'B', note: 'surface', force: true, plain_text: true });
  assert.notEqual(askKey({ manufacturer: 'A', model: 'B', note: '' }), askKey({ manufacturer: 'A', model: 'B', note: 'x' }));
  assert.equal(askKey({ manufacturer: 'A ', model: ' B', note: '' }), askKey({ manufacturer: 'A', model: 'B', note: '' }));
});

test('destination, unavailable and confidence texts', () => {
  assert.equal(destinationText({ provider: 'openai', label: 'OpenAI', model: 'gpt-4o', host: 'api.openai.com', local: false }),
    'Sends only the manufacturer, model and your note to OpenAI (gpt-4o) at api.openai.com, over the internet.');
  assert.match(destinationText({ provider: 'openai_compat', label: 'OpenAI-compatible', model: 'llama3', host: 'localhost:11434', local: true }), /on your network\.$/);
  assert.equal(destinationText(null), 'No language model is set up.');
  assert.equal(unavailableText({ reason: 'not_configured', message: 'No language model is set up, so models cannot be looked up.' }),
    'No language model is set up, so models cannot be looked up.');
  assert.equal(unavailableText({ reason: 'not_configured' }), 'No language model is set up.');
  assert.match(confidenceText('low', true), /unsure/);
  assert.match(confidenceText('high', false), /Not recognised/);
});

test('portsSummary', () => {
  assert.equal(portsSummary([{ group: 'Mic In', count: '32' }, { group: 'gigaACE', count: '1' }]), '32\u00d7 Mic In, gigaACE');
  assert.equal(portsSummary([]), 'No ports');
});

test('shelfFieldsFromTemplate fills template, category and specs without overwriting what the user typed', () => {
  const t = { id: 'netgear-m4250', manufacturer: 'NETGEAR', model: 'M4250', kind: 'switch', category: 'network', specs: { device_role: 'switch', port_count: 30 } };
  const out = shelfFieldsFromTemplate({ name: '', manufacturer: '', model: 'M4250 rack 2', category: '', specVals: {} }, t);
  assert.equal(out.template, 'netgear-m4250');
  assert.equal(out.name, 'NETGEAR M4250');
  assert.equal(out.model, 'M4250 rack 2');
  assert.equal(out.kind, 'switch');
  assert.equal(out.category, 'network');
  assert.deepEqual(out.specVals, { device_role: 'switch', port_count: 30 });
  const mine = shelfFieldsFromTemplate({ category: 'network', specVals: { port_count: 26, firmware: '' } }, t);
  assert.deepEqual(mine.specVals, { device_role: 'switch', port_count: 26 });
  const other = shelfFieldsFromTemplate({ category: 'computer', specVals: { os: 'macOS' } }, t);
  assert.equal(other.category, 'computer', 'an existing category wins');
  assert.deepEqual(other.specVals, { os: 'macOS' }, 'specs of another category are not mixed in');
});
