"""Everything goes through the server (v1.12.68).

The app, the Admin console and the citizens' site ask the server, and the server
decides who may see and do what. Supabase's two API roles, ``anon`` and
``authenticated``, have no rights in the database, now or later.

The tests have no database, so these read the migrations: the one that settled it
keeps settling it, every table has row security, and no later migration gives
either role something back.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

MIGRATIONS = Path(__file__).resolve().parents[1] / "supabase" / "migrations"
SETTLED = MIGRATIONS / "20261227180000_everything_through_the_server.sql"

# A string is kept, so that SQL put together in one is read too.
_STRING_OR_COMMENT = re.compile(r"('(?:[^']|'')*')|--[^\n]*|/\*.*?\*/", re.S)
_TABLE = r'((?:"?\w+"?\s*\.\s*)?"?\w+"?)'
_NEW_TABLE = re.compile(rf"\bcreate (?:unlogged )?table (?:if not exists )?{_TABLE}")
_ROW_SECURITY = re.compile(
    rf"\balter table (?:if exists )?(?:only )?{_TABLE} enable row level security\b"
)

# What a migration may not say once everything goes through the server.
_OPENS = {
    "names an API role": r"\b(?:anon|authenticated)\b",
    "gives everybody a right": r'\bgrant\b[^;]*\bto (?:[\w"]+, ?)*"?public\b(?!"?\s*\.)',
    "makes a row policy": r"\b(?:create|alter) policy\b",
    "turns row security off": r"\bdisable row level security\b",
    "sends tables to Supabase's live feed": (
        r"\bcreate publication\b|\balter publication\b[^;]*\b(?:add|set) ?(?:table|\()"
        r"|\balter publication\b[^;]*\badd tables\b"
    ),
}
# These may name the roles: they take rights away, or only describe something.
_HARMLESS = re.compile(r"\brevoke\b[^;]*;|\bcomment on\b[^;]*;")


def _statements(text: str) -> str:
    """SQL without its comments, in lower case and on one line."""
    kept = _STRING_OR_COMMENT.sub(lambda m: m.group(1) or " ", text)
    return " ".join(kept.split()).lower()


def _tables(pattern: re.Pattern[str], sql: str) -> set[str]:
    """The public tables a pattern finds; another schema's are not Supabase's to show."""
    names = {re.sub(r'["\s]', "", name) for name in pattern.findall(sql)}
    return {n.removeprefix("public.") for n in names if "." not in n or n.startswith("public.")}


def _opened_by(text: str) -> list[str]:
    """What this migration would give back to Supabase's API roles; empty when nothing."""
    sql = _statements(text)
    said = _HARMLESS.sub(" ", sql)
    found = [what for what, pattern in _OPENS.items() if re.search(pattern, said)]
    if _tables(_NEW_TABLE, sql) - _tables(_ROW_SECURITY, sql):
        found.append("makes a table without row security")
    return found


def test_no_later_migration_gives_the_api_roles_anything() -> None:
    later = [p for p in sorted(MIGRATIONS.glob("*.sql")) if p.name > SETTLED.name]
    opened = {p.name: what for p in later if (what := _opened_by(p.read_text("utf-8")))}
    assert not opened, (
        f"{opened}: the app and the console ask the server, so nothing is granted to "
        f"Supabase's API roles. See {SETTLED.name}."
    )


def test_every_table_has_row_security() -> None:
    sql = " ".join(_statements(p.read_text("utf-8")) for p in sorted(MIGRATIONS.glob("*.sql")))
    made = _tables(_NEW_TABLE, sql)
    assert len(made) > 40, "the tables were not found"
    assert not made - _tables(_ROW_SECURITY, sql)


