import { useEffect, useState } from 'react';

import { api } from '../api/client.js';

/* What came with a fire (v1.12.63): the first photo of it and what the citizen
 * wrote, for its alert and its card on the live map. Both may ask for the same
 * fire, so what was read is kept here. It is read again when more reports
 * have come in, when it couldn't be read, and before the photo's link, which
 * the server signs for an hour, runs out. */

const GOOD_MS = 40 * 60_000;
const read = new Map();

const wordsOf = (report) => report?.notes?.trim() || null;

function told(rows, before) {
  const reports = [...rows].sort((a, b) => new Date(a.created_at) - new Date(b.created_at));
  const seen = reports.find((r) => r.photo_url) ?? null;
  // The same photo with a new link would be fetched, and flicker, once more.
  const report = seen && before?.report?.id === seen.id ? before.report : seen;
  return { report, words: wordsOf(seen) ?? reports.map(wordsOf).find(Boolean) ?? null };
}

function ask(fire) {
  const had = read.get(fire.id);
  if (had?.asking) return had.asking;
  const good = had && Date.now() - had.at < GOOD_MS;
  if (good && had.reports === fire.report_count) return null;
  const asking = api.incidentReports(fire.id)
    .then((rows) => {
      const what = told(Array.isArray(rows) ? rows : [], good ? had.what : null);
      const at = what.report && what.report === had?.what?.report ? had.at : Date.now();
      read.set(fire.id, { what, at, reports: fire.report_count });
    })
    .catch(() => read.set(fire.id, { what: had?.what ?? { report: null, words: null }, at: 0 }));
  read.set(fire.id, { ...had, at: had?.at ?? 0, asking });
  return asking;
}

/// { report, words } of [fire], an incident as the live feed has it: the first
/// report with a photo and what was written, each null when there is none.
/// Null while it is being read.
export function useFirstReport(fire) {
  const [, heard] = useState(0);
  useEffect(() => {
    if (!fire) return undefined;
    let alive = true;
    ask(fire)?.then(() => { if (alive) heard((n) => n + 1); });
    return () => { alive = false; };
  }, [fire]);
  return read.get(fire?.id)?.what ?? null;
}
