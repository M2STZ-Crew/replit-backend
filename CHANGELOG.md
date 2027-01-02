# Changelog

Versions follow `MAJOR.MINOR.PATCH`. MINOR tracks the Master Context generation
(1.12.x implements `MASTER_CONTEXT_v12.md`). The backend and both web consoles
carry the same number; the mobile app (`replit-android`) did too until its new
design became version 2 (24 December 2026: app 2.0.0 is what 1.12.70 was).

---

## v1.12.77 — 2 January 2027 — Newer packages, and photos only as JPEG or PNG

Server and Admin console. **No migration**, and the apps go on working as they are.

- **22 packages are new**, 14 of the server and 8 of the console: each in the first version
  without the holes that are known today, or close to it. GitHub says so from now on when
  another one turns up. One of its warnings stays: it is about a part of Pillow that RepLiT
  doesn't use, and no repaired version is listed yet.
- **The server opens photos only as JPEG or PNG**, which is what phones send. Anything else
  is refused, whatever it calls itself.
- The console's pages look and work as before. Its router is a new major version and would
  have shown an empty page after signing in on a slow line; "Opening the Admin console…"
  stands there, as it did.

---

## v1.12.76 — 2 January 2027 — A console in the background stays awake

Server and Admin console. **No migration**, and the apps go on working as they are.

- **A console in the background rings.** Edge puts a page to sleep that nobody has looked
  at for 15 minutes, and then it heard of no new fire. The console now keeps itself awake
  for as long as somebody is signed in.
- **One that sleeps all the same isn't counted as reached.** The browser keeps a sleeping
  page's line to the server open, and the alarm took it for a station: the next stations
  were asked only after three minutes, and whoever reported the fire wasn't told at once to
  call 911. The console now answers the server every 30 seconds, and after two missed
  answers the alarm goes on without it. A page opened before this version counts as before,
  until it is loaded again.
- An incident's card shows its place in full, and the buttons of a row stand in line.

---

## v1.12.75 — 2 January 2027 — An organization can have a second Admin, and older incidents are found again

Server, Admin console and the citizens' website: the second part of what the check before
v1.12.74 found. **One migration**, additive (`reports.place_mocked`); the server before this
one keeps working on it. App 2.0.18 uses what is new here, and older versions go on working.

**The console**

- **Accounts has a tab "Admins"**, for the central hub: a second Admin for an organization,
  a new link for a password, switching one off and on. Nobody can switch off their own. An
  organization without an Admin gets its first one here.
- **Every closed incident can be found.** The list ended at the newest ones; now the server
  searches, by place and score, page by page.
- **National IDs are looked at one at a time.** The list has any length, and the photos are
  asked for when one is opened. If new ones came in meanwhile, the decision asks for
  another look.
- **Five new fires in a city within ten minutes** are said on top of every page: one big
  fire, or reports that are not true.
- **"Place comes from a fake-GPS app"** stands where "Place set on the map by hand" does:
  on the alarm, the incident, its reports and in the CIAR.
- **Government offices apply with a signed letter**, on the office's letterhead. They have
  no SEC certificate.
- **RepLiT comes from Google Play only.** The download page is gone, and its address, the
  console's `/installation`, the citizens' website and the emails lead to Google Play. A
  phone that still runs the file from that page is told with each new version that it is
  outdated and where the new one is.
- **A file of hydrants is taken as a whole or not at all**, and says which lines are wrong.
  One within 5 m of a hydrant that is there already is the same one.
- The pages have the protection headers that the citizens' website has.

**Fires and crews**

- A photo whose own place is damaged no longer stops the report, and a picture of a size
  that no phone takes is refused.
- The same fire code by the same person within 20 seconds is one code, and rings once.
- Rejecting asks for another look if the fire has got further in the meantime.
- A fire that was merged says which one it went to, so that a crew's directions follow.
- Who reads the fire codes, who may answer "Do you see it too?" and who gets a proposal for
  the map follows the fire and the city, and testing stays apart from real.
- The PDF of a long incident report downloads. A row can run over the page.

**Accounts and privacy**

- **Signing out everywhere, or a new password, ends the other sign-ins at once**; it took
  up to an hour. Only the phone signed in last gets an account's alerts.
- A link to set a password works once. Too many wrong passwords hold up who tries them, and
  no longer the account's owner.
- Name and birth date stay as they were when the ID was checked. Changing them starts the
  check again.
- ID photos that nobody has reviewed after 30 days are deleted, and their owner is asked to
  send them again.
- Citizens see where a fire is, and no longer the exact place of each report.
- **DeepSeek gets codes in place of names and numbers** for the CIAR, and the server puts
  them back into the text. The app asks teams to leave out the names of victims.
- Links to confirm an email are counted per account.
- The privacy page names every company that gets data, and both pages say what an
  organization applies with.

## v1.12.74 — 2 January 2027 — Every fire reaches a station, or its reporter is told to call 911

Server, Admin console and the citizens' privacy page. A check of the whole system, line by
line and with tests on a real database, came before it. **Four migrations**, all additive;
the server before this one keeps working on them. App 2.0.17 uses what is new here, and
older versions go on working.

**A report**

- **It is saved together with its fire, or not at all.** A report could stand without a
  fire, and its sender read that it was sent.
- **The alarm goes first, everything else after it.** The photo is stored beside it, with
  two more tries, and a storage that is slow or full no longer stops a report.
- **An alarm that stumbles rings again.** A step counts once the phones have it. Every 20
  seconds the server looks for fires whose stations were never rung, also after a restart.
- **Nobody reached: the reporter is told at once, "Call 911 now".** And once more when no
  station has answered within 6 minutes.
- **Two reports in the same second are one fire.** So is a later one, as long as somebody
  works on that fire, or its last news is less than an hour old.
- **How exact the place is, and when it was written.** A phone may know it only to about
  2 km, a place may be set on the map by hand, and a report may have waited for a signal.
  Stations read it, in the lists, on the incident and in the CIAR. An inexact place alerts
  the cities around it too.
- RepLiT covers Metro Manila: a report from elsewhere is told to call 911.
- **Rejecting a fire a neighbour has just reported as well** asks the coordinator to look
  at the new report first.

**Crews and stations**

- **Going to a second fire leaves the first, and "I can't go" takes it back** until the
  crew is there. When nobody else is going, the fire's stations are alerted again.
- **Suspending an organization takes its crews off their fires**, and alerts again where
  nobody else is going.
- Who may reject, merge, answer an alarm request or say that a crew arrived follows the
  fire: the stations it has alerted, the organizations going to it, and the central hub.
- **Merging two fires takes their crews along.** Two with crews on both, or one that has
  ended, stay separate.
- **A truck is its organization's.** Two brigades with a "Tanker 1" are two trucks. Where
  each is goes by the server's clock, so a phone with a wrong one no longer freezes it.
- **A fire closes even if a team never sends its report.** Only teams that went owe one.
  The central hub can stop waiting, and after 7 days the CIAR is written with "No report
  from" and why. Fires that wait already have 7 days from today.
- A strike nobody confirms ends after 30 days, and after 3 days the person who gave it may
  decide an appeal, which the audit log notes: with a single reviewer, nobody could.

**Metro Manila's size** (measured with 100,000 made-up citizens)

- **One message for everybody.** A fire's news went out phone by phone, and was written
  into 100,000 lists. It is one entry now, and above 1,000 phones one message per language
  that Google passes on: half a second in place of more than an hour.
- Any number of station phones can be alerted at once, ten at a time.
- **Map layers are sent again only when they have changed.** An unchanged one costs a few
  bytes.
- **Old things are deleted, once a day:** alerts after 30 days, where crews were 7 days
  after their fire ended, and phones signed out 30 days ago. Reports, fires, CIARs and the
  audit log stay. The privacy page says so.

**The server**

- It starts without its database and connects by itself as soon as it can. The check every
  ten minutes asks for the database too.
- Requests have a size, and sign-ups, codes, emails and applications a number a day.
- The live line closes with the account, and is checked again every two minutes.
- Text messages and emails are sent after the database is done, so a slow service holds
  nobody up.
- A change of the personal email asks for the password, and the old address is told.
- Certificates of organizations that apply: up to 5 MB, deleted when the application is
  declined.
- A place on the map is deleted by an Admin of its own city, or by the central hub. The
  audit log keeps what was there, for edits too.
- `SUPABASE_SECRET_KEY`, optional: with it, and "IP address forwarding" switched on in
  Supabase, sign-ins count for each phone's own address. See `.env.example`.

**Admin console**

- **Accounts: whose phone would not ring.** "No phone" or "Alerts off" beside the person,
  and how many they are.
- Suspending or revoking an organization says which fires its crews are at.
- The central hub stops waiting for a team's report on the incident's page, with a reason.
  Everyone reads until when a fire waits.
- "Place may be 1.8 km off", "Place set on the map by hand" and "Written 2:05 PM, sent
  later" on the alert, the map's card, the incident and its reports.
- A photo that comes after its fire appears by itself.
- The audit log names the place on the map that was edited or deleted.

**For developers**

- `tests/database`: the app on a real database, 222 tests. GitHub runs them, the server's
  other tests and the console's for every pull request (`.github/workflows/tests.yml`).

## v1.12.73 — 31 December 2026 — The timeline says that BFP was asked

Server and Admin console. No migration, and the app stays as it is.

- **An incident's timeline says that BFP was asked to raise the alarm**: which level, who
  asked, and BFP's no with its reason, or that the request was taken back. Of BFP's yes it
  had the newest level only. A level raised further since has its own line now.
- An alarm request says which organization answered it (`reviewed_by_organization_name`),
  so the timeline names the station beside the officer.
- **An incident loads its own alarm requests.** It looked for them among the newest 200 of
  all incidents, so an older one's were missing.
- **Tagalog, for screen readers:** the Requests page said "humiling sa ikaw". It says "ang
  humiling sa iyo" now.

## v1.12.72 — 31 December 2026 — The Tagalog alert no longer sends anyone too early

Server only; the console carries the number. When a report is accepted, its reporter is
told "Responders are being assigned." In Tagalog it read "May mga responder nang
ipinapadala": responders are already being sent, though nobody had left yet. It says
"Itinatalaga na ang mga responder" now, with the team's name in front of it or without.
The app's own page was corrected the same day (v2.0.15).

## v1.12.71 — 31 December 2026 — An agency asked for later is alerted too

Server and Admin console. No migration, and the app stays as it is. Only a fire's first
report sounded an alarm. Medical, police or a barangay that only a later report asked for
had the fire in their list and heard nothing. "Need more help?" in the app did the same:
it answered "Added: Medical", and nobody at medical was told. (Every report asks for the
fire service, so it always heard.)

**Server**

- **A later report alerts the agencies it adds, and so does "Need more help?".** Their
  stations in the fire's own city, and in any city less than 1 km away, hear it first, by
  the rule of a new fire (v1.12.69). The neighbouring cities' join when help is needed; if
  it already is, at a 2nd alarm for example, within 20 seconds.
- To them it is a new fire, with their own recording and the reason: "Help needed: Near F.
  Victor Street. Your team is now needed at this fire. Open it to respond."
- **Once.** Whoever asks for them next, they don't hear it again, and neither does anyone
  who reported the fire or is on it already.
- **Two reports in the same second** could each take the other for the first, and the fire
  alerted nobody. Now one of them does.
- When two incidents are merged, whoever the one alerted counts as alerted for the other,
  so its next report doesn't alert them again.

**Admin console**

- It rings for such a fire as for a new one, also if the Admin had looked at it before.
  An open page changes from "View only" to "Acknowledge" by itself.
- An incident's timeline says it: "Alerted Medical in Pasay and Makati", "Asked for after
  the first report".

## v1.12.70 — 31 December 2026 — The central hub sends fire codes and asks BFP

Server and Admin console, no migration. Since 26 November 2026 an organization that isn't
going to a fire can't mark it out, send a fire code or ask BFP for an alarm. That shut the
central hub out for good: it has no crews, though the console offered it the buttons. Asked
on 28 December 2026, the user chose: only the central hub may do the last two, and "fire
out" stays with those at the fire.

- **The central hub's Admin sends fire codes and asks BFP without going.** Every code but
  FC-3 "Fire Out", which stays with those at the fire. Nothing changes for any other
  organization, nor for a coordinator of the hub's own.
- **The console says when it can't be done, and why.** It offered the codes and "Ask BFP"
  to everyone, and the server's no spoke of a button the console doesn't have. They are
  switched off now, with the reason, and come on by themselves once the organization's crew
  sets off or the crew on scene has said what is burning.
- **A place is said once, in one spelling.** An incident's page had it twice, and once with
  the street as another map spells it. The list, the live map's card, requests and reports
  say it once too.
- The window that sends a code no longer says it rings "with the fire alarm": since
  v1.12.62 that is a recording of its own.

## v1.12.69 — 27 December 2026 — A fire alerts its own city's stations first

Server and Admin console. **Migration `20261229090000_own_city_first.sql` first.** Goes
with app v2.0.13; older apps keep working and show every fire as they did. RepLiT will
soon have stations in more than one city, and a new fire alerted every one of them,
wherever in Metro Manila it was. Asked on 27 December 2026, the user chose who is
alerted first, when the others are, and what they see until then.

**Whom a fire alerts** (`app/services/alert_reach.py`)

- **First its own city, and any city less than 1 km away** ("increase the expansion from
  200m to 1km"). Where the asked service has no station on RepLiT there, its nearest one
  is alerted at once.
- **The neighbouring cities when help is needed:** nobody has acknowledged the fire after
  3 minutes, nobody is on the way after 8, the alarm is 2nd or higher, or someone asks for
  more units (FC-7, or a request for backup). **All of Metro Manila** if there is still
  nobody 3 minutes later, or at the 4th alarm.
- They hear it as a new fire, with the reason: "Help needed: Near F. Victor Street. No fire
  station has acknowledged this fire yet." Nobody it alerted before, or who is on it
  already, hears it again.
- **Until then they see it without a sound,** in their list and on their map, and can go
  and help all the same.
- **A station without a city, and the central hub, hear every fire,** as before. So does
  everyone when a fire is outside Metro Manila or its city cannot be worked out.
- What follows goes the same way: fire codes, a raised alarm, a call for help and BFP's
  alarm requests are heard at the stations the fire alerted. A request for backup goes to
  that agency's organizations around the fire, not to all of them.
- Testing accounts follow the same rules among themselves.

**What the console shows**

- A fire of another city says "In Makati" where it would say "To acknowledge". It is under
  All active, not under Routed to you, and it isn't counted. It rings and counts from the
  moment it alerts this organization.
- An incident's timeline says which cities it alerted, when and why.
- **An organization has a city.** The form to join asks for it, and the console asks an
  Admin whose organization has none. Its Admin can change it under Organization, the
  central hub for any organization.
- The hub is told of a second BFP or police organization only within one city.

The migration fills in the city of the organizations whose name or address names one; the
others keep hearing every fire until their Admin chooses.

## v1.12.68 — 27 December 2026 — Everything goes through the server

Server only; the console carries the same number. **Migration
`20261227180000_everything_through_the_server.sql` first.** Nothing changes for the
app, the console or the citizens' site, and older servers work on it too.

- **The database answers to the server alone.** The app, the Admin console and the
  citizens' site ask the server for everything, and the server decides who may see and
  do what. The roles of Supabase's own API (`anon` and `authenticated`) have no part in
  that, so they have no rights to tables, files, functions or live changes, and nothing
  made later gives them any. Row security stays on for every table.
- **It stays that way.** A test reads the migrations and fails when a later one gives
  those roles something, or makes a table without row security.

## v1.12.66 — 27 December 2026 — Testing accounts for every role, apart from the real ones

Server and Admin console. **Migration `20261227090000_testing_organizations.sql` first.**
Nothing changes for the app. From 27 December 2026: "now we need a testing accounts in
production ... it is only for testing accounts only not including the real users" and
"we need a consistent formatting of emails here".

**Testing accounts**

- **Every role can have them, Admins too.** Fires, alerts and sounds of testing
  citizens, coordinators and responders reach testing accounts only since v1.12.54.
  So does what an Admin looks after now: applications, organizations and their
  standing, accounts, National IDs, strikes, equipment, requests between
  organizations, the action record and the live channels. A testing Admin finds what
  belongs to testing accounts, every other Admin finds the rest.
- **The map is one for everybody**, so a testing Admin looks at it and changes nothing.
  It answers what testing Coordinators propose for it: the Coordinator reads the
  answer, and the map stays as it is.
- **Two central hubs, a real one and one for testing.** Organizations carry the mark
  their accounts have had since v1.12.54 (`organizations.is_practice`).
- **Whoever a testing account makes is a testing account**, and its sign-in starts with
  "testing.": testing.jdelacruz.firres@replit.com. So is an organization that the
  testing hub accepts.
- To try the public form, give the organization a name that starts with "Testing". The
  application then goes to the testing hub, not to the real one.
- A testing organization's Admin can say Away, and testing Admins see it.

**Sign-in addresses**

- **The form for an organization's Admin asks for its city and adds a number**:
  bfp-makati.admin1@replit.com, where it made .admin. The city tells two organizations
  of one name apart (three cities have a Barangay 76), and when a second person joins,
  nobody's address has to change. Addresses in use stay as they are.

## v1.12.65 — 27 December 2026 — Every stage of a fire is heard in its own voice, and the console follows it to the end

Server and Admin console. No migration. Goes with app v2.0.12; older apps keep
working. From 27 December 2026: "it needs to reload every after fire cycle (in the
phone it is fire out, while in console it is not)", "the sound isn't responsive to
every cycle" and "make the notification strictly on the lifecycle only (please hear
the voices to match their sound specifically on that function only".

**Alerts**

- **A recording plays for what it says, and for nothing else**
  (`fcm.recordings_for`, the folder NOTIFICATION SOUNDS as a table). An alert
  without a recording of its own only vibrates.
  - A second unit on its way played "Nearby incident" to whoever had reported the
    fire, as "Responders dispatched". That is no stage of a report: the tracker
    shows it, and no phone goes off.
  - A call for help on scene, a request for water, equipment or backup and BFP's no
    rang as a new fire. A strike played "Rejected", good news included.
  - A phone whose app is too old for a recording vibrates; it played another one.
- **"Nearby incident" is for citizens.** Coordinators and responders within 100 m of
  a new fire heard it together with their own agency's alarm.
- **Each is heard to its end.** Acknowledged, On route and On scene can come within
  seconds, and each one's sound cut off the one before. The next leaves the server
  when the phone has played the last, after 15 seconds at the latest.
- **Whoever was alerted to a fire near them hears that it is out** ("Yes, tell them").
  "Nearby incident" was the last they heard of it. Only the citizens who got that alert,
  and in its place on their phone; not those who chose Ignore or Not in the area, nor
  whoever reported the fire, who hears it already.
- **Titles say what the voice says**: Report acknowledged (was Report verified), Fire
  out (Incident resolved) and Report rejected (Report closed).
- Nobody is alerted to what they did themself: whoever reports a fire and also
  answers it hears neither.
- The answer to a map change is only in Notifications.
- Two alerts that nothing had sent for months are gone (`responder_dispatch`,
  `incident_routed`).

**Admin console**

- **Fire out, closed, declined and rejected show within a second**, on the incident's
  page and in the lists. A fire leaves the live feed when it ends, and the page went by
  the feed, so it said On scene until it was reloaded. It now follows the incident
  itself, and reads it again every 30 seconds in case the connection dropped.
- A note says so on every page: "Fire out: Near Boni Avenue", with Open.
- The alarm for a new fire stops for a team once that team has acknowledged it, also
  when a phone did it.
- Statistics and the Reports page read again when a fire changes.

## v1.12.64 — 26 December 2026 — Risk zones wait until they are turned on

Admin console only. No migration, and nothing else changes on the server. Goes
with app v2.0.11, where it is the same.

- **The live map opens without Risk zones**, which colours every barangay. Its
  switch turns it on, as it does Barangays. 26 December 2026: "make the risk zone
  aren't open in default".

## v1.12.63 — 26 December 2026 — A new fire comes up on the live map with its photo, and the console moves

Server and Admin console. No migration. Goes with app v2.0.9; older apps keep
working. From 25 December 2026: the animations and vibrations chosen that night,
and "high = red, medium = orange, low = yellow".

**Admin console, a new fire**

- **The live map goes to it.** The map glides there, the marker drops in and a
  card pops up with the photo (a click enlarges it), the place, the time, how
  many reported it and what the citizen wrote, with Open incident and Stop the
  sound. Like the sound, only for the Admins whose agency was asked.
- It stays put while an Admin is at work on it: with a panel open, or for half a
  minute after they moved it. The card then has Go there.
- Of two at once the newest comes first; "1 more new fire" and Next lead to the
  other.
- **On every other page the alert on top shows the photo**, with Show on map
  beside Open incident. It slides in, and its edge pulses until it is answered.
- In the list a new fire slides in and glows once, rows glide to their new
  place, and a status that changed flashes.

**Admin console, everywhere**

- The live map glides to the fire that is picked, and units glide from one
  position to the next. They jumped every six seconds.
- An incident's steps fill one after the other. Buttons dip, show that they are
  working and end in a check. The highlight in the menu and the line under the
  tabs glide, pages fade in, and the Dashboard counts up.
- A computer that asks for less motion gets none of this.

**Fire risk in three levels, on every map**

- High is red, medium orange and low yellow, by how crowded a barangay is and how
  far its nearest fire station (`app/services/fire_levels.py`). High is what it
  was. "Estimate, not from BFP" is no longer written on the map, but outside
  Pasay it still is RepLiT's own estimate, and low doesn't mean safe:
  `docs/data-sources.md` says how weak it is.
- `GET /map/barangays` says each one's `fire_level`. `risk` and `fire_risk` stay
  as they were, high alone: app 2.0.8 and before paint any of them red.

**Server**

- **A call for help and a raised alarm each vibrate in their own rhythm** on app
  v2.0.9: two short and one long for "Fire escalation request" and "Fire code",
  four even ones for "Fire escalated". A new fire keeps its three long ones. A
  channel's vibration is fixed once a phone has it, so these are new channels
  (`RHYTHMS_SINCE`); app 2.0.6 to 2.0.8 keeps its own.

`npm test` in `admin-web` also checks the order of the cards and how units glide.

---

## v1.12.62 — 25 December 2026 — Escalation requests, raised alarms and fire codes are said aloud

Server and Admin console. No migration. Goes with app v2.0.6; a phone on an
older app keeps the fire alarm for all three. From 25 December 2026: "put the
sounds", six recordings, each in English and in Filipino. All three rang as a
new fire before.

**Which one plays when, in each person's language**

- **"Fire escalation request"**: the phones of BFP's coordinators when someone
  on a fire asks BFP for a higher alarm, and, new, the console of BFP's Admins.
- **"Fire escalated"**: the phones of the crews and coordinators on a fire when
  BFP raises its alarm, whoever asked when BFP approves, and the console of the
  Admins on that fire.
- **"Fire code"**: phones, for the codes that ask for help: FC-6 water, FC-7
  more units, FC-8 casualty.
- Unchanged: FC-1 to FC-5 only vibrate, a declined request keeps the fire alarm,
  and citizens feel a raised alarm without a sound.

**Admin console**

- **A new escalation request is on top of every page** for whoever sets the
  alarm level: the level, the fire and who asked, with Open request. Only the
  number in the menu changed before. It stays until it is opened, dismissed or
  answered by anyone, and a desktop alert says it when the tab is out of sight.
  After a reload, one of the last half hour that nobody answered here is told
  again, like a new incident.
- The voices wait their turn: never over each other, nor over a ringing fire.
  They follow the volume and mute of their category in Settings, and a voice
  that won't load is that category's alarm.

**Server**

- `send_to_tokens` picks the sound for each phone: the voices need the channels
  app v2.0.6 makes (`STAFF_VOICES_SINCE`).

`npm test` in `admin-web` checks the voices.

---

## v1.12.61 — 25 December 2026 — The console stays signed in past the hour; a hydrant has a name in the CIAR

Server and Admin console. No migration. Every app version keeps working. Found
while testing app 2.0.4 with the practice accounts.

**Admin console**

- **New fires keep ringing after the first hour.** A sign-in is good for one
  hour, and the console kept nothing to renew it with: from then on the server
  refused every request, and a console left open neither showed nor sounded a
  new fire. It now renews by itself, five minutes before the hour ends, as the
  app always has. One renewal runs at a time, across the browser's tabs too.
- A sign-in that can't be renewed (the account was opened on another device, or
  turned off) goes to the sign-in page, which says why.
