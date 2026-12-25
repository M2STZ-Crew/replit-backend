import L from 'leaflet';
import { useMemo, useState } from 'react';
import { GeoJSON, useMap, useMapEvents } from 'react-leaflet';

import { FIRE_RISK } from '../components/map/markers.js';
import { t } from '../i18n/i18n.jsx';

/* The barangay layer (v1.12.45; 19 Nov 2026: "barangay map outline refers to
 * the exact geographic boundary lines (polygons) of each barangay, displayed
 * as a clean layer so you can color-code and highlight fire risk zones").
 *
 * `rows` are GET /map/barangays: Metro Manila's 1,712 PSA/NAMRIA outlines,
 * each with its `fire_level`. Two switches: `outlines` draws every barangay's
 * border; `risk` paints each by its level (v1.12.63, 25 Dec 2026: "high =
 * red, medium = orange, low = yellow"). The levels are RepLiT's own estimate,
 * and Pasay's high ones come from research: none is a BFP designation, and
 * the legend's sources say so. Drawn on a canvas: 50,000 points as SVG would
 * slow the map. */

// A dashed slate line reads as a boundary on light and dark tiles alike.
const OUTLINE = { color: '#5f6f8f', weight: 1.5, opacity: 0.95, dashArray: '5 4', fill: true, fillOpacity: 0 };
// Further out, every barangay's edge at once would be a tangle.
const EDGE_MIN_ZOOM = 13;

export const BARANGAY_ATTRIBUTION = 'Barangay boundaries: PSA/NAMRIA via UN OCHA (CC BY-IGO)';

/* "Barangay 76 Zone 10, Pasay", "Barangay 70 Zone 6, Tondo, Manila",
 * "Bel-Air, Makati": the full form a fire's place uses. */
export function barangayPlace(b) {
  const name = b.kind === 'numbered' && b.zone != null ? `${b.name} Zone ${b.zone}` : b.name;
  return [name, b.district, b.city].filter(Boolean).join(', ');
}

function feature(row) {
  try {
    return { type: 'Feature', geometry: JSON.parse(row.area_geojson), properties: row };
  } catch {
    return null;
  }
}

export default function BarangayLayer({ rows, outlines, risk }) {
  const renderer = useMemo(() => L.canvas({ padding: 0.3 }), []);
  const data = useMemo(() => ({
    type: 'FeatureCollection',
    features: (rows ?? [])
      .filter((r) => r.area_geojson && (outlines || (risk && r.fire_level)))
      .map(feature)
      .filter(Boolean),
  }), [rows, outlines, risk]);
  const map = useMap();
  const [close, setClose] = useState(() => map.getZoom() >= EDGE_MIN_ZOOM);
  useMapEvents({ zoomend: () => setClose(map.getZoom() >= EDGE_MIN_ZOOM) });
  // One function until what it draws changes: GeoJSON styles every barangay
  // again for a new one.
  const style = useMemo(() => (f) => {
    const { tone, wash } = (risk && FIRE_RISK[f.properties.fire_level]) || {};
    if (!tone) return OUTLINE;
    const filled = { fill: true, fillColor: tone, fillOpacity: wash };
    if (outlines) return { ...OUTLINE, ...filled };
    return { color: tone, weight: 1, opacity: close ? 0.6 : 0, ...filled };
  }, [outlines, risk, close]);

  if (data.features.length === 0) return null;
  return (
    <GeoJSON
      // A new layer when what is drawn changes: GeoJSON keeps its first data.
      key={`${outlines ? 'o' : ''}${risk ? 'r' : ''}${data.features.length}`}
      data={data}
      renderer={renderer}
      style={style}
      onEachFeature={(f, layer) => {
        const b = f.properties;
        const tip = [barangayPlace(b), risk && FIRE_RISK[b.fire_level]?.label].filter(Boolean).join(' · ');
        layer.bindTooltip(tip, { sticky: true, direction: 'top' });
      }}
    />
  );
}
