-- Testing organizations, and a central hub for testing (v1.12.66).
--
-- 27 Dec 2026: "now we need a testing accounts in production ... it is only for
-- testing accounts only not including the real users". Answered: one account for
-- every role, and testing Admins are kept apart first ("Yes, close it first").
--
-- users.is_practice (20261214090000) already keeps a testing citizen's fires and
-- a testing crew's alerts apart. An Admin looks after organizations, so those
-- carry the mark too, and there may be one central hub of each kind.
--
-- No data is deleted, and every statement is re-runnable. The server before
-- v1.12.66 keeps working on it, and that server on the database before.

alter table public.organizations
  add column if not exists is_practice boolean not null default false;

comment on column public.organizations.is_practice is
  'An organization for testing (v1.12.66): only testing accounts (users.is_practice) belong to it, and only testing Admins find it. Set by hand, or by a testing hub that accepts one.';
comment on column public.users.is_practice is
  'A testing account, or one for Google Play''s review (v1.12.54, v1.12.66): sees, and is alerted for, only testing fires, organizations and accounts. Set by hand, or by the testing Admin or Coordinator who makes the account.';

-- The ones there are: named so, or with testing accounts only.
update public.organizations o
   set is_practice = true
 where not o.is_practice
   and (
     o.name ~ '^Testing '
     or (
       exists (select 1 from public.users u where u.primary_org_id = o.id and u.is_practice)
       and not exists (
         select 1 from public.users u where u.primary_org_id = o.id and not u.is_practice
       )
     )
   );

-- One central hub (20261023180000) becomes one for real and one for testing.
create unique index if not exists organizations_one_central_hub_per_kind_idx
  on public.organizations (is_practice) where is_central_hub;
drop index if exists public.organizations_one_central_hub_idx;
