import { useEffect, useState } from 'react';

import { api } from '../api/client.js';
import AwayNotice from '../components/AwayNotice.jsx';
import { CityNotice } from '../components/CityDialog.jsx';
import { useConsole } from '../components/ConsoleShell.jsx';
import OrgConsoles from '../components/OrgConsoles.jsx';
import StatisticsPanel from '../components/stats/StatisticsPanel.jsx';
import CountUp from '../components/ui/CountUp.jsx';
import Icon from '../components/ui/Icon.jsx';
import { PageHeader, StatusChip } from '../components/ui/index.js';
import { useLiveFeed, useSurfaceVisit } from '../live/LiveFeed.jsx';
import {
  PERM, acknowledgedByUs, can, concerns, splitsIncidents, variantLabel,
} from '../lib/access.js';
import { countWaiting, decidesAlarms } from '../lib/requests.js';
import { useLiveEvents } from '../live/socket.js';
import { t } from '../i18n/i18n.jsx';

/* Dashboard (REPLIT (MAIN) 10 · A20 865:1310; PRD v13 §4.6.2, §4.14): this
 * organisation's work first, one click from where it is answered, then how
 * responses are going.
 *
 * v1.12.50 (22 Nov 2026):
 *  - "Tanggaling yung Active Incidents na panel", answered "All incident
 *    tables": no Admin's Dashboard lists incidents. A new one still rings in
 *    the banner on top, and the Incidents card opens the list.
 *  - "Palitan yong name ng 'To Acknowledge' to 'Incidents'", answered
 *    "Active + to acknowledge": the active fires routed to this Admin, and
 *    under that how many it still has to acknowledge; the "Active, routed to
 *    you" card is gone.
 *  - Statistics replaces Response measures (components/stats).
 *
 * v1.12.57 (ADM-72): a warning when a live fire waits for an organization
 * whose Admin is away from the console, and who else is at theirs. Both stand
 * above the statistics, where they are seen without scrolling.
 *
 * 6 Dec 2026 redesign (ADM-20, Web / Queue card): the title carries the
 * Admin's variant as a chip, and each card its count and name on one line;
 * only Incidents, while some wait to be acknowledged, takes the orange edge
 * and its note. A card still counting shows a skeleton, without its
 * chevron.
 *
 * v1.12.69: the Incidents card counts the fires that alerted this station, not
 * another city's; and an organization without a city is asked for it. */

function QueueCard({ icon, count, label, note, onOpen, loading, attention = false }) {
  const read = loading
    ? t('{label}, loading', { label })
    : [t('{count} {label}', { count, label }), note].filter(Boolean).join(', ');
  return (
    <button
      type="button"
      className={`rpl-queue${attention ? ' is-attention' : ''}${loading ? ' is-loading' : ''}`}
      onClick={onOpen}
      aria-label={read}
      aria-busy={loading || undefined}
    >
      <span className={`rpl-queue-plate${loading ? ' rpl-skel' : ''}`} aria-hidden="true">
        {!loading && <Icon name={icon} />}
      </span>
      <span className="rpl-queue-text" aria-hidden="true">
        {loading ? (
          <>
            <span className="rpl-skel rpl-skel-count" />
            <span className="rpl-skel rpl-skel-queue" />
          </>
        ) : (
          <>
            <span className="rpl-queue-main">
              <span className="rpl-queue-count"><CountUp value={count} /></span>
              <span className="rpl-queue-label">{label}</span>
            </span>
            {note && <span className="rpl-queue-note">{note}</span>}
          </>
        )}
      </span>
      {!loading && <Icon name="chevron-right" size={24} className="rpl-queue-chevron" />}
    </button>
  );
}

export default function SituationBoard({ onNavigate }) {
  // Live incidents come from the console-wide feed, so the card moves with
  // the same poll that drives the badges and sounds.
  const { incidents, loaded } = useLiveFeed();
  const { console: access } = useConsole();
  useSurfaceVisit('dashboard');
  const [queues, setQueues] = useState(null);
  const [check, setCheck] = useState(0);
  // A request that arrives or is answered moves its card at once.
  useLiveEvents(() => setCheck((n) => n + 1), 'field_request', 'alarm_request');

  // What this Admin answers: requests, and alarm escalations for whoever sets
  // the level (BFP, or the system Admin); affiliates and IDs for the hub.
  const answersAlarms = decidesAlarms(access);
  const reviewsAffiliates = can(access, PERM.REVIEW_AFFILIATES);
  const reviewsIds = can(access, PERM.REVIEW_IDS);

  // The queues this Admin answers. A queue that cannot be read is left out
  // rather than shown as zero.
  useEffect(() => {
    let cancelled = false;
    (async () => {
      const rows = (p) => p.then((list) => (Array.isArray(list) ? list : null)).catch(() => null);
      const skip = Promise.resolve(null);
      const [fields, alarms, ids, affiliates] = await Promise.all([
        rows(api.fieldRequests(['sent'])),
        answersAlarms ? rows(api.alarmRequests('pending')) : skip,
        reviewsIds ? api.verifications().catch(() => null) : skip,
        reviewsAffiliates ? rows(api.affiliates('pending')) : skip,
      ]);
      if (cancelled) return;
      setQueues({
        requests: fields || alarms
          ? countWaiting(access, { fields: fields ?? [], alarms: alarms ?? [] })
          : null,
        ids: ids?.total,
        affiliates: affiliates?.length,
      });
    })();
    return () => { cancelled = true; };
  }, [access, answersAlarms, reviewsIds, reviewsAffiliates, check]);

  const split = splitsIncidents(access);
  const routed = incidents.filter((inc) => concerns(access, inc));
  const toAcknowledge = routed.filter((inc) => !acknowledgedByUs(access, inc)).length;
  const incidentsNote = toAcknowledge > 0
    ? t('{count} to acknowledge', { count: toAcknowledge })
    : routed.length ? t('All acknowledged') : t('None active');

  const others = [
    { key: 'requests', icon: 'requests', label: t('Requests to answer'), count: queues?.requests },
    reviewsAffiliates && { key: 'affiliates', icon: 'organization', label: t('Affiliate requests'), count: queues?.affiliates },
    reviewsIds && { key: 'idreview', icon: 'verification', label: t('ID reviews'), count: queues?.ids },
  ].filter((q) => q && (queues == null || q.count != null));

  return (
    <div className="rpl-page rpl-board">
      <PageHeader
        className="web-page-header--board"
        title={t('Dashboard')}
        badge={<StatusChip label={variantLabel(access)} />}
      />

      <section aria-label={t('Your queues')} className="rpl-queues">
        <QueueCard
          icon="incidents"
          label={t('Incidents')}
          count={routed.length}
          note={incidentsNote}
          loading={!loaded}
          // The one queue that cannot wait takes the coral edge (A20).
          attention={loaded && toAcknowledge > 0}
          onOpen={() => onNavigate('incidents', split ? { tab: 'routed' } : {})}
        />
        {others.map((q) => (
          <QueueCard
            key={q.key}
            icon={q.icon}
            label={q.label}
            count={q.count ?? 0}
            loading={queues == null}
            onOpen={() => onNavigate(q.key)}
          />
        ))}
      </section>

      <CityNotice />
      <AwayNotice incidents={incidents} />
      <OrgConsoles />

      <StatisticsPanel access={access} />
    </div>
  );
}
