// How far to rely on a fire's place and time (v1.12.74). Run: npm test
import assert from 'node:assert/strict';
import { dirname, join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import { build } from 'vite';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
globalThis.localStorage = { getItem: () => null, setItem() {} };
const [{ output: [{ code }] }] = await build({
  root, configFile: false, logLevel: 'silent', esbuild: { jsx: 'automatic' },
  build: { write: false, minify: false, copyPublicDir: false, lib: { entry: 'src/lib/cautions.js', formats: ['es'] } },
});
const { cautions } = await import(`data:text/javascript;base64,${Buffer.from(code).toString('base64')}`);

const now = new Date('2027-01-02T01:00:00Z'); // 9:00 AM in Manila
const said = (x) => cautions(x, now).map((c) => c.text);

test('most fires need no word', () => {
  for (const x of [{}, { place_exact_to_m: null, place_by_hand: false, written_at: null }, { device_gps_accuracy_m: 200 }]) {
    assert.deepEqual(said(x), []);
  }
});

test('a rough place says how far off it may be, a fire’s and a report’s', () => {
  assert.deepEqual(said({ place_exact_to_m: 1800 }), ['Place may be 1.8 km off']);
  assert.deepEqual(said({ device_gps_accuracy_m: 420.4 }), ['Place may be 420 m off']);
});

test('one put there by hand is as exact as the hand', () => {
  assert.deepEqual(said({ place_by_hand: true, device_gps_accuracy_m: 2000 }), ['Place set on the map by hand']);
});

test('one that an app on the phone made up says so, before anything else', () => {
  assert.deepEqual(said({ place_mocked: true, place_by_hand: true, device_gps_accuracy_m: 2000 }), ['Place comes from a fake-GPS app']);
});

test('one that waited says when it was written, with the day if it was another', () => {
  assert.deepEqual(said({ written_at: '2027-01-02T00:05:00Z' }), ['Written 8:05 AM, sent later']);
  assert.deepEqual(said({ written_at: '2027-01-01T15:59:00Z' }), ['Written Jan 1, 11:59 PM, sent later']);
});
