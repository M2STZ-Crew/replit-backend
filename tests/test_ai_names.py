"""What the AI abroad reads of people in a CIAR: codes (v1.12.75)."""

from __future__ import annotations

import pytest

from app.services.ai_names import Codes

ON_RECORD = ["Maria P. Santos", "Jose Rizal Jr.", "Ana Reyes"]


@pytest.mark.parametrize(
    ("typed", "gone"),
    [
        ("Victim Juan Dela Cruz, 45, was brought to PGH.", ["Juan", "Cruz"]),
        ("We carried Juan dela Cruz Jr. out. He was awake.", ["Juan", "Cruz"]),
        ("Si Aling Nena ay nasa loob. Nailigtas namin si Pedro.", ["Nena", "Pedro"]),
        ("The owner, Mr. Lim, called 0917 123 4567 and (02) 8123-4567.", ["Lim", "0917", "8123"]),
        ("Write to lim.store@example.com for the papers.", ["lim.store"]),
        ("Santos was burned. maria p. santos was first to report.", ["Santos", "santos"]),
        ("The house of Ana reyes burned down.", ["Ana", "reyes"]),
        ("VICTIM JUAN DELA CRUZ BROUGHT TO PGH", ["JUAN", "CRUZ"]),
        ("victim juan dela cruz brought to the hospital", ["juan", "cruz"]),
        ("Old man Be\u00f1ito and \u00d1i\u00f1o Ramos helped us.", ["Be\u00f1ito", "Ramos"]),
    ],
)
def test_nobody_in_what_a_captain_typed_goes(typed: str, gone: list[str]) -> None:
    codes = Codes(ON_RECORD)
    sent = codes.text(typed) or ""
    assert not [word for word in gone if word in sent], sent
    assert codes.put_back(sent) == typed


@pytest.mark.parametrize(
    "typed",
    [
        "The fire began in the kitchen. Strong wind carried it on.\nOne hose line was used.",
        "Help from BFP and PNP came at 9:45 PM. An LPG tank exploded, 2 houses burned.",
        "Sunog sa ikalawang palapag. Walang nasaktan.",
        "", None,
    ],
)
def test_what_names_nobody_goes_as_it_is(typed: str | None) -> None:
    assert Codes(ON_RECORD).text(typed) == typed


def test_one_person_has_one_code_and_gets_their_name_back() -> None:
    codes = Codes(ON_RECORD)
    assert codes.name("Ana Reyes") == codes.name("ana  reyes") == "[NAME-1]"
    assert codes.name("Jose Rizal Jr.") == "[NAME-2]"
    assert codes.text("Ana Reyes opened the door.") == "[NAME-1] opened the door."
    # However the model writes them; one it made up names nobody.
    told = "[NAME-1] filed it. Name-2's crew went with [name-1], and [NAME-9] stayed."
    assert codes.put_back(told) == (
        "Ana Reyes filed it. Jose Rizal Jr.'s crew went with Ana Reyes, and a person stayed."
    )
    assert codes.name(None) is None
