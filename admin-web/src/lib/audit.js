import { agencyLabel } from '../auth.jsx';
import { t } from '../i18n/i18n.jsx';
import { ciarWord } from './ciarWords.js';
import { fireName } from './place.js';
import { requestWhat } from './requests.js';
import { alarmLabel, fireTypeText } from './status.js';
import { WATER_STATUS } from './water.js';

/* The audit log in words (REPLIT (MAIN) 10 · A64, A65): what an entry did, what
 * it adds to that, and who did it. The Audit log page and a report's Audit
 * trail read the same ones, and the CIAR's Part IV says them too
 * (app/services/incident_records.py). */

export const CORRECTION = 'incident.correction';

/* Categories come from the action's "<entity>.<verb>" prefix, the naming
 * convention the migration documents. Anything unrecognised is "Other"
 * rather than dropped. */
const CATEGORY = {
  get incident() { return t('Incident'); },
  get area() { return t('Incident'); },
  get alarm() { return t('Alarm'); },
  get field_request() { return t('Request'); },
  get kyc() { return t('Identity'); },
  get hydrant() { return t('Water'); },
  get cistern() { return t('Water'); },
  get water_reading() { return t('Water'); },
  get map_layer() { return t('Map layer'); },
  get user() { return t('Account'); },
  get account() { return t('Account'); },
  get report() { return t('Report'); },
  get report_strike() { return t('Prank report'); },
  get dispatch() { return t('Dispatch'); },
  get affiliate() { return t('Affiliation'); },
  get organization() { return t('Organization'); },
  // Written once each, on 25 December 2026, by the clean-ups themselves.
  get incidents() { return t('Incident'); },
  get audit() { return t('Audit log'); },
};
// About a fire's record rather than the fire.
const ON_RECORD = {
  get 'incident.post_incident_report'() { return t('Report'); },
  get 'incident.report_let_off'() { return t('Report'); },
  get 'incident.ciar_locked'() { return t('Report'); },
  get 'incident.close'() { return t('Report'); },
  get [CORRECTION]() { return t('Correction'); },
};
export function categoryOf(action = '') {
  return ON_RECORD[action] ?? CATEGORY[action.split('.')[0]] ?? t('Other');
}

