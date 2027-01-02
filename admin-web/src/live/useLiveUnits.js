import { useEffect, useMemo, useState } from 'react';

import { api } from '../api/client.js';
import { newestFix, unitsAt } from '../lib/units.js';

/* The units on the way to, or at, the fires on the live map (REPLIT (MAIN)
 * 10 · A30: "Your organisation's unit").
 *
 * For every Area with someone going (on route or on scene), its dispatches and
 * the latest fix of each responder on it, every few seconds. The server sends
 * an organisation's Admin only its own people's fixes — "Other organisations'
 * vehicles are never shown" — and the system Admin everyone's; a dispatch
 * with no fix is simply not drawn. As for a resident following the trucks
 * (app/services/tracking.py), the crew of one truck each stream from their
 * own phone and are one unit, at the freshest of their fixes. */

export const TRACKED = ['en_route', 'arrived'];
const EVERY_MS = 6000;
// A fix older than this is drawn dimmed: the server's own tracking_stale_after_seconds.
export const STALE_AFTER_MS = 60_000;

async function unitsOf(incident) {
  const [dispatches, fixes] = await Promise.all([
    api.incidentDispatches(incident.id),
    api.responderLocations(incident.id),
  ]);
  return unitsAt(dispatches).flatMap((unit) => {
    const fix = newestFix(unit, fixes);
    return fix ? [{
      key: `${incident.id}:${unit.key}`,
      incidentId: incident.id,
      designation: incident.designation,
      label: unit.name,
      lat: fix.lat,
      lng: fix.lng,
      at: fix.created_at,
    }] : [];
  });
}

/// The live units for [incidents], refreshed every few seconds while the
/// page is visible. Keeps the last good picture through a failed refresh.
export function useLiveUnits(incidents) {
  const tracked = useMemo(
    () => (incidents ?? []).filter((i) => TRACKED.includes(i.status)),
    [incidents],
  );
  // Refetch when the set of Areas changes, not on every feed tick.
  const ids = tracked.map((i) => i.id).sort().join(',');
  const [units, setUnits] = useState([]);
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    if (!ids) {
      setUnits([]);
      return undefined;
    }
    let alive = true;
    let timer = null;
    const load = async () => {
      if (document.visibilityState !== 'hidden') {
        const results = await Promise.all(tracked.map((i) => unitsOf(i).catch(() => null)));
        if (!alive) return;
        setUnits((prev) => {
          // An Area whose read failed keeps its last units.
          const kept = prev.filter((u) => results[tracked.findIndex((i) => i.id === u.incidentId)] === null);
          return [...kept, ...results.filter(Boolean).flat()];
        });
        setNow(Date.now());
      }
      if (alive) timer = setTimeout(load, EVERY_MS);
    };
    load();
    return () => {
      alive = false;
      clearTimeout(timer);
    };
    // `tracked` follows `ids`; re-running on its identity would refetch on every tick.
  }, [ids]);

  return useMemo(
    () => units.map((u) => ({ ...u, stale: now - new Date(u.at).getTime() > STALE_AFTER_MS })),
    [units, now],
  );
}
