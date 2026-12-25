import { CircleMarker, Marker, Tooltip } from 'react-leaflet';

import { ICON_MIN_ZOOM } from '../../map/ZoomGate.jsx';
import { markerIcon, markerLook } from './markers.js';

/* A place on a map (v1.12.60): a dot in its marker's colour, and its icon from
 * ICON_MIN_ZOOM in. With every city's layers on, one screen held 1,500 icons,
 * and a live fire was lost among them. The open place is always its icon.
 * `found`: what a check says of a hydrant or cistern. */
export default function PlaceMarker({ zoom, lat, lng, kind, found = null, selected = false, tip, onClick, dimmed = false }) {
  const handlers = onClick && { click: onClick };
  if (zoom < ICON_MIN_ZOOM && !selected) {
    return (
      <CircleMarker
        center={[lat, lng]}
        radius={5}
        opacity={dimmed ? 0.35 : 1}
        fillOpacity={dimmed ? 0.35 : 1}
        className={`rpl-dot rpl-tone--${markerLook(kind, found).tone}`}
        eventHandlers={handlers}
      >
        <Tooltip direction="top" offset={[0, -4]}>{tip}</Tooltip>
      </CircleMarker>
    );
  }
  return (
    <Marker
      position={[lat, lng]}
      icon={markerIcon(kind, selected, found)}
      opacity={dimmed ? 0.45 : 1}
      eventHandlers={handlers}
    >
      <Tooltip direction="top" offset={[0, -18]}>{tip}</Tooltip>
    </Marker>
  );
}
