import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';

import { api } from '../api/client.js';
import { agencyAuthority, agencyLabel } from '../auth.jsx';
import CityDialog from './CityDialog.jsx';
import OrgStanding, { standingLabel } from './OrgStanding.jsx';
import Skeleton from './ui/Skeleton.jsx';
import StatusChip from './ui/StatusChip.jsx';
import { t } from '../i18n/i18n.jsx';
import { proofName } from '../lib/proof.js';

const ROLE = {
  get admin() { return t('Admin'); },
  get sub_admin() { return t('Coordinator'); },
  get response_team() { return t('Responder'); },
  get general_user() { return t('Member'); },
};

// The authority's tone, as chips have it: its own colour couldn't be read
// on the light ground.
const AUTHORITY_TONE = { responds: 'accent', acknowledges: 'info' };

const EQ_STATUS = {
  available: { get label() { return t('Ready'); }, tone: 'ok' },
  in_use: { get label() { return t('Deployed'); }, tone: 'accent' },
  maintenance: { get label() { return t('Maintenance'); }, tone: 'warn' },
  out_of_service: { get label() { return t('Out of service'); }, tone: 'neutral' },
};

const FOCUSABLE = 'button:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])';

function prettify(s) {
  if (!s) return '—';
  return String(s).split('_').map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(' ');
}

function initials(name) {
  const parts = (name || '?').trim().split(/\s+/).filter(Boolean);
  return ((parts[0]?.[0] ?? '') + (parts[1]?.[0] ?? '')).toUpperCase() || '?';
}

function day(iso) {
  return iso
    ? new Date(iso).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })
    : '—';
}

function stamp(iso) {
  return iso
    ? new Date(iso).toLocaleString(undefined, {
      day: 'numeric', month: 'short', year: 'numeric', hour: 'numeric', minute: '2-digit',
    })
    : '—';
}

function CloseIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor"
         strokeWidth="2.2" strokeLinecap="round">
      <path d="M6 6l12 12M18 6L6 18" />
    </svg>
  );
}

/// One label/value line. Empty values read as a dash, never a blank gap.
function Fact({ k, children }) {
  return (
    <div className="od-fact">
      <dt>{k}</dt>
      <dd>{children || '—'}</dd>
    </div>
  );
}

/* An accredited organisation, opened from the Affiliates table.
 *
 * Three sources make up the picture: the organisation row itself (from the
 * table), the affiliation application that created it, if there was one, and
 * the people and equipment registered to it now. Organisations made by a seed
 * script or by hand have no application, which the dialog says rather than
 * showing an empty section.
 *
 * It behaves as a dialog: focus moves in, Tab stays inside, Escape or the
 * backdrop closes it, and focus returns to the row that opened it. It renders
 * into <body> so the console's bottom bar cannot sit on top of it. */
