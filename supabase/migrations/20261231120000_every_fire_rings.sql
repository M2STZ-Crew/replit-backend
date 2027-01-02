-- Every fire rings its stations, and says how many it reached (v1.12.74).
--
-- A step of an alarm was written down and then rung, so one that stumbled in
-- between counted as rung. It is now confirmed once the phones have it, and
-- rung again until then (app/services/alert_reach.py, incident_notify.py).
--
--   area_alerts.sent_at, tried_at, tries   when a step went out, and its tries
--   area_alerts.reached                    how many phones and consoles took it
--   device_tokens.alerts_on                whether the phone lets RepLiT alert
--   reports.unanswered_told_at             its reporter was told to call 911
--   reports.written_at                     when one that waited was written
--   reports.place_by_hand                  its place was set on the map
--
-- Additive and re-runnable; no data is deleted. The server before v1.12.74
-- keeps working on it: what it writes counts as sent, as it did.

alter table public.area_alerts
  add column if not exists sent_at timestamptz default now(),
  add column if not exists tried_at timestamptz,
  add column if not exists tries smallint not null default 1,
  add column if not exists reached integer;

comment on column public.area_alerts.sent_at is
  'When the phones had it (v1.12.74). Null: written down, and not sent yet; it is rung again.';
comment on column public.area_alerts.reached is
  'How many phones and open consoles took it. Null: not known (a server before v1.12.74).';

-- The clock looks for the ones not sent, every 20 seconds.
create index if not exists area_alerts_unsent_idx
  on public.area_alerts (alerted_at) where sent_at is null;

alter table public.device_tokens add column if not exists alerts_on boolean;

comment on column public.device_tokens.alerts_on is
  'Whether the phone''s settings let RepLiT alert (app v2.0.17). Null: the app does not say.';

alter table public.reports add column if not exists unanswered_told_at timestamptz;

comment on column public.reports.unanswered_told_at is
  'When its reporter was told that no station answered or could be reached (v1.12.74): once a report.';

alter table public.reports
  add column if not exists written_at timestamptz,
  add column if not exists place_by_hand boolean not null default false;

comment on column public.reports.written_at is
  'When it was written, if it waited on the phone for a signal (app v2.0.17). Null: it was sent at once.';
comment on column public.reports.place_by_hand is
  'Its reporter put the place on the map: the phone could not or may not say it (app v2.0.17).';
