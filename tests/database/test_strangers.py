"""What somebody may ask for who has no right to much (v1.12.74): an application without
an account, codes and links, and another's phone for a minute."""

from __future__ import annotations

import asyncio
import time
from typing import Any
from uuid import UUID

import pytest

from app.api.routes import password_reset
from app.core import limits
from app.core.config import get_settings
from app.core.exceptions import ExternalServiceError
from app.services import one_device
from tests.database.world import World, uid

MB = 1024 * 1024
FORM = {
    "organization_name": "Libertad Fire Brigade",
    "agency_type": "fire_volunteer",
    "contact_first_name": "Ramon",
    "contact_last_name": "Dizon",
    "city": "Pasay",
}


async def _apply(world: World, n: int = 1) -> dict[str, Any]:
    answer = await world.client.post(
        "/affiliates/register", json={**FORM, "contact_email": f"contact{n}@example.com"}
    )
    assert answer.status_code == 201, answer.text
    return dict(answer.json())


async def _certificate(world: World, application: dict[str, Any], size: int = 1000) -> Any:
    return await world.client.post(
        f"/affiliates/register/{application['id']}/certificate",
        data={"token": application["certificate_upload_token"]},
        files={"file": ("sec.pdf", b"%PDF-1.7\n" + b"x" * (size - 9), "application/pdf")},
    )


# --------------------------------------------------------------------------- #
# Applications, and the storage they share with the photos of fires
# --------------------------------------------------------------------------- #
async def test_an_application_has_one_certificate(world: World) -> None:
    application = await _apply(world)
    assert (await _certificate(world, application)).status_code == 200
    assert (await _certificate(world, application)).status_code == 409
    assert list(world.storage.kept) == [
        f"affiliate-documents/{application['id']}/certificate.pdf"
    ]


async def test_a_government_office_attaches_a_letter(world: World) -> None:
    """It has no SEC certificate (v1.12.75)."""
    office = {
        **FORM, "agency_type": "bfp", "proof": "signed_letter",
        "sec_certificate_name": "letter.pdf", "contact_email": "chief@example.com",
    }
    answer = await world.client.post("/affiliates/register", json=office)
    assert answer.status_code == 201, answer.text
    application = answer.json()
    assert application["details"]["proof"] == "signed_letter"
    assert "Signed letter: letter.pdf" in application["message"]
    assert (await _certificate(world, application)).status_code == 200
    link = await world.get("hub.admin1", f"/affiliates/{application['id']}/certificate")
    assert link.status_code == 200 and application["id"] in link.json()["url"]
    # A page from before says nothing of it: an SEC certificate, as ever.
    assert (await _apply(world, 2))["details"]["proof"] == "sec_certificate"
    answer = await world.client.post("/affiliates/register", json={**office, "proof": "a promise"})
    assert answer.status_code == 422


async def test_strangers_cannot_fill_the_storage(world: World) -> None:
    answers = [await _certificate(world, await _apply(world, n), 5 * MB) for n in range(41)]
    assert [a.status_code for a in answers] == [200] * 40 + [429]
    assert sum(map(len, world.storage.kept.values())) == 200 * MB
    # The application itself is in, all the same.
    assert await world.db.fetchval("select count(*) from public.affiliate_requests") == 41


async def test_a_declined_one_leaves_nothing_behind(world: World) -> None:
    application = await _apply(world)
    await _certificate(world, application)
    path = f"/affiliates/{application['id']}/reject"
    assert (await world.post("hub.admin1", path, notes="Not known")).status_code == 200
    assert not world.storage.kept
    details = await world.db.fetchval(
        "select details::text from public.affiliate_requests where id = $1",
        UUID(application["id"]),
    )
    assert "sec_certificate" not in details and "Dizon" in details


async def test_a_hundred_applications_a_day(world: World) -> None:
    await world.db.execute(
        "insert into public.affiliate_requests (organization_name, agency_type) "
        "select 'One of many', 'barangay' from generate_series(1, 99)"
    )
    await _apply(world)
    # The hundredth got no email: thirty a day are told that theirs arrived.
    assert not world.messages.emails
    answer = await world.client.post(
        "/affiliates/register", json={**FORM, "contact_email": "contact2@example.com"}
    )
    assert (answer.status_code, answer.json()["error"]) == (429, "limit_reached")
    await world.db.execute(
        "update public.affiliate_requests set created_at = now() - interval '25 hours'"
    )
    await _apply(world, 3)
    assert [e["to"] for e in world.messages.emails] == ["contact3@example.com"]


