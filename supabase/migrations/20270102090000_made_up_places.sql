-- A report whose place came from a fake-GPS app says so (v1.12.75).
--
--   reports.place_mocked   an app on the phone made its position up
--
-- Additive and re-runnable; no data is changed or deleted. The server before
-- v1.12.75 keeps working on it.

alter table public.reports
  add column if not exists place_mocked boolean not null default false;

comment on column public.reports.place_mocked is
  'An app on the phone made its position up, by the phone''s own account (app v2.0.18).';
