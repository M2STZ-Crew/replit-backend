import { acknowledgedByUs, concerns, governsAll } from '../lib/access.js';

/* What a live message is about, and when a new fire has been answered
 * (v1.12.65). Kept apart from the connection (live/socket.js) and the feed
 * (live/LiveFeed.jsx) that ask, so both can be tested without a browser. */

// Frequent, and of one incident only: heard by a screen that asks for them by
// name, or every screen would read its lists again at each unit's GPS fix.
export const OWN = new Set(['responder_location', 'roll_call', 'water_reading']);

// What goes on around an incident while it stays as it is.
const BESIDE = new Set([...OWN, 'field_request', 'alarm_request']);

/// Whether [message] says that the incident [id] itself moved: a stage, a
/// report that joined, its alarm, a unit, its end.
export function tellsOf(message, id) {
  if (!id || !message || BESIDE.has(message.type)) return false;
  return message.incident_id === id || message.area?.id === id;
}

/// Whether a new incident still waits for this Admin. Its sound says "new
/// incident", so it ends once their organization has acknowledged it, on any
/// computer or phone; for who acts for every organization, once anyone has. One
/// of another city waits for them from when it alerts their station (v1.12.69).
export function waitsForUs(access, incident) {
  if (!concerns(access, incident) || acknowledgedByUs(access, incident)) return false;
  return !(governsAll(access) && incident.status !== 'reported');
}

/// Those of [list] that are new here since the last look: not [known] yet, or
/// [quiet] until now: another city's, which has called this station, or one that
/// asks for this Admin's agency only since a later report (v1.12.71).
export function newIn(access, list, known, quiet) {
  return list.filter((inc) => !known.has(inc.id) || (quiet.has(inc.id) && concerns(access, inc)));
}

/// [list] with each fire [elsewhere] still so where the server couldn't tell
/// this time (null): not knowing is no call.
export function keptQuiet(list, elsewhere) {
  return list.map((inc) => (inc.alerted == null && elsewhere.has(inc.id) ? { ...inc, alerted: false } : inc));
}

/// When a fire called this station: with its report, or later if it was another
/// city's or didn't ask for its agency at first.
export function calledAt(incident) {
  return new Date(incident.alerted_at ?? incident.reported_at).getTime();
}
