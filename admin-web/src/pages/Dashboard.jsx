import { Suspense, lazy, useCallback, useEffect, useMemo, useState } from 'react';

import { useAuth } from '../auth.jsx';
import AlarmBanner from '../components/AlarmBanner.jsx';
import ConsoleShell from '../components/ConsoleShell.jsx';
import { MOVED, destinationKeys } from '../components/shell/nav.js';
import { StatePanel } from '../components/ui/index.js';
import * as records from '../integrations/records.js';
import { consoleOf } from '../lib/access.js';
import { LiveFeedProvider } from '../live/LiveFeed.jsx';
import { OPEN_INCIDENT_EVENT, OPEN_REQUEST_EVENT } from '../sound/alarm.js';
import SituationBoard from './SituationBoard.jsx';
import { t } from '../i18n/i18n.jsx';

// A place opened with Edit on the live map (v1.12.47); a new one remounts.
const pointKey = (p) => (p ? `${p.layer}:${p.id}` : 'all');

/* Every destination but the Dashboard loads on first use, so signing in
 * fetches the console's frame and its first screen, not every page and the
 * map library behind them. Once the Dashboard is up, the rest are fetched in
 * the background, so moving between pages still feels immediate. */
const PAGES = {
  incidents: () => import('./IncidentDesk.jsx'),
  map: () => import('./LiveMapPage.jsx'),
  requests: () => import('./Requests.jsx'),
  mapsettings: () => import('./MapManagement.jsx'),
  reports: () => import('./Reports.jsx'),
  audit: () => import('./ActionRecord.jsx'),
  organization: () => import('./Organization.jsx'),
  accounts: () => import('./Accounts.jsx'),
  idreview: () => import('./IdReview.jsx'),
  strikes: () => import('./PrankReports.jsx'),
  affiliates: () => import('./Affiliates.jsx'),
  settings: () => import('./Settings.jsx'),
};
const IncidentDesk = lazy(PAGES.incidents);
const LiveMapPage = lazy(PAGES.map);
const Requests = lazy(PAGES.requests);
const MapManagement = lazy(PAGES.mapsettings);
const Reports = lazy(PAGES.reports);
const ActionRecord = lazy(PAGES.audit);
const Organization = lazy(PAGES.organization);
const Accounts = lazy(PAGES.accounts);
const IdReview = lazy(PAGES.idreview);
const PrankReports = lazy(PAGES.strikes);
const Affiliates = lazy(PAGES.affiliates);
const Settings = lazy(PAGES.settings);

/* The open destination lives in the address (#/incidents), so a reload stays
 * where the operator was instead of going back to the Dashboard. A
 * destination this Admin's organisation does not have (#/affiliates for a
 * police Admin) opens the Dashboard instead. */
