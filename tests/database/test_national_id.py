"""A National ID, from the photos to the decision (v1.12.75), on a real database."""

from __future__ import annotations

import asyncio
from typing import Any
from uuid import UUID

import httpx

from app.core.exceptions import ExternalServiceError
from app.db.session import database
from app.services.account_deletion import purge_due
from app.services.id_review import tidy_up
from tests.database.world import World, ok, photo

HUB = "hub.admin1"
VERIFIED = {"philsys_result": "verified"}


async def _send(world: World, who: str = "citizen1", colour: str = "red") -> httpx.Response:
    return await world.client.post(
        "/verification/national-id/manual",
        headers=world.signed_in(who),
        data={"philsys_consent": "true"},
        files={
            name: (f"{name}.jpg", photo(colour), "image/jpeg")
            for name in ("id_image", "selfie_image", "qr_image")
        },
    )


async def _waiting(world: World, who: str = HUB, query: str = "") -> dict[str, Any]:
    answer = await world.get(who, f"/admin/verifications{query}")
    assert answer.status_code == 200, answer.text
    return answer.json()


async def _open(world: World, who: str = HUB, number: int = 0) -> dict[str, Any]:
    """The reviewer opens one person."""
    case = (await _waiting(world, who))["items"][number]["id"]
    answer = await world.get(who, f"/admin/verifications/{case}")
    assert answer.status_code == 200, answer.text
    return answer.json()


async def _decide(world: World, item: dict[str, Any], **body: Any) -> httpx.Response:
    how = "reject" if "notes" in body else "approve"
    return await world.post(
        HUB, f"/admin/verifications/{item['id']}/{how}", seen=item["seen"],
        **(body or VERIFIED),
    )


async def _standing(world: World, name: str = "citizen1") -> tuple[Any, ...]:
    return tuple(await world.db.fetchrow(
        "select uv.status::text, u.id_verified, uv.review_notes from public.users u "
        "left join public.user_verifications uv on uv.user_id = u.id and uv.type = 'national_id' "
        "where u.full_name = $1", name,
    ))


async def _in_the_bucket(world: World, days: float = 1) -> None:
    """As Supabase lists what its storage keeps."""
    await world.db.execute("delete from storage.objects")
    await world.db.executemany(
        "insert into storage.objects (bucket_id, name, created_at) "
        "values ($1, $2, now() - make_interval(hours => $3::int))",
        [(*path.split("/", 1), int(days * 24)) for path in world.storage.kept],
    )


# --------------------------------------------------------------------------- #
# What was looked at is what is decided
# --------------------------------------------------------------------------- #
async def test_the_photos_are_opened_one_person_at_a_time(world: World) -> None:
    assert (await _send(world)).status_code == 200
    [row] = (await _waiting(world))["items"]
    assert set(row) == {"id", "user_id", "full_name", "type", "submitted_at"}
    item = await _open(world)
    kept = [f"https://storage.test/{path}" for path in world.storage.kept]
    assert [item["id_image_url"], item["selfie_image_url"], item["qr_image_url"]] == kept
    assert item["qr_download_url"] == f"{kept[2]}&download=philsys-qr.jpg"

    answer = await _decide(world, item)
    assert answer.status_code == 200, answer.text
    assert answer.json()["verified"] is True and answer.json()["verified_percent"] >= 50
    assert await _standing(world) == ("verified", True, None)
    assert not world.storage.kept
    assert (await _waiting(world)) == {"total": 0, "items": []}
    assert (await _decide(world, item)).status_code == 404
    assert world.phones.heard("national_id_reviewed")["citizen1"] == 1


async def test_photos_nobody_saw_are_not_approved(world: World) -> None:
    await _send(world)
    item = await _open(world)
    await _send(world, colour="blue")
    assert len(world.storage.kept) == 3, "the first ones are gone, and only those"
    for answer in (await _decide(world, item), await _decide(world, item, notes="Blurry")):
        assert (answer.status_code, answer.json()["error"]) == (409, "look_again")
    assert (await _standing(world))[0] == "manual_review" and len(world.storage.kept) == 3
    assert world.phones.heard("national_id_reviewed") == {}
    assert (await _decide(world, await _open(world))).status_code == 200


