// A fire is followed to its end, and "New incident" sounds only while it is
// new (v1.12.65). Run: npm test
import assert from 'node:assert/strict';
import { dirname, join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import { build } from 'vite';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
globalThis.localStorage = { getItem: () => null, setItem() {} };
const [{ output: [{ code }] }] = await build({
  root, configFile: false, logLevel: 'silent', esbuild: { jsx: 'automatic' },
  build: { write: false, minify: false, copyPublicDir: false, lib: { entry: 'src/live/news.js', formats: ['es'] } },
});
const { tellsOf, waitsForUs } = await import(`data:text/javascript;base64,${Buffer.from(code).toString('base64')}`);

const FIRE = 'fire-1';

test('every stage of an incident is its news, those after it left the live feed too', () => {
  // As app/realtime/events.py and app/services/map_feed.py send them.
  for (const type of ['incident_verified', 'incident_en_route', 'incident_arrived', 'incident_resolved',
    'post_incident_report_added', 'incident_closed', 'incident_rejected', 'incident_declined', 'alarm_level']) {
    assert.ok(tellsOf({ type, incident_id: FIRE, status: 'x' }, FIRE), type);
  }
  assert.ok(tellsOf({ type: 'incident_feed', event: 'incident_resolved', incident_id: FIRE }, FIRE));
  assert.ok(tellsOf({ type: 'area', active: false, area: { id: FIRE, status: 'post_incident_report' } }, FIRE));
});

test('another incident’s news, and what goes on around this one, don’t read it again', () => {
  assert.equal(tellsOf({ type: 'incident_resolved', incident_id: 'fire-2' }, FIRE), false);
  assert.equal(tellsOf({ type: 'area', area: { id: 'fire-2' } }, FIRE), false);
  for (const type of ['responder_location', 'roll_call', 'water_reading', 'field_request', 'alarm_request']) {
    assert.equal(tellsOf({ type, incident_id: FIRE }, FIRE), false, type);
  }
  assert.equal(tellsOf({ type: 'area', area: { id: undefined } }, undefined), false, 'with no incident open');
  assert.equal(tellsOf(null, FIRE), false);
});

const team = (id, act_agencies) => ({ variant: 'x', organization: { id }, act_agencies });
const VOLUNTEERS = team('volunteers', ['fire_volunteer', 'bfp']);
const POLICE = team('police', ['police']);
const HUB = { variant: 'central', organization: { id: 'hub' }, act_agencies: null };
const SYSTEM = { variant: 'system', organization: null, act_agencies: null };
const incident = (status, by = [], asked = ['fire_volunteer', 'bfp']) => ({
  status, requested_agencies: asked, accepted_organization_ids: by,
});

test('a new incident waits for each organization it asked, until that one acknowledges it', () => {
  assert.ok(waitsForUs(VOLUNTEERS, incident('reported')));
  assert.equal(waitsForUs(VOLUNTEERS, incident('verified', ['volunteers'])), false, 'acknowledged on a phone');
  assert.ok(waitsForUs(VOLUNTEERS, incident('en_route', ['bfp-pasay'])), 'another organization’s doesn’t count');
  const both = incident('en_route', ['volunteers'], ['fire_volunteer', 'police']);
  assert.ok(waitsForUs(POLICE, both));
  assert.equal(waitsForUs(POLICE, incident('reported')), false, 'it didn’t ask for Police');
});

test('for who acts for every organization, it is new until anyone acknowledges it', () => {
  for (const access of [HUB, SYSTEM]) {
    assert.ok(waitsForUs(access, incident('reported')));
    assert.equal(waitsForUs(access, incident('verified', ['volunteers'])), false);
    assert.equal(waitsForUs(access, incident('arrived', ['volunteers'])), false);
  }
});
