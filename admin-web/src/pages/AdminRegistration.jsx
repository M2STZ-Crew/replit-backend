import { useEffect, useState } from 'react';

import AuthBrand, { MobileBrand } from '../components/AuthBrand.jsx';
import { t } from '../i18n/i18n.jsx';
import Mark from '../components/ui/Mark.jsx';

/* Set up an organisation's Admin account from its one-time link (REPLIT
 * (MAIN) 10 · ADM-07 862:1013 available, 07e empty, 07s creating, 07m phone,
 * ADM-08 taken, ADM-09 not allowed, ADM-10 link expired, ADM-11 already
 * used). Routed at /admin-registration since v1.12.53
 * (pages/AdminRegistrationPage.jsx, which reads the link from the server).
 *
 *   link        { state: 'valid' | 'expired' | 'used', organization, expiresAt? }
 *   lead        what stands before their part: 'testing.' for a testing
 *               organization, else nothing; the card below the field shows it
 *   domain      the fixed ending of the email, e.g. '.admin1@example.org'
 *   rule        { test(prefix) -> boolean, help }   the integrator's prefix rule
 *   checkPrefix(prefix) -> Promise<'available' | 'taken' | 'not_allowed'>
 *   onCreate({ prefix, email }) -> Promise
 *
 * The prefix rule, the domain and the link's lifetime are the server's to
 * decide; none is assumed here. */

const STATUS = {
  available: { tone: 'ok', mark: <Mark name="check" />, get text() { return t('Available'); } },
  taken: { tone: 'danger', mark: '!', get text() { return t('Already taken — try another'); } },
  not_allowed: { tone: 'danger', mark: '!', get text() { return t('Not allowed — choose another'); } },
  invalid: { tone: 'danger', mark: '!', text: null },
  checking: { tone: 'quiet', mark: null, get text() { return t('Checking…'); } },
};

/* Every Admin registration state: the brand panel and, like sign-in, a form
 * that stands on the panel with no card. Each form starts with <MobileBrand />,
 * which shows only on a phone (ADM-07m). */
export function AuthPanel({ children }) {
  return (
    <div className="lg lg--plain">
      <AuthBrand />
      <div className="lg-panel">{children}</div>
    </div>
  );
}

function Ended({ link }) {
  const used = link.state === 'used';
  return (
    <div className="lg-form">
      <MobileBrand />
      <div className="lg-head">
        <span className="lg-kicker">{link.organization}</span>
        <h2 className="lg-title">{used ? t('This link was already used') : t('This link has expired')}</h2>
        <p className="lg-sub">
          {used
            ? t('The Admin account for this organization is already set up. Sign in with it. If it isn’t yours, ask the central hub for an account.')
            : t('Registration links work once and for a limited time. Ask the central hub to create your Admin account.')}
        </p>
      </div>
      {used && <a className="lg-submit lg-submit--link" href="/login">{t('Go to sign in')}</a>}
    </div>
  );
}

export default function AdminRegistration({ link, lead = '', domain, rule, checkPrefix, onCreate }) {
  const [prefix, setPrefix] = useState('');
  const [status, setStatus] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    const value = prefix.trim();
    if (!value) { setStatus(null); return undefined; }
    if (rule && !rule.test(value)) { setStatus('invalid'); return undefined; }
    let alive = true;
    setStatus('checking');
    const timer = setTimeout(() => {
      Promise.resolve(checkPrefix(value))
        .then((s) => { if (alive) setStatus(STATUS[s] ? s : null); })
        .catch(() => { if (alive) setStatus(null); });
    }, 300);
    return () => { alive = false; clearTimeout(timer); };
  }, [prefix, rule, checkPrefix]);

  if (link.state !== 'valid') {
    return <AuthPanel><Ended link={link} /></AuthPanel>;
  }

  const email = `${lead}${prefix.trim()}${domain}`;
  const shown = status ? STATUS[status] : null;

  async function submit(e) {
    e.preventDefault();
    if (busy || status !== 'available') return;
    setBusy(true);
    setError(null);
    try {
      await onCreate({ prefix: prefix.trim(), email });
    } catch (err) {
      setError(err?.message || t('The account was not created. Try again.'));
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthPanel>
      <form className="lg-form" onSubmit={submit} noValidate aria-busy={busy || undefined}>
        <MobileBrand />
        <div className="lg-head">
          <div className="lg-kicker-row">
            <span className="lg-kicker">{link.organization}</span>
            <span className="rf-status is-ok">{t('Accepted')}</span>
          </div>
          <h2 className="lg-title">{t('Set up your Admin account')}</h2>
          <p className="lg-sub">{t('Choose the first part of your Admin email.')}</p>
        </div>

        {/* The answer to a prefix shows in the card below; the field keeps
            its edge, as ADM-08 and ADM-09 draw it, and points to the answer. */}
        <label className="lg-field">
          <span className="dc-eyebrow">{t('Prefix')}</span>
          <span className="lg-prefix">
            <input
              value={prefix}
              onChange={(e) => setPrefix(e.target.value.toLowerCase())}
              autoComplete="off"
              autoCapitalize="none"
              spellCheck="false"
              disabled={busy}
              aria-describedby="lg-prefix-help lg-prefix-status"
            />
            <span className="lg-prefix-domain">{domain}</span>
          </span>
          {rule?.help && <span className="lg-help" id="lg-prefix-help">{rule.help}</span>}
        </label>

        {prefix.trim() && (
          <div className="lg-preview" aria-live="polite">
            <span className="dc-eyebrow">{t('Your Admin sign-in')}</span>
            <span className="lg-preview-email">{email}</span>
            {shown && (
              <span className={`lg-preview-status is-${shown.tone}`} id="lg-prefix-status">
                {shown.mark && <span className="rf-mark" aria-hidden="true">{shown.mark}</span>}
                {shown.text ?? rule?.help}
              </span>
            )}
          </div>
        )}

        {error && (
          <div className="lg-error" role="alert">
            <span className="lg-alert-mark" aria-hidden="true">!</span>
            <span>{error}</span>
          </div>
        )}

        <button type="submit" className={`lg-submit${busy ? ' is-busy' : ''}`} disabled={busy || status !== 'available'}>
          {busy && <span className="lg-spinner" aria-hidden="true" />}
          {busy ? t('Creating…') : t('Create Admin account')}
        </button>
        {link.expiresAt && <p className="lg-help">{t('This link works once and expires')}{' '}{link.expiresAt}.</p>}
      </form>
    </AuthPanel>
  );
}
