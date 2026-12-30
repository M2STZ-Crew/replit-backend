# RepLiT Master Context Document — v12.0

**Report Location and Incident In Time**
An Area-Based GPS Clustering and Progressive User Verification System for Fire
Volunteer Organizations in Pasay City

| | |
|---|---|
| **Document version** | 12.0 |
| **Last updated** | 30 September 2026 |
| **Development team** | M2STZ |
| **Adviser** | Mr. Carlito L. Cunanan, MIT |
| **Institution** | National Teachers College |
| **Supersedes** | v11.0 (21 September 2026) |

---

## VERSION HISTORY

| Version | Date | Changes |
|---|---|---|
| v7.0 | April 2026 | Removed triangulation, added GPS clustering, added AI vision analysis |
| v8.0 | 17 May 2026 | Removed AI vision analysis; added Progressive User Verification, Crowdsourced Neighborhood Notification (300 m), Area-Based GPS Clustering with versioning |
| v9.0 | 7 Sep 2026 | First version written against the built system rather than the plan. Added Coordinator/Observer authority model, design system, Area merge lifecycle |
| v10.0 | 8 Sep 2026 | Applied Sir Carlito's insights from Meeting 12. Introduced Observer web surface, formalised four-tier hierarchy, added Post-Incident Report, per-agency notification sounds, Admin routing role |
| v11.0 | 8 Sep 2026 | Simplifies the incident lifecycle. Accept collapses `verified` and `dispatched` into a single act available to Admin, Coordinators and Observers. The `dispatched` step is removed. Vehicle and roster selection move from dispatch time into the Post-Incident audit between Fire Out and Closed. Admin's manual routing is removed — the reporter's agency selection determines who sees the incident. Status labels rename to the operator-facing set: Reported, Verified, En Route, Arrived, Fire Out, Closed. |
| **v12.0** | **30 Sep 2026** | **Separates verifying from responding again, and opens both.** Verify moves an Area `reported → verified` and sends nobody; the first responder or coordinator to Respond moves it `verified → en_route` (the citizen's "On the way"). Response Team members may now verify, and any Fire Volunteer or BFP coordinator may respond to any fire their agency can see. Reject stays coordinator-only but is open until someone is on scene, and releases anyone already responding. Responders and coordinators get turn-by-turn routing to the fire and a zoomable report photo. Staff screens follow the live socket. Build 1.12.0. |

### What changed from v11

**Why.** v11's single Accept depended on one team captain being free to press
it, and it put the incident "On the way" before anybody had actually decided to
go. In a real emergency the captain may be away from the phone, asleep, or on
another fire, and the citizen was told help was coming when nobody had set off.

**Changed**

- **Verify and Respond are separate acts again** (§2.5.1, §2.5.2). Verify says
  "this is a real fire" and moves `reported → verified`; it sends nobody.
  Respond is a person committing to go; the first one moves
  `verified → en_route`, which is when the citizen sees "On the way". This is
  not v10's two-step: nobody assigns anybody, and nobody waits for a captain.
- **Response Team members may verify** (§2.5.1), alongside every Sub-Admin and
  Admin. The database pin on `verified_by` widens to `response_team`.
- **Any Fire Volunteer or BFP coordinator may respond** (§2.5.2), to any fire
  their agency can see, not only one meant for them. Several people may
  respond to one fire; nobody may respond to the same fire twice (enforced by
  the existing partial unique index on `dispatch_logs`).
- **Reject is open until someone is on scene** (§2.5.3): from `reported`,
  `verified` or `en_route`, so a mis-tapped Verify can be undone even after a
  responder has set off. The reject releases everyone responding. Once someone
  has arrived it is Fire Out with the false-alarm flag instead (§2.5.4).
- **Whoever responds shares their location**, coordinators included (§2.5.2).

**Added**

- **Routing to the fire** for responders and coordinators: road routing from
  their live GPS to the Area, counting down as they drive, re-routing when they
  leave the route (§2.4).
- **Zoomable report photos** on the staff incident screens.
- **Live staff screens**: the responder and coordinator screens follow the
  incident and agency channels on the socket, so one person's Verify, Respond or
  Reject reaches everyone else within a second (§3.2).

**Unchanged**

- The nine statuses (§4.3). v12 adds no status and removes none; "Controlled"
  (fire under control) is not a RepLiT status.
- The Observer web surface: an Observer's Accept is the same Verify act, and a
  later one still records that agency's participation.
- The citizen's experience: the rail, the words, "On the way".

**Not built, and honestly recorded as such** — §10.3.

---

## 1. SYSTEM OVERVIEW

### 1.1 Project Description

RepLiT is an emergency reporting and coordination platform for Fire Volunteer
organisations. A resident reports an incident from a phone; reports made close
together in space and time are clustered automatically into a single **Area**;
whichever responding agency Accepts first flips the Area to Verified and En
Route in a single act; responders advance the incident from their own phones;
every consequential action is written to an append-only record; and once the
fire is out, the responding team captain files a Post-Incident Report from
memory of the scene rather than during it.

The three original claims from v8 still hold, and all three are implemented:

1. **Progressive User Verification** — a credibility score attached to each
   reporter, so a dispatcher can weigh an unverified source differently from a
   known one without ignoring either.
2. **Crowdsourced Neighborhood Notification** — residents within 300 m of a
   new report are asked whether they see it too, so corroboration is gathered
   from people who are already there.
3. **Area-Based GPS Clustering** — many reports of one fire become one
   incident, rather than several competing ones.

### 1.2 Operational Context

Pasay City, Metro Manila. The primary operator is a Fire Volunteer brigade
working alongside the Bureau of Fire Protection, with police, medical and
barangay personnel participating for situational awareness through the
Observer web surface.

Default map centre: **14.5378° N, 121.0014° E**.

### 1.3 Problem Statement

1. Duplicate reports of the same fire arriving as separate incidents
2. No way to judge whether a report is credible before committing units
3. False alarms consuming trucks that another emergency needs
4. No shared live picture of what is happening across the city
5. Coordination between agencies happening by phone call and memory
6. No durable record of who decided what, or when
7. Agencies that should only observe were able to act — closed by v9 §2.6
8. Time-consuming post-response paperwork happening during the response,
   slowing units on scene — closed by v10 §2.5 (Post-Incident Report)
9. Observers needed a stationed view of the picture, not a field view —
   closed by v10 §2.6 (Observer web surface)
10. The verify-then-dispatch two-step made responders wait for coordinator
    availability before rolling — closed by v12 §2.5 (anyone on duty may
    verify; anyone available may respond; nobody waits to be assigned)

---

## 2. CORE FEATURES

### 2.1 Progressive User Verification

A user's `verified_percent` is the sum of the channels they have completed:

| Channel | Award | Mechanism |
|---|---|---|
| Mobile number | **+40%** | SMS one-time code |
| National ID | **+50%** | Photographs of the PhilID or ePhilID, its QR code and a matching selfie. A central hub Admin runs the QR code through PSA's PhilSys Check and compares the result |
| Email address | **+10%** | Confirmation link |

**Total: 100%.**

A badge is derived from the total by a database trigger — never computed on a
client:

| Badge | Range |
|---|---|
| `yellow` | < 50% |
| `light_green` | 50–89% |
| `green` | 90–99% |
| `green_check` | 100% |

National ID capture is camera-only by design. None of the ID, its QR code or
the selfie may be chosen from the gallery — a live capture forces physical
possession of the document, and it is what makes the paired selfie mean anything.

PhilSys Check takes the holder's consent, given in the app and recorded. The
photos are deleted when the review is decided. The record keeps who decided,
when, and what PhilSys Check said; the PhilSys Card Number is never stored.

Verification level is **advisory, never gating**. It is shown to whoever is
reviewing a report. It does not slow an incident down, and no report is
refused for a low score.

### 2.2 Crowdsourced Neighborhood Notification

When a report creates or joins an Area, every user whose last known location
is within **300 m** is notified and asked one question: do you see it too?

- **Report** — corroborates. The neighbour is taken into the SOS flow so their
  confirmation becomes a real report with its own photo and GPS.
- **Ignore** — dismisses, and suppresses further alerts for that Area.

Frequency and volume caps prevent an incident from becoming a nuisance.

### 2.3 Area-Based GPS Clustering

A submitted report is resolved against existing Areas in this order:

1. An **active** Area within **300 m** whose last activity is under **5
   minutes** old → the report joins it.
2. Otherwise, a same-location Area (within 300 m) updated under **1 hour** ago
   → a **new version** is created (`Area 1.2`), chained to its parent.
3. Otherwise → a **new Area**.

**Confidence score** is recomputed on every join:

```
confidence = 0.4·N + 0.3·S + 0.3·V

N = min(report_count / 10, 1)             corroboration
S = max(0, 1 − σ / 300 m)                 spatial agreement
V = mean(reporter verified_percent) / 100 source credibility
```

Banded into `low` / `medium` / `high`.

> **Operational note.** Because V is one third of the weight and phone
> verification has never succeeded (§10.3), every Area's confidence is
> currently capped below the `high` band. This is a configuration problem,
> not a formula problem.

**Overlaps.** When two Areas grow within range of one another, a pending
overlap is raised for a coordinator to decide: **merge** or **keep separate**.
A merged Area takes the terminal status `merged` and records `merged_into_id`.

### 2.4 Real-Time GIS Visualisation

Layers available to a signed-in user:

| Layer | Source | Audience |
|---|---|---|
| Incident areas | `GET /areas` | Everyone |
| Evacuation sites (shelters) | `GET /map/evacuation-sites` | Everyone |
| Fire hydrants | `GET /map/hydrants` | Everyone |
| Risk zones | `GET /map/risk-zones` | Everyone |
| Bodies of water | `GET /map/bodies-of-water` | Everyone |
| Underground cisterns | `GET /map/cisterns` | Everyone |

**A boundary worth stating.** `GET /incidents` is staff-only — it carries
agency scoping and Post-Incident detail. The citizen map draws `GET /areas`,
which gives the incident, its status, confidence and report count, but not who
is responding.

**Evacuation sites may sit outside Pasay.** A fire inside Pasay may need a
shelter in Parañaque, Makati or elsewhere in Metro Manila. Sites outside
Pasay are drawn with a distinct marker.

Fire and police station markers are a static reference list held in the app
(`lib/models/facility.dart`).

### 2.5 Incident Lifecycle — *significant change in v11*

```
reported → verified → en_route → arrived → fire_out → post_incident_report → closed
     ↓                                                                          
  rejected                                                                     
              (terminal)                                                        

  merged                                                                        
              (terminal)                                                        
```

Every transition is validated server-side by `assert_transition`. A client
cannot skip a stage.

#### 2.5.1 Verify — "this is a real fire"

The **first** Verify moves an Area `reported → verified` and nothing more. It
sends nobody. Verify is available to:

- **Response Team members** — *new in v12* — on Areas whose `selected_agencies`
  include their agency;
- **Coordinator and Observer Sub-Admins** — likewise scoped to their agency;
- **Admin** — on any Area.

It is written to `area_acceptances` (`is_first = true`) and `audit_logs`
(`incident.verify`). A later press by a Sub-Admin or Admin records that
agency's participation and moves nothing; a Response Team member who finds the
Area already verified is told to respond instead. The row lock on the Area and
the partial unique index on `is_first` settle a race between two verifiers in
the database. The web consoles' **Accept** is this same act (`/accept`, alias of
`/verify`).

