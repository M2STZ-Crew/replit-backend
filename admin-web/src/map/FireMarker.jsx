import { useEffect, useState } from 'react';
import { CircleMarker, Marker } from 'react-leaflet';

import { markerIcon } from '../components/map/markers.js';
import { still } from '../lib/motion.js';
import { fireName } from '../lib/place.js';
import { t } from '../i18n/i18n.jsx';
import { statusOf } from '../lib/status.js';
import { AREA_RING, AREA_RING_RADIUS_PX } from './areaRing.js';
import FirePulse from './FirePulse.jsx';

const FALL_MS = 520; // styles/pass10-motion.css

/* A live fire on the live map: Web / Map area radius, 120 px across at every
 * zoom, under its marker, so it stands out from the places around it (A30),
 * and its pulse.
 *
 * One that has only just come in drops onto the map after `fallsIn` ms
 * (v1.12.63), when a map on its way there arrives; its ring and pulse start as
 * it lands. Null: it was here already. Only the first word on it counts. */
export default function FireMarker({ fire, theme, selected, fallsIn, onSelect }) {
  const at = [fire.centroid_lat, fire.centroid_lng];
  const [wait, setWait] = useState(() => (still() ? null : fallsIn));
  useEffect(() => {
    if (wait == null) return undefined;
    const timer = setTimeout(() => setWait(null), wait + FALL_MS);
    return () => clearTimeout(timer);
  }, [wait]);
  const landed = wait == null;

  return (
    <>
      {landed && (
        <CircleMarker center={at} radius={AREA_RING_RADIUS_PX} pathOptions={AREA_RING[theme]} interactive={false} />
      )}
      {landed && <FirePulse lat={fire.centroid_lat} lng={fire.centroid_lng} />}
      <Marker
        position={at}
        icon={markerIcon('incident', selected, null, wait)}
        eventHandlers={{ click: onSelect }}
        title={[
          fireName(fire.designation),
          statusOf(fire.status).label,
          // Another city's, which hasn't alerted this station (v1.12.69).
          fire.alerted === false && fire.city ? t('In {city}', { city: fire.city }) : null,
        ].filter(Boolean).join(', ')}
      />
    </>
  );
}
