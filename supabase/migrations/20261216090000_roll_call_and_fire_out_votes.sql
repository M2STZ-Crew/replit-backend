-- The safety roll call and "Fire looks out?" (16 December 2026, backend
-- v1.12.55; the Figma redesign's CIT-10B-D and CIT-22).
--
-- The 100 m alert asks "Are you safe?" with three answers: I am safe, I need
-- help, Not in the area. Migration 20261031090100 added only 'safe', because
-- "I need help" promises that the responding team sees where the resident
-- is, and nothing delivered that. v1.12.55 delivers it: the Coordinator and
-- the units going to the fire see the resident's location and phone number
-- (answered "Coordinator and units on scene"), and they are pushed.
--
-- help_requests keeps where the resident was when they asked. It is its own
-- table, read and written only by the server, because staff can read every
-- neighborhood_notifications row through the database's own API, and the
-- location is for the team going to that fire only.
--
-- fire_out_votes: once responders are on scene, residents within 100 m can
-- say the fire looks out. The Captain still decides; the team sees how many
-- said so in the last 10 minutes.
--
-- Only adds enum values and two new tables: nothing existing changes, and
-- the server before v1.12.55 ignores them. Apply before deploying v1.12.55,
-- which reads and writes both tables. Re-runnable.

alter type public.neighborhood_response add value if not exists 'need_help';
alter type public.neighborhood_response add value if not exists 'not_in_area';

comment on type public.neighborhood_response is
  'Answer to the 100 m alert: report (I see it too), ignore (stop asking), and the roll call: safe, need_help, not_in_area.';

create table if not exists public.help_requests (
  area_id    uuid not null references public.areas (id) on delete cascade,
  user_id    uuid not null references public.users (id) on delete cascade,
  -- Where the phone was when they asked; null when it had no location and
  -- the last one it sent was too old.
  lat        double precision,
  lng        double precision,
  accuracy_m real,
  raised_at  timestamptz not null default now(),
  primary key (area_id, user_id),
  constraint help_requests_lat_range check (lat is null or lat between -90 and 90),
  constraint help_requests_lng_range check (lng is null or lng between -180 and 180),
  constraint help_requests_both_or_neither check ((lat is null) = (lng is null))
);

comment on table public.help_requests is
  'A resident near a fire said "I need help" (the 100 m alert''s roll call): shown with their phone number to the Coordinator and units going to that fire only.';

-- Read and written only by the backend, which connects as the database owner.
alter table public.help_requests enable row level security;

create table if not exists public.fire_out_votes (
  area_id    uuid not null references public.areas (id) on delete cascade,
  user_id    uuid not null references public.users (id) on delete cascade,
  lat        double precision not null,
  lng        double precision not null,
  accuracy_m real,
  voted_at   timestamptz not null default now(),
  primary key (area_id, user_id),
  constraint fire_out_votes_lat_range check (lat between -90 and 90),
  constraint fire_out_votes_lng_range check (lng between -180 and 180)
);

comment on table public.fire_out_votes is
  'A resident within 100 m said the fire looks out while responders were on scene. A signal for the Captain, who still decides.';

-- Read and written only by the backend, which connects as the database owner.
alter table public.fire_out_votes enable row level security;

-- The team reads the votes of the last 10 minutes.
create index if not exists fire_out_votes_recent_idx
  on public.fire_out_votes (area_id, voted_at desc);