- **"New fires can’t reach this console"** is on top of every page once the
  server hasn't answered for about half a minute, until it does. Only Incidents
  said so.
- A console that was closed for 12 hours asks for the password again. One that
  stays open doesn't.
- Signing out in one tab signs out the browser's others.
- On a narrow phone the Dashboard no longer cuts "Mga request na sasagutin", and
  an alert's button is in line with its text.

**Server**

- **A password change keeps the device it was made on signed in**, as it says.
  It was set with the service key, and Supabase then ends every sign-in: the
  phone or console couldn't renew, and was signed out within the hour. `POST
  /auth/me/password` now sets it through the device's own sign-in.
- **A moment without Supabase no longer looks like a bad sign-in.** The server
  asks it for its signing keys every ten minutes. When it didn't answer, every
  request just then was a 401, which the app and the console sign out on. The
  keys the server has now stay good meanwhile, and a sign-in it truly can't
  check is a 502.
- **The CIAR names a hydrant.** 1,254 of the 1,274 hydrants have only a city for
  an address, so it said "Water used: Pasig City". It now says "Fire hydrant,
  225 m from the fire", and the full address when there is one. The server gives
  the names whatever the app sent, and a hydrant two teams used is listed once.
  A CIAR already written stays as it is.

`npm test` in `admin-web` checks the sign-in.

---

## v1.12.60 — 25 December 2026 — Hydrants are Unverified, Functional or Non-functional; map layers for all of Metro Manila; shorter texts

Server and Admin console. One migration to apply **before** this deploys, then
`python scripts/load_metro_layers.py` once; both are re-runnable, and v1.12.59
keeps working in between. Goes with app v2.0.4; app 2.0.3 keeps working. From
the four things asked on 25 December 2026.

**Hydrants and fire tanks**

- **Three statuses, no percentage** ("downgrade hydrant from levels (0%, by 5%
  to 100%) to unverified (and make all the hydrants unverified because they need
  to verify it), functional, and non-functional only"). All 1,274 hydrants and
  the 11 fire tanks start Unverified. Only a check on site says otherwise, by a
  Fire Volunteer or BFP coordinator or responder: `POST
  /map/hydrants/{id}/ground-truth` and, new,
  `/map/underground-cisterns/{id}/ground-truth`. It counts for six months, as
  before; `DELETE` takes it back. An Admin's form and a coordinator's proposal
  no longer set a status, and BFP's own list stays on record only.
- **"Did it work?" instead of "How much is left?"** A water reading at a fire
  says `worked`; from a fire team it is a check too. The Post-Incident Report and
  the CIAR name the sources used and whether each worked. A CIAR already written
  stays as it is, and a percentage app 2.0.3 sends still counts: a source that
  gave any water worked.
- Low pressure, No access and Under maintenance are gone. A river or pond is
  Accessible or Restricted. "Nearest water" leaves out what a check found
  Non-functional.

**Map layers for all of Metro Manila**

- **High fire risk** outside Pasay is an estimate from how crowded a barangay is
  and how far its nearest fire station, always marked "estimate, not from BFP":
  279 of 1,509 barangays. Pasay keeps its own list. Checked against that list the
  estimate does only a little better than chance; `docs/data-sources.md` has the
  rule and the numbers. `GET /map/barangays` carries it as `fire_risk`.
- **221 fire stations, 238 police stations and 176 hospitals** from
  OpenStreetMap: `GET /map/facilities`, and an Admin edits them in Map settings.
- **868 basketball courts** join the evacuation sites, 789 of them marked "No
  roof" (`has_roof`).

**Admin console**

- **An incident asked of other agencies opens again.** Since v1.12.57 an Admin
  who opened one got "This screen stopped working": its timeline read the roll
  call, which such an Admin does not get. The same happened when that read
  failed.
- Hydrants and tanks are gray, blue with a check, or red with a slash. Places are
  dots until the map is close enough to tell them apart. Map settings has
  Stations and Hospitals, and "Has a roof" for a site.
- **119 texts are about a third shorter** ("cut off filler words"), in English
  and Tagalog. Consents, the privacy policy, the terms and every warning before
  something is deleted stay as they were.
- A page no longer says the same thing twice when a registration link is bad or
  the server cannot be reached, and a lost connection is not called a bad link.

**Alerts** are shorter too: the text no longer repeats its title.

---

## v1.12.59 — 25 December 2026 — SOS is free again after "no fire found"; RepLiT says "citizen"

Server, Admin console and both websites. No migration. Goes with app v2.0.3,
and helps the phones that still have an older one. Found by trying app 2.0.2
from the report to the CIAR with the practice accounts.

**Server**

- **"No fire found" ends the report on every phone.** Up to app 2.0.2 the
  report screen did not know the ending a unit gives on scene ('declined',
  v1.12.56): it fell back to "Waiting to be accepted", and SOS led back to it
  for twelve hours, so its reporter could send no new report. A citizen's app
  is now told 'rejected', which every version knows, on `GET /areas/{id}` and
  `GET /reports/mine`; `declined_at` and `area_declined_at` beside it say which
  of the two it was. Staff, and Track it live, are told the status as it is.
  Only a practice report had been declined so far.
- **The neighbours' question is for neighbours.** A crew at the fire was asked
  "Is there a fire near you?" up to ten times, with the alert's sound. Whoever
  was sent or went is left out now, and so is the staff of a team that
  acknowledged the fire or has a unit there. A withdrawn unit counts as a
  neighbour again.

**Admin console**

- **An incident that is over no longer says "To acknowledge"** in the Your org
  column: it says "Not acknowledged".
- **Map settings opens where it was left.** The Water requests tab hides the
  map, and its corner was kept as its centre, some 6 km off.
- **The Audit log has words for every entry**: ID decisions, changes to the
  map's places, and the two clean-ups of 25 December showed the server's own
  names. A test now asks for them.
- On a narrow screen the tab just picked comes fully into view.
- Four files nothing uses are gone: the old Water resources page, the
  dashboard's old live map, the old incident summary and its time label.

**Everywhere people read it**

- **"Citizen" instead of "resident"** (25 December 2026: "please change the
  word "resident" to "citizen""), and "mamamayan" in Tagalog: alerts, emails,
  messages, the CIAR's lines and its narrative, the console, the citizens'
  site with its privacy policy and terms (dated today; nothing else in them
  changed), and the APK page. The names inside the code and the API stay, and
  so does what is already on a locked CIAR.

---

## v1.12.58 — 25 December 2026 — Deleting an account works

Server only; the app and the console are unchanged. Two migrations to apply, in
this order, **before** this deploys. The first changes no row; the second moves
the false entries described below. Both are re-runnable.

- **An account can be deleted.** The audit log refuses every change to an
  entry, and its link to the account asked for one: deleting an account blanked
  its id on its own entries. So no account the log named could go, and asking
  for the deletion is itself an entry. No deletion had ever gone through; no
  resident had asked for one yet.
  `20261225090000_deleting_accounts_works.sql` makes the id a plain id. The
  log's lock is as it was, and an entry is now never rewritten at all. Once the
  account is gone its id leads to no one.
- **One account that cannot go no longer holds up the rest.** Supabase answers
  a deletion the database refused with a 500, which ended the hourly run: every
  account after it waited, and so did the expiry of prank-report strikes. The
  residents who signed up from 19 November and never confirmed their email are
  deleted from now on, as v1.12.38 meant.
- **"Deleted an account" is written once the account is gone**, by System. It
  was written before each try, so one resident was recorded as deleted every
  hour from 20 November while still there.
  `20261225090100_false_deletion_entries.sql` moves those entries to
  `backup_20261225`, and the log gains one entry that says so.
- **Deleting an organization is refused when anyone in it is on an incident's
  record**, also for a team they were moved from: an account takes its
  dispatches and acknowledgements with it. A deletion that stops halfway says
  how many accounts went.
- **A resident's own entries keep no address or device**, as the privacy page
  says: they stay in the log after the account is gone.

---

## v1.12.57 — 24 December 2026 — The Admin console follows the new design; requests between organizations, AFK, the six-part CIAR

Backend and admin console. Goes with app v2.0.2 (Stage 4 of the Figma
overhaul). One migration, `20261224090000_console_features.sql`, to apply
**before** this deploys: the server reads and writes all of it. It only adds
columns, a small counter table and a trigger, and gives a reference to the
incidents that already have a report (their "updated" time stays). Older apps
ignore the new parts.

**Admin console**

- **Every screen is redrawn from Figma page 10 (Admin Web Experience)**, in
  dark and light, English and Tagalog, on a computer, a tablet and a phone:
  signing in, the affiliate request and its review, Admin registration, the
  start-up screens, Dashboard, Incidents and an incident's page, Overlap,
  Live map, Map settings, Alarm Escalations, Reports & CIAR, Audit log,
  Organization, Accounts, ID review, Prank reports and Settings.
- **Alarm Escalations is one inbox** (ADM-40 to ADM-46): alarm requests, what
  Coordinators ask from the scene, and what other organizations ask, with
  Inbox, Sent and History. An on-scene request can be passed on.
- **Away from keyboard** (ADM-71, ADM-72): an Admin's own switch in Settings.
  Others see the organization greyed out with "AFK", and a notice on a fire
  that waits for it. Nothing is blocked.
- **An incident's page** (ADM-26) shows the safety roll call, on-scene
  requests, the help asked of others and which reports are still owed.
- **Reports & CIAR** (ADM-60 to ADM-66): the six parts, corrections, and the
  audit trail of one incident. The Audit log says things in sentences.
- **The live map opens on the fires that are burning**, else on all of Metro
  Manila; Map settings opens where that browser last left it.
- "Outside Pasay" is gone: a map point says its own city. The Tagalog follows
  the app's words.

**Server**

- **Requests between organizations** (Figma ADM-41 to ADM-44).
  `POST /field-requests` asks one organization for water or equipment, or every
  Admin of an agency for backup, on an incident routed to the caller's; with
  `passes_on` it passes an on-scene request on and tells whoever asked. An
  answer is acknowledged, accepted, declined or taken back, with a note.
- **`PUT /organizations/mine/availability`** is the AFK switch.
  `GET /organizations` adds `away_since` and `admin_count`.
- **The six-part CIAR.** Once every team that joined has sent its
  Post-Incident Report, the server writes the CIAR and attaching it closes the
  incident, in one transaction. Parts I to V are built from the records; the
  AI writes only the narrative, Part VI. It is never edited or rewritten. A
  try that fails is made again every ten minutes (`app/workers/ciar.py`).
  Without an AI key the last report closes the incident, as before.
  `GET /incidents/{id}/ciar` gives the parts and where it stands.
- **Corrections** (`POST /incidents/{id}/corrections`, Admins only): what the
  CIAR says, what is right and why, kept in the audit log beside it, and shown
  with it on the console, in the app and in the PDF.
- **The Post-Incident Report's scene profile**: `smoke_colours`,
  `scene_signs`, `water_used` and `backup_arrived`, all optional.
  `GET /incidents/{id}/post-incident-report/prefill` fills in the water and
  the backup from the records.
- **Report references** ("IR-2026-00142"), given when an incident's first
  report is filed. Practice fires count on their own.
- `GET /incidents/{id}/nearest-water`: the closest usable source within 2 km.
- `GET /map/hydrants`, `/map/bodies-of-water` and `/map/underground-cisterns`
  give staff the last level a crew recorded; residents get none.
  `GET /team/responders` adds each one's position, last vehicle and whether
  they have signed in. `GET /audit-logs` adds the incident's reference and what
  was burning.
- **"I need help" goes to the Coordinator and the units on scene only**; an
  Admin sees the counts, on the server too.
- `DEEPSEEK_MAX_TOKENS` now defaults to 2048, so a long narrative is not cut.

---

## APK page — 18 December 2026 — Google Play first

Web only (`apk-web/`, `residents-web/`); the server is unchanged, so it keeps
v1.12.56. Google Play's open testing serves app v1.12.71 to anyone in the
Philippines since 18 December 2026, coordinators and responders too (14 Dec:
"Move them to Play").

- **The download page leads with Google Play.** "Install from Google Play"
  comes first; the APK stays below it for a phone without Google Play, with
  its version, size, steps and Play Protect note as before.
- People with the page's copy are told to uninstall it first, then install
  from Google Play and sign in with the same email and password: the two
  copies are signed with different keys, so Google Play can't install over it.
- The residents' site's "Get the Android app" link says the same.
- With it, the repository variable `PLAY_SWITCH` is now `true` in
  `replit-android`, and release 1.12.71's `latest.json` says
  `switch_to_play: true`: APK copies from 1.12.67 on show "RepLiT is now on
  Google Play" with "Open Google Play" (and "Update without Google Play").

---

## v1.12.56 — 17 December 2026 — Decline on scene, on-scene requests, Runs

Backend and admin console. Goes with app v1.12.71 (Stage 3: the Figma
redesign of the Responder and Coordinator app). Two migrations to apply, in
this order, **before** this deploys (the server reads and writes all of it):
`20261217090000_declined_status.sql` (the new status; Postgres cannot use a
new enum value in the transaction that adds it), then
`20261217090100_field_ops.sql`. Nothing existing is changed or deleted, and
both are re-runnable. Older apps ignore the new parts.

- **Decline on scene** (PRD v13 §4.5.3; Figma RES-15 to RES-17, COO-21).
  `POST /incidents/{id}/decline` (form: `category` = prank,
  already_extinguished, wrong_address or other; `narrative`; optional JPEG or
  PNG `photo`). Only a unit of a fire team going to the fire (an active
  dispatch), while it is on the way or on scene, and before anyone has said
  what is burning (409 `fire_confirmed` after). One transaction: the new
  `declined` status, the `decline_reports` row, every unit's dispatch
  completed (their location sharing stops), and the audit row with the
  report's words.
  - The residents who reported hear "No emergency found". A prank gives the
    first resident's report a strike, as a Coordinator's reject does, and
    a declined fire can be marked like a rejected one.
  - `declined` is an ending: off the active feed, never versioned, no
    Post-Incident Report or CIAR. The PDF says "Declined - no fire found".
  - Area responses carry `declined_at`; the app offers a decline only when
    the server sends it.
- **Each unit's own arrival.** `dispatch_logs.arrived_at` is stamped when a
  unit arrives (its button or its GPS); `areas.arrived_at` stays the first
  unit's.
- **Runs** (Figma RES-12). `GET /incidents/runs`: the caller's own runs,
  newest first, with this month's counts (runs, arrived, stood down).
- **On-scene requests** (PRD v13 §4.7; Figma RES-18, COO-20). A unit on scene,
  or a Coordinator of an organisation going to the fire, asks its own
  organisation's Admins for water (an amount), equipment (what is needed) or
  backup (an agency), with an urgency: `POST /incidents/{id}/requests`;
  `GET` lists the organisation's requests for that fire. The Admins get an
  inbox item and a push; `GET /field-requests?status=` lists them (sent and
  acknowledged by default) and `POST /field-requests/{id}/answer` marks one
  seen or done, which tells whoever asked. Screens watching get a
  `field_request` event. Practice accounts and real ones never see each
  other's requests.
- **Water readings** (Figma RES-11, "Used a hydrant?").
  `POST`/`GET /incidents/{id}/water-readings`: how much a hydrant, cistern or
  body of water had left after a unit drew from it, in 5% steps, for the
  CIAR's water record.
- **Admin console Requests page** (Figma ADM-41, ADM-42): on-scene requests
  are listed beside alarm escalations, newest first, with their urgency. A
  request opens its details and history, with Acknowledge and Mark done.
  New icons: construction and group-add, from the same font. Tagalog
  follows.

---

## v1.12.55 — 16 December 2026 — The safety roll call and "Fire looks out?"

Backend only. Goes with app v1.12.70 (the Figma redesign of the Citizen app).
One migration, `20261216090000_roll_call_and_fire_out_votes.sql`, to apply
**before** this deploys: the server reads and writes both new tables.

- **The roll call** (Figma CIT-10B–D; PRD §17). The 100 m alert's "Are you
  safe?" takes three answers: `safe`, `need_help`, `not_in_area`.
  `GET /notifications/respond/{area_id}` adds `choices`, the answers the
  server takes now (all three until the resident answers, then none); the app
  offers only those, so an older server keeps its one "I am safe".
  - An answer stands against a later Report or Ignore; only another roll-call
    answer replaces it. Any answer stops further alerts, as before.
  - Only residents the alert reached may answer, while the fire is live.
- **"I need help" reaches the team going** (answered "Coordinator and units on
  scene"). The phone sends where it is (`lat`, `lng`, `accuracy_m`); without
  them, the last location it sent if under 30 minutes old. Kept in the new
  `help_requests` table, which only the server reads (staff can read every
  `neighborhood_notifications` row through the database's own API).
  - Push + inbox `help_requested` to everyone with an active dispatch to the
    fire and the fire agencies' coordinators of their organizations. Before
    anyone is going, the fire agencies' coordinators who can see the fire are
    told someone asked, and see who once their team taps I am going.
  - `GET /incidents/{id}/roll-call`: the counts and the fire-out votes for
    anyone who can see the incident; who asked for help, where and their number
    only for the team going (`help_visible`).
- **"Fire looks out?"** (Figma CIT-22). Once responders are on scene,
  `POST /areas/{id}/fire-out-vote` lets a resident within 100 m (the phone's
  location, checked by the server) say the fire looks out; one vote each.
  `GET /areas/{id}/fire-out-vote` says when to offer it. The team sees the
  votes of the last 10 minutes on the roll call; the Captain still decides.
- Screens watching an incident get a `roll_call` event on its channel when an
  answer or a vote comes in, with no names or places in it.

---

- **RepLiT now says Metro Manila, not Pasay City or Barangay 76** (17 Dec
  2026: "replit is now in metro manila"). The residents' site follows the
  Figma RES frames' wording ("anywhere in Metro Manila", "For residents of
  Metro Manila"); the privacy policy and terms say "communities across Metro
  Manila", name RepLiT's central hub where they said "the barangay", and are
  effective 17 December 2026 (the contact email stays). Also the APK page's
  help lines, the admin console's sign-in, header, Incident desk, Register
  and evacuation-site lines (a new map point no longer defaults to Pasay
  City), the emails' tagline, the AI narrative's prompt, and the
  organization-suspended messages. "Outside Pasay" on map points stays: it
  describes the data and goes with the console redesign.

## v1.12.54 — 14 December 2026 — Practice fires for Google Play's review

Backend only. Goes with app v1.12.67. One migration,
`20261214090000_practice_fires.sql`, to apply **before** this deploys: the
server reads both new columns.

- **Practice accounts and practice fires** (answered "Practice fires"). Google
  Play reviews RepLiT's location in the background and the responders'
  location service from videos and its own test accounts. An account marked
  `users.is_practice` (by hand, never by the API) makes and joins only
  practice fires (`areas.is_practice`), and sees and is alerted only for
  them; every other account never sees one. In detail:
  - a report clusters only with fires of its reporter's kind, and overlaps
    pair only fires of one kind;
  - the map, the incident lists and counters, BFP's alarm queue, the overlaps
    to decide, the AI summaries, the statistics, the audit log and the owed
    Post-Incident Reports keep to the reader's kind;
  - a fire of the other kind, asked for by its id, is not found (the shared
    visibility check, every incident action, the area and its tracking, AI
    summaries, the PDF, fire codes, alarm requests);
  - the live map and the agency feeds are one per kind (`practice|map:areas`,
    `practice|agency:<agency>`), and a fire's own channels refuse the other
    kind, Admins included; the socket's sign-in reads the account's kind;
  - "Do you see it too?", residents told of a verified fire, staff told of a
    new one, captains routed one, BFP asked for an alarm, a raised alarm and
    fire codes reach only accounts of the fire's kind.
- Both columns default to false, so every existing account and fire stays
  real and nothing changes for anyone until an account is marked.

---

## v1.12.53 — 26 November 2026 — Only those going act; only BFP sets alarms; live console; affiliation finished

Backend, console and the residents' site. Goes with app v1.12.63. Four
migrations, applied after the merge with the owner's OK (26 Nov):
`20261123120000` (v1.12.52's), `20261126090000`, `20261126090100`,
`20261126090200`.

- **Only an organization going acts on a fire** ("the org can't mark fire out
  an incident if they're not going on that incident"; answered "Same rule").
  Fire out, fire codes and alarm requests need the organization to be going
  or on scene (409 `not_going`), in the app and the console alike. BFP raises
  the alarm from anywhere.
- **Only BFP sets alarm levels** ("central hub shouldn't raise an alarm";
  answered "Ask BFP, like FV"). The central hub asks BFP, like a Fire
  Volunteer, and no longer raises or approves; the database agrees once
  `20261126090000` is applied.
- **The console hears changes within a second** ("the web isn't fast";
  answered "Live, within a second"). It listens on the server's live channel
  and reads again what it shows; its 12-second check stays as a fallback.
- **Open incident** on an alarm escalation, instead of the whole address.
- **The SEC certificate is really uploaded** (answered "Real private
  upload"), to a private bucket only the central hub opens.
- **A declined applicant is told**, without the reason.
- **An accepted organization sets up its own Admin** (answered "One-time
  Admin link"): a link valid 48 hours, once, to `/admin-registration`.
- **Accounts and organizations change only through the server** (answered
  "Tighten"): the database's direct-write policies go.
- **Terms** on the residents' site, and the privacy page's contact email.
- The hub is warned before accepting a second BFP or police organization.

---

## v1.12.52 — 23 November 2026 — The fire type before the alarm; On route

Backend and console. Goes with app v1.12.62. One migration, written and not
yet applied: `20261123120000_positive_alarm_after_fire_type.sql`.

- **No alarm before the fire type** ("they can't raise an alarm level if
  someone isn't fill-up the fire type first"; "before to proceed with
  positive fire alarm, someone should fill the fire type first"). Asking for,
  raising and approving an alarm level are refused (409 `fire_type_first`)
  until somebody on scene says what is burning. With the migration applied,
  Positive Fire Alarm is set when the fire type is first given, instead of at
  the first verify, and the database refuses any level before it.
- **The first team on scene says what is burning** ("the first one who can
  fill-up the fire type is the one who comes the incident first"). Another
  team gets a 409 `first_on_scene_answers` for 5 minutes after the first
  arrival; then any fire team on scene can, so an alarm never waits on one
  phone.
- **On route** replaces "En route" in every text the console shows.

---

## v1.12.51 — 23 November 2026 — Coordinators managed like Responders; affiliation, checked end to end

Backend and console. No migration. The app is unchanged (its 1.12.61 only
corrects the affiliate link).

### Security
- **Accepting an affiliate always makes a new Coordinator account**, with a
  made @replit.com sign-in, and emails the contact a link that confirms the
  address and sets the password, as for every Coordinator since 6 November.
  An account that exists is left as it is.
- **A suspended or revoked organization is frozen on the socket and in
  alerts too.** Its open connections close, new ones are refused, and new
  fire, routing, alarm, fire code and reminder pushes skip its people.
- An organization is not deleted while an account is still in it.

### Changes
- **Coordinators are managed like Responders** ("please make the account
  management in coordinator and responder the same. they can do all those
  managing things in coordinator and responder too that send that link and
  things"; answered "Admin console only"). In Accounts an Admin edits name,
  title and mobile, sends a password link, turns off and on, and sees who is
  on a fire; the central hub also moves one within an agency. One service,
  `app/services/staff_admin.py`, holds both kinds' rules.
- New: `GET /admin/coordinators`, `PATCH /admin/coordinators/{id}`,
  `POST /admin/coordinators/{id}/password-link`.

### Affiliation ("check the whole affiliation thing")
- Accepting is one transaction: of two Accepts at once, one organization.
- The address reaches the organization. The form asks the contact person's
  name, which becomes the Coordinator's; it was the organization's name. The
  hub can correct it as it accepts.
- Accept and decline are in the audit log, which names every affiliate and
  Coordinator act.
- The hub sees who and what was listed, and is warned of a name already on
  the network.
- The form says what it does: no email promised on a decline, and only the
  certificate file's name is sent, which it never said.
- The public form refuses @replit.com and undeliverable contact addresses,
  takes bounded lists and one-line text (a line break in a name broke the
  approval email's subject), and its acknowledgements stop at 30 an hour.
- **Forgot password?** A staff member's personal email no longer swallows
  the reset of the account that signs in with that same address.
- Emails' logo comes from the console's current address, and a welcome says
  where to get the app.

---

## v1.12.50 — 23 November 2026 — The Admin console: frame, Statistics, one Map settings, polish

Backend and console; the app is unchanged. The last of three releases for the
22 Nov list (ADMIN-ISSUES.md). No migration.

### Changes
- **Header** ("Palitan nalang to ng Settings Button"; answered "Quick menu +
  mute warning"). One gear with quick settings. It shows a red dot and Sound
  off while the alarm cannot be heard.
- **Sidebar** ("Lagyan ng Sidebar Toggle"; answered "In the sidebar"). It
  collapses to icons with tooltips and counts, at any desktop width, and is
  remembered by the browser. Settings is the size of every other item, and it
  and the account stay in view.
- **Dashboard** (answered "All incident tables", "Active + to acknowledge"
  and "Statistics dashboard"). The Incidents card is the active fires routed
  to the Admin and how many still need acknowledging. No incident tables.
  Statistics replaces Response measures (`GET /incidents/statistics`,
  `app/services/incident_statistics.py`): four measures against the period
  before, fires per day, top barangays, alarm levels and fire types, over 7,
  30 or 90 days, for the Admin's organization or all. Days before the records
  began read No records, never zero.
- **Incidents** (answered "Same rule as the card" and "Custom, every page").
  No Agency filter. To acknowledge lists what the Admin's organization hasn't
  acknowledged. Every filter and console form uses one dropdown, for keyboard,
  screen readers and touch, with counts on its options.
- **Water resources is in Map settings** (answered "All open, same rights"
  and "Into the side list"). Map and Water requests tabs. The side list has
  search, a status filter, status in color and the last check with who. What
  each Admin may change is as before.
- **Polish on every page** ("Gawing smooth and premium"; answered "Polish
  current design"). One hover, press and focus, 150-250 ms, stopped under
  reduced motion; skeletons in the shape of what is coming; one alignment and
  type; text readable on both grounds; 44 px targets on touch screens.

### Fixed
- The alarm escalation form cleared itself at every poll.
- Organization said "No organization on this account" while it loaded, or
  when it could not load.
- The incidents table hid Open at 1280 and 1366 px.
- Several ringing fires covered the map, and the last one's Open could not
  be reached. Over a map they now scroll among themselves.
- The live map showed no places, and no word, while they loaded or failed to.
- On the light ground the CIAR's selected part could not be read.
- The audit log said "1 entries". The organization's details called a
  Coordinator Sub-Admin.

---

## v1.12.49 — 22 November 2026 — The alarm status everywhere; Admins manage responders; Alarm Escalations

Backend and console; app v1.12.60 goes with it. The second of three releases
for the 22 Nov list.

Migration `20261122090000_under_control.sql` (two empty columns on `areas`).
The backend works without it, and until it is applied nobody is shown Under
control: an FC-2 is recorded as a code only and withdrawing answers
`migration_pending`.

### Changes
- **The alarm status everywhere** ("fire alarm status can be seen in any
  details info"; answered "Level + situation" and "Everyone, everywhere";
  `app/services/alarm_status.py`). The incident, area, tracking, map and report
  payloads carry the level, who set it, and Under control while in effect. The
  console highlights it at the top of the incident and as a badge on lists and
  map cards. Residents get the organization, never a person's name.
- **Under control** (answered "Coordinators declare";
  `app/services/under_control.py`). FC-2 from a Fire Volunteer or BFP
  coordinator, or from an Admin who presses fire codes, declares it on an
  acknowledged fire; a responder's still only tells command. A raise clears
  it. `POST /incidents/{id}/under-control/withdraw` takes it back, and tells
  that fire's staff without a sound.
- **A raise is heard** (answered "Staff loud, residents quiet";
  `app/services/alarm_notify.py`). Only whoever asked was told. The fire's
  crews and coordinators now get the fire sound; residents who reported it or
  were alerted to it get a silent notification. Admins hear it in the open
  console.
- **Admins manage responders** ("admin can manage responders too"; answered
  "Full account control" and "Own org; hub manages all";
  `app/api/routes/admin_responders.py`, permission `accounts.responders`).
  Create, edit name, title and mobile, send a password link, turn off and on,
  and see who is on a fire. The central hub and the system Admin manage
  everyone's and move one to another organization of the same agency, not
  while on a fire. An Admin fills in a personal email only until the
  responder confirms it. Every change is audited; dispatching stays with
  coordinators.
- **Requests are Alarm Escalations** in the console, the notification and the
  errors. The water tab is Water requests. Routes and tables keep their names.

---

## v1.12.48 — 22 November 2026 — Who presses a fire code; a pulse that moves; the sidebar and search fixed

Backend and console; app v1.12.59 goes with it. No migration. The first of
three releases for the 22 Nov list ("Three, safety first").

### Changes
- **Who may press a fire code** (answered "Coordinators declare";
  `app/services/fire_code_rules.py`). Any responder of any agency, on a fire or
  not, could press any code. A responder now presses only on a fire they are
  on; crews outside the fire service press only FC-7 (more units) and FC-8 (a
  casualty). Fire out completes every response, so a fire crew keeps FC-4
  (overhauling) and FC-5 (returning) on it. Coordinators and Admins are as
  before.
- **The fire's pulse moves in production** ("make the animation of the pulsing
  incident in the web too"; answered "Ring + marker halo"; `map/FirePulse.jsx`).
  The v1.12.46 ripple passed its class through react-leaflet's pathOptions,
  which reaches the path only on the dev server: no ring moved in production.
  The class is a prop now, with a test against it coming back. The 100 m ring
  and a halo that shows zoomed out are on the live map, a live incident's map
  and Map settings; both stand still under reduced motion.
- **Settings in the sidebar is the size of the others** ("hindi niya ka same
  ng size yung mga ibang Nav Item"): it was squashed to 21.6 px, the others
  44 px, whenever the sidebar was taller than the window.
- **The search box** ("ang weird ng Design niya parang naka Default"): one
  focus ring, not a box inside the box, and our own Clear in place of the
  browser's (`components/ui/SearchBox.jsx`, on every page with a search). The
  filters' fields lose their inner box too.

---

## v1.12.47 — 20 November 2026 — The map's places open; one pager; the audit log by incident; the console on a phone

Console and backend; no app release, no migration. The second of the two
releases for the 20 Nov list, after v1.12.46.

### Changes
- **The map's places open a details panel** (20 Nov: "in the admin map, make
  evacuation, hydrants, and things are interactable"; answered "Open a details
  panel"). A click on a shelter, hydrant, body of water, cistern or risk zone
  on the live map opens its details beside the map
  (`components/map/PointDetail.jsx`): its status and last field check (a
  hydrant is Verified for 6 months after a check), capacity and contact,
  type, radius and description, how far the nearest live fire is, with a link
  to it, Open in Google Maps, and Edit for the Admin who manages the map.
  Edit opens the place in the editor that holds it, on its form with the map
  on it: Water resources' Edit on map for water, Map settings for shelters
  and risk zones. Escape closes the panel. The status words are shared with
  Water resources (`lib/water.js`).
- **One pager everywhere** ("fix the pagination bar in admin, it is a UI
  flaw"; answered "One pager everywhere"). `components/ui/Pager.jsx` replaces
  three different paging bars: "Showing 11–20 of 134", the first and last
  page with the pages around this one (1 … 4 5 6 … 14) instead of a button for
  every page, and Rows per page (10, 25, 50), remembered per list. It wraps on
  a narrow screen, and on a phone keeps only this page between the first and
  last. On the incident desk, water resources, accounts, requests, reports,
  the affiliate network and requests, National ID review, prank reports, the
  map editor's list and the audit log. Reports are read 200 at once and paged
  in the console, so a search covers all of them (`/post-incident-reports`
  now lists up to 500).
- **The audit log by incident** ("in the audit logs, make it per incident and
  put some sorting to it (alphabethical and recent)"; answered "Grouped by
  incident"). The latest 500 entries, grouped by the incident they are about,
  each group's timeline inside it, oldest first, with who acted by name and
  organisation; sorted Most recent or A–Z. Entries about no incident
  (accounts, map layers, identity checks) are a group of their own, newest
  first. A search opens every group it found something in; Open incident
  goes to the incident.
- **The console on a phone, from 360 px** ("make the web responsive to any
  device"; answered "Phones up, both sites"; `styles/pass7-responsive.css`).
  Tables become cards under 700 px, each cell under its label, rather than
  scrolling sideways with only their first column in view; the dashboard's
  queues are one to a line; section headings, Settings rows and filters
  stack; tabs scroll sideways; the map's details panel sits above the zoom
  buttons. Checked at 360 and 768 px: nothing runs off the screen. The
  residents' site and the download page already fit a 360 px phone.

---

## v1.12.46 — 20 November 2026 — Fire codes shown and heard, both ways; hydrants verified by a check

Backend and console; app v1.12.58 goes with it. No migration.

### Changes
- **A fire code is shown and heard** (20 Nov: "there's a logical flaw in the
  fire code in coordinator to admin and vice versa ... if they press the fire
  code, there's nothing happening"; answered "Show it and alert", "By what the
  code asks", and Admins press on the incident page). A press was saved and
  sent on a channel nothing read. Now it is on the incident everywhere
  (`IncidentDetail.fire_codes`, the incident's broadcast) and alerts, in each
  reader's language (`app/services/fire_code_notify.py`): FC-6 water, Fire
  Volunteer and BFP coordinators; FC-7 more units, coordinators of every
  agency on the fire; FC-8 a casualty, medical coordinators and the central
  hub; FC-1 to FC-5, the incident's crews and coordinators, without a sound.
  Never the presser; the status never changes.
- **Admins press codes from the console** (`codes.press`: Fire Volunteer, BFP,
  the central hub and the system Admin): a Fire codes panel on the incident
  page, with a confirmation, and every press in its timeline.
- **A hydrant is verified by a field check** for 6 months (`verified` on every
  hydrant); the console's live map draws the rest gray, with a legend entry.
- **Every fire ripples out to 100 m** on the console's live map and incident
  map.

---

## v1.12.45 — 20 November 2026 — Every fire in its barangay; the barangay layer

Backend and console; app v1.12.57 goes with it. **Migration:**
`20261120150000_barangays.sql` (two new tables, two nullable columns on
`areas`). Then `python scripts/load_barangays.py` (with `--dry-run` first) and
`python scripts/name_areas.py --barangays` for the fires named before. Until
then fires are named as in v1.12.42 and the layer is empty.

### Changes
- **A fire says its barangay** (19 Nov: "Concha Street corner Camba Street,
  Barangay 70 Zone 10, Tondo, Manila ... we are covering metro manila for
  now"). Alerts and lists say the short form, kept in `areas.designation`:
  "Near F. Victor St., Brgy 76, Pasay", "Concha St. corner Camba St., Brgy 70,
  Tondo", "Ayala Ave. corner Paseo de Roxas, Bel-Air, Makati". Detail screens
  and the PDF report say it in full, `areas.place_line`: "Near F. Victor
  Street, Barangay 76 Zone 10, Pasay", "Concha Street corner Camba Street,
  Barangay 70 Zone 6, Tondo, Manila". A fire with no street near is named by
  its barangay alone ("Brgy 76, Pasay"); outside Metro Manila nothing changes.
  Tagalog still says "Malapit sa ...".
- **Metro Manila's barangays** (`public.barangays`): PSA/NAMRIA's 1,712
  outlines (UN OCHA COD-AB v03), zones and Manila's districts from Wikipedia,
  the EMBO barangays named Taguig. `docs/data-sources.md` cites each.
- **The barangay layer** (19 Nov: "displayed as a clean layer so you can
  color-code and highlight fire risk zones"). `GET /map/barangays` sends every
  outline (simplified to 2 m, about 1.3 MB, gzipped) and, for the 86
  barangays of Pasay's Zones 8, 11, 13, 14, 15, 16, 19 and 20, "High fire-risk
  zone (research-based)", never a BFP designation. The console's live map has
  two switches, Barangays and High fire risk; the admin-drawn Risk Areas stay
  as they are.
- **Incidents and areas carry `place_line`**, and the console titles an
  incident with it.

---

## v1.12.44 — 20 November 2026 — A staff report is acknowledged; the hub acknowledges again

Backend; app v1.12.56 goes with it. **Migration:**
`20261120120000_hub_acknowledges_any_agency.sql` (one function body). Until it
is applied, the central hub's acknowledgements are kept without its
organisation; nothing fails.

### Changes
- **The "unexpected error" on acknowledging is fixed** (19 Nov: "there's an
  unexpected error when the coordinator report a fire incident himself and he
  acknowledge it by himself too"). The self-report was not the cause. The
  central hub (Barangay 76, all in one) has Fire Volunteer and medical
  members, and the database refused any acknowledgement whose organisation is
  not of the acknowledging agency. The hub is filed under barangay, so those
  six accounts could acknowledge no fire at all; Accept answered 500. The
  acknowledgement now goes through `app/services/acknowledge.py`, which keeps
  it without the organisation when the database refuses it, and the
  migration lets the hub count for every agency.
- **A staff report is acknowledged on sending** (answered "Acknowledged on
  sending"). A coordinator's or responder's report starts acknowledged by
  their organisation: the incident moves to Verified as on Accept, staff on
  duty are alerted, residents hear of a verified fire, and the reporter is
  not told what they just did. Accept's rules hold: only an incident their
  agency may see, once per person, and a responder adds nothing to a fire
  already verified. The submit answer says so (`acknowledged`).

---

## v1.12.43 — 20 November 2026 — Water resources, kept from the field

Backend and console; app v1.12.55 goes with it. **Migration:**
`20261120090000_water_field_status.sql` (additive: two hydrant statuses and
`bodies_of_water.is_active`). Until it is applied, water stays on every map as
before; only "Low pressure", "No access" and switching a body of water off wait,
answered 409 `migration_pending` (`MigrationPendingError`) instead of a 500.

### Changes
- **One Water resources page** (19 Nov: "One Water resources page"). The
  console's Water resources has List, Map, Edit on map (the map editor with
  hydrants, bodies of water and cisterns only) and Requests. Map settings keeps
  shelters and risk areas (`MapManagement`'s `layers`).
- **A hydrant's status comes from the field.** Fire Volunteer and BFP
  coordinators and responders set it after checking: Working, Low pressure,
  Broken, No access or Under maintenance ("Low pressure" and "No access" are
  new). It applies at once, with who checked it and when: "Checked on the
  ground Nov 18, 8:57 AM · BFP Pasay" (`checked_by_name`, `checked_by_org`).
  Police, medical and residents may not (`not_fire_staff`).
- **Coordinators propose, an Admin approves** ("Status at once, rest
  approved"). A Fire Volunteer or BFP coordinator adds, changes or switches off
  a water source from the app; it waits in Requests, counted on the sidebar,
  until an Admin who manages the map approves or rejects it with an optional
  note. The coordinator is told in their inbox and by a push, in their
  language: "Map change approved" / "The hydrant you added is on the map now."
  (`app/services/map_request_notify.py`). Other agencies' coordinators cannot
  propose water changes (`not_fire_coordinator`).
- **Switched off, kept on record.** A body of water can be switched off like a
  hydrant or cistern (`is_active`, and Active in the editor): off every map but
  the editor's. A coordinator's delete is a switch-off; nothing they propose
  removes a source.
- **Residents see where water is, never its status.** A resident's map reads
  every hydrant and cistern as "unknown", with no one named as checking it.

---

## v1.12.42 — 19 November 2026 — A fire is called by its street; a far fire has its own voice

Backend and console; app v1.12.53 goes with it. **Migration:**
`20261119120000_street_names.sql` (additive: `public.streets` and four
nullable columns on `areas`). Then, from the folder whose `.env` points at
the database, `python scripts/load_streets.py <streets.json>` and
`python scripts/name_areas.py` (each has `--dry-run`). Until the migration is
applied, a new fire is still made and called by its number, as before.

### Changes
- **A fire is called by its street, never "Area 3"** (18 Nov: "instead of
  area, it will be called 'Near [street]' or the street itself because 'Area
  #1' is not appropriate or overwhelming to citizens and to all"; answered
  "Corner, else Near", and the number "Nowhere on screen"). A new Area is
  named from the OpenStreetMap streets around its first report
  (`app/services/place_names.py`, `public.streets`): "Taft Avenue corner Gil
  Puyat Avenue" when two named streets meet within 30 m of it, the nearer
  first; else "Near F. Victor Street", the nearest street within 300 m, then
  1.5 km; else its coordinates. A second live fire of the same name gets
  " (2)". The name is kept in `areas.designation`, so every alert, screen,
  AI summary and report says it; the number moves to `areas.area_code`, the
  PDF report's "Reference" and nowhere else. Staff alerts say "the fire near
  ..." ("Respond to the fire near F. Victor Street — Driver on Truck 1."),
  and Tagalog "Malapit sa ..." / "sunog malapit sa ...".
- **"Fire verified" says the street.** It said "a fire on Area 3": the
  Area's number stood in for the street (`fire_broadcast.py`).
- **A far fire has its own voice** (18 Nov: "create a placeholder for voice
  for far incidents (outside 100m). and remain the sound of near incident").
  "Fire verified" plays `far_en` or `far_tl`, by the reader's language, on
  app v1.12.53's channels (`citizen_far_en_v1`, `citizen_far_tl_v1`); an older
  app, and the 100 m alert, keep the citizen recording.
- **The console calls a fire by its street** (`fireName`, `fireAt` in
  `admin-web/src/lib/place.js`): "Acknowledge the fire near F. Victor
  Street?", Tagalog "Malapit sa ...". "Area" as a word became "incident" or
  "fire"; the table's column is Location. "Risk Area" stays.
- **Metro Manila's streets** (`scripts/load_streets.py`): 56,128 named
  streets from OpenStreetMap, as of 19 Nov 2026 (bridges, flyovers and
  tunnels left out). `docs/data-sources.md` cites them (APA 7, ODbL) with
  the query.

---

## v1.12.41 — 19 November 2026 — Prank reports pause reporting, step by step

Backend, console and residents' site; app v1.12.52 goes with it.
**Migration:** `20261119090000_report_strikes.sql` (one new table, nothing
else changed). Until it is applied, everything fails open: reports go through,
neighbour alerts go out, and only the strike screens are unavailable. Comes
before the street names, planned as v1.12.40 and shipped as v1.12.42.

### Changes
- **A strike for a prank report, and a pause that grows** (19 Nov: "a false
  alarm or prank report can be temporarily cannot report and has a
  progressive penalty"; "Yes, build it" to the ladder,
  `app/services/report_strikes.py`). Only a report staff mark "Prank or
  malicious" gives a strike, never an honest mistake, and never a neighbour
  who answered "Do you see it too?". Strikes count over 12 months:
  - 1st: reporting paused 24 hours, and a lesson on what a false alarm costs;
  - 2nd: paused 7 days, then 30 days of verify-first (their report waits for
    staff before the 100 m neighbour alert goes out);
  - 3rd: paused 30 days, then 90 days of verify-first;
  - 4th: reporting removed until an appeal is granted.
  A serious case (a truck sent out, a real household targeted) starts at the
  3rd. The 3rd and 4th wait for a second staff member, never the one who gave
  it; meanwhile the resident is paused 24 hours. Calling 911, fire alerts and
  signing in are never blocked.
- **Where strikes come from.** A coordinator rejecting a fire as "Prank or
  misuse" (`POST /incidents/{id}/reject` with `prank`, `serious`) strikes the
  first resident report; the rejection stands even if the strike cannot be
  given. The central hub's Admins (`strikes.review`) mark any report of a
  rejected or false-alarm fire (`POST /report-strikes`), check 3rd and 4th
  steps, and decide appeals.
- **The resident.** `GET /report-strikes/me` says whether they can report and
  until when; a paused report is refused with 403 `reporting_paused`
  (`details`: `removed`, `paused_until`, `step`). One appeal per strike within
  7 days (`POST /report-strikes/me/{id}/appeal`), decided by someone other
  than whoever gave it; a 4th strike may be appealed again once a year after
  12 months. Each strike, check and answer is pushed and kept in their alerts,
  in their language, with the reason staff wrote and never who gave it.
- **Strikes follow the verified number**, as an HMAC of it, so a new account
  on the same number keeps them. A strike is deleted 12 months after it takes
  effect, and an overturned one 30 days after (the hourly job).
- **Console: Prank reports** (Organization, the central hub's): strikes to
  check, appeals and every strike, with the masked number, the report, and
  Print record for a referral to BFP or the barangay. On an incident, each
  report shows its strike or its reporter's strikes in effect, with Mark as
  prank once the fire is rejected or a false alarm.
- **Residents' site:** the privacy policy has a "False and prank reports"
  section (Fire Code §8(i), what is kept, appeals, how long, referral).

---

## v1.12.39 — 18 November 2026 — No emoji in any text box; all of Metro Manila on the map

Console, residents' site and docs; app v1.12.50 goes with it. No server
change, no migration. These were pushed to v1.12.38's branch after it was
merged, so they come as their own release. Production's map layers were
loaded on 18 Nov, with approval, and need no deploy.

### Changes
- **No emoji in any text box** (18 Nov: "make in any characters typing in
  every typebox in the app and web cannot be typed by any emoji"). One
  listener on the console (`admin-web/src/lib/noEmoji.js`, installed in
  `main.jsx`) and one on the residents' site (`account.js`) drop emoji from
  every input and textarea as they are typed or pasted, before React reads
  them; the cursor stays put. The same ranges as the app.
- **Evacuation sites and hydrants: where they came from.** 22 Pasay covered
  courts and multi-purpose halls (OpenStreetMap, approved 18 Nov: "the marked
  22 yes") were added to production's evacuation sites, and 17 OpenStreetMap
  hydrants (approved: "Yes, load them") to its hydrants, each with its
  `openstreetmap:node/…` source and an unknown status until BFP checks it.
  `docs/data-sources.md` cites both (APA 7, ODbL), with the review lists in
  `docs/evacuation-sites/` and `docs/hydrants/`.
- **All of Metro Manila's hydrants, covered courts, cisterns and bodies of
  water** (18 Nov: "now, let's get all of the data within metropolitan manila
  only"; "Only fire tanks + reservoirs"; "Rivers, creeks, ponds, lakes").
  From OpenStreetMap, production gained 1,254 hydrants (now 1,274), 1,305
  evacuation sites, all outside Pasay (now 1,328), 11 cisterns (fire water
  tanks and covered reservoirs) and 448 bodies of water, across the 16 cities
  and Pateros. A place already there, or within a few metres of one, was
  skipped. Each keeps its OpenStreetMap reference, and its city comes from the
  city boundary it falls inside. `docs/data-sources.md` cites each layer (APA
  7, ODbL) with the queries; the lists are in `docs/metro-manila/`.
- **The console's maps draw a layer's places from street level in** ("Only
  nearby, when zoomed in"). On the Live map and in Map settings, shelters,
  hydrants, cisterns, bodies of water and the risk zones' icons are drawn from
  zoom 14 in, and only those on or near the screen; further out, "Zoom in to
  see the places you turned on" (`admin-web/src/map/ZoomGate.jsx`). A risk
  zone's circle, incidents and units are drawn at every zoom, as on the app.
  Map settings opens at zoom 14, so its editor starts on the places nearby,
  and its note sits clear of the editor panel.

---

## v1.12.38 — 18 November 2026 — Confirm your email; every resident hears of a fire; BFP raises the alarm

Backend and console; app v1.12.49 goes with it. No migration.

### Changes
- **Confirm before use** (18 Nov: "an illegitimate email can still signup
  (the account was created because of the 'later' button)"). A resident is
  refused everywhere (403 `email_not_verified`) until the emailed link is
  opened, but for sign-in, `/auth/me` (now `email_verification_required`), the
  verification status, and asking for a new link (`POST
  /verification/email/request` is reachable before confirming). The live
  socket refuses them too. Staff are not gated. An account made from 19 Nov
  2026 on that is still unconfirmed 24 hours after sign-up is deleted by the
  hourly job (`purge_unconfirmed`); older accounts are kept.
  `REQUIRE_CITIZEN_EMAIL_VERIFICATION`, `UNCONFIRMED_ACCOUNT_HOURS` (24),
  `UNCONFIRMED_PURGE_SINCE`.
- **Every resident hears of a verified fire** (18 Nov: "even outside of 100m
  everyone get notified (but in the 100m can only corroborate)"; "Everyone,
  once verified"). When staff verify a fire, every resident with RepLiT gets
  one alert in their language, "Fire verified · Responders verified a fire on
  {street}…", which opens its details (`fire_verified`). The residents within
  100 m still get "Do you see it too?" instead, and only they can corroborate;
  the fire's reporters and frozen accounts are left out. Sent after the verify
  answers, in batches of 500 (`app/services/fire_broadcast.py`).
- **BFP raises the alarm directly** (18 Nov: "bfp coordinator can raise an
  alarm without the request of fv"). `POST /alarm-requests/raise`: a BFP
  Coordinator (or the BFP Admin) sets a higher level with no request to
  answer; it is recorded as a request BFP made and answered at once, and
  waiting Fire Volunteer requests it meets are answered with it.
- **The fire type for everyone** (18 Nov: "make all of the user aware in the
  details of the incident"). `GET /areas/{id}` now says what is burning and
  which team said (never the person); the console's incident drawer shows it
  as a fact and on the timeline.

---

## v1.12.37 — 17 November 2026 — Tagalog keeps the nav; Sign out asks first

Console only; app v1.12.47 goes with it. No migration, no server change.

### Changes
- **In Tagalog the sidebar kept only Settings** (17 Nov: "if the user presses
  tagalog in admin the nav bar closes"). Each nav item named its group by the
  group's translated heading, and the sidebar matched it against the headings
  in English, so in Tagalog nothing matched and every destination vanished.
  Items now name their group by a key that never changes, and the headings
  are said in the reader's language (`components/shell/nav.js`, `Sidebar.jsx`).
- **A new language redraws the console in place.** It used to rebuild it: the
  sidebar jumped back to the top, a half-typed password was lost and every page
  loaded its data again. Now the sidebar keeps its place and only the language
  is saved (`i18n/i18n.jsx`). The nav's labels are worked out again for the
  new language (`ConsoleShell.jsx`).
- **Sign out asks first** (17 Nov: "if the user press logout it make it
  having a confirmation"), from the sidebar and from More on a phone: "Sign
  out?", saying the browser shows and sounds no new alerts until you sign in
  again. Cancel is focused first and keeps you signed in.

---

## v1.12.36 — 16 November 2026 — The QA audit's fixes

Backend, console and residents' site; app v1.12.46 goes with it. No migration.

### Changes
- **Five wrong passwords and the account waits** (16 Nov, after the audit found
  nothing stopped anyone from guessing at one account: "Yes, add it"). After
  five wrong passwords for one account within 15 minutes, its password is not
  checked again, here or at Supabase, until the first of those five is 15
  minutes old. The answer is a 429 `too_many_attempts` that says how many
  minutes to wait (`details.retry_after_seconds`). Signing in, the password
  change, and deleting or restoring an account (app and residents' site) share
  the one count. The right password, or a new one from a reset link, clears
  it. An account's email and its verified mobile number share a count; a number
  no account verified locks the same way, so this still says nothing about
  which numbers are registered. The count is kept in memory (one worker), so
  there is no migration (`app/services/password_attempts.py`). The console and
  the residents' site say both waits in English and Tagalog.
- **Supabase's sign-in limit is a plain 429.** Every sign-in, refresh and
  password email reaches Supabase from this one server, so its per-IP limit is
  shared by everyone. When it trips, the answer is now 429 `too_many_requests`,
  "Too many people are signing in right now. Wait a few minutes, then try
  again.", not a 502 "Supabase Auth error". Other Supabase failures are still a
  502.
- **Touch targets on the residents' site** are at least 44 px: the language
  buttons (a taller tap area; the pill looks the same), Show, the footer links;
  the "I understand" box is 22 px and its whole sentence ticks it. Beside the
  language switch on a phone narrower than 406 px, the line under RepLiT is
  left out: it broke into three lines at 320 px.
- **The console's chips** (English / Tagalog on Sign in) are 44 px tall on a
  touch screen; with a mouse they stay 36 px.
- `mypy` is clean again: `ph_time` and the sign-in check had two type errors.

---

## v1.12.35 — 16 November 2026 — 30 days to change your mind; a residents' site

Backend, console and a new residents' site; app v1.12.45 goes with it.
**Migration:** `20261116090000_account_deletion_grace.sql` (one nullable column
and its index). The backend reads the column through `to_jsonb`, so sign-in and
every request work before it is applied; only Delete and Restore answer 503
`deletion_unavailable` until it is.

### Changes
- **Frozen for 30 days, then deleted** (16 Nov: "make the account is in freeze
  for 30 days before actual deleting it? (they can still recover it within 30
  days)"). `POST /auth/me/delete` now stamps `users.deletion_requested_at`,
  turns the account's phones off and signs it out everywhere
  (`scope=global`); it answers when the account goes (`delete_after`). While
  frozen, sign-in and every request are a 403 `account_pending_deletion` with
  that day. `POST /auth/restore` (email and password) unfreezes it within the
  30 days. An hourly job (`app/workers/account_deletion.py`) then deletes it for
  good: ID photos first, then the sign-in, and with it everything that cascades.
  Reports stay without the person. `ACCOUNT_DELETION_GRACE_DAYS` (30).
- **`POST /auth/delete`** (email and password): the same freeze without the app,
  for the residents' site. Staff accounts are a 403 `staff_account`.
- **A frozen account's National ID** leaves the console's review queue.
- **The residents' site** (`residents-web/`, to be served at
  reportwhatslit-app.vercel.app): its home, the privacy policy and
  delete-or-restore an account, in English and Tagalog on the account page. The
  console no longer serves `/privacy` and `/delete-account`: it forwards them
  there, so a resident is never on the admins' site. The server allows the
  site's address (`RESIDENT_SITE_ORIGINS`).

---

## v1.12.34 — 16 November 2026 — The QA run's fixes; account deletion and a privacy policy for Google Play

Backend and console; app v1.12.44 goes with it. **No migration.** Deploy in
either order: an older app simply has no Delete my account.

### Changes
- **Delete my account** (`POST /auth/me/delete`, Google Play's rule): a resident
  gives their password (checked by signing in with it; a wrong one is a 400
  `wrong_password`, never a 401). Their National ID photos are removed first;
  if that fails nothing is deleted (502 `account_delete_failed`). Then the
  sign-in goes, and with it the profile, phones, inbox and verification records
  (`on delete cascade`). The reports they sent stay, without them
  (`reporter_id` becomes null), as part of the incident record. An audit line
  `account.delete` is written first. A staff account is a 403 `staff_account`:
  its administrator removes it.
- **Email addresses no mail can reach** (QA D-02): sign-up asks the domain's DNS
  (MX, then A) and refuses one that takes no mail, 400 `undeliverable_email`.
  A slow or failed lookup lets the address through. `EMAIL_DELIVERABILITY_CHECK`
  turns it off; the tests do.
- **Names** (QA Z-10): letters in any script, with spaces, periods, apostrophes
  and hyphens (400 `invalid_name`), at sign-up and in Edit profile. Stored
  tidied: composed accents, single spaces.
- **Google Play's copy of the app** registers as `"1.12.44 play"`; the
  "New Update!" push leaves it out (`_DUE_SQL`), since Play updates it.
- **Console: `/privacy`** (the privacy policy; `VITE_PRIVACY_CONTACT` names who
  to write to) and **`/delete-account`** (a resident deletes their account
  without the app; the console's own sign-in is not touched). The affiliation
  form links to the policy.
- `tests/test_smoke.py` compares the version with the settings', not "0.1.0".

---

## v1.12.33 — 13 November 2026 — Every sound anew; the National ID's own sounds; Barangay 76's teams

Backend only; app v1.12.42 goes with it. **No migration.** Deploy in either
order: a phone is told on the new channels only once it registers with app
v1.12.42, and on the channels it has until then.

### Changes

**Sounds** ("check all of the sounds and apply it to the new. because we found
some errors in sound"; the recordings in NOTIFICATION SOUNDS, by who hears them)
- **Every sound on a channel made anew** (`SOUND_CHANNELS_V2`). A phone that
  had the app before v1.12.23 still holds `alert_fire`, `alert_police`,
  `alert_medical` and `alert_barangay` by resource number, and the recordings
  added since moved the numbers: on such a phone a Medical alert played "fire
  out" and a Police alert the Medical sound. App v1.12.42 deletes every sound
  channel it had and makes new ones that name their file. A phone is told on
  them once it has registered with v1.12.42 (`device_tokens.app_version`;
  every push now passes each phone's version, `send_to_tokens(versions=)`).
  Until then it is told on the channels it has.
- **The National ID's own sounds** ("custom national id verified sound (id
  verified and rejected)"): approved plays ID VERIFIED, asked to try again ID
  NOT VERIFIED (`id_verified_v1`, `id_rejected_v1`). The inbox row names the
  sound too, for the iPhone, which hears its inbox. An app before v1.12.42
  has neither channel and hears these as before, with the phone's tone.
- **No phone tone** ("No phone tone anywhere"). These pushes had none of
  their own and played the phone's tone; now each plays its reader's own
  sound:
  - a responder's dispatch: their agency's recording;
  - an incident routed to a team's captains: their agency's recording;
  - BFP's answer to an alarm request: the fire recording;
  - the test alert: staff hear their agency's recording, everyone else the
    citizen one.

  On app v1.12.42, a push that names no sound at all plays the citizen
  recording.
- **A fire near a resident plays NEARBY INCIDENT** ("Nearby fire: NEARBY
  INCIDENT"). The first alert played the staff fire alarm; now it plays the
  citizen recording ("01 NEARBY INCIDENT"), as its reminders already did.
- The verified step's new recording ("02 REPORT ACKNOWLEDGED") ships in app
  v1.12.42, on its new channel.

**Barangay 76's fire and medic teams** ("barangay 76 is the central hub. they
were going to be notified about (fire, medic, and barangay)")
- Done in the data on 13 Nov, not in code. Six new accounts in Barangay 76
  itself, alerted by their own agency:
  - `barangay76fire.coordinator1`, `.coordinator2` and `.responder1`: Fire
    Volunteer.
  - `barangay76medic.coordinator1`, `.coordinator2` and `.responder1`:
    Medical.
- `barangay76.responder` is now `barangay76.responder1`.
- A fire now alerts Barangay 76's fire team along with Hercules and BFP. A
  medical report alerts its medic team: until now no account had the Medical
  agency, so medical reports alerted nobody.
- The responder tracker shows a responder's own agency before its
  organisation's, so Barangay 76's fire responder shows as fire, not barangay.

### Tests
- `tests/test_v1_12_33.py`:
  - Every sound has a new channel, none of them an old id.
  - Which app versions have the new channels.
  - Each sound's channel and file on a new phone, and an older app's.
  - One push splits by app version.
  - A push without versions goes as to older apps.
  - No phone tone on a new phone; silent reminders and "New Update!" are
    unchanged.
  - Every push in the service passes its phones' versions (a scan of the
    code).
  - The National ID result's two sounds.
  - A dispatched responder's agency sound.
  - The test alert's sound, by role.
  - The tracker's agency.
- Updated, because the behaviour changed: `tests/test_push_alerts.py` and
  `tests/test_citizen_language.py` (a neighbour's first alert),
  `tests/test_staff_language.py` (a routed captain's sound) and
  `tests/test_alarm_escalation.py` (BFP's answer).

---

## v1.12.32 — 13 November 2026 — "New Update!" as soon as a release is out

Backend only; app v1.12.41's release workflow asks for it. **No migration.**
Deploy this first: until it is live, the workflow's ask finds no endpoint
and gives up with a warning, and the release still goes out.

### Changes

**Logic**
- **"New Update!" goes within seconds of a release** ("the "new update"
  push notification doesn't work on my android phone"). It was sent, but
  only at the service's next check, 10 minutes apart: app 1.12.40 was
  published at 12:16:56, the phone had installed it from the update banner
  by 12:18, and the 12:26 check found it up to date, so it was never told
  (another phone, still on 1.12.39, was told at 12:26). Now:
  - `POST /app-updates/check` (new, public): the app's release workflow
    asks for a check as soon as it has published. It takes nothing from the
    caller: the release is read from GitHub, as the scheduled check reads
    it, and each person is told once per version. It answers with the
    version it found (`{"version": "1.12.41"}`), not how many were told.
    Asks within 10 seconds of the last ask get that check's answer, without
    reading GitHub again.
  - The scheduled check runs every **2 minutes** (`APP_UPDATE_CHECK_MINUTES`,
    10 before), for when the ask does not arrive.
  - Checks run one at a time, so the scheduled one and an ask cannot both
    tell the same person.
  - Nobody told of a version is told of an older one afterwards (a check
    that reads the release a moment late): versions compare as numbers.
  - Each send is logged (`app_update_sent`: channel, sent, failed), so "it
    did not arrive" has an answer in the logs.

### Tests
- `tests/test_v1_12_32.py`: the ask, with no account, tells the phones behind
  at once, with the recording, and answers with the version alone; it takes
  no version from the caller; a release that cannot be read answers null;
  two checks at once tell each person once (fails without the lock); a burst
  of asks reads GitHub once, and again after 10 seconds; a failed
  announcement does not stop the checks; the query passes over anyone told
  of the version or a newer one; the 2-minute default.
- `tests/test_v1_12_29.py`: the query's "not told yet" is now "not told of
  this version or a newer one".
- Checked on production's own rows (read only): for 1.12.41 the query names
  all three Android phones, each with the recording; for 1.12.39 it passes
  over the phone already told of 1.12.40.

---

## v1.12.31 — 13 November 2026 — Map settings draws its layers' icons

Admin console only; the service is as in v1.12.30. **No migration.**

### Changes

**Admin console**
- **Map settings: icons in place of emoji** ("change those emoji to icons
  that is in map settings and use ICON FOR ADMIN MAP for those new
  icons"). Risk Areas, Evacuation Sites, Fire Hydrants, Bodies of Water
  and Underground Cisterns show the supplied icons
  (`admin-web/public/icons/layers`, unedited), in each layer's colour, on
  its tile and over its list, drawn the way the rest of the console draws
  its icons (`<Icon>`).

---

## v1.12.30 — 12 November 2026 — "New Update!" in its own voice

Backend only; app v1.12.38 goes with it. **No migration.** Deploy in either
order: until a phone has app v1.12.38 it is told as before.

### Changes

**Logic**
- **"New Update!" plays its own recording, in the reader's language**
  ("update notification sound is in my downloads (replit tutorial). so put
  it"; answered: English accounts hear the English one, Tagalog accounts the
  Tagalog one, and it still vibrates). A phone with app v1.12.38 or later is
  told on its language's channel, `app_update_en_v1` or `app_update_tl_v1`,
  which the app makes with the recording (`update_en`, `update_tl`; Android
  before 8 plays the file the push names). A phone on an older app has
  neither, so it is told on `app_updates_v1` with its own tone, as in
  v1.12.29. One person with phones on both is told once, each phone as it
  can play it.

### Tests
- `tests/test_v1_12_30.py`: which phones have the recordings (and the older
  apps' version labels); each language's channel and recording; an older
  phone's tone; one person with two phones told once; Android's settings for
  a recording.

---

## v1.12.29 — 12 November 2026 — "New Update!", the first fire team, the version alone

Backend and the APK page; app v1.12.37 goes with it. **No migration.** Deploy
in either order: an app before v1.12.37 shows the update push on its default
channel, and reads the fire type as before.

### Changes

**Logic**
- **"New Update!"** ("create an "New Update!" notification, the sound to be
  follow. still vibrates"; answered: a push when a release comes out, the
  phone's own tone for now). Every 10 minutes the service reads the app's
  newest release (its `latest.json`, a download, not GitHub's rate-limited
  API) and tells everyone on an Android phone on an older version, once per
  version: a push on its own channel, `app_updates_v1` (the phone's tone and
  vibration), and a row in their inbox (`type = app_update`), which is what
  marks them told. A phone's version is the one it registered with; "1.12.36
  (58)" from an older app reads as 1.12.36. It runs only where the service
  has a public address (Render), never on a laptop or in the tests.
  `APP_UPDATE_CHECK_MINUTES` (default 10; 0 is off).
- **Only the first fire team says what is burning** ("the first fire
  organization will fill out so that the second or next fire organization
  arrived will not fill that out"). `POST /incidents/{id}/fire-type` takes a
  fire team's answer (Fire Volunteer or BFP), the first to answer; after
  that only that team corrects it. Police, medical and barangay get 403
  `fire_team_only`; a later fire team 409 `fire_type_answered`, naming the
  team that answered, checked under the Area's lock. The incident says which
  team answered (`fire_type_org_id`, `fire_type_org_name`).

**APK download page**
- **The version alone** ("remove the build number. it is just the version of
  app will be remain seen in any platforms"): "1.12.37", and the file named
  for the version; older releases' names are shown without their build
  number too.
- **"What's new:"** is the list it shows from the release notes ("for
  testers" wording is gone from the system); older releases' "New for
  testers:" lists still read.

### Tests
- `tests/test_v1_12_29.py`: the release manifest read, and what is told
  when it cannot be; who is behind (and the older apps' version labels);
  the push's channel, words in both languages, inbox first, dead tokens
  switched off; the fire-type rule for every agency and team; the APK page.

---

## v1.12.28 — 12 November 2026 — An affiliate's standing: suspend, revoke, delete

Backend and Admin console; no app change (app v1.12.36 words the refusal).
**Run the migration `20261112120000_affiliate_standing.sql` before this
deploys.** Until it runs, every organisation reads as active and the three
actions fail.

### Changes

**Logic**
- **Affiliate management** (12 November: "freeze account, or soft delete, or
  hard delete, for revoked reasons"; answered: all three, each with a reason,
  audited). For the reviewers of affiliates — the system Admin and the
  central hub:
  - **Suspend** (freeze): nobody of the organisation signs in or acts; Restore
    undoes it any time. `POST /affiliates/organizations/{id}/suspend`.
  - **Revoke** (soft delete): the same, and it leaves the network with its
    records kept; Restore undoes it for 30 days, after which it can apply
    again. `.../revoke`, `.../restore`.
  - **Delete permanently**: only an organisation with no incidents on record
    (nothing acknowledged, responded to, routed, filed or reported by it), its
    name typed to confirm; its accounts are deleted from Supabase Auth and the
    organisation with them. With incidents on record it is a 409
    `has_incidents`: revoke it instead. `.../delete`.
  - The reason is one of misconduct, inactive, duplicate, fraudulent
    application, the organisation's request, other (other needs a note);
    every change is in the audit log (`affiliate.suspend`, `.revoke`,
    `.restore`, `.delete`). The central hub and the reviewer's own
    organisation are refused (409), so nobody locks the reviewers out.
- **A frozen organisation's people are refused on every request**: 403
  `organization_suspended` or `organization_revoked`, saying to ask the
  central hub. Read through `to_jsonb`, so it is a no-op before the migration.
- `GET /organizations` carries `standing`, `standing_reason`, `standing_note`,
  `standing_changed_at` and, for a revoked one, `restorable_until`.

**The APK download site** (`apk-web/`, for reportwhatslit-apk.vercel.app;
Figma "Admin web experience · APK download")
- One page: the app, its version, release date and size, **Download latest
  APK**, what's new, how to install step by step (unknown apps, Play
  Protect), and where to ask for help. It reads the newest release from the
  app repository's GitHub releases each time it opens — the same release
  "Check for updates" installs — so a new version needs no edit. Dark and
  light from the design system, Inter, 375 px and up. A Vercel project whose
  root is `apk-web/` serves it; nothing to build.
- **The console's domain change**: it is served at
  **reportwhatslit.vercel.app**, and reportwhatslit-admin.vercel.app and the
  old replit-backend-5u9u.vercel.app redirect there (Vercel). The backend
  always allows all three (`CONSOLE_ORIGINS`, whatever `CORS_ORIGINS` says),
  so a later change needs no edit on Render; and the console's
  `/installation` goes to the download page.

**UI (Admin console)**
- Affiliates → Network: the status says Suspended or Revoked. The
  organisation's dialog has a **Standing** section with Suspend, Revoke,
  Restore and Delete permanently, each asking for the reason (and a note for
  Other, the name typed out to delete). Not offered for the central hub or
  the hub's own organisation.

### Tests
- `tests/test_affiliate_standing.py`: suspend freezes and is audited, Other
  needs a note, an unknown reason is refused, the hub and your own
  organisation are untouched, revoke then restore within 30 days, not after,
  revoked must be restored before a suspend, delete needs the name and no
  incidents, and removes every account; the frozen sign-in check; the
  migration's reasons.
- Failing before this release and unchanged by it: `tests/test_smoke.py` and
  `tests/test_national_id.py`'s photo removal, 7 in all.

---

## v1.12.27 — 12 November 2026 — 50 m / 100 m, adults only, what's burning

Backend and Admin console, with app v1.12.34. **Run the migration
`20261112090000_fire_type_on_arrival.sql` before this deploys** (with
v1.12.26's, if it has not run yet). Until it runs, incidents still list (the
fire type reads as empty) but setting one fails.

### Changes

**Logic**
- **50 m incident, 100 m corroboration** (12 November: "change the area to
  50m actual incident, 100m corroboration"). A report joins an Area when it is
  within 50 m of the Area's centre (it was 300 m); two separate Areas within
  100 m are flagged as maybe one fire (was 600 m); and the neighbours asked
  "Is there a fire near you?" are those within 100 m (was 150 m).
- **Adults only** ("date of birth: don't accept 17 y/o and below"). A date of
  birth under 18, at sign-up or on the profile, is a 400 `underage`
  ("You must be 18 or older to use RepLiT."), counted on the Philippine
  calendar; one in the future is a 400 `invalid_date_of_birth`. The date of
  birth stays optional. `app/services/age.py`.
- **Staff reports count fully** (PRD v14 §4.1, §4.6.3): a report from a
  Coordinator or Responder carries V = 1.0 in the Area's confidence, whatever
  their own profile shows. Coordinators and Responders report a fire with the
  same flow as residents (app v1.12.34).
- **What's burning, on arrival** (PRD v14 §4.5.3; Figma C18 / R08b).
  `POST /incidents/{id}/fire-type` with `fire_type` (structural, electrical,
  vehicular, rubbish, grass, chemical) and `fire_subtype` for the three that
  have them (structural: residential, commercial, industrial; no Agricultural,
  PRD v14). A Coordinator, or a Responder going to the incident, sets it on
  scene; a later answer corrects it, up to the Post-Incident Report. Before
  arrival it is a 409 `not_on_scene`. Audited as `incident.fire_type`;
  incidents carry `fire_type`, `fire_subtype`, `fire_type_set_at` and, in
  detail, `fire_type_set_by_name`.
- **Back to the app after confirming an email**: every page the emailed link
  lands on has an **Open RepLiT** button (`reportwhatslit://`, an `intent:`
  link on Android), where the waiting sheet sees the address confirmed.
