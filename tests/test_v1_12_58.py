"""v1.12.58: an account can be deleted, and the log says so only once it is gone.

Found 24 Dec 2026. The audit log's lock refused every deletion of an account it
named, so none had ever gone through. The hourly job wrote "Deleted an account"
before each try, and its first failure ended the run for everyone after it.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.core.exceptions import BadRequestError, ExternalServiceError
from app.integrations.supabase_auth import AuthError
from app.schemas.auth import AuthenticatedUser
from app.services import account_deletion
from app.services.audit import record_audit
from app.workers import account_deletion as worker

MIGRATIONS = Path(__file__).resolve().parents[1] / "supabase" / "migrations"
UNLINKED = MIGRATIONS / "20261225090000_deleting_accounts_works.sql"
FALSE_ENTRIES = MIGRATIONS / "20261225090100_false_deletion_entries.sql"

Purge = Callable[[Any, Any, Any], Awaitable[int]]
PURGES: list[Purge] = [account_deletion.purge_due, account_deletion.purge_unconfirmed]


class _World:
    """The database, Supabase Auth and the photo store, in the order they were used."""

    def __init__(self, due: list[UUID], refused: dict[UUID, Exception] | None = None) -> None:
        self.due = due
        self.refused = refused or {}
        self.steps: list[tuple[str, UUID]] = []
        self.entries: list[tuple[Any, ...]] = []

    async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
        if "storage.objects" in query:
            return [{"name": f"{args[1]}one/national_id"}, {"name": f"{args[1]}one/selfie"}]
        return [{"id": u} for u in self.due]

    async def execute(self, query: str, *args: Any) -> str:
        assert "insert into public.audit_logs" in query
        self.entries.append(args)
        self.steps.append(("entry", args[5]))
        return "INSERT 0 1"

    async def remove(self, *, bucket: str, path: str) -> None:
        owner = UUID(path.split("/")[0])
        if ("photos", owner) not in self.steps:
            self.steps.append(("photos", owner))

    async def admin_delete_user(self, *, user_id: str) -> None:
        who = UUID(user_id)
        if who in self.refused:
            raise self.refused[who]
        self.steps.append(("gone", who))


# --------------------------------------------------------------------------- #
# The hourly job
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("purge", PURGES)
@pytest.mark.parametrize(
    "refusal",
    [
        # What Supabase answers when the database refuses the deletion (a 500).
        ExternalServiceError("Supabase Auth error: Database error deleting user"),
        AuthError("not allowed"),
        BadRequestError("cannot be done"),
    ],
)
async def test_an_account_that_cannot_go_holds_up_nobody(purge: Purge, refusal: Exception) -> None:
    stuck, second, third = uuid4(), uuid4(), uuid4()
    world = _World([stuck, second, third], {stuck: refusal})
    assert await purge(world, world, world) == 2
    assert [who for step, who in world.steps if step == "gone"] == [second, third]


@pytest.mark.parametrize("purge", PURGES)
async def test_the_log_says_deleted_only_of_an_account_that_is_gone(purge: Purge) -> None:
    stuck, gone = uuid4(), uuid4()
    world = _World([stuck, gone], {stuck: ExternalServiceError("refused")})
    await purge(world, world, world)
    assert world.steps == [
        ("photos", stuck),
        ("photos", gone),
        ("gone", gone),
        ("entry", gone),
    ]
    # The job did it, not the person: an entry with no actor reads "System".
    (actor, role, agency, action, entity_type, *_), = world.entries
    assert (actor, role, agency) == (None, None, None)
    assert (action, entity_type) == ("account.deleted", "user")


async def test_strikes_still_expire_when_the_deletions_fail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    expired: list[Any] = []

    class Connected:
        is_connected = True

    async def fails(*_: Any) -> int:
        raise ExternalServiceError("database busy")

    async def expire(db: Any) -> int:
        expired.append(db)
        return 0

    monkeypatch.setattr(worker, "database", Connected())
    monkeypatch.setattr(worker, "purge_due", fails)
    monkeypatch.setattr(worker.report_strikes, "purge", expire)
    await worker.account_deletion_tick()
    assert len(expired) == 1


@pytest.mark.parametrize(
    ("role", "kept"), [("general_user", False), ("sub_admin", True), ("admin", True)]
)
async def test_a_residents_own_entry_keeps_no_address_or_device(role: str, kept: bool) -> None:
    """It stays after the account is gone. The privacy page: "Records of staff
    and administrator actions (... with the internet address used)"."""
    who = uuid4()
    world = _World([])
    request: Any = SimpleNamespace(
        client=SimpleNamespace(host="203.0.113.7"),
        headers={"user-agent": "RepLiT/2.0.2 (Android)"},
        state=SimpleNamespace(request_id="req-1"),
    )
    await record_audit(
        world,
        request,
        AuthenticatedUser(id=who, role=role),
        action="account.delete_requested",
        entity_type="user",
        entity_id=who,
    )
    address, device, request_id = world.entries[0][-3:]
    assert address == ("203.0.113.7" if kept else None)
    assert device == ("RepLiT/2.0.2 (Android)" if kept else None)
    assert request_id == "req-1"


# --------------------------------------------------------------------------- #
# The database
# --------------------------------------------------------------------------- #
def _statements(path: Path) -> str:
    """A migration without its comments, on one line."""
    lines = (line.split("--")[0] for line in path.read_text(encoding="utf-8").splitlines())
    return " ".join(" ".join(lines).split()).lower()


def test_no_deletion_has_to_rewrite_the_audit_log() -> None:
    """The log refuses every UPDATE, so nothing in it may be blanked when an
    account goes: a link to users that does that makes the account undeletable."""
    assert (
        "alter table public.audit_logs drop constraint if exists audit_logs_actor_user_id_fkey"
        in _statements(UNLINKED)
    )
    later = [p for p in sorted(MIGRATIONS.glob("*.sql")) if p.name >= UNLINKED.name]
    for path in later:
        for change in re.findall(r"alter table public\.audit_logs [^;]*;", _statements(path)):
            assert "references" not in change, f"{path.name} links the log to a table again"


def test_the_logs_own_lock_is_as_it_was() -> None:
    for path in (UNLINKED, FALSE_ENTRIES):
        sql = _statements(path)
        assert "audit_logs_prevent_mutation" not in sql
        assert "drop trigger" not in sql


def test_false_entries_are_copied_before_they_go_and_the_lock_comes_back() -> None:
    sql = _statements(FALSE_ENTRIES)
    steps = [
        "insert into backup_20261225.false_deletion_entries",
        # False: the account it says was deleted is still here.
        "exists (select 1 from public.users u where u.id = l.entity_id)",
        "disable trigger audit_logs_no_delete",
        "delete from public.audit_logs",
        "enable trigger audit_logs_no_delete",
        "'audit.false_entries_removed'",
    ]
    places = [sql.index(step) for step in steps]
    assert places == sorted(places)
    assert sql.count("delete from") == 1
