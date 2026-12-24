import { t } from '../i18n/i18n.jsx';
/// Labels and colours for public.area_status, shared by every console screen.
///
/// v11 renames the operator-facing set (Section 2.5) and drops 'dispatched':
/// v12: Accept verifies (Reported -> Verified); the first responder moves it to
/// On route. Either way there
/// is no step between the two to label. 'post_incident_report' is the wait
/// between fire out and the team captain filing; 'closed' is terminal.
/// Pass 6 (REPLIT (MAIN) 04 · Lifecycle chip; PRD v13 §4.5.1, §19.2): the
/// org's digital "seen it, going to check" is now called Acknowledged. The
/// server still sends it as 'verified' (v13 renames the enum, not the act);
/// 'acknowledged' and the new terminal 'declined' are drawn the same way the
/// day the server sends them. A person's identity "Verified" badge is a
/// different thing and keeps its word.
export const STATUS = {
  // 22 Nov 2026 (v1.12.50): "palitan yung 'Reported' to 'To Acknowledge'".
  // The console's word; residents still read Reported.
  reported: { get label() { return t('To acknowledge'); }, color: '#FFB020' },
  verified: { get label() { return t('Acknowledged'); }, color: '#5B93F5' },
  acknowledged: { get label() { return t('Acknowledged'); }, color: '#5B93F5' },
  declined: { get label() { return t('Declined'); }, color: '#9E9E9E' },
  en_route: { get label() { return t('On route'); }, color: '#FF9066' },
  arrived: { get label() { return t('Arrived'); }, color: '#FF544E' },
  fire_out: { get label() { return t('Fire out'); }, color: '#22C55E' },
  post_incident_report: { get label() { return t('Report due'); }, color: '#2DD4BF' },
  closed: { get label() { return t('Closed'); }, color: '#16A34A' },
  rejected: { get label() { return t('Rejected'); }, color: '#9E9E9E' },
  merged: { get label() { return t('Merged'); }, color: '#7E57C2' },
};

export function statusOf(status) {
  return STATUS[status] ?? { label: (status || '—').replace(/_/g, ' '), color: '#8a8a8a' };
}

/// An incident's status in words. Once every team's report is in, it is not
/// due any more: the incident waits only for its CIAR (v1.12.57).
export function statusLabel(inc) {
  if (inc?.status === 'post_incident_report' && inc.ciar_pending) return t('CIAR pending');
  return statusOf(inc?.status).label;
}

/// Mirrors OFF_FEED_STATUSES in app/services/incident.py.
export const OFF_FEED = ['fire_out', 'post_incident_report', 'closed', 'rejected', 'declined', 'merged'];

export const AGENCY_LABEL = {
  get fire_volunteer() { return t('Fire Volunteers'); },
  bfp: 'BFP',
  get police() { return t('Police'); },
  get medical() { return t('Medical'); },
  get barangay() { return t('Barangay'); },
};

/* What is burning, as the first fire team on scene said (v1.12.37): the
 * server's values (app/services/fire_type.py). */
export const FIRE_TYPE = {
  get structural() { return t('Structural'); },
  get electrical() { return t('Electrical'); },
  get vehicular() { return t('Vehicular'); },
  get rubbish() { return t('Rubbish'); },
  get grass() { return t('Grass'); },
  get chemical() { return t('Chemical'); },
};

const FIRE_SUBTYPE = {
  get residential() { return t('Residential'); },
  get commercial() { return t('Commercial'); },
  get industrial() { return t('Industrial'); },
  get high_tension_wire() { return t('High-tension wire'); },
  get transformer() { return t('Transformer'); },
  get entrance_wire() { return t('Entrance wire'); },
  get meter() { return t('Meter'); },
  get motorcycle() { return t('Motorcycle'); },
  get tricycle() { return t('Tricycle'); },
  get sedan() { return t('Sedan'); },
  get suv() { return t('SUV'); },
  get truck() { return t('Truck'); },
  get e_bike() { return t('E-bike'); },
  get e_car() { return t('E-car'); },
};

/// "Structural — Residential", or null while no fire team has said.
export function fireTypeText({ fire_type: type, fire_subtype: subtype } = {}) {
  if (!type) return null;
  const word = FIRE_TYPE[type] ?? type;
  return subtype ? `${word} — ${FIRE_SUBTYPE[subtype] ?? subtype.replaceAll('_', ' ')}` : word;
}

/// v11 removed Admin's manual routing (§2.6.2), and routableAgencies with it:
/// the reporter's selected_agencies already decides which agencies see an
/// incident, and each of them now presses its own Accept.

/// public.alarm_level, the BFP alarm ladder. Positive fire alarm is what a
/// verified fire starts at, set by the first verify; BFP sets every level above.
export const ALARM_LEVEL = {
  get positive_fire_alarm() { return t('Positive fire alarm'); },
  first_alarm: '1st alarm',
  second_alarm: '2nd alarm',
  third_alarm: '3rd alarm',
  fourth_alarm: '4th alarm',
  fifth_alarm: '5th alarm',
  get general_alarm() { return t('General alarm'); },
};

/// The levels a request can name: everything above the initial classification.
export const ASKABLE_ALARM_LEVELS = Object.keys(ALARM_LEVEL).filter((l) => l !== 'positive_fire_alarm');

export function alarmLabel(level) {
  return ALARM_LEVEL[level] ?? (level ? level.replace(/_/g, ' ') : '—');
}

export function since(iso) {
  if (!iso) return '—';
  const mins = Math.floor((Date.now() - new Date(iso).getTime()) / 60000);
  if (mins < 1) return 'just now';
  if (mins < 60) return `${mins}m`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h ${mins % 60}m`;
  return `${Math.floor(hrs / 24)}d`;
}

/// "Just now", "1 min ago", "9 min ago", "2 h ago", "3 d ago" — the age a
/// row's Updated column reads in (04 · Incident row).
export function ago(iso) {
  if (!iso) return '—';
  const mins = Math.floor((Date.now() - new Date(iso).getTime()) / 60000);
  if (mins < 1) return t('Just now');
  if (mins < 60) return t('{mins} min ago', { mins });
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return t('{hrs} h ago', { hrs });
  return t('{days} d ago', { days: Math.floor(hrs / 24) });
}

export function when(iso) {
  if (!iso) return '—';
  return new Date(iso).toLocaleString(undefined, {
    day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit',
  });
}
