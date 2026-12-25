import { useEffect, useLayoutEffect, useRef, useState } from 'react';

import { placeOf } from '../lib/place.js';
import { useLiveFeed } from '../live/LiveFeed.jsx';
import { joined, turned } from './newFires.js';

/* The new fires on the live map (v1.12.63; 25 Dec 2026: "if a new incident is
 * reported, the map will go on that incident with a popping up of the
 * information with the image of it"). Each fire that rings for this Admin gets
 * a card, the newest first, and the map glides to it.
 *
 * It stays put while they are at work on it: a panel is open (`busy`) or they
 * moved it in the last half minute. The card then offers to go there, as it
 * does whenever its fire is out of sight. One whose photo is enlarged is not
 * taken away either.
 *
 * `closed` holds the fires whose card was closed; those that ring are back
 * among the alerts on top of the page (components/AlarmBanner.jsx), as
 * `onClose` says which. `focus`, { id }: one of them, to show again. `onGo` is
 * called as the map sets off. */
export function useNewFires({ map, frame, flight, busy, closed, onClose, onGo, focus }) {
  const { incidents, alarms } = useLiveFeed();
  const ringing = alarms.map((fire) => fire.id);
  const [queue, setQueue] = useState([]);
  const now = joined(
    queue, ringing, closed,
    new Set(incidents.filter(placeOf).map((fire) => fire.id)),
    Boolean(frame.current?.querySelector('.rpl-new-fire dialog[open]')),
  );
  if (now !== queue) setQueue(now);

  const find = (id) => incidents.find((fire) => fire.id === id) ?? null;
  const fire = find(now[0]);
  const isBusy = () => busy || flight.isTheirs();
  const goTo = (to) => {
    onGo();
    flight.flyTo(placeOf(to));
  };

  // A new one is up: there, unless the map is theirs.
  useLayoutEffect(() => {
    if (map && fire && !isBusy() && !flight.sees(placeOf(fire))) goTo(fire);
    // Only as a card comes up.
  }, [map, fire?.id]);

  // An alert asked to show its fire.
  useLayoutEffect(() => {
    if (!focus) return;
    const asked = find(focus.id);
    if (!placeOf(asked)) return;
    setQueue((was) => [asked.id, ...was.filter((id) => id !== asked.id)]);
    goTo(asked);
  }, [focus]);

  // Whether the fire on the card can be seen from here.
  const [there, setThere] = useState(true);
  const look = useRef(null);
  look.current = () => setThere(!fire || flight.sees(placeOf(fire)));
  useLayoutEffect(() => { look.current(); }, [map, fire?.id, busy]);
  useEffect(() => {
    if (!map) return undefined;
    const settled = () => look.current();
    map.on('moveend', settled);
    return () => map.off('moveend', settled);
  }, [map]);

  return {
    fire,
    isRinging: fire != null && ringing.includes(fire.id),
    more: Math.max(0, now.length - 1),
    there,
    /// How long until the map is at [other], a fire that has just come in.
    due: (other) => (other.id === fire?.id && !isBusy() && !flight.sees(placeOf(other))
      ? flight.lasts(placeOf(other))
      : 0),
    go: () => goTo(fire),
    next: () => {
      const then = turned(now, ringing);
      setQueue(then);
      goTo(find(then[0]));
    },
    close: () => {
      onClose(now);
      setQueue([]);
    },
  };
}
