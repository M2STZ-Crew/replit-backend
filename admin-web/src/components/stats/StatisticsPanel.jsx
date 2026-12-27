import { useEffect, useId, useState } from 'react';

import { api } from '../../api/client.js';
import { splitsIncidents } from '../../lib/access.js';
import {
  changeInCount, changeInMinutes, changeInShare, formatMinutes, formatShare, periodRange, shortDate,
} from '../../lib/metrics.js';
import { ALARM_LEVEL, FIRE_TYPE, alarmLabel } from '../../lib/status.js';
import { useLiveEvents } from '../../live/socket.js';
import { t } from '../../i18n/i18n.jsx';
import CountUp from '../ui/CountUp.jsx';
import StatePanel from '../ui/StatePanel.jsx';
import AlarmRing from './AlarmRing.jsx';
import BarTable from './BarTable.jsx';
import FiresPerDay, { FiresPerDayTable } from './FiresPerDay.jsx';

/* The Dashboard's Statistics (v1.12.50; 22 Nov 2026: "Maglagay ng Statistic
 * Panel ( or gawing Statistic Dashboard nalang yung 'Response measures' )";
 * answered "Statistics dashboard"): 7, 30 or 90 days, and for an
 * organization's Admin its own incidents or all of them, in one row over
 * everything they scope. Changing either keeps the last drawing, dimmed, until
 * the new one is in.
 *
 * 6 Dec 2026 redesign (ADM-20 to 20j, Notes 07): a caption names the period,
 * its days and whose incidents; the four key figures sit 2 × 2 beside the top
 * barangays, each change in a chip that says better or worse in words; Fires
 * per day runs the full width; the alarm levels are a ring beside the fire
 * types. Loading draws the same shapes as skeletons.
 *
 * v1.12.63, "Dashboard counts up": numbers count to their value, bars and
 * columns grow and the ring closes, as they come in and when the period or
 * whose incidents changes; not at each refresh. */

const PERIODS = [
  { days: 7, get short() { return t('7d'); }, get long() { return t('Last 7 days'); } },
  { days: 30, get short() { return t('30d'); }, get long() { return t('Last 30 days'); } },
  { days: 90, get short() { return t('90d'); }, get long() { return t('Last 90 days'); } },
];
const REFRESH_MS = 60_000;
const LADDER = Object.keys(ALARM_LEVEL);

const firesWord = (count) => (count === 1 ? t('{count} fire', { count }) : t('{count} fires', { count }));

