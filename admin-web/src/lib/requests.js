import { t } from '../i18n/i18n.jsx';
import { PERM, can, governsAll } from './access.js';
import { distanceText, fireAt, fireName } from './place.js';
import { OFF_FEED, ago, alarmLabel } from './status.js';
import { WATER_STATUS, foundOf } from './water.js';

/* Requests for help on a fire (REPLIT (MAIN) 10 · A40 to A46, A26p, A72): one
 * set of rules and words for the Requests page, the sidebar's count, the
 * Dashboard's card and an incident's page. Two kinds are read side by side:
 *
 *   field  water, equipment or backup (GET /field-requests). Asked on scene of
 *          an organization's own Admins, or, with `to_organization_id`, by one
 *          organization of another's.
 *   alarm  an alarm escalation (GET /alarm-requests), which BFP answers.
 *
 * What an Admin may answer is checked again by the server. */

const FIELD_STATUS = {
  sent: { get label() { return t('Waiting'); }, tone: 'warn' },
  acknowledged: { get label() { return t('Acknowledged'); }, tone: 'info' },
  accepted: { get label() { return t('Accepted'); }, tone: 'ok' },
  done: { get label() { return t('Done'); }, tone: 'ok' },
  declined: { get label() { return t('Declined'); }, tone: 'neutral' },
  cancelled: { get label() { return t('Cancelled'); }, tone: 'neutral' },
};
const ALARM_STATUS = {
  pending: { get label() { return t('Pending'); }, tone: 'warn' },
  approved: { get label() { return t('Approved'); }, tone: 'ok' },
  rejected: { get label() { return t('Rejected'); }, tone: 'neutral' },
  cancelled: { get label() { return t('Cancelled'); }, tone: 'neutral' },
};
const URGENCY = {
  high: { get label() { return t('High'); }, tone: 'danger' },
  medium: { get label() { return t('Medium'); }, tone: 'warn' },
  low: { get label() { return t('Low'); }, tone: 'neutral' },
};
export const URGENCIES = ['low', 'medium', 'high'];

export const FIELD_ICON = { water: 'water-drop', equipment: 'construction', backup: 'group-add' };

/* Who backup is asked of (A44). Firefighter goes to both fire services. */
export const BACKUP = [
  {
    key: 'fire_volunteer',
    agencies: ['fire_volunteer', 'bfp'],
    icon: 'incidents',
    get label() { return t('Firefighter'); },
    get whose() { return t('Fire Volunteer and BFP Admins'); },
  },
  {
    key: 'medical',
    agencies: ['medical'],
    icon: 'medical',
    get label() { return t('Medical'); },
    get whose() { return t('Medical Admins'); },
  },
  {
    key: 'police',
    agencies: ['police'],
    icon: 'police',
    get label() { return t('Police'); },
    get whose() { return t('Police Admins'); },
  },
  {
    key: 'barangay',
    agencies: ['barangay'],
    icon: 'barangay',
    get label() { return t('Barangay Tanod'); },
    get whose() { return t('Barangay Admins'); },
  },
];

export function backupOf(agency) {
  return BACKUP.find((b) => b.agencies.includes(agency)) ?? null;
}

/* ── Whose it is, and whether it still waits ─────────────────────────────── */

/// The incident ended: nothing on it is waiting any more.
export function isOver(r) {
  return OFF_FEED.includes(r.area_status);
}

/// Asked and not settled yet, on an incident that goes on.
export function isOpen(r) {
  return ['sent', 'acknowledged', 'pending'].includes(r.status) && !isOver(r);
}

const ourId = (access) => access?.organization?.id ?? null;
const acts = (access) => (access?.permissions?.length ?? 0) > 0;

/// This organization asked another one.
export function askedByUs(access, r) {
  const us = ourId(access);
  return Boolean(us && r.to_organization_id && r.organization_id === us);
}

/// Whether this Admin may answer it: its organization was asked, or it acts
/// for every organization. Nobody answers what they asked themselves.
export function mayAnswer(access, r) {
  if (!acts(access)) return false;
  if ((r.to_organization_id ?? r.organization_id) === ourId(access)) return true;
  return governsAll(access) && !askedByUs(access, r);
}

/// Whether this Admin sets the alarm level: BFP's, or the system account.
export function decidesAlarms(access) {
  return can(access, PERM.DECIDE_ALARM) || access?.variant === 'system';
}

