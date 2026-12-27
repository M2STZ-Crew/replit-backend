import { useCallback, useEffect, useState } from 'react';

import { api } from '../api/client.js';
import { agencyLabel, useAuth } from '../auth.jsx';
import CityDialog from '../components/CityDialog.jsx';
import { useConsole } from '../components/ConsoleShell.jsx';
import { EmptyState, PageHeader, StatePanel, StatusChip } from '../components/ui/index.js';
import { t } from '../i18n/i18n.jsx';

/* Organisation (REPLIT (MAIN) 10 · A47 875:7012): the signed-in Admin's own
 * organisation — its profile, how many Coordinators and Responders it has,
 * and its equipment. Its Admin says which city it is in (v1.12.69).
 *
 * The design's "Accepted by … on …", roster size from the affiliate request
 * and per-organisation alert sound are not stored with an organisation yet,
 * so those rows are not drawn. Every other accredited organisation is under
 * Affiliates. */

const DAY = new Intl.DateTimeFormat('en-PH', { timeZone: 'Asia/Manila', day: 'numeric', month: 'short', year: 'numeric' });

const EQUIPMENT = {
  available: { get label() { return t('Ready'); }, tone: 'ok' },
  in_use: { get label() { return t('Deployed'); }, tone: 'accent' },
  maintenance: { get label() { return t('Maintenance'); }, tone: 'warn' },
  out_of_service: { get label() { return t('Out of service'); }, tone: 'neutral' },
};

function words(s) {
  return s ? String(s).replace(/_/g, ' ').replace(/^\w/, (c) => c.toUpperCase()) : '—';
}

function Facts({ rows }) {
  return (
    <dl className="rpl-facts rpl-facts--wide">
      {rows.map(([t, v]) => (
        <div className="rpl-fact" key={t}><dt>{t}</dt><dd>{v}</dd></div>
      ))}
    </dl>
  );
}

