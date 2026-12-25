import 'leaflet/dist/leaflet.css';

import { useEffect, useMemo, useState } from 'react';
import {
  Circle, CircleMarker, MapContainer, Marker, Tooltip, ZoomControl, useMap, useMapEvents,
} from 'react-leaflet';

import { api } from '../api/client.js';
import { agenciesOf, confidenceOf } from '../components/incidents/IncidentTable.jsx';
import LifecycleChip from '../components/incidents/LifecycleChip.jsx';
import PlaceMarker from '../components/map/PlaceMarker.jsx';
import PointDetail, { EDITOR_LAYER } from '../components/map/PointDetail.jsx';
import {
  MARKER_KINDS, RISK_CIRCLE_STYLE, markerIcon, markerKind, markerLook, riskRadius, unitIcon,
} from '../components/map/markers.js';
import Place from '../components/Place.jsx';
import Icon from '../components/ui/Icon.jsx';
import { useConsole } from '../components/ConsoleShell.jsx';
import { useLiveFeed } from '../live/LiveFeed.jsx';
import { useLiveUnits } from '../live/useLiveUnits.js';
import { PERM, can, governsAll } from '../lib/access.js';
import { AGENCY_LABEL, statusOf } from '../lib/status.js';
import { foundOf, waterStatusOf } from '../lib/water.js';
import { AREA_RING, AREA_RING_RADIUS_PX } from '../map/areaRing.js';
import BarangayLayer, { BARANGAY_ATTRIBUTION } from '../map/BarangayLayer.jsx';
import BaseTiles, { useConsoleTheme } from '../map/BaseTiles.jsx';
import { METRO_MANILA } from '../map/home.js';
import OpenOnFires from '../map/OpenOnFires.jsx';
import { TILE_ATTRIBUTION } from '../map/tiles.js';
import ZoomGate, { ICON_MIN_ZOOM } from '../map/ZoomGate.jsx';
import { groupOnScreen } from '../map/unitGroups.js';
import { t } from '../i18n/i18n.jsx';
import { fireAt, fireName } from '../lib/place.js';
import FirePulse from '../map/FirePulse.jsx';
import { AlarmBadge } from '../components/incidents/AlarmStatus.jsx';
import Mark from '../components/ui/Mark.jsx';

/* Live map (REPLIT (MAIN) 10 · A30 869:3563, A31 869:3858; PRD v13 §4.4):
 * every active Area on the shared map with the water sources, shelters,
 * stations, hospitals and risk zones; select an Area to see it beside the map
 * and open it.
 *
 * The units on their way to a fire, or at it: an organisation's Admin sees
 * its own (the server sends nothing else — "Other organisations' vehicles are
 * never shown"), the system Admin everyone's. Trucks that would overlap on
 * screen share one marker with their count, and split as the map zooms in,
 * as on the mobile app (src/live/useLiveUnits.js, src/map/unitGroups.js).
 *
 * The gear opens Map settings, the editor for every map element, for the Admin
 * the server lets change map layers (`map.manage`: Fire Volunteer, BFP and
 * central hub Admins, and the system Admin where one exists).
 *
 * v1.12.47 (20 Nov 2026: "make evacuation, hydrants, and things are
 * interactable"): a click on a place opens its details beside the map
 * (components/map/PointDetail.jsx) — its state and last check, capacity and
 * contact, the nearest live fire, Google Maps, and Edit for that Admin, which
 * opens it in the editor.
 *
 * v1.12.60 (25 Dec 2026, "in the whole metro manila"): stations, hospitals and
 * open courts in every city, and Risk zones fills the barangays at high fire
 * risk along with the zones an Admin drew. */

// How close the map opens on a fire, the places around it as icons, and how
// far out with none to show: the whole of Metro Manila on a desktop.
const STREET_ZOOM = ICON_MIN_ZOOM;
const REGION_ZOOM = 12;
const CLOCK = new Intl.DateTimeFormat('en-PH', { timeZone: 'Asia/Manila', hour: 'numeric', minute: '2-digit' });

