import { useEffect, useRef, useState } from 'react';

import { t } from '../../i18n/i18n.jsx';
import { correctionText, momentText } from '../../lib/ciar.js';
import { ciarSub, ciarWord } from '../../lib/ciarWords.js';
import { Icon } from '../ui/index.js';
import Said from './Said.jsx';

/* An incident's CIAR, read only (REPLIT (MAIN) 10): the six parts (A62
 * 878:8549), a correction over them (A66 879:9446), being written (A63
 * 878:8767) and couldn't be generated (A63b 878:8929).
 *
 *   ciar   what GET /incidents/{id}/ciar answers
 *
 * It is written once, when every team has sent its report, and the incident
 * closes with it. Nobody edits it or asks for another, so nothing here offers
 * to: a try that fails is made again by the server. */

// How far below the top of the page a part counts as the one being read.
const READING_AT = 96;

function Rows({ rows }) {
  return (
    <dl className="rpl-ciar-rows">
      {rows.map((r, i) => (
        // Part IV can say the same thing twice, so a row is known by its place.
        <div className="rpl-ciar-row" key={i}>
          <dt>{ciarWord(r.label)}</dt>
          <dd><Said text={r.text} /></dd>
        </div>
      ))}
    </dl>
  );
}

/* Which part is being read, and going to one. The document scrolls inside its
 * card, or with the page where there is no room for that. */
function useReading(keys) {
  const doc = useRef(null);
  const [reading, setReading] = useState(keys[0]);
  // A part gone to stays the one read, though the last ones can't reach the
  // top, until the reader scrolls on.
  const gone = useRef(false);

  useEffect(() => {
    let frame = 0;
    const follow = () => {
      frame = 0;
      const article = doc.current;
      if (!article || gone.current) return;
      const page = article.closest('.rpl-scroll');
      const line = READING_AT
        + Math.max(article.getBoundingClientRect().top, page?.getBoundingClientRect().top ?? 0);
      const parts = [...article.querySelectorAll('[data-part]')];
      const passed = parts.filter((p) => p.getBoundingClientRect().top <= line);
      // At the end the last part is the one read, however short it is.
      const scroller = [article, page].find((el) => el && el.scrollHeight - el.clientHeight > 1);
      const ended = scroller && scroller.scrollTop > 0
        && scroller.scrollHeight - scroller.clientHeight - scroller.scrollTop <= 1;
      setReading((ended ? parts.at(-1) : passed.at(-1) ?? parts[0])?.dataset.part ?? null);
    };
    const scrolled = () => { if (!frame) frame = requestAnimationFrame(follow); };
    const scrolling = () => { gone.current = false; };
    const own = ['wheel', 'touchmove', 'pointerdown', 'keydown'];
    // A scroll doesn't bubble: hear it on its way down.
    document.addEventListener('scroll', scrolled, true);
    own.forEach((type) => window.addEventListener(type, scrolling, { passive: true, capture: true }));
    return () => {
      cancelAnimationFrame(frame);
      document.removeEventListener('scroll', scrolled, true);
      own.forEach((type) => window.removeEventListener(type, scrolling, { capture: true }));
    };
  }, []);

  const goTo = (key) => {
    const part = doc.current?.querySelector(`[data-part="${key}"]`);
    if (!part) return;
    gone.current = true;
    setReading(key);
    const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    part.scrollIntoView({ block: 'start', behavior: still ? 'auto' : 'smooth' });
    // Reading goes on from there with a keyboard or a screen reader too.
    part.focus({ preventScroll: true });
  };

  return { doc, reading, goTo };
}

function CiarDocument({ ciar }) {
  const { parts, corrections } = ciar;
  const { doc, reading, goTo } = useReading(parts.map((p) => p.key));

  return (
    <div className="rpl-ciar">
      <nav className="rpl-panel rpl-ciar-index" aria-labelledby="rpl-ciar-index">
        <h2 className="rpl-decision-title" id="rpl-ciar-index">{t('Six parts')}</h2>
        <ul>
          {parts.map((p) => (
            <li key={p.key}>
              <button
                type="button"
                className={`rpl-ciar-link${reading === p.key ? ' is-active' : ''}`}
                onClick={() => goTo(p.key)}
                aria-current={reading === p.key ? 'true' : undefined}
              >
                {t('Part {numeral}', { numeral: p.numeral })}{' · '}{ciarWord(p.title)}
              </button>
            </li>
          ))}
        </ul>
      </nav>

      {/* Focusable, so that a keyboard can scroll it. */}
      <article className="rpl-panel rpl-ciar-doc" ref={doc} tabIndex={0} aria-label={t('CIAR')}>
        <p className="rpl-ciar-lock">
          <Icon name="lock" />
          {t('Locked {time} · read only · compiled from the reports and the audit log, with an AI narrative', { time: momentText(ciar.locked_at) })}
        </p>
        {corrections.map((c) => (
          <div className="rpl-alert rpl-alert--warn" key={c.id}>
            <span className="rpl-alert-mark" aria-hidden="true">!</span>
            <div className="rpl-alert-text">
              <p className="rpl-alert-title">{t('Correction on record · {time}', { time: momentText(c.at) })}</p>
              <p className="rpl-alert-body">{correctionText(c)}{' '}{t('The CIAR below is unchanged.')}</p>
            </div>
          </div>
        ))}
        {parts.map((p) => (
          <section key={p.key} className="rpl-ciar-part" data-part={p.key} tabIndex={-1} aria-labelledby={`rpl-ciar-${p.key}`}>
            <header className="rpl-ciar-part-head">
              <p className="web-eyebrow">{t('Part {numeral}', { numeral: p.numeral })}</p>
              <h3 className="rpl-decision-title" id={`rpl-ciar-${p.key}`}>{ciarWord(p.heading)}</h3>
            </header>
            {p.rows.length > 0 && <Rows rows={p.rows} />}
            {p.groups.map((g) => (
              <div className="rpl-ciar-group" key={`${g.title} ${g.sub}`}>
                <h4 className="rpl-ciar-group-title">{ciarWord(g.title)}</h4>
                {g.sub && <p className="rpl-cell-meta">{ciarSub(g.sub)}</p>}
                <Rows rows={g.rows} />
              </div>
            ))}
            {p.text && <p className="rpl-ciar-narrative">{p.text}</p>}
          </section>
        ))}
      </article>
    </div>
  );
}

