import { useEffect, useState } from 'react';

import { consoleOf, soundCategories } from '../lib/access.js';
import { useLiveFeed } from '../live/LiveFeed.jsx';
import { CATEGORY_LABEL, categoriesOf } from '../sound/cues.js';
import { useConsole } from './ConsoleShell.jsx';
import Icon from './ui/Icon.jsx';
import {
  askDesktopPermission,
  kindOf,
  reportsOf,
  statusLabel,
  useAlarmSettings,
  useSoundUnlocked,
} from '../sound/alarm.js';
import { t } from '../i18n/i18n.jsx';
import { fireName } from '../lib/place.js';
import { alarmKey, senderOf } from '../lib/requests.js';
import { alarmLabel } from '../lib/status.js';

const BASE_TITLE = typeof document !== 'undefined' ? document.title : 'RepLiT Admin';

function ago(iso, now) {
  const mins = Math.floor((now - new Date(iso).getTime()) / 60_000);
  if (mins < 1) return t('just now');
  if (mins < 60) return t('{mins} min ago', { mins });
  const hrs = Math.floor(mins / 60);
  return t('{hrs} h {mins} min ago', { hrs, mins: mins % 60 });
}

function clock(iso) {
  return new Date(iso).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' });
}

/// While anything is unanswered, the tab's title blinks with the count, so the
/// console is findable among other tabs and on the taskbar.
function useTitleFlash(count) {
  useEffect(() => {
    if (!count) return undefined;
    const alert = count === 1
      ? t('({count}) New incident', { count })
      : t('({count}) New incidents', { count });
    let lit = false;
    const flip = () => {
      lit = !lit;
      document.title = lit ? alert : BASE_TITLE;
    };
    flip();
    const timer = setInterval(flip, 1000);
    return () => {
      clearInterval(timer);
      document.title = BASE_TITLE;
    };
  }, [count]);
}

/* The incidents still ringing, on top of every screen until each is answered;
 * for whoever sets the alarm level, each new request to raise one (v1.12.62);
 * and, when the console has lost the server, that none can ring (v1.12.61).
 *
 * Opening one answers it and takes the admin to it; Acknowledge answers it in
 * place. It also says when the alarm cannot be heard — the browser holds sound
 * back until someone clicks the page — and offers desktop alerts for when the
 * console is behind another window. */
