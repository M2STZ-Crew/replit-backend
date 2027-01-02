import { useCallback, useEffect, useMemo, useState } from 'react';

import { api } from '../api/client.js';
import { agencyLabel, useAuth } from '../auth.jsx';
import CreateCoordinatorDialog from '../components/accounts/CreateCoordinatorDialog.jsx';
import { ManageAccountDialog, PasswordLinkDialog, accountEyebrow } from '../components/accounts/ResponderDialogs.jsx';
import { useConsole } from '../components/ConsoleShell.jsx';
import Pager, { usePager } from '../components/ui/Pager.jsx';
import {
  ConfirmDialog, EmptyState, PageHeader, StatePanel, StatusChip, Tabs,
} from '../components/ui/index.js';
import { PERM, can, governsAll } from '../lib/access.js';
import { fireAt, fireName } from '../lib/place.js';
import { t } from '../i18n/i18n.jsx';
import SearchBox from '../components/ui/SearchBox.jsx';
import Mark from '../components/ui/Mark.jsx';

/* Accounts (REPLIT (MAIN) 10 · A48 875:7204, A49 875:7435, A49b 875:7722;
 * PRD v13 §4.6.4: Tier 1 creates Tier 2).
 *
 * An organisation's Admin manages its own Coordinators and Responders the
 * same way (22 Nov 2026: "admin can manage responders too"; 23 Nov 2026:
 * "make the account management in coordinator and responder the same"):
 * create, edit, send a password link, turn off and on, and see who is on a
 * fire. Dispatching stays with the Coordinators. A new account is emailed a
 * link to set its password. The system Admin and the central hub see every
 * organisation's, name the organisation when they create one, and move an
 * account within an agency. They look after the Admins too (v1.12.75): one who
 * left, or whose password was stolen, could only be stopped by suspending the
 * whole organisation. */

const DAY = new Intl.DateTimeFormat('en-PH', { timeZone: 'Asia/Manila', day: 'numeric', month: 'short', year: 'numeric' });
const SHORT = new Intl.DateTimeFormat('en-PH', { timeZone: 'Asia/Manila', day: 'numeric', month: 'short' });
// How often a tab asks again who is on a fire.
const REFRESH_MS = 30000;

// Each kind's calls and words: the same set, whichever tab.
const KIND = {
  sub_admin: {
    list: api.adminCoordinators,
    create: (who) => api.createCoordinator(who).then((r) => ({ ...r, made: r.coordinator })),
    save: api.updateCoordinator,
    link: api.coordinatorPasswordLink,
    off: api.deactivateCoordinator,
    on: api.reactivateCoordinator,
    get one() { return t('Coordinator'); },
    get many() { return t('Coordinators'); },
    get add() { return t('Create Coordinator'); },
    get nobody() { return t('No Coordinators yet'); },
    created: (who) => t('Coordinator account created: {name} signs in as {address}', who),
  },
  response_team: {
    list: api.adminResponders,
    create: (who) => api.createResponder(who).then((r) => ({ ...r, made: r.responder })),
    save: api.updateResponder,
    link: api.responderPasswordLink,
    off: api.deactivateResponder,
    on: api.reactivateResponder,
    get one() { return t('Responder'); },
    get many() { return t('Responders'); },
    get add() { return t('Create Responder'); },
    get nobody() { return t('No Responders yet'); },
    created: (who) => t('Responder account created: {name} signs in as {address}', who),
  },
  admin: {
    list: api.adminAdmins,
    create: (who) => api.createAdmin(who).then((r) => ({ ...r, made: r.admin })),
    save: api.updateAdmin,
    link: api.adminPasswordLink,
    off: api.deactivateAdmin,
    on: api.reactivateAdmin,
    get one() { return t('Admin'); },
    get many() { return t('Admins'); },
    get add() { return t('Create Admin'); },
    get nobody() { return t('No Admins yet'); },
    created: (who) => t('Admin account created: {name} signs in as {address}', who),
  },
};
const asRows = (role, list) => (list ?? []).map((p) => ({
  ...p, role, org: p.organization_name, orgId: p.organization_id,
}));

