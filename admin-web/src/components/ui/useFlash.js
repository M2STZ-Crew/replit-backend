import { useEffect, useRef } from 'react';

import { play } from '../../lib/motion.js';

/// The ref of a chip that flashes once when what it says of the same record
/// changes (v1.12.63). `says` is a key, never its words: another language is
/// no news.
export function useFlash(says) {
  const chip = useRef(null);
  const said = useRef(says);
  useEffect(() => {
    if (said.current === says) return;
    said.current = says;
    play(chip.current, [
      { boxShadow: '0 0 0 0 currentColor' },
      { boxShadow: '0 0 0 3px currentColor', offset: 0.25 },
      { boxShadow: '0 0 0 3px currentColor', offset: 0.5 },
      { boxShadow: '0 0 0 3px transparent' },
    ], { duration: 1000, easing: 'linear' });
  }, [says]);
  return chip;
}
