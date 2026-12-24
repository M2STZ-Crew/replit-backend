import { useState } from 'react';

import { t } from '../i18n/i18n.jsx';
import { teamName } from '../lib/access.js';
import { otherConsoles } from '../lib/availability.js';
import { useConsole } from './ConsoleShell.jsx';
import AgencyPlate from './ui/AgencyPlate.jsx';
import AvailabilityChip from './ui/AvailabilityChip.jsx';

/* Who is at the console, across organizations (REPLIT (MAIN) 10 · ADM-72
 * 879:10123; 04 · Org status row 829:3668): three across, those away first
 * and greyed out. Two rows of them until "Show all". */
const FIRST = 6;

export default function OrgConsoles() {
  const { console: access, organizations } = useConsole();
  const [all, setAll] = useState(false);
  const others = otherConsoles(organizations, access);
  if (others.length === 0) return null;
  const shown = all ? others : others.slice(0, FIRST);
  return (
    <section className="rpl-consoles" aria-label={t('Who is at the console')}>
      <ul className="rpl-consoles-list">
        {shown.map((o) => (
          <li key={o.id} className={`rpl-console${o.away_since ? ' is-away' : ''}`}>
            <AgencyPlate agency={o.agency_type} />
            <span className="rpl-org-text">
              <span className="rpl-org-name">{o.name}</span>
              <span className="rpl-org-role">{teamName(o.agency_type)}</span>
            </span>
            <AvailabilityChip since={o.away_since} />
          </li>
        ))}
      </ul>
      {others.length > FIRST && (
        <button type="button" className="rpl-text-button" aria-expanded={all} onClick={() => setAll((was) => !was)}>
          {all ? t('Show fewer') : t('Show all {count} organizations', { count: others.length })}
        </button>
      )}
    </section>
  );
}
