-- A fire alerts its own city's stations first (v1.12.69).
--
-- 27 Dec 2026: RepLiT grows from Pasay to all 17 cities, and a new fire rang
-- every station of the asked agencies, wherever in Metro Manila. Answered: its
-- own city and any city whose border is less than 1 km away first; the
-- neighbouring cities when help is needed; the others see it without a sound; a
-- station without a city, and the central hub, hear every fire as before.
-- The rules are in app/services/alert_reach.py; this gives them:
--
--   organizations.city        where a station stands
--   area_alerts               which cities a fire alerted, when and why
--   coordinator_pings.reach   at which of its steps a coordinator was alerted
--
-- Additive and re-runnable; no data is deleted. The server before v1.12.69
-- keeps working on it, and that server on the database before.

-- 1. The city, by the names public.barangays has for the 17 ----------------------

alter table public.organizations add column if not exists city text;

alter table public.organizations drop constraint if exists organizations_city_check;
alter table public.organizations add constraint organizations_city_check check (
  city is null or city in (
    'Caloocan', 'Las Piñas', 'Makati', 'Malabon', 'Mandaluyong', 'Manila',
    'Marikina', 'Muntinlupa', 'Navotas', 'Parañaque', 'Pasay', 'Pasig',
    'Pateros', 'Quezon City', 'San Juan', 'Taguig', 'Valenzuela'
  )
);

comment on column public.organizations.city is
  'The city of Metro Manila the organization stands in (v1.12.69): it is alerted first to the fires of that city. Null: to every fire, as before. Given on the application to join, or set in the Admin console.';

-- 2. The organizations there are, where their name or address names one city ----

with places (city, pattern) as (
  values
    ('Caloocan', 'caloocan'), ('Las Piñas', 'las\s+pi(ñ|n)as'), ('Makati', 'makati'),
    ('Malabon', 'malabon'), ('Mandaluyong', 'mandaluyong'), ('Manila', 'manila'),
    ('Marikina', 'marikina'), ('Muntinlupa', 'muntinlupa'), ('Navotas', 'navotas'),
    ('Parañaque', 'para(ñ|n)aque'), ('Pasay', 'pasay'), ('Pasig', 'pasig'),
    ('Pateros', 'pateros'), ('Quezon City', 'quezon\s+city'), ('San Juan', 'san\s+juan'),
    ('Taguig', 'taguig'), ('Valenzuela', 'valenzuela')
),
named as (
  select o.id, min(p.city) as city
    from public.organizations o
    join places p
      -- "Metro Manila" names the region, not the City of Manila.
      on regexp_replace(concat_ws(' ', o.name, o.address), 'metro\s+manila', ' ', 'gi')
         ~* ('\m' || p.pattern || '\M')
   where o.city is null
   group by o.id
  having count(*) = 1
)
update public.organizations o
   set city = named.city
  from named
 where named.id = o.id;

-- 3. What a fire has alerted -----------------------------------------------------

create table if not exists public.area_alerts (
  area_id    uuid not null references public.areas (id) on delete cascade,
  agency     public.agency_type not null,
  -- 1 its own city and those close to it, 2 the neighbouring cities, 3 everyone.
  reach      smallint not null check (reach between 1 and 3),
  -- The cities it alerted then that have a station; null: all of Metro Manila.
  cities     text[],
  reason     text not null check (reason in (
               'new', 'no_place', 'unacknowledged', 'nobody_going',
               'alarm', 'more_units', 'backup')),
  alerted_at timestamptz not null default now(),
  -- One row a step: whoever adds it sends the alert, so it goes out once.
  primary key (area_id, agency, reach)
);

comment on table public.area_alerts is
  'Which cities'' stations a fire has alerted, step by step (v1.12.69). A fire without a row alerted everyone.';

-- The worker looks for the fires of the last hour.
create index if not exists area_alerts_first_idx
  on public.area_alerts (alerted_at) where reach = 1;

-- Only the server reads and writes it.
alter table public.area_alerts enable row level security;
revoke all on public.area_alerts from anon, authenticated;

-- 4. Reminders of the coordinators alerted later -----------------------------------

alter table public.coordinator_pings
  add column if not exists reach smallint not null default 1;

comment on column public.coordinator_pings.reach is
  'The step of area_alerts that alerted them (v1.12.69). For a later one, an acknowledgement from before it does not stop the reminders.';
