import { useEffect, useRef, useState } from 'react';
import { Marker, Tooltip, useMap, useMapEvents } from 'react-leaflet';

import { unitIcon } from '../components/map/markers.js';
import { t } from '../i18n/i18n.jsx';
import { still } from '../lib/motion.js';
import { fireAt, fireName } from '../lib/place.js';
import { headFor, onTheWay, placeOn } from './glide.js';
import { groupOnScreen } from './unitGroups.js';

// How often units on their way are looked at for having met, or parted.
const REGROUP_MS = 500;

function seen(iso) {
  const s = Math.round((Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return t('just now');
  return t('{mins} min ago', { mins: Math.round(s / 60) });
}

const mean = (places) => [0, 1].map((i) => places.reduce((sum, p) => sum + p[i], 0) / places.length);

/* The units on the live map, merged where they would overlap at this zoom, and
 * gliding from fix to fix (glide.js). `units`: live/useLiveUnits.js. */
export default function UnitsLayer({ units, onSelect }) {
  const map = useMap();
  const [, setView] = useState(0);
  const lookAgain = () => setView((v) => v + 1);
  const zooming = useRef(false);
  useMapEvents({
    // Leaflet moves the markers itself until it ends.
    zoomanim: () => { zooming.current = true; },
    zoomend: () => { zooming.current = false; lookAgain(); },
    moveend: lookAgain,
  });

  const paths = useRef(new Map());
  const heard = useRef(null);
  if (heard.current !== units) {
    heard.current = units;
    paths.current = headFor(paths.current, units, Date.now(), still());
  }

  // Which units share a marker where they are now, by their keys.
  const groupsNow = () => {
    const now = Date.now();
    return groupOnScreen(units.map((u) => map.latLngToLayerPoint(placeOn(paths.current.get(u.key), now))))
      .map((group) => group.map((i) => units[i]));
  };
  const middle = (members) => mean(members.map((u) => placeOn(paths.current.get(u.key), Date.now())));
  const keyOf = (members) => members.map((u) => u.key).join('|');
  const groups = groupsNow();
  const drawn = groups.map(keyOf).join(' ');
  const markers = useRef(new Map());

  useEffect(() => {
    let frame = null;
    let looked = performance.now();
    const step = (time) => {
      if (!zooming.current) {
        groups.forEach((members) => markers.current.get(keyOf(members))?.setLatLng(middle(members)));
        if (time - looked > REGROUP_MS) {
          looked = time;
          if (groupsNow().map(keyOf).join(' ') !== drawn) lookAgain();
        }
      }
      if (onTheWay(paths.current, Date.now()) || zooming.current) frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
    // `groups` and what reads them follow these two.
  }, [units, drawn]);

  return groups.map((members) => {
    const key = keyOf(members);
    const names = members.map((u) => u.label);
    const title = members.length === 1
      ? t('{name}, to {fire}', { name: names[0], fire: fireAt(members[0].designation) })
      : t('{count} units: {names}', { count: members.length, names: names.join(', ') });
    return (
      <Marker
        key={key}
        ref={(marker) => { if (marker) markers.current.set(key, marker); else markers.current.delete(key); }}
        position={middle(members)}
        icon={unitIcon(members.length, members.every((u) => u.stale))}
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