/// Whether an alarm escalation is for this Admin's station to answer: its fire
/// alerted it (server v1.12.69). BFP of another city sees it without a sound or
/// a count, and may still answer.
export function isForUs(r) {
  return r.alerted !== false;
}

/// Whether this Admin's organization can ask others for help.
export function asksOthers(access) {
  return Boolean(ourId(access)) && acts(access);
}

/// How many requests wait for this Admin: the sidebar's count and the
/// Dashboard's "Requests to answer".
export function countWaiting(access, { alarms = [], fields = [] }) {
  const toAnswer = fields.filter((r) => r.status === 'sent' && isOpen(r) && mayAnswer(access, r));
  const toDecide = decidesAlarms(access) ? alarms.filter((r) => isOpen(r) && isForUs(r)) : [];
  return toAnswer.length + toDecide.length;
}

/// An alarm escalation's key on the Requests page, which opens it from anywhere.
export const alarmKey = (r) => `alarm:${r.id}`;

/* Both kinds as the page lists them, whatever waits first, then the newest.
 * `sent` is what this organization asked of others; `recent` was answered in
 * the last two days, and stays beside the open ones that long (A42, A44). */
const RECENT_MS = 2 * 24 * 60 * 60 * 1000;

export function requestItems(access, me, { alarms = [], fields = [] }) {
  const us = ourId(access);
  const decides = decidesAlarms(access);
  const recent = (iso) => Boolean(iso) && Date.now() - new Date(iso).getTime() < RECENT_MS;
  const items = [
    ...alarms.map((r) => {
      const open = isOpen(r);
      const ours = (me?.id && r.requested_by === me.id) || (us && r.requested_by_organization_id === us);
      return {
        key: alarmKey(r),
        type: 'alarm',
        kind: 'alarm',
        r,
        open,
        waiting: open && decides && isForUs(r),
        sent: Boolean(ours) && !decides,
        recent: r.status !== 'pending' && recent(r.reviewed_at),
      };
    }),
    ...fields.map((r) => {
      const open = isOpen(r);
      const settled = !['sent', 'acknowledged'].includes(r.status);
      return {
        key: `field:${r.id}`,
        type: 'field',
        kind: r.kind,
        r,
        open,
        waiting: open && r.status === 'sent' && mayAnswer(access, r),
        sent: askedByUs(access, r),
        recent: settled && recent(r.answered_at),
      };
    }),
  ];
  return items.sort((a, b) => (Number(b.waiting) - Number(a.waiting))
    || (new Date(b.r.created_at) - new Date(a.r.created_at)));
}

/* ── Words ───────────────────────────────────────────────────────────────── */

const CLOCK = new Intl.DateTimeFormat('en-PH', { timeZone: 'Asia/Manila', hour: 'numeric', minute: '2-digit' });
const CLOCK_S = new Intl.DateTimeFormat('en-PH', {
  timeZone: 'Asia/Manila', hour: 'numeric', minute: '2-digit', second: '2-digit',
});
const DATE = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Manila' });
const DAY = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Manila', day: 'numeric', month: 'short' });

export const clock = (iso) => (iso ? CLOCK.format(new Date(iso)) : '—');
export const clockSeconds = (iso) => (iso ? CLOCK_S.format(new Date(iso)) : '—');

/// "9:54 PM" today, "Yesterday", then "3 Dec", by Manila's calendar.
export function dayOrClock(iso) {
  if (!iso) return '—';
  const at = new Date(iso);
  const day = DATE.format(at);
  if (day === DATE.format(new Date())) return CLOCK.format(at);
  if (day === DATE.format(new Date(Date.now() - 24 * 60 * 60 * 1000))) return t('Yesterday');
  return DAY.format(at);
}

/// The same inside a sentence: "Asked BFP Pasay · yesterday".
export function whenText(iso) {
  const text = dayOrClock(iso);
  return text === t('Yesterday') ? t('yesterday') : text;
}

export function urgencyOf(urgency) {
  return URGENCY[urgency] ?? { label: urgency || '—', tone: 'neutral' };
}

