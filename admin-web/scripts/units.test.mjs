// A truck is its organization's, and its place is the one the server got last
// (v1.12.74). Run: npm test
import assert from 'node:assert/strict';
import { dirname, join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import { build } from 'vite';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
globalThis.localStorage = { getItem: () => null, setItem() {} };
const [{ output: [{ code }] }] = await build({
  root, configFile: false, logLevel: 'silent', esbuild: { jsx: 'automatic' },
  build: { write: false, minify: false, copyPublicDir: false, lib: { entry: 'src/lib/units.js', formats: ['es'] } },
});
const { newestFix, unitsAt } = await import(`data:text/javascript;base64,${Buffer.from(code).toString('base64')}`);

const going = (responder_id, organization, vehicle_name, more = {}) => ({
  responder_id, responder_name: responder_id, status: 'active', organization_id: organization,
  organization_name: organization, vehicle_name, ...more,
});

test('two brigades with a Tanker 1 are two trucks, and each says whose it is', () => {
  const units = unitsAt([
    going('ana', 'Hercules', 'Tanker 1'), going('ben', 'BFP Pasay', 'tanker 1 '), going('cho', 'Hercules', 'TANKER 1'),
  ]);
  assert.deepEqual(units.map((u) => u.name), ['Tanker 1 (Hercules)', 'tanker 1 (BFP Pasay)']);
  assert.deepEqual(units.map((u) => u.crew.length), [2, 1]);
});

test('a name nobody else uses stands alone, and without a truck it is the person', () => {
  const units = unitsAt([
    going('ana', 'Hercules', 'Apollo'), going('ben', 'BFP Pasay', null), going('cho', 'BFP Pasay', 'Rescue 2', { status: 'withdrawn' }),
  ]);
  assert.deepEqual(units.map((u) => u.name), ['Apollo', 'ben']);
  assert.deepEqual(unitsAt(null), []);
});

test('a phone whose clock runs ahead doesn’t hold its truck in place', () => {
  const [truck] = unitsAt([going('ana', 'Hercules', 'Apollo'), going('ben', 'Hercules', 'Apollo')]);
  const fix = (responder_id, lat, created_at, captured_at = created_at) => ({ responder_id, lat, created_at, captured_at });
  const fixes = [
    fix('ana', 1, '2027-01-01T08:00:00Z', '2030-01-01T00:00:00Z'),
    fix('ben', 2, '2027-01-01T08:00:20Z'),
    fix('someone', 3, '2027-01-01T08:01:00Z'),
  ];
  assert.equal(newestFix(truck, fixes).lat, 2);
  assert.equal(newestFix(truck, []), null);
});