const LAYERS = [
  { key: 'incidents', get label() { return t('Incidents'); }, tone: 'accent' },
  { key: 'water', get label() { return t('Water'); }, tone: 'info' },
  { key: 'shelters', get label() { return t('Shelters'); }, tone: 'ok' },
  { key: 'facilities', get label() { return t('Stations and hospitals'); }, tone: 'facility' },
  // The zones an Admin drew, and the barangays at high fire risk
  // (map/BarangayLayer.jsx).
  { key: 'risk', get label() { return t('Risk zones'); }, tone: 'danger' },
  // v1.12.45: PSA/NAMRIA's barangay outlines.
  { key: 'barangays', get label() { return t('Barangays'); }, tone: 'info' },
];

// Off until switched on: 1,712 outlines are a lot of lines over a busy map.
const OFF_AT_FIRST = ['barangays'];

const SOURCES = [
  { key: 'hydrant', path: 'hydrants', layer: 'water', lat: 'latitude', lng: 'longitude' },
  { key: 'water', path: 'bodies-of-water', layer: 'water', lat: 'latitude', lng: 'longitude' },
  { key: 'cistern', path: 'underground-cisterns', layer: 'water', lat: 'latitude', lng: 'longitude' },
  { key: 'shelter', path: 'evacuation-sites', layer: 'shelters', lat: 'latitude', lng: 'longitude' },
  { key: 'facility', path: 'facilities', layer: 'facilities', lat: 'latitude', lng: 'longitude' },
  { key: 'risk', path: 'risk-zones', layer: 'risk', lat: 'centroid_lat', lng: 'centroid_lng' },
];

const LEGEND = [
  { kind: 'incident' },
  { kind: 'unit' },
  { kind: 'hydrant', get label() { return t('Hydrant, unverified'); } },
  { kind: 'hydrant', found: 'operational', get label() { return t('Hydrant, functional'); } },
  { kind: 'hydrant', found: 'non_operational', get label() { return t('Hydrant, non-functional'); } },
  { kind: 'cistern', get label() { return t('Cistern, same colours'); } },
  { kind: 'water' },
  { kind: 'shelter' },
  { kind: 'openCourt' },
  { kind: 'fire_station' },
  { kind: 'police_station' },
  { kind: 'hospital' },
  { kind: 'risk' },
];

function LegendMark({ kind, found }) {
  const { icon, tone, sign } = markerLook(kind, found);
  return (
    <span className={`rpl-legend-mark rpl-tone--${tone}`} aria-hidden="true">
      <img src={`/icons/map/${icon}.svg`} alt="" width="12" height="12" />
      {sign && <span className={`rpl-marker-sign rpl-marker-sign--${sign}`} />}
    </span>
  );
}

const isChecked = (key) => key === 'hydrant' || key === 'cistern';

/* "Hydrant · H-074 · Functional", "Evacuation site · Basketball court · No
 * roof". */
function tipOf(key, r) {
  return [
    MARKER_KINDS[key === 'facility' ? r.kind : key].label,
    r.name || r.code || r.barangay,
    isChecked(key) && waterStatusOf({ ...r, kind: key }).label,
    r.has_roof === false && t('No roof'),
    key === 'risk' && `${Math.round(riskRadius(r))} m`,
  ].filter(Boolean).join(' · ');
}

