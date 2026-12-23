"""Plain words for how a stretch of a recording feels, from the feel feature
(ADR 0134): "soulful funk groove", or "quiet" where hardly anyone plays.

The extractor measures; this chooses. It needs no model, so a section whose
edges a person has just moved is described at once, and a change here never
measures a recording again. The words are a placeholder for a reader and are
never a claim: nothing here writes.

Any extractor that writes an `archive-feel/1` file can stand in for another.
`feel_averages.json` holds, for each extractor and version, what each phrase
scores on the operator's recordings on average. A raw score says mostly how
a phrase scores on everything ("psychedelic jam" fits any rehearsal a
little), so a phrase is ranked by how far it is above its own average.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping, Sequence

CONTRACT = "archive-feel/1"
AVERAGES = Path(__file__).with_name("feel_averages.json")
QUIET = "quiet"
# A window below this is nobody playing, and a stretch is quiet when this
# share of its windows are. Chosen before looking, on thirty sections a
# person had listened to: it found all five they called quiet and no other.
QUIET_DB = -45.0
QUIET_SHARE = 0.6


class FeelError(Exception):
    pass


def averages_for(extractor: str, version: str, path: Path = AVERAGES) -> dict[tuple[str, str], float]:
    """Each phrase's average score, by its kind and word."""
    entry = json.loads(path.read_text(encoding="utf-8")).get(f"{extractor}@{version}")
    if entry is None:
        raise FeelError(f"{path.name} has no averages for {extractor}@{version}")
    return {(kind, word): value for kind, words in entry.items() for word, value in words.items()}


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
    return " ".join(best(kind, phrases, heard, averages) for kind in ("mood", "groove"))


def best(kind: str, phrases: Sequence[tuple[str, str]], heard: Sequence[Sequence[float]],
         averages: Mapping[tuple[str, str], float]) -> str:
    """The word of this kind furthest above its average; the first of equals."""
    above = {phrase[1]: sum(scores[place] for scores in heard) / len(heard) - averages[phrase]
             for place, phrase in enumerate(phrases) if phrase[0] == kind}
    if not above:
        raise FeelError(f"the feel file has no {kind} phrases")
    return max(above, key=above.__getitem__)