function Segment({ label, options, value, onChange }) {
  return (
    <div className="rpl-stat-segment" role="group" aria-label={label}>
      {options.map((o) => (
        <button
          key={o.key}
          type="button"
          className={`rpl-stat-choice${o.key === value ? ' is-selected' : ''}`}
          aria-pressed={o.key === value}
          aria-label={o.name}
          title={o.name}
          onClick={() => onChange(o.key)}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

/* Web / Stat tile's change: ▲ or ▼, by how much and, for a measure that is
 * judged, the word better or worse, so the colour is never the only sign. */
function Change({ change, days }) {
  const period = t('vs previous {days} days', { days });
  if (!change) return <span className="rpl-stat-compare">{t('No earlier data to compare')}</span>;
  if (!change.direction) {
    return (
      <>
        <span className="rpl-stat-chip">{t('No change')}</span>
        <span className="rpl-stat-compare">{period}</span>
      </>
    );
  }
  const tone = change.better == null ? '' : change.better ? ' is-better' : ' is-worse';
  return (
    <>
      <span className={`rpl-stat-chip${tone}`}>
        <span className={`rpl-stat-arrow${change.direction > 0 ? ' is-up' : ''}`} aria-hidden="true" />
        <span>{change.text}</span>
        {change.better != null && <span>{change.better ? t('better') : t('worse')}</span>}
      </span>
      <span className="rpl-stat-compare">{period}</span>
    </>
  );
}

function Tile({ value, format, label, note, change, days }) {
  return (
    <div className="rpl-stat">
      <dt className="rpl-stat-label">{label}</dt>
      <dd className="rpl-stat-figure">
        <span className="rpl-stat-value"><CountUp value={value} format={format} /></span>
        <span className="rpl-stat-note">{note}</span>
      </dd>
      <dd className="rpl-stat-foot"><Change change={change} days={days} /></dd>
    </div>
  );
}

const over = (n) => (n === 0 ? t('None yet')
  : n === 1 ? t('over {n} incident', { n }) : t('over {n} incidents', { n }));

function Figure({ title, subtitle, action, className = '', children }) {
  const id = useId();
  return (
    <figure className={`rpl-figure${className ? ` ${className}` : ''}`} aria-labelledby={id}>
      <figcaption className="rpl-figure-head">
        <div className="rpl-figure-titles">
          <h3 className="rpl-figure-title" id={id}>{title}</h3>
          {subtitle && <p className="rpl-figure-subtitle">{subtitle}</p>}
        </div>
        {action}
      </figcaption>
      {children}
    </figure>
  );
}

function Numbers({ data }) {
  const [asTable, setAsTable] = useState(false);
  const { days, fires } = data;
  const ack = data.minutes_to_acknowledge;
  const scene = data.minutes_to_scene;
  const wrong = data.false_alarms;
  const own = data.scope === 'org';
  const counted = firesWord(fires.value);

  const barangays = data.barangays.map((b) => ({ key: b.pcode, name: b.name, detail: b.city, count: b.count }));
  const levels = data.alarm_levels.map(({ key, count }) => ({
    key: key ?? 'none',
    name: key ? alarmLabel(key) : t('No alarm yet'),
    count,
    color: key ? `--chart-step-${LADDER.indexOf(key) + 1}` : '--chart-rest',
  }));
  const types = data.fire_types.map(({ key, count }) => ({
    key: key ?? 'none',
    name: key ? FIRE_TYPE[key] ?? key : t('Not said yet'),
    count,
    color: key ? null : '--chart-rest',
  }));
  const none = t('No fires in this period.');
  // What is drawn anew when it changes.
  const of = `${days}:${data.scope}`;

  return (
    <>
      <div className="rpl-stats-lead">
        <dl className="rpl-stat-tiles">
          <Tile
            days={days}
            value={ack.value}
            format={formatMinutes}
            label={own ? t('Report to your acknowledgement') : t('Report to acknowledged')}
            note={over(ack.n)}
            change={changeInMinutes(ack.value, ack.previous)}
          />
          <Tile
            days={days}
            value={scene.value}
            format={formatMinutes}
            label={t('Acknowledged to on scene')}
            note={over(scene.n)}
            change={changeInMinutes(scene.value, scene.previous)}
          />
          <Tile
            days={days}
            value={fires.value}
            label={t('Fires')}
            note={t('False alarms not counted')}
            change={changeInCount(fires.value, fires.previous)}
          />
          <Tile
            days={days}
            value={wrong.value}
            format={formatShare}
            label={t('False alarms')}
            note={wrong.n ? t('of {n} decided', { n: wrong.n }) : t('None decided yet')}
            change={changeInShare(wrong.value, wrong.previous)}
          />
        </dl>

        <Figure
          className="rpl-figure--ranks"
          title={t('Top barangays')}
          subtitle={fires.value === 1
            ? t('Where the 1 fire was · share of all fires')
            : t('Where the {count} fires were · share of all fires', { count: fires.value })}
        >
          <BarTable
            caption={t('Top barangays')}
            nameHeading={t('Barangay')}
            rows={barangays}
            total={barangays.length ? fires.value : 0}
            empty={fires.value ? t('No fire here has a barangay.') : none}
          />
          {barangays.length > 0 && data.without_barangay > 0 && (
            <p className="rpl-figure-note">{t('{count} outside a known barangay', { count: data.without_barangay })}</p>
          )}
        </Figure>
      </div>

      <Figure
        className="rpl-figure--days"
        title={t('Fires per day')}
        subtitle={t('Fires each day · {range}', { range: periodRange(days, data.per_day) })}
        action={(
          <button type="button" className="rpl-button rpl-button--compact" onClick={() => setAsTable((v) => !v)}>
            {asTable ? t('Show chart') : t('Show table')}
          </button>
        )}
      >
        {asTable
          ? <FiresPerDayTable days={data.per_day} since={data.records_since} />
          : <FiresPerDay key={of} days={data.per_day} since={data.records_since} />}
      </Figure>

      <div className="rpl-stats-pair">
        <Figure
          className="rpl-figure--ring"
          title={t('Alarm levels')}
          subtitle={t('Highest alarm each fire reached · {fires}', { fires: counted })}
        >
          <AlarmRing key={of} caption={t('Alarm levels')} nameHeading={t('Alarm level')} rows={levels} total={fires.value} empty={none} />
        </Figure>

        <Figure
          className="rpl-figure--ranks"
          title={t('Fire types')}
          subtitle={t('What burned, as the first team on scene said · {fires}', { fires: counted })}
        >
          <BarTable caption={t('Fire types')} nameHeading={t('Fire type')} rows={types} total={fires.value} empty={none} />
        </Figure>
      </div>
    </>
  );
}

function FigureWaiting({ height }) {
  return (
    <div className="rpl-figure is-loading">
      <span className="rpl-skel rpl-skel-title" />
      <span className="rpl-skel rpl-skel-subtitle" />
      <span className="rpl-skel rpl-skel-figure" style={{ height }} />
    </div>
  );
}

/* ADM-20g: the same shapes, as skeletons. */
function Waiting() {
  return (
    <div className="rpl-stats-waiting" role="status">
      <span className="web-sr-only">{t('Loading statistics…')}</span>
      <div className="rpl-stats-lead" aria-hidden="true">
        <div className="rpl-stat-tiles">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="rpl-stat is-loading">
              <span className="rpl-skel rpl-skel-label" />
              <span className="rpl-skel rpl-skel-value" />
              <span className="rpl-skel rpl-skel-change" />
            </div>
          ))}
        </div>
        <FigureWaiting height={250} />
      </div>
      <div aria-hidden="true"><FigureWaiting height={240} /></div>
      <div className="rpl-stats-pair is-even" aria-hidden="true">
        <FigureWaiting height={200} />
        <FigureWaiting height={200} />
      </div>
    </div>
  );
}

export default function StatisticsPanel({ access }) {
  const id = useId();
  const switches = splitsIncidents(access);
  const [days, setDays] = useState(30);
  const [scope, setScope] = useState(switches ? 'org' : 'all');
  const [data, setData] = useState(null);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  // As a fire moves on, not a minute later (v1.12.65).
  useLiveEvents(() => setAttempt((n) => n + 1), 'area');

  useEffect(() => {
    let left = false;
    let asked = 0;
    async function load() {
      asked += 1;
      const mine = asked;
      try {
        const next = await api.incidentStatistics({ days, scope });
        if (left || mine !== asked) return;
        if (!Array.isArray(next?.per_day)) throw new Error('not statistics');
        setData(next);
        setFailed(false);
      } catch {
        if (!left && mine === asked) setFailed(true);
      }
    }
    setFailed(false);
    load();
    const timer = setInterval(() => {
      if (document.visibilityState !== 'hidden') load();
    }, REFRESH_MS);
    return () => {
      left = true;
      clearInterval(timer);
    };
  }, [days, scope, attempt]);

  // The server answers "all" for who acts on every incident.
  const current = data && data.days === days && (!switches || data.scope === scope) ? data : null;
  const drawn = current ?? (failed ? null : data);
  const period = PERIODS.find((p) => p.days === days);
  const caption = [
    period.long,
    periodRange(days, current?.per_day),
    switches && scope === 'org' ? t('Your organization') : t('All incidents'),
  ].join(' · ');

  return (
    <section className="rpl-stats" aria-labelledby={id}>
      <div className="rpl-stats-head">
        <div className="rpl-stats-titles">
          <h2 className="rpl-stats-title" id={id}>{t('Statistics')}</h2>
          <p className="rpl-stats-caption">{caption}</p>
        </div>
        <div className="rpl-stats-controls">
          <Segment
            label={t('Period')}
            value={days}
            onChange={setDays}
            options={PERIODS.map((p) => ({ key: p.days, label: p.short, name: p.long }))}
          />
          {switches && (
            <Segment
              label={t('Whose incidents')}
              value={scope}
              onChange={setScope}
              options={[
                { key: 'org', label: t('Your organization'), name: t('Your organization') },
                { key: 'all', label: t('All incidents'), name: t('All incidents') },
              ]}
            />
          )}
        </div>
      </div>

      {drawn && !drawn.comparable && drawn.records_since && (
        <p className="rpl-stats-note">
          {t('Records start {date}, so there is no earlier period to compare with yet.', { date: shortDate(drawn.records_since) })}
        </p>
      )}

      {failed && current && (
        <div className="rpl-stats-stale" role="status">
          <p>{t('The statistics couldn’t update. These are the last ones loaded.')}</p>
          <button type="button" className="rpl-button rpl-button--compact" onClick={() => setAttempt((n) => n + 1)}>
            {t('Try again')}
          </button>
        </div>
      )}

      {drawn ? (
        <div className={`rpl-stats-body${current ? '' : ' is-stale'}`} aria-busy={!current || undefined}>
          <Numbers data={drawn} />
        </div>
      ) : failed ? (
        <StatePanel
          kind="error"
          title={t('The statistics couldn’t load')}
          description={t('Check your connection, then try again.')}
          onRetry={() => setAttempt((n) => n + 1)}
        />
      ) : <Waiting />}
    </section>
  );
}
