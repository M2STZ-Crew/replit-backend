// What names the CIAR's rows, in Tagalog. Run: npm test
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import { build } from 'vite';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
globalThis.localStorage = { getItem: () => 'tl', setItem() {} };
const [{ output: [{ code }] }] = await build({
  root, configFile: false, logLevel: 'silent', esbuild: { jsx: 'automatic' },
  build: { write: false, minify: false, copyPublicDir: false, lib: { entry: 'src/lib/ciarWords.js', formats: ['es'] } },
});
const { ciarWord } = await import(`data:text/javascript;base64,${Buffer.from(code).toString('base64')}`);

test('a label with an apostrophe is translated like the others', () => {
  assert.equal(ciarWord("Reporters' badges"), 'Mga badge ng nag-report');
  assert.equal(ciarWord("Stopped waiting for a team's report"), 'Hindi na hinihintay ang report ng isang team');
});

test('a team keeps its name', () => {
  assert.equal(ciarWord('No report from · Hercules'), `${ciarWord('No report from')} · Hercules`);
  assert.notEqual(ciarWord('No report from'), 'No report from');
});

test('everything the server says was done has its words in Tagalog', () => {
  const server = readFileSync(join(root, '../app/services/incident_records.py'), 'utf8');
  const actions = server.match(/^_ACTION = \{([\s\S]*?)^\}/m)?.[1] ?? '';
  const labels = [...actions.matchAll(/^\s+"[\w.]+": "(.+)",$/gm)].map((m) => m[1]);
  assert.ok(labels.length > 20, `found ${labels.length}`);
  assert.deepEqual(labels.filter((label) => ciarWord(label) === label.replaceAll("'", '’')), []);
});
