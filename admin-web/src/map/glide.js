/* How the units on the live map get from one position to the next (v1.12.63:
 * "responders glide along the road"; until then they jumped). A phone sends
 * where it is every five seconds, and the console reads that every six: each
 * unit is on its way to its last known position for a little longer than that,
 * so it doesn't stop at every one. The line between two of them is straight. */

export const GLIDE_MS = 6500;
// Further than anyone gets in between: the tab was hidden, or a phone was out
// of reach. There is no road to show for that.
const JUMP_M = 400;

const metres = ([lat1, lng1], [lat2, lng2]) => Math.hypot(
  (lat2 - lat1) * 111_320,
  (lng2 - lng1) * 111_320 * Math.cos((lat1 * Math.PI) / 180),
);

/// Where a unit on [path] is at [now].
export function placeOn({ from, to, began, lasts }, now) {
  const done = lasts ? Math.min(1, (now - began) / lasts) : 1;
  return [from[0] + (to[0] - from[0]) * done, from[1] + (to[1] - from[1]) * done];
}

/// The paths of [units] by their keys, each from where [paths] have it at
/// [now]. One that is new, or whose [jumps], is at once where it belongs.
export function headFor(paths, units, now, jumps = false) {
  return new Map(units.map((unit) => {
    const to = [unit.lat, unit.lng];
    const path = paths.get(unit.key);
    if (path && path.to[0] === to[0] && path.to[1] === to[1]) return [unit.key, path];
    const from = path ? placeOn(path, now) : to;
    const lasts = jumps || !path || metres(from, to) > JUMP_M ? 0 : GLIDE_MS;
    return [unit.key, { from, to, began: now, lasts }];
  }));
}

/// Whether any of [paths] still has a way to go at [now].
export function onTheWay(paths, now) {
  return [...paths.values()].some(({ began, lasts }) => now < began + lasts);
}
