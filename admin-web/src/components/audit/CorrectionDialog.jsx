import { useEffect, useRef, useState } from 'react';

import FormDialog from '../ui/FormDialog.jsx';
import Select from '../ui/Select.jsx';
import { t } from '../../i18n/i18n.jsx';
import { ciarWord } from '../../lib/ciarWords.js';
import { fireName } from '../../lib/place.js';

/* Put a correction on record (REPLIT (MAIN) 10 · A65 879:9123): the field, its
 * correct value beside what the CIAR says, and why. It never changes the filed
 * report or the CIAR: it sits beside them in the audit log.
 *
 *   incident         { areaId, reference, designation, fields } when it is
 *                    known, with `fields` as the CIAR's `correctable`
 *   readIncidents()  -> [{ areaId, reference, designation }]  to choose from,
 *   readCiar({ areaId }) -> its `correctable`                 when it isn't
 *   addCorrection({ areaId, field, value, reason }) -> the correction
 *   onAdded(areaId)  once it is on record */

// A longer value than this gets a box of a few lines.
const ONE_LINE = 60;
const LONGEST = { value: 2000, reason: 1000 };

const named = ({ reference, designation }) => [reference, fireName(designation)].filter(Boolean).join(' · ');
// The fire type is the one most often put right; it stands first in A65.
const firstOf = (fields) => (fields.find((f) => f.field === 'fire_type') ?? fields[0])?.field ?? '';

export default function CorrectionDialog({
  open, incident = null, readIncidents, readCiar, addCorrection, onAdded, onClose,
}) {
  const [incidents, setIncidents] = useState(null); // null until read
  const [areaId, setAreaId] = useState('');
  const [fields, setFields] = useState([]);
  const [reading, setReading] = useState(false);
  const [field, setField] = useState('');
  const [value, setValue] = useState('');
  const [reason, setReason] = useState('');
  const [tried, setTried] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const latest = useRef(0);
  const form = useRef(null);

  useEffect(() => {
    latest.current += 1;
    if (!open) return;
    const mine = latest.current;
    const known = incident?.fields ?? [];
    setIncidents(null); setAreaId(incident?.areaId ?? ''); setFields(known); setReading(false);
    setField(firstOf(known)); setValue(''); setReason(''); setTried(false); setBusy(false); setError(null);
    if (incident) return;
    readIncidents()
      .then((rows) => { if (latest.current === mine) setIncidents(rows); })
      .catch((e) => {
        if (latest.current !== mine) return;
        setIncidents([]);
        setError(e?.message || t('The incidents could not be loaded.'));
      });
    // What was typed stays while the page around it reads its data again.
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps

  async function choose(id) {
    latest.current += 1;
    const mine = latest.current;
    setAreaId(id); setFields([]); setField(''); setValue(''); setTried(false); setError(null); setReading(true);
    try {
      const { correctable } = await readCiar({ areaId: id });
      if (latest.current !== mine) return;
      setFields(correctable);
      setField(firstOf(correctable));
    } catch (e) {
      if (latest.current === mine) setError(e?.message || t('What the CIAR says could not be loaded.'));
    } finally {
      if (latest.current === mine) setReading(false);
    }
  }

  const about = incident ?? incidents?.find((i) => i.areaId === areaId) ?? null;
  const chosen = fields.find((f) => f.field === field) ?? null;
  const now = value.trim();
  const errors = {
    incident: about ? null : t('Choose the incident.'),
    value: !now
      ? t('Enter the correct value.')
      : now === chosen?.value ? t('That is the value already on record.') : null,
    reason: reason.trim() ? null : t('Say why — it is kept with the correction.'),
  };
  const shown = tried ? errors : {};
  const lines = Boolean(chosen) && !(chosen.value && chosen.value.length <= ONE_LINE);

  async function submit() {
    setTried(true);
    const wrong = ['incident', 'value', 'reason'].find((key) => errors[key]);
    if (wrong || !chosen) {
      form.current?.querySelector(wrong ? `[data-field="${wrong}"] :is(button, input, textarea)` : 'button')?.focus();
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await addCorrection({ areaId: about.areaId, field, value: now, reason: reason.trim() });
      onAdded(about.areaId);
    } catch (e) {
      setError(e?.message || t('The correction was not added. Try again.'));
    } finally {
      setBusy(false);
    }
  }

  const correct = {
    value,
    onChange: (e) => setValue(e.target.value),
    disabled: busy || !chosen,
    maxLength: LONGEST.value,
    'aria-invalid': Boolean(shown.value),
    'aria-describedby': 'rpl-correct-value-note',
  };

  return (
    <FormDialog
      open={open}
      eyebrow={about ? named(about) : t('Audit log')}
      title={t('Add a correction')}
      onClose={onClose}
      onSubmit={submit}
      busy={busy}
      error={error}
      note={t('The CIAR doesn’t change. This entry sits beside it in the audit log.')}
      submitLabel={t('Add correction')}
      busyLabel={t('Adding…')}
    >
      <div className="rpl-form-fields" ref={form}>
        {!incident && (
          <div className="rpl-form-pick" data-field="incident">
            <Select
              label={t('Incident')}
              value={areaId}
              onChange={choose}
              options={(incidents ?? []).map((i) => ({ key: i.areaId, label: named(i) }))}
              placeholder={incidents === null
                ? t('Loading…')
                : incidents.length ? t('Choose the incident') : t('No reports filed yet')}
              disabled={busy || !incidents?.length}
            />
            {shown.incident && <span className="rpl-field-error">{shown.incident}</span>}
          </div>
        )}
        <Select
          label={t('Field')}
          value={field}
          onChange={(key) => { setField(key); setValue(''); setTried(false); }}
          options={fields.map((f) => ({ key: f.field, label: ciarWord(f.label) }))}
          placeholder={reading ? t('Loading…') : t('Choose the incident first')}
          disabled={busy || !fields.length}
        />
        <label className="rpl-field" data-field="value">
          <span className="rpl-field-label">{t('Correct value')}</span>
          {lines ? <textarea rows={3} {...correct} /> : <input {...correct} />}
          <span id="rpl-correct-value-note" className={shown.value ? 'rpl-field-error' : 'rpl-field-help'}>
            {shown.value
              || (chosen?.value && t('Was: {value}', { value: chosen.value }))
              || (chosen && t('Say what the narrative should say. It stays as it was written.'))
              || null}
          </span>
        </label>
        <label className="rpl-field" data-field="reason">
          <span className="rpl-field-label">{t('Why')}</span>
          <textarea
            className="rpl-field-tall"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            disabled={busy}
            maxLength={LONGEST.reason}
            aria-invalid={Boolean(shown.reason)}
            aria-describedby={shown.reason ? 'rpl-correct-reason-note' : undefined}
          />
          {shown.reason && <span className="rpl-field-error" id="rpl-correct-reason-note">{shown.reason}</span>}
        </label>
      </div>
    </FormDialog>
  );
}