@pytest.mark.parametrize(
    "statement",
    [
        # What there is ...
        "revoke all on all tables in schema public from public, anon, authenticated;",
        "revoke all on all sequences in schema public from public, anon, authenticated;",
        "revoke all on all routines in schema public from public, anon, authenticated;",
        # ... and what comes later. Everybody's right to run a new function goes only
        # when no schema is named.
        "alter default privileges for role postgres in schema public "
        "revoke all on tables from anon, authenticated;",
        "alter default privileges for role postgres in schema public "
        "revoke all on sequences from anon, authenticated;",
        "alter default privileges for role postgres in schema public "
        "revoke all on functions from anon, authenticated;",
        "alter default privileges for role postgres revoke all on functions from public;",
        # The policies on tables and files, whoever made them, and the live feed.
        "where schemaname in ('public', 'storage') "
        "and roles && array['public', 'anon', 'authenticated']::name[] loop "
        "execute format('drop policy %i on %i.%i', r.policyname, r.schemaname, r.tablename);",
        "execute format('alter publication supabase_realtime drop table %i.%i',",
        "execute format('alter table public.%i enable row level security', r.relname);",
        # Nothing is kept unless it holds.
        "if v_left is not null then raise exception",
    ],
)
def test_the_migration_that_settled_it_still_says(statement: str) -> None:
    assert statement in _statements(SETTLED.read_text("utf-8"))


def test_the_servers_own_way_in_is_left_alone() -> None:
    """The tables' owner, and the service key that opens photos and certificates."""
    sql = _statements(SETTLED.read_text("utf-8"))
    assert "service_role" not in sql
    assert not re.search(r"\bfrom [^;]*\bpostgres\b", sql)
    assert "force row level security" not in sql, "it would bind the tables' owner too"


# --------------------------------------------------------------------------- #
# The reader itself: what it stops, and what it lets through
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "sql",
    [
        "grant select on public.reports to authenticated;",
        'GRANT ALL ON ALL TABLES IN SCHEMA public\n  TO service_role, "anon";',
        "grant execute on function public.next_report_ref(boolean, timestamptz) to public;",
        "alter default privileges in schema public grant select on tables to anon;",
        "create policy reports_read on public.reports for select using (true);",
        "create policy photos on storage.objects for select to authenticated using (true);",
        "alter policy reports_read on public.reports using (true);",
        "alter table public.reports disable row level security;",
        "alter publication supabase_realtime add table public.reports;",
        "alter publication supabase_realtime add tables in schema public;",
        "create publication live for all tables;",
        "create table public.visits (id uuid primary key);",
        "create table if not exists visits (id uuid primary key);",
        # Put together in a string, or a role at a time.
        "do $$ begin execute 'grant select on public.reports to authenticated'; end $$;",
        "do $$ declare r text; begin foreach r in array array['anon'] loop "
        "execute format('grant select on public.reports to %I', r); end loop; end $$;",
        # A dash in a string hides nothing after it.
        "comment on table public.areas is 'a -- b'; grant select on public.areas to anon;",
        # Taking one thing away does not cover giving another.
        "revoke insert on public.reports from anon; grant select on public.reports to anon;",
    ],
)
def test_a_migration_that_gives_something_back_is_stopped(sql: str) -> None:
    assert _opened_by(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "create table public.visits (id uuid primary key);\n"
        "alter table public.visits enable row level security;",
        'create table if not exists "visits" (id uuid);\n'
        "alter table visits enable row level security;",
        "create table backup_20270101.areas as select * from public.areas;",
        "grant usage on schema public to service_role;",
        "grant select on public.reports to service_role;",
        "revoke all on function public.visit() from public, anon, authenticated;",
        "alter publication supabase_realtime drop table public.areas;",
        "-- grant select on public.reports to anon\nselect 1;",
        "/* create policy p on public.reports */ select 1;",
        "comment on table public.visits is 'The server reads it, nobody authenticated does.';",
        "update public.users set full_name = 'Anonymous' where false;",
    ],
)
def test_an_ordinary_migration_is_let_through(sql: str) -> None:
    assert _opened_by(sql) == []
