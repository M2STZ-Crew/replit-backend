import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { api } from '../api/client.js';
import { useAuth } from '../auth.jsx';
import AwayNotice from '../components/AwayNotice.jsx';
import { useConsole } from '../components/ConsoleShell.jsx';
import IncidentDetail from '../components/incidents/IncidentDetail.jsx';
import IncidentTable from '../components/incidents/IncidentTable.jsx';
import OverlapReview from '../components/incidents/OverlapReview.jsx';
import AlarmEscalationDialog from '../components/requests/AlarmEscalationDialog.jsx';
import { EmptyState, PageHeader, Pager, Select, StatePanel, Tabs, usePager } from '../components/ui/index.js';
import { useLiveFeed, useSurfaceVisit } from '../live/LiveFeed.jsx';
import { useIncidentNews, useLiveEvents } from '../live/socket.js';
import { acknowledgedByUs, actsOn, concerns, overlapsToDecide, splitsIncidents, yourOrg } from '../lib/access.js';
import { degrees, fireAt, fireName } from '../lib/place.js';
import { requestItems } from '../lib/requests.js';
import { OFF_FEED } from '../lib/status.js';
import { useClosedIncidents } from '../lib/useClosedIncidents.js';
import { t as tr } from '../i18n/i18n.jsx';
import SearchBox from '../components/ui/SearchBox.jsx';
import BackButton from '../components/ui/BackButton.jsx';
import Mark from '../components/ui/Mark.jsx';

/* Incidents (REPLIT (MAIN) 10 · A22 865:2061, A23–A28, A80–A82, A84).
 *
 * The list: every active Area, searchable and filtered by status and
 * confidence, a page at a time. Opening one shows it in full (IncidentDetail)
 * where this Admin may acknowledge it. v1.12.50 (22 Nov 2026): no Agency
 * filter, and To acknowledge lists what this organisation hasn't (answered
 * "Same rule as the card").
 *
 * An Admin that acts on some Areas only gets "Routed to you" — the Areas that
 * asked for its agency — and the "Your org" column (lib/access.js). Every
 * other Area it can open and follow, view only (A25). An Admin never rejects
 * an Area (PRD v13 §4.5.2: Reject is the Coordinator's, before anyone goes).
 *
 * v1.12.65 (27 Dec 2026: "it needs to reload every after fire cycle (in the
 * phone it is fire out, while in console it is not)"): a fire that is out
 * leaves the live feed, and the open incident was only read again while it was
 * in it. It now follows the incident's own news to its end, and Report due
 * and Closed are read again as incidents move.
 *
 * v1.12.69 (27 Dec 2026): Routed to you and To acknowledge hold the incidents
 * that alerted this station. One of another city is under All active, marked
 * with its city; it can be opened and acknowledged all the same.
 *
 * v1.12.75: the closed ones are searched on the server, a page at a time
 * (lib/useClosedIncidents.js). One whose report is due closes by itself after a
 * week, so those are still read in one go. */


const STATUSES = [
  { key: 'all', get label() { return tr('All active'); } },
  { key: 'to_acknowledge', get label() { return tr('To acknowledge'); } },
  { key: 'verified', get label() { return tr('Acknowledged'); } },
  { key: 'en_route', get label() { return tr('On route'); } },
  { key: 'arrived', get label() { return tr('Arrived'); } },
  { key: 'post_incident_report', get label() { return tr('Report due'); } },
];
const CONFIDENCE = [
  { key: 'any', get label() { return tr('Any'); } },
  { key: 'high', get label() { return tr('High'); } },
  { key: 'medium', get label() { return tr('Medium'); } },
  { key: 'low', get label() { return tr('Low'); } },
];
// A water, equipment or backup request on the open incident, answered or not.
const EVERY_REQUEST = ['sent', 'acknowledged', 'accepted', 'declined', 'done', 'cancelled'];
const REREAD_MS = 30_000;
// Nothing moves an incident any more.
const ENDED = ['closed', 'rejected', 'declined', 'merged'];

