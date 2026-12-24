import { useCallback, useEffect, useRef, useState } from 'react';

import { t } from '../i18n/i18n.jsx';
import { useIncidentChannel, useLiveEvents } from '../live/socket.js';
import { roleName } from './audit.js';
import { ciarWord } from './ciarWords.js';

/* An incident's CIAR (REPLIT (MAIN) 10 · A62, A63, A63b, A66), as
 * GET /incidents/{id}/ciar has it: where it stands, its six parts once it is
 * locked, and the corrections on record beside it. */

const PH = { timeZone: 'Asia/Manila' };
const CLOCK = new Intl.DateTimeFormat('en-PH', { ...PH, hour: 'numeric', minute: '2-digit' });
const DAY = new Intl.DateTimeFormat('en-PH', { ...PH, day: 'numeric', month: 'short' });
const DATE = new Intl.DateTimeFormat('en-PH', { ...PH, day: 'numeric', month: 'short', year: 'numeric' });
const YEAR = new Intl.DateTimeFormat('en-PH', { ...PH, year: 'numeric' });

/// "10:26 PM" today, "Nov 28, 10:26 PM" on another day, with the year of
/// another one. Philippine time.
export function momentText(iso) {
  if (!iso) return null;
  const at = new Date(iso);
  const now = new Date();
  if (DATE.format(at) === DATE.format(now)) return CLOCK.format(at);
  const day = YEAR.format(at) === YEAR.format(now) ? DAY : DATE;
  return `${day.format(at)}, ${CLOCK.format(at)}`;
}

// A narrative is too long to say "is …, not …" of.
const LONG = 90;

/// "E. Navarro (Admin) recorded: fire type is Structural — Commercial, not
/// Structural — Residential."
export function correctionText(c) {
  const name = c.by_name || c.organization || t('An Admin');
  const role = roleName(c.by_role);
  const who = role && c.by_name ? `${name} (${role})` : name;
  const word = ciarWord(c.label);
  if (!c.was || c.was.length > LONG || c.now.length > LONG) {
    return t('{who} recorded a correction of {field}: {now}', { who, field: word, now: c.now });
  }
  const field = word.charAt(0).toLowerCase() + word.slice(1);
  return t('{who} recorded: {field} is {now}, not {was}.', { who, field, now: c.now, was: c.was });
}

/* Read again while it is being written, in case the live message that it is
 * attached is lost; after a failed try, about as often as a minute is worth. */
const WRITING_MS = 5_000;
const FAILED_MS = 60_000;

/// The CIAR of one incident, kept current: { phase, ciar, error, reload }.
export function useCiar(areaId, readCiar) {
  const [state, setState] = useState({ phase: 'loading', ciar: null, error: null });
  const latest = useRef(0);

  const load = useCallback(async (quiet) => {
    latest.current += 1;
    const mine = latest.current;
    if (!quiet) setState({ phase: 'loading', ciar: null, error: null });
    try {
      const ciar = await readCiar({ areaId });
      if (latest.current === mine) setState({ phase: 'ready', ciar, error: null });
    } catch (e) {
      // What was read stays when only a later check fails.
      if (latest.current === mine) {
        setState((was) => (quiet && was.ciar ? was : { phase: 'error', ciar: null, error: e?.message || null }));
      }
    }
  }, [areaId, readCiar]);

  useEffect(() => {
    load(false);
    return () => { latest.current += 1; };
  }, [load]);

  const reload = useCallback(() => load(true), [load]);
  useIncidentChannel(areaId);
  useLiveEvents(reload, 'incident_closed', 'post_incident_report_added');

  const { ciar } = state;
  const every = ciar?.state === 'writing'
    ? WRITING_MS
    : ciar?.state === 'failed' && ciar.reason !== 'no_ai_key' ? FAILED_MS : null;
  useEffect(() => {
    if (!every) return undefined;
    const timer = setInterval(() => { if (!document.hidden) reload(); }, every);
    return () => clearInterval(timer);
  }, [every, reload]);

  return { ...state, reload, retry: () => load(false) };
}