const VERB = {
  get 'incident.route'() { return t('Routed to agencies'); },
  get 'incident.accept'() { return t('Acknowledged'); },
  get 'incident.verify'() { return t('Acknowledged'); },
  get 'incident.accept.participate'() { return t('Also acknowledged'); },
  get 'incident.en_route'() { return t('First unit on the way'); },
  get 'incident.self_dispatch'() { return t('Joined the response'); },
  get 'incident.withdraw'() { return t('Left the response'); },
  get 'incident.open_again'() { return t('Nobody going any more'); },
  get 'incident.arrived'() { return t('Arrived on scene'); },
  get 'incident.fire_type'() { return t('Set the fire type'); },
  get 'incident.under_control'() { return t('Declared under control'); },
  get 'incident.under_control_withdrawn'() { return t('Withdrew under control'); },
  get 'incident.resolve'() { return t('Marked fire out'); },
  get 'incident.reject'() { return t('Rejected the report'); },
  get 'incident.decline'() { return t('Declined: no fire found'); },
  get 'incident.post_incident_report'() { return t('Sent the post-incident report'); },
  get 'incident.report_let_off'() { return t('Stopped waiting for a team’s report'); },
  get 'incident.close'() { return t('Closed without a CIAR'); },
  get 'incident.ciar_locked'() { return t('CIAR locked'); },
  get [CORRECTION]() { return t('Correction'); },
  get 'area.merge'() { return t('Merged a duplicate into this fire'); },
  get 'area.keep_separate'() { return t('Kept apart from a nearby fire'); },
  get 'alarm.request'() { return t('Asked BFP to raise the alarm'); },
  get 'alarm.raise'() { return t('Raised the alarm'); },
  get 'alarm.execute'() { return t('Raised the alarm, as asked'); },
  get 'alarm.reject'() { return t('Declined the alarm request'); },
  get 'alarm.cancel'() { return t('Cancelled the alarm request'); },
  get 'alarm.delete'() { return t('Deleted the alarm request'); },
  get 'field_request.create'() { return t('Asked for help on scene'); },
  get 'field_request.answer'() { return t('Answered a request'); },
  get 'water_reading.create'() { return t('Used a water source'); },
  get 'hydrant.override'() { return t('Checked a hydrant'); },
  get 'hydrant.override_cleared'() { return t('Took back a hydrant check'); },
  get 'cistern.override'() { return t('Checked a cistern'); },
  get 'cistern.override_cleared'() { return t('Took back a cistern check'); },
  get 'kyc.approve'() { return t('Approved an ID'); },
  get 'kyc.reject'() { return t('Rejected an ID'); },
  get 'map_layer.create'() { return t('Added a place to the map'); },
  get 'map_layer.update'() { return t('Edited a place on the map'); },
  get 'map_layer.delete'() { return t('Deleted a place from the map'); },
  get 'map_layer.request_approve'() { return t('Approved a water request'); },
  get 'report_strike.give'() { return t('Marked a prank report'); },
  get 'report_strike.confirm'() { return t('Confirmed a strike'); },
  get 'report_strike.decline'() { return t('Did not confirm a strike'); },
  get 'report_strike.appeal'() { return t('Appealed a strike'); },
  get 'report_strike.appeal_upheld'() { return t('Kept a strike on appeal'); },
  get 'report_strike.appeal_overturned'() { return t('Removed a strike on appeal'); },
  get 'affiliate.accept'() { return t('Accepted an affiliate'); },
  get 'affiliate.decline'() { return t('Declined an affiliate'); },
  get 'affiliate.suspend'() { return t('Suspended an affiliate'); },
  get 'affiliate.revoke'() { return t('Revoked an affiliate'); },
  get 'affiliate.restore'() { return t('Restored an affiliate'); },
  get 'affiliate.delete'() { return t('Deleted an affiliate'); },
  get 'organization.away'() { return t('Away from the console (AFK)'); },
  get 'organization.available'() { return t('Back at the console'); },
  get 'organization.city'() { return t('Set an organization’s city'); },
  get 'account.delete_requested'() { return t('Asked to delete their account'); },
  get 'account.deleted'() { return t('Deleted an account'); },
  get 'account.restore'() { return t('Restored an account'); },
  get 'user.create'() { return t('Created an account'); },
  get 'user.admin_registered'() { return t('Set up an Admin account'); },
  get 'user.admin_created'() { return t('Created an Admin account'); },
  get 'user.admin_updated'() { return t('Edited an Admin account'); },
  get 'user.admin_email_set'() { return t('Set an Admin’s email'); },
  get 'user.admin_password_link'() { return t('Sent an Admin a password link'); },
  get 'user.admin_deactivated'() { return t('Turned off an Admin account'); },
  get 'user.admin_reactivated'() { return t('Turned on an Admin account'); },
  get 'user.coordinator_created'() { return t('Created a Coordinator account'); },
  get 'user.coordinator_updated'() { return t('Edited a Coordinator account'); },
  get 'user.coordinator_moved'() { return t('Moved a Coordinator'); },
  get 'user.coordinator_email_set'() { return t('Set a Coordinator’s email'); },
  get 'user.coordinator_password_link'() { return t('Sent a Coordinator a password link'); },
  get 'user.coordinator_deactivated'() { return t('Turned off a Coordinator account'); },
  get 'user.coordinator_reactivated'() { return t('Turned on a Coordinator account'); },
  get 'user.responder_created'() { return t('Created a Responder account'); },
  get 'user.responder_updated'() { return t('Edited a Responder account'); },
  get 'user.responder_moved'() { return t('Moved a Responder'); },
  get 'user.responder_email_set'() { return t('Set a Responder’s email'); },
  get 'user.responder_password_link'() { return t('Sent a Responder a password link'); },
  get 'user.responder_password_reset'() { return t('Reset a Responder’s password'); },
  get 'user.responder_deactivated'() { return t('Turned off a Responder account'); },
  get 'user.responder_reactivated'() { return t('Turned on a Responder account'); },
  get 'incidents.old_fires_made_practice'() { return t('Moved old test fires to practice'); },
  get 'audit.false_entries_removed'() { return t('Moved false entries out of the log'); },
};
export function labelOf(action = '') {
  if (VERB[action]) return VERB[action];
  const words = (action.split('.').slice(1).join(' ') || action).replace(/_/g, ' ');
  return words.charAt(0).toUpperCase() + words.slice(1);
}

