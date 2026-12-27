import { useEffect } from 'react';

import { t } from '../i18n/i18n.jsx';
import { fireName } from '../lib/place.js';
import { useLiveFeed } from '../live/LiveFeed.jsx';
import Mark from './ui/Mark.jsx';

/* How an incident of this Admin's ended, on whatever page they are (v1.12.65):
 * it goes from the lists and the map at that moment, and said nothing. Not for
 * the one whose page is open, which shows it (live/LiveFeed.jsx), nor for one
 * that joined another: that one is still there. No sound: the console's are
 * for a new incident and an escalation. */

const SHOWN_MS = 8000;

const WORDS = {
  get fire_out() { return t('Fire out'); },
  get post_incident_report() { return t('Fire out'); },
  get closed() { return t('Closed'); },
  get rejected() { return t('Rejected'); },
  get declined() { return t('Declined'); },
};

export default function EndedToast({ onOpen }) {
  const { ended, dropEnded } = useLiveFeed();
  const inc = ended[0];
  const word = inc && WORDS[inc.status];

  useEffect(() => {
    if (!inc) return undefined;
    if (!word) {
      dropEnded();
      return undefined;
    }
    const timer = setTimeout(dropEnded, SHOWN_MS);
    return () => clearTimeout(timer);
  }, [inc, word, dropEnded]);

  if (!word) return null;
  const isOut = !['rejected', 'declined'].includes(inc.status);
  return (
    <div key={inc.id} className={`rpl-toast rpl-toast--ended${isOut ? '' : ' is-info'}`} role="status">
      {isOut ? <Mark name="check" /> : <span className="rpl-alert-mark" aria-hidden="true">i</span>}
      <span>{t('{how}: {fire}', { how: word, fire: fireName(inc.designation) })}</span>
      <button type="button" className="rpl-text-button" onClick={() => { dropEnded(); onOpen(inc.id); }}>{t('Open')}</button>
    </div>
  );
}