function seen(iso) {
  const s = Math.round((Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return t('just now');
  return t('{mins} min ago', { mins: Math.round(s / 60) });
}

/* The units on the map, merged where they would overlap at this zoom. */
function UnitsLayer({ units, onSelect }) {
  const map = useMap();
  const [, setView] = useState(0);
  useMapEvents({ zoomend: () => setView((v) => v + 1), moveend: () => setView((v) => v + 1) });
  const groups = groupOnScreen(units.map((u) => map.latLngToLayerPoint([u.lat, u.lng])));
  return groups.map((g) => {
    const members = g.map((i) => units[i]);
    const lat = members.reduce((s, u) => s + u.lat, 0) / members.length;
    const lng = members.reduce((s, u) => s + u.lng, 0) / members.length;
    const stale = members.every((u) => u.stale);
    const names = members.map((u) => u.label);
    const title = members.length === 1
      ? t('{name}, to {fire}', { name: names[0], fire: fireAt(members[0].designation) })
      : t('{count} units: {names}', { count: members.length, names: names.join(', ') });
    return (
      <Marker
        key={members.map((u) => u.key).join('|')}
        position={[lat, lng]}
        icon={unitIcon(members.length, stale)}
        title={title}
        zIndexOffset={500}
        eventHandlers={{ click: () => onSelect(members[0].incidentId) }}
      >
        <Tooltip direction="top" offset={[0, -18]}>
          {members.map((u) => (
            <span className="rpl-unit-tip" key={u.key}>
              <strong>{u.label}</strong>
              {` · ${fireName(u.designation)} · ${u.stale ? t('last seen {seen}', { seen: seen(u.at) }) : t('live')}`}
            </span>
          ))}
        </Tooltip>
      </Marker>
    );
  });
}

function Selected({ inc, onClose, onOpen }) {
  const first = (inc.accepted_agencies ?? []).map((a) => AGENCY_LABEL[a] ?? a);
  const facts = [
    [t('Location'), <Place lat={inc.centroid_lat} lng={inc.centroid_lng} stacked />],
    [t('Acknowledged'), inc.verified_at ? `${first.join(' · ') || t('Yes')} · ${CLOCK.format(new Date(inc.verified_at))}` : t('Not yet')],
    [t('Requested'), agenciesOf(inc)],
    [t('Reports'), `${inc.report_count} · ${confidenceOf(inc)}`],
  ];
  return (
    <aside className="rpl-map-panel" aria-labelledby="rpl-map-panel-title">
      <div className="rpl-detail-head">
        <div>
          <p className="rpl-eyebrow">{fireName(inc.designation)} · {statusOf(inc.status).label}</p>
          <h2 className="rpl-detail-title" id="rpl-map-panel-title">{fireName(inc.place_line || inc.designation)}</h2>
        </div>
        <button type="button" className="rpl-icon-button" onClick={onClose} aria-label={t('Close')}>
          <Mark name="close" />
        </button>
      </div>
      <span className="rpl-cell-chips is-row">
        <LifecycleChip status={inc.status} />
        <AlarmBadge incident={inc} />
      </span>
      <dl className="rpl-facts">
        {facts.map(([t, v]) => (
          <div className="rpl-fact" key={t}><dt>{t}</dt><dd>{v}</dd></div>
        ))}
      </dl>
      <button type="button" className="rpl-button rpl-button--primary" onClick={onOpen}>{t('Open incident')}</button>
    </aside>
  );
}

export default function LiveMapPage({ onOpenIncident, onManage, onEditPoint }) {
  const { incidents } = useLiveFeed();
  const { console: access } = useConsole();
  const managesMap = can(access, PERM.MANAGE_MAP);
  const [on, setOn] = useState(() => new Set(LAYERS.map((l) => l.key).filter((k) => !OFF_AT_FIRST.includes(k))));
  const [barangays, setBarangays] = useState(null);
  const [legend, setLegend] = useState(true);
  const [points, setPoints] = useState({});
  // While the places load, and when some couldn't: an empty layer read as
  // a map with no hydrants.
  const [places, setPlaces] = useState('loading');
  const [attempt, setAttempt] = useState(0);
  const [selectedId, setSelectedId] = useState(null);
  // A place clicked on the map (v1.12.47): { kind, id }.
  const [point, setPoint] = useState(null);

  useEffect(() => {
    let alive = true;
    setPlaces('loading');
    Promise.all(SOURCES.map((s) => api.mapLayer(s.path).catch(() => null)))
      .then((results) => {
        if (!alive) return;
        const next = {};
        SOURCES.forEach((s, i) => { next[s.key] = Array.isArray(results[i]) ? results[i] : []; });
        setPoints(next);
        setPlaces(results.every(Array.isArray) ? 'ready' : 'failed');
      });
    return () => { alive = false; };
  }, [attempt]);

  // The barangay layer, read once either of its switches is on.
  const wantsBarangays = on.has('barangays') || on.has('risk');
  useEffect(() => {
    if (!wantsBarangays || barangays) return undefined;
    let alive = true;
    api.mapLayer('barangays')
      .then((rows) => { if (alive) setBarangays(Array.isArray(rows) ? rows : []); })
      .catch(() => { if (alive) setBarangays([]); });
    return () => { alive = false; };
  }, [wantsBarangays, barangays]);

  const selected = useMemo(() => incidents.find((i) => i.id === selectedId) ?? null, [incidents, selectedId]);
  const pointRow = useMemo(
    () => (point ? (points[point.kind] ?? []).find((r) => r.id === point.id) ?? null : null),
    [points, point],
  );
  // One panel at a time: a fire's, or a place's.
  const selectIncident = (id) => { setSelectedId(id); setPoint(null); };
  const selectPoint = (kind, id) => { setPoint({ kind, id }); setSelectedId(null); };

  // Escape closes the panel.
  useEffect(() => {
    if (!point && !selectedId) return undefined;
    const close = (e) => {
      if (e.key !== 'Escape') return;
      setPoint(null);
      setSelectedId(null);
    };
    window.addEventListener('keydown', close);
    return () => window.removeEventListener('keydown', close);
  }, [point, selectedId]);
  const units = useLiveUnits(incidents);
  const theme = useConsoleTheme();

  const toggle = (key) => setOn((prev) => {
    const next = new Set(prev);
    if (!next.delete(key)) next.add(key);
    return next;
  });

  return (
    <div className="rpl-map">
      <MapContainer
        center={METRO_MANILA}
        zoom={REGION_ZOOM}
        zoomControl={false}
        attributionControl={false}
        style={{ height: '100%', width: '100%' }}
      >
        <BaseTiles />
        <ZoomControl position="bottomright" />
        {wantsBarangays && (
          <BarangayLayer rows={barangays} outlines={on.has('barangays')} risk={on.has('risk')} />
        )}
        {/* A risk zone is its icon inside the circle the Admin set. The circle
            is the zone, so it shows at every zoom, as on the app; a click on
            it opens the zone (v1.12.47). */}
        {on.has('risk') && (points.risk ?? [])
          .filter((r) => r.centroid_lat != null && r.centroid_lng != null)
          .map((r) => (
            <Circle
              key={`zone-${r.id}`}
              center={[r.centroid_lat, r.centroid_lng]}
              radius={riskRadius(r)}
              pathOptions={RISK_CIRCLE_STYLE}
              eventHandlers={{ click: () => selectPoint('risk', r.id) }}
            />
          ))}
        {/* The layers' points nearby, from street level in (v1.12.39). */}
        <ZoomGate active={SOURCES.some((s) => on.has(s.layer) && (points[s.key] ?? []).length > 0)}>
        {(near, zoom) => SOURCES.filter((s) => on.has(s.layer)).flatMap((s) => (points[s.key] ?? [])
          .filter((r) => r[s.lat] != null && r[s.lng] != null && near(r[s.lat], r[s.lng]))
          .map((r) => (
            <PlaceMarker
              key={`${s.key}-${r.id}`}
              zoom={zoom}
              lat={r[s.lat]}
              lng={r[s.lng]}
              kind={markerKind(s.key, r)}
              found={isChecked(s.key) ? foundOf(r) : null}
              selected={point?.kind === s.key && point.id === r.id}
              tip={tipOf(s.key, r)}
              onClick={() => selectPoint(s.key, r.id)}
            />
          )))}
        </ZoomGate>
        {on.has('incidents') && incidents
          .filter((i) => i.centroid_lat != null && i.centroid_lng != null)
          .flatMap((i) => [
            // Web / Map area radius: 120 px across at every zoom, under the
            // marker, so a fire stands out from the places around it (A30).
            <CircleMarker
              key={`r-${i.id}`}
              center={[i.centroid_lat, i.centroid_lng]}
              radius={AREA_RING_RADIUS_PX}
              pathOptions={AREA_RING[theme]}
              interactive={false}
            />,
            <FirePulse key={`p-${i.id}`} lat={i.centroid_lat} lng={i.centroid_lng} />,
            <Marker
              key={`i-${i.id}`}
              position={[i.centroid_lat, i.centroid_lng]}
              icon={markerIcon('incident', i.id === selectedId)}
              eventHandlers={{ click: () => selectIncident(i.id) }}
              title={`${fireName(i.designation)}, ${statusOf(i.status).label}`}
            />,
          ])}
        <UnitsLayer units={units} onSelect={selectIncident} />
        {/* Last, so every layer above already listens when it moves the map. */}
        <OpenOnFires incidents={incidents} zoom={STREET_ZOOM} />
      </MapContainer>
      {/* The tiles' licence asks for this credit (Leaflet's own box is off). */}
      <span className="rpl-map-credit">{TILE_ATTRIBUTION}</span>

      <div className="rpl-map-chips" role="group" aria-label={t('Map layers')}>
        {LAYERS.map((l) => {
          const active = on.has(l.key);
          return (
            <button
              key={l.key}
              type="button"
              className={`rpl-map-chip rpl-map-chip--${l.tone}${active ? ' is-on' : ''}`}
              onClick={() => toggle(l.key)}
              aria-pressed={active}
            >
              {active ? <Mark name="check" /> : <span className="rpl-map-chip-dot" aria-hidden="true" />}
              {l.label}
            </button>
          );
        })}
      </div>

      {places === 'loading' && (
        <p className="lm-zoom-hint lm-places" role="status">
          <span className="lm-places-dot" aria-hidden="true" />
          {t('Loading places…')}
        </p>
      )}
      {places === 'failed' && (
        <p className="lm-zoom-hint lm-places is-failed" role="alert">
          {t('Some places could not be loaded.')}
          <button type="button" className="rpl-text-button" onClick={() => setAttempt((n) => n + 1)}>{t('Try again')}</button>
        </p>
      )}

      <div className="rpl-map-tools">
        <button
          type="button"
          className="rpl-map-tool"
          onClick={() => setLegend((v) => !v)}
          aria-pressed={legend}
          aria-label={legend ? t('Hide the legend') : t('Show the legend')}
          title={t('Legend')}
        >
          <Icon name="map" />
        </button>
        <button
          type="button"
          className="rpl-map-tool"
          onClick={onManage}
          aria-label={t('Map settings')}
          title={t('Map settings')}
        >
          <Icon name="layers" />
        </button>
      </div>

      {legend && (
        <section className="rpl-map-legend" aria-label={t('Legend')}>
          <p className="rpl-eyebrow rpl-eyebrow--quiet">{t('Legend')}</p>
          <ul>
            {LEGEND.map(({ kind, found, label }) => (
              <li key={label ?? kind}>
                <LegendMark kind={kind} found={found} />
                {kind === 'unit' && governsAll(access) ? t('Responding unit') : label ?? MARKER_KINDS[kind].label}
              </li>
            ))}
          </ul>
          {on.has('risk') && (
            <>
              <p className="rpl-map-legend-note">
                <span className="rpl-legend-swatch rpl-legend-swatch--risk" aria-hidden="true" />
                {t('High fire-risk zone (research-based)')}
              </p>
              <p className="rpl-map-legend-note">
                <span className="rpl-legend-swatch rpl-legend-swatch--estimate" aria-hidden="true" />
                {t('High fire risk (estimate, not from BFP)')}
              </p>
            </>
          )}
          {!governsAll(access) && (
            <p className="rpl-map-legend-note">{t('Other organizations’ vehicles are never shown.')}</p>
          )}
          {wantsBarangays && <p className="rpl-map-legend-note rpl-map-legend-note--source">{BARANGAY_ATTRIBUTION}</p>}
        </section>
      )}

      {selected && (
        <Selected
          inc={selected}
          onClose={() => setSelectedId(null)}
          onOpen={() => onOpenIncident(selected.id)}
        />
      )}

      {point && pointRow && (
        <PointDetail
          kind={point.kind}
          row={pointRow}
          incidents={incidents}
          onClose={() => setPoint(null)}
          onOpenIncident={onOpenIncident}
          onEdit={managesMap && onEditPoint ? () => onEditPoint(EDITOR_LAYER[point.kind], point.id) : null}
        />
      )}
    </div>
  );
}
