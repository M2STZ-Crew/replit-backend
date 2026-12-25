-- Hydrants and fire tanks in three statuses, and the map layers for all of
-- Metro Manila (v1.12.60).
--
-- 25 Dec 2026: "downgrade hydrant from levels (0%, by 5% to 100%) to unverified
-- (and make all the hydrants unverified because they need to verify it),
-- functional, and non-functional only", and "apply the map layers we did before
-- (like risk zones, evacuation sites like basketball courts, hydrants, bodies
-- of water, and more) but in the whole metro manila". Answered: fire tanks
-- follow the hydrants' rule; an estimate of fire risk for every barangay; fire
-- stations, police stations and hospitals; open basketball courts.
--
-- Only adds, apart from the hydrants BFP's list called working, which become
-- Unverified like the rest. Every statement is re-runnable, and the server
-- before v1.12.60 keeps working on it.

-- ---------------------------------------------------------------------------
-- 1. Water used at a fire: did the source work?
-- ---------------------------------------------------------------------------
-- Until v1.12.59 a reading was how much water was left, in 5% steps.
alter table public.water_readings
  add column if not exists worked boolean;
alter table public.water_readings
  alter column level_pct drop not null;

alter table public.water_readings
  drop constraint if exists water_readings_says_something;
alter table public.water_readings
  add constraint water_readings_says_something
    check (worked is not null or level_pct is not null);

comment on table public.water_readings is
  'The water sources a unit drew from at a fire, and whether each worked (for the CIAR water record).';
comment on column public.water_readings.worked is
  'Whether the source worked (v1.12.60). Null on a reading from before, which has level_pct.';
comment on column public.water_readings.level_pct is
  'How much water was left, in 5% steps: readings from before v1.12.60 only.';

-- ---------------------------------------------------------------------------
-- 2. Hydrants and fire tanks: Unverified until checked on site
-- ---------------------------------------------------------------------------
-- Functional is 'operational' and Non-functional is 'non_operational'; the
-- server reads a check for six months, then the source is Unverified again.
alter table public.underground_cisterns
  add column if not exists ground_truth_status public.hydrant_status,
  add column if not exists ground_truth_by     uuid references public.users (id) on delete set null,
  add column if not exists ground_truth_at     timestamptz,
  add column if not exists ground_truth_notes  text;

comment on column public.underground_cisterns.ground_truth_status is
  'What the last check on site found, as for a hydrant (v1.12.60). The status column is no longer read.';
comment on column public.hydrants.bfp_status is
  'What BFP''s own list says, on record only: since v1.12.60 every map shows what a check on site found.';

update public.hydrants
   set bfp_status = 'unknown'
 where bfp_status <> 'unknown';

-- ---------------------------------------------------------------------------
-- 3. Evacuation sites without a roof
-- ---------------------------------------------------------------------------
-- Every site until now is a covered court or a hall; open courts join them.
alter table public.evacuation_sites
  add column if not exists has_roof boolean not null default true;

comment on column public.evacuation_sites.has_roof is
  'False for an open court: every map marks it "No roof" (v1.12.60).';

-- ---------------------------------------------------------------------------
-- 4. Fire stations, police stations and hospitals
-- ---------------------------------------------------------------------------
create table if not exists public.facilities (
  id          uuid primary key default gen_random_uuid(),
  kind        text not null check (kind in ('fire_station', 'police_station', 'hospital')),
  name        text not null check (char_length(name) between 1 and 200),
  latitude    double precision not null check (latitude between -90 and 90),
  longitude   double precision not null check (longitude between -180 and 180),
  address     text,
  city        text not null default 'Metro Manila',
  source      text not null default 'manual',
  is_active   boolean not null default true,
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now()
);

comment on table public.facilities is
  'Metro Manila''s fire stations, police stations and hospitals, a map layer each (v1.12.60). Loaded from OpenStreetMap (ODbL) by scripts/load_metro_layers.py; an Admin edits them in Map settings.';
comment on column public.facilities.source is
  'Where the row came from ("openstreetmap:way/123"), so loading again updates it; manual for one an Admin added.';

create unique index if not exists facilities_source_key
  on public.facilities (source) where source <> 'manual';

drop trigger if exists facilities_set_updated_at on public.facilities;
create trigger facilities_set_updated_at
  before update on public.facilities
  for each row execute function public.set_updated_at();

-- Read and written only by the backend, which connects as the database owner.
alter table public.facilities enable row level security;

-- ---------------------------------------------------------------------------
-- 5. An estimate of fire risk for every barangay
-- ---------------------------------------------------------------------------
-- Beside public.fire_risk_barangays (Pasay's own list), which stays what it is.
create table if not exists public.fire_risk_estimates (
  pcode              text primary key references public.barangays (pcode) on delete cascade,
  high               boolean not null,
  people             integer not null check (people >= 0),
  people_per_hectare numeric(8, 1) not null check (people_per_hectare >= 0),
  station_m          integer not null check (station_m >= 0),
  estimated_on       date not null
);

comment on table public.fire_risk_estimates is
  'RepLiT''s estimate of which barangays are at high fire risk, from how crowded each is and how far its nearest fire station (v1.12.60; scripts/fire_risk.py, docs/data-sources.md). Never a BFP designation. Pasay''s barangays keep public.fire_risk_barangays.';
comment on column public.fire_risk_estimates.people is
  'The barangay''s population, PSA''s 2020 Census of Population and Housing.';
comment on column public.fire_risk_estimates.people_per_hectare is
  'People per hectare of the barangay, by PSA''s outline.';
comment on column public.fire_risk_estimates.station_m is
  'Metres in a straight line from the barangay''s middle to the nearest fire station.';

alter table public.fire_risk_estimates enable row level security;
