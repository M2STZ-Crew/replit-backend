import {
  createContext, useCallback, useContext, useEffect, useMemo, useRef, useState,
} from 'react';

import { api } from '../api/client.js';
import { useAuth } from '../auth.jsx';
import { concerns, consoleOf, soundCategories } from '../lib/access.js';
import { alarmKey, decidesAlarms, isForUs, isOpen } from '../lib/requests.js';
import {
  CATCH_UP_MS,
  OPEN_INCIDENT_EVENT,
  closeDesktop,
  isAcknowledged,
  notifyDesktop,
  notifyDesktopRaised,
  notifyDesktopRequested,
  recordAcknowledged,
} from '../sound/alarm.js';
import { announce, categoriesOf, stopCues, unlock } from '../sound/cues.js';
import { alarmRank, isRaise } from '../lib/alarmStatus.js';
import { calledAt, keptQuiet, newIn, waitsForUs } from './news.js';
import { isFollowed, openLiveSocket, useLiveEvents } from './socket.js';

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
///
/// v1.12.62: that sound is a voice, "Fire escalated", and whoever sets the
/// alarm level hears "Fire escalation request" and sees who asks when someone
/// at a fire asks for a higher one. It stays on top until it is opened,
/// dismissed or answered by anyone; after a reload one of the last half hour is
/// told again, like an incident.

/// v1.12.63: `justIn` says which incidents have only just come in, for what
/// slides, glows or drops in as they do.
///
/// v1.12.65 (27 Dec 2026: "the sound isn't responsive to every cycle"): "New
/// incident" rings only while the incident is new to this Admin: it also ends
/// once their organization has acknowledged it, on a phone or on another
/// computer (live/news.js). `ended` holds the incidents of theirs that have
/// just left the feed, for a word on how (components/EndedToast.jsx).
///
/// v1.12.69 (27 Dec 2026, answered "Yes, without a sound"): a fire of another
/// city is listed without ringing, counting or being told of. It rings like a
/// new one from the moment it alerts this station: nobody there answered, its
/// alarm went up, or someone asked for more units.
///
/// v1.12.71: so does one that asked for other agencies, once a later report or
/// its reporter asks for this Admin's. It was in the list, and nothing rang.

