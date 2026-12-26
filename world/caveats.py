"""What does not add up in a claim World still shows (ADR 0145).

The musical rules Door leaves to a reader (specification D-24 and D-25) are
checked by the module of each contract. A check runs in one of two ways:

- **strictly**, by default: the first broken rule raises. A tool checks its
  own claim so before it proposes it, and a computation that needs the rule
  asks so before it relies on it.
- **noting**, inside `noting()`: a broken musical rule is kept as a caveat and
  the check goes on, so World shows the claim as written and says what is
  wrong with it. Anything but a musical rule raises as before.

A caveat is `{"rule", "at", "says", "withholds"?}`: which rule, a JSON Pointer
into the payload, the reason in words, and, where something cannot be worked
out from the claim as written, what World leaves blank. `RULES` lists every
rule and what it withholds. Standard library only.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Iterator

# Each rule's name, and what a claim that breaks it cannot say (None: nothing
# is withheld, and the caveat is only a remark). A reader may key its own
# words on a name, so a name never changes its meaning.
RULES: dict[str, str | None] = {
    "chord_tones": None,          # an uncertain tone that is also certain, or groups out of order
    "voicing": None,              # a voicing that disagrees with its chord's bass or tones
    "spelling": None,             # note names that do not spell the key's notes; World names them itself
    "grouping": None,             # a bar's groups do not add up to its numerator
    "beats": None,                # a bar's own beats are too few, too many, or not inside it in order
    "order": None,                # something listed out of written order
    "pulse": None,                # a regrouping whose pulse does not move
    "placed": None,               # a placed bar unlike the written bar it was placed from
    "tempo_change": "tempo_change",      # a modulation that joins no two adjacent bars
    "chord_position": "chord_position",  # a chord at or past its bar's end, or not after the one before it
    "repeats": "played_order",    # endings that do not fit their repeat or its passes
    "jump": "played_order",       # a jump that cannot be followed
    "jump_words": "played_order", # a jump in words this reader does not know (form version 3)
    "bar_placement": "bar_placement",    # a tune that does not fit the bars it is laid on
    "passes": "passes",           # passes the repeats do not have
    "word_placement": "word_placement",  # words that share or cross notes, or are on no note
    "anchor": "anchor",           # a section, chord entry or bar that the claim it pins does not have
    # Notes version 2, grooves and lead sheets (ADR 0145).
    "track": None,                # a track World does not know, or a bass stem's part that says no bass
    "arrangement": None,          # an arrangement of no document
    "part_source": None,          # a part said to be read from two sources
    "pitch": "pitch",             # a pitch out of range, or a note that does not say whether it has one
    "cents": "cents",             # cents with nothing to count from, or out of range
    "velocity": None,             # a loudness outside 1 to 127
    "articulation": None,         # marks World does not know, repeated, or measured by a machine
    "confidence": "confidence",   # a confidence with no scale, a scale with none, or no number
    "strings": "strings",         # open strings or a capo that no instrument has, or no document states
    "written_place": "written_place",  # a place in a document that is not pinned, or that no document has
    "sample_rate": None,          # a groove that states another rate than its recording's; its bars are counted
    "groove_bars": "figure",      # bars the pinned meter does not have, or has no times for
    "groove_length": None,        # a groove of more than 32 bars
    "unread_notes": "notes",      # a groove or a tune's span where its notes claim read nothing
    "select": "line",             # which note to follow, in a word World does not know
    "sketch": None,               # a lead sheet whose tune is not finished
}

_noted: ContextVar[list[dict[str, Any]] | None] = ContextVar("noted", default=None)


@contextmanager
def noting() -> Iterator[list[dict[str, Any]]]:
    """Keep broken musical rules in the list given, rather than raise them."""
    found: list[dict[str, Any]] = []
    token = _noted.set(found)
    try:
        yield found
    finally:
        _noted.reset(token)


@contextmanager
def pinned() -> Iterator[None]:
    """Check a claim this one pins. What does not add up in it is its own
    caveat, never this claim's; a strict check stays strict."""
    if _noted.get() is None:
        yield
        return
    with noting():
        yield


@contextmanager
def strict() -> Iterator[None]:
    """Check strictly, noting or not: a contract whose musical rules are all
    Door's breaks none in an archive Door wrote."""
    token = _noted.set(None)
    try:
        yield
    finally:
        _noted.reset(token)


@contextmanager
def judged(rule: str, at: str) -> Iterator[None]:
    """Musical rules, and nothing else, about the value at the JSON Pointer
    `at`: a failure inside is a caveat when noting, and raises otherwise."""
    try:
        yield
    except ValueError as error:
        if _noted.get() is None:
            raise
        remark(rule, at, str(error))


def remark(rule: str, at: str, says: str) -> None:
    """A caveat about a claim that breaks no rule: never raised."""
    found, withholds = _noted.get(), RULES[rule]
    if found is not None:
        found.append({"rule": rule, "at": at, "says": says, **({"withholds": withholds} if withholds else {})})
