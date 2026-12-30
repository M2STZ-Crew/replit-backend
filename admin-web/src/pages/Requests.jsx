import { useCallback, useEffect, useMemo, useState } from 'react';

import { api } from '../api/client.js';
import { useAuth } from '../auth.jsx';
import { useConsole } from '../components/ConsoleShell.jsx';
import AlarmDetail from '../components/requests/AlarmDetail.jsx';
import AlarmEscalationDialog from '../components/requests/AlarmEscalationDialog.jsx';
import HelpDetail from '../components/requests/HelpDetail.jsx';
import NewRequestDialog from '../components/requests/NewRequestDialog.jsx';
import { Answer, Arrowed, Parties } from '../components/requests/parts.jsx';
import {
  EmptyState, Icon, Mark, PageHeader, Pager, SearchBox, Select, StatePanel, StatusChip, Tabs, usePager,
} from '../components/ui/index.js';
import { t } from '../i18n/i18n.jsx';
import { PERM, askBlocked, can, concerns, governsAll, mayWithdraw } from '../lib/access.js';
import { fireAt, fireName } from '../lib/place.js';
import {
  askable, asksOthers, dayOrClock, decidesAlarms, fromTo, itemIcon, itemTitle, requestItems,
  requestPlace, sentCard, statusChip, urgencyOf,
} from '../lib/requests.js';
import { alarmLabel, statusOf } from '../lib/status.js';
import { useLiveFeed } from '../live/LiveFeed.jsx';
import { useLiveEvents } from '../live/socket.js';

/* Alarm Escalations (REPLIT (MAIN) 10 · A40 873:5264, A40b 1613:31832, A42
 * 873:5786, and the Inbox behind A44 874:6104): every request for help on a
 * fire.
 *
 *  - An alarm escalation, raised on scene by a Fire Volunteer or BFP
 *    Coordinator or a Fire Volunteer responder, or here by a Fire Volunteer
 *    organisation's Admin (A45); decided by BFP: a BFP Coordinator on the
 *    mobile app, or the BFP Admin here (PRD v14 §3.4).
 *  - Water, equipment or backup, asked on scene of the organisation's own
 *    Admins (server v1.12.56), or by one organisation of another's (v1.12.57).
 *
 * Inbox holds what was asked of this Admin, Sent what its organisation asked
 * of others, with their answers as cards, and History every settled one. An
 * answered request stays in its folder for two days, but an alarm escalation
 * leaves the Inbox once BFP answers it. A request nobody answered moves to
 * History when its incident ends.
 *
 * The host supplies readRequests({ status }) -> Promise<AlarmRequest[]>;
 * readFieldRequests() -> Promise<FieldRequest[]> reads the server unless a
 * preview supplies it. `focusKey` opens one request, "field:<id>" or
 * "alarm:<id>", from another page. */

const EVERY_STATUS = ['sent', 'acknowledged', 'accepted', 'declined', 'done', 'cancelled'];
const readHelpRequests = () => api.fieldRequests(EVERY_STATUS);

// Beside the live messages: an answer still arrives if the connection drops.
const REREAD_MS = 30_000;

const TYPES = {
  all: { get label() { return t('All types'); } },
  water: { get label() { return t('Water'); } },
  equipment: { get label() { return t('Equipment'); } },
  backup: { get label() { return t('Backup'); } },
  alarm: { get label() { return t('Alarm escalation'); } },
};

