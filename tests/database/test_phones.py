"""Whose phone would ring (v1.12.74): an Admin's lists say it.

On 31 December 2026 none of the 19 coordinators and responders had a phone signed in,
and no page said so. A station's Admin sees it beside each one now.
"""

from __future__ import annotations

import pytest

from tests.database.world import World, uid

WHO = "bfp-pasay.coordinator1"


async def _phone(world: World, name: str = WHO) -> str:
    """What the Accounts page says of them, from both places it reads."""
    org = uid("bfp-pasay")
    role = "coordinators" if "coordinator" in name else "responders"
    said = set()
    for path in (f"/admin/{role}", f"/organizations/{org}/personnel"):
        people = (await world.get("bfp-pasay.admin1", path)).json()
        said.add(next(p["phone"] for p in people if p["id"] == str(uid(name))))
    assert len(said) == 1
    return said.pop()


@pytest.mark.parametrize("who", [WHO, "bfp-pasay.responder1"])
@pytest.mark.parametrize(
    ("change", "phone"),
    [
        # An app before 2.0.17 doesn't say whether its alerts are on.
        ("alerts_on = null", "rings"),
        ("alerts_on = true", "rings"),
        ("alerts_on = false", "quiet"),
        # Signed out, or the app is gone from it.
        ("is_active = false", "none"),
        ("alerts_on = false, is_active = false", "none"),
    ],
)
async def test_an_admin_sees_whose_phone_would_ring(
    world: World, who: str, change: str, phone: str
) -> None:
    await world.db.execute(
        f"update public.device_tokens set {change} where user_id = $1", uid(who)
    )
    assert await _phone(world, who) == phone


async def test_one_phone_that_rings_is_enough(world: World) -> None:
    await world.db.execute(
        "update public.device_tokens set alerts_on = false where user_id = $1", uid(WHO)
    )
    await world.db.execute(
        "insert into public.device_tokens (user_id, fcm_token, platform, alerts_on) "
        "values ($1, 'tok-second', 'android', true)",
        uid(WHO),
    )
    assert await _phone(world) == "rings"


async def test_signing_in_on_a_phone_is_all_it_takes(world: World) -> None:
    await world.db.execute("delete from public.device_tokens where user_id = $1", uid(WHO))
    assert await _phone(world) == "none"
    phone = {"fcm_token": "tok-new-phone", "platform": "android", "app_version": "2.0.17"}
    await world.post(WHO, "/devices", **phone, alerts_on=False)
    assert await _phone(world) == "quiet"
    await world.post(WHO, "/devices", **phone, alerts_on=True)
    assert await _phone(world) == "rings"
    await world.client.delete("/devices/tok-new-phone", headers=world.signed_in(WHO))
    assert await _phone(world) == "none"
