-- A fire closes even if one of its teams never sends its report (v1.12.74).
--
-- Every team that went owes a Post-Incident Report, and the CIAR waited for the
-- last of them for good. A row here says that a team no longer owes one, and why:
-- the central hub's Admin said so, its organization is suspended or revoked, or a
-- week has passed since the fire was out. The CIAR names it ("No report from ...").
-- The rules are in app/services/pir_queue.py.
--
-- Additive and re-runnable; no data is deleted. The server before v1.12.74 keeps
-- working on it.

create table if not exists public.report_releases (
  area_id     uuid not null references public.areas (id) on delete cascade,
  -- As in post_incident_reports: an organization, or a captain who has none. The
  -- fire itself where no fire team went.
  team_id     uuid not null,
  cause       text not null check (cause in ('hub', 'suspended', 'overdue')),
  reason      text check (char_length(reason) <= 500),
  released_by uuid references public.users (id) on delete set null,
  released_at timestamptz not null default now(),
  primary key (area_id, team_id),
  -- Whoever lets a team off says why.
  constraint report_releases_hub_says_why check (cause <> 'hub' or reason is not null)
);

comment on table public.report_releases is
  'Teams that no longer owe a fire''s Post-Incident Report, and why (v1.12.74). Its CIAR is written without theirs.';

-- Only the server reads and writes it.
alter table public.report_releases enable row level security;

-- 'closed' needed a report. Now a team let off will do as well.
create or replace function public.enforce_close_requires_report()
returns trigger
language plpgsql
set search_path to ''
as $$
begin
  if new.status = 'closed' and new.status is distinct from old.status then
    if not exists (
      select 1 from public.post_incident_reports p where p.area_id = new.id
    ) and not exists (
      select 1 from public.report_releases r where r.area_id = new.id
    ) then
      raise exception
        'an incident cannot be closed until its Post-Incident Report is filed (Section 2.5)'
        using errcode = 'check_violation';
    end if;
  end if;
  return new;
end;
$$;