# --------------------------------------------------------------------------- #
# Codes and links
# --------------------------------------------------------------------------- #
@pytest.fixture
async def new(world: World, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Fifteen citizens who have confirmed neither their number nor their email."""
    monkeypatch.setattr(get_settings(), "semaphore_api_key", "made-up")
    names = [f"new{n}" for n in range(15)]
    for name in names:
        await world.db.execute(
            "insert into auth.users (id, email) values ($1, $2)",
            uid(name), f"{name}@example.com",
        )
    return names


@pytest.mark.parametrize("what", ["phone", "email"])
async def test_a_fire_does_not_wait_for_slow_messages(
    world: World, new: list[str], what: str
) -> None:
    """Fifteen people ask for a code while Semaphore hangs. Each held one of the ten
    database lines until it answered, and a report waited with them."""
    world.messages.answers.clear()
    asking = [
        asyncio.create_task(
            world.post(name, "/verification/phone/request", phone=f"0917000{n:04d}")
            if what == "phone"
            else world.post(name, "/verification/email/request")
        )
        for n, name in enumerate(new)
    ]
    sent = world.messages.codes if what == "phone" else world.messages.emails
    for _ in range(200):
        await asyncio.sleep(0.02)
        if len(sent) == len(new):
            break
    assert len(sent) == len(new), "somebody waits for a database line"

    began = time.perf_counter()
    assert (await world.report("citizen1")).status_code == 201
    assert time.perf_counter() - began < 3
    world.messages.answers.set()
    assert {a.status_code for a in await asyncio.gather(*asking)} == {200}


async def test_two_taps_at_once_send_one_code(world: World, new: list[str]) -> None:
    who = new[0]
    taps = await asyncio.gather(
        *(world.post(who, "/verification/phone/request", phone="09171234567")
          for _ in range(4))
    )
    assert sorted(t.status_code for t in taps) == [200, 429, 429, 429]
    ((_, code),) = world.messages.codes
    answer = await world.post(who, "/verification/phone/verify", code=code)
    assert answer.status_code == 200, answer.text
    assert await world.db.fetchval(
        "select phone_verified from public.users where id = $1", uid(who)
    )


async def test_the_link_before_works_when_the_next_one_fails(
    world: World, new: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    who = new[0]
    assert (await world.post(who, "/verification/email/request")).status_code == 200
    first = world.messages.link(f"{who}@example.com")
    await world.db.execute(
        "update public.user_verifications set metadata = metadata || "
        "jsonb_build_object('sends', jsonb_build_array(now() - interval '2 minutes')) "
        "where user_id = $1", uid(who),
    )

    async def refuses(**_: Any) -> None:
        raise ExternalServiceError("Brevo is down.")

    monkeypatch.setattr(world.messages, "send", refuses)
    assert (await world.post(who, "/verification/email/request")).status_code == 502
    assert await world.db.fetchval(
        "select jsonb_array_length(metadata->'sends') from public.user_verifications "
        "where user_id = $1 and type = 'email'", uid(who),
    ) == 1
    assert "Your email is confirmed" in (await world.client.get(first)).text


async def test_one_internet_address_gets_so_many(
    world: World, new: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    few = limits.Limit("codes_by_sms", 2, limits.DAY, "Enough.")
    monkeypatch.setattr(limits, "CODES_BY_SMS", few)

    async def asks(n: int, ip: str) -> int:
        answer = await world.client.post(
            "/verification/phone/request", json={"phone": f"0917000{n:04d}"},
            headers={**world.signed_in(new[n]), "cf-connecting-ip": ip},
        )
        return answer.status_code

    # A customer's /64 of IPv6 is one address.
    assert await asks(0, "2001:db8:1:2::1") == 200
    assert await asks(1, "2001:db8:1:2:3::9") == 200
    assert await asks(2, "2001:db8:1:2::7") == 429
    assert await asks(3, "2001:db8:1:3::1") == 200


# --------------------------------------------------------------------------- #
# A minute with somebody's unlocked phone
# --------------------------------------------------------------------------- #
async def _with_own_email(world: World) -> str:
    who = "bfp-pasay.coordinator1"
    await world.db.execute(
        "update auth.users set email = $2, encrypted_password = 'right-password' "
        "where id = $1",
        uid(who), f"{who}@replit.com",
    )
    await world.db.execute(
        "update public.users set email = $2, personal_email = 'mine@example.com', "
        "personal_email_verified_at = now() where id = $1",
        uid(who), f"{who}@replit.com",
    )
    return who


async def _sign_in(world: World, who: str) -> dict[str, str]:
    answer = await world.client.post(
        "/auth/login", json={"email": f"{who}@replit.com", "password": "right-password"}
    )
    return {"Authorization": "Bearer " + answer.json()["access_token"]}


async def _change(world: World, phone: dict[str, str], **body: Any) -> Any:
    return await world.client.put("/auth/me/personal-email", headers=phone, json=body)


async def _resets_go_to(world: World, who: str) -> list[str]:
    password_reset._last_sent.clear()  # not the wait of a minute
    before = len(world.messages.emails)
    answer = await world.client.post("/auth/recover", json={"email": f"{who}@replit.com"})
    assert answer.status_code == 200, answer.text
    return [e["to"] for e in world.messages.emails[before:]]


async def test_an_unlocked_phone_does_not_give_the_account_away(world: World) -> None:
    who = await _with_own_email(world)
    phone = await _sign_in(world, who)
    assert (await _change(world, phone, email="thief@example.com")).status_code == 400
    guess = await _change(world, phone, email="thief@example.com", current_password="a-guess-1")
    assert (guess.status_code, guess.json()["error"]) == (400, "wrong_password")
    assert await _resets_go_to(world, who) == ["mine@example.com"]


async def test_the_new_email_counts_once_it_is_confirmed(world: World) -> None:
    who = await _with_own_email(world)
    phone = await _sign_in(world, who)
    answer = await _change(
        world, phone, email="new@example.com", current_password="right-password"
    )
    assert answer.status_code == 200, answer.text
    # Checking the password signed in once more, and out: this phone stays the one.
    one_device.forget(uid(who))
    assert (await world.client.get("/auth/me", headers=phone)).status_code == 200
    assert await world.db.fetchval(
        "select count(*) from auth.sessions where user_id = $1", uid(who)
    ) == 1

    assert await _resets_go_to(world, who) == ["mine@example.com"]
    page = await world.client.get(world.messages.link("new@example.com"))
    assert "Your email is confirmed" in page.text
    assert "was changed" in world.messages.emails[-1]["subject"]
    assert world.messages.emails[-1]["to"] == "mine@example.com"
    assert await _resets_go_to(world, who) == ["new@example.com"]


async def test_five_resets_a_day_from_one_place(world: World) -> None:
    who = await _with_own_email(world)
    for _ in range(5):
        assert await _resets_go_to(world, who) == ["mine@example.com"]
    with pytest.raises(AssertionError, match="limit_reached"):
        await _resets_go_to(world, who)


async def test_a_password_link_is_used_up_once_a_password_was_set(world: World) -> None:
    """An old or forwarded email set the password again, after its owner had (v1.12.75)."""
    who = await _with_own_email(world)
    links = []
    for _ in range(2):
        assert await _resets_go_to(world, who) == ["mine@example.com"]
        links.append(world.messages.link("mine@example.com"))
    for link in (links[0], links[0], links[1]):  # a mail scanner may have been first
        page = await world.client.get(link)
        assert page.status_code == 303, page.text
    answer = await world.client.post("/auth/reset-password", json={
        "access_token": page.headers["location"].split("#access_token=")[1],
        "password": "a-password-of-mine",
    })
    assert answer.status_code == 200, answer.text

    for link in links:
        page = await world.client.get(link)
        assert page.status_code == 400 and "This link has been used" in page.text
    assert await _resets_go_to(world, who) == ["mine@example.com"]
    assert (await world.client.get(world.messages.link("mine@example.com"))).status_code == 303


async def test_signed_out_everywhere_is_signed_out_now(world: World) -> None:
    """A stolen phone went on until its hour was over (v1.12.75)."""
    somebody_else = await world.sign_in("bfp-pasay.coordinator1")
    stolen = await world.sign_in("fv-pasay.coordinator1")
    assert (await world.client.get("/auth/me", headers=stolen)).status_code == 200
    line = await world.line("fv-pasay.coordinator1", stolen)
    mine = await world.sign_in("fv-pasay.coordinator1")
    answer = await world.client.post("/auth/logout", headers=mine, json={"scope": "global"})
    assert answer.is_success, answer.text
    one_device.forget(uid("fv-pasay.coordinator1"))

    assert (await world.client.get("/auth/me", headers=somebody_else)).status_code == 200
    for phone in (stolen, mine):
        refused = await world.client.get("/incidents", headers=phone)
        assert (refused.status_code, refused.json()["error"]) == (401, "signed_out")
    assert line.closed
    again = await world.sign_in("fv-pasay.coordinator1")
    assert (await world.client.get("/auth/me", headers=again)).status_code == 200
