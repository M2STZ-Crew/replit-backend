import {
  createContext, useCallback, useContext, useEffect, useMemo, useRef, useState,
} from 'react';

import { api } from '../api/client.js';
import { useAuth } from '../auth.jsx';
import { actsOn, consoleOf, soundCategories } from '../lib/access.js';
import {
  CATCH_UP_MS,
  isAcknowledged,
  notifyDesktop,
  notifyDesktopRaised,
  recordAcknowledged,
} from '../sound/alarm.js';
import { announce, stopCues } from '../sound/cues.js';
import { alarmRank, isRaise } from '../lib/alarmStatus.js';
import { openLiveSocket, useLiveEvents } from './socket.js';

/// The live incident feed behind the console's red badges and sounds
/// (Master Context v10, Sections 2.8 and 2.9).
///
/// Polls /incidents on the Section 6 cadence (10–15 s). An incident this session
/// has not seen before plays its category's cue, and then keeps ringing on the
/// repeat interval until it is acknowledged (sound/alarm.js). The first load
/// does not ring for everything open: only for incidents reported in the last
/// half hour that this browser never acknowledged, so a reload cannot silence
/// an alarm nobody answered.
///
/// "New since you last looked" is per surface: each screen records when it was
/// last viewed, in localStorage so it survives a reload.
///
/// An organisation's Admin is alarmed only by incidents routed to it — that
/// asked for its agency — and hears its own agency's sound (PRD v14 §4.13.1;
/// A00: every Admin sees every incident, acts where it was asked).
///
/// v1.12.49 ("Staff loud, residents quiet"): when BFP raises the alarm on an
/// incident routed to this Admin it plays the sound once and says so until it
/// is dismissed — never to whoever raised it.

const POLL_MS = 12_000;
const SEEN_KEY = 'replit.seen.v1';

const LiveFeedContext = createContext(null);

/// How often a still-unanswered alarm's desktop alert is shown again.
const DESKTOP_AGAIN_MS = 30 * 1000;

function readSeen() {
  try {
    return JSON.parse(localStorage.getItem(SEEN_KEY) || '{}');
  } catch {
    return {};
  }
}

