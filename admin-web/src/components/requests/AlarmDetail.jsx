import { useState } from 'react';

import { api } from '../../api/client.js';
import { t } from '../../i18n/i18n.jsx';
import { fireName } from '../../lib/place.js';
import { clock, isOpen, statusChip } from '../../lib/requests.js';
import { alarmLabel, statusOf } from '../../lib/status.js';
import { BackButton, ConfirmDialog, Icon, Mark, PageHeader, StatusChip } from '../ui/index.js';
import { Facts, History } from './parts.jsx';

const areaOf = (r) => fireName(r.area_designation) || t('Location not recorded');
const askedBy = (r) => r.requested_by_name || t('A Coordinator');

/* One alarm escalation (REPLIT (MAIN) 10 · A46 874:6933, A46b 874:7126): what
 * was asked, by whom, and what happened to it. The BFP Admin answers it here:
 * set the level (confirmed first — every organisation sees it at once) or
 * decline. Everyone else is told who decides instead of being offered buttons
 * their account would be refused.
 *
 * Whoever asked, an Admin of their organisation or the system Admin can take
 * it back: cancel one still waiting (it moves to History as Cancelled), or
 * delete one BFP did not approve. An approved one stays, as the record of why
 * the alarm level changed. */
export default function AlarmDetail({
  request: r, area, decides, withdraws, orgName, onBack, onOpenIncident, onDecided, onDeleted,
}) {
  const [confirm, setConfirm] = useState(null);
  const [note, setNote] = useState('');
  const level = alarmLabel(r.requested_alarm_level);
  const now = area?.status ?? r.area_status;
  const facts = [
    [t('Location'), [areaOf(r), now && statusOf(now).label].filter(Boolean).join(' · ')],
    ...(area?.alarm_level ? [[t('Current level'), alarmLabel(area.alarm_level)]] : []),
    [t('Proposed level'), level],
    [t('Asked by'), askedBy(r)],
    [t('Reason'), r.justification || t('No reason given')],
  ];
  const history = [
    { at: r.created_at, title: t('{level} requested', { level }), sub: askedBy(r), tone: 'accent' },
    r.reviewed_at && {
      at: r.reviewed_at,
      title: r.status === 'approved'
        ? t('Approved by BFP')
        : r.status === 'rejected'
          ? t('Rejected by BFP')
          : r.status === 'cancelled' ? t('Cancelled before BFP answered') : t('Reviewed by BFP'),
      sub: r.review_notes || null,
      tone: r.status === 'approved' ? 'ok' : 'quiet',
    },
    r.executed_at && { at: r.executed_at, title: t('Alarm set to {level}', { level }), sub: t('For every organization on this incident'), tone: 'live' },
  ].filter(Boolean);
  const status = statusChip({ type: 'alarm', r });
  const waiting = isOpen(r);

  return (
    <div className="rpl-page rpl-incident">
      <BackButton onClick={onBack}>{t('All requests')}</BackButton>
      <PageHeader
        eyebrow={t('From {askedBy} · {clock}', { askedBy: askedBy(r), clock: clock(r.created_at) })}
        title={t('Alarm escalation · {level}', { level })}
        description={area?.alarm_level
          ? t('For {area} · now {alarm}', { area: areaOf(r), alarm: alarmLabel(area.alarm_level) })
          : t('For {area}', { area: areaOf(r) })}
      />

      <div className="rpl-incident-grid">
        <section className="rpl-panel rpl-request-card" aria-labelledby="rpl-request-title">
          <div className="rpl-decision-head">
            <h2 className="rpl-decision-title" id="rpl-request-title">{t('Escalation')}</h2>
            <StatusChip {...status} />
          </div>
          <Facts rows={facts} />
          <History items={history} />
        </section>

        <section className="rpl-panel rpl-decision" aria-labelledby="rpl-reply-title">
          <h2 className="rpl-decision-title" id="rpl-reply-title">{decides && waiting ? t('Your reply') : t('Answer')}</h2>
          {waiting && decides ? (
            <div className="rpl-reply-actions">
              <button type="button" className="rpl-button rpl-button--primary rpl-button--run" onClick={() => { setNote(''); setConfirm('set'); }}>{t('Set {level}', { level })}
              </button>
              <div className="rpl-reply-row">
                <button type="button" className="rpl-button rpl-button--secondary" onClick={() => { setNote(''); setConfirm('decline'); }}>{t('Decline')}</button>
              </div>
              <div className="rpl-alert rpl-alert--info">
                <span className="rpl-alert-mark" aria-hidden="true">i</span>
                <p className="rpl-alert-body">{t('Only {org} sets the alarm level. Setting it updates {area} for every organization.', { org: orgName, area: areaOf(r) })}</p>
              </div>
            </div>
          ) : r.status === 'pending' && !waiting ? (
            <div className="rpl-alert">
              <span className="rpl-alert-mark" aria-hidden="true"><Mark name="slash" /></span>
              <div className="rpl-alert-text">
                <p className="rpl-alert-title">{t('Not answered')}</p>
                <p className="rpl-alert-body">{t('The incident ended before this was answered.')}</p>
              </div>
            </div>
          ) : waiting ? (
            <div className="rpl-alert rpl-alert--info">
              <Icon name="visibility" />
              <div className="rpl-alert-text">
                <p className="rpl-alert-title">{t('Waiting on BFP')}</p>
                <p className="rpl-alert-body">{t('Only BFP sets the alarm level: a BFP Coordinator on the mobile app, or the BFP Admin here. Setting it updates {area} for every organization.', { area: areaOf(r) })}</p>
              </div>
            </div>
          ) : r.status === 'cancelled' ? (
            <div className="rpl-alert">
              <span className="rpl-alert-mark" aria-hidden="true"><Mark name="slash" /></span>
              <div className="rpl-alert-text">
                <p className="rpl-alert-title">{t('Cancelled')}{r.reviewed_at ? ` · ${clock(r.reviewed_at)}` : ''}</p>
                <p className="rpl-alert-body">
                  {r.review_notes || t('Taken back before BFP answered. The alarm level was not changed.')}
                </p>
              </div>
            </div>
          ) : (
            <div className={`rpl-alert ${r.status === 'approved' ? 'rpl-alert--ok' : ''}`}>
              <span className="rpl-alert-mark" aria-hidden="true"><Mark name={r.status === 'approved' ? 'check' : 'slash'} /></span>
              <div className="rpl-alert-text">
                <p className="rpl-alert-title">
                  {status.label}{' '}{t('by BFP')}{r.reviewed_at ? ` · ${clock(r.reviewed_at)}` : ''}
                </p>
                <p className="rpl-alert-body">
                  {r.review_notes || (r.status === 'approved' ? t('{area} is at {level}.', { area: areaOf(r), level }) : t('The alarm level was not changed.'))}
                </p>
              </div>
            </div>
          )}
          {withdraws && r.status !== 'approved' && (
            <div className="rpl-reply-row">
              {r.status === 'pending' && (
                <button type="button" className="rpl-button rpl-button--secondary" onClick={() => { setNote(''); setConfirm('cancel'); }}>{t('Cancel escalation')}</button>
              )}
              <button type="button" className="rpl-button rpl-button--danger" onClick={() => setConfirm('delete')}>{t('Delete escalation')}</button>
            </div>
          )}
          {onOpenIncident && area && (
            <button type="button" className="rpl-button rpl-button--secondary" onClick={() => onOpenIncident(r.area_id)}>{t('Open incident')}
            </button>
          )}
        </section>
      </div>

      <ConfirmDialog
        open={confirm === 'set'}
        eyebrow={t('{areaOf} · requested by {askedBy}', { areaOf: areaOf(r), askedBy: askedBy(r) })}
        title={t('Set {areaOf} to {level}?', { areaOf: areaOf(r), level })}
        description={t('Every organization sees the new level at once.')}
        confirmLabel={t('Set {level}', { level })}
        onClose={() => setConfirm(null)}
        onConfirm={async () => {
          await api.alarmRequestExecute(r.id, null);
          setConfirm(null);
          onDecided?.(t('{area} is now at {level}', { area: areaOf(r), level }));
        }}
      />
      <ConfirmDialog
        open={confirm === 'decline'}
        eyebrow={t('{areaOf} · requested by {askedBy}', { areaOf: areaOf(r), askedBy: askedBy(r) })}
        title={t('Decline {level} for {areaOf}?', { level, areaOf: areaOf(r) })}
        description={t('The alarm level stays as it is. Say why, so the organization on scene knows.')}
        confirmLabel={t('Decline')}
        destructive
        onClose={() => setConfirm(null)}
        onConfirm={async () => {
          await api.alarmRequestReject(r.id, note.trim() || null);
          setConfirm(null);
          onDecided?.(t('Declined {level} for {area}', { level, area: areaOf(r) }));
        }}
      >
        <label className="rpl-field">
          <span className="rpl-field-label">{t('Reason (optional)')}</span>
          <textarea rows={3} value={note} onChange={(e) => setNote(e.target.value)} maxLength={1000} />
        </label>
      </ConfirmDialog>
      <ConfirmDialog
        open={confirm === 'cancel'}
        eyebrow={t('{areaOf} · requested by {askedBy}', { areaOf: areaOf(r), askedBy: askedBy(r) })}
        title={t('Cancel the escalation to {level}?', { level })}
        description={t('BFP stops seeing it as waiting. It stays in History as Cancelled.')}
        confirmLabel={t('Cancel escalation')}
        cancelLabel={t('Keep it')}
        onClose={() => setConfirm(null)}
        onConfirm={async () => {
          await api.alarmRequestCancel(r.id, note.trim() || null);
          setConfirm(null);
          onDecided?.(t('Cancelled the escalation to {level} on {area}', { level, area: areaOf(r) }));
        }}
      >
        <label className="rpl-field">
          <span className="rpl-field-label">{t('Reason (optional)')}</span>
          <textarea rows={3} value={note} onChange={(e) => setNote(e.target.value)} maxLength={1000} />
        </label>
      </ConfirmDialog>
      <ConfirmDialog
        open={confirm === 'delete'}
        eyebrow={t('{areaOf} · requested by {askedBy}', { areaOf: areaOf(r), askedBy: askedBy(r) })}
        title={t('Delete the escalation to {level}?', { level })}
        description={t('It is removed for every organization and cannot be brought back.')}
        confirmLabel={t('Delete escalation')}
        cancelLabel={t('Keep it')}
        destructive
        onClose={() => setConfirm(null)}
        onConfirm={async () => {
          await api.alarmRequestDelete(r.id);
          setConfirm(null);
          onDeleted?.(t('Deleted the escalation to {level} on {area}', { level, area: areaOf(r) }));
        }}
      />
    </div>
  );
}
