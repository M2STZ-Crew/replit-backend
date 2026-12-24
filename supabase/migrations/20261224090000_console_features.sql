-- The console redesign's new features (v1.12.57, 24 Dec 2026): requests between
-- organizations (Figma ADM-41 to 44), organizations away from the console
-- (ADM-71, 72), the Post-Incident Report's scene profile (COO-13, ADM-62 Part
-- II) and the report reference (ADM-62 "IR-2026-00142").
--
-- Only adds: no existing column, row or table is changed or deleted, apart from
-- the reference given to incidents that already have a report. Every statement
-- is re-runnable.

-- ---------------------------------------------------------------------------
-- 1. Requests from one organization's Admin to another's
-- ---------------------------------------------------------------------------
-- An on-scene request (v1.12.56) goes to the sender's own Admins:
-- to_organization_id is null. A request between organizations names the one
-- asked, and may pass on the on-scene request it came from.
alter table public.field_requests
  add column if not exists to_organization_id uuid
    references public.organizations (id) on delete cascade,
  add column if not exists passes_on uuid
    references public.field_requests (id) on delete set null,
  add column if not exists answer_note text;

comment on column public.field_requests.to_organization_id is
  'The organization asked, when one organization''s Admin asks another (v1.12.57); null for an on-scene request to the sender''s own Admins.';
comment on column public.field_requests.passes_on is
  'The on-scene request this one passes on to another organization (v1.12.57).';
comment on column public.field_requests.answer_note is
  'What the answer said: "water tender dispatched", or why it was declined (v1.12.57).';

alter table public.field_requests
  drop constraint if exists field_requests_status_check;
alter table public.field_requests
  add constraint field_requests_status_check
    check (status in ('sent', 'acknowledged', 'accepted', 'declined', 'done', 'cancelled'));

alter table public.field_requests
  drop constraint if exists field_requests_answer_note_length;
alter table public.field_requests
  add constraint field_requests_answer_note_length
    check (answer_note is null or char_length(btrim(answer_note)) between 1 and 500);

alter table public.field_requests
  drop constraint if exists field_requests_another_organization;
alter table public.field_requests
  add constraint field_requests_another_organization
    check (to_organization_id is null or to_organization_id <> organization_id);

alter table public.field_requests
  drop constraint if exists field_requests_passes_on_to_someone;
alter table public.field_requests
  add constraint field_requests_passes_on_to_someone
    check (passes_on is null or to_organization_id is not null);

create index if not exists field_requests_to_org_idx
  on public.field_requests (to_organization_id, created_at desc)
  where to_organization_id is not null;
create index if not exists field_requests_passes_on_idx
  on public.field_requests (passes_on)
  where passes_on is not null;

-- ---------------------------------------------------------------------------
-- 2. Away from the console
-- ---------------------------------------------------------------------------
-- Set and cleared only by the organization's own Admin (Settings,
-- Availability). It greys the organization out for other Admins and blocks
-- nothing: requests still reach it and its Coordinators still acknowledge.
alter table public.organizations
  add column if not exists away_since timestamptz,
  add column if not exists away_by uuid references public.users (id) on delete set null;

comment on column public.organizations.away_since is
  'Since when the organization''s Admin is away from the console (AFK, v1.12.57); null while available.';

-- ---------------------------------------------------------------------------
-- 3. The Post-Incident Report's scene profile
-- ---------------------------------------------------------------------------
-- What the team saw, the water it used and the backup that arrived. Empty on
-- reports filed before v1.12.57 and by older apps.
alter table public.post_incident_reports
  add column if not exists smoke_colours text[] not null default '{}'::text[],
  add column if not exists scene_signs text[] not null default '{}'::text[],
  add column if not exists water_used jsonb not null default '[]'::jsonb,
  add column if not exists backup_arrived jsonb not null default '[]'::jsonb;

comment on column public.post_incident_reports.smoke_colours is
  'Smoke seen: thick_black (petrochemicals suspected), grey_white (wood or paper), other (v1.12.57).';
comment on column public.post_incident_reports.scene_signs is
  'Sound and visual signs: lpg_explosion, electrical_arcing, other (v1.12.57).';
