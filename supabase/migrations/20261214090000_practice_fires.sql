-- Practice fires (14 December 2026, backend v1.12.54).
--
-- Google Play reviews RepLiT's location in the background and the
-- responders' location foreground service from short videos and its own
-- test accounts. Answered "Practice fires": accounts marked as practice see
-- only each other's fires, so the videos and Google's reviewers never reach
-- a real resident, coordinator or responder, and real people never see a
-- practice fire.
--
-- users.is_practice marks the account; areas.is_practice marks a fire made
-- from a practice account's report. Nothing else changes: both default to
-- false, so every existing account and fire stays real, and the server
-- before v1.12.54 ignores both. Apply before deploying v1.12.54.
-- Re-runnable.

alter table public.users
  add column if not exists is_practice boolean not null default false;

alter table public.areas
  add column if not exists is_practice boolean not null default false;

comment on column public.users.is_practice is
  'Practice account (Google Play review and its videos): sees and is alerted only for practice fires. Set by hand, never by the API.';

comment on column public.areas.is_practice is
  'A practice fire, made from a practice account''s report: seen and alerted only among practice accounts.';

-- Practice fires are few; the index keeps them cheap to find and costs
-- nothing for real ones.
create index if not exists areas_is_practice_idx
  on public.areas (id) where is_practice;
