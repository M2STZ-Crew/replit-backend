import { Fragment } from 'react';

import { t } from '../../i18n/i18n.jsx';
import { clockSeconds } from '../../lib/requests.js';
import Icon from '../ui/Icon.jsx';
import Mark from '../ui/Mark.jsx';

/* What the Requests list and its two detail pages share (REPLIT (MAIN) 10 ·
 * A41, A42, A46): what was asked, what happened to it, and an answer. */

/// A heading that types an arrow, "From → To", with the arrow drawn.
export function Arrowed({ children }) {
  return children.split('→').map((part, i) => (
    <Fragment key={part}>{i > 0 && <Mark name="arrow" />}{part}</Fragment>
  ));
}

/// Who asked, and who was asked (lib/requests.js fromTo): an arrow to see, and
/// words for whoever hears it.
export function Parties({ from, to, said }) {
  return (
    <>
      {from}{' '}
      <span aria-hidden="true"><Mark name="arrow" />{' '}{to}</span>
      <span className="web-sr-only">{said}</span>
    </>
  );
}

/// `rows`: [label, value] pairs; one without a value is left out.
export function Facts({ rows }) {
  return (
    <dl className="rpl-facts rpl-facts--wide">
      {rows.filter(([, value]) => value).map(([label, value]) => (
        <div className="rpl-fact" key={label}><dt>{label}</dt><dd>{value}</dd></div>
      ))}
    </dl>
  );
}

/// `items`: [{ at, title, sub?, tone }], oldest first.
export function History({ items }) {
  return (
    <>
      <h3 className="rpl-decision-title rpl-request-history">{t('History')}</h3>
      <ol className="rpl-timeline">
        {items.map((item) => (
          <li key={`${item.title}-${item.at}`} className={`rpl-timeline-item is-${item.tone}`}>
            <span className="rpl-timeline-time">{clockSeconds(item.at)}</span>
            <span className="rpl-timeline-title">{item.title}</span>
            {item.sub && <span className="rpl-timeline-sub">{item.sub}</span>}
          </li>
        ))}
      </ol>
    </>
  );
}

/// An answer in its colour (lib/requests.js answerLine).
export function Answer({ tone, icon, text }) {
  return (
    <p className={`rpl-answer is-${tone}`}>
      <Icon name={icon} size={18} />
      <span>{text}</span>
    </p>
  );
}
