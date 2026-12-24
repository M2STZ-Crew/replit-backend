import { useLayoutEffect } from 'react';

/* How much room this browser's scrollbars take: 15 px on most Windows
 * machines, none where they lie over the page. Kept on the root as
 * --scrollbar, for the console's pages (.rpl-scroll): their right margin
 * holds the scrollbar, so what a page shows is as wide as the design draws it
 * and ends under the top bar's gear. Zooming changes it, and says so as a
 * resize. */
export function useScrollbarWidth() {
  useLayoutEffect(() => {
    const probe = document.createElement('div');
    probe.setAttribute('aria-hidden', 'true');
    probe.style.cssText = 'position:absolute;top:0;left:0;width:80px;height:80px;overflow:scroll;visibility:hidden;pointer-events:none';
    document.body.append(probe);
    const note = () => {
      document.documentElement.style.setProperty('--scrollbar', `${probe.offsetWidth - probe.clientWidth}px`);
    };
    note();
    window.addEventListener('resize', note);
    return () => {
      window.removeEventListener('resize', note);
      probe.remove();
    };
  }, []);
}