export default function Organization({ onNavigate }) {
  const { user } = useAuth();
  const { org, console: access } = useConsole();
  const profile = org?.profile ?? null;
  const [people, setPeople] = useState([]);
  const [equipment, setEquipment] = useState([]);
  const [phase, setPhase] = useState('loading');
  const [error, setError] = useState(null);
  const [moving, setMoving] = useState(false);

  const load = useCallback(async () => {
    if (!profile) return;
    setPhase('loading');
    setError(null);
    try {
      const [p, e] = await Promise.all([api.orgPersonnel(profile.id), api.orgEquipment(profile.id)]);
      setPeople(Array.isArray(p) ? p : []);
      setEquipment(Array.isArray(e) ? e : []);
      setPhase('ready');
    } catch (err) {
      setError(err.message || t('The organization could not be loaded.'));
      setPhase('error');
    }
  }, [profile]);
  useEffect(() => { load(); }, [load]);

  // An organization whose profile hasn't been read is not an account
  // without one.
  if (!profile && org?.id && org.directory !== 'ready') {
    const waiting = org.directory === 'loading';
    return (
      <div className="rpl-page">
        <PageHeader
          eyebrow={org.agency
            ? t('Organization · {agencyLabel}', { agencyLabel: agencyLabel(org.agency) })
            : t('Organization')}
          title={org.name}
          // Holds the line "On the network since" will take.
          description={waiting ? '\u00a0' : null}
        />
        {waiting ? (
          <StatePanel kind="loading" skeleton="detail" rows={2} title={t('Loading the organization…')} busy />
        ) : (
          <StatePanel
            kind="error"
            title={t('The organization couldn’t load')}
            description={t('Check your connection, then try again.')}
            onRetry={org.reloadDirectory}
          />
        )}
      </div>
    );
  }

  if (!profile) {
    return (
      <div className="rpl-page">
        <PageHeader eyebrow={t('Organization')} title={t('Organization')} />
        <EmptyState icon="organization" title={t('No organization on this account')}>{t('Your Admin account isn’t attached to an organization. The organizations on the network are under Affiliates.')}</EmptyState>
      </div>
    );
  }

  const coordinators = people.filter((p) => p.role === 'sub_admin').length;
  const responders = people.filter((p) => p.role === 'response_team').length;
  const contact = [profile.contact_email, profile.contact_phone].filter(Boolean).join(' · ');
  const profileRows = [
    [t('Type'), agencyLabel(profile.agency_type)],
    [t('Admin'), [user?.full_name, user?.email].filter(Boolean).join(' · ') || '—'],
    ...(profile.city === undefined ? [] : [[t('City'), (
      <>
        {profile.is_central_hub ? t('All of Metro Manila') : profile.city ?? t('Not chosen yet')}
        {!profile.is_central_hub && access.permissions?.length > 0 && (
          <>
            {' · '}
            <button type="button" className="rpl-text-button rpl-text-button--inline" onClick={() => setMoving(true)}>
              {profile.city ? t('Change city') : t('Choose a city')}
            </button>
          </>
        )}
      </>
    )]]),
    [t('Address'), profile.address || t('Not on record')],
    [t('Contact'), contact || t('Not on record')],
    [t('Status'), profile.is_active ? t('Active') : t('Inactive')],
  ];

  return (
    <div className="rpl-page">
      <PageHeader
        eyebrow={t('Organization · {agencyLabel}', { agencyLabel: agencyLabel(profile.agency_type) })}
        title={profile.name}
        description={profile.created_at ? t('On the network since {date}.', { date: DAY.format(new Date(profile.created_at)) }) : null}
      />

      {phase === 'error' ? (
        <StatePanel kind="error" title={t('The organization couldn’t load')} description={error} onRetry={load} />
      ) : (
        <>
          <div className="rpl-incident-grid">
            <section className="rpl-panel" aria-labelledby="rpl-org-profile">
              <h2 className="rpl-decision-title" id="rpl-org-profile">{t('Profile')}</h2>
              <Facts rows={profileRows} />
              {profile.description && <p className="rpl-decision-body rpl-org-about">{profile.description}</p>}
            </section>

            <section className="rpl-panel rpl-decision" aria-labelledby="rpl-org-people" aria-busy={phase === 'loading' || undefined}>
              <h2 className="rpl-decision-title" id="rpl-org-people">{t('People')}</h2>
              <Facts rows={[
                [t('Coordinators'), phase === 'loading' ? '…' : String(coordinators)],
                [t('Responders'), phase === 'loading' ? '…' : String(responders)],
              ]} />
              <div className="rpl-alert rpl-alert--info">
                <span className="rpl-alert-mark" aria-hidden="true">i</span>
                <p className="rpl-alert-body">{t('You add Responders under Accounts. Your Coordinators can too, in the app.')}</p>
              </div>
              {onNavigate && (
                <button type="button" className="rpl-button rpl-button--secondary" onClick={() => onNavigate('accounts')}>{t('View accounts')}</button>
              )}
            </section>
          </div>

          <section className="rpl-board-section" aria-labelledby="rpl-org-equipment">
            <div className="rpl-section-head">
              <h2 className="rpl-section-title" id="rpl-org-equipment">{t('Equipment')}</h2>
              <span className="rpl-section-meta">{phase === 'ready' ? equipment.length : '…'}</span>
            </div>
            {phase === 'loading' ? (
              <StatePanel kind="loading" title={t('Loading equipment…')} busy />
            ) : equipment.length === 0 ? (
              <p className="rpl-empty-line">{t('No equipment on record.')}</p>
            ) : (
              <div className="web-table-wrap">
                <table className="web-table rpl-org-equipment">
                  <caption className="web-sr-only">{t('Equipment')}</caption>
                  <thead>
                    <tr>
                      <th scope="col">{t('Equipment')}</th>
                      <th scope="col">{t('Category')}</th>
                      <th scope="col">{t('Status')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {equipment.map((e) => (
                      <tr key={e.id} className="web-table-row">
                        <th scope="row"><span className="rpl-cell-title">{e.name}</span></th>
                        <td data-label={t('Category')}>
                          {words(e.category)}
                          {e.capacity_liters ? ` · ${Number(e.capacity_liters).toLocaleString()} L` : ''}
                        </td>
                        <td><StatusChip {...(EQUIPMENT[e.status] ?? { label: words(e.status), tone: 'neutral' })} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      )}
      <CityDialog
        open={moving}
        org={profile}
        onSaved={() => { setMoving(false); org.reloadDirectory(); }}
        onClose={() => setMoving(false)}
      />
    </div>
  );
}
