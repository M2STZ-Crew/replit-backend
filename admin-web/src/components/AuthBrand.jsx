import { t } from '../i18n/i18n.jsx';
import Mark from './ui/Mark.jsx';

/* On a phone the brand panel is gone; its mark heads the form instead
 * (ADM-03m, ADM-07m). Hidden on wider screens. */
export function MobileBrand() {
  return (
    <div className="rf-mobile-brand" aria-hidden="true">
      <span className="auth-app-icon"><img src="/icons/auth-mark.svg" alt="" /></span>
      <span className="lg-wordmark">REPLIT</span>
    </div>
  );
}

/* The brand panel beside sign-in (ADM-01), Admin registration (ADM-07 to
 * ADM-11b) and the affiliate request (ADM-03, ADM-04). With `join`, the pitch
 * becomes the request's three steps: join.step is the step the organization
 * is on (1 while it fills the form, 2 once it is sent), join.sentAt when it
 * went. */
export default function AuthBrand({ join = null }) {
  const mark = (
    <div className="lg-mark">
      <span className="auth-app-icon"><img src="/icons/auth-mark.svg" alt="" /></span>
      <div className="lg-mark-text">
        <span className="lg-wordmark">REPLIT</span>
        <span className="lg-tagline">{t('Admin console')}</span>
      </div>
    </div>
  );
  const foot = <div className="lg-foot">{t('Admin console · web only')}</div>;
  return (
    <aside className={`lg-brand${join ? ' lg-brand--join' : ''}`}>
      {/* Web / Sign in backdrop (1732:57262): glow and grain, behind everything.
          Beside the long request form it stays at the bottom of the page;
          once the request is sent it sits 100 px lower, so the step text
          above it keeps 4.5 : 1 (ADM-04). */}
      <div className={`lg-backdrop${join?.step > 1 ? ' is-low' : ''}`} aria-hidden="true" />
      {join ? (
        // The mark, the steps and the foot hold still while the form scrolls.
        <div className="lg-brand-hold">
          {mark}
          <JoinSteps step={join.step} sentAt={join.sentAt} />
          {foot}
        </div>
      ) : (
        <>
          {mark}
          <div className="lg-pitch">
            <h1 className="lg-headline">{t('Every organization that answers a fire in Metro Manila, on one map.')}</h1>
            <p className="lg-lede">{t('Live incident awareness, affiliate governance and a permanent record of every response decision.')}</p>
          </div>
          {foot}
        </>
      )}
    </aside>
  );
}

/* Send this request → the central hub reviews it → accepted (ADM-03, 04). */
function JoinSteps({ step, sentAt }) {
  const sent = step > 1;
  const steps = [
    {
      title: t('Send this request'),
      text: sent && sentAt
        ? t('Sent {when}.', { when: sentAt })
        : t('Your organization, its SEC certificate, roster and equipment.'),
    },
    {
      title: t('The central hub reviews it'),
      text: sent
        ? t('In review now. An Admin at the hub accepts or declines it.')
        : t('An Admin at the hub accepts or declines it.'),
    },
    {
      title: t('Accepted: you are on the network'),
      text: t('Your Coordinator sign-in and a link to set its password arrive by email, then a link to set up your Admin for this console.'),
    },
  ];
  return (
    <div className="lg-pitch">
      <h1 className="lg-headline">{t('Join the network that answers fires in Metro Manila.')}</h1>
      <ol className="rf-steps">
        {steps.map((s, i) => {
          const n = i + 1;
          const state = n < step ? 'done' : n === step ? 'current' : 'next';
          return (
            <li key={n} className={`rf-step is-${state}`} aria-current={state === 'current' ? 'step' : undefined}>
              <span className="rf-step-col" aria-hidden="true">
                <span className="rf-step-n">{state === 'done' ? <Mark name="check" /> : n}</span>
                <span className="rf-step-rail" />
              </span>
              <span className="rf-step-body">
                <span className="rf-step-title">
                  {state === 'done' && <span className="web-sr-only">{t('Done:')} </span>}
                  {s.title}
                </span>
                <span className="rf-step-text">{s.text}</span>
              </span>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
