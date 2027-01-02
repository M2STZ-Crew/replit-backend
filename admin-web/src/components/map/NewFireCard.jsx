import { useLayoutEffect, useRef } from 'react';

import { t } from '../../i18n/i18n.jsx';
import { play } from '../../lib/motion.js';
import { fireName } from '../../lib/place.js';
import { useMedia } from '../../lib/useMedia.js';
import { useFirstReport } from '../../live/useFirstReport.js';
import Cautions from '../incidents/Cautions.jsx';
import FirstPhoto from '../incidents/FirstPhoto.jsx';
import Mark from '../ui/Mark.jsx';

const CLOCK = new Intl.DateTimeFormat('en-PH', { timeZone: 'Asia/Manila', hour: 'numeric', minute: '2-digit' });

// A panel is at the foot of the map there (styles/pass6-map.css).
const NARROW = '(max-width: 1023px)';

// It came up under a pointer on its way to something else: that click is not
// for the card.
const SETTLES_MS = 400;

/* A new fire on the live map (v1.12.63; 25 Dec 2026: "if a new incident is
 * reported, the map will go on that incident with a popping up of the
 * information with the image of it"): its photo, place and time, how many
 * reported it and what the citizen wrote. While it is `ringing` its edge
 * pulses and it can stop the sound. `onGo` is there when the map is somewhere
 * else, `more` how many other new fires wait behind it. `beside` an open panel
 * it moves over, and makes itself smaller to leave the fire they look at in
 * sight; on a phone it lies over the panel.
 *
 * A new one is a new card (`key`): it pops up, and is read out. */
export default function NewFireCard({
  fire, ringing, more, beside, onOpen, onStop, onGo, onNext, onClose,
}) {
  const told = useFirstReport(fire);
  const compact = useMedia(NARROW) || beside;
  const card = useRef(null);
  const came = useRef(performance.now());
  useLayoutEffect(() => {
    play(card.current, [
      { opacity: 0, transform: 'translateY(12px) scale(0.96)' },
      { opacity: 1, transform: 'none' },
    ], { duration: 280 });
  }, []);
  const place = useRef(null);
  useLayoutEffect(() => {
    const { offsetLeft, offsetTop, offsetWidth } = card.current;
    const was = place.current;
    const is = { beside, right: offsetLeft + offsetWidth, top: offsetTop };
    place.current = is;
    if (!was || was.beside === beside || was.right === is.right) return;
    play(card.current, [
      { opacity: 0.4, transform: `translate(${was.right - is.right}px, ${was.top - is.top}px)` },
      { opacity: 1, transform: 'none' },
    ]);
  });

  const reports = fire.report_count ?? 1;
  return (
    <aside
      ref={card}
      className={`rpl-map-panel rpl-new-fire${compact ? ' is-compact' : ''}${beside ? ' is-beside' : ''}${ringing ? ' is-ringing' : ''}`}
      role="alert"
      aria-labelledby="rpl-new-fire-title"
      onClickCapture={(e) => {
        if (performance.now() - came.current < SETTLES_MS) {
          e.preventDefault();
          e.stopPropagation();
        }
      }}
    >
      <FirstPhoto fire={fire} report={told?.report} reading={!told} />
      <div className="rpl-new-fire-says">
        <p className="rpl-eyebrow">{t('New fire')}</p>
        <h2 className="rpl-detail-title" id="rpl-new-fire-title">{fireName(fire.place_line || fire.designation)}</h2>
        <p className="rpl-new-fire-when">
          <span title={new Date(fire.reported_at).toLocaleString()}>{CLOCK.format(new Date(fire.reported_at))}</span>
          {' · '}
          {reports === 1 ? t('{count} report', { count: reports }) : t('{count} reports', { count: reports })}
        </p>
        <Cautions of={fire} />
        {told?.words && <p className="rpl-new-fire-words" title={told.words}>“{told.words}”</p>}
      </div>
      <button type="button" className="rpl-icon-button" onClick={onClose} aria-label={t('Close')}>
        <Mark name="close" />
      </button>
      <div className="rpl-new-fire-actions">
        <button type="button" className="rpl-button rpl-button--primary" onClick={onOpen}>{t('Open incident')}</button>
        {onGo && <button type="button" className="rpl-button rpl-button--secondary" onClick={onGo}>{t('Go there')}</button>}
        {ringing && <button type="button" className="rpl-button rpl-button--secondary" onClick={onStop}>{t('Stop the sound')}</button>}
      </div>
      {more > 0 && (
        <p className="rpl-new-fire-more">
          <span>{more === 1 ? t('{count} more new fire', { count: more }) : t('{count} more new fires', { count: more })}</span>
          <button type="button" className="rpl-text-button" onClick={onNext}>{t('Next')}</button>
        </p>
      )}
    </aside>
  );
}