export default function AlarmBanner({ onOpen, onOpenRequest }) {
  const {
    alarms, acknowledge, raises, dismissRaise, asks, dismissAsk, silent, refresh,
  } = useLiveFeed();
  const { console: access } = useConsole() ?? {};
  const sounding = soundCategories(access ?? consoleOf(null));
  const alarm = useAlarmSettings();
  const [now, setNow] = useState(Date.now);
  const canSound = useSoundUnlocked();

  useTitleFlash(alarms.length);

  // Keep "n min ago" honest while the banner is up.
  const timed = alarms.length + asks.length;
  useEffect(() => {
    if (!timed) return undefined;
    setNow(Date.now());
    const timer = setInterval(() => setNow(Date.now()), 20_000);
    return () => clearInterval(timer);
  }, [timed]);

  if (!alarms.length && !raises.length && !asks.length && !silent) return null;

  const many = alarms.length > 1;

  // REPLIT (MAIN) 10 · A21 (865:1722): each ringing Area as a live-tinted
  // card — what came in and where, that its sound is looping, and Open
  // incident. Opening it stops the sound; it does not acknowledge the Area
  // (that is a separate act in the incident). "Stop the sound" silences it
  // without leaving the page.
  return (
    <section className="rpl-alarms" role="alert" aria-live="assertive">
      {silent && (
        <div className="rpl-alert rpl-alert--danger">
          <span className="rpl-alert-mark" aria-hidden="true">!</span>
          <div className="rpl-alert-text">
            <p className="rpl-alert-title">{t('New fires can’t reach this console')}</p>
            <p className="rpl-alert-body">
              {silent.status
                ? silent.message
                : t('Check your connection. Alerts with sound start again when the console reconnects.')}
            </p>
            <button type="button" className="rpl-text-button" onClick={refresh}>{t('Try again')}</button>
          </div>
        </div>
      )}
      {asks.map((r) => (
        <div className="rpl-alarm is-request" key={alarmKey(r)}>
          <span className="rpl-alarm-plate"><Icon name="escalate" /></span>
          <div className="rpl-alarm-text">
            <p className="rpl-alarm-eyebrow">{t('Alarm escalation requested')}</p>
            <p className="rpl-alarm-title">{t('{level}: {fire}', { level: alarmLabel(r.requested_alarm_level), fire: fireName(r.area_designation) })}</p>
            <p className="rpl-alarm-body">
              {[senderOf(r), r.requested_by_organization_name].filter(Boolean).join(' · ')} ·{' '}
              <span title={new Date(r.created_at).toLocaleString()}>
                {clock(r.created_at)}, {ago(r.created_at, now)}
              </span>
            </p>
          </div>
          <button type="button" className="rpl-text-button" onClick={() => dismissAsk(alarmKey(r))}>{t('Dismiss')}</button>
          <button type="button" className="rpl-button rpl-button--primary" onClick={() => onOpenRequest(alarmKey(r))}>{t('Open request')}</button>
        </div>
      ))}
      {raises.map((inc) => (
        <div className="rpl-alarm is-raise" key={`raise-${inc.id}`}>
          <span className="rpl-alarm-plate"><Icon name="volume" /></span>
          <div className="rpl-alarm-text">
            <p className="rpl-alarm-eyebrow">{t('Alarm raised')}</p>
            <p className="rpl-alarm-title">{t('{level}: {fire}', { level: alarmLabel(inc.alarm_level), fire: fireName(inc.designation) })}</p>
          </div>
          <button type="button" className="rpl-text-button" onClick={() => dismissRaise(inc.id)}>{t('Dismiss')}</button>
          <button type="button" className="rpl-button" onClick={() => { dismissRaise(inc.id); onOpen(inc.id); }}>{t('Open incident')}</button>
        </div>
      ))}
      {many && (
        <div className="rpl-alarms-head">
          <span>{alarms.length}{' '}{t('new incidents are ringing')}</span>
          <button
            type="button"
            className="rpl-text-button"
            onClick={() => acknowledge(alarms.map((inc) => inc.id))}
          >{t('Stop every sound')}</button>
        </div>
      )}
      {alarms.map((inc) => {
        const kind = kindOf(inc);
        // The sound this Admin hears for it: its own agency's (lib/access.js).
        const heard = categoriesOf(inc).filter((c) => sounding.includes(c)).map((c) => CATEGORY_LABEL[c]).join(' · ') || kind;
        return (
          <div className="rpl-alarm" key={inc.id}>
            <span className="rpl-alarm-plate"><Icon name="fire" /></span>
            <div className="rpl-alarm-text">
              <p className="rpl-alarm-eyebrow">{t('New incident ·')}{' '}{heard}{' '}{t('sound playing')}</p>
              <p className="rpl-alarm-title">{kind}{' '}{t('reported —')}{' '}{fireName(inc.designation)}</p>
              <p className="rpl-alarm-body">
                {reportsOf(inc)} · {statusLabel(inc.status)} ·{' '}
                <span title={new Date(inc.reported_at).toLocaleString()}>
                  {clock(inc.reported_at)}, {ago(inc.reported_at, now)}
                </span>{t('. Opening it stops the sound; it doesn’t acknowledge it.')}</p>
            </div>
            <span className="rpl-alarm-loop">
              <img src="/icons/volume.svg" alt="" width="16" height="16" />{t('Looping until answered')}</span>
            <button type="button" className="rpl-text-button" onClick={() => acknowledge(inc.id)}>{t('Stop the sound')}</button>
            <button type="button" className="rpl-button rpl-button--primary" onClick={() => onOpen(inc.id)}>{t('Open incident')}</button>
          </div>
        );
      })}

      {(timed > 0 || raises.length > 0) && (!canSound || alarm.permission === 'default') && (
        <div className="rpl-alarms-hints">
          {!canSound && (
            <p>{t('The browser is blocking the alarm sound. Click anywhere to let it ring.')}</p>
          )}
          {alarm.permission === 'default' && (
            <p>{t('Want an alert when this tab is in the background?')}{' '}
              <button type="button" className="rpl-text-button" onClick={askDesktopPermission}>{t('Turn on desktop alerts')}</button>
            </p>
          )}
        </div>
      )}
    </section>
  );
}
