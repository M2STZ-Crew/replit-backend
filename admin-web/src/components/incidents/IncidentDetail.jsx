import { useState } from 'react';

import { api } from '../../api/client.js';
import { PERM, acknowledgedByUs, actsOn, askBlocked, can, governsAll, routedWord } from '../../lib/access.js';
import { agencyWords } from '../../lib/availability.js';
import { cityWords } from '../../lib/cities.js';
import { AGENCY_LABEL, OFF_FEED, alarmLabel, fireTypeText, statusLabel } from '../../lib/status.js';
import { nextStep, stepText } from '../../lib/strikes.js';
import { unitsAt } from '../../lib/units.js';
import AwayNotice from '../AwayNotice.jsx';
import Place from '../Place.jsx';
import { ConfirmDialog, Icon, StatusChip } from '../ui/index.js';
import ZoomablePhoto from '../ui/ZoomablePhoto.jsx';
import AreaMap from './AreaMap.jsx';
import Cautions from './Cautions.jsx';
import { agenciesOf, confidenceOf } from './IncidentTable.jsx';
import LifecycleChip from './LifecycleChip.jsx';
import LifecycleProgress from './LifecycleProgress.jsx';
import { t } from '../../i18n/i18n.jsx';
import { fireAt, fireName } from '../../lib/place.js';
import { alarmEntries, itemIcon, itemTitle, requestState, senderOf } from '../../lib/requests.js';
import FireCodesPanel, { codeEntries } from './FireCodesPanel.jsx';
import { AlarmStatusBanner } from './AlarmStatus.jsx';
import BackButton from '../ui/BackButton.jsx';
import ButtonFace, { useStage } from '../ui/ButtonFace.jsx';
import Mark from '../ui/Mark.jsx';

/* One Area, in full (REPLIT (MAIN) 10 · A23 867:2193, A24 867:2419, A24b
 * 867:2662, A25 867:2909, A26 868:2888): the map and its progress with the
 * facts, beside the decision this organisation can take and the timeline.
 *
 * What this Admin may do comes from `access` (lib/access.js; the server
 * checks it again): acknowledge an Area routed to its organisation — first,
 * or adding its organisation to one already acknowledged — or follow one
 * routed elsewhere, view only (A25), without the reporters' details. A Fire
 * Volunteer Admin may ask BFP to raise the alarm on scene (A45), once somebody
 * of its organisation is going; the central hub asks without (v1.12.70).
 *
 * On scene it also shows what the residents within 100 m answered, as counts
 * alone, and every request for help on this fire (A26).
 *
 * What is drawn is what the server returns. The title says the place, in
 * full; everything under it gives the degrees alone (v1.12.70). */

const CLOCK = new Intl.DateTimeFormat('en-PH', { timeZone: 'Asia/Manila', hour: 'numeric', minute: '2-digit' });
const CLOCK_S = new Intl.DateTimeFormat('en-PH', {
  timeZone: 'Asia/Manila', hour: 'numeric', minute: '2-digit', second: '2-digit',
});

const clock = (iso) => (iso ? CLOCK.format(new Date(iso)) : '—');
const clockS = (iso) => (iso ? CLOCK_S.format(new Date(iso)) : '—');

const ON_SCENE = ['en_route', 'arrived'];

/* Why stations were alerted, each time after the first
 * (app/services/alert_reach.py). */
const CALLED_FOR = {
  get no_place() { return t('Its city isn’t known'); },
  get unacknowledged() { return t('Nobody had acknowledged it'); },
  get nobody_going() { return t('Nobody was on the way yet'); },
  get alarm() { return t('The alarm was raised'); },
  get more_units() { return t('More units were asked for'); },
  get backup() { return t('Backup was asked for'); },
  get asked() { return t('Asked for after the first report'); },
};

/* A step in which it alerted stations (v1.12.69): its own city and those close
 * to it, then the ones around it, then all of Metro Manila. The agencies asked
 * for after the first alert have steps of their own (v1.12.71). */
function alertedWords(step, own) {
  const cities = cityWords(step.cities);
  if (step.agencies?.length) {
    const teams = agencyWords(step.agencies);
    return {
      title: step.everyone
        ? t('Alerted {teams} in all of Metro Manila', { teams })
        : t('Alerted {teams} in {cities}', { teams, cities }),
      sub: CALLED_FOR[step.reason],
    };
  }
  if (step.everyone) return { title: t('Alerted all of Metro Manila'), sub: CALLED_FOR[step.reason] };
  if (step.reason !== 'new') return { title: t('Alerted {cities} too', { cities }), sub: CALLED_FOR[step.reason] };
  const close = step.cities.length > 1 ? t('Its own city and those close to it') : t('Its own city');
  return {
    title: t('Alerted {cities}', { cities }),
    sub: step.cities[0] === own ? close : t('The nearest with stations on RepLiT'),
  };
}

