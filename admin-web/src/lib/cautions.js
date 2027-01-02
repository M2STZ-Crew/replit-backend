import { t } from '../i18n/i18n.jsx';
import { distanceText } from './place.js';

// A place that is as exact as this needs no word (app/services/report_facts.py).
const EXACT_M = 200;

const day = new Intl.DateTimeFormat('en-PH', { timeZone: 'Asia/Manila', day: 'numeric', month: 'short' });
const clock = new Intl.DateTimeFormat('en-PH', { timeZone: 'Asia/Manila', hour: 'numeric', minute: '2-digit' });

/// "2:05 PM", or "Jan 1, 2:05 PM" when that was another day.
function when(at, now) {
  const time = clock.format(at);
  return day.format(at) === day.format(now) ? time : `${day.format(at)}, ${time}`;
}

/* What to know before relying on a fire's reports, or on one of them (server
 * v1.12.74; the app's cards say the same): that its place may be far off, was put
 * on the map by hand or came from a fake-GPS app (v1.12.75), and when it was
 * written, had it waited for a signal. */
export function cautions(x, now = new Date()) {
  const off = x.place_exact_to_m ?? x.device_gps_accuracy_m ?? 0;
  const place = x.place_mocked
    ? t('Place comes from a fake-GPS app')
    : x.place_by_hand
      ? t('Place set on the map by hand')
      : off > EXACT_M ? t('Place may be {distance} off', { distance: distanceText(off) }) : null;
  const time = x.written_at
    ? t('Written {when}, sent later', { when: when(new Date(x.written_at), now) })
    : null;
  return [place && { icon: 'location-searching', text: place }, time && { icon: 'schedule', text: time }].filter(Boolean);
}
