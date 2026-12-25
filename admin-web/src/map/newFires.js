/* Which new fires have a card on the live map: a list of their ids, the one
 * whose card is up first (map/useNewFires.js). */

/// [queue] with the [ringing] fires that are not in it yet in front, but for
/// those whose card was [closed], and without those no longer among the
/// [live] ones. While the card that is up is [held], they line up behind it.
/// The same array when nothing changes.
export function joined(queue, ringing, closed, live, held = false) {
  const kept = queue.filter((id) => live.has(id));
  const fresh = ringing.filter((id) => live.has(id) && !queue.includes(id) && !closed.includes(id));
  if (!fresh.length) return kept.length === queue.length ? queue : kept;
  return held && kept.length ? [kept[0], ...fresh, ...kept.slice(1)] : [...fresh, ...kept];
}

/// [queue] with its next card up. The one before waits its turn again while it
/// still rings.
export function turned([first, ...rest], ringing) {
  return ringing.includes(first) ? [...rest, first] : rest;
}
