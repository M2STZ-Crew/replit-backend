"""Admin accounts, which the central hub looks after (v1.12.75).

An Admin who left, or whose password was stolen, could not be switched off: only the
whole organization could be suspended, and for the central hub there was no way at all.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app.services import one_device
from tests.database.world import World, uid


async def _addresses(world: World) -> None:
    """As on the live system: the hub's is from before the numbers."""
    for name, email in (
        ("bfp-pasay.admin1", "bfp-pasay.admin1@replit.com"),
        ("hub.admin1", "barangay76.admin@replit.com"),
    ):
        await world.db.execute("update auth.users set email = $2 where id = $1", uid(name), email)
        await world.db.execute("update public.users set email = $2 where id = $1", uid(name), email)


async def _organization(world: World, name: str) -> str:
    return str(
        await world.db.fetchval("select primary_org_id from public.users where id = $1", uid(name))
    )


async def _make(world: World, org: str, **more: Any) -> Any:
    return await world.post(
        "hub.admin1", "/admin/admins", first_name="Maria", last_name="Santos",
        personal_email="maria@example.com", organization_id=org, **more,
    )


async def _set_password(world: World, to: str, password: str) -> None:
    page = await world.client.get(world.messages.link(to))
    answer = await world.client.post("/auth/reset-password", json={
        "access_token": page.headers["location"].split("#access_token=")[1], "password": password,
    })
    assert answer.status_code == 200, answer.text


async def _sign_in(world: World, email: str, password: str) -> Any:
    return await world.client.post("/auth/login", json={"email": email, "password": password})


async def test_an_organizations_second_admin(world: World) -> None:
    await _addresses(world)
    org = await _organization(world, "bfp-pasay.admin1")
    preview = await world.get("hub.admin1", f"/admin/admins/email-preview?organization_id={org}")
    assert preview.json() == {"email": "bfp-pasay.admin2@replit.com"}

    answer = await _make(world, org, mobile="0917 123 4567")
    assert answer.status_code == 201, answer.text
    made = answer.json()
    assert made["invite_email_sent"] and made["admin"]["email"] == "bfp-pasay.admin2@replit.com"
    assert made["admin"]["full_name"] == "Maria Santos" and made["admin"]["phone"] is None
    [email] = world.messages.emails
    assert (email["to"], email["subject"]) == (
        "maria@example.com", "You're an Admin for bfp-pasay on RepLiT"
    )
    assert "has made you an Admin" in email["text"] and "Admin console at" in email["text"]

    await _set_password(world, "maria@example.com", "a-password-of-mine")
    signed_in = await _sign_in(world, "bfp-pasay.admin2@replit.com", "a-password-of-mine")
    phone = {"Authorization": "Bearer " + signed_in.json()["access_token"]}
    me = (await world.client.get("/auth/me", headers=phone)).json()
    assert me["role"] == "admin" and me["console"]["variant"] == "bfp"
    assert me["console"]["organization"]["id"] == org
    assert "accounts.admins" not in me["console"]["permissions"]


async def test_one_is_switched_off_at_once_and_on_again(world: World) -> None:
    await _addresses(world)
    who = uid("bfp-pasay.admin1")
    signed_in = await _sign_in(world, "bfp-pasay.admin1@replit.com", "right-password")
    console = {"Authorization": "Bearer " + signed_in.json()["access_token"]}
    line = await world.line("bfp-pasay.admin1", console)

    off = await world.post("hub.admin1", f"/admin/admins/{who}/deactivate")
    assert off.status_code == 200 and off.json()["is_active"] is False, off.text
    refused = await world.client.get("/incidents", headers=console)
    assert refused.status_code == 401 and "turned off" in refused.json()["message"]
    assert line.closed
    again = await _sign_in(world, "bfp-pasay.admin1@replit.com", "right-password")
    assert again.status_code == 401 and "turned off" in again.json()["message"]
    # Their colleagues go on.
    assert (await world.get("bfp-pasay.coordinator1", "/incidents")).status_code == 200

    on = await world.post("hub.admin1", f"/admin/admins/{who}/reactivate")
    assert on.status_code == 200 and on.json()["is_active"] is True
    one_device.forget(who)
    again = await _sign_in(world, "bfp-pasay.admin1@replit.com", "right-password")
    assert again.status_code == 200, again.text
    actions = await world.db.fetch("select action from public.audit_logs order by created_at")
    assert [a["action"] for a in actions if a["action"].startswith("user.admin")] == [
        "user.admin_deactivated", "user.admin_reactivated",
    ]


