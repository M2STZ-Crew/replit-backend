import { useState } from 'react';

import { t } from '../../i18n/i18n.jsx';
import { CORRECTION, actorOf, detailLines, labelOf, targetOf, timeOf } from '../../lib/audit.js';

/* Audit entries in time order (REPLIT (MAIN) 10 · A64, A65): when, what, who,
 * and what the entry adds. The Audit log page draws one in each incident's
 * group, and a report's page its own incident's. A correction carries A65's
 * blue edge.
 *
 * A long one shows its latest entries first and the rest when asked.
 * `newestFirst` says which end those are at; `withTarget` names what each
 * entry was about, for the ones about no incident. */
const SHOWN_AT_FIRST = 20;

export default function AuditTimeline({ id, entries, newestFirst = false, withTarget = false }) {
  const [all, setAll] = useState(false);
  const hidden = all ? 0 : Math.max(0, entries.length - SHOWN_AT_FIRST);
  let visible = entries;
  if (hidden > 0) visible = newestFirst ? entries.slice(0, SHOWN_AT_FIRST) : entries.slice(-SHOWN_AT_FIRST);
  const more = hidden > 0 && (
    <li className="rpl-audit-more">
      <button type="button" className="rpl-text-button" onClick={() => setAll(true)}>
        {newestFirst
          ? (hidden === 1 ? t('Show {count} older entry', { count: hidden }) : t('Show {count} older entries', { count: hidden }))
          : (hidden === 1 ? t('Show {count} earlier entry', { count: hidden }) : t('Show {count} earlier entries', { count: hidden }))}
      </button>
    </li>
  );

  return (
    <ol className="rpl-audit-timeline" id={id}>
      {!newestFirst && more}
      {visible.map((r) => {
        const [first, ...others] = detailLines(r);
        const lines = [[withTarget ? targetOf(r) : null, first].filter(Boolean).join(' · '), ...others].filter(Boolean);
        return (
          <li key={r.id} className={`rpl-audit-entry${r.action === CORRECTION ? ' is-correction' : ''}`}>
            <time className="rpl-audit-time" dateTime={r.created_at}>{timeOf(r.created_at)}</time>
            <div className="rpl-audit-what">
              <span className="rpl-cell-title">{labelOf(r.action)}</span>
              <span className="rpl-cell-meta">{actorOf(r)}</span>
              {lines.map((line) => <span key={line} className="rpl-audit-detail">{line}</span>)}
            </div>
            <span className="rpl-audit-code">{r.action}</span>
          </li>
        );
      })}
      {newestFirst && more}
    </ol>
  );
}
