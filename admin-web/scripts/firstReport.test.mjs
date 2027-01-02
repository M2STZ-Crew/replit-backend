// When a fire's reports are read again for its photo (v1.12.74): the alarm no
// longer waits for it. Run: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { dueIn, kept, unread } from '../src/lib/firstReport.js';

const MIN = 60_000;
const bare = { id: 'r1', created_at: '2027-01-02T01:00:00Z', photo_url: null, notes: ' Two houses ' };
const shot = { ...bare, photo_url: 'https://photos.test/r1?signed=1' };

/// Reads a fire until nothing is due within half an hour; the seconds between.
function waits(rowsAt, reports = 1) {
  let now = 0;
  let had = null;
  const all = [];
  for (;;) {
    had = kept(rowsAt(now), reports, had, now);
    const wait = dueIn(had, reports, now);
    if (wait >= 30 * MIN) return { all, had };
    all.push(wait / 1000);
    now += wait;
  }
}

test('a fire without a photo is looked at four times more', () => {
  const { all, had } = waits(() => [bare]);
  assert.deepEqual(all, [8, 16, 32, 64]);
  assert.deepEqual(had.what, { report: null, words: 'Two houses' });
});

test('once the photo is there, it is enough', () => {
  const { all, had } = waits((now) => [now < 20_000 ? bare : shot]);
  assert.deepEqual(all, [8, 16]);
  assert.equal(had.what.report.photo_url, shot.photo_url);
});

test('one more report is read at once, and may bring its own photo later', () => {
  const had = kept([bare], 1, null, 0);
  assert.equal(dueIn(had, 2, 1), 0);
  const again = kept([bare, { ...bare, id: 'r2' }], 2, { ...had, looks: 9 }, 1);
  assert.equal(dueIn(again, 2, 1), 8_000);
  // Another page still has the row from before: it doesn't read it once more.
  assert.equal(dueIn(again, 1, 1), 8_000);
});

test('the same photo keeps its link until that runs out', () => {
  const first = kept([shot], 1, null, 0);
  const newer = { ...shot, photo_url: 'https://photos.test/r1?signed=2' };
  const more = kept([newer, { ...bare, id: 'r2' }], 2, first, 10 * MIN);
  assert.equal(more.what.report.photo_url, shot.photo_url);
  assert.equal(dueIn(more, 2, 10 * MIN), 30 * MIN);
  assert.equal(kept([newer], 2, more, 40 * MIN).what.report.photo_url, newer.photo_url);
});

test('reports that could not be read are asked for again, not in a rush', () => {
  const never = unread(1, null, 0);
  assert.deepEqual(never.what, { report: null, words: null });
  assert.equal(dueIn(never, 1, 0), 10_000);
  const had = kept([shot], 1, null, 0);
  const lost = unread(1, had, 41 * MIN);
  assert.equal(lost.what.report.photo_url, shot.photo_url);
  assert.equal(dueIn(lost, 1, 41 * MIN), 10_000);
  // A failure counts as no look at all.
  assert.equal(dueIn(kept([bare], 1, never, 10_000), 1, 10_000), 8_000);
});