/* What happened, newest first, from the timestamps the Area carries and the
 * alarm escalations on it. */
function timelineOf(d, evidence, rollCall, requests) {
  const items = [];
  const push = (at, title, sub, tone) => at && items.push({ at, title, sub, tone });
  push(d.reported_at, t('Incident created'), <>{t('First report,')}{' '}<Place lat={d.centroid_lat} lng={d.centroid_lng} named /></>, 'live');
  (d.alerts ?? []).forEach((step) => {
    const { title, sub } = alertedWords(step, d.city);
    push(step.alerted_at, title, sub, 'neutral');
  });
  const later = (evidence ?? []).slice(1);
  if (later.length) {
    const last = later.reduce((a, r) => (new Date(r.created_at) > new Date(a.created_at) ? r : a), later[0]);
    push(last.created_at, (later.length === 1
      ? t('{count} more report clustered', { count: later.length })
      : t('{count} more reports clustered', { count: later.length })), t('Joined the first report’s incident'), 'neutral');
  }
  push(
    d.verified_at,
    d.verified_by_name ? t('Acknowledged by {name}', { name: d.verified_by_name }) : t('Acknowledged'),
    [d.verified_by_agency ? AGENCY_LABEL[d.verified_by_agency] ?? d.verified_by_agency : t('Admin'), d.verified_by_organization].filter(Boolean).join(' · '),
    'accent',
  );
  // Every organisation that acknowledged after the first.
  (d.acceptances ?? []).filter((a) => !a.is_first).forEach((a) => push(
    a.accepted_at,
    t('{who} acknowledged too', { who: a.organization_name || (a.agency ? AGENCY_LABEL[a.agency] ?? a.agency : t('Admin')) }),
    a.user_name || null,
    'neutral',
  ));
  push(d.en_route_at, t('A unit set off'), t('The incident went On route'), 'live');
  push(d.arrived_at, t('Arrived on scene'), t('The first unit reached the fire'), 'live');
  // Who set it: a Positive fire alarm is the first verifier's, not BFP's.
  push(
    d.alarm_level_set_at,
    t('Alarm set to {alarmLabel}', { alarmLabel: alarmLabel(d.alarm_level) }),
    [d.alarm_level_set_by_name, d.alarm_level_set_by_org].filter(Boolean).join(' · ') || null,
    'live',
  );
  // BFP was asked to raise it, and what became of that (v1.12.73).
  alarmEntries(d, requests.filter((i) => i.type === 'alarm').map((i) => i.r))
    .forEach((a) => push(a.at, a.title, a.sub, a.tone));
  push(d.under_control_at, t('Under control'), [d.under_control_by_name, d.under_control_by_org].filter(Boolean).join(' · ') || null, 'ok');
  push(d.fire_type_set_at, t('Fire type: {label}', { label: fireTypeText(d) }), d.fire_type_org_name || t('The fire team on scene'), 'live');
  push(d.resolved_at, t('Fire out'), d.resolved_by_name ? t('Marked by {resolved_by_name}', { resolved_by_name: d.resolved_by_name }) : t('Marked on scene'), 'ok');
  // No roll call to read: an incident routed elsewhere, or its read failed.
  const votes = rollCall?.fire_out_votes ?? 0;
  if (votes > 0) {
    const said = { count: votes, minutes: rollCall.fire_out_window_minutes };
    push(
      rollCall.fire_out_last_at,
      t('Citizens say the fire looks out'),
      votes === 1
        ? t('{count} vote within 100 m in {minutes} minutes — the Coordinator decides', said)
        : t('{count} votes within 100 m in {minutes} minutes — the Coordinator decides', said),
      'info',
    );
  }
  push(d.closed_at, t('Closed'), t('Post-incident report filed'), 'neutral');
  push(d.rejected_at, t('Rejected'), d.rejection_reason || (d.rejected_by_name ? t('By {rejected_by_name}', { rejected_by_name: d.rejected_by_name }) : ''), 'neutral');
  push(d.merged_at, t('Merged'), d.merged_by_name ? t('By {merged_by_name}', { merged_by_name: d.merged_by_name }) : t('Into another incident'), 'neutral');
  // Every fire code pressed on it (v1.12.46).
  codeEntries(d).forEach((c) => push(c.at, c.title, c.sub, c.tone));
  return items.sort((a, b) => new Date(b.at) - new Date(a.at));
}

