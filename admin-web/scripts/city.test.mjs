// A fire alerts its own city's stations first; the others see it without a
// sound until it needs them (v1.12.69). Run: npm test
import assert from 'node:assert/strict';
import { dirname, join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import { build } from 'vite';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const FILES = ['lib/access', 'lib/availability', 'lib/cities', 'lib/requests', 'live/news'];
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
  alertedOrg, awayAndAsked, calledAt, cityWords, concerns, countWaiting, keptQuiet, newIn, otherCity,
  overlapsToDecide, requestItems, waitsForUs, yourOrg,
} = await import(`data:text/javascript;base64,${Buffer.from(code).toString('base64')}`);

const team = (id, agency, act_agencies, more = {}) => ({
  variant: agency, organization: { id, agency_type: agency }, act_agencies, permissions: ['requests.answer'], ...more,
});
const VOLUNTEERS = team('volunteers', 'fire_volunteer', ['fire_volunteer', 'bfp']);
const BFP = team('bfp', 'bfp', ['fire_volunteer', 'bfp'], { permissions: ['alarm.decide'] });
const POLICE = team('police', 'police', ['police']);
const HUB = { variant: 'central', organization: { id: 'hub' }, act_agencies: null, permissions: ['x'] };
const fire = (more = {}) => ({
  id: 'fire-1', status: 'reported', city: 'Makati', requested_agencies: ['fire_volunteer', 'bfp'],
  accepted_organization_ids: [], reported_at: '2026-12-27T10:00:00Z', ...more,
});

test('a fire that hasn’t alerted this station is not its to acknowledge, and says where it is', () => {
  const elsewhere = fire({ alerted: false });
  assert.equal(concerns(VOLUNTEERS, elsewhere), false);
  assert.equal(yourOrg(VOLUNTEERS, elsewhere).label, 'In Makati');
  assert.equal(yourOrg(VOLUNTEERS, { ...elsewhere, city: null }).label, 'Another city');
  // Not for them at all, or already theirs: that is said first.
  assert.equal(yourOrg(POLICE, elsewhere).key, 'view');
  assert.equal(yourOrg(VOLUNTEERS, { ...elsewhere, accepted_organization_ids: ['volunteers'] }).key, 'acknowledged');
  // Over without ever alerting them: they didn’t leave it unanswered.
  assert.equal(yourOrg(VOLUNTEERS, { ...elsewhere, status: 'closed' }).key, 'elsewhere');
});

test('one that has, or a server that can’t tell, is as it always was', () => {
  for (const alerted of [true, null, undefined]) {
    assert.ok(concerns(VOLUNTEERS, fire({ alerted })));
    assert.equal(yourOrg(VOLUNTEERS, fire({ alerted })).key, 'routed');
    assert.ok(waitsForUs(VOLUNTEERS, fire({ alerted })));
  }
  assert.equal(yourOrg(VOLUNTEERS, fire({ alerted: true, status: 'closed' })).key, 'passed');
  assert.ok(waitsForUs(HUB, fire({ alerted: true })), 'the hub hears every fire');
});

test('another city’s fire rings here from when it alerts this station, once', () => {
  const quiet = fire({ alerted: false });
  const known = new Set();
  assert.deepEqual(newIn(VOLUNTEERS, [quiet], known, new Set()), [quiet], 'new on the list');
  assert.equal(waitsForUs(VOLUNTEERS, quiet), false, 'without a sound');
  known.add(quiet.id);
  const wasQuiet = new Set([quiet.id]);
  assert.deepEqual(newIn(VOLUNTEERS, [quiet], known, wasQuiet), []);
  const called = { ...quiet, alerted: true, alerted_at: '2026-12-27T10:03:00Z' };
  assert.deepEqual(newIn(VOLUNTEERS, [called], known, wasQuiet), [called]);
  assert.ok(waitsForUs(VOLUNTEERS, called));
  assert.deepEqual(newIn(VOLUNTEERS, [called], known, new Set()), [], 'and not again at the next poll');
});

test('a fire that asks for this agency only since a later report rings from then, once', () => {
  const others = fire({ alerted: true });
  const known = new Set([others.id]);
  const wasQuiet = new Set([others.id]);
  assert.equal(waitsForUs(POLICE, others), false);
  assert.deepEqual(newIn(POLICE, [others], known, wasQuiet), [], 'still for others only');
  const asked = {
    ...others, requested_agencies: ['bfp', 'fire_volunteer', 'police'], alerted_at: '2026-12-27T10:06:00Z',
  };
  assert.deepEqual(newIn(POLICE, [asked], known, wasQuiet), [asked]);
  assert.ok(waitsForUs(POLICE, asked));
  assert.deepEqual(newIn(POLICE, [asked], known, new Set()), [], 'and not again at the next poll');
  // Asked for in another city: listed as before, without a sound.
  assert.deepEqual(newIn(POLICE, [{ ...asked, alerted: false }], known, wasQuiet), []);
  // Who acts for every agency has had it since its first report.
  assert.equal(concerns(HUB, others), true);
});