async def test_one_who_forgot_their_password_gets_a_link(world: World) -> None:
    await _addresses(world)
    path = f"/admin/admins/{uid('bfp-pasay.admin1')}/password-link"
    # Where nobody has confirmed an address yet, the hub types one.
    assert (await world.post("hub.admin1", path)).status_code == 400
    answer = await world.post("hub.admin1", path, personal_email="chief@example.com")
    assert answer.status_code == 200, answer.text
    assert answer.json()["sent_to"] == "chief@example.com"
    await _set_password(world, "chief@example.com", "a-password-of-mine")
    signed_in = await _sign_in(world, "bfp-pasay.admin1@replit.com", "a-password-of-mine")
    assert signed_in.status_code == 200, signed_in.text
    before = await _sign_in(world, "bfp-pasay.admin1@replit.com", "right-password")
    assert before.status_code == 401


async def test_the_hub_always_keeps_one(world: World) -> None:
    await _addresses(world)
    answer = await _make(world, await _organization(world, "hub.admin1"))
    second = answer.json()["admin"]
    assert second["email"] == "barangay76.admin2@replit.com"

    own = await world.post("hub.admin1", f"/admin/admins/{uid('hub.admin1')}/deactivate")
    assert (own.status_code, own.json()["error"]) == (409, "own_account")

    await _set_password(world, "maria@example.com", "a-password-of-mine")
    signed_in = await _sign_in(world, second["email"], "a-password-of-mine")
    other = {"Authorization": "Bearer " + signed_in.json()["access_token"]}
    # Each turns the other off at the same moment: the second is off already.
    answers = await asyncio.gather(
        world.post("hub.admin1", f"/admin/admins/{second['id']}/deactivate"),
        world.client.post(f"/admin/admins/{uid('hub.admin1')}/deactivate", headers=other),
    )
    assert sorted(a.status_code for a in answers)[0] == 200, [a.text for a in answers]
    assert sorted(a.status_code for a in answers)[1] in (401, 403)
    rows = await world.db.fetch(
        "select u.is_active, a.banned_until is null as may_sign_in from public.users u "
        "join auth.users a on a.id = u.id where u.id = any($1::uuid[])",
        [uid("hub.admin1"), second["id"]],
    )
    assert sorted((r["is_active"], r["may_sign_in"]) for r in rows) == [
        (False, False), (True, True),
    ]


async def test_an_organization_whose_link_ran_out_gets_its_first(world: World) -> None:
    await _addresses(world)
    org = await world.db.fetchval(
        "insert into public.organizations (name, agency_type, city, is_active) "
        "values ('Hercules Fire Brigade', 'fire_volunteer', 'Pasay', true) returning id"
    )
    answer = await _make(world, str(org))
    assert answer.json()["admin"]["email"] == "hercules-fire-brigade-pasay.admin1@replit.com"
    await world.db.execute("update public.organizations set is_active = false where id = $1", org)
    assert (await _make(world, str(org))).status_code == 409


@pytest.mark.parametrize("who", ["bfp-pasay.admin1", "bfp-pasay.coordinator1", "citizen1"])
async def test_only_the_hub(world: World, who: str) -> None:
    target = uid("fv-pasay.admin1")
    assert (await world.get(who, "/admin/admins")).status_code == 403
    for path in (f"/admin/admins/{target}/deactivate", f"/admin/admins/{target}/password-link"):
        assert (await world.post(who, path)).status_code == 403
    assert await world.db.fetchval("select is_active from public.users where id = $1", target)


async def test_the_list(world: World) -> None:
    listed = (await world.get("hub.admin1", "/admin/admins")).json()
    names = {a["full_name"] for a in listed}
    assert {"hub.admin1", "bfp-pasay.admin1", "bfp-makati.admin1"} <= names
    assert all(a["role"] == "admin" and a["organization_name"] for a in listed)
    edited = await world.client.patch(
        f"/admin/admins/{uid('bfp-pasay.admin1')}", headers=world.signed_in("hub.admin1"),
        json={"full_name": "Maria Santos", "mobile": "0917 123 4567"},
    )
    assert edited.status_code == 200 and edited.json()["full_name"] == "Maria Santos"
    coordinator = uid("bfp-pasay.coordinator1")
    missing = await world.post("hub.admin1", f"/admin/admins/{coordinator}/deactivate")
    assert missing.status_code == 404, "only Admins here"