/// Its status chip. What this organization asked is pending while the others
/// have it; what waits here is waiting.
export function statusChip(item) {
  const { r, type, sent } = item;
  if (type === 'alarm') {
    if (r.status === 'pending' && isOver(r)) return { label: t('Not answered'), tone: 'neutral' };
    return ALARM_STATUS[r.status] ?? { label: (r.status || '—').replace(/_/g, ' '), tone: 'neutral' };
  }
  if (r.status === 'sent') {
    if (isOver(r)) return { label: t('Not answered'), tone: 'neutral' };
    if (sent) return { label: t('Pending'), tone: 'warn' };
  }
  return FIELD_STATUS[r.status] ?? { label: (r.status || '—').replace(/_/g, ' '), tone: 'neutral' };
}

/// "2,000 L": the amount as typed, its unit short.
function amountText(amount) {
  return amount
    .replace(/\s*\b(?:litres?|liters?|litro)\b/i, ' L')
    .replace(/\s*\bgallons?\b/i, ' gal')
    .trim();
}

/// A long request in a title: whole words, about a line.
function brief(text, most = 48) {
  if (text.length <= most) return text;
  return `${text.slice(0, most).replace(/\s+\S*$/, '')}…`;
}

/// "Need water · 2,000 L", "Need equipment · Extension ladder", "Need backup ·
/// Medical".
export function requestTitle(r) {
  if (r.kind === 'water') {
    return r.amount ? t('Need water · {amount}', { amount: amountText(r.amount) }) : t('Need water');
  }
  if (r.kind === 'backup') {
    const agency = backupOf(r.backup_agency)?.label;
    return agency ? t('Need backup · {agency}', { agency }) : t('Need backup');
  }
  return r.equipment
    ? t('Need equipment · {equipment}', { equipment: brief(r.equipment) })
    : t('Need equipment');
}

/// Either kind's title and icon, as a list or an incident shows it.
export function itemTitle({ type, r }) {
  return type === 'alarm'
    ? t('Alarm escalation · {level}', { level: alarmLabel(r.requested_alarm_level) })
    : requestTitle(r);
}
export const itemIcon = ({ type, r }) => (type === 'alarm' ? 'escalate' : FIELD_ICON[r.kind] ?? 'requests');

/// What was asked, alone: "2,000 L", "Extension ladder", "Medical".
export function requestWhat(r) {
  if (r.kind === 'water') return r.amount ? amountText(r.amount) : '—';
  if (r.kind === 'backup') return backupOf(r.backup_agency)?.label ?? '—';
  return r.equipment || '—';
}

/// "Near F. Victor St., Brgy 76, Pasay": the fire it is about. The name says
/// its barangay and city since server v1.12.45.
export function requestPlace(r) {
  return fireName(r.area_designation) || t('Location not recorded');
}

const askerOf = (r) => r.requested_by_name || t('A Coordinator');

const ROLE = {
  get sub_admin() { return t('Coordinator'); },
  get response_team() { return t('Responder'); },
  get admin() { return t('Admin'); },
};
export const roleOf = (role) => ROLE[role] ?? null;

/// Who sent it, as its detail names them: the unit on scene, or the other
/// organization.
export function senderOf(r) {
  return r.to_organization_id ? r.organization_name || t('Another organization') : askerOf(r);
}

/// Who asked and who was asked, from where this Admin sits, and how the second
/// is said aloud after the first: "Ana Cruz", "you", "asked you". A sentence of
/// its own, because Tagalog's "you" is another word in it (v1.12.73).
export function fromTo(access, me, { type, r }) {
  const us = ourId(access);
  const asked = (from, organization) => [from, organization, t('asked {organization}', { organization })];
  const askedUs = (from) => [from, t('you'), t('asked you')];
  if (type === 'alarm') return asked(me?.id && r.requested_by === me.id ? t('You') : askerOf(r), 'BFP');
  if (!r.to_organization_id) {
    if (!us || r.organization_id !== us) return asked(askerOf(r), r.organization_name || t('Their Admin'));
    return askedUs(r.requested_by_role === 'sub_admin'
      ? t('{name} (your Coordinator)', { name: askerOf(r) })
      : t('{name} (your Responder)', { name: askerOf(r) }));
  }
  const from = us && r.organization_id === us ? t('You') : r.organization_name || t('Another organization');
  return us && r.to_organization_id === us
    ? askedUs(from)
    : asked(from, r.to_organization_name || t('Another organization'));
}

/* What an incident's timeline says of its alarm escalations (v1.12.73): that
 * BFP was asked, its no, and each level that was set before the one the
 * incident has now, which has a line of its own. */