**Who verified is shown** (v1.12.1). The `is_first` row keeps the verifier's
agency and team as they were at that moment, and that is what is displayed:
staff screens and consoles show the person and the team ("Ramon Dizon ·
Hercules Fire Brigade"); the reporting citizen's Track It Live and "Report
verified" push show the **team only** ("Verified by Hercules Fire Brigade") —
the same rule as the units on their map: a brigade, never the person.

#### 2.5.2 Respond — "I am going"

Once an Area is `verified`, any **Response Team member** and any **Fire
Volunteer or BFP coordinator** whose agency can see it may Respond. Observers
and Admin do not — they do not go to the scene.

- The **first** Respond moves `verified → en_route`. This is the moment the
  citizen's Track It Live says **"On the way"** and the "Help is on the way"
  push goes out. The citizen is never told who responded or what role they
  hold.
- Later responders join without moving the status (several trucks).
- Nobody may respond to the same Area twice: the check runs under the Area's
  row lock, and the partial unique index `dispatch_logs_active_uniq` settles
  any race the lock does not, as a 409.
- Responding is what authorises the person's GPS fixes (§8 cadence, 5 s) and
  the Arrived button; coordinators who respond share their location like any
  responder, and appear on the citizen's map as a unit.

#### 2.5.3 Reject — Coordinator-only, until someone is on scene

Only a Fire Volunteer or BFP coordinator (or Admin) may reject. Reject is open
from `reported`, `verified` and `en_route`: a Verify can be a slip of the thumb,
and undoing it must not depend on nobody having set off yet. The reject
**releases everyone responding** (their dispatch becomes `withdrawn`, their GPS
is no longer taken) in the same transaction. Once someone has arrived, a false
alarm is recorded on the Post-Incident Report instead (§2.5.4).

Observers still cannot reject:

> *"Your agency takes part for situational awareness only, so it cannot
> reject incidents. Fire Volunteer or BFP coordinators handle this."*

#### 2.5.4 Arrived, Fire Out, Post-Incident Report, Closed

Responders advance the Area from `en_route` to `arrived` by tapping Arrived
on their mobile client — or the server does it when a responder's last two
precise, fresh GPS fixes are within 100 m of the Area (the same audited
transition; the Arrived button stays). The team captain marks `fire_out` when the fire is
out.

**Post-Incident Report** sits between `fire_out` and terminal `closed`. It is
filed by the **primary team captain** — the Fire Volunteer Sub-Admin whose
team responded — and captures:

| Field | Notes |
|---|---|
| Truck ID and type | Which vehicle was used |
| Driver name | |
| Responder roster | Who actually went |
| Equipment taken | From the unit |
| Coordinator notes | Free text |
| **False-alarm flag** | *new in v11* — set when the team reached `arrived` and found nothing (prank, already-out fire, wrong address). Required narrative if set. |

**Submission rule.** The form is single-submit: it saves once fully filled.
There is no draft state. The `fire_out → closed` transition is blocked until
submission succeeds, so no incident becomes terminal without its record.

**Other responding agencies do not file separate Post-Incident Reports in
v11.** Medical, Police and Barangay activity is captured in their own
`audit_logs` entries (each Accept, each status change), which is sufficient
for situational awareness without adding filing burden.

#### 2.5.5 Terminal states

`rejected`, `merged` and `closed` are terminal and leave the live feed
(`TERMINAL_STATUSES` in `app/services/incident.py`). `rejected` and `merged`
cannot be versioned.

### 2.6 Role-Governed Access Control — Four-Tier Hierarchy

The schema `user_role` enum is unchanged from v9 — `admin`, `sub_admin`,
`response_team`, `general_user` — so existing code and migrations remain
valid. The tier names are the human-facing description.

| Tier | Name | Platform | Agencies | Notes |
|---|---|---|---|---|
| 1 | **Admin** | Web (Admin Console) | — | Can Accept any Area; cannot reject |
| 2 | **Sub-Admin (team captain)** | Mobile OR Web (see below) | fire_volunteer, bfp, police, medical, barangay | Coordinator vs Observer split, §2.6.1 |
| 3 | **Response Team** (members) | Mobile | All five | Verifies, responds, executes the response |
| 4 | **Citizen** | Mobile | — | Reports incidents; may be asked to corroborate |

**Platform is driven by device and role, not agency.**

- A team captain who has a device and is assigned an observer role → **web**
  (Observer Console, §3.1).
- Otherwise → **mobile**.

In practice this places Fire Volunteer and BFP team captains on mobile
(Coordinators, working the response), and Medical, Police and Barangay team
captains on web (Observers, stationed and watching).

Response Team members remain on mobile across all five agencies.

#### 2.6.1 Coordinator vs Observer

Access is the product of two enumerations:

- `user_role` — `admin`, `sub_admin`, `response_team`, `general_user`
- `agency_type` — `fire_volunteer`, `bfp`, `police`, `medical`, `barangay`

A Sub-Admin's authority depends on their agency:

| Class | Agencies | Platform | May |
|---|---|---|---|
| **Coordinator** | `fire_volunteer`, `bfp` | Mobile | **Verify**, **respond** (to any fire their agency sees), reject (until on scene), mark fire out, file Post-Incident Report, press fire codes |
| **Observer** | `police`, `medical`, `barangay` | Web | **Accept** (= Verify, or a participation acknowledgment), see incidents that requested their agency |

**Where enforcement lives.** `assert_coordinator()` in
`app/services/incident.py` guards reject and Post-Incident Report; the Accept
route accepts all three tiers (Admin, Coordinator, Observer) but scopes
Observer access to their own `selected_agencies`. UI predicates mirror the
server (`admin-web/src/auth.jsx`, `observer-web/src/auth.jsx`).
**The UI mirror is a courtesy; the server is the authority.**

**Observer navigation is four items** — Dashboard, Map (Monitoring),
Responders (their own team's accounts, §2.6.3, *v1.12.4*), Audit Log
(History). Equipment, Affiliate Organization and every other account are
Admin concerns.

Visibility remains scoped by `reports.selected_agencies` — an observer sees
the incidents where a reporter asked for their agency, and no others.

#### 2.6.2 Admin — Acceptor, not Router

Admin (Barangay 76 web) can Accept any Area. Admin does **not** route in v11:
the reporter's `selected_agencies` already carries the intent, and each
selected agency's surface displays the Area with its own Accept button.
Admin's Accept is available as a safety net — for cases where the Fire
Volunteer coordinator is offline and Observers are on the fence, so the Area
does not sit unaccepted while a fire grows. Every Admin Accept is logged.

#### 2.6.3 Responder accounts — *new in v1.12.4*

A Response Team member's account comes from their team captain, not from
Admin and not from self-signup. Every Sub-Admin — Coordinator (in the app,
menu → Responders) or Observer (Observer Console → Responders) — creates the
`response_team` accounts of **their own agency and team**
(`app/api/routes/team.py`):

- **Address** — first initial and full surname, `.res` and the agency, at
  `replit.com`: `fir` Fire Volunteer, `bfp` BFP, `pol` police, `med` medical,
  `bar` barangay (Juan Dela Cruz, Fire Volunteer → `jdelacruz.resfir@replit.com`).
  When the same role already has that initial and surname, the first keeps the
  plain address and each later one gets the next number straight after the
  surname (`jdelacruz1.resfir`, `jdelacruz2.resfir`). Shown as the name is
  typed; computed by the server (`app/services/responder_accounts.py`).
- **Password** — generated (three groups of four, no look-alike characters)
  and shown to the captain **once**, to hand over in person. `@replit.com`
  has no mailboxes, so nothing is emailed and the captain is where a
  forgotten password is reset ("Reset password" → a new one, once).
- **Deactivate / reactivate** — the account keeps its history (dispatches,
  GPS, reports, audit) but cannot sign in: Supabase Auth bans it,
  `get_current_user` and the socket refuse it (`users.is_active`), its pushes
  stop, and any response it is on is released. Reactivating lifts all of it.
- **Scope** — a captain sees and manages only responders of their agency on
  their team (or, for a captain with no team, the agency's responders with
  none). Another team's responder is not found (404). Every create, reset,
  deactivate and reactivate is in the audit log (`user.responder_*`).

#### 2.6.4 AI summaries — *new in v1.12.5*

Coordinators (Fire Volunteer, BFP) and Admin have an **AI summaries** list
(app: menu → AI summaries; `GET /ai-summaries`). It shows every incident a
team has filed its Post-Incident Report for, newest first, as "Summarized
incident — M/D/YYYY", scoped to what their agency sees.

- **Automatic.** Filing a report writes the summary (DeepSeek, from the
  incident's facts and every team's report), and each later team's report
  rewrites it. Nobody presses anything. The list writes any summary that is
  owed (none yet, or older than the newest report), at most once per incident
  in ten minutes. There is no minimum number of citizen reports.
- **Read as a note** in the app; **Download PDF** opens the report in the
  phone's browser. The PDF is built at download from the current facts, never
  stored, so it is never out of date and costs no AI tokens. The browser
  holds a five-minute signed link (`POST /incidents/{id}/report-link`) instead
  of the sign-in; the download re-checks that the account is active and can
  see the incident.
- **Cost.** About 600 tokens in and 260 out per summary (≈ US$0.0005).

### 2.7 Design System

Both web front-ends and the mobile app implement Claude Design hand-offs:
**General User App v2** (mobile), **Admin Console** (web), and the
**Observer Console** (web).

| Token | Value | Use |
|---|---|---|
| Ground | `#131313` | Every screen |
| Canvas | `#0B0B0B` | Outside the phone frame; behind a camera viewfinder |
| Surface | `rgba(38,38,38,.54)` | Cards and rows — translucent, never a lighter solid |
| Hairline | `rgba(72,72,71,.35)` | Every card edge. **No drop shadows.** |
| Accent | `#FF9066` → `#FF7943` | The only accent |
| On-accent | `#581A00` | Text on the coral gradient — dark brown, not black |
| Live / destructive | `#FF544E` | |
| Settled | `#22C55E` | |

**Glow appears in exactly two places:** the splash mark and the SOS button.

**The text logo has no light-ground variant yet.** The wordmark was drawn for
the dark ground and is light-on-dark; now that a light ground exists as a token
override (§2.7, the in-app switch), it needs a dark-on-light counterpart chosen
by the same token rather than recoloured at the call site. Not built — §10.3.

Radii: 11 chip · 12 control · 14 card · 16 panel · 20 sheet.

Type: `w900` uppercase names a thing; `w300` is prose; a 10 px `w700`
uppercase "eyebrow" labels every section.

Tokens live in `lib/theme.dart`, `admin-web/src/index.css` and
`observer-web/src/index.css`. Repeated shapes live in
`lib/widgets/design.dart`.

#### 2.7.1 The rule the implementation follows

**Never build an interface the backend cannot honour.** Where the design
shows something with no data behind it, it is left out and the reason
recorded in a code comment.

| Design element | Why it is absent |
|---|---|
| Console "Acceptance %" | No such metric exists |
| Suspend / Revoke organisation | No endpoint mutates an organisation |
| Mobile "Skip the photo" | The server rejects a report without one |
| Voice-note recorder | No endpoint accepts audio |
| Sign-up OTP box | Sign-up is email + password; phone is a later step |
| "Avg arrival" statistic | `/reports/mine` carries no dispatch timestamps |
| Hash-chained audit digest | `audit_logs` has no hash column — claiming it would be a fabricated security property |
| **Manual dispatch UI** *(v11)* | Dispatch was removed — a UI for choosing truck and roster at dispatch time was drafted, then dropped when the step was |

### 2.8 Notification Sounds

Per-agency audio cues distinguish incident category at a glance without
requiring the operator to look at the screen. The Admin Console and the
Observer Console both play them. The mobile app rings for a fire only
(*v1.12.6*, below).

| Category | Placeholder cue | Where it plays |
|---|---|---|
| Fire (fire_volunteer, bfp) | placeholder cue TBD | Admin Console |
| Police | *"mamang pulis, tulong!"* | Admin Console; Police Observer Console |
| Medical | *"doc, doc, tulong!"* | Admin Console; Medical Observer Console |
| Barangay | *"bakbak kol!"* | Admin Console; Barangay Observer Console |

**Placeholder cues only.** The final audio is not selected. Selection happens
with the client during pilot.

**General User side.** The citizen app plays a short *"salamat!"* cue when a
report submits successfully. Placeholder text — the final audio is likewise
TBD.

**Controls.** Users can turn sounds off in settings. Per-category volume is
available; muting the category mutes only that stream.

**Mobile push — *v1.12.6*.** Pushes reach the phone with the app closed, in
one of two Android channels the app creates:
- **Fire alerts**: rings RepLiT's fire alarm (a synthesized placeholder,
  `res/raw/fire_alarm.wav`). Used for a new fire (to the active responders
  and coordinators whose agency can see it, sent when the first report makes
  the incident), a neighbour's first 300 m alert, and an alarm escalation
  request. The 300 m reminders after the first alert use the normal tone.
  Since *v1.12.69* a new fire alerts the stations of its own city and of any
  city less than 1 km away; the neighbouring cities, then all of Metro Manila,
  join when help is needed, and see it without a sound until then
  (`app/services/alert_reach.py`). Since *v1.12.71* an agency that only a later
  report asks for, or the reporter with "Need more help?", is alerted then, by
  the same rule.
- **Updates**: the phone's own tone. Used for everything else (a resident's
  report progress).

