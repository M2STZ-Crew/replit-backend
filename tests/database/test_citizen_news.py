"""News for every citizen: one entry for all of them, and every phone told once,
however many there are."""

from __future__ import annotations

import asyncio
from uuid import UUID

import pytest

from app.db.session import database
from app.integrations.fcm import PushService
from app.services import citizen_phones, clean_up, fire_broadcast
from tests.database.world import HERE, World, ok, uid

COORDINATOR = "fv-pasay.coordinator1"
OTHERS = [f"citizen{n}" for n in range(2, 7)]


async def _verified(world: World, who: str = "citizen1", by: str = COORDINATOR) -> str:
    fire = await world.fire(who)
    answer = await world.post(by, f"/incidents/{fire}/accept")
    assert answer.is_success, answer.text
    await world.quiet()
    return fire


async def _list(world: World, who: str) -> list[tuple[str, str, bool]]:
    """Their alerts: type, title and whether it was read."""
    answer = await world.get(who, "/notifications")
    return [(n["type"], n["title"], n["is_read"]) for n in answer.json()]


async def _news(world: World, who: str) -> list[dict[str, object]]:
    answer = await world.get(who, "/notifications")
    return [n for n in answer.json() if n["type"] in ("fire_verified", "alarm_raised")]


async def _unread(world: World, who: str) -> int:
    return int((await world.get(who, "/notifications/unread-count")).json()["count"])


async def _settle(world: World, monkeypatch: pytest.MonkeyPatch | None = None) -> int:
    if monkeypatch is not None:
        monkeypatch.setattr(citizen_phones, "_settle_from", float("-inf"))
    return await citizen_phones.settle(database, PushService())


async def _topic_of(world: World, name: str) -> str | None:
    return await world.db.fetchval(
        "select topic from public.device_tokens where fcm_token = $1", f"tok-{name}"
    )


@pytest.fixture
def a_whole_city(monkeypatch: pytest.MonkeyPatch) -> None:
    """As if there were more phones than are told one by one."""
    monkeypatch.setattr(citizen_phones, "_ONE_BY_ONE", 2)


# --------------------------------------------------------------------------- #
# The entry
# --------------------------------------------------------------------------- #
async def test_a_verified_fire_is_one_entry_in_everyones_list(world: World) -> None:
    await world.db.execute("update public.users set language = 'tl' where id = $1", uid(OTHERS[0]))
    fire = await _verified(world)
    assert await world.db.fetchval("select count(*) from public.citizen_news") == 1
    assert not await world.db.fetchval(
        "select count(*) from public.notifications where type = 'fire_verified'"
    )
    for who in OTHERS:
        [entry] = await _news(world, who)
        assert entry["title"] == ("Kumpirmadong sunog" if who == OTHERS[0] else "Fire verified")
        assert entry["data"]["area_id"] == fire  # type: ignore[index]
        assert entry["is_read"] is False
    assert world.phones.heard("fire_verified") == dict.fromkeys(OTHERS, 1)


async def test_whoever_reported_it_or_was_asked_about_it_hears_other_words(world: World) -> None:
    await world.citizen("neighbour", at=(HERE[0] + 0.0003, HERE[1]))
    await _verified(world)
    for who in ("citizen1", "neighbour"):
        assert await _news(world, who) == []
        assert who not in world.phones.heard("fire_verified")
    assert await _news(world, COORDINATOR) == [], "nor staff"


async def test_only_what_came_since_the_account_was_made(world: World) -> None:
    await _verified(world)
    await world.citizen("newcomer")
    assert await _news(world, "newcomer") == []


async def test_reading_one_entry_is_for_oneself(world: World) -> None:
    await _verified(world)
    [entry] = await _news(world, "citizen2")
    assert await _unread(world, "citizen2") == 1
    for _ in range(2):
        assert (await world.post("citizen2", f"/notifications/{entry['id']}/read")).is_success
    assert [n["is_read"] for n in await _news(world, "citizen2")] == [True]
    assert await _unread(world, "citizen2") == 0
    assert await _unread(world, "citizen3") == 1


async def test_reading_all_reads_everybodys_news_and_ones_own(world: World) -> None:
    await world.db.execute(
        "insert into public.notifications (user_id, type, title, body) values ($1, 'x', 'x', 'x')",
        uid("citizen2"),
    )
    await _verified(world)
    assert await _unread(world, "citizen2") == 2
    assert (await world.post("citizen2", "/notifications/read-all")).is_success
    assert await _unread(world, "citizen2") == 0
    assert all(read for *_, read in await _list(world, "citizen2"))
    await _verified(world, "citizen3")  # 60 m away, but the same fire's news came before.
    assert await _unread(world, "citizen2") <= 1