export function alarmEntries(d, alarms) {
  const who = (...names) => names.filter(Boolean).join(' · ') || null;
  const level = (r) => alarmLabel(r.requested_alarm_level);
  // BFP raising the alarm by itself is kept as a request it answered at once:
  // nobody was asked.
  const byItself = (r) => r.status === 'approved' && r.requested_by === r.reviewed_by
    && r.created_at === r.executed_at;
  // Asked for another level instead: that request says it.
  const replaced = (r) => alarms.some((o) => o.requested_by === r.requested_by && o.created_at === r.reviewed_at);
  // It meets the requests waiting for no more than that too, whose level was
  // never set.
  const wasSet = (r) => byItself(r) || !alarms.some((o) => byItself(o) && o.executed_at === r.executed_at);
  return alarms.flatMap((r) => [
    !byItself(r) && {
      at: r.created_at,
      title: t('Asked BFP for {level}', { level: level(r) }),
      sub: who(r.requested_by_name, r.requested_by_organization_name),
      tone: 'accent',
    },
    r.status === 'rejected' && {
      at: r.reviewed_at,
      title: t('BFP declined {level}', { level: level(r) }),
      sub: who(r.reviewed_by_name, r.reviewed_by_organization_name, r.review_notes),
      tone: 'neutral',
    },
    r.status === 'cancelled' && !replaced(r) && {
      at: r.reviewed_at,
      title: t('Request for {level} taken back', { level: level(r) }),
      sub: who(r.reviewed_by_name, r.reviewed_by_organization_name, r.review_notes),
      tone: 'neutral',
    },
    r.status === 'approved' && r.requested_alarm_level !== d.alarm_level && wasSet(r) && {
      at: r.executed_at ?? r.reviewed_at,
      title: t('Alarm set to {level}', { level: level(r) }),
      sub: who(r.reviewed_by_name, r.reviewed_by_organization_name),
      tone: 'live',
    },
  ]).filter(Boolean);
}

/* An answer already given, after who asked and when. */
const ANSWERED = {
  get approved() { return t('approved'); },
  get rejected() { return t('rejected'); },
  get accepted() { return t('accepted'); },
  get acknowledged() { return t('acknowledged'); },
  get declined() { return t('declined'); },
  get done() { return t('done'); },
  get cancelled() { return t('taken back'); },
};

/* The best answer yet of those it was passed on to. */
const BEST = ['accepted', 'acknowledged', 'sent', 'declined', 'cancelled'];

/// Where it stands, in a few words after who asked (A26): "waiting for you",
/// "BFP Pasay accepted it".
export function requestState(item) {
  const { r, type, sent, waiting, open } = item;
  if (waiting) return t('waiting for you');
  if (open && type === 'alarm') return t('waiting for BFP');
  // Another organization's answer: to what we asked it, or to what it was
  // passed on to.
  const theirs = open && r.passed_on?.length
    ? [...r.passed_on].sort((a, b) => BEST.indexOf(a.status) - BEST.indexOf(b.status))[0]
    : sent && r.to_organization_name && r.status !== 'sent'
      ? { status: r.status, organization_name: r.to_organization_name }
      : null;
  if (theirs) {
    const organization = theirs.organization_name;
    if (theirs.status === 'accepted') return t('{organization} accepted it', { organization });
    if (theirs.status === 'acknowledged') return t('{organization} has seen it', { organization });
    if (theirs.status === 'declined') return t('{organization} declined it', { organization });
    if (theirs.status === 'sent') return t('waiting for {organization}', { organization });
  }
  if (r.status === 'sent' || r.status === 'pending') {
    if (!open) return t('not answered');
    return sent
      ? t('waiting for an answer')
      : t('waiting for {organization}', { organization: r.to_organization_name ?? r.organization_name });
  }
  return ANSWERED[r.status] ?? statusChip(item).label;
}