export default function Requests({
  readRequests, readFieldRequests = readHelpRequests, onOpenIncident, focusKey = null,
}) {
  const { org, console: access, organizations } = useConsole();
  const me = useAuth()?.user ?? null;
  // The live feed names each request's incident as it stands; without it (an
  // isolated preview) the rows say only what the request itself does.
  const feed = useLiveFeed();
  const incidents = feed?.incidents ?? [];
  const [lists, setLists] = useState(null);
  const [error, setError] = useState(null);
  const [reading, setReading] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);
  const [tab, setTab] = useState('inbox');
  const [type, setType] = useState('all');
  const [status, setStatus] = useState('all');
  const [query, setQuery] = useState('');
  const [selectedKey, setSelectedKey] = useState(focusKey);
  const [notice, setNotice] = useState(null);
  // What is being asked: { kind?, … } opens the form, 'alarm' BFP's own.
  const [asking, setAsking] = useState(null);

  const refresh = useCallback(() => setRefreshKey((k) => k + 1), []);
  useLiveEvents(refresh);
  useEffect(() => {
    const timer = setInterval(() => { if (!document.hidden) refresh(); }, REREAD_MS);
    return () => clearInterval(timer);
  }, [refresh]);

  // Read again quietly: what is on screen stays until the new list is here,
  // and through a read that fails. A list that can't be read never hides the
  // other, and never passes for an empty one.
  useEffect(() => {
    let alive = true;
    setReading(true);
    const read = (from) => Promise.resolve().then(from).then((rows) => {
      if (!Array.isArray(rows)) throw new Error(t('The requests could not be read. Try again.'));
      return rows;
    });
    Promise.allSettled([
      read(() => readRequests({ status: 'all' })),
      read(() => readFieldRequests()),
    ]).then(([alarms, fields]) => {
      if (!alive) return;
      const failed = [alarms, fields].filter((list) => list.status === 'rejected');
      setLists((was) => (failed.length === 2 && !was ? null : {
        alarms: alarms.value ?? was?.alarms ?? [],
        fields: fields.value ?? was?.fields ?? [],
      }));
      setError(failed.length ? failed[0].reason?.message || t('The requests could not be loaded.') : null);
      setReading(false);
    });
    return () => { alive = false; };
  }, [readRequests, readFieldRequests, refreshKey]);

  useEffect(() => {
    if (!notice) return undefined;
    const timer = setTimeout(() => setNotice(null), 6000);
    return () => clearTimeout(timer);
  }, [notice]);

  const areaById = useMemo(() => new Map(incidents.map((i) => [i.id, i])), [incidents]);
  // Where help can be asked for: live incidents routed to this Admin that
  // someone has acknowledged.
  const live = useMemo(
    () => incidents.filter((i) => ['verified', 'en_route', 'arrived'].includes(i.status) && concerns(access, i)),
    [incidents, access],
  );
  // Those BFP can be asked to raise: this organisation is going, or it is the
  // central hub, and somebody has said what is burning (v1.12.70).
  const raisable = useMemo(() => live.filter((i) => !askBlocked(access, i)), [live, access]);
  const others = useMemo(() => askable(organizations, access), [organizations, access]);
  const items = useMemo(() => (lists ? requestItems(access, me, lists) : []), [access, me, lists]);

  const sends = asksOthers(access);
  const folders = [
    {
      key: 'inbox',
      label: t('Inbox'),
      holds: (i) => !i.sent && (i.open || (i.type === 'field' && i.recent)),
      caption: t('Requests waiting, and those answered in the last two days'),
      empty: t('Nothing waiting'),
      emptyHint: t('Requests for water, equipment, backup or a higher alarm appear here.'),
    },
    sends && {
      key: 'sent',
      label: t('Sent'),
      holds: (i) => i.sent && (i.open || i.recent),
      caption: t('What your organization asked of others'),
      empty: t('Nothing sent'),
      emptyHint: t('What you ask of another organization appears here, with its answer.'),
    },
    {
      key: 'history',
      label: t('History'),
      holds: (i) => !i.open,
      caption: t('Answered requests'),
      empty: t('No answered requests yet'),
      emptyHint: t('Answered and cancelled requests appear here.'),
    },
  ].filter(Boolean);
  const folder = folders.find((f) => f.key === tab) ?? folders[0];
  const waiting = items.filter((i) => i.waiting).length;

  const inFolder = useMemo(() => items.filter(folder.holds), [items, folder.key]); // eslint-disable-line react-hooks/exhaustive-deps
  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    return inFolder
      .filter((i) => (type === 'all' || i.kind === type) && (status === 'all' || statusChip(i).label === status))
      .filter((i) => !q || [
        itemTitle(i), requestPlace(i.r), i.r.requested_by_name, i.r.organization_name, i.r.to_organization_name,
        i.r.requested_by_organization_name, i.r.equipment, i.r.justification,
      ].some((v) => v != null && String(v).toLowerCase().includes(q)));
  }, [inFolder, type, status, query]);
  const { shown: visible, pager } = usePager(shown, { key: 'requests', reset: [folder.key, type, status, query] });
  const open = (key) => { setTab(key); setType('all'); setStatus('all'); setQuery(''); };
  // Alarm escalations alone have no urgency, and their rows are called
  // escalations (A40); beside other requests each is urgent (A42).
  const mixed = inFolder.some((i) => i.type === 'field');
  // Sent holds two days' worth, which needs no search (A42).
  const searches = folder.key !== 'sent';
  const answers = folder.key === 'sent'
    ? shown.filter((i) => !['sent', 'pending'].includes(i.r.status) && i.r.status !== 'cancelled').slice(0, 3)
    : [];

  const toast = notice && (
    <div className="rpl-toast" role="status">
      <Mark name="check" />
      {notice}
    </div>
  );

  // The two forms open over the list and over one request.
  const passing = asking?.passesOn ? items.find((i) => i.key === `field:${asking.passesOn}`)?.r : null;
  const forms = (
    <>
      <NewRequestDialog
        open={Boolean(asking) && asking !== 'alarm'}
        start={asking}
        areas={passing ? [{ id: passing.area_id, designation: passing.area_designation }] : live}
        organizations={others}
        onAskBfp={!asking?.passesOn && can(access, PERM.REQUEST_ALARM) ? () => setAsking('alarm') : null}
        bfpNotYet={raisable.length ? null : governsAll(access)
          ? t('Only once a fire’s type is known')
          : t('Only for a fire you are going to, once its type is known')}
        onClose={() => setAsking(null)}
        onSend={async (request) => {
          const sent = await api.askOrganizations(request);
          setAsking(null);
          setNotice(sent.length === 1
            ? t('Asked {organization}.', { organization: sent[0].to_organization_name })
            : t('Asked {count} organizations.', { count: sent.length }));
          if (!request.passesOn) open('sent');
          refresh();
        }}
      />
      <AlarmEscalationDialog
        open={asking === 'alarm'}
        areas={raisable}
        bfpName="BFP"
        onClose={() => setAsking(null)}
        onSend={async ({ areaId, level, justification }) => {
          await api.alarmRequestCreate({ areaId, level, justification });
          setAsking(null);
          setNotice(t('Asked BFP for {level} for {fire}', { level: alarmLabel(level), fire: fireAt(areaById.get(areaId)?.designation) }));
          open('sent');
          refresh();
        }}
      />
    </>
  );

  const selected = items.find((i) => i.key === selectedKey) ?? null;
  // An escalation opened here needs no notice on top of the page.
  const opened = selected?.type === 'alarm' ? selected.key : null;
  const dismissAsk = feed?.dismissAsk;
  useEffect(() => { if (opened) dismissAsk?.(opened); }, [opened, dismissAsk]);
  if (selected?.type === 'field') {
    const { r } = selected;
    return (
      <>
        <HelpDetail
          key={r.id}
          request={r}
          onBack={() => setSelectedKey(null)}
          onOpenIncident={onOpenIncident}
          onAsk={() => setAsking({
            kind: r.kind,
            amount: r.amount,
            equipment: r.equipment,
            backupAgency: r.backup_agency,
            urgency: r.urgency,
            passesOn: r.id,
          })}
          onAnswered={(message) => { setNotice(message); refresh(); }}
        />
        {forms}
        {toast}
      </>
    );
  }
  if (selected) {
    const { r } = selected;
    return (
      <>
        <AlarmDetail
          key={r.id}
          request={r}
          area={areaById.get(r.area_id) ?? null}
          decides={can(access, PERM.DECIDE_ALARM)}
          withdraws={mayWithdraw(access, me, r)}
          orgName={org?.name ?? 'BFP'}
          onBack={() => setSelectedKey(null)}
          onOpenIncident={onOpenIncident}
          onDecided={(message) => { setNotice(message); refresh(); }}
          onDeleted={(message) => { setSelectedKey(null); setNotice(message); refresh(); }}
        />
        {toast}
      </>
    );
  }

  const search = searches && (
    <SearchBox label={t('Search requests')} placeholder={t('Search areas and names')} value={query} onChange={setQuery} />
  );

  return (
    <div className="rpl-page rpl-requests-page">
      <PageHeader
        eyebrow={org?.name ?? t('Alarm Escalations')}
        title={t('Alarm Escalations')}
        description={can(access, PERM.DECIDE_ALARM)
          ? t('Alarm escalations from the organizations on scene.')
          : t('From your Coordinators on scene and from other Admins.')}
        actions={(
          <>
            {/* The page follows the server by itself; BFP's keeps its Refresh (A40). */}
            {(decidesAlarms(access) || !sends) && (
              <button type="button" className="rpl-button rpl-button--secondary" onClick={refresh} disabled={reading}>{t('Refresh')}</button>
            )}
            {sends && (
              <button
                type="button"
                className="rpl-button rpl-button--primary"
                onClick={() => setAsking({})}
                disabled={live.length === 0}
                title={live.length === 0 ? t('No acknowledged incident is routed to you right now') : undefined}
              >{t('New request')}</button>
            )}
          </>
        )}
      />

      {toast}
      {forms}

      <div className="rpl-toolbar">
        <Tabs
          label={t('Alarm Escalations')}
          at={folder.key}
          onPick={open}
          tabs={folders.map(({ key, label }) => ({
            key,
            label,
            badge: key === 'inbox' && waiting > 0
              && <span className="web-count-badge" aria-label={t('{count} pending', { count: waiting })}>{waiting}</span>,
          }))}
        />
        {!mixed && search}
      </div>
      {mixed && searches && (
        <div className="rpl-filters">
          {search}
          <Select
            label={t('Type')}
            value={type}
            onChange={setType}
            options={Object.entries(TYPES).map(([key, { label }]) => ({ key, label }))}
          />
          <Select
            label={t('Status')}
            value={status}
            onChange={setStatus}
            options={[
              { key: 'all', label: t('All') },
              ...[...new Set(inFolder.map((i) => statusChip(i).label))].map((label) => ({ key: label, label })),
            ]}
          />
        </div>
      )}

      {error && inFolder.length > 0 && (
        <div className="rpl-alert rpl-alert--warn" role="status">
          <span className="rpl-alert-mark" aria-hidden="true">!</span>
          <p className="rpl-alert-body">{t('Some requests may be missing: the last check failed. Trying again.')}</p>
        </div>
      )}

      {!lists && !error ? (
        <StatePanel kind="loading" title={t('Loading requests…')} busy />
      ) : error && inFolder.length === 0 ? (
        <StatePanel kind="error" title={t('The requests couldn’t load')} description={error} onRetry={refresh} busy={reading} />
      ) : inFolder.length === 0 ? (
        <EmptyState icon="requests" title={folder.empty}>{folder.emptyHint}</EmptyState>
      ) : (
        <>
          <div className="web-table-wrap">
            <table className={`web-table rpl-requests${mixed ? ' is-mixed' : ''}`}>
              <caption className="web-sr-only">{folder.caption}</caption>
              <thead>
                <tr>
                  <th scope="col">{mixed ? t('Request') : t('Escalation')}</th>
                  <th scope="col"><Arrowed>{t('From → To')}</Arrowed></th>
                  {mixed && <th scope="col">{t('Urgency')}</th>}
                  <th scope="col">{t('Status')}</th>
                  <th scope="col">{folder.key === 'sent' ? t('Sent') : t('Received')}</th>
                  <th scope="col"><span className="web-sr-only">{t('Open')}</span></th>
                </tr>
              </thead>
              <tbody>
                {visible.map((item) => {
                  const { r } = item;
                  const area = areaById.get(r.area_id);
                  const now = area?.status ?? r.area_status;
                  const title = itemTitle(item);
                  const [from, to, said] = fromTo(access, me, item);
                  return (
                    <tr key={item.key} className={`web-table-row${item.waiting ? ' is-unread' : ''}`}>
                      <th scope="row">
                        <span className="rpl-cell-resource">
                          <span className="rpl-plate rpl-plate--request" aria-hidden="true"><Icon name={itemIcon(item)} /></span>
                          <span className="rpl-cell-text">
                            <span className="rpl-cell-title">{title}</span>
                            <span className="rpl-cell-meta">
                              {mixed
                                ? requestPlace(r)
                                : [fireName(r.area_designation) || t('Location not recorded'), now && statusOf(now).label].filter(Boolean).join(' · ')}
                            </span>
                          </span>
                        </span>
                      </th>
                      <td className="rpl-cell-strong"><Parties from={from} to={to} said={said} /></td>
                      {mixed && <td><StatusChip {...urgencyOf(item.type === 'alarm' ? 'high' : r.urgency)} /></td>}
                      <td><StatusChip {...statusChip(item)} /></td>
                      <td className="rpl-cell-quiet" data-label={folder.key === 'sent' ? t('Sent') : t('Received')}>{dayOrClock(r.created_at)}</td>
                      <td className="web-table-action-cell">
                        <button type="button" className="web-table-row-action" onClick={() => setSelectedKey(item.key)}>{t('Open')}<span className="web-sr-only">{' '}{title}{' · '}{requestPlace(r)}</span>
                        </button>
                      </td>
                    </tr>
                  );
                })}
                {shown.length === 0 && (
                  <tr>
                    <td className="web-table-empty" colSpan={mixed ? 6 : 5}>
                      {query.trim() ? t('Nothing matches “{query}”.', { query }) : t('Nothing like that here.')}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
          {(searches || shown.length > visible.length) && <Pager {...pager} />}
          {answers.length > 0 && (
            <ul className="rpl-sent-cards" aria-label={t('The latest answers')}>
              {answers.map((item) => {
                const card = sentCard(item);
                return (
                  <li key={item.key} className="rpl-sent-card">
                    <div className="rpl-sent-head">
                      <span className="rpl-plate rpl-plate--request" aria-hidden="true"><Icon name={card.icon} /></span>
                      <div className="rpl-sent-copy">
                        <p className="rpl-sent-eyebrow">{card.eyebrow}</p>
                        <p className="rpl-sent-title">{card.title}</p>
                        <p className="rpl-sent-meta">{card.meta}</p>
                      </div>
                    </div>
                    <p className="rpl-sent-line">{card.line}</p>
                    <Answer {...card.answer} />
                  </li>
                );
              })}
            </ul>
          )}
        </>
      )}
    </div>
  );
}
