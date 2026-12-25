import { useEffect, useRef } from 'react';

import { currentToken, liveSocketUrl } from '../api/client.js';

/* The server's live channel, as the app hears it (v1.12.53; 26 Nov 2026:
 * "the web isn't fast when getting info"; answered "Live, within a
 * second"). Every incident change goes out on map:areas, and every alarm
 * escalation on agency:bfp; requests and who is away from the console on
 * role:admin (v1.12.57). An Admin may listen to all three, and to one
 * incident's own channel while its page is open. A message only says
 * "something changed": each screen reads again what it shows, so what it
 * shows is always the server's. A channel the server refuses leaves the
 * others open. If the connection drops it comes back after a pause, and the
 * screens' own checks go on meanwhile. */

const EVENT = 'replit:live';
const CHANNELS = ['map:areas', 'agency:bfp', 'role:admin'];
const QUIET = new Set(['ping', 'pong', 'connected', 'subscribed', 'unsubscribed', 'error']);
// Frequent, and of one incident only: heard by a screen that asks for them by
// name, or every screen would read its lists again at each unit's GPS fix.
const OWN = new Set(['responder_location', 'roll_call', 'water_reading']);

const watched = new Set();
let open = null;

function say(action, channel) {
  if (open?.readyState === 1) open.send(JSON.stringify({ action, channel }));
}

/// Hears one incident's own channel while [id] is on screen.
export function useIncidentChannel(id) {
  useEffect(() => {
    if (!id) return undefined;
    const channel = `incident:${id}`;
    watched.add(channel);
    say('subscribe', channel);
    return () => { watched.delete(channel); say('unsubscribe', channel); };
  }, [id]);
}

/// Keeps one connection open while signed in; returns a stop function.
export function openLiveSocket() {
  let socket = null;
  let stopped = false;
  let wait = 2000;
  let retry = null;

  async function connect() {
    let token;
    try {
      token = await currentToken();
    } catch {
      schedule();
      return;
    }
    if (stopped || !token || typeof WebSocket === 'undefined') return;
    try {
      socket = new WebSocket(liveSocketUrl(token));
    } catch {
      schedule();
      return;
    }
    socket.onopen = () => {
      wait = 2000;
      open = socket;
      [...CHANNELS, ...watched].forEach((channel) => say('subscribe', channel));
    };
    socket.onmessage = (frame) => {
      let message = null;
      try { message = JSON.parse(frame.data); } catch { return; }
      if (!message || QUIET.has(message.type)) return;
      window.dispatchEvent(new CustomEvent(EVENT, { detail: message }));
    };
    socket.onclose = () => { socket = null; schedule(); };
    socket.onerror = () => { try { socket?.close(); } catch { /* closing */ } };
  }

  function schedule() {
    if (stopped) return;
    clearTimeout(retry);
    retry = setTimeout(connect, wait);
    wait = Math.min(wait * 2, 30000);
  }

  connect();
  return () => {
    stopped = true;
    clearTimeout(retry);
    try { socket?.close(); } catch { /* already closed */ }
  };
}

/// Calls [onChange] (at most every 300 ms) when the server says something
/// changed: anything but one incident's own news, or only messages of the
/// [types] named.
export function useLiveEvents(onChange, ...types) {
  const handler = useRef(onChange);
  handler.current = onChange;
  const wanted = types.join(' ');
  useEffect(() => {
    const names = wanted ? wanted.split(' ') : null;
    let timer = null;
    const heard = (event) => {
      const type = event.detail?.type;
      if (names ? !names.includes(type) : OWN.has(type)) return;
      // The first starts the wait and the rest join it, so a run of answers
      // still shows as it comes in.
      timer ??= setTimeout(() => { timer = null; handler.current?.(); }, 300);
    };
    window.addEventListener(EVENT, heard);
    return () => { clearTimeout(timer); window.removeEventListener(EVENT, heard); };
  }, [wanted]);
}
