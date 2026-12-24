import { useRef, useState } from 'react';

import { t } from '../../i18n/i18n.jsx';

/* Ranked bars on one zero baseline (v1.12.50; ADM-20 Web / Rank row, 6 Dec
 * 2026): each row says its name, count and share of all fires over its bar,
 * as a real table, so nothing waits on hover. Rows are drawn as grids, so the
 * table's roles are written out for the screen readers that drop them.
 * `rows`: [{ key, name, detail?, count, color? }]; `color` is a CSS variable,
 * for what is not yet known (Not said yet). */
export default function BarTable({ caption, nameHeading, rows, total, empty }) {
  const frame = useRef(null);
  const [tip, setTip] = useState(null);

  if (!total) return <p className="rpl-chart-none is-inline">{empty}</p>;

  const most = Math.max(1, ...rows.map((r) => r.count));
  const share = (count) => `${Math.round((count / total) * 100)}%`;

  function point(event, row) {
    if (event.pointerType === 'touch') return;
    const box = frame.current.getBoundingClientRect();
    const line = event.currentTarget.getBoundingClientRect();
    setTip({
      row,
      left: Math.min(box.width - 80, Math.max(80, event.clientX - box.left)),
      top: line.top - box.top,
    });
  }

  const shown = tip && rows.includes(tip.row) ? tip.row : null;

  return (
    <div className="rpl-ranks" ref={frame} onPointerLeave={() => setTip(null)}>
      <table className="rpl-rank-table" role="table">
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
            <tr
              key={row.key}
              role="row"
              className={`rpl-rank${row === shown ? ' is-shown' : ''}`}
              onPointerMove={(event) => point(event, row)}
            >
              <th scope="row" role="rowheader" className="rpl-rank-name">
                {row.name}
                {row.detail && (
                  <span className="rpl-rank-detail"><span className="web-sr-only">, </span>{row.detail}</span>
                )}
              </th>
              <td role="cell" className={`rpl-rank-count${row.count ? '' : ' is-zero'}`}>{row.count}</td>
              <td role="cell" className="rpl-rank-share">{row.count ? share(row.count) : ''}</td>
              <td className="rpl-rank-track" aria-hidden="true">
                {row.count > 0 && (
                  <span
                    className="rpl-rank-bar"
                    style={{ width: `${(row.count / most) * 100}%`, ...(row.color ? { '--bar': `var(${row.color})` } : {}) }}
                  />
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {shown && (
        <div className="rpl-chart-tip is-row" style={{ left: tip.left, top: tip.top }} aria-hidden="true">
          <strong>{t('{count} of {total} fires', { count: shown.count, total })}</strong>
          <span>{[shown.name, shown.detail].filter(Boolean).join(', ')}</span>
        </div>
      )}
    </div>
  );
}
