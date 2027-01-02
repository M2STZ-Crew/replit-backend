import { useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';

import { api } from '../api/client.js';
import AuthBrand, { MobileBrand } from '../components/AuthBrand.jsx';
import { t } from '../i18n/i18n.jsx';
import { CITIES } from '../lib/cities.js';
import { LETTER, SEC, letterHelp, mayBeBoth, proofFor, proofName } from '../lib/proof.js';

/* The affiliate request (ADM-03, 03b, 03m) and its sent state (ADM-04):
 * five numbered cards, every field required unless it says Optional, and a
 * mistake shown at its field as well as above the submit button. It asks for
 * the city since v1.12.69: fires there alert the organization first. A
 * government office attaches a signed letter since v1.12.75 (lib/proof.js). */

const AGENCY_TYPES = [
  { value: 'fire_volunteer', get label() { return t('Fire Volunteer'); } },
  { value: 'bfp', get label() { return t('Bureau of Fire Protection (BFP)'); } },
  { value: 'barangay', get label() { return t('Barangay'); } },
  { value: 'medical', get label() { return t('Medical'); } },
  { value: 'police', get label() { return t('Police'); } },
];

const EQUIPMENT_TYPES = ['Fire Truck', 'Water Tanker', 'Ambulance', 'Rescue Vehicle', 'Other'];

/* The type is stored in English; only what the menu shows is translated. */
function equipmentLabel(type) {
  return {
    'Fire Truck': t('Fire Truck'),
    'Water Tanker': t('Water Tanker'),
    Ambulance: t('Ambulance'),
    'Rescue Vehicle': t('Rescue Vehicle'),
    Other: t('Other'),
  }[type] ?? type;
}
// As the server takes them (app/core/body_limit.py, app/schemas/affiliate.py).
const MAX_FILE_BYTES = 5 * 1024 * 1024;
const MAX_ROSTER = 200;
const MAX_EQUIPMENT = 100;
const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const STAFF_DOMAIN = /@replit\.com$/i;

/* Where each field's control is, so a mistake can take the cursor there. */
const FIELD_ID = {
  orgName: 'rg-org-name',
  agencyType: 'rg-agency-type',
  city: 'rg-city',
  firstName: 'rg-first-name',
  lastName: 'rg-last-name',
  email: 'rg-email',
  secFile: 'rg-certificate',
  agree: 'rg-agree',
};

/* "28 Nov 2026, 10:24 AM", Manila time (ADM-04's first step). */
const SENT_DAY = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Manila', day: 'numeric', month: 'short', year: 'numeric' });
const SENT_TIME = new Intl.DateTimeFormat('en-US', { timeZone: 'Asia/Manila', hour: 'numeric', minute: '2-digit' });
function sentLabel(date) {
  return `${SENT_DAY.format(date)}, ${SENT_TIME.format(date)}`;
}

function megabytes(bytes) {
  return `${(bytes / (1024 * 1024)).toFixed(bytes < 1024 * 1024 ? 2 : 1)} MB`;
}

function UploadIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor"
         strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M12 16V4" />
      <path d="M7 9l5-5 5 5" />
      <path d="M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3" />
    </svg>
  );
}

function RemoveIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor"
         strokeWidth="2.2" strokeLinecap="round">
      <path d="M6 6l12 12M18 6L6 18" />
    </svg>
  );
}

function MailIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="var(--accent)"
         strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <rect x="3" y="5" width="18" height="14" rx="2" />
      <path d="M3 7l9 6 9-6" />
    </svg>
  );
}

/// A field's name, with "Optional" after it when it may stay empty.
function Label({ children, optional, htmlFor }) {
  const Tag = htmlFor ? 'label' : 'span';
  return (
    <span className="rg-label">
      <Tag className="dc-eyebrow" htmlFor={htmlFor}>{children}</Tag>
      {optional && <span className="rf-opt">{t('Optional')}</span>}
    </span>
  );
}

/// A card's number and name; `optional` for the cards that may stay empty.
function SectionTitle({ n, id, children, optional }) {
  return (
    <h3 className="rg-section-title" id={id}>
      <span className="rf-sec-n" aria-hidden="true">{n}</span>
      {children}
      {optional && <span className="rf-opt">{t('Optional')}</span>}
    </h3>
  );
}

/// The mistake under the field it belongs to (ADM-03b).
function FieldMessage({ field, error }) {
  if (error?.field !== field) return null;
  return (
    <span className="rf-field-msg" id={`${FIELD_ID[field]}-msg`}>
      <span className="rf-mark" aria-hidden="true">!</span>
      <span>{error.message}</span>
    </span>
  );
}

