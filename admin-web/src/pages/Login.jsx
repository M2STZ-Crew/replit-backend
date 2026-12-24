import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';

import { SIGNED_OUT_NOTE, api } from '../api/client.js';
import { useAuth } from '../auth.jsx';
import AuthBrand, { MobileBrand } from '../components/AuthBrand.jsx';
import { LanguageSwitch, t } from '../i18n/i18n.jsx';
import Mark from '../components/ui/Mark.jsx';

export default function Login() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPw, setShowPw] = useState(false);
  const [busy, setBusy] = useState(false);
  // What the last sign-in came to. Signed out because the account was opened
  // on another device (v1.12.27): said once, on the page it lands on, as a
  // note rather than a mistake (ADM-02g). Read first and cleared after, so
  // rendering the page twice can't lose it.
  const [notice, setNotice] = useState(() => {
    try {
      const note = sessionStorage.getItem(SIGNED_OUT_NOTE);
      return note ? { tone: 'info', text: note } : null;
    } catch {
      return null;
    }
  });
  useEffect(() => {
    try {
      sessionStorage.removeItem(SIGNED_OUT_NOTE);
    } catch {
      // Private window: there was no note to clear.
    }
  }, []);
  const [reset, setReset] = useState(null);
  const emailInput = useRef(null);

  async function onSubmit(e) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setNotice(null);
    try {
      await login(email.trim(), password);
      navigate('/', { replace: true });
    } catch (err) {
      setNotice({ tone: 'error', text: err.message || t('Login failed.') });
    } finally {
      setBusy(false);
    }
  }

  // Sends the reset link to the address typed above (A01). The answer never
  // says whether the address has an account.
  async function forgot() {
    const address = email.trim();
    setNotice(null);
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(address)) {
      setReset({ tone: 'error', text: t('Type your Admin email above first, then press Forgot password? again.') });
      emailInput.current?.focus();
      return;
    }
    setReset({ tone: 'busy', text: t('Sending…') });
    try {
      const res = await api.recover(address);
      setReset({ tone: 'ok', text: res?.message || t('If that email is registered, a reset link has been sent.') });
    } catch (err) {
      setReset({ tone: 'error', text: err.message || t('The reset email could not be sent. Try again.') });
    }
  }

  /* ADM-01 / ADM-02 (859:20, 859:93; refined 1664:18406): the form stands on
   * the panel itself, no card; the language choice sits top right; Forgot
   * password? shares the Password label's row; a new organization's way in is
   * its own card under a rule. On a phone the mark heads the form (ADM-01m). */
  return (
    <div className="lg lg--signin">
      <AuthBrand />

      {/* Right: the form. */}
      <div className="lg-panel">
        <LanguageSwitch className="lg-language" />
        <form className="lg-form" onSubmit={onSubmit}>
          <MobileBrand />
          <div className="lg-head">
            <span className="lg-kicker">{t('Admin Console')}</span>
            <h2 className="lg-title">{t('Sign in')}</h2>
            <p className="lg-sub">{t('Use your organization’s Admin email.')}</p>
          </div>

          <div className="lg-fields">
            <div className="lg-field">
              <label className="dc-eyebrow" htmlFor="lg-email">{t('Admin email')}</label>
              <input
                id="lg-email"
                ref={emailInput}
                type="email"
                autoComplete="username"
                placeholder="name@example.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
            </div>

            <div className="lg-field">
              <div className="lg-label-row">
                <label className="dc-eyebrow" htmlFor="lg-password">{t('Password')}</label>
                <button type="button" className="lg-link" onClick={forgot} disabled={reset?.tone === 'busy'}>
                  {t('Forgot password?')}
                </button>
              </div>
              <span className="lg-pw">
                <input
                  id="lg-password"
                  type={showPw ? 'text' : 'password'}
                  autoComplete="current-password"
                  placeholder={t('Your password')}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                />
                <button
                  type="button"
                  className="lg-eye"
                  onClick={() => setShowPw((s) => !s)}
                  aria-label={showPw ? t('Hide password') : t('Show password')}
                  aria-pressed={showPw}
                >
                  <span className={`lg-eye-icon${showPw ? ' is-off' : ''}`} aria-hidden="true" />
                </button>
              </span>
            </div>
          </div>

          {notice && (
            <div className={`lg-error${notice.tone === 'info' ? ' is-info' : ''}`} role="alert">
              <span className="lg-alert-mark" aria-hidden="true">{notice.tone === 'info' ? 'i' : '!'}</span>
              <span>{notice.text}</span>
            </div>
          )}

          <button type="submit" className={`lg-submit${busy ? ' is-busy' : ''}`} disabled={busy} aria-busy={busy}>
            {busy && <span className="lg-spinner" aria-hidden="true" />}
            {busy ? t('Signing in…') : t('Sign in')}
          </button>

          {reset && (
            <p className={`lg-reset is-${reset.tone}`} role={reset.tone === 'error' ? 'alert' : 'status'}>
              {reset.tone !== 'busy' && (
                <span className="lg-alert-mark" aria-hidden="true">{reset.tone === 'ok' ? <Mark name="check" /> : '!'}</span>
              )}
              <span>{reset.text}</span>
            </p>
          )}

          <hr className="lg-divider" />

          <div className="lg-join">
            <div className="lg-join-text">
              <p className="lg-join-title">{t('New affiliate?')}</p>
              <p className="lg-join-sub">{t('An organization joins the network when its affiliate request is accepted.')}</p>
            </div>
            <button type="button" className="rpl-button rpl-button--compact" onClick={() => navigate('/register')}>
              {t('Request access')}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