/// An answer in one line, with its colour and icon: an `organization`'s, on
/// what it was asked or on an on-scene request passed on to it; or a
/// `person`'s, this organization's own Admin.
export function answerLine({ status, organization, person = null, at, note }) {
  const time = whenText(at);
  const withNote = (line) => (note ? t('{answer} — {note}', { answer: line, note }) : line);
  switch (status) {
    case 'done':
      return { tone: 'ok', icon: 'check-circle', text: withNote(t('Marked done by {name} · {time}', { name: person ?? organization, time })) };
    case 'accepted':
    case 'approved':
      return {
        tone: 'ok',
        icon: 'check-circle',
        text: withNote(status === 'approved'
          ? t('Approved by {organization} · {time}', { organization, time })
          : t('Accepted by {organization} · {time}', { organization, time })),
      };
    case 'acknowledged':
      return {
        tone: 'info',
        icon: 'visibility',
        text: person
          ? t('Acknowledged by {name} · {time}', { name: person, time })
          : t('{organization} acknowledged {time} — seen, not yet answered', { organization, time }),
      };
    case 'declined':
    case 'rejected':
      return {
        tone: 'neutral',
        icon: 'block',
        text: withNote(person
          ? t('Declined by {name} · {time}', { name: person, time })
          : t('Declined by {organization} · {time}', { organization, time })),
      };
    case 'cancelled':
      return { tone: 'neutral', icon: 'block', text: withNote(t('Taken back · {time}', { time })) };
    default:
      return { tone: 'warn', icon: 'schedule', text: t('Asked {organization} · {time} — waiting for an answer', { organization, time }) };
  }
}

/* An answered request as its card on the Sent tab says it (A42). */
export function sentCard({ type, r }) {
  if (type === 'alarm') {
    return {
      icon: 'escalate',
      eyebrow: t('Alarm escalation · proposed {level}', { level: alarmLabel(r.requested_alarm_level) }),
      title: t('{fire} escalation', { fire: fireName(r.area_designation) || t('This incident') }),
      meta: t('To {organization} · {time}', { organization: 'BFP', time: whenText(r.created_at) }),
      line: t('Only BFP sets the alarm level'),
      answer: answerLine({ status: r.status, organization: 'BFP', at: r.reviewed_at, note: r.review_notes }),
    };
  }
  const what = {
    water: () => t('{amount} for {fire}', { amount: requestWhat(r), fire: fireAt(r.area_designation) }),
    equipment: () => t('{equipment} for {fire}', { equipment: brief(requestWhat(r)), fire: fireAt(r.area_designation) }),
    backup: () => t('{agency} backup for {fire}', { agency: requestWhat(r), fire: fireAt(r.area_designation) }),
  }[r.kind];
  const need = {
    water: t('Need water'), equipment: t('Need equipment'), backup: t('Need backup'),
  }[r.kind];
  return {
    icon: FIELD_ICON[r.kind] ?? 'requests',
    eyebrow: t('{need} · {urgency} urgency', { need, urgency: urgencyOf(r.urgency).label }),
    title: what?.() ?? requestTitle(r),
    meta: t('To {organization} · {time}', { organization: r.to_organization_name, time: whenText(r.created_at) }),
    line: [
      r.on_behalf_of_name
        ? t('Asked on behalf of {name}, on scene', { name: r.on_behalf_of_name })
        : t('Asked by {name}', { name: askerOf(r) }),
      // Its title holds a line of it.
      r.kind === 'equipment' && r.equipment !== brief(r.equipment) ? r.equipment : null,
    ].filter(Boolean).join(': '),
    answer: answerLine({
      status: r.status, organization: r.to_organization_name, at: r.answered_at, note: r.answer_note,
    }),
  };
}

/// "H-074 · Functional · 120 m · Malibay VFB checked 3 d ago".
export function waterLine(water) {
  const checked = water.checked_at && (water.checked_by_organization
    ? t('{organization} checked {ago}', { organization: water.checked_by_organization, ago: ago(water.checked_at) })
    : t('Checked {ago}', { ago: ago(water.checked_at) }));
  return [
    water.name,
    // One known to be broken or restricted is never the nearest.
    water.source_type === 'body_of_water' ? t('Accessible') : WATER_STATUS[foundOf(water)].label,
    distanceText(water.distance_m),
    checked,
  ].filter(Boolean).join(' · ');
}

/* ── Who can be asked (A43, A44) ─────────────────────────────────────────── */

/// The other organizations with an Admin who could answer, those at their
/// console first.
export function askable(organizations, access) {
  const us = ourId(access);
  return organizations
    .filter((o) => o.id !== us && o.is_active !== false && (o.standing ?? 'active') === 'active'
      && (o.admin_count ?? 0) > 0)
    .sort((a, b) => Number(Boolean(a.away_since)) - Number(Boolean(b.away_since)) || a.name.localeCompare(b.name));
}
