import { Fragment } from 'react';

import { t } from '../../i18n/i18n.jsx';
import { Mark } from '../ui/index.js';

/* What a record says. A water level that went down reads "80% → 20%", and the
 * console's Inter has no arrow, so it is drawn (ui/Mark.jsx). */
export default function Said({ text }) {
  return String(text).split('→').map((piece, i) => (
    <Fragment key={i}>
      {i > 0 && (<><span className="web-sr-only">{t('to')}</span><Mark name="arrow" /></>)}
      {piece}
    </Fragment>
  ));
}
