"""Plain words for how a stretch of a recording feels, from the feel feature
(ADR 0134): "soulful funk groove", or "quiet" where hardly anyone plays.

The extractor measures; this chooses. It needs no model, so a section whose
edges a person has just moved is described at once, and a change here never
measures a recording again. The words are a placeholder for a reader and are
never a claim: nothing here writes.

Any extractor that writes an `archive-feel/1` file can stand in for another:
the operator's configuration names one, and what each of its phrases scores on
the operator's recordings on average. A raw score says mostly how a phrase
scores on everything ("psychedelic jam" fits any rehearsal a little), so a
phrase is ranked by how far it is above its own average.
"""

from __future__ import annotations

import math
from typing import Any, Mapping, Sequence

CONTRACT = "archive-feel/1"
QUIET = "quiet"
KINDS = ("mood", "groove")
# A window below this is nobody playing, and a stretch is quiet when this
# share of its windows are. Fixed before they were tried on sections a person
# had listened to, where they found the quiet ones and called no playing quiet.
QUIET_DB = -45.0
QUIET_SHARE = 0.6


class FeelError(Exception):
    pass


def choice(configured: Any) -> tuple[str, dict[tuple[str, str], float]]:
    """The configuration's `feel`: `{"extractor": id, "averages": {"mood":
    {word: score}, "groove": {word: score}}}`, as the extractor and each
    phrase's average by its kind and word."""
    if not isinstance(configured, dict) or set(configured) != {"extractor", "averages"} \
            or not isinstance(configured["extractor"], str) or not isinstance(configured["averages"], dict) \
            or set(configured["averages"]) != set(KINDS):
        raise FeelError("feel is {extractor, averages}, the averages by mood and groove")
    averages = {}
    for kind, words in configured["averages"].items():
        if not isinstance(words, dict) or not words or not all(
                type(value) in (int, float) and math.isfinite(value) for value in words.values()):
            raise FeelError(f"feel's {kind} averages are a number for each word")
        averages.update({(kind, word): value for word, value in words.items()})
    return configured["extractor"], averages


def check_phrases(parameters: Mapping[str, Any], averages: Mapping[tuple[str, str], float]) -> None:
    """Refuse averages that are not of the phrases these parameters score."""
    scored = {(kind, word) for kind in KINDS for word in parameters.get(kind, {}).get("words", [])}
    if scored != set(averages):
        raise FeelError(f"the averages are of other phrases: {sorted(scored ^ set(averages))[:3]}")


def describe(feel: Mapping[str, Any], averages: Mapping[tuple[str, str], float],
             start: float, end: float) -> str | None:
    """The words for the seconds from `start` to `end`, or None where no
    window's middle lies between them."""
    if feel.get("contract") != CONTRACT:
        raise FeelError(f"not an {CONTRACT} file: {feel.get('contract')!r}")
    phrases = [(phrase["kind"], phrase["word"]) for phrase in feel["phrases"]]
    unknown = [phrase for phrase in phrases if phrase not in averages]
    if unknown:
        raise FeelError(f"no average for {unknown[0]}")
    middle = feel["window_seconds"] / 2
    inside = [window for window in feel["windows"] if start <= window["at"] + middle < end]
    if not inside:
        return None
    heard = [window["scores"] for window in inside if window["level_db"] >= QUIET_DB]
    if len(inside) - len(heard) >= QUIET_SHARE * len(inside):
        return QUIET
    return " ".join(best(kind, phrases, heard, averages) for kind in KINDS)


def best(kind: str, phrases: Sequence[tuple[str, str]], heard: Sequence[Sequence[float]],
         averages: Mapping[tuple[str, str], float]) -> str:
    """The word of this kind furthest above its average; the first of equals."""
    above = {phrase[1]: sum(scores[place] for scores in heard) / len(heard) - averages[phrase]
             for place, phrase in enumerate(phrases) if phrase[0] == kind}
    if not above:
        raise FeelError(f"the feel file has no {kind} phrases")
    return max(above, key=above.__getitem__)
