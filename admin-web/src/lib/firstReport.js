/* What came with a fire (v1.12.63): the first photo of it and what the citizen
 * wrote, and when to read them again. That is when more reports have come in, when
 * they couldn't be read, before the photo's link, which the server signs for an
 * hour, runs out; and, since v1.12.74, a few times while there is no photo: the
 * alarm no longer waits for it, so it may follow within a minute, or never. */

const GOOD_MS = 40 * 60_000;
const RETRY_MS = 10_000;
// Each wait twice as long: the app's card looks at the same times.
const FOLLOWS_MS = [8_000, 16_000, 32_000, 64_000];

const NOTHING = { report: null, words: null };
const wordsOf = (report) => report?.notes?.trim() || null;

function told(rows, before) {
  const reports = [...rows].sort((a, b) => new Date(a.created_at) - new Date(b.created_at));
  const seen = reports.find((r) => r.photo_url) ?? null;
  // The same photo with a new link would be fetched, and flicker, once more.
  const report = seen && before?.report?.id === seen.id ? before.report : seen;
  return { report, words: wordsOf(seen) ?? reports.map(wordsOf).find(Boolean) ?? null };
}

/// What is kept of a fire with this many `reports`, once its `rows` are read:
/// `had` is what was kept before.
export function kept(rows, reports, had, now) {
  const what = told(rows, had && now < had.until ? had.what : null);
  const looks = had?.reports === reports ? had.looks + 1 : 0;
  const wait = what.report ? GOOD_MS : FOLLOWS_MS[looks] ?? GOOD_MS;
  const same = what.report && what.report === had?.what.report;
  return { what, reports, looks, until: same ? had.until : now + wait };
}

/// The same when they couldn't be read: what was there stays, for a moment.
export function unread(reports, had, now) {
  const looks = had?.reports === reports ? had.looks : -1;
  return { what: had?.what ?? NOTHING, reports, looks, until: now + RETRY_MS };
}

/// In how many ms to read a fire with this many `reports` again; 0 is now.
export function dueIn(had, reports, now) {
  return had && had.reports >= reports ? Math.max(0, had.until - now) : 0;
}