// What of an incident's row says that its page is to be read again.
const stamp = (inc) => JSON.stringify([
  inc.updated_at, inc.status, inc.requested_agencies, inc.accepted_agencies, inc.alerted,
  inc.going_organization_ids,
]);

// Report due is another list's, read when it is picked: nothing to test here.
function hasStatus(access, inc, key) {
  if (key === 'all' || key === 'post_incident_report') return true;
  if (key === 'to_acknowledge') return concerns(access, inc) && !acknowledgedByUs(access, inc);
  return inc.status === key;
}

export default function IncidentDesk({ focusId = null, initialTab = null, onOpenRequest = null, onOpenReport = null }) {
  const { incidents: live, loaded, failed, silent, loadedAt, refresh: refreshFeed, alarms: ringing, acknowledge } = useLiveFeed();
  const { org, console: access } = useConsole();
  const me = useAuth()?.user ?? null;
  const lastViewed = useSurfaceVisit('incidents');
  const split = splitsIncidents(access);
  const orgStatus = split ? (inc) => yourOrg(access, inc) : null;
  // Read by loadDetail through refs, so a 12 s poll does not reload the open
  // incident (that is what liveSig below is for).
  const liveRef = useRef(live);
  liveRef.current = live;
  const accessRef = useRef(access);
  accessRef.current = access;

  const [tab, setTab] = useState(split && initialTab === 'routed' ? 'routed' : 'active');
  const [status, setStatus] = useState('all');
  const [band, setBand] = useState('any');
  const [query, setQuery] = useState('');
  // Those whose report is due, once their list was asked for.
  const [due, setDue] = useState(null);
  const [dueError, setDueError] = useState(null);

  const [selectedId, setSelectedId] = useState(focusId);
  const [detail, setDetail] = useState(null);
  const [detailState, setDetailState] = useState('idle');
  const [evidence, setEvidence] = useState([]);
  const [dispatches, setDispatches] = useState([]);
  const [requests, setRequests] = useState({ alarms: [], fields: [] });
  const [rollCall, setRollCall] = useState(null);
  const [reports, setReports] = useState([]);
  const [busy, setBusy] = useState(false);
  const [gettingPdf, setGettingPdf] = useState(false);
  const [error, setError] = useState(null);
  const [confirming, setConfirming] = useState(false);
  const [notice, setNotice] = useState(null);
  const [overlaps, setOverlaps] = useState([]);
  const [reviewing, setReviewing] = useState(null);
  const [askingAlarm, setAskingAlarm] = useState(false);
  useEffect(() => {
    if (!notice) return undefined;
    const t = setTimeout(() => setNotice(null), 6000);
    return () => clearTimeout(t);
  }, [notice]);

  // Arriving on an incident from the alarm, a desktop alert, the board or the
  // map is seeing it: its alarm stops. So does opening it from the list.
  useEffect(() => {
    if (focusId) acknowledge(focusId);
  }, [focusId, acknowledge]);

  // Pending overlaps (A27) come and go within two minutes, so they are read
  // again whenever the live feed moves.
  const loadOverlaps = useCallback(() => {
    api.pendingOverlaps()
      .then((rows) => setOverlaps(Array.isArray(rows) ? rows : []))
      .catch(() => setOverlaps([]));
  }, []);
  const feedSig = live.map((i) => `${i.id}:${i.updated_at}`).join('|');
  useEffect(() => { loadOverlaps(); }, [feedSig, loadOverlaps]);

  const inClosed = tab === 'closed';
  const closed = useClosedIncidents(inClosed, { query, band: band === 'any' ? null : band });
  const inDue = !inClosed && status === 'post_incident_report';
  const loadDue = useCallback(async ({ quiet = false } = {}) => {
    if (!quiet) setDueError(null);
    try {
      const rows = await api.incidents({ activeOnly: false, status: 'post_incident_report', limit: 500 });
      setDue(Array.isArray(rows) ? rows : []);
      setDueError(null);
    } catch (e) {
      // A list that was read stays when only a later check of it fails.
      if (!quiet) setDueError(e.message || tr('The incidents could not be loaded.'));
    }
  }, []);
  useEffect(() => { if (inDue) loadDue(); }, [inDue, loadDue]);
  // The lists read so far, again as incidents move.
  const rereadLists = useRef(null);
  rereadLists.current = () => {
    if (inDue || due) loadDue({ quiet: true });
    if (inClosed) closed.reload({ quiet: true });
  };
  useLiveEvents(() => rereadLists.current(), 'area');

  const fetchError = inClosed ? closed.error : inDue ? dueError : null;
  const source = inClosed ? closed.rows : inDue ? due : live;
  const routedCount = useMemo(() => live.filter((inc) => concerns(access, inc)).length, [live, access]);
  // Everything but the status: what each status's count is taken from.
  const matches = useCallback((inc, confidence) => {
    if (tab === 'routed' && !concerns(access, inc)) return false;
    if (confidence !== 'any' && inc.confidence_band !== confidence) return false;
    const term = query.trim().toLowerCase();
    return !term || `${inc.designation} ${fireName(inc.designation)} ${inc.city ?? ''} ${inc.place_line ?? ''} ${degrees(inc.centroid_lat, inc.centroid_lng)}`.toLowerCase().includes(term);
  }, [tab, query, access]);
  const statusKey = inClosed ? 'all' : status;
  const rows = useMemo(
    () => (inClosed ? closed.rows : (source ?? []).filter((inc) => matches(inc, band) && hasStatus(access, inc, statusKey))),
    [inClosed, closed.rows, source, matches, band, statusKey, access],
  );
  const filtered = Boolean(query || band !== 'any' || statusKey !== 'all');
  const own = usePager(rows, { key: 'incidents', reset: [tab, status, band, query] });
  const shown = inClosed ? rows : own.shown;
  const pager = inClosed ? closed.pager : own.pager;

  // How many each choice would list. Report due's once its list has been read.
  const statusOptions = STATUSES.map((s) => {
    const from = s.key === 'post_incident_report' ? due : loaded ? live : null;
    const count = s.key === 'all' || !from
      ? null
      : from.filter((inc) => matches(inc, band) && hasStatus(access, inc, s.key)).length;
    return { key: s.key, label: s.label, count };
  });
  const confidenceOptions = CONFIDENCE.map((c) => ({
    key: c.key,
    label: c.label,
    count: c.key === 'any' || !(inClosed ? closed.bands : inDue ? due : loaded)
      ? null
      : inClosed
        ? closed.bands[c.key] ?? 0
        : source.filter((inc) => matches(inc, c.key) && hasStatus(access, inc, statusKey)).length,
  }));

  const selectedRef = useRef(selectedId);
  selectedRef.current = selectedId;
  const shownRef = useRef(null);
  shownRef.current = detail?.id === selectedId ? detail : null;
  // What moves while the incident itself stays as it is: the requests for help
  // on it, and what the residents around it answered (A26).
  const loadAside = useCallback(async (id) => {
    const summary = liveRef.current.find((i) => i.id === id);
    const routed = !summary || actsOn(accessRef.current, summary);
    const [alarms, fields, answers] = await Promise.all([
      api.alarmRequests(null, { areaId: id }).catch(() => null),
      routed ? api.fieldRequests(EVERY_REQUEST, { areaId: id }).catch(() => null) : null,
      routed ? api.rollCall(id).catch(() => null) : null,
    ]);
    if (selectedRef.current !== id) return;
    // One that couldn't be read leaves what was there.
    setRequests((was) => ({
      alarms: Array.isArray(alarms) ? alarms.filter((row) => row.area_id === id) : was.alarms,
      fields: Array.isArray(fields) ? fields : was.fields,
    }));
    setRollCall((was) => answers ?? was);
  }, []);
  useLiveEvents(
    () => { if (selectedRef.current) loadAside(selectedRef.current); },
    'roll_call', 'field_request', 'alarm_request',
  );

  const reading = useRef(0);
  const loadDetail = useCallback(async (id, { quiet = false } = {}) => {
    reading.current += 1;
    const mine = reading.current;
    if (!id) { setDetail(null); setDetailState('idle'); return; }
    if (!quiet) setDetailState((s) => (s === 'ready' ? 'ready' : 'loading'));
    try {
      // Who reported is for the organisations the Area asked for (A25): an
      // Area routed elsewhere is opened without it.
      const summary = liveRef.current.find((i) => i.id === id);
      const routed = !summary || actsOn(accessRef.current, summary);
      const [d, r, x] = await Promise.all([
        api.incident(id),
        routed ? api.incidentReports(id).catch(() => []) : Promise.resolve([]),
        api.incidentDispatches(id).catch(() => []),
        loadAside(id),
      ]);
      // One per responding team. An API from before that returns a single one.
      const filed = d?.has_post_incident_report
        ? await api.postIncidentReports(id)
            .catch(() => api.postIncidentReport(id).then((one) => [one]).catch(() => []))
        : [];
      // Another read started since: that one has the later news.
      if (reading.current !== mine) return;
      setDetail(d);
      setEvidence(Array.isArray(r) ? [...r].sort((a, b) => new Date(a.created_at) - new Date(b.created_at)) : []);
      setDispatches(Array.isArray(x) ? x : []);
      setReports(filed);
      setDetailState('ready');
    } catch (e) {
      // What was read stays when only a later check of it fails.
      if (reading.current !== mine || (quiet && shownRef.current)) return;
      setDetailState('error');
      setError(e.message || tr('This incident could not be loaded.'));
    }
  }, [loadAside]);

  useEffect(() => {
    setError(null);
    setConfirming(false);
    setRequests({ alarms: [], fields: [] });
    setRollCall(null);
    loadDetail(selectedId);
  }, [selectedId, loadDetail]);

  // Each stage of the open incident, as it happens and to the very end.
  useIncidentNews(selectedId, () => loadDetail(selectedRef.current, { quiet: true }));

  // Should the live connection be down, the feed's own polls say it: the row
  // changed, or it left the feed while the page still has it under way. A
  // moment later, for the news that is usually being read already.
  const row = useMemo(() => {
    const inc = live.find((i) => i.id === selectedId);
    return inc ? stamp(inc) : '';
  }, [live, selectedId]);
  useEffect(() => {
    if (!selectedId || !loaded) return undefined;
    const timer = setTimeout(() => {
      const shown = shownRef.current;
      if (!shown) return;
      const moved = row ? row !== stamp(shown) : !OFF_FEED.includes(shown.status);
      if (moved) loadDetail(selectedId, { quiet: true });
    }, 1500);
    return () => clearTimeout(timer);
  }, [row, loaded, selectedId, loadDetail]);

  // Off the feed no poll says when the reports are in and the CIAR is
  // attached: read all of it, where a live one only needs what is beside it.
  useEffect(() => {
    const timer = setInterval(() => {
      if (document.hidden) return;
      const id = selectedRef.current;
      const status = shownRef.current?.status;
      if (!id) rereadLists.current();
      else if (OFF_FEED.includes(status) && !ENDED.includes(status)) loadDetail(id, { quiet: true });
      else loadAside(id);
    }, REREAD_MS);
    return () => clearInterval(timer);
  }, [loadAside, loadDetail]);

  function open(inc) {
    setNotice(null);
    setSelectedId(inc.id);
    acknowledge(inc.id);
  }

  async function confirmAcknowledge() {
    setBusy(true);
    setError(null);
    try {
      await api.incidentAccept(detail.id);
      await Promise.all([refreshFeed(), loadDetail(detail.id)]);
      setConfirming(false);
      setNotice(org?.id && org?.name
        ? tr('Acknowledged {fire} for {org}', { fire: fireAt(detail.designation), org: org.name })
        : tr('Acknowledged {fire}', { fire: fireAt(detail.designation) }));
    } finally {
      setBusy(false);
    }
  }

  async function downloadPdf() {
    setGettingPdf(true);
    setError(null);
    try {
      await api.incidentReportPdf(detail.id, detail.designation);
    } catch (e) {
      setError(e.message || tr('The report could not be downloaded.'));
    } finally {
      setGettingPdf(false);
    }
  }

  if (reviewing) {
    return (
      <>
        <OverlapReview
          overlap={reviewing}
          onBack={() => setReviewing(null)}
          onDone={async (message) => {
            setReviewing(null);
            setNotice(message);
            await refreshFeed();
            loadOverlaps();
          }}
        />
      </>
    );
  }

  if (selectedId) {
    if (detailState === 'error' && !detail) {
      return (
        <div className="rpl-page">
          <BackButton onClick={() => setSelectedId(null)}>{tr('All incidents')}</BackButton>
          <StatePanel kind="error" title={tr('This incident couldn’t load')} description={error} onRetry={() => loadDetail(selectedId)} />
        </div>
      );
    }
    if (!detail || detail.id !== selectedId) {
      return <div className="rpl-page"><StatePanel kind="loading" skeleton="detail" rows={3} title={tr('Loading the incident…')} /></div>;
    }
    return (
      <>
        <IncidentDetail
          detail={detail}
          ringing={ringing.some((inc) => inc.id === detail.id)}
          evidence={evidence}
          dispatches={dispatches}
          requests={requestItems(access, me, requests)}
          rollCall={rollCall}
          onOpenRequest={onOpenRequest}
          onOpenReport={onOpenReport}
          reports={reports}
          busy={busy}
          gettingPdf={gettingPdf}
          error={error}
          confirming={confirming}
          acknowledgedNow={!!notice}
          onAskAcknowledge={() => setConfirming(true)}
          onCancelAcknowledge={() => setConfirming(false)}
          onConfirmAcknowledge={confirmAcknowledge}
          onBack={() => { setSelectedId(null); setNotice(null); }}
          onPdf={downloadPdf}
          access={access}
          orgName={org?.name ?? tr('your organization')}
          onAskAlarm={() => setAskingAlarm(true)}
          onEvidenceChanged={() => loadDetail(selectedId)}
        />
        <AlarmEscalationDialog
          open={askingAlarm}
          areas={[detail]}
          bfpName="BFP"
          onClose={() => setAskingAlarm(false)}
          onSend={async ({ areaId, level, justification }) => {
            await api.alarmRequestCreate({ areaId, level, justification });
            setAskingAlarm(false);
            setNotice(tr('Asked BFP to raise {fire} to {level}', { fire: fireAt(detail.designation), level: level.replace(/_/g, ' ') }));
            await loadDetail(detail.id);
          }}
        />
        {notice && (
          <div className="rpl-toast" role="status">
            <Mark name="check" />
            {notice}
          </div>
        )}
      </>
    );
  }

  const listLoading = inClosed ? !closed.loaded && !fetchError : inDue ? due == null && !fetchError : !loaded;
  const emptyMessage = filtered
    ? tr('Nothing matches these filters.')
    : tab === 'closed'
      ? tr('Nothing closed yet.')
      : tab === 'routed'
        ? tr('Incidents that alert your organization appear here, with a sound.')
        : tr('No active incidents.');

  return (
    <div className="rpl-page">
      <PageHeader
        eyebrow={org?.name ?? tr('Operations')}
        title={tr('Incidents')}
        description={inClosed
          ? tr('Every closed incident, the newest first.')
          : split
            ? tr('Every active incident in Metro Manila. The ones for you are under Routed to you.')
            : tr('Every active incident in Metro Manila.')}
      />

      <AwayNotice incidents={live} />

      {overlapsToDecide(overlaps, live).map((o) => (
        <div className="rpl-overlap-alert" key={o.id} role="status">
          <span className="rpl-overlap-alert-mark" aria-hidden="true">!</span>
          <span className="rpl-overlap-alert-text">
            <span className="rpl-cell-title">{tr('{a} and {b} may be the same fire', { a: fireName(o.area_a_designation), b: fireName(o.area_b_designation) })}</span>
            <span className="rpl-cell-meta">{tr('{m} m apart · decide in the next two minutes, or they stay separate', { m: Math.round(o.distance_m) })}</span>
          </span>
          <button type="button" className="rpl-button rpl-button--secondary rpl-button--compact" onClick={() => setReviewing(o)}>{tr('Review')}</button>
        </div>
      ))}

      {notice && (
        <div className="rpl-toast" role="status">
          <Mark name="check" />
          {notice}
        </div>
      )}

      <Tabs
        label={tr('Incident lists')}
        className="rpl-tabs--page"
        at={tab}
        onPick={setTab}
        tabs={[
          { key: 'active', label: tr('All active') },
          ...(split ? [{
            key: 'routed',
            label: tr('Routed to you'),
            badge: routedCount > 0 && <span className="web-count-badge" aria-label={tr('{count} routed to you', { count: routedCount })}>{routedCount}</span>,
          }] : []),
          { key: 'closed', label: tr('Closed') },
        ]}
      />

      <div className="rpl-filters">
        <SearchBox label={tr('Search incidents')} placeholder={tr('Search areas and coordinates')} value={query} onChange={setQuery} />
        {tab !== 'closed' && (
          <Select label={tr('Status')} value={status} onChange={setStatus} options={statusOptions} />
        )}
        <Select label={tr('Confidence')} value={band} onChange={setBand} options={confidenceOptions} />
      </div>

      {/* The feed's own failure is on top of the page after half a minute. */}
      {(fetchError || (!inClosed && !inDue && failed && !silent)) && (
        <div className="rpl-alert rpl-alert--danger" role="alert">
          <span className="rpl-alert-mark" aria-hidden="true">!</span>
          <div className="rpl-alert-text">
            <p className="rpl-alert-title">{tr('Couldn’t load incidents')}</p>
            <p className="rpl-alert-body">
              {fetchError
                ? tr('{fetchError} Check your connection, then try again.', { fetchError })
                : tr('Check your connection. Alerts with sound start again when the console reconnects.')}
            </p>
            <button
              type="button"
              className="rpl-text-button"
              onClick={() => (!fetchError ? refreshFeed() : inClosed ? closed.reload() : loadDue())}
            >{tr('Try again')}</button>
          </div>
        </div>
      )}

      {listLoading && !failed ? (
        <StatePanel kind="loading" title={tr('Loading incidents…')} />
      ) : rows.length === 0 && !filtered && !(fetchError || failed) ? (
        <EmptyState
          icon="requests"
          title={tab === 'closed' ? tr('Nothing closed yet') : tab === 'routed' ? tr('Nothing routed to you') : tr('No active incidents in Metro Manila')}
        >
          {tab === 'closed'
            ? tr('An incident lands here once its reports are in and its CIAR is attached.')
            : tab === 'routed'
              ? tr('Incidents that alert your organization appear here, with a sound. The others are under All active.')
              : tr('New reports appear here, with a sound.')}
        </EmptyState>
      ) : (rows.length > 0 || !(fetchError || failed)) ? (
        <>
          <IncidentTable
            incidents={shown}
            lastViewed={tab !== 'closed' ? lastViewed : null}
            onOpen={open}
            emptyMessage={emptyMessage}
            staleAt={!inClosed && !inDue && failed ? loadedAt : null}
            yourOrg={orgStatus}
            list={[tab, status, band, query, pager.page, pager.pageSize].join('|')}
          />
          <Pager {...pager} />
        </>
      ) : null}
    </div>
  );
}
