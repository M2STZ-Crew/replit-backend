// Between two pages of the console (v1.12.77). Run: npm test
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

const src = join(dirname(fileURLToPath(import.meta.url)), '..', 'src');

// Router 7 changes pages in a transition unless told not to: the page before
// stays until the next one's script is there. After signing in that is the
// redirect, which draws nothing, so a slow line showed an empty page where
// "Opening the Admin console…" belongs.
test('a page that is still loading says so', () => {
  assert.match(readFileSync(join(src, 'main.jsx'), 'utf8'), /<BrowserRouter useTransitions=\{false\}>/);
  assert.match(readFileSync(join(src, 'App.jsx'), 'utf8'), /<Suspense fallback=\{<StartupLoading \/>\}>/);
});
