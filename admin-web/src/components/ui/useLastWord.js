import { useCallback, useEffect, useRef, useState } from 'react';

import { still } from '../../lib/motion.js';
import { DONE_MS } from './ButtonFace.jsx';

/* A window that closes because what it was asked for is done shows that first,
 * for a moment, on the button that was pressed (v1.12.63: "Buttons answer").
 * It closed while it was `working`, so it went well: a failure keeps it open.
 * Its page has cleared what it `says` by then, so that is kept until it goes.
 *
 * `up`: whether the window is to be open. `finish()` ends the moment early. */
export default function useLastWord(open, working, says) {
  const [seen, setSeen] = useState({ open, working, done: false });
  if (seen.open !== open || seen.working !== working) {
    setSeen({
      open,
      working,
      done: !open && (seen.done || (seen.open && seen.working && !still())),
    });
  }
  const { done } = seen;
  const kept = useRef(says);
  if (open) kept.current = says;

  const finish = useCallback(() => setSeen((s) => ({ ...s, done: false })), []);
  useEffect(() => {
    if (!done) return undefined;
    const timer = setTimeout(finish, DONE_MS);
    return () => clearTimeout(timer);
  }, [done, finish]);

  return { up: open || done, done, finish, says: done ? kept.current : says };
}
