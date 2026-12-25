/* The Admin's sign-in, kept alive (v1.12.61).
 *
 * The server's access token is good for one hour, and until v1.12.60 the
 * console kept nothing else: an hour after signing in every request was
 * refused, and a console left open rang for no new fire. The refresh token
 * that comes with it buys the next hour. It works once, and its successor
 * comes with the answer, so one renewal runs at a time: in this tab, and
 * across the browser's tabs, which share the sign-in.
 *
 * Nothing here knows the server's address: [ask] sends the refresh token and
 * gives back { status, data }, with no data when it wasn't RepLiT's server
 * that answered, or throws when nobody did. */

const TOKEN = 'replit_admin_token';
// What renews it: the refresh token, and when the access token runs out, by
// this computer's own clock (which may be wrong; the server's isn't asked).
const RENEWAL = 'replit_admin_renewal';

const HOUR = 3_600_000;
/// Renewed this long before it runs out, while the old token still works.
export const EARLY = 5 * 60_000;
/// Opened again after this long, the console asks for the password: whoever is
/// at the computer now may not be the Admin who left it signed in.
const CLOSED = 12 * HOUR;

export function getToken() {
  return localStorage.getItem(TOKEN);
}

function renewal() {
  try {
    return JSON.parse(localStorage.getItem(RENEWAL)) ?? {};
  } catch {
    return {};
  }
}

/// Keeps a sign-in, or its next hour, as the server answered it.
export function startSession({ access_token: token, refresh_token: next, expires_in: seconds }) {
  const until = Date.now() + (Number(seconds) || 3600) * 1000;
  localStorage.setItem(RENEWAL, JSON.stringify({ next, until }));
  localStorage.setItem(TOKEN, token);
}

export function endSession() {
  localStorage.removeItem(TOKEN);
  localStorage.removeItem(RENEWAL);
}

/// How long the token still works, in ms. Unknown (Infinity) for a sign-in
/// from before v1.12.61: the server says when that one is over.
export function timeLeft() {
  const { until } = renewal();
  return until ? until - Date.now() : Infinity;
}

/// Whether the console was closed for half a day or more.
export function closedTooLong() {
  return timeLeft() < HOUR - CLOSED;
}

/// Tells when another tab signed out; returns a stop function.
export function onSignedOutElsewhere(tell) {
  const heard = (e) => { if ((e.key === TOKEN || e.key === null) && !getToken()) tell(); };
  window.addEventListener('storage', heard);
  return () => window.removeEventListener('storage', heard);
}

const inTurn = (work) => (globalThis.navigator?.locks
  ? navigator.locks.request('replit-admin-renewal', work)
  : work());

// Refused for good: revoked, used up, or malformed. Anything else (Supabase
// busy, a restart) may pass.
const REFUSED = new Set([400, 401, 422]);

async function buy(stale, ask) {
  const token = getToken();
  if (token && token !== stale) return 'renewed'; // another tab had its turn
  const { next } = renewal();
  if (!token || !next) return 'over';
  let answer;
  try {
    answer = await ask(next);
  } catch {
    return 'later';
  }
  // Signed out, or in as someone else, while it was asked: that stands.
  if (getToken() !== stale) return getToken() ? 'renewed' : 'over';
  if (answer.data?.access_token) {
    startSession(answer.data);
    return 'renewed';
  }
  return answer.data && REFUSED.has(answer.status) ? 'over' : 'later';
}

let running = null;

/// Buys the next hour for [stale], the token that ran out or was refused:
/// 'renewed', 'over' (sign in again) or 'later' (the server didn't answer).
export function renew(stale, ask) {
  running ??= Promise.resolve(inTurn(() => buy(stale, ask))).finally(() => { running = null; });
  return running;
}
