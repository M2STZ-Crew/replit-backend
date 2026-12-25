"""The Post-Incident Report's scene profile (v1.12.57; hermetic).

Figma COO-13 to 13c: the captain ticks the smoke and the signs the team saw,
and checks the water it used and the backup that arrived, which are filled in
from the records. An app from before it can still file.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, get_args
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api.deps import get_current_user, get_database
from app.api.routes import post_incident_reports
from app.main import app
from app.schemas.auth import AuthenticatedUser
from app.schemas.post_incident_report import (
    PostIncidentReportCreate,
    SceneSign,
    SmokeColour,
)
from app.services import incident_records
from app.services.fire_type import fire_type_text
from tests.test_pir_per_team import _AREA, _BODY, _captain, _Db, _row, _State

_ORG = uuid4()
_NOW = datetime(2026, 11, 28, 14, 2, tzinfo=UTC)
_MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "supabase"
    / "migrations"
    / "20261224090000_console_features.sql"
).read_text(encoding="utf-8")

_HYDRANT = {
    "source_type": "hydrant",
    "name": "H-074 \u00b7 Taft Avenue hydrant",
    "worked": True,
    "recorded_by": "J. Pineda",
}
_SCENE = {
    "smoke_colours": ["grey_white"],
    "scene_signs": ["electrical_arcing"],
    "water_used": [_HYDRANT],
    "backup_arrived": [{"name": "BFP Pasay", "agency": "bfp", "units": 2}],
}


# --------------------------------------------------------------------------- #
# The form
# --------------------------------------------------------------------------- #
def test_the_scene_profile_may_be_left_out() -> None:
    """The app before v1.12.57 sends none of it, and must still file."""
    report = PostIncidentReportCreate.model_validate(_BODY)
    assert report.smoke_colours == [] and report.scene_signs == []
    assert report.water_used == [] and report.backup_arrived == []


def test_each_tick_is_kept_once_in_the_form_s_order() -> None:
    report = PostIncidentReportCreate.model_validate(
        {
            **_BODY,
            "smoke_colours": ["other", "thick_black", "other"],
            "scene_signs": ["electrical_arcing", "lpg_explosion"],
        }
    )
    assert report.smoke_colours == ["thick_black", "other"]
    assert report.scene_signs == ["lpg_explosion", "electrical_arcing"]


@pytest.mark.parametrize(
    "scene",
    [
        {"smoke_colours": ["purple"]},
        {"scene_signs": ["ghosts"]},
        {"water_used": [{**_HYDRANT, "worked": "80%"}]},
        {"water_used": [{**_HYDRANT, "source_type": "puddle"}]},
        {"backup_arrived": [{"name": "  "}]},
        {"backup_arrived": [{"name": "BFP Pasay", "units": 0}]},
    ],
)
def test_what_the_form_cannot_offer_is_refused(scene: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        PostIncidentReportCreate.model_validate({**_BODY, **scene})


@pytest.mark.parametrize(
    ("before", "after", "worked"),
    [(80, 20, True), (80, 0, True), (None, 40, True), (None, 0, False), (None, None, None)],
)
def test_a_report_with_percentages_says_whether_each_source_worked(
    before: int | None, after: int | None, worked: bool | None
) -> None:
    """From app 2.0.3, or filed before v1.12.60."""
    used = {k: v for k, v in _HYDRANT.items() if k != "worked"}
    used |= {"before_pct": before, "after_pct": after}
    report = PostIncidentReportCreate.model_validate({**_BODY, "water_used": [used]})
    assert report.water_used[0].worked is worked
    assert "after_pct" not in report.water_used[0].model_dump()


def test_the_choices_are_the_database_s() -> None:
    sql = " ".join(_MIGRATION.split())
    for column, choices in (("smoke_colours", SmokeColour), ("scene_signs", SceneSign)):
        listed = ", ".join(f"'{c}'" for c in get_args(choices))
        assert f"{column} <@ array[{listed}]::text[]" in sql
        # Older reports have none, and the database never holds a null.
        assert f"{column} text[] not null default '{{}}'::text[]" in sql
    # And every choice has the words the CIAR prints.
    assert set(get_args(SmokeColour)) == set(incident_records.SMOKE)
    assert set(get_args(SceneSign)) == set(incident_records.SIGN)


# --------------------------------------------------------------------------- #
# Filing it, and reading it back
# --------------------------------------------------------------------------- #
@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    async def _nothing(*_a: Any, **_k: Any) -> None:
        return None

    for name in ("finish_incident_change", "summarize_in_background", "record_audit"):
        monkeypatch.setattr(post_incident_reports, name, _nothing)
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _as(user: AuthenticatedUser, db: Any) -> None:
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_database] = lambda: db


def test_the_scene_profile_is_stored_with_the_report(client: TestClient) -> None:
    state = _State("post_incident_report", joined=[_ORG])
    _as(_captain(_ORG), _Db(state))
    sent = client.post(f"/incidents/{_AREA}/post-incident-report", json={**_BODY, **_SCENE})
    assert sent.status_code == 201, sent.text

    smoke, signs, water, backup = state.inserted[19:23]
    assert (smoke, signs) == (["grey_white"], ["electrical_arcing"])
    assert json.loads(water)[0] | _HYDRANT == json.loads(water)[0]
    assert json.loads(backup)[0]["units"] == 2


def test_a_filed_source_has_the_map_s_name_not_the_app_s(client: TestClient) -> None:
    """An app before 2.0.5 calls a hydrant by its city (v1.12.61)."""
    source = uuid4()

    class _Map(_Db):
        async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
            if "unnest($2::text[], $3::uuid[])" in query:
                assert args == (_AREA, ["hydrant", "body_of_water"], [source, None])
                return [{"n": 1, "name": "Fire hydrant, 225 m from the fire"}]
            return await super().fetch(query, *args)

    state = _State("post_incident_report", joined=[_ORG])
    _as(_captain(_ORG), _Map(state))
    used = [
        {"source_type": "hydrant", "source_id": str(source), "name": "Pasig City", "worked": True},
        # Not on the map: the captain's words are all there is.
        {"source_type": "body_of_water", "name": "A neighbour's pool"},
    ]
    sent = client.post(
        f"/incidents/{_AREA}/post-incident-report", json={**_BODY, "water_used": used}
    )
    assert sent.status_code == 201, sent.text
    water = json.loads(state.inserted[21])
    assert [w["name"] for w in water] == [
        "Fire hydrant, 225 m from the fire", "A neighbour's pool",
    ]
    assert water[0]["source_id"] == str(source) and water[0]["worked"] is True


def test_a_report_reads_back_with_its_scene_and_its_incident(client: TestClient) -> None:
    class _Filed(_Db):
        async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
            row = _row(_ORG) | {
                "reference": "IR-2026-00142",
                "place_line": "F. Victor Street, Barangay 76",
                "area_status": "post_incident_report",
                "fire_type": "structural",
                "fire_subtype": "residential",
                "smoke_colours": ["grey_white"],
                "scene_signs": ["electrical_arcing"],
                # asyncpg hands a JSON column over as text.
                "water_used": json.dumps([_HYDRANT]),
                "backup_arrived": json.dumps(_SCENE["backup_arrived"]),
            }
            return [row, _row(uuid4())]

    _as(_captain(_ORG), _Filed(_State("post_incident_report")))
    new, old = client.get(f"/incidents/{_AREA}/post-incident-reports").json()
    assert new["reference"] == "IR-2026-00142"
    assert new["area_status"] == "post_incident_report", "sent; its CIAR is being written"
    assert new["water_used"][0]["name"] == _HYDRANT["name"]
    assert new["backup_arrived"][0]["name"] == "BFP Pasay"
    # One filed before v1.12.57 has none of it, and says so with empty lists.
    assert old["reference"] is None
    assert old["smoke_colours"] == [] and old["water_used"] == []


# --------------------------------------------------------------------------- #
# What the form is filled in with
# --------------------------------------------------------------------------- #
class _Records:
    """The readings and arrivals on record for one incident, and the teams that
    joined it: none, so one report is enough and any captain may send it."""

    def __init__(self, joined: tuple[UUID, ...] = (), waiting: tuple[str, ...] = ()) -> None:
        self.asked: list[tuple[Any, ...]] = []
        self.joined = joined
        self.waiting = waiting

    async def fetchval(self, _query: str, *_args: Any) -> Any:
        return True  # visible to the caller's agency

    async def fetchrow(self, _query: str, *_args: Any) -> dict[str, Any]:
        return {"expected": self.joined, "filed": (), "waiting_names": self.waiting}

    async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
        self.asked.append((query, args))
        if "water_readings" in query:
            return [
                {
                    "source_type": "hydrant",
                    "source_id": uuid4(),
                    "name": "H-074 \u00b7 Taft Avenue hydrant",
                    "worked": True,
                    "recorded_by": "J. Pineda",
                    "recorded_at": _NOW,
                }
            ]
        return [
            _answered("BFP Pasay", "bfp", went=2, arrived=2),
            _answered("Barangay 76 Medical", "medical", went=1, arrived=0),
            _answered("Pasay Police", "police", went=0, arrived=0),
        ]


def _answered(name: str, agency: str, *, went: int, arrived: int) -> dict[str, Any]:
    return {
        "organization_id": uuid4(),
        "name": name,
        "agency": agency,
        "went": went,
        "arrived": arrived,
    }


def test_the_form_is_filled_in_from_the_records(client: TestClient) -> None:
    captain, db = _captain(_ORG), _Records()
    _as(captain, db)
    body = client.get(f"/incidents/{_AREA}/post-incident-report/prefill").json()

    water = body["water_used"][0]
    assert (water["name"], water["worked"], water["recorded_by"]) == (
        "H-074 \u00b7 Taft Avenue hydrant", True, "J. Pineda",
    )
    # Ticked at first only when a unit of it arrived.
    assert [(b["name"], b["units"], b["arrived"]) for b in body["backup"]] == [
        ("BFP Pasay", 2, True),
        ("Barangay 76 Medical", 1, False),
        ("Pasay Police", None, False),
    ]
    # This team's own readings, and every organisation but the captain's own.
    assert db.asked[0][1] == (_AREA, _ORG, captain.id)
    assert db.asked[1][1] == (_AREA, _ORG)


def test_a_team_that_did_not_join_hears_so_before_the_form(client: TestClient) -> None:
    db = _Records(joined=(uuid4(),), waiting=("BFP Pasay",))
    _as(_captain(_ORG), db)
    response = client.get(f"/incidents/{_AREA}/post-incident-report/prefill")
    assert response.status_code == 403
    assert response.json()["error"] == "not_joined"
    assert response.json()["details"] == {"waiting_on": ["BFP Pasay"]}
    assert db.asked == []

    _as(_captain(_ORG), _Records(joined=(_ORG,)))
    assert client.get(f"/incidents/{_AREA}/post-incident-report/prefill").status_code == 200


@pytest.mark.parametrize(
    "user",
    [
        AuthenticatedUser(id=uuid4(), role="response_team", agency_type="fire_volunteer"),
        AuthenticatedUser(id=uuid4(), role="sub_admin", agency_type="police"),
        AuthenticatedUser(id=uuid4(), role="admin"),
    ],
)
def test_only_who_files_the_report_gets_it_filled_in(
    client: TestClient, user: AuthenticatedUser
) -> None:
    db = _Records()
    _as(user, db)
    response = client.get(f"/incidents/{_AREA}/post-incident-report/prefill")
    assert response.status_code == 403
    assert db.asked == []


# --------------------------------------------------------------------------- #
# In words
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("kind", "subtype", "said"),
    [
        ("structural", "residential", "Structural \u2014 Residential"),
        ("grass", None, "Grass"),
        (None, None, None),
    ],
)
def test_the_fire_type_in_words(kind: str | None, subtype: str | None, said: str | None) -> None:
    assert fire_type_text(kind, subtype) == said


def test_an_organization_id_is_a_link_not_a_name() -> None:
    report = PostIncidentReportCreate.model_validate(
        {**_BODY, "backup_arrived": [{"organization_id": str(_ORG), "name": "BFP Pasay"}]}
    )
    assert report.backup_arrived[0].organization_id == UUID(str(_ORG))