async def test_nor_a_name_nobody_compared(world: World) -> None:
    await _send(world)
    item = await _open(world)
    for change in ({"full_name": "Another Name"}, {"date_of_birth": "1990-02-03"}):
        answer = await world.client.patch(
            "/auth/me/profile", headers=world.signed_in("citizen1"), json=change
        )
        assert answer.status_code == 200, answer.text
        assert (await _decide(world, item)).json()["error"] == "look_again"
        item = await _open(world)
    assert (item["full_name"], item["date_of_birth"]) == ("Another Name", "1990-02-03")
    # An older console names nothing.
    answer = await world.post(HUB, f"/admin/verifications/{item['id']}/approve", **VERIFIED)
    assert answer.json()["error"] == "look_again"


async def test_at_the_same_moment(world: World) -> None:
    """New photos while the old ones are approved: one of the two counts."""
    for n in range(6):
        name = f"citizen{n + 1}"
        await _send(world, name)
        item = await _open(world)
        approved, sent = await asyncio.gather(
            _decide(world, item), _send(world, name, colour="blue")
        )
        status = (await _standing(world, name))[0]
        assert (approved.status_code, sent.status_code, status) in {
            (200, 409, "verified"), (409, 200, "manual_review"),
        }
        assert len(world.storage.kept) == (0 if status == "verified" else 3)
        if status != "verified":
            assert (await _decide(world, await _open(world), notes="Next")).status_code == 200

    # Two reviewers.
    await world.citizen("one-more")
    await _send(world, "one-more")
    item = await _open(world)
    assert ok(await asyncio.gather(_decide(world, item), _decide(world, item, notes="No"))) == [
        200, 404,
    ]


async def test_a_refusal_says_why_and_they_send_it_again(world: World) -> None:
    await _send(world)
    await _decide(world, await _open(world), notes="Too dark", philsys_result="unreadable")
    assert await _standing(world) == ("rejected", False, "Too dark")
    assert not world.storage.kept
    assert (await _send(world)).status_code == 200
    assert await _standing(world) == ("manual_review", False, None)


async def test_each_kind_has_its_reviewers(world: World) -> None:
    await _send(world)
    case = (await _open(world))["id"]
    for who, status in {"bfp-pasay.admin1": 403, "citizen2": 403}.items():
        assert (await world.get(who, "/admin/verifications")).status_code == status
        assert (await world.get(who, f"/admin/verifications/{case}")).status_code == status
    await world.db.execute(
        "update public.users set is_practice = true where full_name = 'citizen1'"
    )
    assert (await _waiting(world))["total"] == 0
    assert (await world.get(HUB, f"/admin/verifications/{case}")).status_code == 404


async def test_a_long_list_comes_in_pages(world: World) -> None:
    await world.db.execute(
        "insert into public.user_verifications (user_id, type, status, provider, submitted_at) "
        "select id, 'national_id', 'manual_review', 'manual', "
        "       now() - make_interval(mins => (row_number() over (order by full_name))::int) "
        "  from public.users where role = 'general_user' and not is_practice"
    )
    everyone = await _waiting(world)
    assert everyone["total"] == len(everyone["items"]) == 6
    assert [i["full_name"] for i in everyone["items"]] == [f"citizen{n}" for n in range(6, 0, -1)]
    page = await _waiting(world, query="?limit=4&offset=4")
    assert (page["total"], page["items"]) == (6, everyone["items"][4:])
    assert (await _waiting(world, query="?limit=1&offset=60")) == {"total": 6, "items": []}


# --------------------------------------------------------------------------- #
# A name that was checked
# --------------------------------------------------------------------------- #
async def test_another_name_ends_the_check(world: World) -> None:
    await world.db.execute(
        "update public.users set full_name = 'Maria Santos' where full_name = 'citizen1'"
    )
    await _send(world)
    await _decide(world, await _open(world))

    async def change(**fields: Any) -> httpx.Response:
        return await world.client.patch(
            "/auth/me/profile", headers=world.signed_in("citizen1"), json=fields
        )

    # The same name, and what the ID was not checked for.
    assert (await change(full_name=" Maria  Santos ", gender="Female")).status_code == 200
    for fields in ({"full_name": "Another Name"}, {"date_of_birth": "1990-02-03"}):
        refused = await change(**fields)
        assert (refused.status_code, refused.json()["error"]) == (409, "checked_with_id")
    assert (await _standing(world, "Maria Santos"))[:2] == ("verified", True)

    before = (await world.get("citizen1", "/auth/me")).json()["verified_percent"]
    answer = await change(full_name="Another Name", check_again=True)
    assert answer.status_code == 200, answer.text
    assert answer.json()["full_name"] == "Another Name"
    assert answer.json()["verified_percent"] == before - 50
    status, verified, note = await _standing(world, "Another Name")
    assert (status, verified) == ("rejected", False) and "name or birth date" in note
    assert (await _send(world)).status_code == 200
    assert (await _decide(world, await _open(world))).status_code == 200