// What an edit changed, named on its entry.
const FIELD = {
  get full_name() { return t('name'); },
  get title() { return t('title'); },
  get mobile() { return t('mobile'); },
};
const KIND = {
  get water() { return t('Water'); },
  get equipment() { return t('Equipment'); },
  get backup() { return t('Backup'); },
};
const ANSWER = {
  get acknowledged() { return t('acknowledged'); },
  get accepted() { return t('accepted'); },
  get declined() { return t('declined'); },
  get done() { return t('done'); },
  get cancelled() { return t('taken back'); },
};
const SOURCE = {
  get hydrant() { return t('Hydrant'); },
  get cistern() { return t('Cistern'); },
  get body_of_water() { return t('Body of water'); },
};

const joined = (...parts) => parts.filter(Boolean).join(' · ') || null;

/* Which place on the map was edited or deleted (server v1.12.74): "Hydrant ·
 * H-074". The layers by their tables. */
const LAYER = {
  get hydrants() { return t('Hydrant'); },
  get underground_cisterns() { return t('Cistern'); },
  get bodies_of_water() { return t('Body of water'); },
  get evacuation_sites() { return t('Evacuation site'); },
  get risk_zones() { return t('Risk area'); },
  get facilities() { return t('Station or hospital'); },
};
const mapEntry = (m) => joined(LAYER[m.table], m.name);
const levelAnd = (m, before, after) => {
  const level = after.requested_alarm_level ?? after.alarm_level;
  return joined(level ? alarmLabel(level) : null, after.justification ?? m.notes);
};
const strike = (m) => joined(
  m.step ? t('Strike {step}', { step: m.step }) : null,
  m.by_giver ? t('decided by who gave it') : null,
);
const checkFound = (m, before, after) => joined(WATER_STATUS[after.ground_truth_status]?.label, m.notes);

/// "H-074, worked": a water source a team drew from.
export function sourceWorked(name, worked) {
  if (worked == null || !name) return name ?? null;
  return worked ? t('{name}, worked', { name }) : t('{name}, did not work', { name });
}

/* What each action adds, from what its entry kept: metadata, and the state
 * before and after. */
// Why a crew left a fire it was going to (app/services/crews.py).
const LEFT = {
  get another_fire() { return t('Went to another fire'); },
  get cannot_come() { return t('Can’t come'); },
  get account_off() { return t('Account deactivated'); },
  get organization_suspended() { return t('Organization suspended'); },
  get organization_revoked() { return t('Organization revoked'); },
};

const DETAIL = {
  'incident.route': (m) => (Array.isArray(m.routes)
    ? m.routes.map((x) => `${agencyLabel(x.agency)}${x.organization_name ? ` (${x.organization_name})` : ''}`).join(', ')
    : null),
  'incident.self_dispatch': (m) => m.vehicle_name,
  'incident.withdraw': (m) => LEFT[m.why],
  'incident.arrived': (m) => {
    if (m.detected !== 'gps') return null;
    return m.distance_m == null
      ? t('By GPS')
      : t('By GPS, {metres} m from the fire', { metres: Math.round(m.distance_m) });
  },
  'incident.fire_type': (m, before, after) => {
    const now = fireTypeText(after);
    const was = fireTypeText(before);
    return now && was && was !== now ? t('{now} (was {was})', { now, was }) : now;
  },
  'incident.reject': (m) => m.reason,
  'incident.decline': (m) => m.narrative,
  'incident.post_incident_report': (m, before, after) => joined(
    after.false_alarm ? t('False alarm') : null,
    Array.isArray(after.units) ? after.units.join(', ') : null,
  ),
  'incident.report_let_off': (m) => {
    const why = m.reason || t('None came within {days} days', { days: m.days });
    return m.team ? `${m.team}: ${why}` : why;
  },
  'incident.ciar_locked': (m) => joined(
    m.reference ? t('{reference} locked', { reference: m.reference }) : null,
    m.closed_the_incident ? t('{fire} closed', { fire: fireName(m.designation) }) : null,
  ),
  'area.merge': (m) => fireName(m.merged_designation),
  'alarm.request': levelAnd,
  'alarm.raise': levelAnd,
  'alarm.execute': levelAnd,
  'field_request.create': (m) => {
    const what = joined(KIND[m.kind], requestWhat(m));
    return m.to_organization ? t('{what} · sent to {organization}', { what, organization: m.to_organization }) : what;
  },
  'field_request.answer': (m) => {
    const said = [KIND[m.kind], ANSWER[m.after]].filter(Boolean).join(': ');
    return m.note ? `${said} (${m.note})` : said;
  },
  'water_reading.create': (m) => sourceWorked(SOURCE[m.source_type], m.worked ?? (m.level_pct == null ? null : m.level_pct > 0)),
  'map_layer.create': mapEntry,
  'map_layer.update': mapEntry,
  'map_layer.delete': mapEntry,
  'hydrant.override': checkFound,
  'cistern.override': checkFound,
  'report_strike.give': strike,
  'report_strike.confirm': strike,
  'report_strike.decline': strike,
  'report_strike.appeal': strike,
  'report_strike.appeal_upheld': strike,
  'report_strike.appeal_overturned': strike,
};

