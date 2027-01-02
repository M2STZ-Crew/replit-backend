import { useCallback, useEffect, useRef, useState } from 'react';

import { api } from '../api/client.js';
import { useServerPager } from '../components/ui/Pager.jsx';
import { t } from '../i18n/i18n.jsx';

const TYPED_MS = 300;

/* The closed incidents whose place says `query`, a page at a time (server
 * v1.12.75). The console listed the newest 200 and searched among those, so an
 * older one could not be found. Nothing is asked for while `on` is false; the
 * page that was read stays on screen until the next one is here. */
export function useClosedIncidents(on, { query, band }) {
  const wanted = query.trim();
  const [asked, setAsked] = useState(wanted);
  useEffect(() => {
    // A moment after typing stops.
    const timer = setTimeout(() => setAsked(wanted), TYPED_MS);
    return () => clearTimeout(timer);
  }, [wanted]);

  const [found, setFound] = useState(null);
  const [error, setError] = useState(null);
  const { limit, offset, pager } = useServerPager(found?.total, { key: 'incidents', reset: [asked, band] });

  const turn = useRef(0);
  const reload = useCallback(async ({ quiet = false } = {}) => {
    turn.current += 1;
    const mine = turn.current;
    if (!quiet) setError(null);
    try {
      const page = await api.closedIncidents({ query: asked, band, limit, offset });
      if (turn.current !== mine) return;
      setFound(page);
      setError(null);
    } catch (e) {
      // What was read stays when only a later check of it fails.
      if (turn.current === mine && !quiet) setError(e.message || t('The incidents could not be loaded.'));
    }
  }, [asked, band, limit, offset]);
  useEffect(() => { if (on) reload(); }, [on, reload]);

  return { rows: found?.items ?? [], bands: found?.bands ?? null, loaded: found != null, error, pager, reload };
}
