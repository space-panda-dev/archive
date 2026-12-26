"""What the saved measurements say about the music in a recording (ADR 0143).

Everything here is worked out when it is asked for, from the feature bank
`enrich/` fills. Nothing is stored, admitted, or claimed, and no model runs.

This is where a question about music is read and answered. The relay carries
it: it decides who may ask and which recordings they may hear, and knows
neither what a question means nor whether an answer is right. A question about
one recording is a row of `ABOUT_A_RECORDING`, and the relay serves each at
`/media/{digest}/{name}`.
"""

from __future__ import annotations

from typing import Any, Callable, NamedTuple

import facts
import home_key
import swing
from asked import Unreadable, spans_of

__all__ = ["ABOUT_A_RECORDING", "Question", "Unreadable"]


class Question(NamedTuple):
    method: str
    # The request's body as the answer takes it; raises Unreadable.
    read: Callable[[Any], Any]
    # The answer's fields from the bank, a digest, and what `read` gave, or
    # None when what it is read from was never made.
    answer: Callable[[Any, str, Any], dict[str, Any] | None]
    # The fields' names, each null in an answer that has nothing.
    fields: tuple[str, ...]
    # What it is read from, for the message when that is damaged.
    source: str


def _facts(reader: Any, digest: str, _: Any) -> dict[str, Any] | None:
    found = facts.of(reader, digest)
    return found if any(measure is not None for measure in found.values()) else None


def _swing(reader: Any, digest: str, spans: Any) -> dict[str, Any] | None:
    found = swing.of(reader, digest, spans)
    return None if found is None else {"spans": found}


def _key(reader: Any, digest: str, spans: Any) -> dict[str, Any] | None:
    found = home_key.of(reader, digest, spans)
    return None if found is None else {"spans": found}


ABOUT_A_RECORDING = {
    # What was measured of it (ADR 0135).
    "facts": Question("GET", lambda body: None, _facts, facts.MEASURES, "measures"),
    # Whether each stretch swings (ADR 0136).
    "swing": Question("POST", spans_of, _swing, ("spans",), "rhythm"),
    # The key of each stretch and where it changes (ADR 0138), and the same
    # measured against a key a person gives (ADR 0140).
    "key": Question("POST", home_key.spans_of, _key, ("spans",), "chords"),
}