export default function Register() {
  const navigate = useNavigate();
  const fileRef = useRef(null);

  const [orgName, setOrgName] = useState('');
  const [firstName, setFirstName] = useState('');
  const [lastName, setLastName] = useState('');
  const [agencyType, setAgencyType] = useState('');
  const [phone, setPhone] = useState('');
  const [email, setEmail] = useState('');
  const [city, setCity] = useState('');
  const [address, setAddress] = useState('');
  const [secFile, setSecFile] = useState(null);
  const [chose, setChose] = useState(SEC);
  const proof = proofFor(agencyType, chose);
  const [roster, setRoster] = useState([{ full_name: '', role: '' }]);
  const [equipment, setEquipment] = useState([{ name: '', type: '' }]);
  const [agree, setAgree] = useState(false);

  const [busy, setBusy] = useState(false);
  // { field?, message }: a field's mistake, or the server's answer (no field).
  const [error, setError] = useState(null);
  const [sentAt, setSentAt] = useState(null);
  const [certFailed, setCertFailed] = useState(false);

  /* What a control needs to show its own mistake. */
  function invalid(field) {
    const on = error?.field === field;
    return {
      id: FIELD_ID[field],
      'aria-invalid': on || undefined,
      'aria-describedby': on ? `${FIELD_ID[field]}-msg` : undefined,
    };
  }
  /* Typing in a field with a mistake clears it. */
  function edit(field, set) {
    return (value) => {
      set(value);
      if (error?.field === field) setError(null);
    };
  }
  function fail(field, message) {
    setError({ field, message });
    requestAnimationFrame(() => document.getElementById(FIELD_ID[field])?.focus());
  }

  function setMember(i, key, val) {
    setRoster((r) => r.map((m, idx) => (idx === i ? { ...m, [key]: val } : m)));
  }
  function setUnit(i, key, val) {
    setEquipment((e) => e.map((u, idx) => (idx === i ? { ...u, [key]: val } : u)));
  }
  function onFile(e) {
    const f = e.target.files?.[0];
    e.target.value = '';
    if (!f) return;
    if (f.size > MAX_FILE_BYTES) {
      fail('secFile', t('The file must be 5 MB or smaller.'));
      return;
    }
    if (error?.field === 'secFile') setError(null);
    setSecFile(f);
  }

  async function onSubmit(e) {
    e.preventDefault();
    if (busy) return;
    const mail = email.trim();
    if (!orgName.trim()) return fail('orgName', t('Enter your organization’s name.'));
    if (!agencyType) return fail('agencyType', t('Choose the type of organization.'));
    if (!city) return fail('city', t('Choose the city your organization is in.'));
    if (!firstName.trim()) return fail('firstName', t('Enter your first name and surname.'));
    if (!lastName.trim()) return fail('lastName', t('Enter your first name and surname.'));
    if (!mail) return fail('email', t('Enter the email we should reply to.'));
    if (!EMAIL.test(mail)) return fail('email', t('Enter an email address like name@example.com.'));
    if (STAFF_DOMAIN.test(mail)) return fail('email', t('Use your own email: @replit.com addresses have no mailbox.'));
    if (!secFile) return fail('secFile', proof === LETTER ? t('Attach the signed letter.') : t('Attach your SEC certificate.'));
    if (!agree) return fail('agree', t('Agree to the Terms and Agreements to submit.'));

    setBusy(true);
    setError(null);
    try {
      const made = await api.registerAffiliate({
        organization_name: orgName.trim(),
        agency_type: agencyType,
        contact_email: mail,
        contact_first_name: firstName.trim(),
        contact_last_name: lastName.trim(),
        contact_phone: phone.trim() || null,
        city,
        address: address.trim() || null,
        roster: roster
          .filter((m) => m.full_name.trim())
          .map((m) => ({ full_name: m.full_name.trim(), role: m.role.trim() || null })),
        equipment: equipment
          .filter((u) => u.name.trim())
          .map((u) => ({ name: u.name.trim(), type: u.type || null })),
        proof,
        sec_certificate_name: secFile.name.slice(0, 300),
      });
      // The certificate itself, privately (v1.12.53). The application is
      // in either way; the hub asks for the file if it did not arrive.
      try {
        if (made?.certificate_upload_token) await api.uploadAffiliateCertificate(made.id, made.certificate_upload_token, secFile);
        else setCertFailed(true);
      } catch {
        setCertFailed(true);
      }
      setSentAt(new Date());
    } catch (err) {
      setError({ message: err.message || t('The application could not be sent. Try again.') });
    } finally {
      setBusy(false);
    }
  }

  if (sentAt) {
    return (
      <div className="lg rg">
        <AuthBrand join={{ step: 2, sentAt: sentLabel(sentAt) }} />
        <div className="lg-panel rg-panel is-done">
          <div className="lg-form rg-done">
            <div className="lg-head">
              <span className="rf-status">{t('Request sent · in review')}</span>
              <h2 className="lg-title">{t('Thank you')}</h2>
              <p className="lg-sub">
                {t('{org} is now in the admin’s review queue.', { org: orgName.trim() })}</p>
            </div>

            <div className="lg-note rg-done-note">
              <MailIcon />
              <span>{t('A confirmation is on its way to')}{' '}<strong>{email.trim()}</strong>{t('. Once an admin approves it, your Coordinator sign-in comes there too. Check your spam folder if it isn’t in your inbox.')}</span>
            </div>

            {certFailed && (
              <div className="lg-error" role="status">
                <span className="lg-alert-mark" aria-hidden="true">!</span>
                <span>{t('Your file didn’t upload. The central hub will ask you for it.')}</span>
              </div>
            )}

            <button type="button" className="lg-submit" onClick={() => navigate('/login')}>{t('Back to sign in')}</button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="lg rg">
      <AuthBrand join={{ step: 1 }} />

      <div className="lg-panel rg-panel">
        <form className="lg-form rg-form" onSubmit={onSubmit} noValidate>
          <MobileBrand />

          <div className="lg-head">
            <span className="lg-kicker">{t('Join RepLiT · Metro Manila')}</span>
            <h2 className="lg-title">{t('Request to join as an organization')}</h2>
            <p className="lg-sub">{t('No account is needed to apply. If an admin accepts you, we email your sign-in.')}</p>
          </div>
          <p className="rf-required-note">{t('Every field is required unless it says Optional.')}</p>

          {/* 1 · Organization -------------------------------------------- */}
          <section className="rg-section" aria-labelledby="rg-s1">
            <div className="rg-section-top">
              <SectionTitle n={1} id="rg-s1">{t('Organization')}</SectionTitle>
              <p className="rf-sec-sub">{t('The organization asking to join.')}</p>
            </div>

            <div className="lg-field">
              <Label htmlFor={FIELD_ID.orgName}>{t('Organization name')}</Label>
              <input
                {...invalid('orgName')}
                autoComplete="organization"
                placeholder={t('e.g. Barangay Fire Brigade')}
                maxLength={200}
                value={orgName}
                onChange={(e) => edit('orgName', setOrgName)(e.target.value)}
              />
              <FieldMessage field="orgName" error={error} />
            </div>

            <div className="lg-field">
              <Label htmlFor={FIELD_ID.agencyType}>{t('Type of organization')}</Label>
              <select
                {...invalid('agencyType')}
                className={agencyType ? '' : 'is-empty'}
                value={agencyType}
                onChange={(e) => edit('agencyType', setAgencyType)(e.target.value)}
              >
                <option value="" disabled>{t('Select type')}</option>
                {AGENCY_TYPES.map((type) => (
                  <option key={type.value} value={type.value}>{type.label}</option>
                ))}
              </select>
              <FieldMessage field="agencyType" error={error} />
            </div>

            <div className="lg-field">
              <Label htmlFor={FIELD_ID.city}>{t('City')}</Label>
              <select
                {...invalid('city')}
                className={city ? '' : 'is-empty'}
                value={city}
                onChange={(e) => edit('city', setCity)(e.target.value)}
              >
                <option value="" disabled>{t('Choose a city')}</option>
                {CITIES.map((name) => <option key={name} value={name}>{name}</option>)}
              </select>
              <FieldMessage field="city" error={error} />
              <span className="rg-hint">{t('Fires in this city and close to it alert you first.')}</span>
            </div>

            <div className="lg-field">
              <Label htmlFor="rg-address" optional>{t('Address')}</Label>
              <input
                id="rg-address"
                autoComplete="street-address"
                placeholder={t('Street, barangay, city')}
                maxLength={500}
                value={address}
                onChange={(e) => setAddress(e.target.value)}
              />
            </div>
          </section>

          {/* 2 · Contact person ------------------------------------------ */}
          <section className="rg-section" aria-labelledby="rg-s2">
            <div className="rg-section-top">
              <SectionTitle n={2} id="rg-s2">{t('Contact person')}</SectionTitle>
              <p className="rf-sec-sub">{t('Who we write to about this request.')}</p>
            </div>

            <div className="rg-pair">
              <div className="lg-field">
                <Label htmlFor={FIELD_ID.firstName}>{t('Your first name')}</Label>
                <input
                  {...invalid('firstName')}
                  autoComplete="given-name"
                  maxLength={60}
                  value={firstName}
                  onChange={(e) => edit('firstName', setFirstName)(e.target.value)}
                />
                <FieldMessage field="firstName" error={error} />
              </div>
              <div className="lg-field">
                <Label htmlFor={FIELD_ID.lastName}>{t('Your surname')}</Label>
                <input
                  {...invalid('lastName')}
                  autoComplete="family-name"
                  maxLength={60}
                  value={lastName}
                  onChange={(e) => edit('lastName', setLastName)(e.target.value)}
                />
                <FieldMessage field="lastName" error={error} />
              </div>
            </div>
            <p className="rg-hint">{t('You become your organization’s first Coordinator. Your sign-in is made from your name.')}</p>

            <div className="rg-pair">
              <div className="lg-field">
                <Label htmlFor={FIELD_ID.email}>{t('Email')}</Label>
                <input
                  {...invalid('email')}
                  type="email"
                  autoComplete="email"
                  placeholder="name@organization.ph"
                  value={email}
                  onChange={(e) => edit('email', setEmail)(e.target.value)}
                />
                <FieldMessage field="email" error={error} />
                <span className="rg-hint">{t('Your sign-in link goes here once you are approved.')}</span>
              </div>
              <div className="lg-field">
                <Label htmlFor="rg-phone" optional>{t('Phone number')}</Label>
                <input
                  id="rg-phone"
                  type="tel"
                  autoComplete="tel"
                  placeholder="09XX XXX XXXX"
                  maxLength={40}
                  value={phone}
                  onChange={(e) => setPhone(e.target.value)}
                />
              </div>
            </div>
          </section>

          {/* 3 · Proof --------------------------------------------------- */}
          <section className="rg-section" aria-labelledby="rg-s3">
            <div className="rg-section-top">
              <SectionTitle n={3} id="rg-s3">{proofName(proof)}</SectionTitle>
              <p className="rf-sec-sub">{proof === LETTER
                ? t('Government offices have no SEC certificate.')
                : t('Proof that the organization is registered.')}</p>
            </div>
            {mayBeBoth(agencyType) && (
              <fieldset className="rg-either">
                <legend className="rg-label"><span className="dc-eyebrow">{t('Who runs it?')}</span></legend>
                {[
                  { key: SEC, label: t('A private group') },
                  { key: LETTER, label: agencyType === 'medical' ? t('The government') : t('A barangay') },
                ].map((one) => (
                  <label key={one.key} className={`rg-either-option${chose === one.key ? ' is-on' : ''}`}>
                    <input type="radio" name="rg-proof" value={one.key} checked={chose === one.key} onChange={() => setChose(one.key)} />
                    {one.label}
                  </label>
                ))}
              </fieldset>
            )}
            <div className="lg-field">
              <Label>{proof === LETTER ? t('Letter of your office') : t('Certificate of registration')}</Label>
              {proof === LETTER && <span className="rg-hint">{letterHelp(agencyType)}</span>}
              <button
                type="button"
                {...invalid('secFile')}
                className={`rg-upload${secFile ? ' has-file' : ''}`}
                onClick={() => fileRef.current?.click()}
              >
                <span className="rg-upload-icon"><UploadIcon /></span>
                <span className="rg-upload-text">
                  <span className="rg-upload-name">
                    {secFile ? secFile.name : t('Choose a PDF or an image')}
                  </span>
                  <span className="rg-upload-meta">
                    {secFile ? t('{megabytes} · Click to replace', { megabytes: megabytes(secFile.size) }) : t('Up to 5 MB')}
                  </span>
                </span>
              </button>
              <input ref={fileRef} type="file" accept=".pdf,image/*" hidden onChange={onFile} />
              <FieldMessage field="secFile" error={error} />
              <span className="rg-hint">{t('Only the central hub can open it.')}</span>
            </div>
          </section>

          {/* 4 · Roster -------------------------------------------------- */}
          <section className="rg-section" aria-labelledby="rg-s4">
            <div className="rg-section-head">
              <SectionTitle n={4} id="rg-s4" optional>{t('Roster')}</SectionTitle>
              <button
                type="button"
                className="rg-add"
                disabled={roster.length >= MAX_ROSTER}
                onClick={() => setRoster((r) => [...r, { full_name: '', role: '' }])}
              >{t('+ Add member')}</button>
            </div>
            <p className="rg-hint">{t('Everyone who would respond under your organization.')}</p>
            <div className="rg-rows">
              {roster.map((m, i) => (
                <div className="rg-row" key={i}>
                  <span className="rg-row-n" aria-hidden="true">{i + 1}</span>
                  <div className="lg-field">
                    <input
                      aria-label={t('Member {n} full name', { n: i + 1 })}
                      placeholder={t('Full name')}
                      maxLength={200}
                      value={m.full_name}
                      onChange={(e) => setMember(i, 'full_name', e.target.value)}
                    />
                  </div>
                  <div className="lg-field">
                    <input
                      aria-label={t('Member {n} role', { n: i + 1 })}
                      placeholder={t('Role, e.g. Driver')}
                      maxLength={120}
                      value={m.role}
                      onChange={(e) => setMember(i, 'role', e.target.value)}
                    />
                  </div>
                  <button
                    type="button"
                    className="rg-remove"
                    aria-label={t('Remove member {n}', { n: i + 1 })}
                    disabled={roster.length === 1}
                    onClick={() => setRoster((r) => r.filter((_, idx) => idx !== i))}
                  >
                    <RemoveIcon />
                  </button>
                </div>
              ))}
            </div>
          </section>

          {/* 5 · Equipment ----------------------------------------------- */}
          <section className="rg-section" aria-labelledby="rg-s5">
            <div className="rg-section-head">
              <SectionTitle n={5} id="rg-s5" optional>{t('Equipment')}</SectionTitle>
              <button
                type="button"
                className="rg-add"
                disabled={equipment.length >= MAX_EQUIPMENT}
                onClick={() => setEquipment((e) => [...e, { name: '', type: '' }])}
              >{t('+ Add unit')}</button>
            </div>
            <p className="rg-hint">{t('Trucks, tankers and vehicles you can send to a fire.')}</p>
            <div className="rg-rows">
              {equipment.map((u, i) => (
                <div className="rg-row" key={i}>
                  <span className="rg-row-n" aria-hidden="true">{i + 1}</span>
                  <div className="lg-field">
                    <input
                      aria-label={t('Unit {n} name', { n: i + 1 })}
                      placeholder={t('Name or plate, e.g. Engine 1')}
                      maxLength={200}
                      value={u.name}
                      onChange={(e) => setUnit(i, 'name', e.target.value)}
                    />
                  </div>
                  <div className="lg-field">
                    <select
                      aria-label={t('Unit {n} type', { n: i + 1 })}
                      className={u.type ? '' : 'is-empty'}
                      value={u.type}
                      onChange={(e) => setUnit(i, 'type', e.target.value)}
                    >
                      <option value="" disabled>{t('Select type')}</option>
                      {EQUIPMENT_TYPES.map((type) => (
                        <option key={type} value={type}>{equipmentLabel(type)}</option>
                      ))}
                    </select>
                  </div>
                  <button
                    type="button"
                    className="rg-remove"
                    aria-label={t('Remove unit {n}', { n: i + 1 })}
                    disabled={equipment.length === 1}
                    onClick={() => setEquipment((e) => e.filter((_, idx) => idx !== i))}
                  >
                    <RemoveIcon />
                  </button>
                </div>
              ))}
            </div>
          </section>

          <div className="rf-terms">
            <label className="rg-terms">
              <input
                type="checkbox"
                {...invalid('agree')}
                checked={agree}
                onChange={(e) => edit('agree', setAgree)(e.target.checked)}
              />
              <span>{t('I agree to the Terms and Agreements and acknowledge the privacy policy on sensitive emergency data.')}</span>
            </label>
            <FieldMessage field="agree" error={error} />
          </div>
          <span className="rg-links">
            <a className="lg-link" href="https://reportwhatslit-app.vercel.app/terms" target="_blank" rel="noopener">{t('Read the Terms')}</a>
            <a className="lg-link" href="https://reportwhatslit-app.vercel.app/privacy" target="_blank" rel="noopener">{t('Read the privacy policy')}</a>
          </span>

          {error && (
            <div className="lg-error" role="alert">
              <span className="lg-alert-mark" aria-hidden="true">!</span>
              <span>{error.field
                ? t('{message} Fix it above to send your request.', { message: error.message })
                : error.message}</span>
            </div>
          )}

          <div className="rf-submit-row">
            <button type="submit" className={`lg-submit${busy ? ' is-busy' : ''}`} disabled={busy} aria-busy={busy}>
              {busy && <span className="lg-spinner" aria-hidden="true" />}
              {busy ? t('Submitting…') : t('Submit application')}
            </button>

            <div className="lg-affiliate">{t('Already affiliated?')}
              <button type="button" className="lg-link" onClick={() => navigate('/login')}>{t('Sign in')}</button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}
