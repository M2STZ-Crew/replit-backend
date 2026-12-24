import 'leaflet/dist/leaflet.css';
import { CircleMarker, MapContainer, Tooltip } from 'react-leaflet';

import { statusOf } from '../lib/status.js';
import { TILE_ATTRIBUTION } from '../map/tiles.js';
import BaseTiles from '../map/BaseTiles.jsx';
import { METRO_MANILA } from '../map/home.js';
import ZoomGate from '../map/ZoomGate.jsx';
import { t } from '../i18n/i18n.jsx';
import { fireName } from '../lib/place.js';

// Colour for GIS layer points (only the layers we have backend data for).
export const LAYER_COLORS = {
  evac: '#22C55E',
  risk: '#FF9066',
  hydrants: '#767575',
  water: '#767575',
};

function dot(color, weight = 1.5) {
  return { color: '#ffffff', weight, fillColor: color, fillOpacity: 0.95 };
}

/// The basemap (dark or light, with the console) with incident markers and toggleable GIS layer points.
/// `enabled` is a Set of layer keys; `layerPoints[key]` is an array of
/// { lat, lng, label? }. `onSelectIncident`, when given, makes the
/// incident markers open the incident. The tile source lives in map/tiles.js.
export default function LiveMap({ incidents = [], layerPoints = {}, enabled, onSelectIncident }) {
  return (
    <MapContainer
      center={METRO_MANILA}
      zoom={13}
      style={{ height: '100%', width: '100%', background: 'var(--map-ground)' }}
      zoomControl={false}
      attributionControl={false}
    >
      <BaseTiles />

      {/* The layers' points nearby, from street level in (v1.12.39). */}
      <ZoomGate active={Object.keys(LAYER_COLORS).some((key) => enabled.has(key) && (layerPoints[key] || []).length > 0)}>
        {(near) => Object.entries(LAYER_COLORS).flatMap(([key, color]) =>
          enabled.has(key)
            ? (layerPoints[key] || []).filter((p) => near(p.lat, p.lng)).map((p, i) => (
                <CircleMarker
                  key={`${key}-${i}`}
                  center={[p.lat, p.lng]}
                  radius={6}
                  pathOptions={dot(color, 1)}
                >
                  {p.label && <Tooltip>{p.label}</Tooltip>}
                </CircleMarker>
              ))
            : [],
        )}
      </ZoomGate>

      {enabled.has('incidents') &&
        incidents.map((inc) => {
          const lat = inc.centroid_lat;
          const lng = inc.centroid_lng;
          if (lat == null || lng == null) return null;
          const st = statusOf(inc.status);
          return (
            <CircleMarker
              key={inc.id}
              center={[lat, lng]}
              radius={9}
              pathOptions={dot(st.color)}
              eventHandlers={onSelectIncident ? { click: () => onSelectIncident(inc) } : undefined}
            >
              <Tooltip>
                {(fireName(inc.designation) || t('Incident'))} · {st.label}
              </Tooltip>
            </CircleMarker>
          );
        })}

      {/* Attribution is a licence condition for both tile providers.
          Leaflet's own control is off so it can be styled to the design. */}
      <div className="lm-attribution">{TILE_ATTRIBUTION}</div>
    </MapContainer>
  );
}
