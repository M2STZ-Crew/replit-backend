-- Field operations for the staff redesign (v1.12.56, 17 Dec 2026): declined
-- on scene, each unit's own arrival, on-scene requests and water readings
-- (PRD v13 §4.5.3, §4.7; Figma RES-07, RES-12, RES-15 to RES-18, COO-20).
--
-- Needs 20261217090000_declined_status.sql first ('declined' must exist).
-- Nothing existing is changed or deleted; every statement is re-runnable.

-- ---------------------------------------------------------------------------
-- 1. Declined on scene
-- ---------------------------------------------------------------------------
alter table public.areas
  add column if not exists declined_at timestamptz;

comment on column public.areas.declined_at is
  'When a unit on scene closed the incident as Declined (no fire found).';

alter table public.areas
  drop constraint if exists areas_ts_declined_after_reported;
alter table public.areas
  add constraint areas_ts_declined_after_reported
    check (declined_at is null or declined_at >= reported_at);

-- One ending only: fire out, rejected, merged or declined.
alter table public.areas
  drop constraint if exists areas_terminal_exclusive;
alter table public.areas
  add constraint areas_terminal_exclusive
    check (num_nonnulls(resolved_at, rejected_at, merged_at, declined_at) <= 1);

-- The active feed leaves declined incidents out, mirroring OFF_FEED_STATUSES
-- in app/services/incident.py.
drop index if exists public.areas_active_idx;
create index areas_active_idx on public.areas (reported_at)
  where status <> all (array[
    'fire_out'::public.area_status,
    'post_incident_report'::public.area_status,
    'closed'::public.area_status,
    'rejected'::public.area_status,
    'merged'::public.area_status,
    'declined'::public.area_status
  ]);

create or replace function public.stamp_area_lifecycle()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  if tg_op = 'UPDATE' and new.status is distinct from old.status then
    case new.status
      when 'verified'   then new.verified_at := coalesce(new.verified_at, now());
      when 'en_route'   then new.en_route_at := coalesce(new.en_route_at, now());
      when 'arrived'    then new.arrived_at  := coalesce(new.arrived_at, now());
      -- resolved_at keeps its column name; the status it records is fire_out.
      when 'fire_out'   then new.resolved_at := coalesce(new.resolved_at, now());
      when 'post_incident_report'
                        then new.post_incident_report_at :=
                               coalesce(new.post_incident_report_at, now());
      when 'closed'     then new.closed_at   := coalesce(new.closed_at, now());
      when 'rejected'   then new.rejected_at := coalesce(new.rejected_at, now());
      when 'merged'     then new.merged_at   := coalesce(new.merged_at, now());
      when 'declined'   then new.declined_at := coalesce(new.declined_at, now());
      else null;
    end case;
  end if;
  return new;
end;
$$;

comment on function public.stamp_area_lifecycle() is
  'Auto-stamps the matching lifecycle timestamp when areas.status changes (v11 Section 2.5; declined v1.12.56).';

-- The decline report: what the unit found instead of a fire. It stays when the
-- account that wrote it is deleted; the audit log keeps the same words.
create table if not exists public.decline_reports (
  area_id         uuid primary key references public.areas (id) on delete cascade,
  declined_by     uuid references public.users (id) on delete set null,
  organization_id uuid references public.organizations (id) on delete set null,
  category        text not null
                  check (category in ('prank', 'already_extinguished', 'wrong_address', 'other')),
  narrative       text not null
                  check (char_length(btrim(narrative)) between 3 and 1000),
  -- Storage path in the incident-photos bucket, when a photo was attached.
  photo_path      text,
  created_at      timestamptz not null default now()
);

comment on table public.decline_reports is
  'Declined on scene (Figma RES-15): the category and what the unit found instead of a fire. Every organisation that saw the incident can read it.';

-- Read and written only by the backend, which connects as the database owner.
alter table public.decline_reports enable row level security;