async def test_what_was_verified_is_not_sent_again(world: World) -> None:
    await _send(world)
    await _decide(world, await _open(world))
    answer = await _send(world, colour="blue")
    assert (answer.status_code, answer.json()["error"]) == (409, "already_verified")
    assert (await _standing(world))[0] == "verified" and not world.storage.kept


# --------------------------------------------------------------------------- #
# Nothing stays
# --------------------------------------------------------------------------- #
class _Down:
    """The storage does not answer."""

    async def remove(self, **_: Any) -> None:
        raise ExternalServiceError("Could not delete object.")


async def test_photos_that_stayed_go_the_next_day(world: World) -> None:
    for name in ("citizen1", "citizen2", "citizen3"):
        await _send(world, name)
    item = await _open(world)
    remove = world.storage.remove
    world.storage.remove = _Down().remove  # type: ignore[method-assign]
    assert (await _decide(world, item)).status_code == 200, "the decision stands"
    assert (await _send(world, "citizen2")).status_code == 200
    assert len(world.storage.kept) == 12
    world.storage.remove = remove  # type: ignore[method-assign]

    await _in_the_bucket(world, days=0)
    assert await tidy_up(database, world.storage) == {"asked_again": 0, "photos": 0}
    await _in_the_bucket(world)
    assert await tidy_up(database, world.storage) == {"asked_again": 0, "photos": 6}
    assert len(world.storage.kept) == 6
    named = await world.db.fetchval(
        "select count(*) from public.user_verifications, unnest($1::text[]) as kept "
        "where 'national-ids/' || (metadata->>'id_path') = kept", list(world.storage.kept),
    )
    assert named == 2, "those of citizen2's new photos and of citizen3"


async def test_nobody_looked_for_thirty_days(world: World) -> None:
    for name in ("citizen1", "citizen2", "testing.citizen1"):
        await _send(world, name)
    await world.db.execute(
        "update public.users set language = 'tl' where full_name = 'citizen1'"
    )
    await world.db.execute(
        "update public.user_verifications set submitted_at = now() - interval '31 days' "
        "where type = 'national_id' and user_id <> (select id from public.users "
        "                                            where full_name = 'citizen2')"
    )
    await _in_the_bucket(world)
    assert await tidy_up(database, world.storage) == {"asked_again": 1, "photos": 3}
    status, verified, note = await _standing(world)
    assert (status, verified) == ("rejected", False) and note.startswith("Hindi ito nasuri")
    assert [(await _standing(world, n))[0] for n in ("citizen2", "testing.citizen1")] == [
        "manual_review", "manual_review",
    ]
    assert world.phones.heard("national_id_reviewed") == {"citizen1": 1}
    [push] = [p for p in world.phones.sent if p.type == "national_id_reviewed"]
    assert push.sound is None, "neither recording says this"
    await _in_the_bucket(world)
    assert await tidy_up(database, world.storage) == {"asked_again": 0, "photos": 0}


async def test_an_account_that_goes_takes_every_photo(world: World) -> None:
    await _send(world)
    await _send(world, "citizen2")
    await world.storage.upload(
        bucket="national-ids", path=f"{await _id(world)}/selfie", content=b"from before v1.12.75"
    )
    await _in_the_bucket(world)
    await world.db.execute(
        "update public.users set deletion_requested_at = now() - interval '40 days' "
        "where full_name = 'citizen1'"
    )

    class Auth:
        async def admin_delete_user(self, *, user_id: str) -> None:
            await world.db.execute("delete from auth.users where id = $1", UUID(user_id))

    assert await purge_due(database, Auth(), world.storage) == 1
    assert len(world.storage.kept) == 3
    theirs = str(await _id(world, "citizen2"))
    assert all(theirs in path for path in world.storage.kept)


async def _id(world: World, name: str = "citizen1") -> UUID | None:
    return await world.db.fetchval("select id from public.users where full_name = $1", name)
