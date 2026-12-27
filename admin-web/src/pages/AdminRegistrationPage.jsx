import { useCallback, useEffect, useMemo, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';

import { api } from '../api/client.js';
import { MobileBrand } from '../components/AuthBrand.jsx';
import { t } from '../i18n/i18n.jsx';
import AdminRegistration, { AuthPanel } from './AdminRegistration.jsx';

/* /admin-registration?token=… (v1.12.53; answered "One-time Admin link"):
 * an accepted organization's contact chooses its Admin sign-in. The link is
 * the server's to judge (app/api/routes/affiliate_admin.py); this page asks
 * it, shows A07–A11 from AdminRegistration, and says where the password link
 * went. */

const RULE = /^[a-z0-9](?:[a-z0-9-]{1,28}[a-z0-9])$/;

/* ADM-07b (sent), ADM-11b (not valid) and the wait while the link opens:
 * the same panel as the form. Here the sub is the form's own line, 24 under
 * the title, not part of the head. */
function Panel({ kicker, title, sub, children }) {
  return (
    <AuthPanel>
      <div className="lg-form">
        <MobileBrand />
        <div className="lg-head">
          {kicker && <span className="lg-kicker">{kicker}</span>}
          <h2 className="lg-title">{title}</h2>
        </div>
        {sub && <p className="lg-sub">{sub}</p>}
        {children}
      </div>
    </AuthPanel>
  );
}

export default function AdminRegistrationPage() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const token = params.get('token') ?? '';
  const [link, setLink] = useState(null);
  const [failed, setFailed] = useState(null);
  const [done, setDone] = useState(null);

  useEffect(() => {
    let alive = true;
    const bad = { title: t('This link is not valid'), text: t('Ask the central hub for a new one.') };
    if (!token) { setFailed(bad); return undefined; }
    api.adminRegistration(token)
      .then((l) => { if (alive) setLink(l); })
      // Only the server's 404 says the link is bad; no answer says nothing of it.
      .catch((e) => {
        if (alive) setFailed(e?.status === 404 ? bad : { title: t('Your link didn’t open'), text: e?.message, again: true });
      });
    return () => { alive = false; };
  }, [token]);

  const rule = useMemo(() => ({
    test: (prefix) => RULE.test(prefix),
    help: link?.prefix_help
      ? t(link.prefix_help)
      : t('Your organization and its city, such as bfp-makati. Letters, numbers and hyphens.'),
  }), [link]);

  const checkPrefix = useCallback(
    (prefix) => api.adminRegistrationCheck(token, prefix).then((r) => r?.status ?? null),
    [token],
  );

  const create = useCallback(async ({ prefix }) => {
    setDone(await api.adminRegistrationCreate(token, prefix));
  }, [token]);

  if (done) {
    return (
      <Panel
        kicker={link?.organization}
        title={t('Check your email')}
        sub={t('{email} is your Admin sign-in. We sent a link to {sent_to} to set its password.', { email: done.email, sent_to: done.sent_to })}
      >
        <button type="button" className="lg-submit" onClick={() => navigate('/login')}>{t('Go to sign in')}</button>
      </Panel>
    );
  }
  if (failed) {
    return (
      <Panel title={failed.title} sub={failed.text}>
        {failed.again
          ? <button type="button" className="lg-submit" onClick={() => window.location.reload()}>{t('Try again')}</button>
          : <button type="button" className="lg-submit" onClick={() => navigate('/login')}>{t('Go to sign in')}</button>}
      </Panel>
    );
  }
  if (!link) {
    return (
      <Panel title={t('Opening your link…')} />
    );
  }
  return (
    <AdminRegistration
      link={{ state: link.state, organization: link.organization, expiresAt: new Date(link.expires_at).toLocaleString('en-PH', { timeZone: 'Asia/Manila' }) }}
      lead={link.lead}
      domain={link.suffix}
      rule={rule}
      checkPrefix={checkPrefix}
      onCreate={create}
    />
  );
}
