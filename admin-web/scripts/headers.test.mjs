// The console's protection headers (v1.12.75), in vercel.json. Run: npm test
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const read = (name) => readFileSync(join(root, name), 'utf8').replace(/\r\n/g, '\n');
const every = JSON.parse(read('vercel.json')).headers.find((h) => h.source === '/(.*)').headers;
const policy = Object.fromEntries(
  every.find((h) => h.key === 'Content-Security-Policy').value.split('; ')
    .map((part) => [part.split(' ')[0], part.split(' ').slice(1)]),
);

test('no page shows the console in a frame', () => {
  assert.deepEqual(policy['frame-ancestors'], ["'none'"]);
  assert.equal(every.find((h) => h.key === 'X-Frame-Options').value, 'DENY');
});

test('only its own scripts run, the one in index.html by its fingerprint', () => {
  const inline = [...read('index.html').matchAll(/<script>(.*?)<\/script>/gs)].map((m) => m[1]);
  const prints = inline.map((code) => `'sha256-${createHash('sha256').update(code).digest('base64')}'`);
  assert.deepEqual(policy['script-src'], ["'self'", ...prints], 'changed index.html? Its new fingerprint goes into vercel.json');
});

test('it reaches the server, both ways', () => {
  const hosts = policy['connect-src'].filter((h) => h.includes('onrender.com'));
  assert.deepEqual(hosts.map((h) => h.split('://')[0]), ['https', 'wss']);
  assert.equal(new Set(hosts.map((h) => h.split('://')[1])).size, 1);
});
