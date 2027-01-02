import { useEffect, useLayoutEffect, useRef, useState } from 'react';

import { consoleOf, governsAll, soundCategories } from '../lib/access.js';
import { otherCity } from '../lib/cities.js';
import { floods } from '../lib/flood.js';
import { play, slideOpen } from '../lib/motion.js';
import { useLiveFeed } from '../live/LiveFeed.jsx';
import { useFirstReport } from '../live/useFirstReport.js';
import { CATEGORY_LABEL, categoriesOf } from '../sound/cues.js';
import { useConsole } from './ConsoleShell.jsx';
import Cautions from './incidents/Cautions.jsx';
import FirstPhoto from './incidents/FirstPhoto.jsx';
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
import { fireName, placeOf } from '../lib/place.js';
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

/* The strip slides open above the page, and so does each alert that joins it
 * (v1.12.63). Over a map it only drops in: a map that shrinks bit by bit is
 * drawn again each time. */
const DROP = [{ opacity: 0, transform: 'translateY(-12px)' }, { opacity: 1, transform: 'none' }];

function Strip({ overMap, children }) {
  const box = useRef(null);
  useLayoutEffect(() => {
    if (overMap) play(box.current, DROP);
    else slideOpen(box.current, { marginBottom: '0px' });
    box.current.dataset.up = '';
  }, []);
  return <section ref={box} className="rpl-alarms" role="alert" aria-live="assertive">{children}</section>;
}

function Slot({ overMap, children }) {
  const box = useRef(null);
  useLayoutEffect(() => {
    // The strip brings down what it opens with.
    if (!('up' in box.current.parentElement.dataset)) return;
    if (overMap) play(box.current, DROP);
    else slideOpen(box.current, { marginBottom: '-12px' });
  }, []);
  return <div ref={box}>{children}</div>;
}

/* A fire that rings: the photo it was reported with, what it is and where (its
 * `city` too, where that isn't the organization's own), and its answers. Its
 * edge pulses until one is given. */
function Ringing({ inc, city, heard, now, onOpen, onShowOnMap, onStop }) {
  const told = useFirstReport(inc);
  return (
    <div className="rpl-alarm is-ringing">
      <FirstPhoto fire={inc} report={told?.report} reading={!told} />
      <div className="rpl-alarm-text">
        <p className="rpl-alarm-eyebrow">{t('New incident ·')}{' '}{heard}{' '}{t('sound playing')}</p>
        <p className="rpl-alarm-title">{kindOf(inc)}{' '}{t('reported —')}{' '}{fireName(inc.designation)}</p>
        <p className="rpl-alarm-body">
          {[city, reportsOf(inc), statusLabel(inc.status)].filter(Boolean).join(' · ')} ·{' '}
          <span title={new Date(inc.reported_at).toLocaleString()}>
            {clock(inc.reported_at)}, {ago(inc.reported_at, now)}
          </span>{t('. Opening it stops the sound; it doesn’t acknowledge it.')}</p>
        <Cautions of={inc} />
      </div>
      <span className="rpl-alarm-loop">
        <img src="/icons/volume.svg" alt="" width="16" height="16" />{t('Looping until answered')}</span>
      <button type="button" className="rpl-text-button" onClick={onStop}>{t('Stop the sound')}</button>
      {placeOf(inc) && (
        <button type="button" className="rpl-button rpl-button--secondary" onClick={onShowOnMap}>{t('Show on map')}</button>
      )}
      <button type="button" className="rpl-button rpl-button--primary" onClick={onOpen}>{t('Open incident')}</button>
    </div>
  );
}

/* The incidents still ringing, on top of every screen until each is answered;
 * for whoever sets the alarm level, each new request to raise one (v1.12.62);
 * when the console has lost the server, that none can ring (v1.12.61); and for
 * the central hub, many new fires in one city at once (v1.12.75; lib/flood.js).
 *
 * Opening one answers it and takes the admin to it; Acknowledge answers it in
 * place. It also says when the alarm cannot be heard — the browser holds sound
 * back until someone clicks the page — and offers desktop alerts for when the
 * console is behind another window.
 *
 * `hasCard`, on the live map: whether a ringing fire has a card there already
 * (map/useNewFires.js). */
