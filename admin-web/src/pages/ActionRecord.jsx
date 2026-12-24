import { useCallback, useEffect, useMemo, useState } from 'react';

import { api } from '../api/client.js';
import AuditTimeline from '../components/audit/AuditTimeline.jsx';
import CorrectionDialog from '../components/audit/CorrectionDialog.jsx';
import { useConsole } from '../components/ConsoleShell.jsx';
import {
  EmptyState, Icon, Mark, PageHeader, Pager, Select, StatePanel, usePager,
} from '../components/ui/index.js';
import { t } from '../i18n/i18n.jsx';
import { addCorrection, readCiar, readReportedIncidents } from '../integrations/records.js';
import { actorOf, categoryOf, detailLines, labelOf, shortId, timeOf } from '../lib/audit.js';
import { fireName } from '../lib/place.js';
import SearchBox from '../components/ui/SearchBox.jsx';

/* Audit log (REPLIT (MAIN) 10 · A64 879:8852, A65 879:9123; Section 2.5 audit
 * trail): the append-only record of consequential actions.
 *
 * Each entry keeps the actor's role and agency as they were at the time, and
 * a staff member's name and organisation (a resident's name is never sent).
 * What a report or a CIAR says wrong is put right by a correction entry, which
 * changes neither (v1.12.57). An earlier design showed a hash-chained digest;
 * audit_logs has no hash or chain, so no such property is claimed.
 *
 * v1.12.47 (20 Nov 2026: "in the audit logs, make it per incident and put
 * some sorting to it (alphabethical and recent)"; answered "Grouped by
 * incident"): the entries are grouped by the incident they are about, each
 * group's timeline inside it, oldest first, as the incident unfolded. The
 * groups are sorted by their latest entry (Most recent) or by the fire's name
 * (A–Z), and paged like every list. Entries about no incident (accounts, map
 * layers, identity checks) are a group of their own, newest first. */

const LOADED = 500; // the most the server lists at once
const NOTICE_MS = 6000;

const OTHER = 'other';
const at = (iso) => new Date(iso).getTime();

/* The entries by incident: each group's entries oldest first (newest first
 * for the group about no incident), its latest time, and its name. */
function groupsOf(rows) {
  const byKey = new Map();
  for (const r of rows) {
    const key = r.area_id ?? OTHER;
    if (!byKey.has(key)) {
      byKey.set(key, {
        key,
        areaId: r.area_id ?? null,
        // IR-2026-00142, once a report was filed on it.
        reference: r.area_reference ?? null,
        name: r.area_id
          ? fireName(r.area_designation) || t('Incident {shortId}', { shortId: shortId(r.area_id) })
          : t('Not about an incident'),
        entries: [],
      });
    }
    byKey.get(key).entries.push(r);
  }
  return [...byKey.values()].map((g) => {
    const newestFirst = g.key === OTHER;
    const entries = [...g.entries].sort((a, b) => (newestFirst ? at(b.created_at) - at(a.created_at) : at(a.created_at) - at(b.created_at)));
    const latest = entries.reduce((m, r) => Math.max(m, at(r.created_at)), 0);
    const last = entries.find((r) => at(r.created_at) === latest);
    return { ...g, entries, newestFirst, latest, last };
  });
}

const SORTS = {
  recent: { get label() { return t('Most recent'); }, compare: (a, b) => b.latest - a.latest },
  az: {
    get label() { return t('A–Z'); },
    // By the fire's name; the group about no incident comes last.
    compare: (a, b) => (a.key === OTHER) - (b.key === OTHER)
      || a.name.localeCompare(b.name, 'en', { numeric: true, sensitivity: 'base' }),
  },
};

function Group({ group, matched, open, onToggle, onOpenIncident }) {
  const last = group.last;
  return (
    <section className={`rpl-panel rpl-audit-group${open ? ' is-open' : ''}`} aria-labelledby={`rpl-audit-head-${group.key}`}>
      <div className="rpl-audit-group-head">
        <button
          type="button"
          className="rpl-audit-toggle"
          onClick={onToggle}
          aria-expanded={open}
          aria-controls={`rpl-audit-${group.key}`}
          id={`rpl-audit-head-${group.key}`}
        >
          <span className="rpl-audit-chevron" aria-hidden="true"><Icon name="chevron-right" /></span>
          <span className="rpl-cell-text">
            <span className="rpl-cell-title">{group.name}</span>
            <span className="rpl-cell-meta">
              {group.reference && `${group.reference} · `}
              {matched.length === 1
                ? t('{count} entry · latest {when}', { count: matched.length, when: timeOf(last.created_at) })
                : t('{count} entries · latest {when}', { count: matched.length, when: timeOf(last.created_at) })}
              {' · '}
              {labelOf(last.action)}
            </span>
          </span>
        </button>
        {group.areaId && onOpenIncident && (
          <button type="button" className="web-table-row-action" onClick={() => onOpenIncident(group.areaId)}>
            {t('Open incident')}
            <span className="web-sr-only">{' '}{group.name}</span>
          </button>
        )}
      </div>
      {open && (
        <AuditTimeline
          id={`rpl-audit-${group.key}`}
          entries={matched}
          newestFirst={group.newestFirst}
          withTarget={group.key === OTHER}
        />
      )}
    </section>
  );
}

