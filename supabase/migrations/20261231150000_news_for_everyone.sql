-- =============================================================================
-- RepLiT :: one entry for everybody, and Google's lists of phones (v1.12.74)
-- =============================================================================
-- Every citizen is told of every verified fire, and each had an entry of their own
-- in public.notifications. With 100,000 citizens one fire took 62 MB, and after
-- seven the database was full. Such news is one entry now, in every citizen's list
-- (app/services/citizen_news.py), and one message to Google, which passes it on
-- (app/services/citizen_phones.py).
--
-- Additive and re-runnable; it deletes nothing. The server before v1.12.74 keeps
-- working on it. Old entries are deleted by the server (app/services/clean_up.py).

create table if not exists public.citizen_news (
  id          uuid primary key default gen_random_uuid(),
  area_id     uuid not null references public.areas (id) on delete cascade,
  is_practice boolean not null default false,
  type        text not null,
  title_en    text not null,
  body_en     text not null,
  title_tl    text not null,
  body_tl     text not null,
  data        jsonb not null default '{}'::jsonb,
  created_at  timestamptz not null default now()
);
comment on table public.citizen_news is
  'News for every citizen: one entry, in the alert list of each (v1.12.74).';

create index if not exists citizen_news_newest_idx
  on public.citizen_news (is_practice, created_at desc);
create index if not exists citizen_news_area_idx on public.citizen_news (area_id);
-- That a fire is verified is news once.
create unique index if not exists citizen_news_verified_once_idx
  on public.citizen_news (area_id) where type = 'fire_verified';

-- Only for the few who did something with an entry, or whom it is not for.
create table if not exists public.citizen_news_marks (
  news_id uuid not null references public.citizen_news (id) on delete cascade,
  user_id uuid not null references public.users (id) on delete cascade,
  mark    text not null check (mark in ('read', 'not_theirs')),
  primary key (news_id, user_id)
);
comment on table public.citizen_news_marks is
  'read: opened. not_theirs: they reported that fire or were asked about it, and are told otherwise (v1.12.74).';

alter table public.users add column if not exists news_read_until timestamptz;
comment on column public.users.news_read_until is
  '"Mark all read" for public.citizen_news (v1.12.74).';

-- Which of Google's lists ("topics") a phone is in; null: none.
alter table public.device_tokens add column if not exists topic text;
comment on column public.device_tokens.topic is
  'The Firebase topic this phone is in, kept right by app/services/citizen_phones.py (v1.12.74).';

-- A phone that is signed out, or whose account is deleted, loses its row in
-- device_tokens, and Google would go on telling it. It waits here until it is off
-- Google's list too.
create table if not exists public.topic_leavers (
  fcm_token text primary key,
  topic     text not null,
  left_at   timestamptz not null default now()
);
comment on table public.topic_leavers is
  'Phones that are gone and still have to leave their Firebase topic (v1.12.74).';

create or replace function public.remember_topic_leaver()
returns trigger
language plpgsql
security definer
set search_path to ''
as $$
begin
  insert into public.topic_leavers (fcm_token, topic)
  values (old.fcm_token, old.topic)
  on conflict (fcm_token) do update set topic = excluded.topic, left_at = now();
  return null;
end;
$$;
revoke all on function public.remember_topic_leaver() from public;

create or replace trigger remember_topic_leaver
  after delete on public.device_tokens
  for each row when (old.topic is not null)
  execute function public.remember_topic_leaver();

-- Only the server reads and writes these.
alter table public.citizen_news enable row level security;
alter table public.citizen_news_marks enable row level security;
alter table public.topic_leavers enable row level security;