comment on column public.post_incident_reports.water_used is
  'Water sources used: [{source_type, source_id, name, before_pct, after_pct, recorded_by, recorded_at}] (v1.12.57).';
comment on column public.post_incident_reports.backup_arrived is
  'Other organizations that arrived: [{organization_id, name, agency, units}] (v1.12.57).';

alter table public.post_incident_reports
  drop constraint if exists post_incident_reports_scene_profile;
alter table public.post_incident_reports
  add constraint post_incident_reports_scene_profile check (
    smoke_colours <@ array['thick_black', 'grey_white', 'other']::text[]
    and scene_signs <@ array['lpg_explosion', 'electrical_arcing', 'other']::text[]
    and jsonb_typeof(water_used) = 'array'
    and jsonb_typeof(backup_arrived) = 'array'
  );

-- ---------------------------------------------------------------------------
-- 4. The report reference
-- ---------------------------------------------------------------------------
-- What people quote about an incident's reports: IR-2026-00142. Given when the
-- first Post-Incident Report is filed, numbered through the year the fire was
-- reported in (Philippine time). Practice fires count on their own, so they
-- leave no gaps in the real numbers.
alter table public.areas
  add column if not exists report_ref text;

comment on column public.areas.report_ref is
  'The reference of the incident''s reports and CIAR, e.g. IR-2026-00142 (v1.12.57); null until a Post-Incident Report is filed.';

create unique index if not exists areas_report_ref_idx
  on public.areas (report_ref) where report_ref is not null;

create table if not exists public.report_ref_counters (
  series text not null check (series in ('IR', 'PRACTICE')),
  year   integer not null,
  last   integer not null default 0,
  primary key (series, year)
);

comment on table public.report_ref_counters is
  'The last report reference given in each year (v1.12.57).';

-- Read and written only by the backend, which connects as the database owner.
alter table public.report_ref_counters enable row level security;

create or replace function public.next_report_ref(p_practice boolean, p_at timestamptz)
returns text
language plpgsql
set search_path = ''
as $$
declare
  v_series text := case when p_practice then 'PRACTICE' else 'IR' end;
  v_year integer := extract(year from (p_at at time zone 'Asia/Manila'))::integer;
  v_last integer;
begin
  insert into public.report_ref_counters as c (series, year, last)
  values (v_series, v_year, 1)
  on conflict (series, year) do update set last = c.last + 1
  returning c.last into v_last;
  return v_series || '-' || v_year::text || '-' || lpad(v_last::text, 5, '0');
end;
$$;

comment on function public.next_report_ref(boolean, timestamptz) is
  'Takes the next report reference of the year a fire was reported in (v1.12.57).';

create or replace function public.stamp_report_ref()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  update public.areas a
     set report_ref = public.next_report_ref(a.is_practice, a.reported_at)
   where a.id = new.area_id and a.report_ref is null;
  return new;
end;
$$;

comment on function public.stamp_report_ref() is
  'Gives an incident its report reference when its first Post-Incident Report is filed (v1.12.57).';

-- Nobody calls these through the public API.
revoke all on function public.next_report_ref(boolean, timestamptz)
  from public, anon, authenticated;
revoke all on function public.stamp_report_ref() from public, anon, authenticated;

drop trigger if exists stamp_report_ref on public.post_incident_reports;
create trigger stamp_report_ref
  after insert on public.post_incident_reports
  for each row execute function public.stamp_report_ref();

-- Incidents that already have a report, in the order their first was filed.
-- Numbering them is no news about the fire, so their updated_at stays as it is.
do $$
declare
  r record;
begin
  alter table public.areas disable trigger set_areas_updated_at;
  for r in
    select a.id, a.is_practice, a.reported_at
      from public.areas a
      join (
        select area_id, min(submitted_at) as first_filed
          from public.post_incident_reports
         group by area_id
      ) p on p.area_id = a.id
     where a.report_ref is null
     order by p.first_filed, a.reported_at
  loop
    update public.areas
       set report_ref = public.next_report_ref(r.is_practice, r.reported_at)
     where id = r.id;
  end loop;
  alter table public.areas enable trigger set_areas_updated_at;
end;
$$;
