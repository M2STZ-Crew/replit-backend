import { t } from '../i18n/i18n.jsx';

/* The 17 cities of Metro Manila, Pateros among them, by the server's own names
 * for them (app/schemas/common.py). An organization stands in one of them: its
 * stations are alerted first to that city's fires and to those close to it
 * (v1.12.69, app/services/alert_reach.py). */
export const CITIES = [
  'Caloocan', 'Las Piñas', 'Makati', 'Malabon', 'Mandaluyong', 'Manila',
  'Marikina', 'Muntinlupa', 'Navotas', 'Parañaque', 'Pasay', 'Pasig',
  'Pateros', 'Quezon City', 'San Juan', 'Taguig', 'Valenzuela',
];

/// "Pasay", "Pasay and Makati", "Pasay, Makati and Manila".
export function cityWords(cities) {
  if (cities.length < 2) return cities[0] ?? '';
  return t('{list} and {last}', { list: cities.slice(0, -1).join(', '), last: cities[cities.length - 1] });
}

/// The city a fire is in, to name beside it where that isn't [org]'s own.
export function otherCity(incident, org) {
  return incident.city && incident.city !== org?.city ? incident.city : null;
}

/// Whether a fire alerted [org]'s stations, by the steps it tells (`alerts`).
/// Its own city's always; the central hub and one without a city by every fire;
/// and everyone by a fire that tells of no step, as before v1.12.69. A step that
/// names agencies, those asked for later, is theirs alone (v1.12.71).
export function alertedOrg(incident, org) {
  if (org.is_central_hub || !org.city || org.city === incident.city) return true;
  const steps = incident.alerts ?? [];
  return !steps.length || steps.some((step) => (step.everyone || step.cities.includes(org.city))
    && (!step.agencies?.length || step.agencies.includes(org.agency_type)));
}