Every notification opens what it is about: the incident for staff, "Do you see
it too?" for a neighbour, the live tracker for the resident who reported it,
the alarm queue for BFP. That applies from the shade, from the in-app banner,
and from Alerts. People can change either channel in the phone's settings. A
channel's sound is fixed once created, so a new sound needs a new channel id.

### 2.9 Admin Console Enhancements

- **Red count badge** on incident-related menu items and cards, showing the
  number of new items since the operator last viewed that surface.
- **Notification sounds** per §2.8.
- **Clickable incident cards** on the dashboard — a card taps through to the
  incident detail directly.

### 2.10 Language and Reading Level — *planned, not built*

The citizen app is written in English at roughly B2: full sentences, subordinate
clauses, and words like "corroborate", "credibility" and "discrepancy". That is
the register the team writes in, not the register Pasay residents read under
stress at two in the morning.

Two changes follow from that, neither of them started:

- **Drop the citizen app to CEFR A2.** Short sentences, common words, one idea
  per line. A2 is the level a reader with elementary English handles without
  effort — which is the point, because the app is read while something is on
  fire. This covers the citizen surface only: the Admin and Observer consoles
  and the coordinator screens are used by trained staff and stay as they are.
- **Add Tagalog.** English-only is a real barrier for the people the system is
  for. Tagalog is the language most Pasay residents would choose for an
  emergency, and an emergency app that is harder to read than the emergency is
  not doing its job. Scope is the citizen surface: SOS, report status, live
  tracking, neighbour alerts, verification and the help centre.