test('a poll that can’t tell calls nobody', () => {
  const wasQuiet = new Set(['fire-1']);
  const untold = fire({ alerted: null });
  const [kept, other] = keptQuiet([untold, fire({ id: 'fire-2', alerted: null })], wasQuiet);
  assert.equal(kept.alerted, false);
  assert.equal(other.alerted, null, 'one that was never quiet stays as it is');
  assert.deepEqual(newIn(VOLUNTEERS, [kept], new Set(['fire-1']), wasQuiet), []);
});

test('a console opened later goes by when the fire called it, not by its report', () => {
  assert.equal(calledAt(fire({ alerted_at: '2026-12-27T10:40:00Z' })), Date.parse('2026-12-27T10:40:00Z'));
  assert.equal(calledAt(fire({ alerted_at: null })), Date.parse('2026-12-27T10:00:00Z'));
  assert.equal(calledAt(fire()), Date.parse('2026-12-27T10:00:00Z'));
});

test('BFP counts the alarm requests of the fires that alerted it; the others are listed', () => {
  const ask = (id, alerted) => ({ id, alerted, status: 'pending', area_status: 'arrived', requested_by: 'x', created_at: '2026-12-27T10:00:00Z' });
  const alarms = [ask('ours', true), ask('elsewhere', false), ask('untold', null)];
  assert.equal(countWaiting(BFP, { alarms }), 2);
  const items = requestItems(BFP, { id: 'me' }, { alarms });
  assert.deepEqual(Object.fromEntries(items.map((i) => [i.r.id, i.waiting])), { ours: true, elsewhere: false, untold: true });
});

test('two fires of another city that overlap are for its own stations to decide', () => {
  const live = [fire({ id: 'a', alerted: false }), fire({ id: 'b', alerted: false }), fire({ id: 'ours', alerted: true })];
  const pair = (id, a, b) => ({ id, area_a_id: a, area_b_id: b });
  const pairs = [pair('theirs', 'a', 'b'), pair('one of ours', 'a', 'ours'), pair('not read yet', 'x', 'y')];
  assert.deepEqual(overlapsToDecide(pairs, live).map((o) => o.id), ['one of ours', 'not read yet']);
});

test('an organization away from its console is missed only on a fire that alerted it', () => {
  const org = (id, city, more = {}) => ({
    id, name: id, city, agency_type: 'bfp', admin_count: 1, away_since: '2026-12-27T09:00:00Z', ...more,
  });
  const missed = (incident, orgs) => awayAndAsked([incident], orgs, VOLUNTEERS).map((r) => r.organization.id).sort();
  const orgs = [org('makati', 'Makati'), org('pasay', 'Pasay'), org('taguig', 'Taguig'), org('nowhere', null),
    org('hub', 'Pasay', { is_central_hub: true })];
  const first = { reach: 1, everyone: false, cities: ['Makati', 'Pasay'] };
  assert.deepEqual(missed(fire({ alerts: [first] }), orgs), ['hub', 'makati', 'nowhere', 'pasay']);
  const all = { reach: 3, everyone: true, cities: [] };
  assert.deepEqual(missed(fire({ alerts: [first, all] }), orgs), ['hub', 'makati', 'nowhere', 'pasay', 'taguig']);
  // What police were called to, asked for later, is not BFP's (v1.12.71).
  const police = { reach: 1, everyone: false, cities: ['Makati', 'Taguig'], agencies: ['police'] };
  assert.deepEqual(missed(fire({ alerts: [first, police] }), orgs), ['hub', 'makati', 'nowhere', 'pasay']);
  assert.ok(alertedOrg(fire({ alerts: [first, police] }), org('taguig', 'Taguig', { agency_type: 'police' })));
  // From before v1.12.69, or outside Metro Manila: everyone was.
  assert.ok(alertedOrg(fire({ alerts: [] }), org('taguig', 'Taguig')));
  assert.ok(alertedOrg(fire(), org('taguig', 'Taguig')));
  assert.ok(alertedOrg(fire({ city: null, alerts: [all] }), org('taguig', 'Taguig')));
});

test('cities in words, and only another city’s name beside a fire', () => {
  assert.equal(cityWords([]), '');
  assert.equal(cityWords(['Pasay']), 'Pasay');
  assert.equal(cityWords(['Pasay', 'Makati']), 'Pasay and Makati');
  assert.equal(cityWords(['Pasay', 'Makati', 'Manila']), 'Pasay, Makati and Manila');
  assert.equal(otherCity(fire(), { city: 'Makati' }), null);
  assert.equal(otherCity(fire(), { city: 'Pasay' }), 'Makati');
  assert.equal(otherCity(fire(), null), 'Makati', 'an account without an organization');
  assert.equal(otherCity(fire({ city: null }), { city: 'Pasay' }), null);
});
