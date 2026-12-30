// Fire codes, and asking BFP to raise the alarm, are for an organization going
// to the fire; the central hub does both from its desk (v1.12.70). And a fire’s
// place is said once. Run: npm test
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import { build } from 'vite';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const FILES = ['lib/access', 'lib/requests'];
globalThis.localStorage = { getItem: () => null, setItem() {} };
const [{ output: [{ code }] }] = await build({
  root, configFile: false, logLevel: 'silent', esbuild: { jsx: 'automatic' },
  plugins: [{
    name: 'all-of-them',
    resolveId: (id) => (id.endsWith('all-of-them') ? '\0all-of-them' : null),
    load: (id) => (id === '\0all-of-them' ? FILES.map((f) => `export * from '/src/${f}.js';`).join('\n') : null),
  }],
  build: { write: false, minify: false, copyPublicDir: false, lib: { entry: 'all-of-them', formats: ['es'] } },
});
const {
  actsFromHere, askBlocked, codeBlocked, isGoing, requestPlace,
} = await import(`data:text/javascript;base64,${Buffer.from(code).toString('base64')}`);

const CODES = ['FC-1', 'FC-2', 'FC-3', 'FC-4', 'FC-5', 'FC-6', 'FC-7', 'FC-8'];
const team = (id, act_agencies) => ({ variant: id, organization: { id }, act_agencies, permissions: [] });
const BFP = team('bfp', ['fire_volunteer', 'bfp']);
const HUB = { variant: 'central', organization: { id: 'hub' }, act_agencies: null, permissions: [] };
const SYSTEM = { variant: 'system', organization: null, act_agencies: null, permissions: [] };
const fire = (going, more = {}) => ({
  status: 'arrived', requested_agencies: ['bfp'], fire_type: 'rubbish', going_organization_ids: going, ...more,
});
const open = (access, d) => CODES.filter((c) => !codeBlocked(access, d, c));

test('an organization presses codes once somebody of its own is going', () => {
  assert.deepEqual(open(BFP, fire([])), []);
  assert.deepEqual(open(BFP, fire(['volunteers'])), [], 'somebody else’s crew is not theirs');
  assert.deepEqual(open(BFP, fire(['volunteers', 'bfp'])), CODES);
  assert.match(codeBlocked(BFP, fire([]), 'FC-7'), /going to this fire/);
});

test('the central hub presses all but “Fire Out” from its desk', () => {
  assert.deepEqual(open(HUB, fire([])), CODES.filter((c) => c !== 'FC-3'));
  assert.match(codeBlocked(HUB, fire(['bfp']), 'FC-3'), /at the fire/);
  assert.deepEqual(open(HUB, fire(['hub'])), CODES, 'and that too with a crew there');
  assert.deepEqual(open(SYSTEM, fire([])), CODES);
});

test('declaring a fire under control still needs it acknowledged and routed here', () => {
  assert.ok(codeBlocked(HUB, fire([], { status: 'reported' }), 'FC-2'));
  assert.ok(codeBlocked(BFP, fire(['bfp'], { requested_agencies: ['medical'] }), 'FC-2'));
  assert.equal(codeBlocked(BFP, fire(['bfp'], { requested_agencies: ['medical'] }), 'FC-7'), null);
});

test('BFP is asked by whoever is going, or the hub, once the fire type is known', () => {
  assert.match(askBlocked(BFP, fire([])), /going to this fire/);
  assert.equal(askBlocked(BFP, fire(['bfp'])), null);
  assert.equal(askBlocked(HUB, fire([])), null);
  for (const access of [BFP, HUB]) assert.match(askBlocked(access, fire(['bfp'], { fire_type: null })), /what is burning/);
});

test('a server from before says nothing of it, and refuses by itself', () => {
  const old = fire(undefined);
  assert.ok(isGoing(BFP, old) && actsFromHere(BFP, old));
  assert.deepEqual(open(BFP, old), CODES);
});

test('a request says the fire’s place once', () => {
  assert.equal(requestPlace({
    area_designation: 'Near F. Victor St., Brgy 76, Pasay', place_line: 'Near F. Victor Street, Barangay 76 Zone 10, Pasay',
  }), 'Near F. Victor St., Brgy 76, Pasay');
  assert.equal(requestPlace({}), 'Location not recorded');
});

test('nothing looks up the street of a fire, which has its name', () => {
  for (const file of ['components/incidents/IncidentDetail.jsx', 'components/incidents/IncidentTable.jsx', 'pages/LiveMapPage.jsx']) {
    const places = readFileSync(join(root, 'src', file), 'utf8').match(/<Place [^>]*\/>/g);
    assert.ok(places.length);
    for (const place of places) assert.match(place, / named /, `${file}: ${place}`);
  }
});
