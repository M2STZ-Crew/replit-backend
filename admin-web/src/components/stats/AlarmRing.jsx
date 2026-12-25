import { useId } from 'react';

import { t } from '../../i18n/i18n.jsx';
import CountUp from '../ui/CountUp.jsx';

/* Alarm levels as a ring (ADM-20, 6 Dec 2026; Web / Legend row): each
 * level's share of the period's fires, in the ladder's colours from 12
 * o'clock, round the total. The legend beside it is the ring's table, with
 * every count and share, so nothing rests on colour or hover. 144 px across,
 * 23 thick, 2 px between segments at both edges. `rows`: [{ key, name,
 * count, color }], `color` a CSS variable. It is uncovered clockwise as it
 * comes in (v1.12.63): the mask's stroke runs once round. */

const SIZE = 144;
const OUTER = 72;
const INNER = 49;
const GAP = 2;
const MIDDLE = SIZE / 2;

const at = (radius, angle) => [
  Math.round((MIDDLE + radius * Math.sin(angle)) * 100) / 100,
  Math.round((MIDDLE - radius * Math.cos(angle)) * 100) / 100,
];

function segment(from, to) {
  const outerFrom = from + GAP / 2 / OUTER;
  const outerTo = to - GAP / 2 / OUTER;
  const innerFrom = from + GAP / 2 / INNER;
  const innerTo = to - GAP / 2 / INNER;
  if (outerTo <= outerFrom || innerTo <= innerFrom) return null;
  const large = (a, b) => (b - a > Math.PI ? 1 : 0);
  const [x0, y0] = at(OUTER, outerFrom);
  const [x1, y1] = at(OUTER, outerTo);
  const [x2, y2] = at(INNER, innerTo);
  const [x3, y3] = at(INNER, innerFrom);
  return `M${x0} ${y0}A${OUTER} ${OUTER} 0 ${large(outerFrom, outerTo)} 1 ${x1} ${y1}`
    + `L${x2} ${y2}A${INNER} ${INNER} 0 ${large(innerFrom, innerTo)} 0 ${x3} ${y3}Z`;
}

export default function AlarmRing({ caption, nameHeading, rows, total, empty }) {
  const mask = `rpl-ring-${useId().replace(/\W/g, '')}`;
  const sum = rows.reduce((n, row) => n + row.count, 0);
  if (!total || !sum) return <p className="rpl-chart-none is-inline">{empty}</p>;

  const drawn = rows.filter((row) => row.count > 0);
  const share = (count) => `${Math.round((count / total) * 100)}%`;
  let reached = 0;
  const arcs = drawn.map((row) => {
    const from = (reached / sum) * 2 * Math.PI;
    reached += row.count;
    return { row, d: segment(from, (reached / sum) * 2 * Math.PI) };
  });

  return (
    <div className="rpl-ring-wrap">
      <div className="rpl-ring" aria-hidden="true">
        <svg width={SIZE} height={SIZE} viewBox={`0 0 ${SIZE} ${SIZE}`} focusable="false">
          <mask id={mask} maskUnits="userSpaceOnUse" x="0" y="0" width={SIZE} height={SIZE}>
            <circle
              className="rpl-ring-reveal"
              cx={MIDDLE}
              cy={MIDDLE}
              r={(OUTER + INNER) / 2}
              pathLength="1"
              fill="none"
              stroke="#fff"
              strokeWidth={OUTER - INNER + 4}
              transform={`rotate(-90 ${MIDDLE} ${MIDDLE})`}
            />
          </mask>
          <g mask={`url(#${mask})`}>
            {drawn.length === 1 ? (
              <circle
                cx={MIDDLE}
                cy={MIDDLE}
                r={(OUTER + INNER) / 2}
                fill="none"
                strokeWidth={OUTER - INNER}
                style={{ stroke: `var(${drawn[0].color})` }}
              />
            ) : arcs.map(({ row, d }) => d && <path key={row.key} d={d} style={{ fill: `var(${row.color})` }} />)}
          </g>
        </svg>
        <span className="rpl-ring-total">
          <span className="rpl-ring-count"><CountUp value={total} /></span>
          <span className="rpl-ring-unit">{total === 1 ? t('fire') : t('fires')}</span>
        </span>
      </div>
      <table className="rpl-legend" role="table">
        <caption className="web-sr-only">{caption}</caption>
        <thead className="web-sr-only" role="rowgroup">
          <tr role="row">
            <th scope="col" role="columnheader">{nameHeading}</th>
            <th scope="col" role="columnheader">{t('Fires')}</th>
            <th scope="col" role="columnheader">{t('Share')}</th>
          </tr>
        </thead>
        <tbody role="rowgroup">
          {rows.map((row) => (
            <tr key={row.key} role="row" className="rpl-legend-row">
              <th scope="row" role="rowheader" className="rpl-legend-name">
                <span className="rpl-legend-swatch" style={{ background: `var(${row.color})` }} aria-hidden="true" />
                {row.name}
              </th>
              <td role="cell" className={`rpl-rank-count${row.count ? '' : ' is-zero'}`}>{row.count}</td>
              <td role="cell" className="rpl-rank-share">{row.count ? share(row.count) : ''}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
