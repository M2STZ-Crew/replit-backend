import L from 'leaflet';

import { groupCount } from '../../map/unitGroups.js';
import { t } from '../../i18n/i18n.jsx';

/* Map markers (REPLIT (MAIN) 04 · Map marker, pass 3): a rounded square in
 * the category's 700 step with a white outline and a white filled glyph, on
 * a ground-coloured backing plate so the edge holds on light fallback tiles.
 * Selected grows from 32 to 40 px with a 2 px outline. The glyphs in
 * public/icons/map are the Figma exports, but for fire-station, hospital and
 * open-court, drawn from the same font (v1.12.60). */

const KINDS = {
  incident: { tone: 'incident', get label() { return t('Active incident'); } },
  // Gray until a check on site (FOUND, below).
  hydrant: { tone: 'muted', get label() { return t('Hydrant'); } },
  cistern: { tone: 'muted', get label() { return t('Cistern'); } },
  water: { tone: 'water', get label() { return t('Body of water'); } },
  shelter: { tone: 'shelter', get label() { return t('Evacuation site'); } },
  // An evacuation site without a roof (v1.12.60).
  openCourt: { tone: 'shelter', icon: 'open-court', get label() { return t('Evacuation site, no roof'); } },
  // By the server's names (public.facilities, v1.12.60). A fire station is a
  // building: a flame is a live fire here, and a truck is a unit on its way.
  fire_station: { tone: 'station', icon: 'fire-station', get label() { return t('Fire station'); } },
  police_station: { tone: 'police', icon: 'police-station', get label() { return t('Police station'); } },
  hospital: { tone: 'medical', get label() { return t('Hospital'); } },
  risk: { tone: 'risk', get label() { return t('Risk zone'); } },
  unit: { tone: 'unit', get label() { return t('Your organization’s unit'); } },
};

export const MARKER_KINDS = KINDS;
export const FACILITY_KINDS = ['fire_station', 'police_station', 'hospital'];

/// The marker of a place: `kind` is its layer's word on the live map.
export function markerKind(kind, row) {
  if (kind === 'facility') return row.kind;
  return kind === 'shelter' && row.has_roof === false ? 'openCourt' : kind;
}

/* What the last check on site found, on a hydrant's or cistern's marker
 * (v1.12.60): nobody has checked a gray one; one that works is blue with a
 * check, one that doesn't is red with a slash, so colour never says it
 * alone. */
const FOUND = {
  operational: { tone: 'water', sign: 'check' },
  non_operational: { tone: 'risk', sign: 'slash' },
};

export function markerLook(kind, found = null) {
  const known = KINDS[kind] ? kind : 'incident';
  return { icon: known, ...KINDS[known], sign: null, ...FOUND[found] };
}

/// A unit on the live map, or several that would overlap merged into one
/// (the mobile app's UnitGroupMarker): the truck, a second plate peeking out
/// behind it when there are more, and the count at its top right. Dimmed
/// when every truck in it has stopped sending its position.
export function unitIcon(count = 1, stale = false) {
  const key = `unit-group:${count > 9 ? 10 : count}:${stale}`;
  if (cache.has(key)) return cache.get(key);
  const size = 48;
  const many = count > 1;
  const icon = L.divIcon({
    className: `rpl-marker rpl-unit${stale ? ' is-stale' : ''}`,
    html:
      (many ? '<span class="rpl-marker-backing rpl-unit-behind"></span>' : '')
      + (many ? '<span class="rpl-marker-disc rpl-tone--unit rpl-unit-behind"></span>' : '')
      + '<span class="rpl-marker-backing"></span>'
      + '<span class="rpl-marker-disc rpl-tone--unit">'
      + '<img src="/icons/map/unit.svg" alt="" width="20" height="20"></span>'
      + (many ? `<span class="rpl-unit-count">${groupCount(count)}</span>` : ''),
    iconSize: [size, size],
    iconAnchor: [size / 2, size / 2],
  });
  cache.set(key, icon);
  return icon;
}

/// A risk zone's circle until the Admin sets one (risk_zones.radius_m), and
/// how far the editor lets it go (the server's own bounds).
export const RISK_RADIUS_M = 150;
export const RISK_RADIUS_MIN_M = 10;
export const RISK_RADIUS_MAX_M = 5000;

/// A place's fire risk on every map (25 Dec 2026: "high = red, medium =
/// orange, low = yellow"), as the app paints it. Most of Metro Manila is low,
/// so that wash is faint.
export const FIRE_RISK = {
  high: { tone: '#ff3b30', wash: 0.36, get label() { return t('High fire risk'); } },
  medium: { tone: '#ff9500', wash: 0.3, get label() { return t('Medium fire risk'); } },
  low: { tone: '#ffcc00', wash: 0.16, get label() { return t('Low fire risk'); } },
};

/// The circle of a zone an Admin drew, in its level's colour (`critical` is
/// high too).
export function riskCircleStyle(level) {
  const { tone, wash } = FIRE_RISK[level] ?? FIRE_RISK.high;
  return { color: tone, weight: 1.5, fillColor: tone, fillOpacity: wash };
}

export function riskRadius(zone) {
  const r = Number(zone?.radius_m);
  return Number.isFinite(r) && r > 0 ? r : RISK_RADIUS_M;
}

const cache = new Map();

/// `found`: what a check says of a hydrant or cistern (lib/water.js foundOf).
/// `fallsIn`: it drops onto the map after so many ms (map/FireMarker.jsx).
export function markerIcon(kind, selected = false, found = null, fallsIn = null) {
  const key = `${kind}:${selected}:${found}:${fallsIn}`;
  if (cache.has(key)) return cache.get(key);
  const { tone, icon: glyph, sign } = markerLook(kind, found);
  const size = 48;
  const html =
    `<span class="rpl-marker-backing${selected ? ' is-selected' : ''}"></span>` +
    `<span class="rpl-marker-disc rpl-tone--${tone}${selected ? ' is-selected' : ''}">` +
    `<img src="/icons/map/${glyph}.svg" alt="" width="${selected ? 24 : 20}" height="${selected ? 24 : 20}"></span>` +
    (sign ? `<span class="rpl-marker-sign rpl-marker-sign--${sign}"></span>` : '');
  const icon = L.divIcon({
    className: 'rpl-marker',
    // Leaflet holds the marker itself in place.
    html: fallsIn == null ? html : `<span class="rpl-marker-fall" style="--wait: ${fallsIn}ms">${html}</span>`,
    iconSize: [size, size],
    iconAnchor: [size / 2, size / 2],
  });
  cache.set(key, icon);
  return icon;
}

/// The editor draws its places as small dots: one that a check on site found
/// working or broken is the marker's sign alone, else null.
export function checkedDot(found) {
  const sign = FOUND[found]?.sign;
  if (!sign) return null;
  const key = `dot:${sign}`;
  if (cache.has(key)) return cache.get(key);
  const size = 20;
  const icon = L.divIcon({
    className: 'rpl-marker',
    html: `<span class="rpl-marker-sign rpl-marker-sign--${sign} is-dot"></span>`,
    iconSize: [size, size],
    iconAnchor: [size / 2, size / 2],
  });
  cache.set(key, icon);
  return icon;
}
