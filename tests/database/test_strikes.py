"""Prank strikes when only one person may review them (v1.12.74): whoever gave a
strike leaves the second check and the appeal to another reviewer for three days,
then may decide too, and a strike nobody confirmed is gone after thirty."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import httpx
import pytest

from app.db.session import database
from app.services import report_strikes
from tests.database.world import World

HUB = "hub.admin1"


def _done(answer: httpx.Response) -> Any:
    assert answer.is_success, answer.text
    return answer.json()


async def _strike(world: World, **how: Any) -> tuple[str, str]:
    """The hub's Admin rejects a fire as a prank: the fire and its strike."""
    fire = await world.fire()
    _done(await world.post(
        HUB, f"/incidents/{fire}/reject", reason="The photo is from the internet.",
        prank=True, **how,
    ))
    strike = await world.db.fetchval(
        "select id from public.report_strikes where area_id = $1", UUID(fire)
    )
    assert strike is not None
    return fire, str(strike)


async def _days_pass(world: World, strike: str, days: float) -> None:
    await world.db.execute(
        "update public.report_strikes set given_at = given_at - $2 * interval '1 day', "
        "starts_at = starts_at - $2 * interval '1 day', "
        "appealed_at = appealed_at - $2 * interval '1 day' where id = $1",
        UUID(strike), days,
    )


async def _logged(world: World, action: str) -> bool | None:
    """Whether the log says that whoever gave it decided; None when nobody did."""
    return await world.db.fetchval(
        "select coalesce((metadata ->> 'by_giver')::boolean, false) "
        "from public.audit_logs where action = $1", action,
    )


@pytest.mark.parametrize("decision", ["overturned", "upheld"])
async def test_the_only_reviewer_can_answer_an_appeal_after_three_days(
    world: World, decision: str
) -> None:
    _, strike = await _strike(world)
    _done(await world.post(
        "citizen1", f"/report-strikes/me/{strike}/appeal", text="I saw the smoke myself."
    ))
    answer = f"/report-strikes/{strike}/appeal-decision"
    refused = await world.post(HUB, answer, decision=decision, note="Looked again.")
    assert (refused.status_code, refused.json()["error"]) == (403, "same_reviewer")

    await _days_pass(world, strike, 3)
    [waiting] = _done(await world.get(HUB, "/report-strikes?view=appeals"))
    assert waiting["given_by_me"] and waiting["giver_may_decide_from"]
    decided = _done(await world.post(HUB, answer, decision=decision, note="Looked again."))
    assert decided["appeal_state"] == decision
    assert await _logged(world, f"report_strike.appeal_{decision}") is True


async def test_a_serious_case_gets_its_second_check_from_the_only_reviewer(world: World) -> None:
    _, strike = await _strike(world, serious=True)
    refused = await world.post(HUB, f"/report-strikes/{strike}/confirm")
    assert (refused.status_code, refused.json()["error"]) == (403, "same_reviewer")
    await _days_pass(world, strike, 3)
    _done(await world.post(HUB, f"/report-strikes/{strike}/confirm"))
    assert await _logged(world, "report_strike.confirm") is True


async def test_another_reviewer_decides_at_once(world: World) -> None:
    fire = await world.fire()
    await world.post("fv-pasay.coordinator1", f"/incidents/{fire}/accept")
    await world.going("fv-pasay.coordinator1", fire)
    _done(await world.post(
        "fv-pasay.coordinator1", f"/incidents/{fire}/reject",
        reason="Nothing burned here.", prank=True, serious=True,
    ))
    strike = await world.db.fetchval("select id from public.report_strikes")
    _done(await world.post(HUB, f"/report-strikes/{strike}/confirm"))
    assert await _logged(world, "report_strike.confirm") is False


async def test_a_strike_nobody_confirmed_is_gone_after_thirty_days(world: World) -> None:
    _, strike = await _strike(world, serious=True)
    await _days_pass(world, strike, 29)
    assert await report_strikes.purge(database) == 0
    await _days_pass(world, strike, 1)
    # Before the hourly clean-up it no longer counts either.
    standing = _done(await world.get("citizen1", "/report-strikes/me"))
    assert standing["can_report"] and standing["step"] == 0
    assert await report_strikes.purge(database) == 1
    assert await world.db.fetchval("select count(*) from public.report_strikes") == 0