-- ---------------------------------------------------------------------------
-- 2. Each unit's own arrival (the Runs tab, RES-12)
-- ---------------------------------------------------------------------------
-- areas.arrived_at is the first unit's arrival. A unit that arrives later, or
-- whose arrival the GPS noticed, gets its own time here.
alter table public.dispatch_logs
  add column if not exists arrived_at timestamptz;

comment on column public.dispatch_logs.arrived_at is
  'When this unit arrived on scene (its button or its GPS); null if it never did.';

-- Runs reads one responder's dispatches, newest first. Its own name:
-- dispatch_logs_responder_idx (responder_id) exists since June 2026, so
-- "if not exists" under that name would skip this one.
create index if not exists dispatch_logs_responder_time_idx
  on public.dispatch_logs (responder_id, dispatched_at desc);

-- ---------------------------------------------------------------------------
-- 3. On-scene requests (RES-18, COO-20)
-- ---------------------------------------------------------------------------
-- A unit on scene asks its own organisation's Admin for water, equipment or
-- backup from another agency. Alarm escalation keeps its own table
-- (alarm_requests): BFP decides the level.
create table if not exists public.field_requests (
  id              uuid primary key default gen_random_uuid(),
  area_id         uuid not null references public.areas (id) on delete cascade,
  kind            text not null check (kind in ('water', 'equipment', 'backup')),
  -- Need water: the estimate as typed ("2,000 litres").
  amount          text check (amount is null or char_length(amount) between 1 and 80),
  -- Need equipment: what is needed, in the sender's words.
  equipment       text check (equipment is null or char_length(equipment) between 1 and 500),
  -- Need backup: whose Admins the sender's Admin should ask.
  backup_agency   public.agency_type,
  urgency         text not null check (urgency in ('low', 'medium', 'high')),
  requested_by    uuid references public.users (id) on delete set null,
  -- The sender's organisation: its Admins answer.
  organization_id uuid not null references public.organizations (id) on delete cascade,
  status          text not null default 'sent'
                  check (status in ('sent', 'acknowledged', 'done', 'cancelled')),
  answered_by     uuid references public.users (id) on delete set null,
  answered_at     timestamptz,
  created_at      timestamptz not null default now(),
  constraint field_requests_shape check (
    (kind = 'water' and amount is not null and equipment is null and backup_agency is null)
    or (kind = 'equipment' and equipment is not null and amount is null and backup_agency is null)
    or (kind = 'backup' and backup_agency is not null and amount is null and equipment is null)
  ),
  constraint field_requests_answer_has_time
    check (answered_by is null or answered_at is not null)
);

comment on table public.field_requests is
  'On-scene requests (PRD v13 §4.7): water, equipment or backup, sent by a Coordinator or Responder on scene to their own organisation''s Admins.';

create index if not exists field_requests_area_idx
  on public.field_requests (area_id, created_at desc);
create index if not exists field_requests_org_idx
  on public.field_requests (organization_id, created_at desc);

-- Read and written only by the backend, which connects as the database owner.
alter table public.field_requests enable row level security;

-- ---------------------------------------------------------------------------
-- 4. Water readings (RES-11 "Used a hydrant?")
-- ---------------------------------------------------------------------------
-- After drawing water, a unit says how much is left, in 5% steps. The CIAR's
-- water record reads these.
create table if not exists public.water_readings (
  id              uuid primary key default gen_random_uuid(),
  area_id         uuid not null references public.areas (id) on delete cascade,
  source_type     text not null check (source_type in ('hydrant', 'cistern', 'body_of_water')),
  source_id       uuid not null,
  level_pct       smallint not null
                  check (level_pct between 0 and 100 and level_pct % 5 = 0),
  note            text check (note is null or char_length(note) <= 300),
  recorded_by     uuid references public.users (id) on delete set null,
  organization_id uuid references public.organizations (id) on delete set null,
  created_at      timestamptz not null default now()
);

comment on table public.water_readings is
  'How much water was left at a source after a unit drew from it, in 5% steps (for the CIAR water record).';

create index if not exists water_readings_area_idx
  on public.water_readings (area_id, created_at desc);

-- Read and written only by the backend, which connects as the database owner.
alter table public.water_readings enable row level security;
