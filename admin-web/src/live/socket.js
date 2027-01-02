import { useEffect, useRef } from 'react';

import { currentToken, liveSocketUrl } from '../api/client.js';
import { OWN, tellsOf } from './news.js';

/* The server's live channel, as the app hears it (v1.12.53; 26 Nov 2026:
 * "the web isn't fast when getting info"; answered "Live, within a
 * second"). Every incident change goes out on map:areas, and every alarm
 * escalation on agency:bfp; requests and who is away from the console on
 * role:admin (v1.12.57). An Admin may listen to all three, and to one
 * incident's own channel while its page is open. A message only says
 * "something changed": each screen reads again what it shows, so what it
 * shows is always the server's. A channel the server refuses leaves the
 * others open. If the connection drops it comes back after a pause, and the
 * screens' own checks go on meanwhile.
 *
 * The server asks every half a minute whether the console is still awake, and
 * counts on it ringing only while it answers (v1.12.76). */

const EVENT = 'replit:live';
const CHANNELS = ['map:areas', 'agency:bfp', 'role:admin'];
const QUIET = new Set(['ping', 'pong', 'connected', 'subscribed', 'unsubscribed', 'error']);

const watched = new Set();
let open = null;

function say(action, channel, to = open) {
  if (to?.readyState === 1) to.send(JSON.stringify({ action, channel }));
}

/// A browser puts a page to sleep that nobody has looked at for a while (Edge
/// after 15 minutes), and then it hears no new fire; but not one that holds a
/// lock. Returns what lets go of it.
function stayAwake() {
  let letGo;
  const signedIn = new Promise((done) => { letGo = done; });
  globalThis.navigator?.locks
    ?.request('replit-admin-awake', { mode: 'shared' }, () => signedIn)
    .catch(() => { /* a browser that gives no lock */ });
  return letGo;
}

/// Whether the incident [id] is on screen now.
export const isFollowed = (id) => watched.has(`incident:${id}`);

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
  const letGo = stayAwake();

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
      say('ping');
      [...CHANNELS, ...watched].forEach((channel) => say('subscribe', channel));
    };
    socket.onmessage = (frame) => {
      let message = null;
      try { message = JSON.parse(frame.data); } catch { return; }
      if (message?.type === 'ping') say('ping', undefined, socket);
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
    letGo();
    clearTimeout(retry);
    try { socket?.close(); } catch { /* already closed */ }
  };
}

function useMessages(isMine, onChange) {
  const now = useRef(null);
  now.current = { isMine, onChange };
  useEffect(() => {
    let timer = null;
    const heard = (event) => {
      if (!event.detail || !now.current.isMine(event.detail)) return;
      // The first starts the wait and the rest join it, so a run of answers
      // still shows as it comes in.
      timer ??= setTimeout(() => { timer = null; now.current.onChange?.(); }, 300);
    };
    window.addEventListener(EVENT, heard);
    return () => { clearTimeout(timer); window.removeEventListener(EVENT, heard); };
  }, []);
}

/// Calls [onChange] (at most every 300 ms) when the server says something
/// changed: anything but one incident's own news, or only messages of the
/// [types] named.
export function useLiveEvents(onChange, ...types) {
  useMessages(({ type }) => (types.length ? types.includes(type) : !OWN.has(type)), onChange);
}

/// Follows one incident while [id] is on screen, to its very end: calls
/// [onChange] at each stage, also those after it has left the live feed.
export function useIncidentNews(id, onChange) {
  useIncidentChannel(id);
  useMessages((message) => tellsOf(message, id), onChange);
}
