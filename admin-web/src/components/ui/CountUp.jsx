import { useEffect, useRef, useState } from 'react';

import { still } from '../../lib/motion.js';

const MS = 500;

/* A Dashboard number that counts up to its value as it comes in, and from the
 * old one when it changes (v1.12.63: "Dashboard counts up"). `format(n, value)`
 * writes it, `value` telling it what it is on the way to; a plain number holds
 * its room from the start, so nothing beside it moves. A screen reader reads
 * the value alone. */
export default function CountUp({ value, format }) {
  const [shown, setShown] = useState(() => (still() || value == null ? value : 0));
  const at = useRef(shown);

  useEffect(() => {
    const show = (n) => { at.current = n; setShown(n); };
    const from = at.current ?? 0;
    if (value == null || from === value || still()) {
      show(value);
      return undefined;
    }
    let frame = null;
    let began = null;
    const step = (now) => {
      began ??= now;
      const done = Math.min(1, (now - began) / MS);
      show(done === 1 ? value : from + (value - from) * (1 - (1 - done) ** 3));
      if (done < 1) frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [value]);

  return (
    <>
      <span
        className="rpl-counting"
        style={format ? undefined : { minWidth: `${String(value).length}ch` }}
        aria-hidden="true"
      >
        {format ? format(shown, value) : Math.round(shown)}
      </span>
      <span className="web-sr-only">{format ? format(value, value) : value}</span>
    </>
  );
}