export function LiveFeedProvider({ children }) {
  const { user } = useAuth() ?? {};
  const access = useMemo(() => consoleOf(user), [user]);
  const accessRef = useRef(access);
  accessRef.current = access;
  const meRef = useRef(user?.id);
  meRef.current = user?.id;
  // Each incident's level at the last poll, and the raises not yet dismissed.
  const levels = useRef(new Map());
  const [raisedIds, setRaisedIds] = useState([]);
  const [incidents, setIncidents] = useState([]);
  const [stats, setStats] = useState(null);
  const [loaded, setLoaded] = useState(false);
  // Whether the latest poll failed, and when the feed last arrived. A failed
  // poll keeps the last list on screen but must say so (10 · A82): a stale
  // list read as a live one is worse than an error.
  const [failed, setFailed] = useState(false);
  // Why no new fire can ring here, once three polls in a row have failed: said
  // on top of every page (AlarmBanner) until one arrives (v1.12.61).
  const [silent, setSilent] = useState(null);
  const missed = useRef(0);
  const [loadedAt, setLoadedAt] = useState(null);
  const [seenAt, setSeenAt] = useState(readSeen);
  // Incidents ringing until acknowledged, newest first.
  const [alarmIds, setAlarmIds] = useState([]);
  const known = useRef(null);

  const refresh = useCallback(async () => {
    let why = null;
    const [list, s] = await Promise.all([
      api.incidents({ limit: 200 }).catch((e) => { why = e; return null; }),
      api.incidentStats().catch(() => null),
    ]);
    if (list) {
      let ring;
      const ours = (inc) => actsOn(accessRef.current, inc);
      if (known.current) {
        const fresh = list.filter((inc) => !known.current.has(inc.id));
        ring = fresh.filter((inc) => !isAcknowledged(inc.id) && ours(inc));
        notifyDesktop(ring);
      } else {
        known.current = new Set();
        const now = Date.now();
        ring = list.filter((inc) => !isAcknowledged(inc.id) && ours(inc)
          && now - new Date(inc.reported_at).getTime() < CATCH_UP_MS);
      }
      list.forEach((inc) => known.current.add(inc.id));
      // BFP raised the alarm on one of ours since the last poll.
      const raised = list.filter((inc) => {
        if (!levels.current.has(inc.id)) return false;
        const before = levels.current.get(inc.id);
        return isRaise(inc.alarm_level)
          && alarmRank(inc.alarm_level) > alarmRank(before)
          && inc.alarm_level_set_by !== meRef.current
          && ours(inc);
      });
      levels.current = new Map(list.map((inc) => [inc.id, inc.alarm_level]));
      if (raised.length) {
        // A ringing new incident's loop already sounds.
        if (!ringing.current.length) announce(raised, soundCategories(accessRef.current));
        notifyDesktopRaised(raised);
      }
      // An incident that has left the feed (closed, rejected, merged) stops ringing.
      const live = new Set(list.map((inc) => inc.id));
      setAlarmIds((prev) => {
        const added = ring.map((inc) => inc.id).filter((id) => !prev.includes(id));
        const next = [...added, ...prev].filter((id) => live.has(id));
        return next.length === prev.length && next.every((id, i) => id === prev[i]) ? prev : next;
      });
      setRaisedIds((prev) => {
        const next = [...new Set([...raised.map((inc) => inc.id), ...prev])].filter((id) => live.has(id));
        return next.length === prev.length && next.every((id, i) => id === prev[i]) ? prev : next;
      });
      setIncidents(list);
      setLoaded(true);
      setFailed(false);
      missed.current = 0;
      setSilent(null);
      setLoadedAt(new Date().toISOString());
    } else {
      setFailed(true);
      missed.current += 1;
      if (missed.current >= 3) setSilent((was) => (was?.status === why.status ? was : why));
    }
    if (s) setStats(s);
  }, []);

  useEffect(() => {
    refresh();
    const timer = setInterval(refresh, POLL_MS);
    return () => clearInterval(timer);
  }, [refresh]);

  // What happens on the phones shows here within a second (v1.12.53).
  useEffect(() => (user ? openLiveSocket() : undefined), [user]);
  useLiveEvents(refresh);

  const markSeen = useCallback((surface) => {
    setSeenAt((prev) => {
      const next = { ...prev, [surface]: new Date().toISOString() };
      try {
        localStorage.setItem(SEEN_KEY, JSON.stringify(next));
      } catch {
        /* ignore — badges just reset on reload */
      }
      return next;
    });
  }, []);

  const alarms = useMemo(
    () => alarmIds.map((id) => incidents.find((inc) => inc.id === id)).filter(Boolean),
    [alarmIds, incidents],
  );

  const raises = useMemo(
    () => raisedIds.map((id) => incidents.find((inc) => inc.id === id)).filter(Boolean),
    [raisedIds, incidents],
  );
  const dismissRaise = useCallback((id) => {
    setRaisedIds((prev) => prev.filter((r) => r !== id));
  }, []);

  const acknowledge = useCallback((ids) => {
    const list = Array.isArray(ids) ? ids : [ids];
    recordAcknowledged(list);
    stopCues();
    setAlarmIds((prev) => {
      const next = prev.filter((id) => !list.includes(id));
      return next.length === prev.length ? prev : next;
    });
  }, []);

  // PRD v14 §4.13.1: a true loop. While anything is unanswered its sounds play
  // back to back, with no gap to miss them in, until an admin answers it
  // (acknowledge stops the sound at once). The loop reads the alarms through a
  // ref, so an alarm that joins is heard on the next pass, and a 12 s poll
  // does not restart it. A desktop alert is shown again every 30 s.
  const ringing = useRef(alarms);
  ringing.current = alarms;
  const anyRinging = alarms.length > 0;
  useEffect(() => {
    if (!anyRinging) return undefined;
    let alive = true;
    let timer = null;
    let desktopAt = Date.now();
    const ring = async () => {
      const seconds = await announce(ringing.current, soundCategories(accessRef.current));
      if (!alive) return;
      if (Date.now() - desktopAt >= DESKTOP_AGAIN_MS) {
        notifyDesktop(ringing.current, { again: true });
        desktopAt = Date.now();
      }
      // Nothing could sound (muted, or audio not unlocked yet): look again soon.
      timer = setTimeout(ring, seconds > 0 ? seconds * 1000 : 1000);
    };
    ring();
    return () => {
      alive = false;
      clearTimeout(timer);
      stopCues();
    };
  }, [anyRinging]);

  const newSince = useCallback(
    (iso) => {
      const t = iso ? new Date(iso).getTime() : 0;
      return incidents.filter((inc) => new Date(inc.reported_at).getTime() > t);
    },
    [incidents],
  );

  return (
    <LiveFeedContext.Provider
      value={{
        incidents, stats, loaded, failed, silent, loadedAt, seenAt, markSeen, newSince, refresh, alarms, acknowledge,
        raises, dismissRaise,
      }}
    >
      {children}
    </LiveFeedContext.Provider>
  );
}

export function useLiveFeed() {
  return useContext(LiveFeedContext);
}

/// For a screen that counts as "viewing" a surface. Returns when the surface
/// was last viewed *before* this visit — cards newer than that are drawn as new
/// — and records this visit on entry and again on leaving, so anything that
/// arrived while the operator was looking is not counted against them later.
export function useSurfaceVisit(surface) {
  const { seenAt, markSeen } = useLiveFeed();
  const [previous] = useState(() => seenAt[surface] ?? null);
  useEffect(() => {
    markSeen(surface);
    return () => markSeen(surface);
  }, [surface, markSeen]);
  return previous;
}
