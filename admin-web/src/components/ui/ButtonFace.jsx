import { useEffect, useRef, useState } from 'react';

import Mark from './Mark.jsx';

/// How long a button shows the check of what it did.
export const DONE_MS = 600;

/* What a button shows of its own work (v1.12.63: "Buttons answer"): its label,
 * a ring that turns while it works, and a check once that is done. The label
 * keeps its place under both, unless there is a `working` one to say
 * meanwhile, so the button doesn't change its size. */
export default function ButtonFace({ stage = 'idle', working = null, children }) {
  const says = stage === 'working' && working;
  return (
    <span className={`rpl-face is-${stage}${says ? ' is-said' : ''}`}>
      {stage === 'working' && <span className="rpl-face-ring" aria-hidden="true" />}
      <span className="rpl-face-label">{says || children}</span>
      {stage === 'done' && <Mark name="check" />}
    </span>
  );
}

/// The stage of a button whose page knows only that it is `busy`, and what
/// went wrong: once it is over and nothing did, it is done for a moment.
export function useStage(busy, failed) {
  const [done, setDone] = useState(false);
  const was = useRef(busy);
  useEffect(() => {
    const over = was.current && !busy && !failed;
    was.current = busy;
    setDone(over);
    if (!over) return undefined;
    const timer = setTimeout(() => setDone(false), DONE_MS);
    return () => clearTimeout(timer);
  }, [busy, failed]);
  return busy ? 'working' : done ? 'done' : 'idle';
}