/* "Fire type: Structural — Commercial (was Structural — Residential). CIAR
 * IR-2026-00142 unchanged.", then why. A narrative is too long to quote, so it
 * has no "was". */
function correctionLines(m) {
  const field = m.label ? ciarWord(m.label) : m.field;
  const said = m.was
    ? t('{field}: {now} (was {was}).', { field, now: m.now, was: m.was })
    : t('{field}: {now}.', { field, now: m.now });
  const unchanged = m.reference
    ? t('CIAR {reference} unchanged.', { reference: m.reference })
    : t('CIAR unchanged.');
  return [`${said} ${unchanged}`, m.reason ? t('Why: {reason}', { reason: m.reason }) : null].filter(Boolean);
}

/// What an entry adds to its action, a line each; none for most.
export function detailLines(r) {
  const m = r.metadata ?? {};
  if (r.action === CORRECTION) return correctionLines(m);
  const own = DETAIL[r.action]?.(m, r.before_state ?? {}, r.after_state ?? {});
  if (own) return [own];
  if (/^(affiliate|organization|user\.admin)/.test(r.action ?? '') && m.organization) {
    return [joined(m.organization, m.notes ?? m.note)];
  }
  if (m.notes) return [m.notes];
  const account = m.responder ?? m.coordinator ?? m.admin;
  if (account) {
    const changed = (m.changed ?? []).map((key) => FIELD[key] ?? key).join(', ');
    return [joined(account, m.moved_to ? t('to {org}', { org: m.moved_to }) : null, changed)];
  }
  return [];
}

export const shortId = (id) => (id ? String(id).slice(0, 8) : '—');

const ROLE = {
  get admin() { return t('Admin'); },
  get sub_admin() { return t('Coordinator'); },
  get response_team() { return t('Responder'); },
  get general_user() { return t('Citizen'); },
};
export const roleName = (role) => (role ? ROLE[role] ?? role : null);

/* Who acted: a staff member by name and organisation, with their role then;
 * otherwise the role and agency, or the system. */
export function actorOf(r) {
  const role = roleName(r.actor_role) ?? t('System');
  if (r.actor_name) {
    const org = r.actor_organization || (r.actor_agency ? agencyLabel(r.actor_agency) : null);
    return [r.actor_name, org, role].filter(Boolean).join(' · ');
  }
  const who = r.actor_agency
    ? agencyLabel(r.actor_agency)
    : r.actor_user_id ? t('Account {shortId}', { shortId: shortId(r.actor_user_id) }) : t('Automatic');
  return `${role} · ${who}`;
}

/// What an entry about no incident was about: "map layer 1a2b3c4d".
export function targetOf(r) {
  return r.entity_type ? `${r.entity_type.replace(/_/g, ' ')} ${shortId(r.entity_id)}` : null;
}

const CLOCK = new Intl.DateTimeFormat('en-PH', {
  timeZone: 'Asia/Manila', hour: 'numeric', minute: '2-digit', second: '2-digit',
});
const DAY = new Intl.DateTimeFormat('en-PH', { timeZone: 'Asia/Manila', day: 'numeric', month: 'short' });

/// "10:31:05 PM", or "Nov 28, 10:31:05 PM" on another day.
export function timeOf(iso) {
  const at = new Date(iso);
  return DAY.format(at) === DAY.format(new Date()) ? CLOCK.format(at) : `${DAY.format(at)}, ${CLOCK.format(at)}`;
}
