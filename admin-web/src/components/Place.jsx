import { degrees, useAddress } from '../lib/place.js';

/* A point, in words and in numbers: "F. Victor Street, Barangay 76, Pasay ·
 * 14.5378° N, 121.0014° E". `address` is one the record already carries (a
 * hydrant's); without it the street is looked up (lib/place.js) and appears
 * when it is known. `stacked` puts the coordinates on their own line, for a
 * detail panel; inline, the whole line is in the title for when it is cut.
 *
 * `named`: the place is in words beside it already, as a fire's name is, so
 * the coordinates alone (REPLIT (MAIN) 10 · A22, A23, A31). The look-up would
 * say it again, spelled in its own way (v1.12.70). */
export default function Place({ lat, lng, address = null, named = false, stacked = false }) {
  const asks = !address && !named;
  const looked = useAddress(asks ? lat : null, asks ? lng : null);
  const street = address || looked;
  const coords = degrees(lat, lng);
  if (stacked) {
    return (
      <span className="rpl-place is-stacked">
        {street && <span className="rpl-place-street">{street}</span>}
        <span className="rpl-place-coords">{coords}</span>
      </span>
    );
  }
  return (
    <span className="rpl-place" title={street ? `${street} · ${coords}` : coords}>
      {street && <span className="rpl-place-street">{street} · </span>}
      <span className="rpl-place-coords">{coords}</span>
    </span>
  );
}
