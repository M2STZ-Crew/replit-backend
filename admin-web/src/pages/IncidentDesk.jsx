import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { api } from '../api/client.js';
import { useAuth } from '../auth.jsx';
import AwayNotice from '../components/AwayNotice.jsx';
import { useConsole } from '../components/ConsoleShell.jsx';
import IncidentDetail from '../components/incidents/IncidentDetail.jsx';
import IncidentTable from '../components/incidents/IncidentTable.jsx';
import OverlapReview from '../components/incidents/OverlapReview.jsx';
import AlarmEscalationDialog from '../components/requests/AlarmEscalationDialog.jsx';
import { EmptyState, PageHeader, Pager, Select, StatePanel, usePager } from '../components/ui/index.js';
import { useLiveFeed, useSurfaceVisit } from '../live/LiveFeed.jsx';
import { useIncidentChannel, useLiveEvents } from '../live/socket.js';
import { acknowledgedByUs, actsOn, splitsIncidents, yourOrg } from '../lib/access.js';
import { degrees, fireAt, knownAddress, fireName } from '../lib/place.js';
import { requestItems } from '../lib/requests.js';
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
 * an Area (PRD v13 §4.5.2: Reject is the Coordinator's, before anyone goes). */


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

// Report due is another list's, read when it is picked: nothing to test here.
function hasStatus(access, inc, key) {
  if (key === 'all' || key === 'post_incident_report') return true;
  if (key === 'to_acknowledge') return actsOn(access, inc) && !acknowledgedByUs(access, inc);
  return inc.status === key;
}

export default function IncidentDesk({ focusId = null, initialTab = null, onOpenRequest = null, onOpenReport = null }) {
  const { incidents: live, loaded, failed, loadedAt, refresh: refreshFeed, acknowledge } = useLiveFeed();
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
  const [fetched, setFetched] = useState({ post_incident_report: null, closed: null });
  const [fetchError, setFetchError] = useState(null);

  const [selectedId, setSelectedId] = useState(focusId);
  const [detail, setDetail] = useState(null);
  const [detailState, setDetailState] = useState('idle');
  const [evidence, setEvidence] = useState([]);
  const [dispatches, setDispatches] = useState([]);
  const [requests, setRequests] = useState({ alarms: [], fields: [] });
  const [rollCall, setRollCall] = useState(null);
  const [reports, setReports] = useState([]);
  const [busy, setBusy] = useState(false);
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

  const needs = tab === 'closed' ? 'closed' : status === 'post_incident_report' ? 'post_incident_report' : null;
  const loadList = useCallback(async (key) => {
    if (!key) return;
    setFetchError(null);
    try {
      const rows = await api.incidents({ activeOnly: false, status: key, limit: 200 });
      setFetched((f) => ({ ...f, [key]: Array.isArray(rows) ? rows : [] }));
    } catch (e) {
      setFetchError(e.message || tr('The incidents could not be loaded.'));
    }
  }, []);
  useEffect(() => { loadList(needs); }, [needs, loadList]);

  const source = needs ? fetched[needs] : live;
  const routedCount = useMemo(() => live.filter((inc) => actsOn(access, inc)).length, [live, access]);
  // Everything but the status: what each status's count is taken from.
  const matches = useCallback((inc, confidence) => {
    if (tab === 'routed' && !actsOn(access, inc)) return false;
    if (confidence !== 'any' && inc.confidence_band !== confidence) return false;
    const term = query.trim().toLowerCase();
    return !term || `${inc.designation} ${fireName(inc.designation)} ${knownAddress(inc.centroid_lat, inc.centroid_lng) ?? ''} ${degrees(inc.centroid_lat, inc.centroid_lng)}`.toLowerCase().includes(term);
  }, [tab, query, access]);
  const statusKey = tab === 'closed' ? 'all' : status;
  const rows = useMemo(
    () => (source ?? []).filter((inc) => matches(inc, band) && hasStatus(access, inc, statusKey)),
    [source, matches, band, statusKey, access],
  );
  const filtered = Boolean(query || band !== 'any' || statusKey !== 'all');
  const { shown, pager } = usePager(rows, { key: 'incidents', reset: [tab, status, band, query] });

  // How many each choice would list. Report due's once its list has been read.
  const statusOptions = STATUSES.map((s) => {
    const from = s.key === 'post_incident_report' ? fetched[s.key] : loaded ? live : null;
    const count = s.key === 'all' || !from
      ? null
      : from.filter((inc) => matches(inc, band) && hasStatus(access, inc, s.key)).length;
    return { key: s.key, label: s.label, count };
  });
  const confidenceOptions = CONFIDENCE.map((c) => ({
    key: c.key,
    label: c.label,
    count: c.key === 'any' || !(needs ? source : loaded)
      ? null
      : source.filter((inc) => matches(inc, c.key) && hasStatus(access, inc, statusKey)).length,
  }));

  const selectedRef = useRef(selectedId);
  selectedRef.current = selectedId;
  // What moves while the incident itself stays as it is: the requests for help
  // on it, and what the residents around it answered (A26).
  const loadAside = useCallback(async (id) => {
    const summary = liveRef.current.find((i) => i.id === id);
    const routed = !summary || actsOn(accessRef.current, summary);
    const [alarms, fields, answers] = await Promise.all([
      api.alarmRequests().catch(() => null),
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
  useIncidentChannel(selectedId);
  useLiveEvents(
    () => { if (selectedRef.current) loadAside(selectedRef.current); },
    'roll_call', 'field_request', 'alarm_request',
  );
  useEffect(() => {
    if (!selectedId) return undefined;
    const timer = setInterval(() => { if (!document.hidden) loadAside(selectedId); }, REREAD_MS);
    return () => clearInterval(timer);
  }, [selectedId, loadAside]);

  const loadDetail = useCallback(async (id) => {
    if (!id) { setDetail(null); setDetailState('idle'); return; }
    setDetailState((s) => (s === 'ready' ? 'ready' : 'loading'));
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
      setDetail(d);
      setEvidence(Array.isArray(r) ? [...r].sort((a, b) => new Date(a.created_at) - new Date(b.created_at)) : []);
      setDispatches(Array.isArray(x) ? x : []);
      // One per responding team. An API from before that returns a single one.
      setReports(d?.has_post_incident_report
        ? await api.postIncidentReports(id)
            .catch(() => api.postIncidentReport(id).then((one) => [one]).catch(() => []))
        : []);
      setDetailState('ready');
    } catch (e) {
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

  // The feed polls; when the open incident's summary changes (a new report, a
  // status move, another Accept) read its detail again.
  const liveSig = useMemo(() => {
    const s = live.find((i) => i.id === selectedId);
    return s ? JSON.stringify([s.updated_at, s.status, s.accepted_agencies]) : '';
  }, [live, selectedId]);
  useEffect(() => {
    if (liveSig) loadDetail(selectedId);
  }, [liveSig]); // selectedId is folded into liveSig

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
    setBusy(true);
    setError(null);
    try {
      await api.incidentReportPdf(detail.id, detail.designation);
    } catch (e) {
      setError(e.message || tr('The report could not be downloaded.'));
    } finally {
      setBusy(false);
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
          evidence={evidence}
          dispatches={dispatches}
          requests={requestItems(access, me, requests)}
          rollCall={rollCall}
          onOpenRequest={onOpenRequest}
          onOpenReport={onOpenReport}
          reports={reports}
          busy={busy}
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

  const listLoading = needs ? fetched[needs] == null && !fetchError : !loaded;
  const emptyMessage = filtered
    ? tr('Nothing matches these filters.')
    : tab === 'closed'
      ? tr('Nothing closed yet.')
      : tab === 'routed'
        ? tr('Nothing is routed to you right now. An incident that asks for your agency appears here, with its sound.')
        : tr('No active incidents. A new incident appears here the moment its first report is clustered.');

  return (
    <div className="rpl-page">
      <PageHeader
        eyebrow={org?.name ?? tr('Operations')}
        title={tr('Incidents')}
        description={split
          ? tr('Every active incident in Metro Manila. You can act on the ones routed to you.')
          : tr('Every active incident in Metro Manila. Open one to see it in full and acknowledge it.')}
      />

      <AwayNotice incidents={live} />

      {overlaps.map((o) => (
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

      <div className="rpl-tabs rpl-tabs--page" role="tablist" aria-label={tr('Incident lists')}>
        {[
          { key: 'active', label: tr('All active') },
          ...(split ? [{ key: 'routed', label: tr('Routed to you'), count: routedCount }] : []),
          { key: 'closed', label: tr('Closed') },
        ].map((t) => (
          <button
            key={t.key}
            type="button"
            role="tab"
            aria-selected={tab === t.key}
            className={`rpl-tab${tab === t.key ? ' is-active' : ''}`}
            onClick={() => setTab(t.key)}
          >
            {t.label}
            {t.count > 0 && <span className="web-count-badge" aria-label={tr('{count} routed to you', { count: t.count })}>{t.count}</span>}
          </button>
        ))}
      </div>

      <div className="rpl-filters">
        <SearchBox label={tr('Search incidents')} placeholder={tr('Search areas and coordinates')} value={query} onChange={setQuery} />
        {tab !== 'closed' && (
          <Select label={tr('Status')} value={status} onChange={setStatus} options={statusOptions} />
        )}
        <Select label={tr('Confidence')} value={band} onChange={setBand} options={confidenceOptions} />
      </div>

      {(fetchError || (!needs && failed)) && (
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
              onClick={() => (fetchError ? loadList(needs) : refreshFeed())}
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
              ? tr('An incident that asks for your agency appears here, with its sound. Every other one is under All active.')
              : tr('New reports appear here with a sound. Closed incidents are under Closed.')}
        </EmptyState>
      ) : (rows.length > 0 || !(fetchError || failed)) ? (
        <>
          <IncidentTable
            incidents={shown}
            lastViewed={tab !== 'closed' ? lastViewed : null}
            onOpen={open}
            emptyMessage={emptyMessage}
            staleAt={!needs && failed ? loadedAt : null}
            yourOrg={orgStatus}
          />
          <Pager {...pager} />
        </>
      ) : null}
    </div>
  );
}