/* Where it stands while there is none: a line about it, and the facts under
 * it (A63, A63b). */
function Standing({ ciar, plate, tone = null, title, body, rows }) {
  return (
    <section className="rpl-panel rpl-ciar-standing" aria-labelledby="rpl-ciar-standing">
      <h2 className="rpl-decision-title" id="rpl-ciar-standing">{t('CIAR')}</h2>
      <div className={`rpl-ciar-note${tone ? ` is-${tone}` : ''}`} role="status">
        {plate}
        <div className="rpl-ciar-note-text">
          <p className="rpl-ciar-note-eyebrow">{[t('CIAR'), ciar.reference].filter(Boolean).join(' · ')}</p>
          <p className="rpl-ciar-note-title">{title}</p>
          <p className="rpl-ciar-note-body">{body}</p>
        </div>
      </div>
      <dl className="rpl-ciar-rows">
        {rows.map(([label, value]) => (
          <div className="rpl-ciar-row" key={label}><dt>{label}</dt><dd>{value}</dd></div>
        ))}
      </dl>
    </section>
  );
}

export default function CiarView({ ciar }) {
  if (ciar.state === 'ready') return <CiarDocument ciar={ciar} />;

  const closed = ciar.status === 'closed';
  const ending = closed ? t('Closed') : t('Closes when the CIAR is attached');
  const sent = ciar.report_sent_by
    ? t('{time} by {name}', { time: momentText(ciar.report_sent_at), name: ciar.report_sent_by })
    : momentText(ciar.report_sent_at) ?? '—';

  if (ciar.state === 'failed' && ciar.reason === 'no_ai_key') {
    return (
      <Standing
        ciar={ciar}
        plate={<span className="rpl-ciar-plate"><Icon name="reports" /></span>}
        title={t('No CIAR for this incident')}
        body={t('This server isn’t set up to write one. The reports and the audit log are on record, and the PDF has them.')}
        rows={[
          [ciar.reports_filed > 1 ? t('Last report sent') : t('Report sent'), sent],
          [t('Incident'), closed ? t('Closed') : t('Closes by itself')],
        ]}
      />
    );
  }
  if (ciar.state === 'failed') {
    return (
      <Standing
        ciar={ciar}
        tone="danger"
        plate={<span className="rpl-ciar-plate"><Icon name="error" /></span>}
        title={t('The CIAR couldn’t be generated')}
        body={t('Every Post-Incident Report is saved. RepLiT tries again by itself every ten minutes.')}
        rows={[
          [t('Reference'), ciar.reference ?? '—'],
          [t('Post-incident report'), t('Saved — nothing to send again')],
          [t('Incident'), closed ? t('Closed') : t('Not closed yet')],
        ]}
      />
    );
  }
  if (ciar.state === 'waiting') {
    const waiting = ciar.waiting_on;
    return (
      <Standing
        ciar={ciar}
        plate={<span className="rpl-ciar-plate"><Icon name="schedule" /></span>}
        title={waiting.length === 1
          ? t('Waiting for {count} more report', { count: waiting.length })
          : t('Waiting for {count} more reports', { count: waiting.length })}
        body={t('The CIAR is written once every team that joined has sent its Post-Incident Report.')}
        rows={[
          [t('Reports sent'), t('{count} of {total}', { count: ciar.reports_filed, total: ciar.reports_filed + waiting.length })],
          [t('Still to send'), waiting.join(', ') || '—'],
          [t('Incident'), ending],
        ]}
      />
    );
  }
  return (
    <Standing
      ciar={ciar}
      // Lit, the mascot, in the circle the design keeps for it.
      plate={<span className="rpl-lit"><img src="/lit.webp" alt="" width="58" height="58" /></span>}
      title={t('Writing the CIAR')}
      body={t('Lit is composing the formal report from the Post-Incident Reports. Usually under a minute.')}
      rows={[
        [ciar.reports_filed > 1 ? t('Last report sent') : t('Report sent'), sent],
        [t('Incident'), ending],
      ]}
    />
  );
}
