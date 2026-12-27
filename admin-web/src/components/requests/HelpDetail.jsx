import { useEffect, useState } from 'react';

import { api } from '../../api/client.js';
import { t } from '../../i18n/i18n.jsx';
import { fireName } from '../../lib/place.js';
import {
  answerLine, askedByUs, askable, asksOthers, backupOf, clock, isOpen, isOver, mayAnswer,
  requestPlace, requestTitle, requestWhat, roleOf, senderOf, statusChip, urgencyOf, waterLine,
} from '../../lib/requests.js';
import { fireTypeText, statusOf } from '../../lib/status.js';
import { useConsole } from '../ConsoleShell.jsx';
import ButtonFace from '../ui/ButtonFace.jsx';
import { BackButton, ConfirmDialog, PageHeader, StatusChip } from '../ui/index.js';
import { Answer, Facts, History } from './parts.jsx';

/* One request for water, equipment or backup (REPLIT (MAIN) 10 · A41
 * 873:5578): what was asked, for which incident, by whom, and what happened
 * to it.
 *
 * Asked on scene by this organization's own people, its Admin passes it on to
 * another organization, or answers it: Acknowledge says it was seen, Mark done
 * that it is handled, Decline that it cannot be. Asked by another
 * organization, it is accepted, acknowledged or declined. What this
 * organization asked, it can take back. Whoever asked is told at once
 * (server v1.12.57). */

const REQUESTED = {
  get water() { return t('Water requested'); },
  get equipment() { return t('Equipment requested'); },
  get backup() { return t('Backup requested'); },
};

/// What a person did with it.
function answered(status, name) {
  switch (status) {
    case 'acknowledged': return { title: t('Acknowledged by {name}', { name }), tone: 'quiet' };
    case 'accepted': return { title: t('Accepted by {name}', { name }), tone: 'ok' };
    case 'done': return { title: t('Marked done by {name}', { name }), tone: 'ok' };
    case 'declined': return { title: t('Declined by {name}', { name }), tone: 'quiet' };
    default: return { title: t('Taken back by {name}', { name }), tone: 'quiet' };
  }
}

/// What an organization it was passed on to did with it.
function theirs(status, organization) {
  switch (status) {
    case 'accepted': return { title: t('Accepted by {organization}', { organization }), tone: 'ok' };
    case 'declined': return { title: t('Declined by {organization}', { organization }), tone: 'quiet' };
    case 'cancelled': return { title: t('No longer asked of {organization}', { organization }), tone: 'quiet' };
    default: return { title: t('Acknowledged by {organization}', { organization }), tone: 'quiet' };
  }
}

