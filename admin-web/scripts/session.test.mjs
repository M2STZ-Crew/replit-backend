// The Admin console's sign-in outlives its first hour (v1.12.61).
// Run: npm test
import assert from 'node:assert/strict';
import { beforeEach, mock, test } from 'node:test';

const store = new Map();
globalThis.localStorage = {
  getItem: (k) => store.get(k) ?? null,
  setItem: (k, v) => { store.set(k, String(v)); },
  removeItem: (k) => { store.delete(k); },
};
const {
  EARLY, closedTooLong, endSession, getToken, renew, startSession, timeLeft,
} = await import('../src/api/session.js');

const HOUR = 3_600_000;
const hour = (n) => ({ access_token: `access-${n}`, refresh_token: `refresh-${n}`, expires_in: 3600 });
/// The server, which takes each refresh token once.
function server(first = 1) {
  let n = first;
  const asked = [];
  return {
    asked,
    ask: async (token) => {
      asked.push(token);
      if (token !== `refresh-${n}`) return { status: 401, data: { error: 'auth_error' } };
      n += 1;
      return { status: 200, data: hour(n) };
    },
  };
}

mock.timers.enable({ apis: ['Date'], now: Date.UTC(2026, 11, 25) });
beforeEach(() => { store.clear(); });

test('an hour is bought before the last one runs out, for as long as the console is open', async () => {
  const { ask, asked } = server();
  startSession(hour(1));
  for (let i = 1; i <= 48; i += 1) {
    assert.ok(timeLeft() > EARLY);
    mock.timers.tick(HOUR - EARLY);
    assert.ok(timeLeft() <= EARLY && timeLeft() > 0);
    assert.equal(await renew(getToken(), ask), 'renewed');
    assert.equal(getToken(), `access-${i + 1}`);
  }
  assert.equal(new Set(asked).size, 48, 'no refresh token is used twice');
});

test('ten requests at once buy one hour, and a late one asks for nothing', async () => {
  const { ask, asked } = server();
  startSession(hour(1));
  const answers = await Promise.all(Array.from({ length: 10 }, () => renew('access-1', ask)));
  assert.deepEqual(new Set(answers), new Set(['renewed']));
  // Its request was refused with the old token, after the others had renewed.
  assert.equal(await renew('access-1', ask), 'renewed');
  assert.deepEqual(asked, ['refresh-1']);
});

test('what another tab bought is used, not bought again', async () => {
  const { ask, asked } = server();
  startSession(hour(1));
  startSession(hour(2)); // the other tab: the browser's tabs share the sign-in
  assert.equal(await renew('access-1', ask), 'renewed');
  assert.equal(getToken(), 'access-2');
  assert.deepEqual(asked, []);
});

test('a refused renewal is over; a server that is busy or out of reach is not', async () => {
  startSession(hour(1));
  const says = (status, data = { error: 'x' }) => async () => ({ status, data });
  for (const ask of [says(502), says(429), says(503, null), says(401, null), async () => { throw new Error('offline'); }]) {
    assert.equal(await renew('access-1', ask), 'later');
    assert.equal(getToken(), 'access-1', 'the sign-in is kept');
  }
  for (const status of [400, 401, 422]) assert.equal(await renew('access-1', says(status)), 'over');
});

test('signing out while an hour is being bought stands', async () => {
  startSession(hour(1));
  const { ask } = server();
  const renewing = renew('access-1', async (token) => { endSession(); return ask(token); });
  assert.equal(await renewing, 'over');
  assert.equal(getToken(), null);
});

test('a sign-in from before v1.12.61 has nothing to renew with', async () => {
  store.set('replit_admin_token', 'old');
  const { ask, asked } = server();
  assert.equal(timeLeft(), Infinity);
  assert.equal(closedTooLong(), false);
  assert.equal(await renew('old', ask), 'over');
  assert.deepEqual(asked, []);
});

test('closed for half a day, the console asks for the password; overnight it does not', () => {
  startSession(hour(1));
  mock.timers.tick(11 * HOUR);
  assert.equal(closedTooLong(), false);
  mock.timers.tick(HOUR + 1);
  assert.equal(closedTooLong(), true);
});
