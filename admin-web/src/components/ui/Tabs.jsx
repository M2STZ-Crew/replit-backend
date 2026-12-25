import { comeIn } from '../../lib/motion.js';
import Glide from './Glide.jsx';

/* A row of tabs over a page's lists (REPLIT (MAIN) 04 · Tab). Until v1.12.63
 * each page drew its own; one row now, whose line glides to the tab picked
 * while what is under it comes in from that side. `tabs` are
 * `{ key, label, badge }`, the badge drawn as it is given. */
export default function Tabs({ label, at, tabs, onPick, className = '' }) {
  const place = (key) => tabs.findIndex((tab) => tab.key === key);
  return (
    <Glide
      at={at}
      className={`rpl-tabs ${className}`.trim()}
      role="tablist"
      aria-label={label}
      onMove={(bar, before) => comeIn(bar.closest('.rpl-toolbar, header') ?? bar, Math.sign(place(at) - place(before)))}
    >
      {tabs.map((tab) => {
        const on = tab.key === at;
        return (
          <button
            key={tab.key}
            type="button"
            role="tab"
            aria-selected={on}
            className={`rpl-tab${on ? ' is-active' : ''}`}
            onClick={() => onPick(tab.key)}
          >
            {tab.label}
            {tab.badge}
            {on && <span className="rpl-tab-line" data-glide aria-hidden="true" />}
          </button>
        );
      })}
    </Glide>
  );
}
