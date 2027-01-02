import { currentLanguage, t } from '../i18n/i18n.jsx';
import { OFF_FEED } from './status.js';
/* What this Admin may do in the console (ARBAC; PRD v13/v14 §4.6; REPLIT
 * (MAIN) 10 · A00 "Four permission variants").
 *
 * The server decides and reports it on GET /auth/me as `console`
 * (app/services/access.py): which variant this Admin is, its organisation,
 * the agencies whose incidents it acts on, and its permissions. The console
 * only draws what those allow; every action is checked again by the server.
 *
 * A server from before multi-organisation Admins sends no `console`. Every
 * Admin could do everything then, so the console falls back to the full
 * Central sidebar, as it always drew it. */

export const PERM = {
  ACKNOWLEDGE: 'incidents.acknowledge',
  DECIDE_OVERLAPS: 'incidents.overlaps',
  COORDINATE: 'incidents.coordinate',
  REVIEW_AFFILIATES: 'affiliates.review',
  REVIEW_IDS: 'verifications.review',
  // Prank-report strikes (v1.12.41): the central hub's, like ID reviews.
  REVIEW_STRIKES: 'strikes.review',
  MANAGE_MAP: 'map.manage',
  // Answer what Coordinators propose for the map (v1.12.66).
  MAP_REQUESTS: 'map.requests',
  // Press fire codes from the incident page (v1.12.46).
  PRESS_CODES: 'codes.press',
  DELETE_WATER: 'water.delete',
  REQUEST_ALARM: 'alarm.request',
  DECIDE_ALARM: 'alarm.decide',
  CREATE_COORDINATORS: 'accounts.coordinators',
  // Responder accounts (v1.12.49); their dispatch stays with Coordinators.
  MANAGE_RESPONDERS: 'accounts.responders',
  // Every organization's Admins (v1.12.75): the central hub's.
  MANAGE_ADMINS: 'accounts.admins',
  MANAGE_ANY_ACCOUNT: 'accounts.any',
  ALL_ORGANIZATIONS: 'organizations.all',
  ALL_RECORDS: 'records.all',
};

const FIRE = ['fire_volunteer', 'bfp'];

const LEGACY = {
  variant: 'system',
  scope: 'central',
  organization: null,
  act_agencies: null,
  permissions: Object.values(PERM),
  legacy: true,
};

/// The signed-in Admin's access, from /auth/me.
export function consoleOf(user) {
  return user?.console ?? LEGACY;
}

export function can(access, permission) {
  return Boolean(access?.permissions?.includes(permission));
}

/// Whether this Admin answers Coordinators' map changes. A testing Admin does,
/// for testing Coordinators, though it can't change the map itself (v1.12.66). A
/// server from before that says only who may do both.
export function answersMapRequests(access) {
  return can(access, PERM.MAP_REQUESTS) || can(access, PERM.MANAGE_MAP);
}

/// Whether this Admin acts for every organisation: the system Admin, and the
/// central hub (Barangay 76) since 9 November 2026, "all admin functions, all
/// in one". The server's AdminAccess.governs_all.
export function governsAll(access) {
  return access?.variant === 'system' || access?.variant === 'central';
}

/// Whether this Admin may cancel or delete an alarm request: it asked, it is
/// an Admin of the asker's (active) organisation, or it acts for every
/// organisation. The server checks the same (alarm_requests._may_withdraw).
export function mayWithdraw(access, me, request) {
  if (!request) return false;
  if (me?.id && me.id === request.requested_by) return true;
  if (governsAll(access)) return true;
  const orgId = access?.organization?.id;
  return Boolean(
    orgId
    && (access.permissions?.length ?? 0) > 0
    && orgId === request.requested_by_organization_id,
  );
}

/// Whether an incident was routed to this Admin: it asked for an agency this
/// organisation answers for (Fire Volunteer and BFP both answer Fire).
export function actsOn(access, incident) {
  if (!access || access.act_agencies == null) return true;
  const asked = incident?.requested_agencies ?? [];
  return access.act_agencies.some((a) => asked.includes(a));
}

/// Whether an incident is this Admin's own business: routed to it, and one that
/// has alerted its station (server v1.12.69). A fire of another city is listed
/// and shown on the map without a sound until it needs help; they may still go.
/// Not known (`alerted` null, or an older server): as before, it is.
export function concerns(access, incident) {
  return actsOn(access, incident) && incident?.alerted !== false;
}

/// The overlaps this Admin is asked to decide: not one of two fires of another
/// city, which its own stations do (v1.12.69).
export function overlapsToDecide(overlaps, incidents) {
  const elsewhere = new Set(incidents.filter((inc) => inc.alerted === false).map((inc) => inc.id));
  return overlaps.filter((o) => !elsewhere.has(o.area_a_id) || !elsewhere.has(o.area_b_id));
}

/// Whether this Admin's organisation has acknowledged the incident. For the
/// system Admin, which has no organisation, whether anyone has.
export function acknowledgedByUs(access, incident) {
  const orgId = access?.organization?.id;
  if (!orgId) return incident?.status !== 'reported';
  if ((incident?.accepted_organization_ids ?? []).includes(orgId)) return true;
  return (incident?.acceptances ?? []).some((a) => a.organization_id === orgId);
}

/// Whether this Admin's organisation has somebody on the way to a fire or at
/// it (server v1.12.70). An older server doesn't say; it refuses by itself.
export function isGoing(access, incident) {
  const going = incident?.going_organization_ids;
  if (!going || access?.variant === 'system') return true;
  return going.includes(access?.organization?.id);
}