export default function OrgDialog({
  org, application, glyph, color, onClose, canManage = false, onStandingChanged, onCityChanged,
}) {
  const panel = useRef(null);
  // Read through a ref so a parent that passes a fresh function each render
  // does not re-run the focus effect below and steal focus back to Close.
  const close = useRef(onClose);
  close.current = onClose;
  const [personnel, setPersonnel] = useState(null);
  const [equipment, setEquipment] = useState(null);
  const [moving, setMoving] = useState(false);

  useEffect(() => {
    let alive = true;
    setPersonnel(null);
    setEquipment(null);
    api.orgPersonnel(org.id).catch(() => []).then((p) => alive && setPersonnel(p ?? []));
    api.orgEquipment(org.id).catch(() => []).then((e) => alive && setEquipment(e ?? []));
    return () => { alive = false; };
  }, [org.id]);

  useEffect(() => {
    const opener = document.activeElement;
    const node = panel.current;
    node?.querySelector('.od-close')?.focus();
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';

    function onKey(e) {
      // A window on top of this one has its own keys.
      if (document.querySelector('dialog[open]')) return;
      if (e.key === 'Escape') {
        close.current();
        return;
      }
      if (e.key !== 'Tab' || !node) return;
      const items = [...node.querySelectorAll(FOCUSABLE)];
      if (items.length === 0) return;
      const first = items[0];
      const last = items[items.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    }
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('keydown', onKey);
      document.body.style.overflow = prevOverflow;
      opener?.focus?.();
    };
  }, []);

  const auth = agencyAuthority(org.agency_type);
  const app = application;
  const details = app?.details ?? {};
  const declaredRoster = Array.isArray(details.roster) ? details.roster : [];
  const declaredUnits = Array.isArray(details.equipment) ? details.equipment : [];

  // The organisation row is what an approval copied across; the application
  // keeps what was typed. Accepted before v1.12.51, the row has no address.
  const contactEmail = org.contact_email || app?.contact_email;
  const contactPhone = org.contact_phone || app?.contact_phone;
  const address = org.address || app?.address;

  const titleId = `od-title-${org.id}`;

  return createPortal(
    <div className="od-layer">
      <div className="od-scrim" onClick={onClose} aria-hidden="true" />
      <div
        className="od"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        ref={panel}
      >
        {/* Identity ------------------------------------------------------- */}
        <header className="od-head">
          <span className="od-chip" style={{ background: `${color}1f` }}>
            <img src={`/assets/${glyph}.png`} alt="" width="22" height="22" />
          </span>
          <div className="od-id">
            <span className="dc-eyebrow">{agencyLabel(org.agency_type)}</span>
            <h2 className="od-title" id={titleId}>{org.name}</h2>
            <div className="od-tags">
              <StatusChip tone={AUTHORITY_TONE[auth.key] ?? 'neutral'} label={auth.label} />
              <StatusChip tone={org.is_active ? 'ok' : 'neutral'} label={standingLabel(org)} />
            </div>
          </div>
          <button type="button" className="od-close" onClick={onClose} aria-label={t('Close')}>
            <CloseIcon />
          </button>
        </header>

        <div className="od-body">
          {/* Key figures -------------------------------------------------- */}
          <dl className="od-band">
            <div>
              <dt className="dc-eyebrow">{t('Personnel')}</dt>
              <dd>{org.personnel_count ?? 0}</dd>
            </div>
            <div>
              <dt className="dc-eyebrow">{t('Units')}</dt>
              <dd>{org.equipment_count ?? 0}</dd>
            </div>
            <div>
              <dt className="dc-eyebrow">{t('Accredited')}</dt>
              <dd className="od-band-date">{day(app?.reviewed_at || org.created_at)}</dd>
            </div>
            <div>
              <dt className="dc-eyebrow">{t('Applied')}</dt>
              <dd className="od-band-date">{app ? day(app.created_at) : '—'}</dd>
            </div>
          </dl>

          {org.description && <p className="od-desc">{org.description}</p>}

          {/* Contact ------------------------------------------------------ */}
          <section className="od-section">
            <h3 className="od-section-title">{t('Contact')}</h3>
            <dl className="od-facts">
              <Fact k={t('Contact person')}>{app?.contact_name}</Fact>
              <Fact k={t('Email')}>
                {contactEmail && <a href={`mailto:${contactEmail}`}>{contactEmail}</a>}
              </Fact>
              <Fact k={t('Phone')}>
                {contactPhone && <a href={`tel:${contactPhone.replace(/\s+/g, '')}`}>{contactPhone}</a>}
              </Fact>
              <Fact k={t('Address')}>{address}</Fact>
              {org.city !== undefined && (
                <Fact k={t('City')}>
                  {org.is_central_hub ? t('All of Metro Manila') : org.city ?? t('Not chosen yet')}
                  {canManage && (
                    <>
                      {' · '}
                      <button type="button" className="rpl-text-button rpl-text-button--inline" onClick={() => setMoving(true)}>
                        {org.city ? t('Change city') : t('Choose a city')}
                      </button>
                    </>
                  )}
                </Fact>
              )}
            </dl>
          </section>

          {/* On RepLiT now ------------------------------------------------- */}
          <div className="od-split">
            <section className="od-section">
              <div className="od-section-head">
                <h3 className="od-section-title">{t('Personnel')}</h3>
                <span className="od-count">{personnel ? personnel.length : '·'}</span>
              </div>
              {personnel === null ? (
                <Skeleton shape="table" rows={3} />
              ) : personnel.length === 0 ? (
                <p className="od-empty">{t('No accounts belong to this organization yet.')}</p>
              ) : (
                <ul className="od-list">
                  {personnel.map((m) => (
                    <li className="od-person" key={m.id}>
                      <span className="od-avatar" style={{ background: `${color}1f` }}>
                        {initials(m.full_name)}
                      </span>
                      <span className="od-person-text">
                        <span className="od-person-name">{m.full_name || t('Unnamed')}</span>
                        <span className="od-person-sub">{ROLE[m.role] ?? prettify(m.role)}</span>
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section className="od-section">
              <div className="od-section-head">
                <h3 className="od-section-title">{t('Equipment')}</h3>
                <span className="od-count">{equipment ? equipment.length : '·'}</span>
              </div>
              {equipment === null ? (
                <Skeleton shape="table" rows={3} />
              ) : equipment.length === 0 ? (
                <p className="od-empty">{t('No equipment registered yet.')}</p>
              ) : (
                <ul className="od-list">
                  {equipment.map((e) => {
                    const st = EQ_STATUS[e.status] ?? { label: prettify(e.status), tone: 'neutral' };
                    const sub = [
                      e.category ? prettify(e.category) : t('Equipment'),
                      e.quantity > 1 ? `× ${e.quantity}` : null,
                      e.capacity_liters ? `${Number(e.capacity_liters).toLocaleString()} L` : null,
                    ].filter(Boolean).join(' · ');
                    return (
                      <li className="od-unit" key={e.id}>
                        <span className="od-person-text">
                          <span className="od-person-name">{e.name}</span>
                          <span className="od-person-sub">{sub}</span>
                        </span>
                        <StatusChip tone={st.tone} label={st.label} />
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>
          </div>

          {/* Application -------------------------------------------------- */}
          <section className="od-section">
            <h3 className="od-section-title">{t('Application')}</h3>
            {!app ? (
              <p className="od-empty">{t('No application on file. This organization was added directly.')}</p>
            ) : (
              <>
                <dl className="od-facts">
                  <Fact k={t('Submitted')}>{stamp(app.created_at)}</Fact>
                  <Fact k={t('Approved')}>{stamp(app.reviewed_at)}</Fact>
                  <Fact k={proofName(details.proof)}>
                    {details.sec_certificate_name && t('{name} (file name only: ask them for the file)', { name: details.sec_certificate_name })}
                  </Fact>
                  {app.review_notes && <Fact k={t('Review notes')}>{app.review_notes}</Fact>}
                </dl>
                {app.message && <p className="od-quote">“{app.message}”</p>}

                <div className="od-split od-declared">
                  <div>
                    <span className="dc-eyebrow">{t('Roster as submitted ·')}{' '}{declaredRoster.length}</span>
                    {declaredRoster.length === 0 ? (
                      <p className="od-empty">{t('None listed.')}</p>
                    ) : (
                      <ul className="od-plain">
                        {declaredRoster.map((m, i) => (
                          <li key={i}>
                            <span>{m.full_name}</span>
                            {m.role && <span className="od-plain-sub">{m.role}</span>}
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                  <div>
                    <span className="dc-eyebrow">{t('Equipment as submitted ·')}{' '}{declaredUnits.length}</span>
                    {declaredUnits.length === 0 ? (
                      <p className="od-empty">{t('None listed.')}</p>
                    ) : (
                      <ul className="od-plain">
                        {declaredUnits.map((u, i) => (
                          <li key={i}>
                            <span>{u.name}</span>
                            {u.type && <span className="od-plain-sub">{u.type}</span>}
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                </div>
              </>
            )}
          </section>

          {/* Standing (v1.12.28) ------------------------------------------ */}
          <OrgStanding org={org} canManage={canManage} onChanged={onStandingChanged} />
        </div>
      </div>
      <CityDialog
        open={moving}
        org={org}
        onSaved={(city) => { setMoving(false); onCityChanged?.(city); }}
        onClose={() => setMoving(false)}
      />
    </div>,
    document.body,
  );
}