async def test_the_list_is_newest_first_and_no_longer_than_asked_for(world: World) -> None:
    await world.db.execute(
        "insert into public.notifications (user_id, type, title, body, created_at) "
        "select $1, 'old', 'old', 'old', now() - make_interval(hours => n) "
        "from generate_series(1, 5) n",
        uid("citizen2"),
    )
    await _verified(world)
    answer = await world.get("citizen2", "/notifications?limit=3")
    assert [n["type"] for n in answer.json()] == ["fire_verified", "old", "old"]


async def test_two_who_verify_at_once_tell_everybody_once(world: World) -> None:
    fire = await world.fire()
    answers = await asyncio.gather(
        world.post(COORDINATOR, f"/incidents/{fire}/accept"),
        world.post("bfp-pasay.coordinator1", f"/incidents/{fire}/accept"),
    )
    assert ok(answers)[0] == 200
    await asyncio.gather(
        *(fire_broadcast.notify_residents_of_verified_fire(database, UUID(fire)) for _ in range(3))
    )
    await world.quiet()
    assert set(world.phones.heard("fire_verified").values()) == {1}
    assert await world.db.fetchval("select count(*) from public.citizen_news") == 1


async def test_they_are_told_though_the_entry_cannot_be_written(world: World) -> None:
    await world.refuse("citizen_news")
    await _verified(world)
    assert world.phones.heard("fire_verified") == dict.fromkeys(OTHERS, 1)


async def test_a_raised_alarm_is_news_for_all_who_heard_of_the_fire(world: World) -> None:
    await world.citizen("neighbour", at=(HERE[0] + 0.0003, HERE[1]))
    fire = await _verified(world)
    bfp = "bfp-pasay.coordinator1"
    assert (await world.going(bfp, fire)).is_success
    assert (await world.post(bfp, f"/incidents/{fire}/arrived")).is_success
    answer = await world.post(
        bfp, f"/incidents/{fire}/fire-type", fire_type="structural", fire_subtype="residential"
    )
    assert answer.is_success, answer.text
    answer = await world.post(
        bfp, "/alarm-requests/raise", area_id=fire, alarm_level="second_alarm", notes="Spreading"
    )
    assert answer.is_success, answer.text
    await world.quiet()
    everybody = {*OTHERS, "citizen1", "neighbour"}
    heard = [p for p in world.phones.sent if p.type == "alarm_raised" and p.sound is None]
    assert {name for p in heard for name in p.to} >= everybody, "the fire's reporter as well"
    for who in everybody:
        assert "alarm_raised" in [n["type"] for n in await _news(world, who)]
    assert not await world.db.fetchval(
        "select count(*) from public.notifications n join public.users u on u.id = n.user_id "
        "where n.type = 'alarm_raised' and u.role = 'general_user'"
    )


# --------------------------------------------------------------------------- #
# The phones
# --------------------------------------------------------------------------- #
async def test_a_whole_city_is_told_by_topic_and_each_phone_once(
    world: World, a_whole_city: None
) -> None:
    await world.db.execute("update public.users set language = 'tl' where id = $1", uid(OTHERS[0]))
    await world.db.execute(
        "update public.device_tokens set app_version = '1.12.40' where fcm_token = $1",
        f"tok-{OTHERS[1]}",
    )
    assert await _settle(world) == 7, "six citizens and a testing one"
    await world.citizen("newcomer")  # in no topic yet
    await _verified(world)
    assert world.phones.heard("fire_verified") == dict.fromkeys([*OTHERS, "newcomer"], 1)
    by_phone = {
        name: (p.topic, p.title, p.sound)
        for p in world.phones.sent if p.type == "fire_verified" for name in p.to
    }
    assert by_phone[OTHERS[0]] == ("citizens.tl.voice", "Kumpirmadong sunog", "far_tl")
    assert by_phone[OTHERS[1]] == ("citizens.en.quiet", "Fire verified", None)
    assert by_phone[OTHERS[2]] == ("citizens.en.voice", "Fire verified", "far_en")
    assert by_phone["newcomer"] == (None, "Fire verified", "far_en")


async def test_a_few_phones_are_told_one_by_one(world: World) -> None:
    await _settle(world)
    await _verified(world)
    assert {p.topic for p in world.phones.sent if p.type == "fire_verified"} == {None}


