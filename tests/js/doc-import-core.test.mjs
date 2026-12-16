// Documentation import, pure helpers (docs/SPEC.md §6.8.1) against js/doc-import-core.js and js/image-consent-core.js.
// scopeOf is data-driven from tests/fixtures/doc_import_scope.json, shared with tests/test_doc_import.py.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import {
  MAX_AI_PAGES, clientKind, safeName, scopeOf, pageRanges, scopeLines, consentLabel, scopeErrors, endOk, connectionKeep, connectionProblem,
  renameEnds, selection, selectionText, applyBody, assistantNote, readLine,
} from '../../fathom/static/js/doc-import-core.js';
import { destinationText, destinationName, newNonce, consentFor, fitSize, b64Bytes } from '../../fathom/static/js/image-consent-core.js';

const SCOPE = JSON.parse(readFileSync(fileURLToPath(new URL('../fixtures/doc_import_scope.json', import.meta.url)), 'utf8'));
const CLOUD = { provider: 'openai', label: 'OpenAI', model: 'gpt-4o', host: 'api.openai.com', local: false };
const LAN = { provider: 'openai_compat', label: 'OpenAI-compatible', model: 'llava', host: '10.0.0.5', local: true };

for (const c of SCOPE.cases) {
  test('scopeOf mirrors the server: ' + c.name, () => {
    assert.deepEqual(scopeOf(c.files, c.room, c.hint), c.scope);
  });
}

test('clientKind and safeName', () => {
  assert.equal(clientKind('Venue.VWX'), 'vwx');
  assert.equal(clientKind('rack.jpeg'), 'image');
  assert.equal(clientKind('set.pdf'), 'pdf');
  assert.equal(clientKind('inputs.xlsx'), 'xlsx');
  assert.equal(clientKind('inputs.tsv'), 'csv');
  assert.equal(clientKind('patch'), 'text');
  assert.equal(safeName('a/b\\c\u0001.csv'), 'a_b_c_.csv');
  assert.equal(safeName('', 2), 'file 3');
});

test('pageRanges', () => {
  assert.equal(pageRanges([5, 1, 2, 3, 9, 10]), '1\u20133, 5, 9\u201310');
  assert.equal(pageRanges([4]), '4');
  assert.equal(pageRanges([]), '');
});

test('scopeLines list every file and page that is sent', () => {
  const files = [
    { name: 'set.pdf', kind: 'pdf', pages: [1, 2, 7], pageCount: 40 },
    { name: 'book.xlsx', kind: 'xlsx', sheets: ['Inputs'] },
    { name: 'patch.txt', kind: 'text' },
    { name: 'rack.jpg', kind: 'image' },
    { name: 'venue.vwx', kind: 'vwx', problem: true },
  ];
  assert.deepEqual(scopeLines(files), [
    'set.pdf: pages 1\u20132, 7 of 40 (text and page images)',
    'book.xlsx: sheet Inputs',
    'patch.txt: whole file',
    'rack.jpg: photo (re-encoded, no location data)',
    'venue.vwx: not sent (Vectorworks: export first)',
  ]);
  assert.equal(scopeLines([files[0]], { images: false })[0], 'set.pdf: pages 1\u20132, 7 of 40 (text)');
  assert.match(scopeLines([files[3]], { images: false })[0], /not sent, this model takes no images/);
});

test('consentLabel names the destination, the model and once', () => {
  const label = consentLabel(CLOUD, [{ name: 'a', kind: 'pdf' }, { name: 'b', kind: 'text' }, { name: 'c', kind: 'vwx' }]);
  assert.equal(label, 'Send 2 files (as listed) to OpenAI (api.openai.com), model gpt-4o, once');
  assert.match(consentLabel(LAN, [{ name: 'a', kind: 'text' }]), /^Send this file .*\(10\.0\.0\.5\)/);
});

test('scopeErrors limits the pages a send may carry', () => {
  const many = Array.from({ length: MAX_AI_PAGES + 1 }, (_, i) => i + 1);
  assert.deepEqual(scopeErrors([{ name: 'a.pdf', kind: 'pdf', pages: many }]), ['a.pdf: choose at most 8 pages for the Helper']);
  assert.deepEqual(scopeErrors([{ name: 'a.pdf', kind: 'pdf', pages: [] }]), ['a.pdf: choose at least one page']);
  assert.deepEqual(scopeErrors([{ name: 'b.xlsx', kind: 'xlsx', sheets: [] }]), ['b.xlsx: choose at least one sheet']);
  assert.deepEqual(scopeErrors([{ name: 'a.pdf', kind: 'pdf', pages: [1, 2] }]), []);
});

