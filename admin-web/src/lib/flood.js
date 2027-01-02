/* Many new fires in one city within minutes (server v1.12.75): one big fire that
 * people report from all sides, or somebody who sends false reports from many
 * accounts. Each of them rings every station once, so the central hub is told.
 */
const MANY = 5;
const WITHIN_MS = 10 * 60_000;

/// The cities with so many new fires, the most first: [{ city, count }].
export function floods(incidents, now = Date.now()) {
  const byCity = new Map();
  incidents
    .filter((inc) => inc.city && now - new Date(inc.reported_at).getTime() < WITHIN_MS)
    .forEach((inc) => byCity.set(inc.city, (byCity.get(inc.city) ?? 0) + 1));
  return [...byCity]
    .map(([city, count]) => ({ city, count }))
    .filter((x) => x.count >= MANY)
    .sort((a, b) => b.count - a.count || a.city.localeCompare(b.city));
}
