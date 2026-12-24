import { t } from '../i18n/i18n.jsx';
import { agencyWords, awayAndAsked } from '../lib/availability.js';
import { fireAt } from '../lib/place.js';
import { useConsole } from './ConsoleShell.jsx';

/* "Pasay Fire Volunteers is AFK" (REPLIT (MAIN) 10 · ADM-72 879:10454): a
 * live fire waits for an organization whose Admin is away from the console.
 * It warns and blocks nothing. `here` is for that fire's own page, which
 * needs no name for it. */
export default function AwayNotice({ incidents, here = false }) {
  const { console: access, organizations } = useConsole();
  const rows = awayAndAsked(incidents, organizations, access);
  if (rows.length === 0) return null;

  const names = rows.map((r) => r.organization.name);
  const fires = [...new Map(rows.flatMap((r) => r.incidents.map((i) => [i.id, i]))).values()];
  const agencies = agencyWords(rows.map((r) => r.organization.agency_type));
  const title = names.length === 1
    ? t('{organization} is AFK', { organization: names[0] })
    : names.length === 2
      ? t('{first} and {second} are AFK', { first: names[0], second: names[1] })
      : t('{count} organizations are AFK', { count: names.length });
  const asked = here
    ? t('This fire asked for {agencies} — their Coordinators can still acknowledge it.', { agencies })
    : fires.length === 1
      ? t('{fire} asked for {agencies} — their Coordinators can still acknowledge it.', { fire: fireAt(fires[0].designation, { start: true }), agencies })
      : t('{count} active fires asked for {agencies} — their Coordinators can still acknowledge them.', { count: fires.length, agencies });

  return (
    <div className="rpl-alert rpl-alert--warn" role="status">
      <span className="rpl-alert-mark" aria-hidden="true">!</span>
      <div className="rpl-alert-text">
        <p className="rpl-alert-title">{title}</p>
        <p className="rpl-alert-body">
          {names.length === 1
            ? t('Their Admin may not be at the console.')
            : t('Their Admins may not be at the console.')}
          {' '}{asked}
        </p>
      </div>
    </div>
  );
}