const POLL_MS = 12_000;
const JUST_IN_MS = 4000;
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
  // The keys of the escalation requests told so far (null until the first
  // read), and those still waiting that were not dismissed.
  const told = useRef(null);
  const [asks, setAsks] = useState([]);
  // What is still to be said aloud: at once, or between two passes of the loop
  // when a fire is ringing.
  const lines = useRef([]);
  // The last list of incidents, and those that left it, told one at a time.
  const lastList = useRef([]);
  const toldEnds = useRef(new Set());
  const [ended, setEnded] = useState([]);
  const dropEnded = useCallback(() => setEnded((prev) => prev.slice(1)), []);
  const speak = useCallback(() => {
    if (!lines.current.length || ringing.current.length) return;
    announce([], soundCategories(accessRef.current), lines.current.splice(0));
  }, []);
  useEffect(() => { unlock(); }, []);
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
  // The fires that weren't this Admin's business at the last poll, and those of
  // them that are another city's, which had not alerted this station.
  const quiet = useRef(new Set());
  const elsewhere = useRef(new Set());
  // When each incident came in while this console was open.
  const cameIn = useRef(new Map());
  const justIn = useCallback((id) => Date.now() - (cameIn.current.get(id) ?? 0) < JUST_IN_MS, []);

  const asked = useRef(0);
  const answered = useRef(0);
  const refresh = useCallback(async () => {
    asked.current += 1;
    const mine = asked.current;
    let why = null;
    const [rows, s, pending] = await Promise.all([
      api.incidents({ limit: 200 }).catch((e) => { why = e; return null; }),
      api.incidentStats().catch(() => null),
      decidesAlarms(accessRef.current) ? api.alarmRequests('pending').catch(() => null) : null,
    ]);
    // An answer overtaken by a later one would bring back a fire that is out.
    if (mine < answered.current) return;
    answered.current = mine;
    if (Array.isArray(pending)) {
      const open = pending.filter((r) => isOpen(r) && isForUs(r));
      const waits = new Set(open.map(alarmKey));
      const fresh = open.filter((r) => r.requested_by !== meRef.current && !isAcknowledged(alarmKey(r))
        && (told.current
          ? !told.current.has(alarmKey(r))
          : Date.now() - new Date(r.created_at).getTime() < CATCH_UP_MS));
      told.current?.forEach((key) => { if (!waits.has(key)) closeDesktop(key); });
      told.current = new Set([...(told.current ?? []), ...waits]);
      if (fresh.length) {
        lines.current.push({ voice: 'alarm_request', categories: ['fire'] });
        notifyDesktopRequested(fresh);
      }
      setAsks((prev) => {
        const next = [...fresh, ...prev].filter((r) => waits.has(alarmKey(r)));
        return next.length === prev.length && next.every((r, i) => r === prev[i]) ? prev : next;
      });
    }
    let ring = [];
    const list = rows && keptQuiet(rows, elsewhere.current);
    if (list) {
      const ours = (inc) => concerns(accessRef.current, inc);
      if (known.current) {
        const fresh = newIn(accessRef.current, list, known.current, quiet.current);
        fresh.forEach((inc) => cameIn.current.set(inc.id, Date.now()));
        ring = fresh.filter((inc) => !isAcknowledged(inc.id) && waitsForUs(accessRef.current, inc));
        notifyDesktop(ring);
      } else {
        known.current = new Set();
        const now = Date.now();
        ring = list.filter((inc) => !isAcknowledged(inc.id) && waitsForUs(accessRef.current, inc)
          && now - calledAt(inc) < CATCH_UP_MS);
      }
      list.forEach((inc) => known.current.add(inc.id));
      // BFP raised the alarm on one of ours since the last poll. One that is ours
      // only since then is a new incident here.
      const raised = list.filter((inc) => {
        if (!levels.current.has(inc.id) || quiet.current.has(inc.id)) return false;
        const before = levels.current.get(inc.id);
        return isRaise(inc.alarm_level)
          && alarmRank(inc.alarm_level) > alarmRank(before)
          && inc.alarm_level_set_by !== meRef.current
          && ours(inc);
      });
      levels.current = new Map(list.map((inc) => [inc.id, inc.alarm_level]));
      quiet.current = new Set(list.filter((inc) => !ours(inc)).map((inc) => inc.id));
      elsewhere.current = new Set(list.filter((inc) => inc.alerted === false).map((inc) => inc.id));
      if (raised.length) {
        lines.current.push({ voice: 'alarm_raised', categories: raised.flatMap(categoriesOf) });
        notifyDesktopRaised(raised);
      }
      const live = new Set(list.map((inc) => inc.id));
      // One that has left the feed, or that our organization has acknowledged,
      // stops ringing.
      const waiting = new Set(list.filter((inc) => waitsForUs(accessRef.current, inc)).map((inc) => inc.id));
      ringing.current.filter((inc) => !waiting.has(inc.id)).forEach((inc) => closeDesktop(inc.id));
      setAlarmIds((prev) => {
        const added = ring.map((inc) => inc.id).filter((id) => !prev.includes(id));
        const next = [...added, ...prev].filter((id) => waiting.has(id));
        return next.length === prev.length && next.every((id, i) => id === prev[i]) ? prev : next;
      });
      const gone = lastList.current.filter((inc) => !live.has(inc.id) && ours(inc)
        && !toldEnds.current.has(inc.id) && !isFollowed(inc.id));
      lastList.current = list;
      gone.forEach((inc) => {
        toldEnds.current.add(inc.id);
        api.incident(inc.id).then((how) => setEnded((prev) => [...prev, how])).catch(() => {});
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
    // With a new fire, its loop says them first.
    if (!ring.length) speak();
  }, [speak]);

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

  const dismissAsk = useCallback((key) => {
    recordAcknowledged([key]);
    setAsks((prev) => prev.filter((r) => alarmKey(r) !== key));
  }, []);

  const acknowledge = useCallback((ids) => {
    // Looking at a fire that isn't ours answers nothing: it may still call here.
    const list = [ids].flat().filter((id) => !quiet.current.has(id));
    if (!list.length) return;
    recordAcknowledged(list);
    stopCues();
    setAlarmIds((prev) => {
      const next = prev.filter((id) => !list.includes(id));
      return next.length === prev.length ? prev : next;
    });
  }, []);

  // Its desktop alert was clicked: answered, though its page may be open already.
  useEffect(() => {
    const opened = (e) => acknowledge(e.detail);
    window.addEventListener(OPEN_INCIDENT_EVENT, opened);
    return () => window.removeEventListener(OPEN_INCIDENT_EVENT, opened);
  }, [acknowledge]);

  // PRD v14 §4.13.1: a true loop. While anything is unanswered its sounds play
  // back to back, with no gap to miss them in, until an admin answers it
  // (acknowledge stops the sound at once). The loop reads the alarms through a
  // ref, so an alarm that joins is heard on the next pass, and a 12 s poll
  // does not restart it. A desktop alert is shown again every 30 s.
  const ringing = useRef(alarms);
  ringing.current = alarms;
  const anyRinging = alarms.length > 0;
  useEffect(() => {
    if (!anyRinging) {
      // What waited for a gap in the ringing.
      speak();
      return undefined;
    }
    let alive = true;
    let timer = null;
    let desktopAt = Date.now();
    const ring = async () => {
      const seconds = await announce(
        ringing.current, soundCategories(accessRef.current), lines.current.splice(0),
      );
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
  }, [anyRinging, speak]);

  const newSince = useCallback(
    (iso) => {
      const t = iso ? new Date(iso).getTime() : 0;
      return incidents.filter((inc) => inc.alerted !== false && calledAt(inc) > t);
    },
    [incidents],
  );

  return (
    <LiveFeedContext.Provider
      value={{
        incidents, stats, loaded, failed, silent, loadedAt, seenAt, markSeen, newSince, refresh, alarms, acknowledge,
        raises, dismissRaise, asks, dismissAsk, justIn, ended, dropEnded,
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
