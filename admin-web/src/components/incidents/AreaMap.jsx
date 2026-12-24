import 'leaflet/dist/leaflet.css';

import L from 'leaflet';
import { Circle, MapContainer, Marker } from 'react-leaflet';

import BaseTiles, { useConsoleTheme } from '../../map/BaseTiles.jsx';
import { t } from '../../i18n/i18n.jsx';
import { AREA_RING } from '../../map/areaRing.js';
import FirePulse from '../../map/FirePulse.jsx';
import { TILE_ATTRIBUTION } from '../../map/tiles.js';

/* One or more Areas on the map (REPLIT (MAIN) 10 · A23, A27; 04 · Map
 * marker, Area radius): the incident marker — the brand's solid step with a
 * white flame, white edge — inside its radius. The radius is the server's
 * clustering radius (app/services/clustering.py): 50 m since 12 November
 * 2026 ("50m actual incident, 100m corroboration"), so the circle shows what
 * actually joins reports. A second Area is drawn smaller, as the one that
 * would be merged away. */

export const CLUSTER_RADIUS_M = 50;

/* Figma draws the ring (Web / Map area radius) 120 px across. At zoom 17.5
 * in Metro Manila the true 50 m radius comes to about 61 px, so the ring
 * stays the real radius and still looks as drawn. */
const ONE_AREA_ZOOM = 17.5;
function markerIcon(small) {
  const size = small ? 36 : 44;
  return L.divIcon({
    className: 'rpl-area-marker',
    html: `<span class="rpl-area-marker-plate${small ? ' is-small' : ''}"><img src="/icons/flame.svg" alt="" width="${small ? 16 : 20}" height="${small ? 16 : 20}"></span>`,
    iconSize: [size, size],
    iconAnchor: [size / 2, size / 2],
  });
}

/* `pulse`: a live fire pulses; one that is over stands still (v1.12.48). */
export default function AreaMap({ lat, lng, label, areas, height, pulse = true }) {
  const theme = useConsoleTheme();
  const list = (areas ?? [{ lat, lng, label }]).filter((a) => a.lat != null && a.lng != null);
  if (list.length === 0) {
    return <div className="rpl-area-map is-empty">{t('No location recorded for this incident.')}</div>;
  }
  const centre = [
    list.reduce((s, a) => s + a.lat, 0) / list.length,
    list.reduce((s, a) => s + a.lng, 0) / list.length,
  ];
  // Two Areas (A27): both in view with their rings, no closer than one Area.
  const view = list.length > 1
    ? {
      bounds: L.latLngBounds(list.map((a) => [a.lat, a.lng])),
      boundsOptions: { padding: [64, 64], maxZoom: ONE_AREA_ZOOM },
    }
    : { center: centre, zoom: ONE_AREA_ZOOM };
  return (
    <div
      className="rpl-area-map"
      style={height ? { height } : undefined}
      role="img"
      aria-label={t('Map of {join}', { join: list.map((a) => a.label).join(' and ') })}
    >
      <MapContainer
        {...view}
        zoomSnap={0.5}
        zoomControl={false}
        attributionControl={false}
        scrollWheelZoom={false}
        style={{ height: '100%', width: '100%' }}
      >
        <BaseTiles />
        {list.map((a, i) => (
          <Circle
            key={`r-${i}`}
            center={[a.lat, a.lng]}
            radius={CLUSTER_RADIUS_M}
            pathOptions={AREA_RING[theme]}
          />
        ))}
        {/* The fire's pulse, as on the live map. */}
        {pulse && list.map((a, i) => <FirePulse key={`p-${i}`} lat={a.lat} lng={a.lng} />)}
        {list.map((a, i) => (
          <Marker key={`m-${i}`} position={[a.lat, a.lng]} icon={markerIcon(i > 0)} interactive={false} keyboard={false} />
        ))}
      </MapContainer>
      {/* The tiles' licence asks for this credit (Leaflet's own box is off). */}
      <span className="rpl-map-credit">{TILE_ATTRIBUTION}</span>
    </div>
  );
}