/* Why a new incident would not ring for them, on any phone (server v1.12.74).
 * None of the first 19 coordinators and responders had one signed in, and no
 * page said so. */
const UNHEARD = {
  get none() { return t('No phone'); },
  get quiet() { return t('Alerts off'); },
};
const hearsNothing = (p) => p.is_active !== false && p.phone in UNHEARD;

function initials(name) {
  const parts = (name || '?').trim().split(/\s+/).filter(Boolean);
  return ((parts[0]?.[0] ?? '') + (parts[1]?.[0] ?? '')).toUpperCase() || '?';
}

function created(p, myName) {
  const by = p.created_by_name ? (p.created_by_name === myName ? t('By you') : t('By {created_by_name}', { created_by_name: p.created_by_name })) : null;
  const on = p.created_at ? DAY.format(new Date(p.created_at)) : null;
  const off = !p.is_active && p.deactivated_at ? t('turned off {date}', { date: SHORT.format(new Date(p.deactivated_at)) }) : null;
  return [by, on, off].filter(Boolean).join(' · ') || '—';
}

export default function Accounts({ onOpenIncident }) {
  const { org, console: access } = useConsole();
  const { user } = useAuth();
  // The system Admin and the central hub manage every organisation's.
  const everyOrg = governsAll(access);
  const manages = can(access, PERM.CREATE_COORDINATORS) && (everyOrg || Boolean(org?.id));
  const managesResponders = can(access, PERM.MANAGE_RESPONDERS) && (everyOrg || Boolean(org?.id));
  const managesAdmins = everyOrg && can(access, PERM.MANAGE_ADMINS);

  const [people, setPeople] = useState([]);
  const [orgs, setOrgs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [tab, setTab] = useState('sub_admin');
  const [query, setQuery] = useState('');
  // Which account is being created: one of KIND.
  const [creating, setCreating] = useState(null);
  const [turningOff, setTurningOff] = useState(null);
  const [editing, setEditing] = useState(null);
  const [linking, setLinking] = useState(null);
  const [notice, setNotice] = useState(null);
  const [warning, setWarning] = useState(null);
  const [failed, setFailed] = useState(null);

  useEffect(() => {
    if (!notice) return undefined;
    const t = setTimeout(() => setNotice(null), 6000);
    return () => clearTimeout(t);
  }, [notice]);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      // Each kind this Admin manages, with its fire; one it only looks at
      // comes from its organization's roster.
      const lists = {
        sub_admin: manages,
        response_team: managesResponders,
        ...(managesAdmins ? { admin: true } : {}),
      };
      const [orgList, roster, ...managed] = await Promise.all([
        everyOrg ? api.organizations() : null,
        (!manages || !managesResponders) && org?.id ? api.orgPersonnel(org.id) : null,
        ...Object.entries(lists).map(async ([role, mine]) => (mine ? asRows(role, await KIND[role].list()) : [])),
      ]);
      setOrgs(orgList ?? []);
      const looked = (roster ?? [])
        .filter((p) => p.role in lists && !lists[p.role])
        .map((p) => ({ ...p, org: org.name, orgId: org.id }));
      setPeople([...managed.flat(), ...looked]);
    } catch (e) {
      setError(e.message || t('The accounts could not be loaded.'));
    } finally {
      setLoading(false);
    }
  }, [everyOrg, manages, managesResponders, managesAdmins, org?.id, org?.name]);
  useEffect(() => { load(); }, [load]);

  const actsHere = { sub_admin: manages, response_team: managesResponders, admin: managesAdmins }[tab];

  // Who is on a fire changes while the tab is open.
  useEffect(() => {
    if (!actsHere || loading) return undefined;
    let left = false;
    const timer = setInterval(async () => {
      if (document.visibilityState === 'hidden') return;
      try {
        const fresh = asRows(tab, await KIND[tab].list());
        if (!left) setPeople((all) => all.filter((p) => p.role !== tab).concat(fresh));
      } catch {
        // The next refresh asks again; the list on screen stays.
      }
    }, REFRESH_MS);
    return () => { left = true; clearInterval(timer); };
  }, [tab, actsHere, loading]);

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    return people
      .filter((p) => p.role === tab)
      .filter((p) => !q || [p.full_name, p.email, p.title, p.org, p.mobile, p.responding_to].filter(Boolean)
        .some((v) => String(v).toLowerCase().includes(q)));
  }, [people, tab, query]);
  const counts = useMemo(
    () => Object.fromEntries(Object.keys(KIND).map((role) => [role, people.filter((p) => p.role === role).length])),
    [people],
  );
  const inUse = people.filter((p) => p.role === tab && p.is_active !== false);
  const unheard = inUse.filter(hearsNothing).length;
  const { shown, pager } = usePager(rows, { key: 'accounts', reset: [tab, query] });

  async function create(who) {
    const result = await KIND[creating].create(who);
    setCreating(null);
    setTab(creating);
    setNotice(KIND[creating].created({
      name: result.made?.full_name ?? `${who.firstName} ${who.lastName}`,
      address: result.made?.email ?? '—',
    }));
    setWarning(result.invite_email_sent ? null : (result.detail || t('The email with their password link was not sent.')));
    await load();
  }

  async function turnOff(person) {
    await KIND[person.role].off(person.id);
    setTurningOff(null);
    setNotice(t('{full_name}’s account is turned off', { full_name: person.full_name || person.email }));
    await load();
  }

  async function turnOn(person) {
    setFailed(null);
    try {
      await KIND[person.role].on(person.id);
      setNotice(t('{full_name}’s account is turned on', { full_name: person.full_name || person.email }));
      await load();
    } catch (e) {
      setFailed(e.message || t('The account could not be turned on.'));
    }
  }

  async function saveEdit(person, changes) {
    const saved = await KIND[person.role].save(person.id, changes);
    setEditing(null);
    setNotice(changes.organization_id
      ? t('{name} moved to {org}', { name: saved.full_name ?? person.email, org: saved.organization_name ?? '—' })
      : t('{name}’s account is saved', { name: saved.full_name ?? person.email }));
    await load();
  }

  async function sendLink(person, personalEmail) {
    const { sent_to: address } = await KIND[person.role].link(person.id, personalEmail);
    setLinking(null);
    setNotice(t('Password link sent to {address}', { address }));
    await load();
  }

  const coordinators = tab === 'sub_admin';
  const admins = tab === 'admin';
  const kind = KIND[tab];
  const myName = user?.full_name ?? null;

  if (!everyOrg && !org?.id) {
    return (
      <div className="rpl-page">
        <PageHeader eyebrow={t('Organization')} title={t('Accounts')} />
        <EmptyState icon="accounts" title={t('No organization on this account')}>{t('Your Admin account isn’t attached to an organization, so there are no accounts to manage here.')}</EmptyState>
      </div>
    );
  }

  return (
    <div className="rpl-page">
      <PageHeader
        eyebrow={org?.name ?? t('Organization')}
        title={t('Accounts')}
        description={managesResponders
          ? (managesAdmins
            ? t('Coordinators, Responders and Admins of every organization.')
            : everyOrg
              ? t('Coordinators and Responders of every organization.')
              : t('Your organization’s Coordinators and Responders.'))
          : t('Responder accounts are created by Coordinators.')}
        actions={actsHere && (
          <button type="button" className="rpl-button rpl-button--primary" onClick={() => setCreating(tab)}>{kind.add}</button>
        )}
      />

      {warning && (
        <div className="rpl-alert rpl-alert--warn" role="status">
          <span className="rpl-alert-mark" aria-hidden="true">!</span>
          <div className="rpl-alert-text">
            <p className="rpl-alert-title">{t('The account is ready, but its email didn’t go out')}</p>
            <p className="rpl-alert-body">{warning}</p>
            <button type="button" className="rpl-text-button" onClick={() => setWarning(null)}>{t('Dismiss')}</button>
          </div>
        </div>
      )}

      {failed && (
        <div className="rpl-alert rpl-alert--danger" role="alert">
          <span className="rpl-alert-mark" aria-hidden="true">!</span>
          <div className="rpl-alert-text">
            <p className="rpl-alert-title">{t('The account is still off')}</p>
            <p className="rpl-alert-body">{failed}</p>
            <button type="button" className="rpl-text-button" onClick={() => setFailed(null)}>{t('Dismiss')}</button>
          </div>
        </div>
      )}

      <div className="rpl-toolbar">
        <Tabs
          label={t('Accounts')}
          at={tab}
          onPick={setTab}
          tabs={[
            { key: 'sub_admin', label: t('Coordinators') },
            { key: 'response_team', label: managesResponders ? t('Responders') : t('Responders · view only') },
            ...(managesAdmins ? [{ key: 'admin', label: t('Admins') }] : []),
          ].map((one) => ({ ...one, badge: !loading && <span className="rpl-tab-count">{counts[one.key]}</span> }))}
        />
        <SearchBox label={t('Search accounts')} placeholder={t('Search names, emails and titles')} value={query} onChange={setQuery} />
      </div>

      {loading ? (
        <StatePanel kind="loading" title={t('Loading accounts…')} />
      ) : error ? (
        <StatePanel kind="error" title={t('The accounts couldn’t load')} description={error} onRetry={load} />
      ) : counts[tab] === 0 ? (
        <EmptyState icon="accounts" title={kind.nobody}>
          {coordinators || admins
            ? (actsHere ? t('Create the first one: they get an email with a link to set their password.') : t('A Coordinator account is created when an affiliate application is accepted.'))
            : managesResponders
              ? t('Create the first one here, or their Coordinator can on the mobile app.')
              : t('Coordinators create Responder accounts for their team on the mobile app.')}
        </EmptyState>
      ) : (
        <>
          {unheard > 0 && (
            <div className="rpl-alert rpl-alert--warn">
              <span className="rpl-alert-mark" aria-hidden="true">!</span>
              <div className="rpl-alert-text">
                <p className="rpl-alert-title">{t('{count} of {total} would not hear a new incident', { count: unheard, total: inUse.length })}</p>
                <p className="rpl-alert-body">{t('They have no phone signed in to RepLiT, or its alerts are off.')}</p>
              </div>
            </div>
          )}
          <div className="web-table-wrap">
            <table className="web-table">
              <caption className="web-sr-only">{kind.many}</caption>
              <thead>
                <tr>
                  <th scope="col">{kind.one}</th>
                  {everyOrg && <th scope="col">{t('Organization')}</th>}
                  <th scope="col">{admins ? t('Mobile') : t('Title and mobile')}</th>
                  <th scope="col">{t('Status')}</th>
                  <th scope="col">{t('Created')}</th>
                  {actsHere && <th scope="col"><span className="web-sr-only">{t('Actions')}</span></th>}
                </tr>
              </thead>
              <tbody>
                {shown.map((p) => (
                  <tr key={p.id} className={`web-table-row${p.is_active === false ? ' is-disabled' : ''}`}>
                    <th scope="row">
                      <span className="rpl-cell-resource">
                        <span className="rpl-avatar" aria-hidden="true">{initials(p.full_name)}</span>
                        <span className="rpl-cell-text">
                          <span className="rpl-cell-title">{p.full_name || t('Unnamed account')}</span>
                          <span className="rpl-cell-meta">{p.email || (p.agency_type ? agencyLabel(p.agency_type) : '—')}</span>
                        </span>
                      </span>
                    </th>
                    {everyOrg && <td data-label={t('Organization')}>{p.org || t('No organization')}</td>}
                    {admins ? (
                      <td data-label={t('Mobile')}>{p.mobile || '—'}</td>
                    ) : (
                      <td data-label={t('Title and mobile')}>
                        <span className="rpl-account-detail">
                          <span>{p.title || '—'}</span>
                          {p.mobile && <span className="rpl-cell-meta">{p.mobile}</span>}
                        </span>
                      </td>
                    )}
                    <td>
                      <span className="rpl-account-detail">
                        <StatusChip
                          label={p.is_active === false ? t('Disabled') : p.responding ? t('On a fire') : t('Active')}
                          tone={p.is_active === false ? 'neutral' : p.responding ? 'danger' : 'ok'}
                        />
                        {hearsNothing(p) && <StatusChip label={UNHEARD[p.phone]} tone="warn" />}
                        {p.responding && p.responding_area_id && onOpenIncident && (
                          <button type="button" className="rpl-text-button rpl-account-fire" onClick={() => onOpenIncident(p.responding_area_id)}>
                            {fireName(p.responding_to) || t('Open the incident')}
                          </button>
                        )}
                      </span>
                    </td>
                    <td className="rpl-cell-quiet" data-label={t('Created')}>{created(p, myName)}</td>
                    {actsHere && (
                      <td className="web-table-action-cell">
                        <span className="rpl-account-actions">
                          <button type="button" className="web-table-row-action" onClick={() => setEditing(p)}>{t('Manage')}<span className="web-sr-only">{t(' {name}’s account', { name: p.full_name || p.email })}</span>
                          </button>
                        </span>
                      </td>
                    )}
                  </tr>
                ))}
                {rows.length === 0 && (
                  <tr><td className="web-table-empty" colSpan={6}>{t('Nobody matches “{query}”.', { query })}</td></tr>
                )}
              </tbody>
            </table>
          </div>
          <Pager {...pager} />
        </>
      )}

      {notice && (
        <div className="rpl-toast" role="status">
          <Mark name="check" />
          {notice}
        </div>
      )}

      <CreateCoordinatorDialog
        open={Boolean(creating)}
        role={creating ?? undefined}
        organization={org?.name ?? t('your organization')}
        organizations={everyOrg ? orgs.filter((o) => o.is_active) : null}
        onCreate={create}
        onClose={() => setCreating(null)}
      />
      <ManageAccountDialog
        person={editing}
        own={Boolean(editing) && editing.id === user?.id}
        organizations={everyOrg ? orgs : null}
        onSave={saveEdit}
        onLink={(person) => { setEditing(null); setLinking(person); }}
        onTurnOff={(person) => { setEditing(null); setTurningOff(person); }}
        onTurnOn={(person) => { setEditing(null); turnOn(person); }}
        onClose={() => setEditing(null)}
      />
      <PasswordLinkDialog person={linking} onSend={sendLink} onClose={() => setLinking(null)} />

      <ConfirmDialog
        open={Boolean(turningOff)}
        eyebrow={accountEyebrow(turningOff)}
        title={turningOff ? t('Turn off {full_name}’s account?', { full_name: turningOff.full_name || turningOff.email }) : ''}
        description={turningOff?.role === 'admin'
          ? t('They’re signed out at once and can’t sign in until you turn it back on. Their history stays.')
          : turningOff?.responding
            ? t('They’re responding to {fire} now and will be taken off it. They can’t sign in until you turn it back on. Their history stays.', { fire: fireAt(turningOff.responding_to) })
            : t('They can’t sign in until you turn it back on. Their history stays, and any response they’re on is released.')}
        confirmLabel={t('Turn off')}
        destructive
        onClose={() => setTurningOff(null)}
        onConfirm={() => turnOff(turningOff)}
      />
    </div>
  );
}
