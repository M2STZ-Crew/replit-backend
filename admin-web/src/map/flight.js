import {
  useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState,
} from 'react';

import { still } from '../lib/motion.js';

/* The live map moves (v1.12.63): it glides to the fire an Admin picks and to
 * a new one, into the middle of what the panels leave free, but never by
 * itself away from what they are doing on it. */

const FLIGHT_MS = 1100;
// To a place that is on the screen already, as close.
const HOP_MS = 500;
// So long after they last moved it, the map is theirs.
const THEIRS_MS = 30_000;
// What moves within so long of a press on the map, they moved.
const PRESS_MS = 1000;
// Half a marker, and some air.
const EDGE_PX = 32;

// The layer chips.
const CHIPS_PX = 64;

/// How much of each side of [frame], which holds the map, is under the layer
/// chips, the legend and the open panels, in pixels. Each counts for the side
/// where it leaves the most of the map.
function covered(frame) {
  const { clientWidth: width, clientHeight: height } = frame;
  const under = { top: CHIPS_PX, right: 0, bottom: 0, left: 0 };
  frame.querySelectorAll('.rpl-map-panel, .rpl-map-legend').forEach((panel) => {
    const { offsetLeft: x, offsetTop: y, offsetWidth, offsetHeight } = panel;
    const [[side, px]] = [
      ['right', width - x, width],
      ['left', x + offsetWidth, width],
      ['bottom', height - y, height],
      ['top', y + offsetHeight, height],
    ].sort((a, b) => a[1] / a[2] - b[1] / b[2]);
    under[side] = Math.max(under[side], px);
  });
  // There is always something left to aim at.
  under.left = Math.max(0, Math.min(under.left, width - under.right - 3 * EDGE_PX));
  under.bottom = Math.max(0, Math.min(under.bottom, height - under.top - 3 * EDGE_PX));
  return under;
}

/// { flyTo(at), sees(at), lasts(at), isTheirs() } for [map] in the element
/// [frame] holds, going as close as [zoom] at least. The map is null until
/// it is drawn.
export function useFlight(map, frame, zoom) {
  const target = useRef(null);
  const arrives = useRef(0);
  const taking = useRef(false);
  const theirs = useRef(-Infinity);
  const [bound, setBound] = useState(null);

  useEffect(() => {
    if (!map) return undefined;
    const box = map.getContainer();
    let pressed = -Infinity;
    let byHand = false;
    const press = (e) => {
      if (e.type !== 'pointermove' || e.buttons) pressed = performance.now();
    };
    const start = () => {
      byHand = !taking.current && performance.now() - pressed < PRESS_MS;
      if (!byHand) return;
      theirs.current = performance.now();
      target.current = null;
    };
    const end = () => {
      if (byHand) theirs.current = performance.now();
      byHand = false;
    };
    const presses = ['pointerdown', 'pointermove', 'touchmove', 'wheel', 'keydown'];
    presses.forEach((type) => box.addEventListener(type, press, { capture: true, passive: true }));
    map.on('movestart', start);
    map.on('moveend', end);
    return () => {
      presses.forEach((type) => box.removeEventListener(type, press, { capture: true }));
      map.off('movestart', start);
      map.off('moveend', end);
    };
  }, [map]);

  /// Whether [at] can be seen from close by, or the map is on its way there.
  const sees = useCallback((at) => {
    // The map moves once more as its page goes.
    if (!map || !frame.current) return false;
    const [lat, lng] = target.current ?? [];
    if (lat === at[0] && lng === at[1] && performance.now() < arrives.current) return true;
    if (map.getZoom() < zoom - 0.5) return false;
    const { top, right, bottom, left } = covered(frame.current);
    const size = map.getSize();
    const { x, y } = map.latLngToContainerPoint(at);
    return x > left + EDGE_PX && x < size.x - right - EDGE_PX
      && y > top + EDGE_PX && y < size.y - bottom - EDGE_PX;
  }, [map, frame, zoom]);

  /// How long the map takes to [at], in ms.
  const lasts = useCallback((at) => {
    if (still()) return 0;
    return map && map.getZoom() >= zoom && map.getBounds().contains(at) ? HOP_MS : FLIGHT_MS;
  }, [map, zoom]);

  /// It sets off once the page has drawn the panel it is to keep clear of.
  const flyTo = useCallback((at) => {
    target.current = at;
    arrives.current = Infinity;
    setBound({ at });
  }, []);
  useLayoutEffect(() => {
    if (!map || !bound) return;
    const { at } = bound;
    // An alert above the map that has just gone left it larger.
    map.invalidateSize({ pan: false });
    const { top, right, bottom, left } = covered(frame.current);
    const ms = lasts(at);
    taking.current = true;
    map.flyToBounds([at, at], {
      paddingTopLeft: [left, top],
      paddingBottomRight: [right, bottom],
      maxZoom: Math.max(Math.round(map.getZoom()), zoom),
      duration: ms / 1000,
      animate: ms > 0,
    });
    taking.current = false;
    arrives.current = performance.now() + ms;
  }, [map, frame, zoom, bound, lasts]);

  /// Whether the Admin is moving the map, or did in the last half minute.
  const isTheirs = useCallback(() => performance.now() - theirs.current < THEIRS_MS, []);

  return useMemo(() => ({ flyTo, sees, lasts, isTheirs }), [flyTo, sees, lasts, isTheirs]);
}
