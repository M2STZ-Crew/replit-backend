import { useEffect, useRef, useState } from 'react';

import { t } from '../../i18n/i18n.jsx';
import { fireName } from '../../lib/place.js';
import { BACKUP, FIELD_ICON, URGENCIES, urgencyOf } from '../../lib/requests.js';
import FormDialog from '../ui/FormDialog.jsx';
import Icon from '../ui/Icon.jsx';
import Mark from '../ui/Mark.jsx';
import Select from '../ui/Select.jsx';

/* Ask other organizations for help on a fire (REPLIT (MAIN) 10 · A43 873:6098
 * water, A44 874:6104 backup; PRD v13 §4.6.3): water or equipment from one of
 * them, or backup from an agency's Admins in the cities around the fire (server
 * v1.12.57; all of Metro Manila's until v1.12.69).
 *
 *   start         { kind?, amount?, equipment?, backupAgency?, urgency?,
 *                 passesOn? }: what is known already. Without a kind the
 *                 dialog asks for it first; `passesOn` is the on-scene request
 *                 this passes on to somebody else.
 *   areas         [{ id, designation }] the incidents it can be about
 *   organizations who could answer (lib/requests.js askable)
 *   onAskBfp      set when this Admin may ask BFP to raise the alarm: the
 *                 fourth choice, which has a dialog of its own (A45)
 *   bfpNotYet     why there is no fire to ask it for now, or null
 *   onSend({ areaId, kind, amount?, equipment?, backupAgency?, urgency,
 *            toOrganizationId?, passesOn? }) -> Promise; a rejection shows its
 *                 message in the dialog. */

const FORM = {
  water: {
    get eyebrow() { return t('New request · Need water'); },
    get title() { return t('Ask another organization for water'); },
  },
  equipment: {
    get eyebrow() { return t('New request · Need equipment'); },
    get title() { return t('Ask another organization for equipment'); },
  },
  backup: {
    get eyebrow() { return t('New request · Need backup'); },
    get title() { return t('Ask for backup'); },
  },
};

const KINDS = [
  { key: 'water', icon: FIELD_ICON.water, get label() { return t('Water'); }, get help() { return t('From one organization'); } },
  { key: 'equipment', icon: FIELD_ICON.equipment, get label() { return t('Equipment'); }, get help() { return t('From one organization'); } },
  { key: 'backup', icon: FIELD_ICON.backup, get label() { return t('Backup'); }, get help() { return t('From an agency’s Admins near the fire'); } },
];

function Choice({ icon, label, help, children, ...props }) {
  return (
    <button type="button" className="rpl-option" {...props}>
      <span className="rpl-plate rpl-plate--request" aria-hidden="true"><Icon name={icon} /></span>
      <span className="rpl-option-text">
        <span className="rpl-option-title">{label}</span>
        <span className="rpl-option-help">{help}</span>
      </span>
      {children}
    </button>
  );
}

