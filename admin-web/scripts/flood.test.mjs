// Many new fires in one city within minutes (v1.12.75). Run: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { floods } from '../src/lib/flood.js';

const now = Date.parse('2027-01-02T01:00:00Z');
const fires = (city, ...minutesAgo) => minutesAgo.map((m) => ({ city, reported_at: new Date(now - m * 60_000).toISOString() }));

test('four are not many', () => {
  assert.deepEqual(floods(fires('Pasay', 0, 1, 2, 3), now), []);
});

test('five within ten minutes are, each city for itself and the most first', () => {
  const list = [...fires('Pasay', 0, 2, 4, 6, 9), ...fires('Manila', 1, 1, 1, 1, 1, 1), ...fires('Makati', 3, 3)];
  assert.deepEqual(floods(list, now), [{ city: 'Manila', count: 6 }, { city: 'Pasay', count: 5 }]);
});

test('an older one doesn’t count, nor one whose city nobody knows', () => {
  assert.deepEqual(floods([...fires('Pasay', 1, 2, 3, 4, 11), ...fires(null, 1, 1, 1, 1, 1)], now), []);
});
