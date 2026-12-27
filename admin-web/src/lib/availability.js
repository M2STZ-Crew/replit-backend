import { t } from '../i18n/i18n.jsx';
import { agencyWord, answersFor } from './access.js';
import { alertedOrg } from './cities.js';
import { askable } from './requests.js';
import { OFF_FEED } from './status.js';

/* Who is at their console (REPLIT (MAIN) 10 · ADM-71 879:9878, ADM-72
 * 879:10094; PRD v13 §4.6.5). Away from keyboard is a courtesy: an Admin
 * switches it, the others see that organization greyed out with an AFK chip,
 * and nothing is blocked. */

/// The other organizations with an Admin, those away first.
export function otherConsoles(organizations, access) {
  const others = askable(organizations, access);
  return [...others.filter((o) => o.away_since), ...others.filter((o) => !o.away_since)];
}

/// Whether a fire still waits for [agency]: it was asked for, and no team of
/// it has acknowledged.
function waitsFor(incident, agency) {
  const teams = answersFor(agency);
  const asked = incident.requested_agencies ?? [];
  const accepted = incident.accepted_agencies ?? [];
  return teams.some((a) => asked.includes(a)) && !teams.some((a) => accepted.includes(a));
}

/// The organizations away from their console that a live fire waits for, each
/// with those fires. Not one of another city that it hasn't alerted (v1.12.69).
export function awayAndAsked(incidents, organizations, access) {
  const live = incidents.filter((i) => !OFF_FEED.includes(i.status));
  return askable(organizations, access)
    .filter((o) => o.away_since)
    .map((organization) => ({
      organization,
      incidents: live.filter((i) => waitsFor(i, organization.agency_type) && alertedOrg(i, organization)),
    }))
    .filter((row) => row.incidents.length > 0);
}

/// "Fire", "Fire and Police", "Fire, Police and Medical".
export function agencyWords(agencies) {
  const words = [...new Set(agencies.map(agencyWord))];
  if (words.length < 2) return words[0] ?? '';
  return t('{list} and {last}', { list: words.slice(0, -1).join(', '), last: words[words.length - 1] });
}