export default function NewRequestDialog({
  open, start = null, areas = [], organizations = [], onAskBfp = null, bfpNotYet = null, onSend, onClose,
}) {
  const [kind, setKind] = useState(null);
  const [areaId, setAreaId] = useState('');
  const [to, setTo] = useState('');
  const [what, setWhat] = useState('');
  const [agency, setAgency] = useState('');
  const [urgency, setUrgency] = useState('medium');
  const [tried, setTried] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const fields = useRef(null);

  // Who answers a call for backup, by agency (A44): each with how many
  // organizations have an Admin for it.
  const agencies = BACKUP.map((b) => ({
    ...b, asked: organizations.filter((o) => b.agencies.includes(o.agency_type)),
  }));

  useEffect(() => {
    if (!open) return;
    setKind(start?.kind ?? null);
    // One incident is the one; several are picked from, not guessed.
    setAreaId(areas.length === 1 ? areas[0].id : '');
    setTo('');
    setWhat(start?.amount ?? start?.equipment ?? '');
    setAgency(BACKUP.find((b) => b.agencies.includes(start?.backupAgency))?.key ?? '');
    setUrgency(start?.urgency ?? 'medium');
    setTried(false);
    setError(null);
    // On opening alone: the lists are new at every poll (see
    // AlarmEscalationDialog).
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps

  // The form replaces the choice that was pressed: go on from its first field.
  useEffect(() => {
    if (open && kind) fields.current?.querySelector('[role="combobox"], input, textarea')?.focus();
  }, [open, kind]);

  if (!kind) {
    return (
      <FormDialog open={open} eyebrow={t('New request')} title={t('What do you need?')} onClose={onClose} onSubmit={() => {}}>
        <div className="rpl-options">
          {KINDS.map(({ key, ...k }) => (
            <Choice
              key={key}
              {...k}
              help={organizations.length ? k.help : t('No other organization has an Admin who could answer.')}
              disabled={!organizations.length}
              onClick={() => setKind(key)}
            >
              <Icon name="chevron-right" className="rpl-option-go" />
            </Choice>
          ))}
          {onAskBfp && (
            <Choice
              icon="escalate"
              label={t('A higher alarm level')}
              help={bfpNotYet ?? t('From BFP, which sets the alarm level')}
              disabled={Boolean(bfpNotYet)}
              onClick={onAskBfp}
            >
              <Icon name="chevron-right" className="rpl-option-go" />
            </Choice>
          )}
        </div>
      </FormDialog>
    );
  }

  const asked = organizations.find((o) => o.id === to) ?? null;
  const missing = {
    area: !areaId ? t('Choose the incident this is for.') : null,
    to: kind !== 'backup' && !to ? t('Choose who to ask.') : null,
    what: kind === 'water' && !what.trim()
      ? t('Say roughly how much water.')
      : kind === 'equipment' && !what.trim() ? t('Say what you need.') : null,
    agency: kind === 'backup' && !agency ? t('Choose which agency to ask.') : null,
  };
  const wrong = (key) => (tried ? missing[key] : null);

  async function submit() {
    setTried(true);
    if (Object.values(missing).some(Boolean)) return;
    setBusy(true);
    setError(null);
    try {
      await onSend({
        areaId,
        kind,
        ...(kind === 'water' ? { amount: what.trim() } : {}),
        ...(kind === 'equipment' ? { equipment: what.trim() } : {}),
        ...(kind === 'backup' ? { backupAgency: agency } : { toOrganizationId: to }),
        urgency,
        passesOn: start?.passesOn ?? null,
      });
    } catch (e) {
      setError(e?.message || t('The request was not sent. Try again.'));
    } finally {
      setBusy(false);
    }
  }

  const incident = (
    <Select
      label={t('Incident')}
      value={areaId}
      onChange={setAreaId}
      options={areas.map((a) => ({ key: a.id, label: fireName(a.designation) || t('Location not recorded') }))}
      disabled={busy || Boolean(start?.passesOn)}
    />
  );

  return (
    <FormDialog
      open={open}
      eyebrow={FORM[kind].eyebrow}
      title={FORM[kind].title}
      onClose={onClose}
      onSubmit={submit}
      busy={busy}
      error={error}
      note={kind === 'backup'
        ? t('Goes to that agency’s Admins in the cities around the fire.')
        : t('{toName} can accept, decline or acknowledge it.', { toName: asked?.name ?? t('They') })}
      submitLabel={t('Send request')}
      busyLabel={t('Sending…')}
    >
      <div className="rpl-form-fields" ref={fields}>
        {kind === 'backup' ? (
          <div className="rpl-form-pick">
            {incident}
            {wrong('area') && <span className="rpl-field-error">{wrong('area')}</span>}
          </div>
        ) : (
          <div className="rpl-form-pick">
            <div className="rpl-form-row">
              {incident}
              <Select
                label={t('Send to')}
                value={to}
                onChange={setTo}
                options={organizations.map((o) => ({
                  key: o.id, label: o.away_since ? t('{name} · away', { name: o.name }) : o.name,
                }))}
                disabled={busy}
              />
            </div>
            {(wrong('area') || wrong('to')) && (
              <span className="rpl-field-error">{[wrong('area'), wrong('to')].filter(Boolean).join(' ')}</span>
            )}
            {asked?.away_since && (
              <span className="rpl-field-help">{t('{organization}’s Admin is away from the console and may answer late.', { organization: asked.name })}</span>
            )}
          </div>
        )}

        {kind === 'water' && (
          <label className="rpl-field">
            <span className="rpl-field-label">{t('Estimated amount')}</span>
            <input value={what} onChange={(e) => setWhat(e.target.value)} maxLength={80} placeholder={t('e.g. 2,000 litres')} disabled={busy} aria-invalid={Boolean(wrong('what'))} />
            {wrong('what')
              ? <span className="rpl-field-error">{wrong('what')}</span>
              : <span className="rpl-field-help">{t('Litres or gallons')}</span>}
          </label>
        )}
        {kind === 'equipment' && (
          <label className="rpl-field">
            <span className="rpl-field-label">{t('What you need')}</span>
            <textarea rows={2} value={what} onChange={(e) => setWhat(e.target.value)} maxLength={500} placeholder={t('e.g. An extension ladder')} disabled={busy} aria-invalid={Boolean(wrong('what'))} />
            {wrong('what') && <span className="rpl-field-error">{wrong('what')}</span>}
          </label>
        )}
        {kind === 'backup' && (
          <fieldset className="rpl-field" aria-invalid={Boolean(wrong('agency'))}>
            <legend className="rpl-field-label">{t('Which agency?')}</legend>
            <div className="rpl-options">
              {agencies.map((b) => (
                <label key={b.key} className={`rpl-option${agency === b.key ? ' is-on' : ''}${b.asked.length ? '' : ' is-off'}`}>
                  <input type="radio" name="agency" className="web-sr-only" checked={agency === b.key} onChange={() => setAgency(b.key)} disabled={busy || !b.asked.length} />
                  <span className="rpl-plate rpl-plate--request" aria-hidden="true"><Icon name={b.icon} /></span>
                  <span className="rpl-option-text">
                    <span className="rpl-option-title">{b.label}</span>
                    <span className="rpl-option-help">
                      {b.asked.length === 0
                        ? t('No Admin on RepLiT yet')
                        : b.asked.length === 1 ? t('{organization} Admin', { organization: b.asked[0].name }) : b.whose}
                    </span>
                  </span>
                  <span className="rpl-option-mark" aria-hidden="true">{agency === b.key && <Mark name="check" />}</span>
                </label>
              ))}
            </div>
            {wrong('agency') && <span className="rpl-field-error">{wrong('agency')}</span>}
          </fieldset>
        )}

        <fieldset className="rpl-field">
          <legend className="rpl-field-label">{t('Urgency')}</legend>
          <div className="rpl-segment">
            {URGENCIES.map((key) => (
              <button
                key={key}
                type="button"
                className={`rpl-chip${urgency === key ? ' is-selected' : ''}`}
                aria-pressed={urgency === key}
                onClick={() => setUrgency(key)}
                disabled={busy}
              >
                {urgency === key && <Mark name="check" />}
                {urgencyOf(key).label}
              </button>
            ))}
          </div>
        </fieldset>
      </div>
    </FormDialog>
  );
}
