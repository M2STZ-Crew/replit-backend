import { useEffect, useRef } from 'react';
import { useMap, useMapEvents } from 'react-leaflet';

/* Inside a MapContainer: the map opens on the live fires, every one of them in
 * view and no closer than the street. Metro Manila is 40 km from end to end, so
 * a map that opened on one city hid a fire in the next. Once only: a fire
 * reported later, or one that arrives after the Admin has moved the map, never
 * moves it under their hands. Not at all when the map is `taken`: it opens on a
 * new fire (map/useNewFires.js). */
export default function OpenOnFires({ incidents, zoom, taken }) {
  const map = useMap();
  const placed = useRef(false);
  useMapEvents({ movestart: () => { placed.current = true; } });
  useEffect(() => {
    if (taken) placed.current = true;
    if (placed.current) return;
    const fires = incidents
      .filter((i) => i.centroid_lat != null && i.centroid_lng != null)
      .map((i) => [i.centroid_lat, i.centroid_lng]);
    if (!fires.length) return;
    placed.current = true;
    map.fitBounds(fires, { padding: [96, 96], maxZoom: zoom, animate: false });
  }, [map, incidents, zoom, taken]);
  return null;
}
