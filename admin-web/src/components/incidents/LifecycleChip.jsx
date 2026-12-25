import { statusLabel } from '../../lib/status.js';
import { useFlash } from '../ui/useFlash.js';

/* An Area's status in the PRD's fixed vocabulary (REPLIT (MAIN) 04 ·
 * Lifecycle chip): amber needs a decision or a record, blue is acknowledged,
 * red is under way, green is out, grey has left the live feed. The word
 * carries the meaning; the tint and dot only reinforce it. It flashes once
 * when it changes (v1.12.63). */
const TONE = {
  reported: 'warn',
  post_incident_report: 'warn',
  verified: 'info',
  acknowledged: 'info',
  en_route: 'danger',
  arrived: 'danger',
  fire_out: 'ok',
  closed: 'neutral',
  rejected: 'neutral',
  declined: 'neutral',
  merged: 'neutral',
};

/// `ciarPending`: every team's report is in, and only the CIAR is left.
export default function LifecycleChip({ status, ciarPending = false }) {
  const chip = useFlash(status);
  return (
    <span ref={chip} className={`web-chip web-chip--${TONE[status] ?? 'neutral'}`}>
      {statusLabel({ status, ciar_pending: ciarPending })}
    </span>
  );
}
