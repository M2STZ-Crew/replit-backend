"""Nobody's name, phone number or email goes to the AI (v1.12.75).

DeepSeek writes the narrative of the CIAR from the facts on record
(app/services/ai_summary.py), on servers abroad. It reads a code in place of each
person, "[NAME-3]", and ``put_back`` sets the names into the narrative it sends back.

Who went, and which citizens reported, is known. In what a captain typed anybody may be
named, and there every word with a capital letter that doesn't just begin a sentence is
taken for a name: a street that gets a code as well comes back like the rest.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from re import Match

_CODE = re.compile(r"\[?\b(?:NAME|TEXT)-(\d+)\b\]?", re.IGNORECASE)
_CONTACT = re.compile(
    r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"  # an email address
    r"|(?<![\w\[-])\+?\(?\d(?:[\s().-]{0,2}\d){6,}(?!\w)"  # seven digits or more
)
_SHORT = r"(?:Jr|Sr|St|Sta|Sto|Ma|Mr|Mrs|Ms|Dr|Engr|Atty|Capt|Brgy)\."
_CAPITAL = rf"(?:[A-ZÑ]\.|{_SHORT}|[A-ZÑ][\w'’-]*)"
# "Santos", "Maria P. Santos", "Juan dela Cruz Jr."
_RUN = re.compile(
    rf"(?<![\w\[-]){_CAPITAL}(?:[ \t]+(?:(?:de|del|dela|delos|la|los|ng|y)[ \t]+)*{_CAPITAL})*"
)
_ACRONYMS = re.compile(r"[A-Z]{2,5}(?:\s+[A-Z]{2,5})*")
# What begins a sentence and is nobody, in English and Tagalog.
_BEGINNINGS = frozenset(
    "a after all an and as at because before both but by due during each fire first for from "
    "he her his in it its my no none not on once one our second she since some the their then "
    "there these they this those three two under upon we when while with "
    "ang at ay dahil dalawa dalawang habang hindi isa isang kami kay kaya kina lahat may mayroon "
    "mga nang ng ngunit ni nina noong nung pagdating pagkatapos para sa si siya sila sina "
    "sunog tatlo tatlong wala walang".split()
)


def _plain(name: str) -> str:
    return " ".join(name.split()).casefold()


class Codes:
    """The codes of one CIAR, and what each stands for."""

    def __init__(self, people: Iterable[str | None] = ()) -> None:
        self._said: list[str] = []
        self._code_of: dict[str, str] = {}
        names = {_plain(p) for p in people if p and len(p.strip()) > 2}
        self._words = {w for name in names for w in name.split() if len(w) > 2}
        longest_first = sorted(names, key=len, reverse=True)
        self._people = (
            re.compile(
                r"(?<!\w)(?:"
                + "|".join(r"\s+".join(map(re.escape, n.split())) for n in longest_first)
                + r")(?!\w)",
                re.IGNORECASE,
            )
            if names
            else None
        )

    def name(self, said: str | None) -> str | None:
        """The code of somebody on record, the same each time."""
        return self._code("NAME", said) if said and said.strip() else said

    def text(self, typed: str | None) -> str | None:
        """What somebody typed, without the people in it."""
        if not typed or not typed.strip():
            return typed
        letters = [c for c in typed if c.isalpha()]
        capitals = sum(c.isupper() for c in letters)
        if letters and not 0 < capitals <= 0.6 * len(letters):
            # All in capitals or none: a name looks like any other word, so none of
            # it goes.
            return self._code("TEXT", typed)
        typed = _CONTACT.sub(lambda m: self._code("NAME", m[0]), typed)
        if self._people is not None:
            typed = self._people.sub(lambda m: self._code("NAME", m[0]), typed)
        return _RUN.sub(self._in_a_sentence, typed)

    def put_back(self, answer: str) -> str:
        """The AI's text, naming them again."""

        def said(code: Match[str]) -> str:
            number = int(code[1])
            return self._said[number - 1] if 0 < number <= len(self._said) else "a person"

        return _CODE.sub(said, answer)

    def _code(self, kind: str, said: str) -> str:
        key = f"{kind} {_plain(said)}"
        if key not in self._code_of:
            self._said.append(said)
            self._code_of[key] = f"[{kind}-{len(self._said)}]"
        return self._code_of[key]

    def _in_a_sentence(self, run: Match[str]) -> str:
        said, kept = run[0], ""
        before = run.string[: run.start()].rstrip(" \t\"'“‘(")
        if not before or before[-1] in ".!?:;\n\r-–—•*":
            first, _, rest = said.partition(" ")
            one_word = not rest and _plain(first) not in self._words
            if one_word or _plain(first) in _BEGINNINGS:
                kept, said = (f"{first} " if rest else first), rest
        if not said or _ACRONYMS.fullmatch(said):
            return kept + said
        return kept + self._code("NAME", said)