Neither has a delivery date, and §10.3 records both as open. Nothing about the
lifecycle, clustering or verification changes — this is presentation only.

---

## 3. TECHNICAL ARCHITECTURE

### 3.1 Technology Stack

| Layer | Technology |
|---|---|
| **Backend** | FastAPI · asyncpg · Pydantic v2 · structlog · Python 3.14 · `uv` |
| **Database** | Supabase — PostgreSQL 17.6 with PostGIS 3.3.7 |
| **Auth** | Supabase GoTrue (JWT, validated against project JWKS) |
| **Storage** | Supabase Storage — private buckets for report photos and national IDs |
| **Admin Console** | React 18 · Vite · react-leaflet — a separate SPA |
| **Observer Console** | React 18 · Vite · react-leaflet — a separate SPA |
| **Mobile** | Flutter (Dart SDK ^3.11.1) · flutter_map · geolocator · camera · image_picker · firebase_messaging |
| **Push** | Firebase Cloud Messaging |
| **Basemap** | Mapbox `dark-v11` raster tiles, OpenStreetMap fallback |
| **SMS** | *In search of a provider — see §10.3* |

### 3.2 System Architecture

```
┌───────────────────┐    ┌──────────────────┐    ┌──────────────────┐
│ Mobile (Flutter)  │    │ Admin Console    │    │ Observer Console │
│ 4 tiers:          │    │ (React + Vite)   │    │ (React + Vite)   │
│ Sub-Admin coord., │    │ Admin only       │    │ Observer         │
│ Response Team,    │    │                  │    │ sub-admins only  │
│ Citizen           │    │                  │    │                  │
└────────┬──────────┘    └────────┬─────────┘    └────────┬─────────┘
         │        HTTPS / JWT     │                       │
         └────────────────────────┼───────────────────────┘
                                  ▼
                        ┌───────────────────┐
                        │   FastAPI         │
                        └─────────┬─────────┘
                                  │ asyncpg
                                  ▼
                   ┌──────────────────────────────┐
                   │ Supabase                     │
                   │  PostgreSQL 17.6 + PostGIS   │
                   │  GoTrue · Storage · Realtime │
                   └──────────────────────────────┘
                                  │
                    ┌─────────────┴─────────────┐
                    ▼                           ▼
               Firebase FCM              SMS provider (TBD)
```