/// Whether this Admin acts on a fire from its desk: its organisation is going,
/// or it is the central hub, which has no crews to send (v1.12.70).
export function actsFromHere(access, incident) {
  return governsAll(access) || isGoing(access, incident);
}

/// Why this Admin can't press a fire code on a live fire, or null. The server
/// refuses the same (assert_org_going, under_control.assert_may_declare).
export function codeBlocked(access, incident, code) {
  if (!actsFromHere(access, incident)) return t('Only an organization going to this fire can press codes.');
  // "Fire Out", which the hub too says only from the fire.
  if (code === 'FC-3' && !isGoing(access, incident)) return t('Only those at the fire can say it is out.');
  // FC-2 declares it under control (v1.12.49).
  if (code === 'FC-2' && (!actsOn(access, incident) || incident?.status === 'reported')) {
    return t('Only on an acknowledged fire routed to your organization.');
  }
  return null;
}

/// Why this Admin can't ask BFP to raise a fire's alarm yet, or null: nobody
/// of its own is going, or nobody has said what is burning. The server refuses
/// both (alarm_requests.py).
export function askBlocked(access, incident) {
  if (!actsFromHere(access, incident)) return t('Only an organization going to this fire can ask BFP.');
  if (!incident?.fire_type) return t('You can ask once a fire team on scene says what is burning.');
  return null;
}

/// The "Your org" chip of an incident row (A21, A22): routed and still to
/// acknowledge, routed and acknowledged, or someone else's (view only). The
/// first says "To acknowledge" since v1.12.50: the filter's and the
/// Dashboard card's rule, even where another organisation acknowledged. Once
/// an incident is over there is nothing left to do: it says so (v1.12.59). One
/// that has not alerted this station says which city it is in (v1.12.69).
export function yourOrg(access, incident) {
  if (!actsOn(access, incident)) return { key: 'view', label: t('View only'), tone: 'neutral' };
  if (acknowledgedByUs(access, incident)) return { key: 'acknowledged', label: t('Acknowledged'), tone: 'ok' };
  if (!concerns(access, incident)) {
    return {
      key: 'elsewhere',
      label: incident.city ? t('In {city}', { city: incident.city }) : t('Another city'),
      tone: 'neutral',
    };
  }
  if (OFF_FEED.includes(incident?.status)) return { key: 'passed', label: t('Not acknowledged'), tone: 'neutral' };
  return { key: 'routed', label: t('To acknowledge'), tone: 'accent' };
}

/// Whether the console splits incidents into "Routed to you" and "Other
/// organisations' incidents": only an Admin that does not act on everything.
export function splitsIncidents(access) {
  return access?.act_agencies != null;
}

// "Fire" the agency is also the fire itself in English; Tagalog has a word
// for each.
const fireWord = () => (currentLanguage() === 'tl' ? 'Bumbero' : 'Fire');

const AGENCY_WORD = {
  get fire_volunteer() { return fireWord(); },
  get bfp() { return fireWord(); },
  get police() { return t('Police'); },
  get medical() { return t('Medical'); },
  get barangay() { return t('Barangay'); },
};

const VARIANT_LABEL = {
  get system() { return t('System'); },
  get central() { return t('Central hub'); },
  get fire_volunteer() { return t('Fire Volunteer'); },
  get bfp() { return t('Bureau of Fire Protection'); },
  get police() { return t('Police'); },
  get medical() { return t('Medical'); },
  get barangay() { return t('Barangay'); },
};

/// What an agency is asked for, in a word: "Fire", "Police" …
export function agencyWord(agency) {
  return AGENCY_WORD[agency] ?? t('your agency');
}

/// What this Admin answers for, in the same word.
export function routedWord(access) {
  return agencyWord(access?.organization?.agency_type);
}

/// The agencies a team of [agency] answers for: Fire Volunteer and BFP both
/// answer Fire.
export function answersFor(agency) {
  return FIRE.includes(agency) ? FIRE : [agency];
}

/// What kind of organization it is, written out: "Bureau of Fire Protection".
export function teamName(agency) {
  return VARIANT_LABEL[agency] ?? t('Organization');
}

/// The sidebar's line under the organisation's name (A00): "Police · Admin".
export function roleLine(access) {
  return t('{team} · Admin', { team: VARIANT_LABEL[access?.variant] ?? t('Organization') });
}

/// The eyebrow's variant word: "Fire Volunteer", "Central hub", …
export function variantLabel(access) {
  return VARIANT_LABEL[access?.variant] ?? t('Admin');
}

/// The top bar's line (A21, A25, A46): who this organisation is and what it
/// may act on.
export function scopeLine(access) {
  if (!access || access.legacy) return t('Central hub — you review affiliates and act on every incident');
  const word = routedWord(access);
  switch (access.variant) {
    case 'system':
      return t('System administrator — you can act on every incident');
    case 'central':
      return t('Central hub — every Admin function, on every incident, for every agency');
    case 'bfp':
      return t('BFP — you act on Fire incidents and set the alarm level');
    case 'fire_volunteer':
      return t('Fire Volunteer — you act on incidents that asked for Fire');
    default:
      return t('{team} — you act on incidents that asked for {word}', { team: VARIANT_LABEL[access.variant] ?? word, word });
  }
}

/// The sound categories that ring for this Admin: its own agency's, or every
/// category for an Admin that acts on everything (sound/cues.js).
export function soundCategories(access) {
  const agency = access?.organization?.agency_type;
  if (!agency || access?.act_agencies == null) return ['fire', 'police', 'medical', 'barangay'];
  return [FIRE.includes(agency) ? 'fire' : agency];
}