async def test_more_phones_than_are_looked_up_at_once(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(citizen_phones, "_PAGE", 2)
    world.phones.gone.add("tok-citizen3")
    await _verified(world)
    assert world.phones.heard("fire_verified") == {w: 1 for w in OTHERS if w != "citizen3"}
    assert not await world.db.fetchval(
        "select is_active from public.device_tokens where fcm_token = 'tok-citizen3'"
    )


async def test_whom_it_is_not_for_is_back_in_the_topic_afterwards(
    world: World, a_whole_city: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _settle(world)
    await _verified(world)
    assert "citizen1" not in world.phones.heard("fire_verified")
    assert await _settle(world) == 0, "not before Google has passed the news on"
    assert await _settle(world, monkeypatch) == 1
    assert "tok-citizen1" in world.phones.topics["citizens.en.voice"]


async def test_a_testing_fire_goes_by_topic_and_to_testing_phones_only(world: World) -> None:
    await world.citizen("testing.citizen2", practice=True)
    await _settle(world)
    await _verified(world, "testing.citizen1", by="testing.coordinator1")
    [push] = [p for p in world.phones.sent if p.type == "fire_verified" and p.to]
    assert (push.topic, push.to) == ("testing.en.voice", ["testing.citizen2"])
    assert await _news(world, "citizen2") == []
    assert len(await _news(world, "testing.citizen2")) == 1


async def test_a_topic_that_google_does_not_take_is_told_one_by_one(
    world: World, a_whole_city: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _settle(world)

    async def no(*_: object, topic: str, **__: object) -> bool:
        return False

    monkeypatch.setattr(PushService, "send_to_topic", no)
    await _verified(world)
    assert world.phones.heard("fire_verified") == dict.fromkeys(OTHERS, 1)


async def test_a_phone_moves_with_its_language_and_its_app(world: World) -> None:
    await _settle(world)
    assert await _topic_of(world, "citizen2") == "citizens.en.voice"
    await world.db.execute("update public.users set language = 'tl' where id = $1", uid("citizen2"))
    await world.db.execute(
        "update public.device_tokens set app_version = '1.12.40' where fcm_token = 'tok-citizen3'"
    )
    assert await _settle(world) == 2
    assert {t: sorted(p) for t, p in world.phones.topics.items() if "citizens" in t} == {
        "citizens.en.voice": ["tok-citizen1", "tok-citizen4", "tok-citizen5", "tok-citizen6"],
        "citizens.tl.voice": ["tok-citizen2"],
        "citizens.en.quiet": ["tok-citizen3"],
    }


@pytest.mark.parametrize(
    "version", [None, "", "x", "1.12", "99999999999999999999.1.1", "2.0.16 play"]
)
async def test_an_app_may_say_any_version(world: World, version: str | None) -> None:
    await world.db.execute("update public.device_tokens set app_version = $1", version)
    await _settle(world)
    voice = "voice" if version == "2.0.16 play" else "quiet"
    assert await _topic_of(world, "citizen2") == f"citizens.en.{voice}"


async def test_whoever_signs_out_is_out_of_the_topic(world: World) -> None:
    await _settle(world)
    answer = await world.client.delete(
        "/devices/tok-citizen2", headers=world.signed_in("citizen2")
    )
    assert answer.status_code == 204
    assert await _settle(world) == 1
    assert "tok-citizen2" not in world.phones.topics["citizens.en.voice"]
    assert not await world.db.fetchval("select count(*) from public.topic_leavers")


async def test_a_deleted_account_is_out_of_the_topic(world: World) -> None:
    await _settle(world)
    await world.db.execute("delete from auth.users where id = $1", uid("citizen2"))
    assert await _settle(world) == 1
    assert "tok-citizen2" not in world.phones.topics["citizens.en.voice"]


async def test_the_same_phone_with_another_account(world: World) -> None:
    await _settle(world)
    for who, topic in (("testing.citizen1", "testing.en.voice"), (COORDINATOR, None)):
        # As the app does it: signed out, and in as somebody else.
        owner = "citizen2" if topic else "testing.citizen1"
        await world.client.delete("/devices/tok-citizen2", headers=world.signed_in(owner))
        answer = await world.post(
            who, "/devices", fcm_token="tok-citizen2", platform="android", app_version="2.0.16"
        )
        assert answer.status_code == 201, answer.text
        await _settle(world)
        assert await _topic_of(world, "citizen2") == topic
        in_ = {t for t, phones in world.phones.topics.items() if "tok-citizen2" in phones}
        assert in_ == ({topic} if topic else set())


async def test_signed_out_while_it_is_put_into_its_topic(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    join = PushService.join_topic

    async def and_signs_out(self: PushService, topic: str, tokens: list[str]) -> object:
        change = await join(self, topic, tokens)
        await world.db.execute("delete from public.device_tokens where fcm_token = 'tok-citizen2'")
        return change

    monkeypatch.setattr(PushService, "join_topic", and_signs_out)
    await _settle(world)
    assert "tok-citizen2" in world.phones.topics["citizens.en.voice"]
    await _settle(world)
    assert "tok-citizen2" not in world.phones.topics["citizens.en.voice"]


async def test_google_not_to_be_reached_is_made_up_for(world: World) -> None:
    world.phones.down = True
    assert await _settle(world) == 0
    assert await _topic_of(world, "citizen2") is None
    world.phones.down = False
    assert await _settle(world) == 7
    await world.db.execute("update public.users set language = 'tl'")
    world.phones.down = True
    assert await _settle(world) == 0
    assert await _topic_of(world, "citizen2") == "citizens.en.voice"
    world.phones.down = False
    assert await _settle(world) == 7
    assert await _settle(world) == 0
    assert await _topic_of(world, "citizen2") == "citizens.tl.voice"
    assert not world.phones.topics["citizens.en.voice"]


async def test_a_phone_without_replit_is_given_up(world: World) -> None:
    world.phones.gone.add("tok-citizen2")
    await _settle(world)
    assert not await world.db.fetchval(
        "select is_active from public.device_tokens where fcm_token = 'tok-citizen2'"
    )
    assert await _settle(world) == 0


# --------------------------------------------------------------------------- #
# What is old goes
# --------------------------------------------------------------------------- #
async def test_old_entries_go_and_records_stay(world: World) -> None:
    fire = await _verified(world)
    responder = "fv-pasay.responder1"
    assert (await world.going(responder, fire)).is_success
    answer = await world.post(
        responder, f"/incidents/{fire}/location",
        lat=HERE[0] + 0.01, lng=HERE[1], accuracy_m=5, captured_at="2026-12-31T00:00:00Z",
    )
    assert answer.is_success, answer.text
    db = world.db
    await db.execute(
        """
        insert into public.notifications (user_id, type, title, body, data, created_at)
        select $1, type, type, type, '{}', now() - make_interval(days => days)
          from (values ('recent', 29), ('old', 31), ('app_update', 40), ('app_update', 35))
               v(type, days)
        """,
        uid("citizen2"),
    )
    assert await clean_up.delete_old(database) == {"alerts": 2}
    left = {r["type"]: r["n"] for r in await db.fetch(
        "select type, count(*) n from public.notifications where user_id = $1 group by 1",
        uid("citizen2"),
    )}
    assert left == {"recent": 1, "app_update": 1}, "the newest update stays: it was told of it"

    # A week and more after its end, where its crews were is gone, and no more.
    async with db.transaction():
        await db.execute("set local session_replication_role = replica")
        await db.execute(
            "update public.areas set status = 'fire_out', resolved_at = now() - interval '6 days', "
            "reported_at = now() - interval '9 days'"
        )
    assert await clean_up.delete_old(database) == {}
    async with db.transaction():
        await db.execute("set local session_replication_role = replica")
        await db.execute("update public.areas set resolved_at = now() - interval '8 days'")
        await db.execute("update public.citizen_news set created_at = now() - interval '31 days'")
        await db.execute(
            "update public.device_tokens set is_active = false, "
            "updated_at = now() - interval '31 days' where fcm_token = 'tok-citizen5'"
        )
    counts = "select (select count(*) from public.dispatch_logs), " \
             "(select count(*) from public.reports), (select count(*) from public.audit_logs)"
    before = tuple(await db.fetchrow(counts))
    assert await clean_up.delete_old(database) == {
        "news for everyone": 1, "positions": 1, "phones": 1,
    }
    assert tuple(await db.fetchrow(counts)) == before


async def test_much_is_deleted_bit_by_bit(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clean_up, "_AT_ONCE", 10)
    await world.db.execute(
        "insert into public.notifications (user_id, type, title, body, created_at) "
        "select $1, 'old', 'old', 'old', now() - interval '31 days' from generate_series(1, 35)",
        uid("citizen2"),
    )
    assert await clean_up.delete_old(database) == {"alerts": 35}
