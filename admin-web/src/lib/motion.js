/* What moves on the console by script (v1.12.63). 25 Dec 2026, on animations:
 * "suggest me with some options in the console with recommendation"; answered
 * "New fires stand out, The live map moves, Fire progress, Alert until
 * answered, Pages flow, Buttons answer, Dashboard counts up". What a
 * stylesheet can do alone is in styles/pass10-motion.css.
 *
 * On a computer that asks for less motion nothing here moves: everything is at
 * once where it belongs. */

/// The app's easing: off at once, and a soft arrival.
export const EASE = 'cubic-bezier(0.2, 0, 0, 1)';

const asked = typeof matchMedia === 'function' ? matchMedia('(prefers-reduced-motion: reduce)') : null;

/// Whether nothing should move.
export function still() {
  return Boolean(asked?.matches);
}

/// Plays [frames] on [el]; null when nothing should move, or nothing can.
export function play(el, frames, options) {
  if (!el?.animate || still()) return null;
  return el.animate(frames, { duration: 250, easing: EASE, ...options });
}

/// Moves [el] from where something was on the screen to where it is itself, in
/// that thing's size.
export function glideFrom(el, was, options) {
  const is = el?.getBoundingClientRect();
  if (!was?.width || !is?.width) return null;
  const move = `translate(${was.left - is.left}px, ${was.top - is.top}px)`;
  const size = `scale(${was.width / is.width}, ${was.height / is.height})`;
  return play(el, [
    { transformOrigin: '0 0', transform: `${move} ${size}` },
    { transformOrigin: '0 0', transform: 'none' },
  ], options);
}

/// Opens room for [el] in its column, and brings what is in it down with it;
/// [from] is what else grows (styles/pass10-motion.css, .is-sliding).
export function slideOpen(el, from) {
  const opening = play(el, [
    { height: '0px', opacity: 0, ...from },
    { height: `${el.offsetHeight}px`, opacity: 1 },
  ], { duration: 350 });
  if (!opening) return;
  el.classList.add('is-sliding');
  opening.onfinish = () => el.classList.remove('is-sliding');
}

// Stays put while the rest of its page moves: a message at the foot of the
// screen would be held by a page that is on its way.
const FIXED = '.rpl-toast, .mm-toast, .rpl-filters, dialog';

/// Brings in what comes after [strip] on its page, from the side it is on:
/// [way] is 1 from the right, -1 from the left. A map only fades: its edge
/// would show.
export function comeIn(strip, way) {
  for (let el = strip?.nextElementSibling; el; el = el.nextElementSibling) {
    if (el.matches(FIXED)) continue;
    const shift = el.querySelector('.leaflet-container') ? 'none' : `translateX(${way * 12}px)`;
    play(el, [{ opacity: 0, transform: shift }, { opacity: 1, transform: 'none' }], { duration: 200 });
  }
}