- **The Post-Incident Report queue** (12 November: "only organizations that
  joined an incident can file a PIR"; "one organization's PIR clears it for
  other joined organizations"; "CIAR must not initialize until every joined
  organization has filed its PIR"). A team *joined* when it acknowledged the
  incident or someone of it went, and it is a fire team (Fire Volunteers or
  BFP, whose captains file). Now:
  - only a joined team files; another is a 403 `not_joined`;
  - the incident stays at **To file** until every joined team has filed, so
    one team's report no longer takes it out of the others' trays; the last
    report closes it;
  - the **CIAR is written only then**: `POST /ai/{id}/summary` before that is
    a 409 `pir_pending` naming who it waits for, and the AI summaries list
    shows such an incident as `waiting` (with `pir_waiting`) and starts
    nothing;
  - an incident no fire team joined is closed by the first report, as before,
    and one closed before this release still takes the reports of the teams
    that responded.
  Incident detail carries `pir_teams_expected`, `pir_teams_filed` and
  `pir_waiting_on` (names). `app/services/pir_queue.py`.
- **Every alert vibrates** ("vibration when notifying, both Android and iOS,
  every stage and every notif"). The agency alert channels always vibrated;
  the citizen ones and "updates" did not, and a channel's settings are fixed
  once a phone has made it. Pushes now name the vibrating copies app v1.12.35
  makes: `citizen_updates_v2`, `citizen_verified_v3`, `citizen_on_route_v2`,
  `citizen_on_scene_v2`, `citizen_fire_out_v2`, `citizen_rejected_v2` and
  `updates_v2`. An app before v1.12.35 shows them on its default channel, with
  the phone's tone.
- **One phone per account: the newest sign-in wins** ("single device only
  policy ... a warning and a button will lead to exit"). Each request's
  session (the token's `session_id`) must be the account's newest in
  `auth.sessions`; an older one is a 403 `signed_in_elsewhere`, which the app
  answers with its warning and Exit (v1.12.35). Read once per 15 s per
  account. If the database role may not read `auth.sessions` the check turns
  itself off and logs `one_device_check_unavailable`, rather than refuse
  everyone. `app/services/one_device.py`.

**UI (Admin console)** (one device)
- A `signed_in_elsewhere` answer signs the console out, and the sign-in page
  says the account was opened on another device.

**UI (Admin console)**
- The Area map draws the 50 m radius, a step closer in.

### Tests
- `tests/test_v1_12_27.py`: 18 and over (birthdays, 29 February, Manila's
  date), the radii, staff V = 1.0, the fire types and subtypes, the route, the
  Open RepLiT link per phone, the PIR queue and the CIAR's wait.
  `tests/test_email_link.py`: the button on the confirmed page (Android and
  iPhone) and on a dead link. `tests/test_pir_per_team.py`: one team's report
  leaves the incident to file for the others, the last closes it and starts
  the CIAR, a team that did not join is refused, and a late team still files
  on an incident closed before.
- Failing before this release and unchanged by it: `tests/test_smoke.py` and
  `tests/test_national_id.py`'s photo removal, 7 in all.

---

## v1.12.26 — 9 November 2026 — Barangay 76: every Admin function, all in one

Backend and Admin console; no app change. **Run the migration
`20261109090000_central_hub_all_in_one.sql` before this deploys**: until it
runs, the hub can press Decide on an alarm request and be refused by the
database, and it still signs in with its old address.

### Changes

**Logic**
- **The central hub does every Admin function, on every incident** (9
  November: "barangay 76 as a central hub with all admin functions in web, not
  separated admin, fire, medic, and barangay; it is all in one"). Its Admin has
  everything the system account has (acknowledge, overlaps, reject / fire out /
  dispatch, affiliates, National IDs, map layers, water, Coordinators, accounts
  of any role, every organisation, every record unredacted) and asks for and
  decides alarm levels too. It acts on Fire, Police, Medical and Barangay
  incidents alike; its acknowledgements are still recorded under Barangay, its
  own agency, and Barangay 76. Until now it was a Barangay Admin that also
  reviewed affiliates and IDs.
- **What the system account alone could do, the hub does too**
  (`AdminAccess.governs_all`): any organisation's equipment and Coordinators
  (it picks the organisation when it makes one; its own if it names none),
  every organisation's units on the live map, and withdrawing any alarm
  request.
- **The migration** lets the hub's Admin set any alarm level
  (`enforce_alarm_authority`, as BFP's), and moves its sign-in to
  **barangay76.admin@replit.com**. @replit.com has no mailbox, so the address
  it had stays as its personal email, confirmed, where Forgot password? sends
  the link. It changes nothing when the hub has no Admin or several, or when
  the address is taken, and says so in a notice. The password is unchanged.

**UI (Admin console)**
- The hub's top line reads "Central hub — every Admin function, on every
  incident, for every agency"; it makes Coordinators for any organisation, and
  the live map shows every unit, as for the system Admin. One check,
  `governsAll`, in `src/lib/access.js`.

### Tests
- `tests/test_admin_console_access.py`: the hub has the system's permissions
  and the alarm ones, acts on every agency's incidents, governs every
  organisation, and a turned-off hub still fails closed; the hub manages any
  organisation's equipment.
- Failing before this release and unchanged by it: `tests/test_smoke.py`
  (expects version 0.1.0) and `tests/test_national_id.py`'s photo removal, 7 in
  all.

---

## v1.12.25 — 9 November 2026 — The rejected sound, and verified's new channel

Backend only, with mobile v1.12.33, which has the recordings and channels; deploy
this first. No migration; nothing to set on Render.

### Changes

**Logic**
- **A rejected report plays its own recording** (9 November: "the sound of
  rejected is the default"): sound `rejected`, channel `citizen_rejected_v1`,
  where it played the general "Report updates" one.
- **Verified uses `citizen_verified_v2`.** The app's new `sound_rejected` file
  sorts before `sound_verified`, and a channel a phone made before app v1.12.23
  holds its file by number, so on such a phone the v1 channel would play the
  rejected recording. The v2 channel names its file.
- An app before v1.12.33 has neither new channel, so it plays the phone's own
  tone for verified and rejected until it updates.
- The En route fix is the app's (mobile v1.12.33): its recording had been a copy
  of the On scene one since 28 October.

### Tests
- `tests/test_lifecycle_sounds.py`: rejected's sound and channel, verified's v2,
  and one channel per stage.
- Failing before this release and unchanged by it: `tests/test_smoke.py`
  (expects version 0.1.0) and `tests/test_national_id.py`'s photo removal, 7 in
  all.

---

## v1.12.24 — 8 November 2026 — The server stays awake

Backend only; no app or console change. No migration. Nothing has to be set
on Render; one GitHub secret makes the safety net able to redeploy (below).

### Why
Render's free plan stops the service after 15 minutes without traffic from
outside and starts it again on the next request, which used to take about 50
seconds. On 7 November at 1:29 AM and 8 November at 1:24 PM it stopped
starting again: requests hung until they timed out, so neither the app ("RepLiT
did not answer in time") nor the Admin console ("The console couldn't reach the
server") could sign anyone in. There were no logs at all, a restart did not
start it, and only a manual deploy brought it back, twice. Waking it is
Render's job, out of our hands; not sleeping is not.

### Changes

**Logic**
- **The service keeps itself awake** (`app/workers/keep_awake.py`). Every
  `KEEP_AWAKE_MINUTES` (10, under Render's 15) it asks for its own `/health`
  through its public address (`KEEP_AWAKE_URL`, else `RENDER_EXTERNAL_URL`,
  which Render sets), which counts as traffic from outside; Render's own health
  checks do not. Off Render there is no such address and nothing runs. Staying
  up also keeps the 60 s neighbourhood alerts and the coordinator pings running
  through the night, which paused while it slept.
- **A safety net on GitHub** (`.github/workflows/keep-awake.yml`): every 10
  minutes it asks for `/health`, and if the service does not answer twice in a
  row it starts a deploy through Render's deploy hook, what fixed it by hand.
  **One-time setup:** Render > replit-backend-2li4 > Settings > Deploy Hook,
  copy the URL, and save it in this repository as the Actions secret
  `RENDER_DEPLOY_HOOK_URL`. Until then the workflow only reports.

**Cost**
- A month awake is 720 to 744 of the workspace's 750 free instance hours, with
  this the only active service (the other is suspended). A paid instance does
  not sleep at all; with one, set `KEEP_AWAKE_MINUTES=0`.

### Tests
- `tests/test_keep_awake.py`: the address is the service's own public
  `/health` and none off Render; the job knocks every 10 minutes, once at a
  time, and 0 turns it off; a failed knock is logged, never raised.
- Failing before this release and unchanged by it: `tests/test_smoke.py`
  (expects version 0.1.0) and `tests/test_national_id.py`'s photo removal, 7 in
  all.

---

## v1.12.23 — 7 November 2026 — Burner email addresses are refused

Backend and Admin console, with mobile v1.12.30, which says it in its own
words (older apps show the server's message). No migration; nothing has to be
set on Render, though two settings can now change the list there.

### Changes

**Logic**
- **Disposable Email Address (DEA) detection.** An address from a throwaway
  email service (mailinator.com, 10minutemail.com, yopmail.com and about ten
  thousand more) stops working within the hour, so it is refused wherever
  RepLiT takes an email it relies on: signing up, the email link, a staff
  member's personal email (Profile, a new Coordinator, a new responder), and
  an affiliate's contact email (the public form and the signed-in request).
  The answer is a 400 `disposable_email`, with `details.field` and
  `details.domain`, before anything is looked up, made or sent.
  (`app/services/disposable_email.py`)
- **The list** is the community-maintained disposable-email-domains blocklist,
  CC0 (public domain), 10,143 domains at upstream commit `a72c0ce` (4 November),
  bundled as `app/data/disposable_email_domains.txt`. A listed domain covers
  its subdomains (`x.mailinator.com`). The providers people really use (Gmail,
  Yahoo, Outlook, iCloud, Proton and the rest) are never refused, whatever the
  list says. `python scripts/update_disposable_domains.py` refreshes it, and
  refuses to write a list that looks cut off.
- **Two settings, no deploy:** `DISPOSABLE_EMAIL_DOMAINS_EXTRA` refuses more
  domains, `DISPOSABLE_EMAIL_DOMAINS_ALLOWED` lifts ones the list has wrong
  (comma-separated; changing them restarts the service).
- **Not checked:** signing in and resetting a password, so an account made
  with such an address before now keeps working (it just cannot confirm the
  email, for no trust from a throwaway inbox), and an Admin making an account
  by hand (POST /admin/users), which is how test accounts are made.

**UI (Admin console)**
- The Create Coordinator dialog and the public affiliation form say "Temporary
  email addresses can’t be used. Use an email that will last, such as Gmail or
  Yahoo.", in English or Tagalog. One place does it for every page
  (`src/api/client.js`), keyed on the error, not its wording.

### Tests
- `tests/test_disposable_email.py`: finding a burner however it is written and
  on a subdomain, the providers people use passing, the settings, the bundled
  list whole and credited, and every route refusing one before touching the
  database, Supabase Auth or Brevo.
- Failing before this release and unchanged by it: `tests/test_smoke.py`
  (expects version 0.1.0) and `tests/test_national_id.py`'s photo removal, 7 in
  all.

---

## v1.12.22 — 7 November 2026 — A resident's email link, sign-up's last step

Backend only, with mobile v1.12.29, which ends a resident's sign-up with this
link. No migration and nothing to set on Render. Deploy it before that app
reaches people; the app copes with v1.12.21 too, without the limits below.

### Changes

**Logic**
- **The email link is sign-up's last step** (7 November: "instead of OTP, they
  will confirm it via email in Gmail"). Mobile v1.12.29 asks for it the moment
  a resident's account exists. POST /verification/email/request now answers
  like the phone code's request, `{message, email, sent, expires_in_seconds,
  resend_after_seconds}`; a client that reads only `message` keeps working.
- **One link a minute, five a day**, per account
  (`EMAIL_LINK_RESEND_COOLDOWN_SECONDS`, `EMAIL_LINK_DAILY_LIMIT_PER_USER`):
  a 429 `email_link_cooldown` or `email_link_daily_limit`, with
  `details.retry_after_seconds`. Each link is a Brevo email, and the plan
  allows only so many a day. The email is sent inside the transaction, so a
  send Brevo refuses records nothing and spends neither.

**Fixed**
- **Asking again no longer un-confirms an email.** A confirmed address gets
  no email (`sent: false`) and stays confirmed; until now the request set it
  back to pending, and the 10% was gone until the new link was opened.
- **The link lands on a page in every case**, readable on a phone, in light
  and dark: confirmed, already confirmed (opening it twice changes nothing),
  expired, or replaced by a newer link, each saying what to do next. An
  expired or replaced link showed raw JSON, and the confirmed page was
  unstyled and tiny on a phone.

**Internal**
- The page a link lands on is one helper (`app/services/link_page.py`), for
  the staff links and this one.

### Tests
- `tests/test_email_link.py` (12, hermetic): sending, the wait and the day's
  cap, a refused send recording nothing, a confirmed address staying
  confirmed, and each page a link can land on.
- Failing before this release and unchanged by it: `tests/test_smoke.py`
  expects version 0.1.0, and `tests/test_national_id.py`'s photo removal
  (7 tests in all).

---

## v1.12.21 — 7 November 2026 — Staff sign-in addresses, change password, Tagalog for staff

Backend and Admin console, with mobile v1.12.28. **Two things before this
backend deploys:**

1. **Run the migration `20261106090000_staff_personal_email.sql`.** This
   backend reads `users.personal_email` on every signed-in request (GET
   /auth/me among them), so without it they all fail.
2. **Set `REQUIRE_CITIZEN_PHONE_VERIFICATION=false` on Render** before mobile
   v1.12.28 reaches people. That app signs up and signs in by email and asks
   for no mobile number while the SMS provider is undecided; with the gate on,
   a new resident would stop at "Verify your mobile number". Turning it back
   on needs no deploy.

### Changes

**Added**
- **Staff sign-in addresses, agency first** (the 6 November list). A new
  Coordinator or Responder signs in at an address made from the name, the
  agency and the role: Odyssey Bryan, a Fire Volunteer coordinator, is
  `obryan.fircor@replit.com`; a responder of theirs `jdelacruz.firres`. Every
  agency follows it (`fir`, `bfp`, `pol`, `med`, `bar`; `cor`, `res`),
  numbered after the surname when taken. Accounts made before keep their
  address.
- **A personal email for staff.** @replit.com has no mailboxes, so whoever
  makes the account gives the person's own email (`users.personal_email`).
  One link there, good for three days, confirms it and opens the set-password
  page through a fresh recovery link: no password passes through anyone.
  Forgot password? for such an account, by its sign-in or its personal email,
  sends the link there (one hour). Staff add or change theirs from Profile
  (`PUT /auth/me/personal-email`), confirmed by a link. The links carry a
  signed token (`app/services/staff_links.py`); one sent to an address the
  account no longer has does nothing.
- **Change password, `POST /auth/me/password`.** It checks the current password
  by signing in with it, sets the new one (8 to 128 characters), then signs out
  every other session; the one that asked stays signed in. A wrong current
  password is a 400 `wrong_password`, never a 401, which the app and the console
  read as an expired session. The same password again is `same_password`.
- **Staff alerts in English or Tagalog** (`app/services/staff_copy.py`): a new
  incident, the Coordinator's reminder, "You're dispatched", the routing alert,
  and an alarm request and its answer each follow the reader's `users.language`.
  The English is word for word what it was.
- **`GET /auth/me` returns `language`, `personal_email` and
  `personal_email_verified`,** so the app and the console start in the
  account's language and the Profile can show the personal email.
- **The Admin console in Tagalog.** English | Tagalog on the sign-in page and in
  Settings, saved to the account (`PUT /auth/me/language`); a choice made before
  signing in is saved once signed in. 1,034 lines, in everyday B1 Tagalog that
  keeps the words Admins already use (report, Area, dispatch, Coordinator) and
  BFP's own alarm terms. `npm run check:tagalog` fails when a line has no
  Tagalog or its `{blanks}` differ.
- **Change password in the console's Settings:** current, new and again.

**Changed**
- **Create Coordinator** (console) asks for the first and last name, shows the
  address the server will make as they are typed
  (`GET /admin/coordinators/email-preview`), and takes the Coordinator's own
  email instead of a sign-in email. A @replit.com address is refused there.
- **A coordinator's new Responder** (`POST /team/responders`) takes the
  responder's own email instead of a mobile number, and nothing comes back to
  hand over. An older app that sends no personal email still gets a temporary
  password, so making responders keeps working until it updates.

**Not changed**
- Accepting an affiliate application still makes its first Coordinator on the
  contact's own email, with no @replit.com address.

**Tests**
- `tests/test_change_password.py` (10), `tests/test_staff_language.py` (14),
  `tests/test_staff_email.py` (10), and the team, coordinator, email-template
  and password-reset tests for the new addresses and links.

### Verified

- Backend: pytest (786 passed; the two `test_smoke` version checks fail, as
  before), ruff; mypy reports only the existing `ai_summary.py:74`.
- Console: `vite build` and `npm run check:tagalog` (1,034 of 1,034); sign-in
  and Request access looked at in both languages.
- Not run: anything against the live server or database — the migration, a
  password change, a staff welcome email, a Tagalog staff alert on a phone.
  The Create Coordinator dialog was not seen in a browser: it needs an Admin
  session.

---

## v1.12.20 — 5 November 2026 — The 5 November issue list

Backend and Admin console, with mobile v1.12.24. **Two migrations — run them
before deploying this backend**, which reads both new columns:
`20261105090000_location_updated_at.sql` and `20261105090100_user_language.sql`.
One new optional setting, `NEIGHBORHOOD_LOCATION_MAX_AGE_MINUTES` (default 30).

### Changes

**Found**
- **The 150 m alert reached people who were not there.** The neighbourhood
  worker counted anyone whose last-known location was within 150 m, however old
  it was, and a phone reported it only when the app opened.
- **A report could leave the Fire Volunteers out.** `POST /reports/submit`
  took `selected_agencies` as given.
- **The light Admin console drew the dark map.**

**Changed**
- **150 m alerts count only a location reported in the last 30 minutes**
  (`users.location_updated_at`, stamped by `POST /auth/me/location` and by a
  report's own fix). The app keeps it fresh, open or closed.
- **Fire is always asked:** `fire_volunteer` comes first in every report's
  agencies, added when a request leaves it out.
- **Residents' alerts in English or Tagalog** (`users.language`,
  `PUT /auth/me/language`, `app/services/citizen_copy.py`): the neighbourhood
  alert, the six report updates, the National ID answer and the test alert.
  Staff alerts stay in English. Residents who have not chosen a language now get
  the neighbourhood alert in English, the app's default.
- **"The central hub", not "Barangay 76"**, in the 403s and the console copy.
- **Admin console:** Mapbox `light-v11` on the light ground; skeleton loaders
  wherever it said "Loading…".

**Tests**
- `tests/test_citizen_language.py`, `tests/test_phase6.py` (Fire always
  asked), `tests/test_fixes_oct24.py` (the 30-minute window).

---

## v1.12.19 — 2 November 2026 — Every RepLiT email on one formal layout

Backend, with mobile v1.12.23. No migration, no new setting, no new email. The
Admin console changes only its version number. Deploy order does not matter.

### Changes

**Found**
- **Five emails, five looks.** Verify your email, reset your password, the
  affiliate's "received" and "approved", and the new Coordinator's invitation
  were each a bare `<div>` with a heading, a paragraph and an orange button: no
  header, no footer, no word on why the email came.
- **The email-verification message had no plain-text part,** so a text-only
  client showed "Please view this email in an HTML-capable client."
- **Two emails put names in unescaped.** The verification email's greeting used
  the account's full name as HTML, and the affiliate approval used the
  organisation's name from the public form the same way.

**Changed**
- **One layout, `app/services/email_layout.py`, for all five.** A dark header with
  the app's mark (served by the Admin console, `assets/logo-mark.png`) and the
  coral wordmark; a white card with the heading, the message, one button with
  its link written out beneath it; a panel with how long the link lasts; a
  security note; a footer that says why the email was sent. The colours are the
  app's ground and coral and the reset page's light set; the button is coral ink
  `#A63A0A` under white text (6.5:1).
- **Built for mail clients.** Tables and inline styles; no web fonts, scripts or
  background images; a 600 px column that narrows on a phone; a hidden preheader
  for the inbox preview; dark colours where the client asks for them (Apple
  Mail, iOS Mail, Outlook for Mac). Gmail and Outlook, which recolour on their
  own, get a light card under a dark header.
- **Every email has a plain-text twin with the same words,** built from the same
  call, and every value a caller passes is escaped.
- **Formal wording, same meaning.** Each link's lifetime is now stated in the
  email itself, unchanged: 24 hours for email verification, one hour for the
  password links (reset, affiliate approval, Coordinator invitation).

**Unchanged:** recipients, subjects, links and their tokens, link lifetimes, the
cooldowns, the Brevo SMTP settings, when each email is sent.

**Tests**
- `tests/test_email_templates.py`: each email has the layout and a plain-text
  part, the link twice (button and written out), the stated lifetimes, no
  markup from a name or a link, and the verification route now sends text.
- `tests/test_lifecycle_sounds.py`: what a reporter hears at each stage (the
  mapping below), one push per status change, nothing at Reported, and the
  general "Report updates" sound for news that is not a stage.

| Stage | Event | Sound | Android channel |
|---|---|---|---|
| Reported | none | none | none |
| Verified | `incident_verified` | `sound_verified` | `citizen_verified_v1` |
| On the way | `incident_en_route` | `sound_on_route` | `citizen_on_route_v1` |
| On scene | `incident_arrived` | `sound_on_scene` | `citizen_on_scene_v1` |
| Fire out | `incident_resolved` | `sound_fire_out` | `citizen_fire_out_v1` |

**Not tested:** how the emails look in Gmail, Outlook or Apple Mail (they were
checked in a browser only, at 375 px and desktop, light and dark), and delivery:
no email was sent.

---

## v1.12.18 — 31 October 2026 — National ID, checked on PSA's PhilSys Check

Backend and Admin console, with mobile v1.12.21. No migration, no new setting.
Deploy the backend and console before handing out the APK: on the old server the
new app's QR photo is ignored. An older app is told to update and nothing is kept.

### Changes

**Found**
- **Nothing tested whether an ID was genuine.** A reviewer compared a photo with a
  selfie by eye. The Didit route was never connected to the app.
- **ID photos and selfies stayed in Storage for good.** Approving and rejecting
  never touched them, and nothing else deleted them.
- **The reviewer's reason never reached the resident.** `/verification/status`
  returned it and the app did not read it, so "What should they fix?" went nowhere.
- **Deleting a missing object counted as a failure.** Storage answers it with HTTP
  400 and the 404 in the body, not with a 404.
- **The app's upload skipped the shared client,** so an expired session failed it
  instead of renewing.

**Added or changed**
- **A QR photo and the holder's consent are required.** The app takes a third
  camera photo and a consent line that says what PSA records. The server refuses
  a submission without them before anything is stored.
- **PhilSys Check in the console.** Each review shows the QR photo, a download, a
  link to the site and its steps. The reviewer records what it said, in PSA's words.
- **Approving needs PhilSys Check's "Verified",** on the server. A failed check
  fills in the reason, with PSA's advice, and is recorded, as PSA's handbook asks.
- **Deciding deletes the photos, first.** If they cannot be deleted the decision
  stops, so a decided review never holds them. Object names lost their extension,
  so a second submission replaces the first instead of sitting beside it. An
  upload that fails partway removes what it stored.
- **The resident is told.** The decision reaches their inbox and phone, tapping it
  opens Verify your account, and the reason shows on the National ID row.

### Verified

- Backend: pytest, ruff; mypy reports only the existing `ai_summary.py:74`.
- The upsert, approve and reject SQL ran from the route files on a real Postgres
  16.2, through submit, reject, resubmit, approve and reject without a result. All
  11 statements prepare on the live schema, read-only.
- On real Storage, read-only: `&download=` returns an attachment, and deleting an
  object that does not exist now passes (it raised before).
- Console: the fictional preview at 1280, 1000 and 375 px, with no sideways scroll.
  Approve stays off until "Verified" is chosen, and both requests send the right
  body. Mobile: `flutter analyze` and `flutter test`.
- PhilSys Check's steps were followed on the live site as far as Select Image, so
  the console's wording is what the site shows today.
- Not run: a real PhilID or ePhilID through PhilSys Check, a submission against
  the live server, or anything on a phone. A photographed QR code may need retakes.

---

## v1.12.17 — 31 October 2026 — The console survives an adblocker

Admin console only, and only a rename; the version moves with it. Mobile stays
v1.12.20. No migration.

### Changes

**Found**
- **An adblocker blanked the console.** Filter lists hide elements by class name on
  every site, and the console named its classes `ad-`, for Admin. 15 of those names
  were on EasyList, among them `.ad-main` and `.ad-sidebar`. With both hidden only
  the dark page background was left, with the app still running underneath and
  nothing logged. `.ad-sidebar` alone left the sidebar missing.

**Added or changed**
- **The prefix is `rpl-`**: 337 class names, ids and the one CSS variable, 1,532 uses
  in 47 files. Nothing else changed. A test fails if an `ad-` name comes back.

### Verified

- Undoing the rename on all 47 files gives back the previous commit exactly, and the
  built CSS and HTML match it too.
- Every generic hiding rule from EasyList, Fanboy, AdGuard and uBlock Origin (40,504)
  ran as a selector on the live DOM of 13 console pages: no hits. The old names gave
  8 on the Dashboard alone. Sign-in and Register: no hits from 14,126.
- None of about 559,000 network rules from six lists matches the console's 85 built
  files or its 49 API paths.
- Backend: pytest, ruff; mypy reports only the existing `ai_summary.py:74`.
- Not run with a real adblocker extension: the rules were applied by hand.

---

## v1.12.16 — 31 October 2026 — Map editing, where it can be found

Backend and Admin console. Mobile stays v1.12.20. No migration.

### Changes

**Found**
- **The editor had left the page it used to be.** Until the pass 6 redesign
  (23 October) the sidebar's Live map was the editor, for every Admin. Since then
  Live map only shows the map, and the editor sat behind an unlabelled gear drawn
  only for `map.manage`, which v1.12.15 gave to the central hub alone. A Fire
  Volunteer Admin had no way to add, change or delete a risk zone or a hydrant.
  The server was not the problem: every map write type-checks against the live
  schema, and CORS allows PATCH and DELETE from the console.
- **The tests could write to the live database.** `with TestClient(app)` runs the
  app's startup, which opens the pool from `.env`, and the audit middleware writes
  through that pool, past every dependency override. A test added in v1.12.15
  left 8 rows in the live `audit_logs` (`map_layer.*`, user agent `testclient`, no
  actor). They are still there: the table is append-only.

**Added or changed**
- **`map.manage` for Fire Volunteer and BFP Admins**, beside the central hub. It
  covers adding, changing and deleting every map layer, the BFP hydrant import and
  reviewing map layer requests. Police, Medical and other Barangay Admins keep what
  they had: they see the map and may delete a water resource.
- **Map settings in the sidebar**, under Resources, for whoever may use it. It has
  its own address, so a reload stays there. The gear on the Live map leads to it,
  and Water resources has Add or change resources, which opens it on the hydrants.
  Water resources tells everyone else who adds and changes them.
- **The tests have no database.** `tests/conftest.py` empties `DATABASE_URL` before
  the app loads, and a test pins it. The suite went from 146 s to 63 s.

### Verified

- Backend: pytest, ruff; mypy reports only the existing `ai_summary.py:74`. The
  live count of `testclient` audit rows was 8 before the full run and 8 after.
- Every map write the routes make was prepared against the live schema, which
  type-checks the SQL and runs nothing. No map data was written.
- Admin: `vite build`, and on the console preview (fictional data), as a Fire
  Volunteer Admin: changed a risk zone's radius, had 6000 m refused, added and
  deleted a risk zone, added, changed and deleted a hydrant, reloaded on the page,
  and opened it on a phone width. It opens for BFP and the hub. Police gets no
  page, no gear and no button.
- Not run through the deployed console: that needs this version on Render and
  Vercel, and a signed-in Admin.

---

## v1.12.15 — 31 October 2026 — The 30 October issue report

Mobile is v1.12.20. Issues are numbered as in the report.

### Run before or after the deploy: `npx supabase db push`

- `20261031090000_positive_alarm_on_verify.sql`: until it runs, a verified Area
  gets no level, as before.
- `20261031090100_neighborhood_safe_answer.sql`: until it runs, "I am safe" fails
  and the app says the answer was not recorded. Report and Ignore keep working.

Neither depends on the backend, or the backend on it.

### Changes

**Found**
- **Nobody could reach Map Settings (03).** `map.manage` belonged only to the
  system Admin, and the 28 October account directory has none: the live database
  had no Admin holding it.
- **Sign-in delays are the server waking (06).** Measured against production:
  the first request after a quiet spell took 32.4 s, the next ones 0.08 s, and a
  login round trip 0.2 to 0.7 s. `render.yaml` is on the free plan, which sleeps.
  The app had no timeout and a spinner that never said why.
- **Fire staff were alerted by the resident's 150 m alert (04 A).** On the two
  live Areas that never asked for Fire, `incident_new` reached only the agencies
  asked; Fire coordinators got `fire_alert` because their phones were nearby.
  **Not changed: it waits on the decision below.**
- **"I am safe" had a screen and nothing behind it (09).** The card existed for
  the design only; no endpoint or enum value took the answer.
- **A test alert was two banners in a queue (07).** The API's toast (4 s) and the
  push's banner (10 s) ran one after the other, in either order.

**Added or changed**
- **Positive Fire Alarm is set by the first verify (11).** `enforce_alarm_authority`
  records it on `reported -> verified`, whoever verified, with the verifier as
  `alarm_level_set_by`. Unverified reports are never classified. Asking for it is
  refused in words, so an older app is told why; requests start at 1st Alarm and
  BFP's approval is unchanged. `alarm_level_set_at` now moves with each level (it
  kept the first time). Areas verified before this keep their record.
- **"I am safe" (09).** `POST /notifications/respond` takes `safe`, for a resident
  the alert reached, while the Area is live: 403 otherwise, 409 once it has ended.
  It stands once given: a repeat, or a later Report or Ignore, changes nothing.
  `GET /notifications/respond/{area_id}` says what they answered and whether they
  may. "I need help" stays out: it promises the responding Captain sees where
  they are, and nothing delivers that yet.
- **Map Settings (03).** `map.manage` goes to the central hub. The editor covers all
  five layers (A35 was blocked pending this decision), with loading, failed-load
  and validation states and the console's confirmation on delete.
  `include_inactive` lets only the editor see what it switched off, and map writes
  are audited (`map_layer.create`, `.update`, `.delete`).
- **Directions for every coordinator (04 B).** Police, Medical and Barangay
  coordinators get Route to the fire on an acknowledged Area. It records nothing:
  responding stays as it was, by the earlier decision that they acknowledge only.
- **Test alert (07).** A second one replaces the first in the shade, and reaching no
  phone is a 502 rather than "Sent to 0 device(s)". On the phone the result goes on
  the row, and the banner lasts 4 s.
- **Sign-in (06).** The app starts waking the server as the sign-in screen opens,
  says why after 6 s, and stops at 75 s with words instead of a spinner.
- **Hotlines (05).** The list was already on the phone; there was no way to it
  signed out. Emergency hotlines is now on the sign-in screen and on the screen
  shown when an account will not load, with no tabs leading anywhere else.
- **Wording.** "Organization" in the console and the server's messages (01),
  "Center" in the app (08), and 150 m where the app named the neighbourhood alert
  as 300 m (02). Comments, identifiers and API fields are unchanged.
- **Location plate (10).** One widget for every role: the app's ink on coral, about
  6:1. White on coral, which the resident's map drew, is about 2:1.

### Decisions needed

- **Mandatory Fire selection (04 A).** Not implemented. Until then a report that
  unticks Fire reaches no fire unit by design, and staff near it still get the
  resident alert. If it is approved, exclude staff from that alert at the same time.
- **Clustering radius (02).** `_CLUSTER_RADIUS_M` is 300 m, PRD v14 says 100 m, the
  issue says 150 m. It is drawn and worded as 300 m because that is what it does.
  Changing it changes which reports merge, so it is left for the team.
- **Keeping the server awake (06).** The cold start itself remains. A paid plan
  ends it; a keep-warm ping uses free instance hours shared across the workspace.

### Verified

- Backend: pytest, ruff; mypy reports only the existing `ai_summary.py:74`.
- The trigger and the safety upsert ran on a real local Postgres against these
  migration files (22 checks), since the fakes cannot execute them. Not on the
  live database.
- Mobile: `flutter analyze`, `flutter test`. Admin: `vite build`, and Map Settings
  driven in the browser on the console preview.
- Not tested on a phone: push in the background or locked, offline dialing, and
  sign-in timing across devices and networks.

---

## v1.12.6 — 7 October 2026 — Notifications outside the app, a fire alarm, and taps that open

### Changes

**Found**
- **No push had left the live server.** `/health/ready` on Render reported
  `"push": "failed"`: Firebase would not start there, so not one notification
  went out. The app and its registered phones were fine; the server could not
  send. Most likely cause: `FCM_CREDENTIALS_FILE` copied from a laptop `.env`,
  naming a key file that is gitignored and was never deployed. Render needs
  `FCM_CREDENTIALS_JSON` set to the key file's contents. That is a dashboard
  change, not code; see Regression Check.
- **Staff were never told about a new fire.** Under v10 a responder learnt of
  an incident from the dispatch push. v11 removed dispatch, and with it the
  only push staff got. `notify_responder_dispatched` and
  `notify_route_recipients` have had no caller since.

**Added**
- **A new fire alerts the staff who can see it**: every active responder and
  coordinator of each agency it was asked of. The two fire agencies see each
  other's fires, as in incident visibility. It goes out once, when the first
  report makes the incident; a report joining a known fire does not repeat it.
  Push type `incident_new`, plus an Alerts row of the same type for phones
  without a token (and the Observer Console's bell).
- **The fire alarm.** A push that says there is a fire (a new incident for
  staff, a neighbour's *first* alert, an alarm escalation) goes to the app's
  `fire_alerts` channel, which rings the app's fire alarm. Everything else goes
  to `updates` with the phone's own tone. The 300 m reminders after a
  neighbour's first alert (one a minute, up to ten) use the normal tone and
  replace one another in the shade; ten sirens would teach people to mute the
  app.
- **The server says why push will not start.** `/health/ready` adds
  `push_detail` when push failed: which variable to set and how. It never
  includes any of the credentials. The test push (`POST /devices/test`) says the
  same.

**Modified**
- `FCM_CREDENTIALS_JSON` forgives the usual paste mistakes: quotes around the
  value (as on a `.env` line) and doubled backslashes in the private key.
- Every push carries a `tag`, so news about the same incident replaces the
  last notification instead of stacking: `incident-`, `nearby-`, `report-`,
  `alarm-` + the incident id.

### Files Changed
- New: `tests/test_push_alerts.py`.
- `app/integrations/fcm.py` (channels, `android_config`, `fcm_failure_reason`,
  tolerant credentials), `app/services/incident_notify.py`
  (`notify_staff_new_incident`, `staff_agencies_for`; alarm requests ring;
  tags), `app/workers/neighborhood.py` (first alert rings, reminders do not),
  `app/api/routes/reports.py` (staff alert on a new incident),
  `app/api/routes/health.py` (`push_detail`), `app/api/routes/devices.py`.
- `tests/test_map_feed.py`, `tests/test_report_in_progress.py`: their stand-in
  database gives `report_count`.
- `pyproject.toml`, `uv.lock`, `app/core/config.py`, `admin-web/package.json`,
  `observer-web/package.json`: version 1.12.6.

### Database Changes
None. `incident_new` is a new value in `notifications.type`, which is text.

### API Changes
| Endpoint | Change |
|---|---|
| `POST /reports/submit` | When the report makes a new incident, staff who can see it get an `incident_new` push (fire alarm) and Alerts row. Best-effort: a failure never fails the report. |
| `GET /health/ready` | `checks.push_detail` when `push` is `failed`. |
| `POST /devices/test` | A failed start's 503 names what to fix. |
| FCM payloads | `android.notification.channel_id` `fire_alerts` (`sound: fire_alarm`, priority max) or `updates`; `tag` per incident; `visibility: public`. `data.type` is unchanged except for the new `incident_new`. |

### Frontend Changes
- Mobile (`replit-android` v1.12.6) creates the two channels, ships the
  alarm, and opens every notification where it belongs. See that
  repository's `CHANGELOG.md`.

### Testing
- Channels: a fire uses `fire_alerts`, the `fire_alarm` sound, priority max,
  public on the lock screen, with its tag. Anything else uses `updates` and the
  phone's tone. Both are high priority.
- Who hears about a new fire: Fire Volunteer ↔ BFP both ways; fire + medical;
  police alone; barangay + police; nothing asked → nobody. The staff query
  takes responders and coordinators and active accounts only. The push rings,
  carries `incident_new` and the incident, and is tagged. No staff → no push
  and no row. Staff without a phone still get the Alerts row.
- Only the report that makes the incident alerts staff (`report_count` 1 vs
  2). A failing staff alert does not fail the report.
- Neighbours: a first alert rings, a reminder does not, both carry the same
  tag.
- Why push will not start: a laptop path, JSON that isn't JSON, and a key
  Firebase refuses each give their own `push_detail`, and none quotes the key.
  Quotes around a pasted key and doubled backslashes are undone. A working
  push has no detail.
- Result: 503 backend tests pass (23 new); `ruff` clean; `mypy` clean apart
  from the pre-existing `app/services/ai_summary.py:74`.

### Regression Check
Full backend suite passes. Citizens' report updates and neighbour alerts
carry the same `data` as before, so older app builds still open them. **To
make any of this reach a phone, Render needs `FCM_CREDENTIALS_JSON`** (the
whole service-account file, pasted as it is). Check `/health/ready` for
`"push": "ok"` after the redeploy.

---

## v1.12.5 — 5 October 2026 — AI summaries for coordinators, and the PDF in a browser

### Changes

**Added**
- **AI summaries list** for Fire Volunteer and BFP coordinators (and Admin):
  every incident a team has filed its Post-Incident Report for, newest first,
  each with its newest summary. No gate on how many citizens reported it.
- **Nobody asks for a summary.** One is still written when each team files
  (as since v1.12.0). The list now also writes any that are owed: an
  incident with no summary (the ones from before the AI key was set), or one
  whose newest report came after its summary (a rewrite that failed). It
  starts them after answering, at most 10 per load, and once per incident in
  ten minutes, so pulling to refresh never starts a second copy.
- **The PDF, downloaded in the phone's browser.** A browser cannot send the
  sign-in, so the app asks for a link that works for five minutes, for one
  incident, for the person it was made for. The link is HMAC-signed (key
  derived from `SUPABASE_JWT_SECRET`, or the service-role key if that is
  unset); nothing is stored. The download checks again that the account is
  active staff who can see the incident. The PDF is still built at each
  download, so it carries every report filed by then. Its file name is
  readable: `Fire-report-Area-3-2026-10-05.pdf`.

**Modified**
- `GET /incidents/{id}/report.pdf` shares its PDF building with the new
  download; it behaves the same.

### Files Changed
- New: `app/services/report_links.py`, `tests/test_ai_summaries.py`.
- `app/api/routes/ai.py` (`summaries_router`, `GET /ai-summaries`),
  `app/api/routes/incident_reports.py` (`report-link`, `report-download`),
  `app/services/ai_summary.py` (the owed-summary rule, the ten-minute claim,
  the list query), `app/schemas/ai.py` (`SummarizedIncident`,
  `ReportLinkResponse`), `app/api/routes/__init__.py`.
- `pyproject.toml`, `uv.lock`, `app/core/config.py`, `admin-web/package.json`,
  `observer-web/package.json` — version 1.12.5.

### Database Changes
None. (v1.12.4's `20261005090000_responder_accounts.sql` must still be
applied before this backend deploys. See below.)

### API Changes
| Endpoint | Change |
|---|---|
| `GET /ai-summaries?limit=50` | **New.** Coordinators and Admin (observers, responders → 403). `[{area_id, designation, status, reported_at, closed_at, reports_filed, teams[], last_filed_at, state, summary_id, summary_text, model, generated_at}]`, newest first, scoped to what the caller's agency sees. `state`: `ready` / `writing` (being written; an older summary is still returned meanwhile) / `unavailable` (no AI key). |
| `POST /incidents/{id}/report-link` | **New.** Visibility-checked staff → `{path, expires_at}`; `path` is relative to the API base and carries its signature. |
| `GET /incidents/{id}/report-download?token=` | **New. No Authorization header.** Streams the PDF (`Cache-Control: private, no-store`). Expired → 410, tampered or for another incident → 403, account deactivated or no longer able to see the incident → 403. Each refusal is plain text, since a browser shows it. |

### Frontend Changes
- Mobile (`replit-android` v1.12.5): menu → **AI summaries** for Fire
  Volunteer and BFP coordinators. A list of "Summarized incident — 10/5/2026";
  each opens as a note with **Download PDF**. See that repository's
  `CHANGELOG.md`.

### Testing
- The link: works within five minutes for its incident and user; expires
  after; refused for another incident, with the user, expiry or signature
  changed, or malformed; URL-safe; signs without the JWT secret.
- What is owed: a summary after the last report is ready; none, or one
  older than the newest report, is owed (`writing`, or `unavailable` with no
  key); a summary is started once in ten minutes.
- The list: a coordinator sees each incident and its teams; a missing
  summary is started without anyone asking and not again on refresh; an
  outdated one is shown while it is rewritten; nothing starts without a key; a
  backlog goes 10 per load with no repeats; a fire coordinator's query covers
  both fire agencies; Admin's covers all; police, responders and citizens are
  refused (403) before any query; no sign-in → 401.
- The download: link → PDF in a browser with no sign-in, readable file name,
  `no-store`; no link for another agency's incident; a deactivated account's
  link stops at once; a link does not open another incident; an expired one
  says so in words (410); the file name is the incident's Philippine day.
- Result: 480 backend tests pass (34 new); `ruff` clean; `mypy` clean apart
  from the pre-existing `app/services/ai_summary.py:74` (`ph_time`, moved two
  lines by an import, not otherwise touched).

### Regression Check
Full backend suite passes. Filing a Post-Incident Report still writes the
summary exactly as before. The ten-minute note it now leaves only stops the
list from starting a duplicate. `report.pdf` is unchanged for the Admin
Console.

---

## v1.12.4 — 5 October 2026 — Coordinators make their responders' accounts

(1.12.2 and 1.12.3 were app-only releases; the backend and consoles go from
1.12.1 straight to 1.12.4 so all four carry the same number again.)

### Changes

**Added**
- **Responder accounts, made by the team captain** (Master Context v12
  §2.6.3). Every sub-admin — a Fire Volunteer or BFP coordinator in the app,
  a police, medical or barangay captain in the Observer Console — creates the
  Response Team accounts of their own agency and team:
  - the address follows the account directory: first initial + full surname,
    `.res` + agency (`fir`, `bfp`, `pol`, `med`, `bar`), `@replit.com` —
    `jdelacruz.resfir@replit.com`; when the same role already has that name,
    the next number goes straight after the surname (`jdelacruz1.resfir`);
  - the password is generated and returned **once**, for the captain to hand
    over in person (@replit.com has no mailboxes);
  - **Reset password** (a new temporary one, once) and **Deactivate /
    Reactivate**.
- `GET /team/responders`, `GET /team/responders/email-preview`,
  `POST /team/responders`, `POST /team/responders/{id}/reset-password`,
  `/deactivate`, `/reactivate` (sub-admins only, own agency and team).
- Observer Console: a **Responders** section (sidebar and phone bar).

**Modified**
- A deactivated account is refused on **every** request and on the socket
  (401, "This account has been deactivated. Ask your coordinator to reactivate
  it."), not only at its next sign-in; signing in says the same instead of
  Supabase's "User is banned".

### Files Changed
- New: `app/api/routes/team.py`, `app/schemas/team.py`,
  `app/services/responder_accounts.py`,
  `supabase/migrations/20261005090000_responder_accounts.sql`,
  `observer-web/src/pages/RespondersPage.jsx`, `tests/test_team.py`.
- `app/api/deps.py` (`SubAdminUser`, the active check), `app/api/routes/ws.py`
  (the active check), `app/api/routes/auth.py` (the deactivated sign-in
  message), `app/api/routes/__init__.py`.
- `observer-web/src/App.jsx`, `observer-web/src/components/ObserverShell.jsx`,
  `observer-web/src/api/client.js`, `observer-web/src/index.css`.
- `MASTER_CONTEXT_v12.md` — §2.6.1 navigation, new §2.6.3, §5.1.
- `pyproject.toml`, `uv.lock`, `app/core/config.py`, `admin-web/package.json`,
  `observer-web/package.json` — version 1.12.4.

### Database Changes
- `public.users` + `is_active boolean not null default true`,
  `deactivated_at timestamptz`, `deactivated_by uuid`, `created_by uuid`
  (both → `users`, on delete set null); index `users_staff_roster_idx`
  (responders by agency and team).
- **Migration requirement: apply `20261005090000_responder_accounts.sql`
  before deploying this backend.** The API reads `users.is_active` on every
  request, so this backend without the column refuses everyone. Additive and
  idempotent; every existing account stays active.

### API Changes
| Endpoint | Change |
|---|---|
| `GET /team/responders` | **New.** The caller's responders (agency + team), active first; `responding` when on a live response. |
| `GET /team/responders/email-preview?first_name&last_name` | **New.** The address that name would get now. |
| `POST /team/responders` | **New.** `{first_name, last_name, mobile?}` → 201 `{responder, email, temporary_password}`. A race for the same address takes the next number. |
| `POST /team/responders/{id}/reset-password` | **New.** → `{responder, email, temporary_password}`; 409 while deactivated. |
| `POST /team/responders/{id}/deactivate` · `/reactivate` | **New.** Ban / unban in Supabase Auth, `users.is_active`; deactivate releases a live response and stops pushes. |
| Every authenticated route, the socket | A deactivated account → 401 / socket refused. |
| `POST /auth/login` | A deactivated account → 401 with the deactivated message. |

Another team's or agency's responder → 404; anyone but a sub-admin → 403.
Audit actions: `user.responder_created`, `user.responder_password_reset`,
`user.responder_deactivated`, `user.responder_reactivated`.

### Frontend Changes
- Observer Console: Responders (list, New responder with the live address,
  the one-time credentials with Copy, Reset password, Deactivate/Reactivate);
  a card per responder on a phone.
- Mobile (`replit-android` v1.12.4): menu → Responders for coordinators — see
  that repository's `CHANGELOG.md`.

### Testing
- The address: every agency's suffix; the directory's own examples; accents,
  spaces and case flattened; the first keeps the plain address, later ones
  numbered after the surname; numbers count only the same role and name and
  run on after a removal; unknown agencies refused.
- The password: strong, readable, unique.
- Create: own agency and team, mobile normalised, audit row; a race for the
  address takes the next number; only a sub-admin (responder, citizen and
  Admin → 403); the preview.
- Roster: own team and agency only; another team's responder 404 for every
  action.
- Reset: a new password, once. Deactivate: banned, response released, pushes
  stopped, account kept, audit row; reset refused until reactivated;
  reactivate lifts the ban. A deactivated account is refused on a request.
- Observer Console page driven in a browser against a local stand-in API
  (create with a live third-of-a-name address, reset, reactivate, phone
  layout); no console errors.
- Result: the whole backend suite passes; `ruff` clean; `mypy` clean apart
  from the pre-existing `app/services/ai_summary.py:72` (not touched here);
  both consoles build.

### Regression Check
Full backend suite passes. Every existing account is active by default, so
nothing changes for anyone until a captain deactivates someone.

---

## v1.12.1 — 30 September 2026 — Who verified a fire, and for which organization

### Changes

**Added**
- **The verifier's organization.** Wherever an incident shows who verified it,
  it now also shows the team they verified it for — as recorded at the moment
  they pressed Verify (the `is_first` row of `area_acceptances`), so a later
  change of brigade does not rewrite it. Incidents verified before v11 fall
  back to the verifier's current team.
- **The citizen is told which team verified their report**: Track It Live
  shows "Verified by Hercules Fire Brigade", and the "Report verified" push
  says "verified by Hercules Fire Brigade". The team only, never the person
  (decided 30 Sep 2026), the same rule Track It Live keeps for units. A
  verifier with no team is named by agency; an Admin as "RepLiT Admin".

**Modified**
- Observer Console: the Verified fact reads "time · name (organization)".

**Unchanged, confirmed**
- The fire truck on the citizen's map: the reporter's Track It Live already
  draws each responding unit — responders and responding coordinators alike —
  as a moving fire-truck marker from their first GPS fix, while the incident
  is On the way or On scene.

### Files Changed
- `app/services/verifier.py` — new: `fetch_verifier`, `Verifier.public_label`.
- `app/schemas/incident.py`, `app/api/routes/incidents.py` —
  `IncidentDetail.verified_by_organization`, `verified_by_agency`.
- `app/schemas/tracking.py`, `app/services/tracking.py` —
  `TrackingSnapshot.verified_by`, `verified_by_agency`, `verified_at`.
- `app/services/incident_notify.py` — the verified push names the team.
- `observer-web/src/pages/MonitoringPage.jsx` — verifier's organization.
- `MASTER_CONTEXT_v12.md` — §2.5.1 note on what is shown to whom.
- `pyproject.toml`, `uv.lock`, `app/core/config.py`, `admin-web/package.json`,
  `observer-web/package.json` — version 1.12.1.
- Tests: `tests/test_verifier.py` (new), `tests/test_tracking.py`,
  `tests/test_acceptances.py`.

### Database Changes
None. The organization was already recorded by every Verify since v11
(`area_acceptances.organization_id`); this version only reads it. The new query
was checked against the live schema (read-only `explain`).

### API Changes
| Endpoint | Change |
|---|---|
| `GET /incidents/{id}` (and every `IncidentDetail` response / `incident:` frame) | Adds `verified_by_organization`, `verified_by_agency`. |
| `GET /areas/{id}/tracking` and `track:<id>` frames | Adds `verified_by` (the team's display name, never a person), `verified_by_agency`, `verified_at`. |
| "Report verified" push and inbox row | Body names the team when known. |

All additions are optional fields; older apps ignore them.

### Frontend Changes
- Observer Console: verifier's organization. Admin Console unchanged — its
  Accepted list already showed agency, organization and name.
- Mobile (`replit-android` v1.12.1): see that repository's `CHANGELOG.md`.

### Testing
- Staff detail carries the verifier's name, organization and agency.
- The citizen's snapshot names the team, never the person; falls back to the
  agency, then "RepLiT Admin"; a new report has no verifier.
- The organization is the one recorded at verify time (query pinned).
- The verified push names the team and not the person; without a verifier it
  reads as before.
- Result: **377 backend tests pass**; `ruff` and `mypy --strict` clean; the
  Observer Console builds.

### Regression Check
Full backend suite passes. The two test fakes that answer the incident-detail
and snapshot reads were taught the one new query; no assertion was relaxed.
The snapshot still carries no user id, full name, phone or e-mail (existing
test, extended).

---

## v1.12.0 — 30 September 2026 — Verify and Respond separated; open to every responder and coordinator

### Changes

**Added**
- **Verify** as its own act: `POST /incidents/{id}/verify` moves an incident
  `reported → verified` and sends nobody (Master Context v12 §2.5.1).
- **Responders may verify**, as well as every Sub-Admin and Admin, so an
  incident never waits for one captain to be free.
- **Coordinators may respond**: any Fire Volunteer or BFP coordinator may
  respond to any verified fire their agency can see (§2.5.2), and share their
  location while they go.
- **Reject releases responders**: rejecting marks every active response
  `withdrawn` in the same transaction.
- **Master Context v12** (`MASTER_CONTEXT_v12.md`), recording the above.

**Modified**
- `POST /incidents/{id}/accept` is now the same act as `/verify` (the web
  consoles' button). The first no longer moves the incident to `en_route`.
- `POST /incidents/{id}/self-dispatch` ("Respond"): open to coordinators; the
  **first** respond moves `verified → en_route` — the moment the citizen sees
  "On the way" and gets the "Help is on the way" push. Later responders join
  without moving it.
- Reject is allowed from `reported`, `verified` **and `en_route`** (a mistaken
  verify can be undone after someone set off). From `arrived` it is still Fire
  Out with the false-alarm flag.
- Location streaming (`POST /incidents/{id}/location`, socket `location`) is
  accepted from whoever is responding, coordinators included.
- Web consoles: the Accept copy says it verifies (not "sends responders");
  action history labels `incident.verify` and `incident.en_route`.

**Fixed**
- Two taps on Respond at once returned a 500 (the partial unique index firing
  unhandled). It is now a 409 "You are already responding to this incident."
  The active-response check also runs again under the incident's row lock.

### Files Changed
- `app/services/incident.py` — `assert_can_verify` (replaces
  `assert_can_accept`), `can_respond`, `assert_can_respond`;
  `ALLOWED_TRANSITIONS` adds `en_route → rejected`.
- `app/api/routes/incidents.py` — verify (+ `/accept` alias), respond, reject,
  location; module authority notes.
- `app/api/routes/ws.py` — socket location from coordinators.
- `supabase/migrations/20260930120000_v12_verify_and_respond.sql` — new.
- `admin-web/src/pages/IncidentDesk.jsx`, `admin-web/src/pages/ActionRecord.jsx`,
  `admin-web/src/api/client.js`, `admin-web/src/lib/status.js`,
  `observer-web/src/pages/MonitoringPage.jsx`,
  `observer-web/src/pages/HistoryPage.jsx`, `observer-web/src/api/client.js`,
  `observer-web/src/lib/status.js` — copy and labels.
- `pyproject.toml`, `app/core/config.py`, `admin-web/package.json`,
  `observer-web/package.json` — version 1.12.0.
- `MASTER_CONTEXT_v12.md`, `CHANGELOG.md` — new.
- `tests/test_v12.py` — new; `tests/test_v10.py`, `tests/test_v11.py` — updated
  for the widened verify.

### Database Changes
- **Modified function** `public.enforce_incident_verification_authority()`:
  `verified_by` may now be a `response_team` user (previously `admin` or
  `sub_admin` only). Citizens still cannot verify; `verified_by` stays mandatory.
- No new tables, columns, constraints or indexes. The existing partial unique
  index `dispatch_logs_active_uniq (responder_id, area_id) where status =
  'active'` is what stops anyone responding to the same incident twice.
- **Migration requirement**: apply `20260930120000_v12_verify_and_respond.sql`
  (`npx supabase db push`) **before** deploying this backend; otherwise a
  responder's verify is refused by the database. It changes no data and is
  reversible by re-running the v11 function definition.

### API Changes
| Endpoint | Change |
|---|---|
| `POST /incidents/{id}/verify` | **New.** Verify; returns `IncidentDetail`. Staff (`admin`, `sub_admin`, `response_team`) scoped by agency visibility. 409 for a responder when already verified ("respond instead"). |
| `POST /incidents/{id}/accept` | Same handler as `/verify`. First press → `verified` (was `en_route`). Later captains' presses record participation as before. |
| `POST /incidents/{id}/self-dispatch` | Authorization widened to Fire Volunteer / BFP sub-admins; observers and Admin get 403. First respond moves `verified → en_route`. 409 when already responding (also under a race). 409 "Verify this incident before responding" from `reported`. |
| `POST /incidents/{id}/reject` | Allowed from `en_route`; releases active responses (`responders_released` in the audit metadata). |
| `POST /incidents/{id}/location` | Accepted from coordinators with an active response. |
| Socket `location` action | Same widening. |

Audit actions: new `incident.verify` (first verify) and `incident.en_route`
(first respond). Broadcast event types: `incident_verified` (first verify),
`incident_en_route` (first respond), `responder_dispatched` (later responders).

### Frontend Changes
- Web: Admin Incident Desk and Observer Monitoring (Accept copy), Admin Action
  Record and Observer History (labels).
- Mobile (`replit-android` v1.12.0): see that repository's `CHANGELOG.md` —
  Verify / Respond / Reject controls, zoomable report photo, routing to the
  fire, live staff screens.

### Testing
- **Incident verification** — first verify moves only to `verified`; responder,
  captain, Admin may verify; citizen 403; second captain records participation;
  responder told to respond (`tests/test_v12.py`).
- **Incident acceptance / response** — respond refused before verify; first
  respond → `en_route` with the reporter's push event; later responders join;
  any Fire Volunteer / BFP coordinator may respond; observer, Admin, citizen 403.
- **Multiple users on one incident** — same person twice → 409; a race the
  pre-check misses → the unique index's 409, nothing left behind.
- **Coordinator rejection** — from `verified`; from `en_route` releasing every
  responder; not from `arrived`; responders and citizens 403.
- **Citizen "On the way"** — asserted through the `incident_en_route` event on
  the first respond (the push and the Track It Live status both key on it).
- **Real-time status updates** — every change still goes through
  `finish_incident_change` (socket broadcast to `incident:` and `agency:`),
  unchanged and covered by the existing suites.
- **Permission/authorization** — the above, plus the database pin (migration).
- **GPS location** — a responding coordinator may stream; an observer may not.
- Result: **370 backend tests pass**; `ruff` and `mypy --strict` clean; both
  web consoles build.

### Regression Check
- The full backend suite (auth, phone OTP, reports, clustering, tracking, live
  map, Post-Incident Report, alarms, audit) passes unchanged apart from the two
  v11 tests that pinned the old "Accept moves to en_route" rule, which were
  updated deliberately.
- Observer web flow unchanged in shape: an Observer's Accept still verifies a
  new incident or records participation.
- Citizen app and API unchanged.
