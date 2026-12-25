import { t } from '../i18n/i18n.jsx';

/* A water source's status, and who last checked it, for the list and the
 * details on both maps. A row carries its `kind`: 'hydrant', 'cistern' or
 * 'water' (a body of water).
 *
 * v1.12.60 (25 Dec 2026: "unverified (and make all the hydrants unverified
 * because they need to verify it), functional, and non-functional only"): a
 * check on site says a hydrant or cistern works, and counts for 6 months. A
 * body of water is accessible or restricted. The server's names are older. */
export const WATER_STATUS = {
  unknown: { get label() { return t('Unverified'); }, tone: 'neutral' },
  operational: { get label() { return t('Functional'); }, tone: 'info' },
  non_operational: { get label() { return t('Non-functional'); }, tone: 'danger' },
};

/// What a hydrant's or cistern's last check found, by the server's name.
export function foundOf(row) {
  const value = row.effective_status ?? row.status;
  return WATER_STATUS[value] ? value : 'unknown';
}

export function waterStatusOf(row) {
  if (row.kind === 'water') {
    return row.is_accessible ? { label: t('Accessible'), tone: 'info' } : { label: t('Restricted'), tone: 'warn' };
  }
  return WATER_STATUS[foundOf(row)];
}

const WHEN = new Intl.DateTimeFormat('en-PH', {
  timeZone: 'Asia/Manila', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit',
});

export const when = (iso) => {
  if (!iso) return null;
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? null : WHEN.format(d);
};

/// "Dec 25, 10:12 AM · Malibay VFB": the last check of a hydrant or cistern,
/// or null when nobody has checked it.
export function checkOf(row) {
  const at = when(row.ground_truth_at);
  if (!at) return null;
  const by = row.checked_by_org || row.checked_by_name;
  const check = by ? t('{at} · {by}', { at, by }) : at;
  return row.verified ? check : t('{check}, over 6 months ago', { check });
}