export default function AlarmBanner({ onOpen, onOpenRequest, onShowOnMap, overMap, hasCard }) {
  const {
    incidents, alarms, acknowledge, raises, dismissRaise, asks, dismissAsk, silent, refresh,
  } = useLiveFeed();
  const { console: access, org } = useConsole() ?? {};
  const sounding = soundCategories(access ?? consoleOf(null));
  const alarm = useAlarmSettings();
  const [now, setNow] = useState(Date.now);
  const canSound = useSoundUnlocked();

  useTitleFlash(alarms.length);

  // Keep "n min ago" honest while the banner is up.
  const flooded = governsAll(access) ? floods(incidents) : [];
  const timed = alarms.length + asks.length + flooded.length;
  useEffect(() => {
    if (!timed) return undefined;
    setNow(Date.now());
    const timer = setInterval(() => setNow(Date.now()), 20_000);
    return () => clearInterval(timer);
  }, [timed]);

  const told = hasCard ? alarms.filter((inc) => !hasCard(inc)) : alarms;
  const muffled = (alarms.length + asks.length + raises.length > 0) && !canSound;
  const shown = told.length + raises.length + asks.length + flooded.length;
  if (!shown && !silent && !muffled) return null;

  const many = told.length > 1;

  // REPLIT (MAIN) 10 · A21 (865:1722): each ringing Area as a live-tinted
  // card — what came in and where, that its sound is looping, and Open
  // incident. Opening it stops the sound; it does not acknowledge the Area
  // (that is a separate act in the incident). "Stop the sound" silences it
  // without leaving the page.
  return (
    <Strip key={overMap ? 'map' : 'page'} overMap={overMap}>
      {silent && (
        <Slot overMap={overMap}>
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
        </Slot>
      )}
      {flooded.map(({ city, count }) => (
        <Slot overMap={overMap} key={`flood-${city}`}>
          <div className="rpl-alert rpl-alert--warn">
            <span className="rpl-alert-mark" aria-hidden="true">!</span>
            <div className="rpl-alert-text">
              <p className="rpl-alert-title">{t('{count} new fires in {city} within 10 minutes', { count, city })}</p>
              <p className="rpl-alert-body">{t('It may be one big fire, or false reports from many accounts. Compare their photos and who sent them.')}</p>
            </div>
          </div>
        </Slot>
      ))}
      {asks.map((r) => (
        <Slot overMap={overMap} key={alarmKey(r)}>
          <div className="rpl-alarm is-request">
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
        </Slot>
      ))}
      {raises.map((inc) => (
        <Slot overMap={overMap} key={`raise-${inc.id}`}>
          <div className="rpl-alarm is-raise">
            <span className="rpl-alarm-plate"><Icon name="volume" /></span>
            <div className="rpl-alarm-text">
              <p className="rpl-alarm-eyebrow">{t('Alarm raised')}</p>
              <p className="rpl-alarm-title">{t('{level}: {fire}', { level: alarmLabel(inc.alarm_level), fire: fireName(inc.designation) })}</p>
            </div>
            <button type="button" className="rpl-text-button" onClick={() => dismissRaise(inc.id)}>{t('Dismiss')}</button>
            <button type="button" className="rpl-button" onClick={() => { dismissRaise(inc.id); onOpen(inc.id); }}>{t('Open incident')}</button>
          </div>
        </Slot>
      ))}
      {many && (
        <Slot overMap={overMap}>
          <div className="rpl-alarms-head">
            <span>{told.length}{' '}{t('new incidents are ringing')}</span>
            <button
              type="button"
              className="rpl-text-button"
              onClick={() => acknowledge(told.map((inc) => inc.id))}
            >{t('Stop every sound')}</button>
          </div>
        </Slot>
      )}
      {told.map((inc) => (
        <Slot overMap={overMap} key={inc.id}>
          <Ringing
            inc={inc}
            city={otherCity(inc, org?.profile ?? access?.organization)}
            // The sound this Admin hears for it: its own agency's (lib/access.js).
            heard={categoriesOf(inc).filter((c) => sounding.includes(c)).map((c) => CATEGORY_LABEL[c]).join(' · ') || kindOf(inc)}
            now={now}
            // Answered here too: its page may be the one that is open.
            onOpen={() => { acknowledge(inc.id); onOpen(inc.id); }}
            onShowOnMap={() => onShowOnMap(inc.id)}
            onStop={() => acknowledge(inc.id)}
          />
        </Slot>
      ))}

      {(muffled || (shown > 0 && alarm.permission === 'default')) && (
        <div className="rpl-alarms-hints">
          {muffled && (
            <p>{t('The browser is blocking the alarm sound. Click anywhere to let it ring.')}</p>
          )}
          {shown > 0 && alarm.permission === 'default' && (
            <p>{t('Want an alert when this tab is in the background?')}{' '}
              <button type="button" className="rpl-text-button" onClick={askDesktopPermission}>{t('Turn on desktop alerts')}</button>
            </p>
          )}
        </div>
      )}
    </Strip>
  );
}