export default function ActionRecord({ onOpenIncident }) {
  const { org } = useConsole();
  const [rows, setRows] = useState([]);
  const [phase, setPhase] = useState('loading');
  const [error, setError] = useState(null);
  const [query, setQuery] = useState('');
  const [category, setCategory] = useState('all');
  const [sort, setSort] = useState('recent');
  const [opened, setOpened] = useState(() => new Set());
  const [correcting, setCorrecting] = useState(false);
  const [notice, setNotice] = useState(null);

  // `quiet` keeps what is listed on screen while it is read again.
  const load = useCallback(async ({ quiet = false } = {}) => {
    if (!quiet) setPhase('loading');
    setError(null);
    try {
      const list = await api.auditLogs({ limit: LOADED });
      setRows(Array.isArray(list) ? list : []);
      setPhase('ready');
    } catch (e) {
      if (quiet) return;
      setError(e.message || t('The audit log could not be loaded.'));
      setPhase('error');
    }
  }, []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (!notice) return undefined;
    const timer = setTimeout(() => setNotice(null), NOTICE_MS);
    return () => clearTimeout(timer);
  }, [notice]);

  const categories = useMemo(() => [...new Set(rows.map((r) => categoryOf(r.action)))].sort(), [rows]);
  const groups = useMemo(() => groupsOf(rows), [rows]);

  // Each group with the entries that match the search and the action filter;
  // a search that names the incident keeps all of its entries.
  const q = query.trim().toLowerCase();
  const matching = useMemo(() => groups
    .map((g) => {
      const named = q && [g.name, g.reference].some((v) => v?.toLowerCase().includes(q));
      const matched = g.entries.filter((r) => {
        if (category !== 'all' && categoryOf(r.action) !== category) return false;
        if (!q || named) return true;
        return [r.action, labelOf(r.action), actorOf(r), r.entity_type, ...detailLines(r)]
          .filter(Boolean)
          .some((v) => String(v).toLowerCase().includes(q));
      });
      return { group: g, matched };
    })
    .filter((m) => m.matched.length > 0)
    .sort((a, b) => SORTS[sort].compare(a.group, b.group)), [groups, q, category, sort]);

  const { shown, pager } = usePager(matching, { key: 'audit', reset: [q, category, sort] });

  // Groups open when clicked; while searching, every group with a match is
  // open until it is folded.
  const [folded, setFolded] = useState(() => new Set());
  useEffect(() => { setFolded(new Set()); }, [q]);
  const isOpen = (key) => (q ? !folded.has(key) : opened.has(key));
  const toggle = (key) => (q ? setFolded : setOpened)((prev) => {
    const next = new Set(prev);
    if (!next.delete(key)) next.add(key);
    return next;
  });

  return (
    <div className="rpl-page">
      <PageHeader
        eyebrow={org?.name ?? t('Records')}
        title={t('Audit log')}
        description={t('Append-only, grouped by incident. Each entry keeps the actor’s role and organization at the time.')}
        actions={(
          <>
            <button type="button" className="rpl-button rpl-button--secondary" onClick={() => load()} disabled={phase === 'loading'}>{t('Refresh')}</button>
            <button type="button" className="rpl-button rpl-button--secondary" onClick={() => setCorrecting(true)}>{t('Add correction')}</button>
          </>
        )}
      />

      <div className="rpl-filters">
        <SearchBox label={t('Search the audit log')} placeholder={t('Search actions, incidents, references')} value={query} onChange={setQuery} />
        <Select
          label={t('Action')}
          value={category}
          onChange={setCategory}
          options={[{ key: 'all', label: t('All actions') }, ...categories.map((c) => ({ key: c, label: c }))]}
        />
        <Select
          label={t('Sort')}
          value={sort}
          onChange={setSort}
          options={Object.entries(SORTS).map(([key, s]) => ({ key, label: s.label }))}
        />
      </div>

      {phase === 'loading' ? (
        <StatePanel kind="loading" title={t('Loading the audit log…')} busy />
      ) : phase === 'error' ? (
        <StatePanel kind="error" title={t('The audit log couldn’t load')} description={error} onRetry={() => load()} />
      ) : rows.length === 0 ? (
        <EmptyState icon="audit" title={t('Nothing recorded yet')}>{t('Entries appear as incidents are acknowledged, reports are filed and requests are decided.')}</EmptyState>
      ) : (
        <>
          <p className="rpl-table-foot">
            {rows.length === 1
              ? t('The latest entry, in 1 group.')
              : groups.length === 1
                ? t('The latest {count} entries, in 1 group.', { count: rows.length })
                : t('The latest {count} entries, in {groups} groups.', { count: rows.length, groups: groups.length })}
          </p>
          {matching.length === 0 ? (
            <p className="rpl-empty-line">{t('No entries match these filters.')}</p>
          ) : (
            <div className="rpl-audit-groups">
              {shown.map(({ group, matched }) => (
                <Group
                  key={group.key}
                  group={group}
                  matched={matched}
                  open={isOpen(group.key)}
                  onToggle={() => toggle(group.key)}
                  onOpenIncident={onOpenIncident}
                />
              ))}
            </div>
          )}
          <Pager {...pager} />
        </>
      )}

      <CorrectionDialog
        open={correcting}
        readIncidents={readReportedIncidents}
        readCiar={readCiar}
        addCorrection={addCorrection}
        onAdded={(areaId) => {
          setCorrecting(false);
          setNotice(t('Correction on record. The CIAR is unchanged.'));
          // Its incident comes up first, open, with the entry in it.
          setOpened((prev) => new Set(prev).add(areaId));
          load({ quiet: true });
        }}
        onClose={() => setCorrecting(false)}
      />
      {notice && <div className="rpl-toast" role="status"><Mark name="check" />{notice}</div>}
    </div>
  );
}