test('connections need both ends selected or existing; renames follow', () => {
  const devices = [{ name: 'Kick In', keep: true }, { name: 'SB1', keep: false }, { name: 'Sound Board', existing: 'sound-board', keep: true }];
  const conns = [
    { from: { device: 'Kick In' }, to: { device: 'SB1', port: '01' }, keep: true },
    { from: { device: 'Kick In' }, to: { device: 'sound board' }, keep: true },
    { from: { device: 'ATEM Mini' }, to: { device: 'Lobby' }, keep: true },
  ];
  const existing = ['sound-board', 'sound board', 'atem-mini', 'atem mini'];
  assert.equal(endOk('kick in', devices, existing), true);
  assert.equal(endOk('SB1', devices, existing), false);
  assert.equal(connectionProblem(conns[0], devices, existing), 'Needs SB1 (not selected)');
  assert.equal(connectionProblem(conns[1], devices, existing), '');
  assert.equal(connectionProblem(conns[2], devices, existing), 'Needs Lobby (not selected)');
  const sel = selection(devices, conns, existing);
  assert.deepEqual(sel.add.map((d) => d.name), ['Kick In']);
  assert.equal(sel.connections.length, 1);
  assert.equal(selectionText(sel), 'Adds 1 device and 1 connection');
  renameEnds(conns, 'kick in', 'Kick Drum In');
  assert.equal(conns[0].from.device, 'Kick Drum In');
  assert.equal(conns[1].from.device, 'Kick Drum In');
});

test('applyBody keeps only what the apply route reads', () => {
  const body = applyBody({
    devices: [{ name: ' Amp ', kind: 'amp', count: '3', template: 'generic-amplifier', keep: true, sources: ['x'], confidence: 'low' },
      { name: 'Sound Board', existing: 'sound-board', count: 999 }],
    connections: [{ from: { device: 'A', port: 'Out' }, to: { device: 'B' }, medium: 'analog', tag: 'A-1', keep: true, source: 's' }],
  });
  assert.deepEqual(body.devices[0], { name: 'Amp', kind: 'amp', manufacturer: '', model: '', count: 3, room: '', note: '', template: 'generic-amplifier' });
  assert.equal(body.devices[1].existing, 'sound-board');
  assert.equal(body.devices[1].count, 500);
  assert.deepEqual(body.connections[0], { from: { device: 'A', port: 'Out' }, to: { device: 'B', port: '' }, medium: 'analog', tag: 'A-1', label: '', type: '' });
});

test('assistantNote and readLine', () => {
  assert.match(assistantNote({ assistant: { available: false, reason: 'disabled' } }), /off on this server/);
  assert.equal(assistantNote({ assistant: { available: true } }), '');
  assert.equal(assistantNote({ assistant: { available: false, reason: 'role', message: 'Only admins…' } }), 'Only admins…');
  assert.equal(readLine({ name: 'a.csv', kind: 'csv', shape: 'inputs' }), 'a.csv: input list');
  assert.equal(readLine({ name: 'b.pdf', kind: 'pdf', pages: [1, 2, 3], page_images: 3 }), 'b.pdf: pages 1\u20133 (3 as images)');
  assert.equal(readLine({ name: 'c.xlsx', sheets: [{ name: 'Inputs', shape: 'inputs' }, { name: 'Misc', shape: '' }] }), 'c.xlsx: Inputs (input list), Misc');
  assert.equal(readLine({ name: 'v.vwx', skipped: 'vwx' }), 'v.vwx: not read');
});

test('shared consent helpers', () => {
  assert.equal(destinationName(CLOUD), 'OpenAI (api.openai.com)');
  assert.match(destinationText(CLOUD, 'Documents'), /^Documents are sent over the internet to OpenAI \(api\.openai\.com\), model gpt-4o\./);
  assert.match(destinationText(LAN, 'Documents'), /on your own network\.$/);
  const n = newNonce((k) => new Uint8Array(k).fill(7));
  assert.match(n, /^[A-Za-z0-9_-]{22}$/);
  assert.notEqual(newNonce(), newNonce());
  assert.deepEqual(consentFor(CLOUD, { nonce: 'abc' }), { accepted: true, provider: 'openai', model: 'gpt-4o', host: 'api.openai.com', nonce: 'abc' });
  assert.deepEqual(fitSize(4000, 3000), { w: 2000, h: 1500 });
  assert.equal(b64Bytes('data:text/plain;base64,aGVsbG8='), 5);
  assert.equal(b64Bytes('aGk='), 2);
  assert.equal(b64Bytes(''), 0);
});

test('connectionKeep: only connections the document states start ticked', () => {
  assert.equal(connectionKeep({ from: { device: 'Kick' }, to: { device: 'SB1', port: '1' }, confidence: 'medium' }), true);
  assert.equal(connectionKeep({ confidence: 'low' }), false);
  assert.equal(connectionKeep({ confidence: 'low', assumed: 'the list names no destination; Console channel 1 is assumed' }), false);
});