export default function HelpDetail({ request: r, onBack, onOpenIncident, onAsk, onAnswered }) {
  const { console: access, organizations } = useConsole();
  const [water, setWater] = useState(null);
  const [asking, setAsking] = useState(null);
  const [note, setNote] = useState('');
  // The answer on its way, if any.
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);

  const between = Boolean(r.to_organization_id);
  const ours = askedByUs(access, r);
  const open = isOpen(r);
  const replies = open && mayAnswer(access, r);
  const asker = r.requested_by_name || t('A Coordinator');
  const sender = senderOf(r);
  const title = requestTitle(r);
  const urgency = urgencyOf(r.urgency).label;
  const passedOn = r.passed_on ?? [];
  // Our own Coordinator, who sees every answer.
  const coordinators = !between && r.organization_id === access.organization?.id && r.requested_by_role === 'sub_admin';
  const whose = between
    ? null
    : r.organization_id !== access.organization?.id
      ? r.organization_name
      : coordinators ? t('your Coordinator') : t('your Responder');

  // The closest working source, while the fire still needs it.
  useEffect(() => {
    if (r.kind !== 'water' || isOver(r)) return undefined;
    let alive = true;
    api.nearestWater(r.area_id).then((found) => { if (alive) setWater(found); }).catch(() => {});
    return () => { alive = false; };
  }, [r.kind, r.area_id, r.area_status]); // eslint-disable-line react-hooks/exhaustive-deps

  const facts = [
    [t('Incident'), [
      fireName(r.area_designation) || t('Location not recorded'),
      r.area_status && statusOf(r.area_status).label,
      fireTypeText(r),
    ].filter(Boolean).join(' · ')],
    [r.kind === 'water' ? t('Amount') : r.kind === 'equipment' ? t('What they need') : t('Agency'), requestWhat(r)],
    [t('Urgency'), urgency],
    [t('Asked by'), [
      asker,
      between ? r.organization_name : r.on_scene_since && t('on scene since {time}', { time: clock(r.on_scene_since) }),
    ].filter(Boolean).join(' · ')],
    [t('On behalf of'), r.on_behalf_of_name && t('{name}, on scene', { name: r.on_behalf_of_name })],
    [t('Sent to'), between && r.to_organization_name],
    [t('Nearest water'), water && waterLine(water)],
  ];

  const history = [
    {
      at: r.created_at,
      title: REQUESTED[r.kind] ?? t('Requested'),
      sub: [asker, roleOf(r.requested_by_role), r.organization_name].filter(Boolean).join(' · '),
      tone: 'accent',
    },
    ...passedOn.map((p) => ({ at: p.created_at, title: t('Asked {organization}', { organization: p.organization_name }), tone: 'quiet' })),
    ...passedOn.filter((p) => p.answered_at).map((p) => ({
      at: p.answered_at, ...theirs(p.status, p.organization_name), sub: p.answer_note,
    })),
    r.answered_at && {
      at: r.answered_at,
      ...answered(r.status, [r.answered_by_name, between && r.status !== 'cancelled' && r.to_organization_name].filter(Boolean).join(' · ')
        || t('An Admin')),
      sub: r.answer_note,
    },
  ].filter(Boolean).sort((a, b) => new Date(a.at) - new Date(b.at));

  async function answer(status, withNote = null) {
    await api.fieldRequestAnswer(r.id, status, withNote);
    onAnswered({
      acknowledged: between
        ? t('Acknowledged. {organization} is told.', { organization: sender })
        : t('Acknowledged. {name} is told.', { name: sender }),
      accepted: t('Accepted. {organization} is told.', { organization: sender }),
      done: t('Marked done. {name} is told.', { name: sender }),
      declined: between
        ? t('Declined. {organization} is told.', { organization: sender })
        : t('Declined. {name} is told.', { name: sender }),
      cancelled: t('Taken back. {organization} is told.', { organization: r.to_organization_name }),
    }[status]);
  }

  async function press(status) {
    setBusy(status);
    setError(null);
    try {
      await answer(status);
    } catch (e) {
      setError(e?.message || t('Your answer was not saved. Try again.'));
    } finally {
      setBusy(null);
    }
  }

  const ask = (next) => { setNote(''); setError(null); setAsking(next); };

  // Who could be asked next, and what asking them does (A41).
  const others = askable(organizations, access);
  const agency = backupOf(r.backup_agency);
  const canAsk = r.kind === 'backup'
    ? others.some((o) => agency?.agencies.includes(o.agency_type))
    : others.length > 0;
  const example = (others.find((o) => o.agency_type === 'bfp') ?? others[0])?.name;
  const askHelp = !canAsk
    ? t('No other organization has an Admin who could answer.')
    : [
      r.kind === 'backup'
        ? t('Sends the backup request to the {agency} Admins near the fire.', { agency: agency?.label })
        : r.kind === 'water'
          ? t('Sends a water request to another Admin, for example {organization}.', { organization: example })
          : t('Sends an equipment request to another Admin, for example {organization}.', { organization: example }),
      coordinators
        ? t('Your Coordinator sees the answer.')
        : t('{name} sees the answer.', { name: asker }),
    ].join(' ');

  const said = answerLine({
    status: r.status === 'sent' ? 'waiting' : r.status,
    organization: between ? r.to_organization_name : r.organization_name || t('Their Admin'),
    person: between ? null : r.answered_by_name || t('An Admin'),
    at: r.status === 'sent' ? r.created_at : r.answered_at,
    note: r.answer_note,
  });
  const from = between ? t('From {organization}', { organization: sender }) : t('From {name}', { name: sender });
  const theirAnswers = passedOn.map((p) => (
    <Answer
      key={p.id}
      {...answerLine({
        status: p.status === 'sent' ? 'waiting' : p.status,
        organization: p.organization_name,
        at: p.answered_at ?? p.created_at,
        note: p.answer_note,
      })}
    />
  ));

  return (
    <div className="rpl-page rpl-incident">
      <BackButton onClick={onBack}>{t('All requests')}</BackButton>
      <PageHeader
        eyebrow={ours
          ? t('To {organization} · {time}', { organization: r.to_organization_name, time: clock(r.created_at) })
          : [from, whose, clock(r.created_at)].filter(Boolean).join(' · ')}
        title={title}
        description={t('For {area} · {urgency} urgency', { area: requestPlace(r, ', '), urgency })}
      />

      <div className="rpl-incident-grid">
        <section className="rpl-panel rpl-request-card" aria-labelledby="rpl-help-title">
          <div className="rpl-decision-head">
            <h2 className="rpl-decision-title" id="rpl-help-title">{t('Request')}</h2>
            {!(replies && r.status === 'sent') && <StatusChip {...statusChip({ type: 'field', r, sent: ours })} />}
          </div>
          <Facts rows={facts} />
          <History items={history} />
        </section>

        <section className="rpl-panel rpl-decision" aria-labelledby="rpl-help-reply">
          <h2 className="rpl-decision-title" id="rpl-help-reply">{replies ? t('Your reply') : t('Answer')}</h2>
          {replies && (
            <div className="rpl-reply-actions">
              {between ? (
                <>
                  <button type="button" className="rpl-button rpl-button--primary rpl-button--run" disabled={Boolean(busy)} onClick={() => ask('accepted')}>{t('Accept')}</button>
                  <p className="rpl-reply-help">{t('Say what is on its way.')}</p>
                </>
              ) : asksOthers(access) && (
                <>
                  <button type="button" className="rpl-button rpl-button--primary rpl-button--run" disabled={Boolean(busy) || !canAsk} onClick={onAsk}>{t('Ask another organization')}</button>
                  <p className="rpl-reply-help">{askHelp}</p>
                </>
              )}
              <div className="rpl-reply-row">
                {r.status === 'sent' && (
                  <button type="button" className="rpl-button rpl-button--secondary" disabled={Boolean(busy)} onClick={() => press('acknowledged')}>
                    <ButtonFace stage={busy === 'acknowledged' ? 'working' : 'idle'}>{t('Acknowledge')}</ButtonFace>
                  </button>
                )}
                {r.status === 'acknowledged' && !between && (
                  <button type="button" className="rpl-button rpl-button--secondary" disabled={Boolean(busy)} onClick={() => press('done')}>
                    <ButtonFace stage={busy === 'done' ? 'working' : 'idle'}>{t('Mark done')}</ButtonFace>
                  </button>
                )}
                <button type="button" className="rpl-button rpl-button--secondary" disabled={Boolean(busy)} onClick={() => ask('declined')}>{t('Decline')}</button>
              </div>
              {error && (
                <div className="rpl-alert rpl-alert--danger" role="alert">
                  <span className="rpl-alert-mark" aria-hidden="true">!</span>
                  <p className="rpl-alert-body">{error}</p>
                </div>
              )}
              {theirAnswers}
              <div className="rpl-alert rpl-alert--info">
                <span className="rpl-alert-mark" aria-hidden="true">i</span>
                <p className="rpl-alert-body">
                  {between
                    ? r.status === 'sent'
                      ? t('Acknowledge tells {organization} you’ve seen it.', { organization: sender })
                      : t('{organization} knows you’ve seen it, not yet if help is coming.', { organization: sender })
                    : r.status === 'sent'
                      ? t('Acknowledge tells {name} you’ve seen it.', { name: sender })
                      : t('Mark done once it is handled.')}
                  {' '}{t('Declining a request never declines the incident.')}
                </p>
              </div>
            </div>
          )}
          {!replies && (
            <>
              {!open && ['sent', 'acknowledged'].includes(r.status)
                ? <Answer tone="neutral" icon="block" text={t('The incident ended before this was answered.')} />
                : <Answer {...said} />}
              {theirAnswers}
              {ours && open && (
                <button type="button" className="rpl-button rpl-button--secondary" onClick={() => ask('cancelled')}>{t('Cancel request')}</button>
              )}
            </>
          )}
          {onOpenIncident && !isOver(r) && (
            <button type="button" className="rpl-button rpl-button--secondary" onClick={() => onOpenIncident(r.area_id)}>{t('Open incident')}</button>
          )}
        </section>
      </div>

      <ConfirmDialog
        open={asking === 'accepted'}
        eyebrow={from}
        title={t('Accept this request?')}
        description={`${title} · ${requestPlace(r, ', ')}`}
        confirmLabel={t('Accept')}
        onClose={() => setAsking(null)}
        onConfirm={async () => { await answer('accepted', note.trim()); setAsking(null); }}
      >
        <label className="rpl-field">
          <span className="rpl-field-label">{t('What is on its way? (optional)')}</span>
          <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} placeholder={t('e.g. A water tender, 10 minutes away')} />
        </label>
      </ConfirmDialog>
      <ConfirmDialog
        open={asking === 'declined'}
        eyebrow={from}
        title={t('Decline this request?')}
        description={t('Declining a request never declines the incident.')}
        confirmLabel={t('Decline')}
        destructive
        onClose={() => setAsking(null)}
        onConfirm={async () => { await answer('declined', note.trim()); setAsking(null); }}
      >
        <label className="rpl-field">
          <span className="rpl-field-label">{t('Reason (optional)')}</span>
          <textarea rows={3} value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} />
        </label>
      </ConfirmDialog>
      <ConfirmDialog
        open={asking === 'cancelled'}
        eyebrow={t('To {organization}', { organization: r.to_organization_name })}
        title={t('Cancel this request?')}
        description={t('It stays in History as Cancelled.')}
        confirmLabel={t('Cancel request')}
        cancelLabel={t('Keep it')}
        onClose={() => setAsking(null)}
        onConfirm={async () => { await answer('cancelled'); setAsking(null); }}
      />
    </div>
  );
}
