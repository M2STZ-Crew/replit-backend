import { t } from '../../i18n/i18n.jsx';
import { whenText } from '../../lib/requests.js';

/* Whether an organization's Admin is at the console (04 · Availability chip
 * 826:3217): a dot and a word, "Available" or "AFK since 1:05 PM". `since` is
 * null while available; `short` drops the time where there is no room for it.
 * With `onClick` it is a button, on this Admin's own top bar. */
export default function AvailabilityChip({ since = null, short = false, onClick = null }) {
  const state = since ? t('AFK since {since}', { since: whenText(since) }) : t('Available');
  const inside = (
    <>
      <span className="rpl-availability-dot" aria-hidden="true" />
      {short && since ? 'AFK' : state}
    </>
  );
  const className = `rpl-availability${since ? ' is-afk' : ''}`;
  if (!onClick) return <span className={className}>{inside}</span>;
  const label = t('{state}. Change it in Settings', { state });
  return (
    <button type="button" className={className} onClick={onClick} aria-label={label} title={label}>
      {inside}
    </button>
  );
}
