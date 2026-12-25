// The live map moves (v1.12.63): the cards of new fires, and the units on
// their way. Run: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';

const { joined, turned } = await import('../src/map/newFires.js');
const {
  GLIDE_MS, headFor, onTheWay, placeOn,
} = await import('../src/map/glide.js');

const live = new Set(['a', 'b', 'c', 'd']);

test('a new fire’s card comes in front, and nothing changes while nothing does', () => {
  const one = joined([], ['a'], [], live);
  assert.deepEqual(one, ['a']);
  assert.equal(joined(one, ['a'], [], live), one);
  const three = joined(one, ['c', 'b', 'a'], [], live);
  assert.deepEqual(three, ['c', 'b', 'a'], 'the newest first');
  const empty = [];
  assert.equal(joined(empty, [], [], live), empty);
});

test('a card stays when its sound is stopped, and goes with its fire', () => {
  const two = ['b', 'a'];
  assert.equal(joined(two, ['a'], [], live), two);
  assert.deepEqual(joined(two, ['a'], [], new Set(['a'])), ['a']);
  assert.deepEqual(joined([], ['a'], [], new Set()), [], 'not before the fire is on the list');
});

test('a closed card doesn’t come back by itself', () => {
  assert.deepEqual(joined([], ['b', 'a'], ['a'], live), ['b']);
});

test('nobody loses the photo they are looking at to a newer fire', () => {
  assert.deepEqual(joined(['a'], ['b', 'a'], [], live, true), ['a', 'b']);
  assert.deepEqual(joined(['a'], ['b', 'a'], [], new Set(['b']), true), ['b']);
});

test('Next goes round the fires that still ring', () => {
  assert.deepEqual(turned(['c', 'b', 'a'], ['c', 'b', 'a']), ['b', 'a', 'c']);
  assert.deepEqual(turned(['c', 'b', 'a'], ['b', 'a']), ['b', 'a'], 'c was answered');
});

const unit = (key, lat, lng) => ({ key, lat, lng });
const near = (is, want) => is.forEach((n, i) => assert.ok(Math.abs(n - want[i]) < 1e-9, `${is} is not ${want}`));

test('a unit glides from fix to fix without a stop', () => {
  let paths = headFor(new Map(), [unit('e1', 14.5, 121)], 0);
  near(placeOn(paths.get('e1'), 0), [14.5, 121]);
  assert.equal(onTheWay(paths, 0), false, 'a new one is where it is');

  paths = headFor(paths, [unit('e1', 14.501, 121)], 6000);
  near(placeOn(paths.get('e1'), 6000), [14.5, 121]);
  near(placeOn(paths.get('e1'), 6000 + GLIDE_MS / 2), [14.5005, 121]);
  assert.ok(onTheWay(paths, 12_000), 'still on its way when the next fix is read');

  // The next one is read before it is there: on from where it is.
  const at = placeOn(paths.get('e1'), 12_000);
  paths = headFor(paths, [unit('e1', 14.501, 121.001)], 12_000);
  near(placeOn(paths.get('e1'), 12_000), at);
  near(placeOn(paths.get('e1'), 12_000 + GLIDE_MS), [14.501, 121.001]);
  assert.equal(onTheWay(paths, 12_000 + GLIDE_MS), false);
});

test('the same fix read again doesn’t slow a unit down', () => {
  const first = headFor(headFor(new Map(), [unit('e1', 14.5, 121)], 0), [unit('e1', 14.501, 121)], 1000);
  assert.equal(headFor(first, [unit('e1', 14.501, 121)], 4000).get('e1'), first.get('e1'));
});

test('a unit out of reach for long, or on a still console, is at once where it is', () => {
  const start = headFor(new Map(), [unit('e1', 14.5, 121), unit('e2', 14.6, 121)], 0);
  const far = headFor(start, [unit('e1', 14.51, 121)], 6000);
  near(placeOn(far.get('e1'), 6000), [14.51, 121]);
  assert.equal(far.has('e2'), false, 'one that is done is gone');
  near(placeOn(headFor(start, [unit('e1', 14.501, 121)], 6000, true).get('e1'), 6000), [14.501, 121]);
});
