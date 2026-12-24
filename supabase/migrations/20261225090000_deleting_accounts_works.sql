-- Deleting an account works (v1.12.58, 25 Dec 2026).
--
-- audit_logs.actor_user_id was "references users on delete set null", and the
-- table refuses every UPDATE (audit_logs_no_update). The two cannot both hold:
-- deleting an account made Postgres blank its id on its own entries, the lock
-- refused, and the whole deletion was undone. So no account the log names could
-- be deleted, and asking for the deletion is itself an entry.
--
-- The log now keeps the id as a plain id. An entry is never rewritten, not even
-- by a deletion, and the lock stays exactly as it was. Once the account is gone
-- the id leads to no one: the profile, the sign-in and the email went with it.
-- entity_id was always kept this way.
--
-- Changes no row. Re-runnable. The server works with or without it.
alter table public.audit_logs drop constraint if exists audit_logs_actor_user_id_fkey;

comment on column public.audit_logs.actor_user_id is
  'Who acted: their account id at the time. No foreign key on purpose, because deleting an account '
  'must not rewrite an append-only log. An id with no users row is an account since deleted.';
