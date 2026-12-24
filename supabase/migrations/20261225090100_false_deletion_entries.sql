-- The audit log's false "Deleted an account" entries (v1.12.58, 25 Dec 2026).
--
-- From 20 Nov 2026 the hourly job wrote "account.deleted" before it tried, and
-- every try then failed (20261225090000). One resident's account was recorded as
-- deleted every hour while it was still there, until those entries were nearly
-- all of the newest 500 that the console's Audit log page shows.
--
-- An entry is false here when the account it says was deleted still exists, so
-- this runs before the first account really goes. The entries are moved, not
-- destroyed: each is kept as it was in backup_20261225.false_deletion_entries,
-- and the log gains one entry that says so. Its lock on deletions is off only
-- for that one statement. Re-runnable: a second run finds none.
create schema if not exists backup_20261225;

create table if not exists backup_20261225.false_deletion_entries
  (like public.audit_logs including defaults);

comment on table backup_20261225.false_deletion_entries is
  'audit_logs entries that said an account was deleted when it was not (20 Nov to 25 Dec 2026).';

do $$
declare
  v_moved integer;
begin
  insert into backup_20261225.false_deletion_entries
  select l.*
    from public.audit_logs l
   where l.action = 'account.deleted'
     and exists (select 1 from public.users u where u.id = l.entity_id);
  get diagnostics v_moved = row_count;
  if v_moved = 0 then
    return;
  end if;

  alter table public.audit_logs disable trigger audit_logs_no_delete;
  delete from public.audit_logs l
   using backup_20261225.false_deletion_entries f
   where l.id = f.id;
  alter table public.audit_logs enable trigger audit_logs_no_delete;

  insert into public.audit_logs (action, entity_type, metadata)
  select 'audit.false_entries_removed',
         'audit_log',
         jsonb_build_object(
           'entries', v_moved,
           'notes', format(
             '%s entries from %s to %s said an account was deleted when it was not: '
             'they were written before each try, and every try failed. A copy is kept.',
             v_moved,
             to_char(min(f.created_at) at time zone 'Asia/Manila', 'FMDD FMMonth YYYY'),
             to_char(max(f.created_at) at time zone 'Asia/Manila', 'FMDD FMMonth YYYY')))
    from backup_20261225.false_deletion_entries f;
end;
$$;