function Facts({ rows }) {
  return (
    <dl className="rpl-facts rpl-facts--wide">
      {rows.map(([term, value]) => (
        <div className="rpl-fact" key={term}>
          <dt>{term}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

/* The last thing that happened to it, for the line under its title. */
function lastStage(d) {
  if (d.resolved_at) return t('Fire out {time}', { time: clock(d.resolved_at) });
  if (d.arrived_at) return t('Arrived {clock}', { clock: clock(d.arrived_at) });
  return t('First report {clock}', { clock: clock(d.reported_at) });
}

function involved(d) {
  const names = (d.acceptances ?? []).map((a) => a.organization_name || (a.agency ? AGENCY_LABEL[a.agency] ?? a.agency : t('Admin')));
  return names.length ? [...new Set(names)].join(' · ') : t('None yet');
}

/* Who acknowledged first, for the "add your organisation" card. */
function firstAcknowledger(d) {
  const first = (d.acceptances ?? []).find((a) => a.is_first);
  return first?.organization_name || d.verified_by_organization
    || (d.verified_by_agency ? AGENCY_LABEL[d.verified_by_agency] : null) || t('Another organization');
}

/* Our own acknowledgement, for the Acknowledged card. */
function ourAcknowledgement(d, access) {
  const orgId = access?.organization?.id;
  if (!orgId) return null;
  return (d.acceptances ?? []).find((a) => a.organization_id === orgId) ?? null;
}

/* A25: an Area routed to other organisations. */
function ViewOnly({ d, access, orgName }) {
  return (
    <section className="rpl-panel rpl-decision" aria-labelledby="rpl-decision-title">
      <div className="rpl-decision-head">
        <h2 className="rpl-decision-title" id="rpl-decision-title">{orgName}</h2>
        <LifecycleChip status={d.status} ciarPending={d.ciar_pending} />
      </div>
      <div className="rpl-alert rpl-alert--info">
        <span className="rpl-alert-mark" aria-hidden="true">i</span>
        <div className="rpl-alert-text">
          <p className="rpl-alert-title">{t('View only')}</p>
          <p className="rpl-alert-body">
            {t('This fire asked for {agencies}, not {routed}. You can follow it, but not act on it or see who reported it.', { agencies: agenciesOf(d), routed: routedWord(access) })}</p>
        </div>
      </div>
    </section>
  );
}

/* The decision card (A23 / A24b): what this Admin may do with the Area now. A
 * fire of another city didn't ring here, and they may go all the same; one that
 * calls this station while its page is open rings until it is answered
 * (v1.12.69). */
function Decision({ d, ringing, access, orgName, onAcknowledge, busy, acknowledgedNow }) {
  const status = d.status;
  const elsewhere = d.alerted === false
    ? <p className="rpl-decision-note">{t('Stations nearer to it were alerted first. You can still go and help.')}</p>
    : null;
  const ours = acknowledgedByUs(access, d);
  if (!ours && status === 'reported') {
    return (
      <section className="rpl-panel rpl-decision" aria-labelledby="rpl-decision-title">
        <div className="rpl-decision-head">
          <h2 className="rpl-decision-title" id="rpl-decision-title">{t('Acknowledge this incident')}</h2>
          <LifecycleChip status={status} />
        </div>
        <p className="rpl-decision-body">
          {t('This fire asked for {agencies}. Acknowledging says {org} will check it; it dispatches nobody.', { agencies: agenciesOf(d), org: orgName })}</p>
        <button type="button" className="rpl-button rpl-button--primary rpl-button--run" onClick={onAcknowledge} disabled={busy}>
          {busy ? t('Acknowledging…') : t('Acknowledge')}
        </button>
        {elsewhere ?? (!ringing && (
          <p className="rpl-decision-note">{t('Opening this page stopped the sound. It didn’t acknowledge the incident.')}</p>
        ))}
      </section>
    );
  }
  if (!ours) {
    return (
      <section className="rpl-panel rpl-decision" aria-labelledby="rpl-decision-title">
        <div className="rpl-decision-head">
          <h2 className="rpl-decision-title" id="rpl-decision-title">{t('Acknowledge for {org}', { org: orgName })}</h2>
          <LifecycleChip status={status} />
        </div>
        <p className="rpl-decision-body">
          {d.verified_at
                ? t('{who} acknowledged it first at {time}.', { who: firstAcknowledger(d), time: clock(d.verified_at) })
                : t('{who} acknowledged it first.', { who: firstAcknowledger(d) })}
          {' '}{t('It asked for {agencies} too. Acknowledge so everyone sees {org} is on it.', { agencies: agenciesOf(d), org: orgName })}</p>
        <button type="button" className="rpl-button rpl-button--primary" onClick={onAcknowledge} disabled={busy}>
          {busy ? t('Acknowledging…') : t('Acknowledge for {orgName}', { orgName })}
        </button>
        {elsewhere}
      </section>
    );
  }
  if (status === 'verified' || status === 'acknowledged') {
    const mine = ourAcknowledgement(d, access);
    const who = mine?.user_name ?? d.verified_by_name;
    const at = mine?.accepted_at ?? d.verified_at;
    return (
      <section className="rpl-panel rpl-decision" aria-labelledby="rpl-decision-title">
        <div className="rpl-decision-head">
          <h2 className="rpl-decision-title" id="rpl-decision-title">{t('Acknowledged')}</h2>
          <LifecycleChip status={status} />
        </div>
        <div className="rpl-success" role={acknowledgedNow ? 'status' : undefined}>
          <span className="rpl-success-check"><Mark name="check" /></span>
          <div>
            <p className="rpl-success-title">{mine
                ? (who ? t('Acknowledged for {org} by {name}', { org: orgName, name: who }) : t('Acknowledged for {org}', { org: orgName }))
                : (who ? t('Acknowledged by {name}', { name: who }) : t('Acknowledged'))} · {clock(at)}
            </p>
            <p className="rpl-success-body">{t('It moves to On route when a unit sets off.')}</p>
          </div>
        </div>
      </section>
    );
  }
  return null;
}

/* What the residents within 100 m answered to "Are you safe?" (A26). */
function RollCall({ counts }) {
  const tiles = [
    { key: 'safe', count: counts.safe, label: t('Safe') },
    { key: 'help', count: counts.need_help, label: t('Need help') },
    { key: 'away', count: counts.not_in_area, label: t('Not in area') },
  ];
  return (
    <>
      <section className="rpl-rollcall" aria-labelledby="rpl-rollcall-title">
        <div className="rpl-rollcall-head">
          <h3 className="rpl-rollcall-title" id="rpl-rollcall-title">{t('Safety roll call · 100 m')}</h3>
          <span className="rpl-rollcall-when">
            {counts.updated_at ? t('Updated {time}', { time: clock(counts.updated_at) }) : t('No answers yet')}
          </span>
        </div>
        <dl className="rpl-rollcall-counts">
          {tiles.map(({ key, count, label }) => (
            <div key={key} className={`rpl-rollcall-tile is-${key}`}><dt>{label}</dt><dd>{count}</dd></div>
          ))}
        </dl>
      </section>
      {counts.need_help > 0 && (
        <div className="rpl-alert rpl-alert--warn" role="status">
          <span className="rpl-alert-mark" aria-hidden="true">!</span>
          <div className="rpl-alert-text">
            <p className="rpl-alert-title">
              {counts.need_help === 1
                ? t('{count} citizen needs help', { count: counts.need_help })
                : t('{count} citizens need help', { count: counts.need_help })}
            </p>
            <p className="rpl-alert-body">{t('Only the responding Coordinator and units see who they are.')}</p>
          </div>
        </div>
      )}
    </>
  );
}

/* One request on this fire, opened in Alarm Escalations. */
function RequestLine({ item, onOpen }) {
  const { r } = item;
  const from = item.sent && item.type === 'field'
    ? t('To {organization}', { organization: r.to_organization_name })
    : r.to_organization_id
      ? t('From {organization}', { organization: senderOf(r) })
      : t('From {name}', { name: senderOf(r) });
  return (
    <button type="button" className="rpl-request-line" onClick={() => onOpen(item.key)}>
      <span className="rpl-request-line-icon" aria-hidden="true"><Icon name={itemIcon(item)} /></span>
      <span className="rpl-request-line-text">
        <span className="rpl-request-line-title">{itemTitle(item)}</span>
        <span className="rpl-request-line-sub">{[from, clock(r.created_at), requestState(item)].join(' · ')}</span>
      </span>
      <Icon name="chevron-right" />
    </button>
  );
}

/* Each vehicle once, with who is on it: on route, or on scene since the unit's
 * own arrival (server v1.12.56). */
function Units({ active, arrived }) {
  const list = unitsAt(active).map((u) => ({ ...u, there: u.crew.some((x) => x.arrived_at) }));
  // An arrival from before units had their own says only that somebody did.
  const known = !arrived || list.some((u) => u.there);
  const crew = list.filter((u) => u.vehicle).flatMap((u) => u.crew.map((x) => x.responder_name)).filter(Boolean);
  return (
    <span className="rpl-place is-stacked">
      <span>
        {list.map((u) => (!known ? u.name : u.there
          ? t('{unit} on scene', { unit: u.name })
          : t('{unit} on route', { unit: u.name }))).join(' · ')}
      </span>
      {crew.length > 0 && <span className="rpl-place-coords">{crew.join(' · ')}</span>}
    </span>
  );
}

/* On scene (A26): the roll call, the requests for help on this fire, and, for
 * a Fire Volunteer Admin, asking BFP to raise the alarm: `notYet` says why it
 * can't, where it can't. */
function OnScene({ d, units, rollCall, requests, onOpenRequest, onAskAlarm, notYet = null }) {
  const pending = requests.some((i) => i.type === 'alarm' && i.open);
  // Passed on, a request shows where that stands: its copy would say it twice.
  const lines = requests.filter((i) => !(i.r.passes_on && requests.some((o) => o.r.id === i.r.passes_on)));
  return (
    <section className="rpl-panel rpl-decision" aria-labelledby="rpl-onscene-title">
      <div className="rpl-decision-head">
        <h2 className="rpl-decision-title" id="rpl-onscene-title">{d.status === 'arrived' ? t('On scene') : t('Response')}</h2>
        <LifecycleChip status={d.status} />
      </div>
      {units === 0 && <p className="rpl-decision-body">{t('No unit is assigned to this incident right now.')}</p>}
      {rollCall && <RollCall counts={rollCall} />}
      {lines.map((item) => <RequestLine key={item.key} item={item} onOpen={onOpenRequest} />)}
      {onAskAlarm && (
        <button
          type="button"
          className="rpl-button rpl-button--secondary"
          onClick={onAskAlarm}
          disabled={pending || Boolean(notYet)}
          aria-describedby={!pending && notYet ? 'rpl-ask-not-yet' : undefined}
        >
          {pending ? t('Waiting for BFP to answer') : t('Ask BFP to raise the alarm')}
        </button>
      )}
      {onAskAlarm && !pending && notYet && <p className="rpl-decision-note" id="rpl-ask-not-yet">{notYet}</p>}
    </section>
  );
}

const DAY = new Intl.DateTimeFormat('en-PH', { timeZone: 'Asia/Manila', day: 'numeric', month: 'long' });
const dayOf = (iso) => DAY.format(new Date(iso)).replace(' ', '\u00a0');

/* The teams whose report the CIAR waits for, and the central hub's way out
 * (v1.12.74): one that never files kept its incident open for good. */
function StillToReport({ d, onStopped }) {
  const [team, setTeam] = useState(null);
  const [reason, setReason] = useState('');

  async function confirm() {
    if (reason.trim().length < 3) throw new Error(t('Say why no report will come.'));
    await api.stopWaitingForReport(d.id, team.team_id, reason.trim());
    setTeam(null);
    onStopped?.();
  }

  return (
    <>
      <ul className="rpl-owed">
        {d.pir_waiting.map((one) => (
          <li key={one.team_id}>
            <span>{one.name}</span>
            <button
              type="button"
              className="rpl-button rpl-button--secondary rpl-button--compact"
              onClick={() => { setReason(''); setTeam(one); }}
            >
              {t('Stop waiting')}<span className="web-sr-only">{t(' for {team}', { team: one.name })}</span>
            </button>
          </li>
        ))}
      </ul>
      <ConfirmDialog
        open={Boolean(team)}
        eyebrow={t('Post-incident report')}
        title={t('Stop waiting for {team}’s report?', { team: team?.name ?? '' })}
        description={t('The CIAR says that none came, and why. They can still send it until the CIAR is written.')}
        confirmLabel={t('Stop waiting')}
        onClose={() => setTeam(null)}
        onConfirm={confirm}
      >
        <label className="rpl-field">
          <span className="rpl-field-label">{t('Why will no report come?')}</span>
          <textarea value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} rows={3} placeholder={t('e.g. Their truck turned back before it arrived.')} />
          <span className="rpl-field-help">{t('The CIAR and the audit log show this.')}</span>
        </label>
      </ConfirmDialog>
    </>
  );
}

/* How far its record has come, once the fire is out: the teams' reports, then
 * the CIAR, which closes the incident (v1.12.57). */
function recordSays(d, reports) {
  const filed = Math.max(reports.length, d.pir_teams_filed ?? 0);
  const waiting = d.pir_waiting_on ?? [];
  if (!filed) {
    return t('Fire out. Waiting for the team captain’s report. The incident closes with its CIAR.');
  }
  if (d.ciar_pending) return t('Every team’s report is in. The incident closes when its CIAR is attached.');
  if (d.status === 'post_incident_report' && waiting.length) {
    return t('{count} of {total} teams filed. Waiting for {teams}.', {
      count: filed, total: filed + waiting.length, teams: waiting.join(', '),
    });
  }
  return filed === 1
    ? t('{count} team filed. Its report and the CIAR are in Reports & CIAR.', { count: filed })
    : t('{count} teams filed. Their reports and the CIAR are in Reports & CIAR.', { count: filed });
}

export default function IncidentDetail({
  detail: d, ringing = false, evidence, dispatches, requests, rollCall = null, reports, onOpenRequest, onOpenReport = null,
  access, orgName = 'your organization',
  busy, gettingPdf = false, error, confirming, acknowledgedNow,
  onAskAcknowledge, onCancelAcknowledge, onConfirmAcknowledge, onBack, onPdf, onAskAlarm,
  onEvidenceChanged,
}) {
  // Prank reports (v1.12.41): the central hub marks a resident's report once
  // its fire is rejected or closed as a false alarm; the server checks both.
  const [marking, setMarking] = useState(null);
  const [withdrawing, setWithdrawing] = useState(false);
  const [markReason, setMarkReason] = useState('');
  const [markSerious, setMarkSerious] = useState(false);
  const pdfStage = useStage(gettingPdf, error);
  const canMark = can(access, PERM.REVIEW_STRIKES)
    && (d.status === 'rejected' || (reports ?? []).some((r) => r.false_alarm));

  function startMark(report) {
    setMarkReason('');
    setMarkSerious(false);
    setMarking(report);
  }

  async function confirmMark() {
    const reason = markReason.trim();
    if (reason.length < 3) throw new Error(t('Say what staff found. The citizen reads it.'));
    await api.markPrank(marking.id, reason, markSerious);
    setMarking(null);
    onEvidenceChanged?.();
  }

  const live = !OFF_FEED.includes(d.status);
  const onScene = ON_SCENE.includes(d.status);
  const routed = actsOn(access, d);
  const canAct = routed && can(access, PERM.ACKNOWLEDGE);
  const ours = acknowledgedByUs(access, d);
  const mayAskAlarm = canAct && onScene && can(access, PERM.REQUEST_ALARM) && Boolean(onAskAlarm);
  const firstReport = (evidence ?? [])[0];
  const active = (dispatches ?? []).filter((x) => x.status === 'active');
  const facts = [
    [t('Requested agencies'), agenciesOf(d)],
    [t('Confidence'), d.report_count === 1
      ? t('{confidence} ({count} report)', { confidence: confidenceOf(d), count: d.report_count })
      : t('{confidence} ({count} reports)', { confidence: confidenceOf(d), count: d.report_count })],
    ...(d.fire_type ? [[t('Fire type'), [fireTypeText(d), d.fire_type_org_name].filter(Boolean).join(' · ')]] : []),
    ...(onScene && routed ? [[t('Units'), active.length ? <Units active={active} arrived={d.status === 'arrived'} /> : t('None assigned')]] : []),
    [t('Location'), <Place lat={d.centroid_lat} lng={d.centroid_lng} named stacked />],
    [t('First report'), `${clock(d.reported_at)}${firstReport ? t(' · {percent}% verified reporter', { percent: firstReport.user_verified_percent ?? 0 }) : ''}`],
    [t('Organizations involved'), involved(d)],
  ];
  const timeline = timelineOf(d, evidence, rollCall, requests);
  const sub = [
    lastStage(d),
    fireTypeText(d),
    d.report_count === 1 ? t('{count} report', { count: d.report_count }) : t('{count} reports', { count: d.report_count }),
  ].filter(Boolean).join(' · ');
  const eyebrow = [
    t('Incident'), statusLabel(d), !routed && t('not routed to {orgName}', { orgName }),
  ].filter(Boolean).join(' · ');

  return (
    <div className="rpl-page rpl-incident">
      <BackButton onClick={onBack}>{t('All incidents')}</BackButton>
      <header className="web-page-header">
        <div className="web-page-header-copy">
          <p className="web-eyebrow">{eyebrow}</p>
          {/* The full place (v1.12.45): street, barangay, district, city. */}
          <h1 className="web-page-title">{fireName(d.place_line || d.designation)}</h1>
          <p className="web-page-description">{sub}</p>
          {live && <Cautions of={d} />}
        </div>
      </header>

      {error && <p className="rpl-inline-error" role="alert">{error}</p>}

      {/* The alarm status first: it is crucial (v1.12.49). */}
      <AlarmStatusBanner
        incident={d}
        action={live && routed && d.under_control_at && can(access, PERM.PRESS_CODES) ? t('Withdraw') : null}
        onAction={() => setWithdrawing(true)}
      />
      {live && <AwayNotice incidents={[d]} here />}
      <ConfirmDialog
        open={withdrawing}
        eyebrow={t('Alarm status')}
        title={t('Withdraw Under control?')}
        description={t('Everyone sees the fire’s alarm level again.')}
        confirmLabel={t('Withdraw')}
        destructive
        onClose={() => setWithdrawing(false)}
        onConfirm={async () => {
          await api.withdrawUnderControl(d.id);
          setWithdrawing(false);
          onEvidenceChanged?.();
        }}
      />

      <div className="rpl-incident-grid">
        <div className="rpl-incident-main">
          <AreaMap lat={d.centroid_lat} lng={d.centroid_lng} label={fireName(d.designation)} pulse={live} />
          <section className="rpl-panel">
            <LifecycleProgress status={d.status} ciarPending={d.ciar_pending} />
            <Facts rows={facts} />
          </section>
        </div>

        <div className="rpl-incident-side">
          {!canAct ? (
            live && <ViewOnly d={d} access={access} orgName={orgName} />
          ) : (
            <>
              {live && (!onScene || !ours) && (
                <Decision
                  d={d}
                  ringing={ringing}
                  access={access}
                  orgName={orgName}
                  busy={busy}
                  acknowledgedNow={acknowledgedNow}
                  onAcknowledge={onAskAcknowledge}
                />
              )}
              {onScene && (
                <OnScene
                  d={d}
                  units={active.length}
                  rollCall={rollCall}
                  requests={requests}
                  onOpenRequest={onOpenRequest}
                  onAskAlarm={mayAskAlarm ? onAskAlarm : null}
                  notYet={askBlocked(access, d)}
                />
              )}
            </>
          )}

          {live && can(access, PERM.PRESS_CODES) && (
            <FireCodesPanel d={d} access={access} onPressed={onEvidenceChanged} />
          )}

          {(d.status === 'post_incident_report' || reports.length > 0) && (
            <section className="rpl-panel rpl-decision" aria-labelledby="rpl-pir-title">
              <div className="rpl-decision-head">
                <h2 className="rpl-decision-title" id="rpl-pir-title">{t('Post-incident report')}</h2>
                <LifecycleChip status={d.status} ciarPending={d.ciar_pending} />
              </div>
              <p className="rpl-decision-body">
                {recordSays(d, reports)}
                {d.pir_waits_until && ` ${t('Without a report, it closes on {date}.', { date: dayOf(d.pir_waits_until) })}`}
              </p>
              {d.pir_waiting?.length > 0 && governsAll(access) && <StillToReport d={d} onStopped={onEvidenceChanged} />}
              {reports.length > 0 && (
                <div className="rpl-record-actions">
                  {onOpenReport && (
                    <button type="button" className="rpl-button rpl-button--secondary" onClick={() => onOpenReport(d.id)}>{t('Open report and CIAR')}</button>
                  )}
                  <button type="button" className="rpl-button rpl-button--secondary" onClick={onPdf} disabled={busy || gettingPdf}>
                    <ButtonFace stage={pdfStage} working={t('Preparing PDF…')}>{t('Download PDF')}</ButtonFace>
                  </button>
                </div>
              )}
            </section>
          )}

          <section className="rpl-panel rpl-timeline-card" aria-labelledby="rpl-timeline-title">
            <h2 className="rpl-decision-title" id="rpl-timeline-title">{live ? t('Timeline') : t('What happened')}</h2>
            <ol className="rpl-timeline">
              {timeline.map((t) => (
                <li key={`${t.title}-${t.at}`} className={`rpl-timeline-item is-${t.tone}`}>
                  <span className="rpl-timeline-time">{clockS(t.at)}</span>
                  <span className="rpl-timeline-title">{t.title}</span>
                  {t.sub && <span className="rpl-timeline-sub">{t.sub}</span>}
                </li>
              ))}
            </ol>
          </section>
        </div>
      </div>

      {/* Who reported, their photos and where they stood are for the
          organizations the Area asked for (A25). */}
      {routed && (
        <section className="rpl-board-section" aria-labelledby="rpl-evidence-title">
          <div className="rpl-section-head">
            <h2 className="rpl-section-title" id="rpl-evidence-title">{t('Reports in this incident')}</h2>
            <span className="rpl-section-meta">{evidence.length}</span>
          </div>
          {evidence.length === 0 ? (
            <p className="rpl-empty-line">{t('No member reports.')}</p>
          ) : (
            <ul className="rpl-evidence">
              {evidence.map((r) => (
                <li key={r.id} className="rpl-evidence-item">
                  {r.photo_url
                    ? (
                      <ZoomablePhoto
                        src={r.photo_url}
                        alt={t('the scene reported by {name}', { name: r.reporter_name || t('a citizen') })}
                        caption={`${r.reporter_name || t('A citizen')} · ${clock(r.created_at)} · ${fireName(d.designation)}`}
                        imageClassName="rpl-evidence-photo"
                      />
                    )
                    : <span className="rpl-evidence-photo is-missing">{t('No photo')}</span>}
                  <span className="rpl-cell-text">
                    <span className="rpl-cell-title">{r.reporter_name || t('Unnamed reporter')}</span>
                    <span className="rpl-cell-meta">
                      {clock(r.created_at)} · {r.user_verified_percent ?? 0}{t('% verified')}{r.gps_discrepancy_flag ? t(' · photo GPS disagrees with the phone') : ''}
                      {!r.has_exif ? t(' · no photo GPS') : ''}
                    </span>
                    <span className="rpl-cell-meta"><Place lat={r.device_lat} lng={r.device_lng} named /></span>
                    <Cautions of={r} />
                    {r.notes && <span className="rpl-evidence-note">“{r.notes}”</span>}
                    {(r.strike_id || r.reporter_strikes > 0 || (canMark && r.reporter_id)) && (
                      <span className="rpl-evidence-strike">
                        {r.strike_id ? (
                          <StatusChip
                            tone="danger"
                            label={r.strike_status === 'awaiting_confirmation'
                              ? t('Marked a prank · waiting for a second check')
                              : r.strike_status === 'overturned'
                                ? t('Marked a prank · strike removed')
                                : t('Marked a prank · strike {step}', { step: r.strike_step })}
                          />
                        ) : r.reporter_strikes > 0 && (
                          <StatusChip
                            tone="warn"
                            label={r.reporter_strikes === 1
                              ? t('Reporter has {count} strike in effect', { count: r.reporter_strikes })
                              : t('Reporter has {count} strikes in effect', { count: r.reporter_strikes })}
                          />
                        )}
                        {canMark && r.reporter_id && !r.strike_id && (
                          <button type="button" className="rpl-button rpl-button--secondary rpl-button--compact" onClick={() => startMark(r)}>
                            {t('Mark as prank')}
                          </button>
                        )}
                      </span>
                    )}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      <ConfirmDialog
        open={confirming}
        eyebrow={t('{designation} · asked for {agenciesOf}', { designation: fireName(d.designation), agenciesOf: agenciesOf(d) })}
        title={d.status === 'reported' ? t('Acknowledge {fire}?', { fire: fireAt(d.designation) }) : t('Acknowledge {fire} for {orgName}?', { fire: fireAt(d.designation), orgName })}
        description={d.status === 'reported'
          ? t('This says {orgName} will check it. It dispatches nobody.', { orgName })
          : t('It is already acknowledged; this adds {orgName}. It dispatches nobody.', { orgName })}
        confirmLabel={t('Acknowledge')}
        onClose={onCancelAcknowledge}
        onConfirm={onConfirmAcknowledge}
      />

      <ConfirmDialog
        open={Boolean(marking)}
        eyebrow={t('Prank or malicious report')}
        title={t('Mark {name}’s report as a prank?', { name: marking?.reporter_name || t('the citizen') })}
        description={t('Only for a report made up or sent to cause trouble, never an honest mistake. This would be their {step}.', {
          step: stepText(nextStep(marking?.reporter_strikes, markSerious)),
        })}
        confirmLabel={t('Mark as prank')}
        destructive
        onClose={() => setMarking(null)}
        onConfirm={confirmMark}
      >
        {marking && (
          <>
            <label className="rpl-field">
              <span className="rpl-field-label">{t('What did staff find?')}</span>
              <textarea value={markReason} onChange={(e) => setMarkReason(e.target.value)} maxLength={500} rows={3} placeholder={t('e.g. The photo was copied from the internet, and no fire was found.')} />
              <span className="rpl-field-help">{t('The citizen reads this in the app.')}</span>
            </label>
            <label className="rpl-check">
              <input type="checkbox" checked={markSerious} onChange={(e) => setMarkSerious(e.target.checked)} />
              <span>{t('Serious case: a truck was sent out, or a real household was targeted (at least the 3rd strike)')}</span>
            </label>
          </>
        )}
      </ConfirmDialog>
    </div>
  );
}
