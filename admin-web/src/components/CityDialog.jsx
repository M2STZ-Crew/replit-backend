import { useEffect, useState } from 'react';

import { api } from '../api/client.js';
import { t } from '../i18n/i18n.jsx';
import { CITIES } from '../lib/cities.js';
import { useConsole } from './ConsoleShell.jsx';
import FormDialog from './ui/FormDialog.jsx';
import Select from './ui/Select.jsx';

/* The city an organization stands in (v1.12.69; 27 Dec 2026: "its city and
 * close borders"). Its stations are alerted first to the fires there, and to
 * the others only when they need help. The form for new organizations asks for
 * it; one from before is asked here, by its own Admin or by the central hub.
 * `onSaved(city)` closes it. */
export default function CityDialog({ open, org, onSaved, onClose }) {
  const [city, setCity] = useState('');
  const [tried, setTried] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    if (!open) return;
    setCity(org.city ?? '');
    setTried(false);
    setError(null);
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps

  async function save() {
    setTried(true);
    if (!city) return;
    setBusy(true);
    setError(null);
    try {
      await api.setOrganizationCity(org.id, city);
      onSaved(city);
    } catch (e) {
      setError(e?.message || t('The city was not saved. Try again.'));
    } finally {
      setBusy(false);
    }
  }

  return (
    <FormDialog
      open={open}
      eyebrow={org.name}
      title={t('Which city is it in?')}
      onClose={onClose}
      onSubmit={save}
      busy={busy}
      error={error}
      note={t('Fires in this city and close to it alert the organization first.')}
      submitLabel={t('Save')}
      busyLabel={t('Saving…')}
    >
      <div className="rpl-form-fields">
        <Select
          variant="field"
          label={t('City')}
          value={city}
          onChange={setCity}
          options={CITIES.map((name) => ({ key: name, label: name }))}
          placeholder={t('Choose a city')}
          error={tried && !city ? t('Choose the city.') : null}
          disabled={busy}
        />
      </div>
    </FormDialog>
  );
}

/* On the Dashboard while this Admin's own organization has no city: every fire
 * in Metro Manila alerts it until then. Never for the central hub, which they
 * are all meant for. */
export function CityNotice() {
  const { console: access, org } = useConsole();
  const [asking, setAsking] = useState(false);
  const own = org?.profile;
  // A server from before says nothing of a city.
  const missing = own?.city === null && !own.is_central_hub && (access.permissions?.length ?? 0) > 0;
  if (!own) return null;
  return (
    <>
      {missing && (
        <div className="rpl-alert rpl-alert--info">
          <span className="rpl-alert-mark" aria-hidden="true">i</span>
          <div className="rpl-alert-text">
            <p className="rpl-alert-title">{t('Which city is {org} in?', { org: own.name })}</p>
            <p className="rpl-alert-body">{t('Until you choose, every fire in Metro Manila alerts it.')}</p>
            <button type="button" className="rpl-text-button" onClick={() => setAsking(true)}>{t('Choose the city')}</button>
          </div>
        </div>
      )}
      <CityDialog
        open={asking}
        org={own}
        onSaved={() => { setAsking(false); org.reloadDirectory(); }}
        onClose={() => setAsking(false)}
      />
    </>
  );
}
