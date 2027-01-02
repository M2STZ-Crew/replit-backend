import { useEffect, useState } from 'react';

import { api } from '../api/client.js';
import { dueIn, kept, unread } from '../lib/firstReport.js';

/* What came with a fire (lib/firstReport.js), for its alert and its card on the
 * live map. Both may ask for the same one, so what was read is kept here. */

const read = new Map();
const asking = new Map();

function ask(id, reports) {
  if (!asking.has(id)) {
    asking.set(id, api.incidentReports(id)
      .then((rows) => kept(Array.isArray(rows) ? rows : [], reports, read.get(id), Date.now()))
      .catch(() => unread(reports, read.get(id), Date.now()))
      .then((what) => { read.set(id, what); asking.delete(id); }));
  }
  return asking.get(id);
}

/// { report, words } of [fire], an incident as the live feed has it: the first
/// report with a photo and what was written, each null when there is none.
/// Null while it is being read.
export function useFirstReport(fire) {
  const [, heard] = useState(0);
  const id = fire?.id;
  const reports = fire?.report_count ?? 1;
  useEffect(() => {
    if (!id) return undefined;
    let left = false;
    let timer;
    async function look() {
      const wait = dueIn(read.get(id), reports, Date.now());
      if (wait > 0) {
        timer = setTimeout(look, wait);
        return;
      }
      await ask(id, reports);
      if (left) return;
      heard((n) => n + 1);
      look();
    }
    look();
    return () => { left = true; clearTimeout(timer); };
  }, [id, reports]);
  return read.get(id)?.what ?? null;
}