function destinationFromHash(keys) {
  const typed = window.location.hash.replace(/^#\/?/, '');
  const key = MOVED[typed] ?? typed;
  return keys.has(key) ? key : 'dashboard';
}

// An old page's address becomes the page's it moved to (#/water).
function followMove() {
  const key = MOVED[window.location.hash.replace(/^#\/?/, '')];
  if (!key) return;
  window.history.replaceState(null, '', `${window.location.pathname}${window.location.search}#/${key}`);
}

export default function Dashboard() {
  return (
    <LiveFeedProvider>
      <Console />
    </LiveFeedProvider>
  );
}

function Destination({ active, focusId, focusTab, focusPoint, go }) {
  switch (active) {
    case 'dashboard':
      return <SituationBoard onNavigate={go} />;
    case 'incidents':
      return (
        <IncidentDesk
          onOpenRequest={(requestKey) => go('requests', { requestKey })}
          onOpenReport={(incidentId) => go('reports', { incidentId, tab: 'ciar' })}
          key={`${focusId ?? 'desk'}:${focusTab ?? ''}`}
          focusId={focusId}
          initialTab={focusTab}
        />
      );
    case 'map':
      return (
        <LiveMapPage
          onOpenIncident={(incidentId) => go('incidents', { incidentId })}
          onManage={() => go('mapsettings')}
          onEditPoint={(layer, id) => go('mapsettings', { tab: layer, point: { layer, id } })}
        />
      );
    case 'requests':
      return (
        <Requests
          key={focusId ?? 'requests'}
          focusKey={focusId}
          readRequests={records.readRequests}
          onOpenIncident={(incidentId) => go('incidents', { incidentId })}
        />
      );
    case 'mapsettings':
      return (
        <MapManagement
          key={pointKey(focusPoint)}
          initialLayer={focusTab}
          initialEdit={focusPoint}
          onOpenIncident={(incidentId) => go('incidents', { incidentId })}
        />
      );
    case 'reports':
      return (
        <Reports
          key={focusId ?? 'reports'}
          focusId={focusId}
          focusTab={focusTab}
          readReports={records.readReports}
          readIncidentReports={records.readIncidentReports}
          readCiar={records.readCiar}
          readAuditTrail={records.readAuditTrail}
          addCorrection={records.addCorrection}
          downloadIncidentPdf={records.downloadIncidentPdf}
        />
      );
    case 'audit':
      return <ActionRecord onOpenIncident={(incidentId) => go('incidents', { incidentId })} />;
    case 'organization':
      return <Organization onNavigate={go} />;
    case 'idreview':
      return <IdReview />;
    case 'strikes':
      return <PrankReports />;
    case 'affiliates':
      return <Affiliates />;
    case 'settings':
      return <Settings />;
    default:
      return <Accounts onOpenIncident={(incidentId) => go('incidents', { incidentId })} />;
  }
}

function Console() {
  const { user } = useAuth();
  const keys = useMemo(() => destinationKeys(consoleOf(user)), [user]);
  const [active, setActive] = useState(() => destinationFromHash(keys));
  // The incident a dashboard card was clicked for, so the Incidents screen
  // opens on it directly (no separate list drill-down step), or the request
  // an incident named; or the list a dashboard queue was clicked for ("Routed
  // to you").
  const [focusId, setFocusId] = useState(null);
  const [focusTab, setFocusTab] = useState(null);
  // The place Edit was pressed for on the live map (v1.12.47).
  const [focusPoint, setFocusPoint] = useState(null);

  const go = useCallback((wanted, opts = {}) => {
    const moved = MOVED[wanted] ?? wanted;
    const key = keys.has(moved) ? moved : 'dashboard';
    setActive(key);
    setFocusId(opts.incidentId ?? opts.requestKey ?? null);
    setFocusTab(opts.tab ?? null);
    setFocusPoint(opts.point ?? null);
    const hash = key === 'dashboard' ? '' : `#/${key}`;
    if (window.location.hash !== hash) {
      window.history.replaceState(null, '', `${window.location.pathname}${window.location.search}${hash}`);
    }
  }, [keys]);

  const openIncident = useCallback((incidentId) => go('incidents', { incidentId }), [go]);
  const openRequest = useCallback((requestKey) => go('requests', { requestKey }), [go]);

  // A desktop alert was clicked: bring its incident up, or its request.
  // Opening an incident there acknowledges the alarm, as any open of one does.
  useEffect(() => {
    const incident = (e) => openIncident(e.detail);
    const request = (e) => openRequest(e.detail);
    window.addEventListener(OPEN_INCIDENT_EVENT, incident);
    window.addEventListener(OPEN_REQUEST_EVENT, request);
    return () => {
      window.removeEventListener(OPEN_INCIDENT_EVENT, incident);
      window.removeEventListener(OPEN_REQUEST_EVENT, request);
    };
  }, [openIncident, openRequest]);

  // An address typed or edited by hand (#/reports) opens that page; a
  // moved one (#/water) the page it moved to.
  useEffect(() => {
    followMove();
    const follow = () => {
      setActive(destinationFromHash(keys));
      followMove();
      setFocusId(null);
      setFocusTab(null);
      setFocusPoint(null);
    };
    window.addEventListener('hashchange', follow);
    return () => window.removeEventListener('hashchange', follow);
  }, [keys]);

  // The other pages, fetched once the browser is idle after the first screen.
  useEffect(() => {
    const prefetch = () => Object.values(PAGES).forEach((load) => load().catch(() => {}));
    if ('requestIdleCallback' in window) {
      const id = window.requestIdleCallback(prefetch, { timeout: 4000 });
      return () => window.cancelIdleCallback(id);
    }
    const t = setTimeout(prefetch, 2000);
    return () => clearTimeout(t);
  }, []);

  const flush = active === 'map' || active === 'mapsettings';
  const banner = <AlarmBanner onOpen={openIncident} onOpenRequest={openRequest} />;

  return (
    <ConsoleShell active={active} onNavigate={go}>
      {/* The ringing Areas sit at the top of the page (A21); over the
          full-bleed map they sit above it instead. */}
      {flush && banner}
      <div className={`db-scroll rpl-scroll${flush ? ' db-scroll-flush' : ''}`}>
        {!flush && banner}
        <Suspense fallback={<StatePanel kind="loading" skeleton="detail" rows={3} title={t('Opening…')} busy />}>
          <Destination active={active} focusId={focusId} focusTab={focusTab} focusPoint={focusPoint} go={go} />
        </Suspense>
      </div>
    </ConsoleShell>
  );
}
