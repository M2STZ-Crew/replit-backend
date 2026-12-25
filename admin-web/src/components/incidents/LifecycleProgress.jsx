import { useRef } from 'react';

import { statusLabel } from '../../lib/status.js';
import { t } from '../../i18n/i18n.jsx';

/* How far an Area has come (REPLIT (MAIN) 10 · A23, A26): six steps, the
 * reached ones in coral, the current one named in bold, and the status in
 * words on the right. A terminal outcome off the main path — rejected,
 * merged, declined — is said in words instead of a half-filled bar.
 *
 * v1.12.63, "Fire progress": the steps fill one after another as the page
 * opens, and each later one as crews reach it. */

const STEPS = [
  { key: 'reported', get label() { return t('Reported'); } },
  { key: 'acknowledged', get label() { return t('Acknowledged'); }, also: ['verified'] },
  { key: 'en_route', get label() { return t('On route'); } },
  { key: 'arrived', get label() { return t('Arrived'); } },
  { key: 'fire_out', get label() { return t('Fire out'); }, also: ['post_incident_report'] },
  { key: 'closed', get label() { return t('Closed'); } },
];

function stepOf(status) {
  return STEPS.findIndex((s) => s.key === status || s.also?.includes(status));
}

export default function LifecycleProgress({ status, ciarPending = false }) {
  const at = stepOf(status);
  // How many steps each one waits for, given once: a wait that changed would
  // fill a step again.
  const waits = useRef([]);
  const filled = waits.current.length;
  for (let i = filled; i <= at; i += 1) waits.current.push(i - filled);
  const label = statusLabel({ status, ciar_pending: ciarPending });
  return (
    <div className="rpl-progress">
      <div className="rpl-progress-head">
        <span className="rpl-eyebrow rpl-eyebrow--quiet">{t('Progress')}</span>
        <span className="rpl-progress-now">{label}</span>
      </div>
      {at < 0 ? (
        <p className="rpl-progress-off">{t('This incident left the response as {status}; it has no further steps.', { status: label.toLowerCase() })}</p>
      ) : (
        <ol className="rpl-progress-steps" aria-label={t('Progress: {label}, step {n} of {count}', { label, n: at + 1, count: STEPS.length })}>
          {STEPS.map((s, i) => (
            <li
              key={s.key}
              className={`${i <= at ? 'is-reached' : ''}${i === at ? ' is-current' : ''}`}
              aria-current={i === at ? 'step' : undefined}
            >
              <span className="rpl-progress-bar" aria-hidden="true">
                {i <= at && <span className="rpl-progress-fill" style={{ '--wait': waits.current[i] }} />}
              </span>
              <span className="rpl-progress-label">{s.label}</span>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
