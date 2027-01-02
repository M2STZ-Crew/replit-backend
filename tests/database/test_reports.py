"""A fire closes even if a team never sends its report (v1.12.74), on a real database."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
import pytest

from app.core.config import get_settings
from app.integrations.deepseek_ai import SummaryResult
from app.services import ai_summary, ciar, pir_queue
from app.workers.ciar import ciar_tick
from tests.database.world import World, uid


class _Ai:
    """DeepSeek: what it was told, and a narrative."""

    told: list[str] = []

    async def summarize_incident(self, facts: str) -> SummaryResult:
        self.told.append(facts)
        return SummaryResult("deepseek-test", "A narrative.", 1, 1, 0, 2, 0.0, None)


@pytest.fixture(autouse=True)
def ai(monkeypatch: pytest.MonkeyPatch) -> type[_Ai]:
    _Ai.told = []
    monkeypatch.setattr(get_settings(), "deepseek_summarization", "made-up")
    monkeypatch.setattr(ciar, "DeepSeekClient", _Ai)
    for kept in (ciar._running, ciar._failed, ai_summary._started):
        kept.clear()
    return _Ai


@pytest.fixture(autouse=True)
def _the_rule_is_old(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pir_queue, "RULE_FROM", datetime(2026, 1, 1, tzinfo=UTC))


async def _out(world: World, *went: str) -> str:
    """A fire that is out. These went, and BFP Pasay only acknowledged it."""
    fire = await world.fire()
    for who in ("fv-pasay.coordinator1", "bfp-pasay.coordinator1"):
        assert (await world.post(who, f"/incidents/{fire}/accept")).status_code == 200
    for who in went:
        assert (await world.going(who, fire)).status_code == 200
    await world.post(went[0], f"/incidents/{fire}/arrived")
    station = went[0].split(".")[0]
    answer = await world.post(f"{station}.coordinator1", f"/incidents/{fire}/resolve")
    assert answer.status_code == 200, answer.text
    await world.quiet()
    return fire


async def _file(world: World, who: str, fire: str) -> httpx.Response:
    return await world.post(
        who, f"/incidents/{fire}/post-incident-report",
        units=[{"name": "Engine 1"}], driver_name="Juan Cruz", roster=[{"name": "Pedro Reyes"}],
        equipment_taken=["Hose"], notes=f"Said by {who}",
    )


async def _let_off(world: World, who: str, fire: str, team: str, **body: Any) -> httpx.Response:
    return await world.post(
        who, f"/incidents/{fire}/post-incident-report/let-off",
        **{"team_id": str(uid(team)), "reason": "Their truck turned back", **body},
    )


async def _owes(world: World, station: str) -> bool:
    answer = await world.get(f"{station}.coordinator1", "/post-incident-reports/owed")
    assert answer.status_code == 200, answer.text
    return bool(answer.json())


async def _ciar(world: World, fire: str) -> tuple[str, str, str]:
    """The fire's status, its CIAR's state, and what Part V says of missing reports."""
    answer = await world.get("hub.admin1", f"/incidents/{fire}/ciar")
    assert answer.status_code == 200, answer.text
    said = answer.json()
    missing = "; ".join(
        row["text"] for part in said["parts"] for row in part["rows"]
        if row["label"] == "No report from"
    )
    return await world.status(fire), said["state"], missing


async def _a_week_later(world: World, fire: str) -> None:
    async with world.db.transaction():
        await world.db.execute("set local session_replication_role = replica")
        await world.db.execute(
            "update public.areas set reported_at = reported_at - interval '8 days', "
            "verified_at = verified_at - interval '8 days', "
            "en_route_at = en_route_at - interval '8 days', "
            "arrived_at = arrived_at - interval '8 days', "
            "resolved_at = resolved_at - interval '8 days', "
            "post_incident_report_at = post_incident_report_at - interval '8 days' "
            "where id = $1", UUID(fire),
        )


async def test_who_only_acknowledged_owes_no_report(world: World) -> None:
    fire = await _out(world, "fv-pasay.responder1")
    assert await _owes(world, "fv-pasay") and not await _owes(world, "bfp-pasay")
    refused = await _file(world, "bfp-pasay.coordinator1", fire)
    assert (refused.status_code, refused.json()["error"]) == (403, "not_joined")
    assert (await _file(world, "fv-pasay.coordinator1", fire)).status_code == 201
    assert await _ciar(world, fire) == ("closed", "ready", "")


async def test_who_took_going_back_owes_none_either(world: World) -> None:
    fire = await world.fire()
    await world.post("fv-pasay.coordinator1", f"/incidents/{fire}/accept")
    for who in ("fv-pasay.responder1", "bfp-pasay.responder1"):
        await world.going(who, fire)
    await world.post("bfp-pasay.responder1", f"/incidents/{fire}/withdraw")
    await world.post("fv-pasay.coordinator1", f"/incidents/{fire}/resolve")
    assert await _owes(world, "fv-pasay") and not await _owes(world, "bfp-pasay")


async def test_the_central_hub_lets_a_team_off_and_says_why(world: World, ai: type[_Ai]) -> None:
    fire = await _out(world, "fv-pasay.responder1", "bfp-pasay.responder1")
    assert (await _file(world, "fv-pasay.coordinator1", fire)).status_code == 201
    [waiting] = (await world.get("hub.admin1", f"/incidents/{fire}")).json()["pir_waiting"]
    assert waiting == {"team_id": str(uid("bfp-pasay")), "name": "bfp-pasay"}
    assert (await _ciar(world, fire))[:2] == ("post_incident_report", "waiting")

    for who in ("fv-pasay.admin1", "bfp-pasay.admin1", "bfp-pasay.coordinator1"):
        assert (await _let_off(world, who, fire, "bfp-pasay")).status_code == 403
    assert (await _let_off(world, "hub.admin1", fire, "bfp-pasay", reason=" ")).status_code == 422
    # Theirs is in already.
    refused = await _let_off(world, "hub.admin1", fire, "fv-pasay")
    assert (refused.status_code, refused.json()["error"]) == (409, "not_waiting")

    answer = await _let_off(world, "hub.admin1", fire, "bfp-pasay")
    assert answer.status_code == 200, answer.text
    why = "bfp-pasay: let off by the central hub, Their truck turned back"
    assert await _ciar(world, fire) == ("closed", "ready", why)
    assert "No report from bfp-pasay: let off by the central hub" in ai.told[-1]
    assert not await _owes(world, "bfp-pasay")
    assert await world.db.fetchval(
        "select metadata ->> 'reason' from public.audit_logs "
        "where action = 'incident.report_let_off'"
    ) == "Their truck turned back"


async def test_a_fire_without_any_report_closes_too(world: World, ai: type[_Ai]) -> None:
    fire = await _out(world, "fv-pasay.responder1")
    assert (await _let_off(world, "hub.admin1", fire, "fv-pasay")).status_code == 200
    assert (await _ciar(world, fire))[:2] == ("closed", "ready")
    assert "Post-Incident Reports: none filed\n" in ai.told[-1]
    # It is in nobody's tray, and in the list of CIARs.
    assert not await _owes(world, "fv-pasay") and not await _owes(world, "bfp-pasay")
    [listed] = (await world.get("hub.admin1", "/ai-summaries")).json()
    assert (listed["area_id"], listed["state"], listed["teams"]) == (fire, "ready", [])
    assert listed["last_filed_at"] == listed["generated_at"]


@pytest.mark.parametrize("filed", [False, True])
async def test_after_a_week_nobody_is_waited_for(world: World, filed: bool) -> None:
    fire = await _out(world, "fv-pasay.responder1", "bfp-pasay.responder1")
    if filed:
        await _file(world, "fv-pasay.coordinator1", fire)
    await ciar_tick()
    assert await world.status(fire) == "post_incident_report"
    await _a_week_later(world, fire)
    await ciar_tick()
    late = "bfp-pasay: none came within 7 days after the fire was out"
    missing = late if filed else f"{late}; {late.replace('bfp', 'fv')}"
    assert await _ciar(world, fire) == ("closed", "ready", missing)
    assert await world.db.fetchval(
        "select count(*) from public.audit_logs "
        "where action = 'incident.report_let_off' and actor_user_id is null"
    ) == (1 if filed else 2)


async def test_a_fire_from_before_the_rule_has_a_week_from_then(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    fire = await _out(world, "fv-pasay.responder1")
    await _a_week_later(world, fire)
    yesterday = datetime.now(UTC) - timedelta(days=1)
    monkeypatch.setattr(pir_queue, "RULE_FROM", yesterday)
    await ciar_tick()
    said = (await world.get("hub.admin1", f"/incidents/{fire}")).json()
    assert said["status"] == "post_incident_report"
    assert datetime.fromisoformat(said["pir_waits_until"]) == yesterday + timedelta(days=7)
    monkeypatch.setattr(pir_queue, "RULE_FROM", yesterday - timedelta(days=7))
    await ciar_tick()
    assert await world.status(fire) == "closed"


async def test_it_says_until_when_it_waits(world: World) -> None:
    async def until(who: str = "bfp-pasay.coordinator1") -> tuple[datetime | None, datetime]:
        answer = await world.get(who, f"/incidents/{fire}")
        assert answer.status_code == 200, answer.text
        said = answer.json()
        waits = said["pir_waits_until"]
        since = datetime.fromisoformat(said["post_incident_report_at"])
        return waits and datetime.fromisoformat(waits), since

    fire = await _out(world, "fv-pasay.responder1")
    waits, since = await until()
    assert waits == since + timedelta(days=7)
    await world.db.execute("update public.areas set is_practice = true where id = $1", UUID(fire))
    assert (await until("testing.coordinator1"))[0] is None
    await world.db.execute("update public.areas set is_practice = false where id = $1", UUID(fire))
    await _file(world, "fv-pasay.coordinator1", fire)
    assert (await until())[0] is None


async def test_a_testing_fire_waits_as_long_as_it_likes(world: World) -> None:
    fire = await _out(world, "fv-pasay.responder1")
    await world.db.execute("update public.areas set is_practice = true where id = $1", UUID(fire))
    await _a_week_later(world, fire)
    await ciar_tick()
    assert await world.status(fire) == "post_incident_report"


@pytest.mark.parametrize("filed", [False, True])
async def test_a_suspended_team_owes_none(world: World, filed: bool) -> None:
    fire = await _out(world, "fv-pasay.responder1", "bfp-pasay.responder1")
    if filed:
        await _file(world, "bfp-pasay.coordinator1", fire)
    await world.post(
        "hub.admin1", f"/affiliates/organizations/{uid('fv-pasay')}/suspend", reason="misconduct"
    )
    await ciar_tick()
    if not filed:
        # The other still does, and closes it.
        assert await world.status(fire) == "post_incident_report"
        await _file(world, "bfp-pasay.coordinator1", fire)
    assert await _ciar(world, fire) == (
        "closed", "ready", "fv-pasay: its organization is suspended"
    )


async def test_a_late_report_is_kept_beside_the_locked_ciar(world: World, ai: type[_Ai]) -> None:
    fire = await _out(world, "fv-pasay.responder1", "bfp-pasay.responder1")
    await _file(world, "fv-pasay.coordinator1", fire)
    await _let_off(world, "hub.admin1", fire, "bfp-pasay")
    written = len(ai.told)
    assert (await _file(world, "bfp-pasay.coordinator1", fire)).status_code == 201
    await ciar_tick()
    assert await _ciar(world, fire) == (
        "closed", "ready", "bfp-pasay: let off by the central hub, Their truck turned back"
    )
    assert len(ai.told) == written
    reports = await world.get("hub.admin1", f"/incidents/{fire}/post-incident-reports")
    assert len(reports.json()) == 2
    assert (await world.get("hub.admin1", "/ai-summaries")).json()[0]["state"] == "ready"


async def test_a_report_that_comes_as_the_team_is_let_off_counts(world: World) -> None:
    for _ in range(3):
        fire = await _out(world, "fv-pasay.responder1")
        filed, let_off = await asyncio.gather(
            _file(world, "fv-pasay.coordinator1", fire),
            _let_off(world, "hub.admin1", fire, "fv-pasay"),
        )
        await ciar_tick()
        assert filed.status_code == 201 and let_off.status_code in (200, 409)
        assert (await _ciar(world, fire))[:2] == ("closed", "ready")
        assert await world.db.fetchval(
            "select count(*) from public.ai_summaries where area_id = $1", UUID(fire)
        ) == 1
        await world.db.execute("update public.reports set reporter_id = null")