### 3.3 Data Flow — End to End

1. **Capture** — resident holds SOS 3 s → GPS fix → chooses agencies →
   photographs the scene → `POST /reports/submit` (multipart)
2. **Cross-reference** — server compares the photo's EXIF GPS against the
   device fix; a discrepancy over 100 m flags the report for closer review
   but does not reject it
3. **Cluster** — §2.3 resolves the report to an Area and recomputes
   confidence
4. **Notify** — residents within 300 m are asked to corroborate; requested
   agencies see the new Area on their surface with an Accept control
5. **Summarise** — a background job writes a text summary for whoever is
   reviewing (the post-incident AI summary is step 9's, §2.6.4)
6. **Verify** — the first responder, captain or Admin to verify moves the
   Area `reported → verified`. Later captains' presses are participation
   acknowledgments, logged separately.
7. **Respond** — responders and fire coordinators who are going commit to it;
   the first moves the Area `verified → en_route` ("On the way" for the
   citizen), and each responder's GPS streams from then on
8. **Advance** — responders tap Arrived on the mobile client; team captain
   marks Fire Out when the fire is out
9. **Post-Incident Report** — the primary team captain (Fire Volunteer)
   files truck, driver, roster, equipment, notes, and the false-alarm flag
   if applicable. The `fire_out → closed` transition is blocked until this
   is submitted.
10. **Audit** — every step appended to `audit_logs` with the actor's role
   and agency *as they were at the time*

---

## 4. DATABASE SCHEMA

**Migrations grow to ~21 with v11.** The v11 migration renames
`area_status` values (`pending → reported`, `resolved → fire_out`) and adds
the `false_alarm` boolean column to `post_incident_reports`. `dispatch_logs`
is retained but no longer written; a follow-up migration will drop it once
no code path reads it.

### 4.1 Core Tables

| Table | Holds |
|---|---|
| `users` | One row per auth user; role, agency, `verified_percent`, derived `badge`, last known location |
| `organizations` | Accredited agencies, each with its city (*v1.12.69*) |
| `affiliate_requests` | Organisation onboarding queue |
| `reports` | Individual submissions — device GPS, photo, EXIF flags, `selected_agencies` |
| `areas` | Incident clusters — centroid, status, confidence and its N/S/V components, alarm level, version chain, `merged_into_id` |
| `area_reports` | Which reports belong to which Area |
| `area_overlaps` | Pending merge / keep-separate decisions |
| `area_acceptances` *(new in v11)* | One row per Accept per Area — actor, agency, whether it was the first (verifying) Accept |
| `user_verifications` | One row per channel per user |
| `dispatch_logs` | *v11: retained but no longer written; to be dropped after code stops referencing it* |
| `post_incident_reports` | One row per Area — truck, driver, roster, equipment, notes, `false_alarm` boolean; foreign-keyed to the filer |
| `audit_logs` | Append-only record — actor, role and agency at the time, before/after state, IP, request id |

### 4.2 Supporting Tables

`org_roster` · `equipment` · `responder_locations` · `fire_codes` ·
`fire_code_events` · `alarm_requests` · `area_alerts` (which cities a fire
alerted, *v1.12.69*) · `neighborhood_notifications` ·
`notification_log` · `device_tokens` · `ai_summaries` ·
`password_reset_tokens` · `map_layer_update_requests`

**Map layers:** `hydrants` · `evacuation_sites` · `risk_zones` ·
`bodies_of_water` · `underground_cisterns`

### 4.3 Enumerated Types

`user_role` · `agency_type` · `area_status` · `confidence_band` ·
`alarm_level` · `verification_type` · `verification_status` ·
`verification_badge` · `dispatch_type` · `dispatch_status` ·
`request_status` · `notification_type` · `notification_status` ·
`neighborhood_response` · `overlap_decision` · `map_layer_type` ·
`map_layer_operation` · `hydrant_status` · `risk_level` ·
`equipment_status` · `device_platform`

`area_status` in v11: `reported`, `verified`, `en_route`, `arrived`,
`fire_out`, `post_incident_report`, `closed`, `rejected`, `merged`.

### 4.4 Notes

- Row-level security is enabled on every table. The API connects as
  `service_role` and enforces authority in application code (§2.6).
  Supabase's own API roles (`anon`, `authenticated`) reach none of it:
  everything goes through the server (v1.12.68).
- `users.badge` and `areas.confidence_band` are **generated columns** — a
  client cannot set them.
- `public.org_roster` exists in the schema but **no application code reads
  or writes it**. Membership lives in `users.primary_org_id`.
- `evacuation_sites` no longer constrains geometry to the Pasay boundary.
- `dispatch_logs` is dead schema pending removal.

---

## 5. API SPECIFICATIONS

**~120 endpoints across 24 modules.** v11 removes two dispatch endpoints and
adds one Accept endpoint. Net: one fewer.

| Module | Endpoints | v11 changes |
|---|---|---|
| `auth` | 8 | — |
| `verification` | 9 | — |
| `reports` | 2 | — |
| `areas` | 6 | — |
| `incidents` | 16 | **−2** dispatch, **+1** Accept |
| `post_incident_reports` | 3 | — |
| `map_layers` | 10 | — |
| `map_layers_admin` | 15 | — |
| `map_layer_requests` | 5 | — |
| `affiliates` | 6 | — |
| `alarm_requests` | 5 | — |
| `equipment` | 5 | — |
| `notifications` | 5 | — |
| `devices` | 4 | — |
| `admin` | 4 | **−1** accept-and-route (Admin Accept moved to `incidents`) |
| `fire_codes` | 3 | — |
| `hydrant_ops` | 3 | — |
| `organizations` | 2 | — |
| `ai` | 2 | — |
| `health` | 3 | — |
| `audit` | 1 | — |
| `incident_reports` | 1 | — |
| `ws` | — | — |

### 5.1 Authorisation Tiers

| Dependency | Who |
|---|---|
| `CurrentUser` | Any signed-in, active account (a deactivated one is refused, §2.6.3) |
| `StaffUser` | `admin`, `sub_admin` or `response_team` |
| `SubAdminUser` | `sub_admin` only — responder accounts (§2.6.3) |
| `AdminUser` | `admin` only |

Plus the Coordinator/Observer check inside the incident routes (§2.6). The
Accept route accepts all three staff tiers but scopes Observer visibility
to their own `selected_agencies`.

---

## 6. PERFORMANCE

| Metric | Target |
|---|---|
| Report submission → clustered | < 3 s |
| Neighborhood notification fan-out | < 5 s |
| Map layer load | < 2 s |
| Accept → responders En Route on all surfaces | < 2 s |
| Responder GPS broadcast interval | 5 s while `en_route` or `arrived` |
| Incident list refresh | 10–15 s poll |
| Citizen reporting friction | *reduce, target TBD after Zarate benchmarks the current flow* |

---

## 7. EVALUATION FRAMEWORK

Unchanged: ISO/IEC 25010 across six characteristics, and the Technology
Acceptance Model across Perceived Usefulness and Perceived Ease of Use,
administered by survey to Fire Volunteer personnel and resident participants
after the pilot.

---

## 8. DEPLOYMENT

### 8.1 Current State

**Nothing is deployed.** The backend runs locally; the mobile app reaches it
over the LAN.

- **Android blocks cleartext HTTP** from API 28. `network_security_config.xml`
  permits only the named development hosts. A deployed HTTPS backend needs
  no entry — and the exception list should be deleted when one exists.
- **Release builds sign with the debug key.** A keystore and
  `android/key.properties` are required before distribution. Both are
  gitignored; neither exists yet.
- **The Observer Console does not yet exist as a deployed target.** The
  codebase will be added under `observer-web/` next to `admin-web/`.

### 8.2 Repositories

| Repository | Branch | Contents |
|---|---|---|
| `M2STZ-Crew/replit-backend` | `main` | API, migrations, tests, `admin-web/`, `observer-web/` *(to be added)* |
| `M2STZ-Crew/replit-android` | `main` | Flutter app |

Both are **public**. Secrets are excluded by `.gitignore`.

---

## 9. COST

| Service | Tier | Limit that will bite first |
|---|---|---|
| Supabase | Free | 500 MB database; storage egress |
| Firebase FCM | Free | — |
| Mapbox | Free | 50,000 map loads / month |
| SMS provider | **In search** — see §10.3 | — |

---

## 10. RISK

### 10.1 Technical Risks

| Risk | Mitigation |
|---|---|
| GPS inaccuracy indoors | 300 m cluster radius absorbs it; accuracy is recorded per report |
| Photo GPS spoofing | EXIF cross-referenced against the device fix; a discrepancy flags for review |
| Duplicate reports | Clustering (§2.3) |
| False reports | Verification score + neighbourhood corroboration + audit trail + false-alarm flag on Post-Incident Report |
| A third-party basemap disappearing | CARTO broke in v9. Tiles now come from one module per platform, so a future swap is one edit |

### 10.2 Operational Risks

| Risk | Mitigation |
|---|---|
| An agency acting outside its remit | §2.6, enforced server-side |
| No agency accepts an Area | Admin retains an override Accept (§2.6.2) |
| Duplicate Verify or Respond races | Server serialises each transition under the Area's row lock; the first Verify and the first Respond move the Area, later ones only add rows; the partial unique indexes on `area_acceptances.is_first` and active `dispatch_logs` settle what the lock does not |
| Dispute over a decision | `audit_logs` retains the actor's role and agency at the time |
| Post-Incident Report never filed | The `closed` transition is blocked until submission; the incident stays visible in a "pending report" tray until the captain files |
| False alarm on scene | Team captain sets the false-alarm flag on the Post-Incident Report; `fire_out → closed` proceeds normally |

### 10.3 Known Gaps

Stated rather than hidden. Each is real and each has an owner.

| Gap | Effect | What it needs |
|---|---|---|
| **SMS provider not chosen** *(v11, superseding Twilio note)* | Phone verification is blocked, capping every Area's confidence below `high` | Choose a provider; verify a production sender |
| **Nothing is deployed** *(v9)* | Demonstrable only on the team's own network | Host the API with HTTPS |
| **Release builds sign with the debug key** *(v9)* | Cannot be distributed | Generate a keystore |
| **National ID review is manual** *(v9)* | Admin workload; slower awards | The automated KYC provider has no credits |
| **Database password exposed in an earlier session** *(v9)* | Credential known outside the team | **Rotate** |
| **The shared test password is compromised** *(v9)* | The same password is used by every `@testing.com` account against the live deployment | Rotate before real volunteer data exists. The value is deliberately not written down here: this repository is public |
| **`org_roster` unused** *(v9)* | Dead schema | Remove, or use it |
| **Observer Console not yet implemented** *(v10)* | Observer sub-admins currently have no surface | Scaffold `observer-web/` |
| **Post-Incident Report not yet implemented** *(v10)* | The lifecycle change is documented; the endpoint, table and mobile form do not exist | Add the migration, three endpoints, and the mobile form |
| **Notification sounds not yet selected** *(v10)* | Placeholder cues in §2.8 are text descriptions only | Select or record the four audio files |
| **Citizen reporting time not yet measured** *(v10)* | §6 target is "reduce"; bottleneck unknown | Zarate to benchmark the current flow end-to-end |
| **v11 lifecycle migration not yet written** *(v11)* | `area_status` still carries v10 values; dispatch endpoints still exist | Write the migration; delete the two dispatch routes; wire the Accept endpoint; remove the dispatch UI |
| **`dispatch_logs` is dead schema** *(v11)* | Table exists, nothing writes to it | Drop the table once no code path reads it |
| **Citizen app reads at B2, not A2** *(new)* | Written in a register harder than the emergency it reports | Rewrite the citizen surface to CEFR A2 (§2.10) |
| **No Tagalog** *(new)* | English-only excludes many of the residents the system is for | Translate the citizen surface; decide how the language is chosen and remembered (§2.10) |
| **Text logo has no light-ground variant** *(new)* | The wordmark is light-on-dark, and a light ground now exists | Draw the dark-on-light counterpart and bind it to the theme token (§2.7) |

---

## 11. SUCCESS METRICS

### 11.1 Technical

- Clustering correctly groups reports of one incident
- Every lifecycle transition is validated server-side, including
  `reported → verified → en_route` in one atomic Accept and
  `fire_out → post_incident_report → closed`
- Every consequential action, including subsequent-agency Accepts, appears
  in `audit_logs`
- An observer receives 403 on reject; Admin receives 403 on reject
- Only a Fire Volunteer or BFP Sub-Admin can reject
- The Accept endpoint is idempotent for the same actor on the same Area
- `flutter analyze` clean; **21** mobile widget tests; **86** backend test
  functions

### 11.2 Operational

- Time from report to first Verify, and from Verify to first Respond
- Time from Accept to Arrived
- Time from Fire Out to Post-Incident Report filed
- Proportion of Areas reaching `high` confidence *(currently zero — §10.3)*
- False-alarm rate (from the Post-Incident Report flag)

### 11.3 Research

ISO/IEC 25010 and TAM instrument results (§7).

---

## 12. FUTURE

### 12.1 Recommended Next — in priority order

1. **Choose an SMS provider and integrate it.** Unblocks phone verification
   and the confidence formula.
2. **Write the v11 migration** — rename `area_status` values, add
   `false_alarm` to `post_incident_reports`, wire the Accept endpoint,
   delete the two dispatch endpoints.
3. **Scaffold the Observer Console** and wire the Accept action.
4. **Implement the Post-Incident Report** — endpoints, table columns,
   mobile captain form.
5. **Deploy the backend over HTTPS**, then delete the cleartext exception
   list.
6. **Rotate the exposed database password.**
7. **Generate a release keystore.**
8. **Select the notification sounds** with the client during pilot.
9. **Drop `dispatch_logs`** once no code path references it.
10. Offline report queuing — the design already promises it.
11. **Rewrite the citizen app at CEFR A2** (§2.10). Cheap, touches no logic,
    and it is the surface a stranger uses once, badly, in a hurry.
12. **Add Tagalog to the citizen surface** (§2.10). Larger than the rewrite and
    worth doing after it, so there is one clear set of strings to translate
    rather than two.
13. **Draw the light-ground text logo** (§2.7).

### 12.2 Long-Term Vision

Expansion to other Metro Manila cities; integration with national emergency
response; multi-hazard support; pattern-based prank detection.

---

## 13. MEETING RECORD — Meeting 12

**Date:** 7 September 2026, 3:00 PM
**Location:** NTC Room 401 or the faculty room
**Participants:** Sir Carlito L. Cunanan (adviser), M2STZ team
**Client:** Not involved

**Insights raised by Sir Carlito and reconciled by the team.**

- Police, Medical and Barangay need their own dashboards, viewing and
  tracking, with an Accept action on the map and no Reject. → §2.6, §2.5
- Admin dashboard needs a red count badge, notification sounds, and
  clickable incident cards. → §2.8, §2.9
- Evacuation site scope can extend beyond Pasay. → §2.4
- Post-response paperwork is time-consuming and should move to after
  fire-out. → §2.5.3 Post-Incident Report
- Distinct notification sounds per response-team category. → §2.8
- The citizen flow currently takes about 20 seconds and should be faster;
  the bottleneck is not yet identified. → §6

**Reconciled by the M2STZ leader.**

- The four-tier hierarchy — Admin, Sub-Admin (team captain), Response
  Team, Citizen (§2.6).
- Observer platform is web (§2.6, §3.1).

**Applied in v11 as a further simplification.**

- The two-step verify-then-dispatch was collapsed into a single Accept
  available to Admin, Coordinators and Observers (§2.5.1).
- Manual choice of truck and roster at dispatch time was moved to the
  Post-Incident Report (§2.5.3), so responders can leave the moment Accept
  fires. This came from the team's own review of the v10 lifecycle after
  Meeting 12, not from Sir Carlito directly.

---

## 14. CONCLUSION

v8 described a system that was designed. v9 described one that exists. v10
described one that had been reviewed. **v11 describes one that has been made
simpler.**

The three core innovations remain implemented and working: progressive
verification, 300 m crowdsourced corroboration, and area-based clustering
with versioning and merge. The four-tier role model, formalised in v10,
stands. What v11 changes is the operator's workflow: Accept is now one act,
not two. The paperwork is now after the fire, not during it. Admin does not
route by hand any more, because the reporter already said who they wanted.

What v11 also does, following v9's example, is write down what does not yet
work. The migration is not written. The Observer Console is not
implemented. The Post-Incident Report is not implemented. Notification
sounds are placeholders. Each of those is recorded in §10.3 with what it
needs, because a document that only lists what went well is not much use to
whoever picks this up next.

---

*Document maintained alongside the code at `MASTER_CONTEXT_v11.md` in
`M2STZ-Crew/replit-backend`. Section numbering follows v8 through v10 so that
code comments referencing "Section 2.6", "Section 7 #22" and similar remain
valid.*
