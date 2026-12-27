-- Everything goes through the server (v1.12.68).
--
-- The app, the Admin console and the citizens' site ask the server, and the
-- server decides who may see and do what. It signs in as the tables' owner, and
-- reaches photos, videos, National IDs and certificates with its own service
-- key. Supabase's two API roles, anon and authenticated, have no part in that,
-- so they have no rights here: not on what there is, and not on what comes later.
-- Row security stays on for every table, without a policy for them.
--
-- A later migration that gives either role something fails
-- tests/test_everything_through_the_server.py.
--
-- No data is changed, every statement is re-runnable, and every server version
-- works on it. The policies go last: only they make a table wait, for a moment.

-- 1. What there is: tables, views, sequences and functions.
revoke all on all tables in schema public from public, anon, authenticated;
revoke all on all sequences in schema public from public, anon, authenticated;
revoke all on all routines in schema public from public, anon, authenticated;

-- 2. What comes later. PostgreSQL lets everybody run a new function, and takes
--    that back only for all schemas at once: said for one schema, it does nothing.
alter default privileges for role postgres in schema public
  revoke all on tables from anon, authenticated;
alter default privileges for role postgres in schema public
  revoke all on sequences from anon, authenticated;
alter default privileges for role postgres in schema public
  revoke all on functions from anon, authenticated;
alter default privileges for role postgres
  revoke all on functions from public;

do $$
declare
  r record;
  v_left text;
begin
  -- Rather give up, and run it again, than keep the live tables waiting.
  perform set_config('lock_timeout', '400ms', true);

  -- 3. The live feed is the server's own (app/realtime), so Supabase sends none.
  for r in
    select schemaname, tablename
      from pg_publication_tables
     where pubname = 'supabase_realtime' and schemaname = 'public'
  loop
    execute format('alter publication supabase_realtime drop table %I.%I',
                   r.schemaname, r.tablename);
  end loop;

  -- 4. Row security stays on; a table that came without it gets it.
  for r in
    select c.relname
      from pg_class c
     where c.relnamespace = 'public'::regnamespace
       and c.relkind in ('r', 'p')
       and not c.relrowsecurity
  loop
    execute format('alter table public.%I enable row level security', r.relname);
  end loop;

  -- 5. The policies for these roles, on tables and on files.
  for r in
    select schemaname, tablename, policyname
      from pg_policies
     where schemaname in ('public', 'storage')
       and roles && array['public', 'anon', 'authenticated']::name[]
  loop
    execute format('drop policy %I on %I.%I', r.policyname, r.schemaname, r.tablename);
  end loop;

  -- 6. Nothing is kept unless all of it holds.
  select string_agg(format('%s on %s', x.role, x.what), ', ')
    into v_left
    from (
      select a.role, c.oid::regclass::text as what
        from unnest(array['anon', 'authenticated']) as a(role)
        join pg_class c
          on c.relnamespace = 'public'::regnamespace
         and c.relkind in ('r', 'p', 'v', 'm', 'f', 'S')
         and case c.relkind
               when 'S' then has_sequence_privilege(a.role, c.oid, 'usage, select, update')
               else has_table_privilege(a.role, c.oid,
                      'select, insert, update, delete, truncate, references, trigger')
             end
      union all
      select a.role, p.oid::regprocedure::text
        from unnest(array['anon', 'authenticated']) as a(role)
        join pg_proc p
          on p.pronamespace = 'public'::regnamespace
         and has_function_privilege(a.role, p.oid, 'execute')
    ) x;
  if v_left is not null then
    raise exception 'rights are left: %', v_left;
  end if;
end;
$$;
