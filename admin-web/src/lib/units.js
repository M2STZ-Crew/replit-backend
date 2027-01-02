import { t } from '../i18n/i18n.jsx';

/* The units going to a fire, or at it: a truck with everyone on it, and whoever
 * named no truck by themself. A truck is its organization's: two brigades may each
 * send a "Tanker 1", and then each says whose it is (server v1.12.74,
 * app/services/tracking.py does the same for citizens). */
export function unitsAt(dispatches) {
  const units = new Map();
  for (const d of Array.isArray(dispatches) ? dispatches : []) {
    if (d.status !== 'active') continue;
    const vehicle = (d.vehicle_name || '').trim();
    const key = vehicle ? `v:${d.organization_id ?? ''}:${vehicle.toLowerCase()}` : `r:${d.responder_id}`;
    if (!units.has(key)) units.set(key, { key, vehicle, from: d.organization_name, crew: [] });
    units.get(key).crew.push(d);
  }
  const all = [...units.values()];
  const alike = (u) => all.filter((o) => o.vehicle.toLowerCase() === u.vehicle.toLowerCase()).length > 1;
  return all.map((u) => ({
    ...u,
    name: u.vehicle
      ? u.vehicle + (u.from && alike(u) ? ` (${u.from})` : '')
      : u.crew[0].responder_name || t('A responder'),
  }));
}

/* The newest position of a unit's crew, by the server's own time: the clock of a
 * phone may be wrong. Null while none has come. */
export function newestFix(unit, fixes) {
  const crew = new Set(unit.crew.map((d) => d.responder_id));
  return (Array.isArray(fixes) ? fixes : [])
    .filter((f) => crew.has(f.responder_id))
    .reduce((a, b) => (a && new Date(a.created_at) >= new Date(b.created_at) ? a : b), null);
}
