"""What key a stretch of a recording is in, where the key changes, and which
3rd, 7th and other degrees it uses, from its saved chords (ADRs 0138, 0140).

The `tonal` extractor names a note collection and no tonic, because a
collection's notes do not say which of them is home. Chords do: which chord
the music rests on, starts on, and arrives at. The feature bank already holds
them (`chords-jiang`) and the sections (`structure`), so nothing is decoded
and no extractor runs.

A key here is a tonic and whether its 3rd is minor. The mode and the degrees
are measured afterwards, against that tonic. Two keys can fit almost equally
well: the reading is then `close` and both are given, the better first. A
client may name a key a person gave: it is measured beside what was heard,
and changes none of it.
Pitch classes are integers, C = 0.
"""

from __future__ import annotations

import math
from functools import lru_cache
from typing import Any, Iterable, NamedTuple

import asked
import bank
import chord_labels

CHORDS, SECTIONS = "chords-jiang", "structure"

# How at home each chord is in a major and in a minor key, by its root's
# semitones above the tonic and its kind. A musician's judgment set by hand,
# not counted from a corpus; anything unlisted is OUTSIDE.
OUTSIDE = 0.03
MAJOR = {
    (0, "M"): 1, (0, "M7"): 1, (0, "7"): 0.8, (0, "s"): 0.6, (0, "5"): 0.7, (0, "+"): 0.15,
    (2, "m"): 0.4, (2, "m7"): 0.5, (2, "7"): 0.2, (2, "M"): 0.15, (2, "s"): 0.2,
    (3, "M"): 0.12, (3, "M7"): 0.1, (4, "m"): 0.25, (4, "m7"): 0.3, (4, "7"): 0.18, (4, "M"): 0.1,
    (5, "M"): 0.6, (5, "M7"): 0.5, (5, "7"): 0.35, (5, "m"): 0.15, (5, "m7"): 0.12, (5, "s"): 0.2, (5, "5"): 0.3,
    (6, "h"): 0.1, (7, "M"): 0.6, (7, "7"): 0.65, (7, "s"): 0.4, (7, "m"): 0.1, (7, "m7"): 0.15, (7, "5"): 0.4,
    (7, "+"): 0.15, (8, "M"): 0.12, (8, "M7"): 0.12, (9, "m"): 0.35, (9, "m7"): 0.4, (9, "7"): 0.2, (9, "M"): 0.1,
    (10, "M"): 0.25, (10, "M7"): 0.15, (10, "7"): 0.12, (11, "h"): 0.15, (11, "o"): 0.1}
MINOR = {
    (0, "m"): 1, (0, "m7"): 1, (0, "s"): 0.5, (0, "5"): 0.7, (0, "7"): 0.15, (0, "M"): 0.06,
    (1, "M"): 0.12, (1, "M7"): 0.15, (2, "h"): 0.25, (2, "o"): 0.12, (2, "m7"): 0.15, (2, "m"): 0.1, (2, "7"): 0.1,
    (3, "M"): 0.35, (3, "M7"): 0.35, (5, "m"): 0.45, (5, "m7"): 0.5, (5, "7"): 0.35, (5, "M"): 0.25, (5, "5"): 0.3,
    (5, "s"): 0.15, (7, "7"): 0.5, (7, "M"): 0.3, (7, "m"): 0.25, (7, "m7"): 0.35, (7, "s"): 0.35, (7, "+"): 0.25,
    (7, "5"): 0.35, (8, "M"): 0.35, (8, "M7"): 0.4, (8, "7"): 0.2, (10, "M"): 0.4, (10, "7"): 0.3, (10, "s"): 0.2,
    (11, "o"): 0.2}
KINDS = ("M", "M7", "m", "m7", "7", "o", "h", "+", "s", "5")
# The kinds that can be the tonic's own chord.
HOME_KINDS = {False: ("M", "M7", "7", "5", "s"), True: ("m", "m7", "5", "s")}
# An arrival home, by the root it comes from: from the fifth above most of all.
ARRIVALS = {10: 0.5, 5: 0.4, 1: 0.5, 8: 0.3}
FROM_DOMINANT, FROM_MINOR_FIFTH = 1.2, 0.5
BASS_ON_TONIC = 0.25
# A dominant 7 that never goes home counts against the key a fourth above it:
# it may be home itself, as in a blues or a mixolydian song.
UNRESOLVED, RESOLVES_TO = 1.0, (0, 8, 9)
# Time spent on the tonic's chord, and a section that starts on it.
DWELL, SECTION_START = 0.3, 2.0
FIRST_CHORD, LAST_CHORD = 0.75, 1.5
# What a change of key costs, and how many times that where the two keys share
# their tonic or all their notes, or are a fifth apart.
CHANGE, SAME_NOTES, FIFTH_APART = 13.0, 1.6, 1.3
SHORTEST_CHORD, JOINS, FOLLOWS = 0.15, 0.5, 2.0
# Fewer chords than this, or less time under chords, is no reading.
LEAST_CHORDS, LEAST_SECONDS = 4, 8.0
# A lead under this, a chord, over the next key is too close to call.
CLOSE = 0.15
# A degree is read where the chords hold it for this share of their time,
# and is one version where that version has this share of the two.
HEARD, ONE_VERSION = 0.08, 0.7
DEGREES = {"second": (1, 2), "third": (3, 4), "fourth": (5, 6), "sixth": (8, 9), "seventh": (10, 11)}

STATES = [(tonic, minor) for tonic in range(12) for minor in (False, True)]


class Chord(NamedTuple):
    root: int
    kind: str
    bass: int
    tones: tuple[int, ...]


class Held(NamedTuple):
    start: float
    end: float
    chord: Chord


class Span(NamedTuple):
    """A stretch a client asks about, and the key a person gave it, if any."""
    start: float
    end: float
    given: tuple[int, bool] | None = None


def of(reader: bank.Bank, digest: str, spans: Iterable[Span]) -> list[dict[str, Any]] | None:
    """A reading of each span of this content, in order, or None when its
    chords are not measured. Without sections it is read from chords alone."""
    entry = reader.entry(digest, CHORDS)
    if entry is None:
        return None
    structure = reader.entry(digest, SECTIONS) if SECTIONS in reader.catalog.extractors else None
    chords = [(x["start"], x["end"], x["label"]) for x in entry.items("chords")]
    sections = [] if structure is None else [(x["start"], x["end"]) for x in structure.items("sections")]
    return [{"start": s.start, "end": s.end, **read(chords, sections, *s)} for s in spans]


def read(chords: Iterable[tuple[float, float, str]], sections: Iterable[tuple[float, float]],
         start: float, end: float, given: tuple[int, bool] | None = None) -> dict[str, Any]:
    """`regions`, the key of each part of the stretch that keeps one; `key`,
    the one the stretch is in for the longest, read and measured only where it
    is; and `sections`, the degrees heard in each section against its region's
    keys. With a `given` key, also `given`: that key and its sections, measured
    over the whole stretch."""
    held = within(chords, start, end)
    if len(held) < LEAST_CHORDS or sum(h.end - h.start for h in held) < LEAST_SECONDS:
        found: dict[str, Any] = {"key": {"reading": None, "keys": []}, "regions": [], "sections": []}
        return found if given is None else {**found, "given": {"key": described([], given, start, end), "sections": []}}
    parts = [(max(a, start), min(b, end)) for a, b in sections if a < end and b > start]
    scores = evidence(held, [a for a, _ in sections if start <= a < end])
    regions = []
    chosen = path(scores)
    for first, last in runs(chosen):
        begins, ends = held[first].start, held[last - 1].end
        found = ranked(scores[first:last], chosen[first])
        regions.append({"start": begins, "end": ends, "reading": found[0],
                        "keys": [described(held, state, begins, ends) for state in found[1]]})
    home = longest(held, chosen)
    there = [i for i, state in enumerate(chosen) if state == home]
    whole, states = ranked(scores[there], home)
    heard = [held[i] for i in there]
    inside = [section for region in regions for section in
              measured(held, parts, region["start"], region["end"],
                       [(key["tonic"], key["minor"]) for key in region["keys"]])]
    found = {"key": {"reading": whole, "keys": [described(heard, state, start, end) for state in states]},
             "regions": regions, "sections": inside}
    if given is not None:
        against = measured(held, parts, start, end, [given])
        found["given"] = {"key": described(held, given, start, end),
                          "sections": [{"start": s["start"], "end": s["end"], "key": s["keys"][0]} for s in against]}
    return found


# -- the chords ---------------------------------------------------------------

@lru_cache(maxsize=4096)
def chord_of(label: str) -> Chord | None:
    reading = chord_labels.harte_reading(label)
    if "root" not in reading:
        return None
    root, bass = reading["root"], reading["bass"]
    tones = {(tone - root) % 12 for tone in (*reading["tones"], bass)}
    return Chord(root, kind_of(tones), bass, tuple(sorted({(root + tone) % 12 for tone in tones} | {root})))


def kind_of(tones: set[int]) -> str:
    """The kind of a chord whose notes are these semitones above its root."""
    if 4 in tones:
        if 8 in tones and 7 not in tones:
            return "+"
        return "7" if 10 in tones else "M7" if 11 in tones else "M"
    if 3 in tones:
        if 6 in tones and 7 not in tones:
            return "h" if 10 in tones else "o"
        return "m7" if 10 in tones else "m"
    return "5" if tones <= {0, 7} else "s"


def within(chords: Iterable[tuple[float, float, str]], start: float, end: float) -> list[Held]:
    """The chords that sound in the stretch, a chord named twice running one."""
    found: list[Held] = []
    for a, b, label in chords:
        a, b, chord = max(a, start), min(b, end), chord_of(label)
        if chord is None or b - a < SHORTEST_CHORD:
            continue
        if found and found[-1].chord == chord and a - found[-1].end < JOINS:
            found[-1] = found[-1]._replace(end=b)
        else:
            found.append(Held(a, b, chord))
    return found


# -- the evidence -------------------------------------------------------------

def _logs(table: dict[tuple[int, str], float]) -> dict[tuple[int, str], float]:
    whole = sum(table.get((step, kind), OUTSIDE) for step in range(12) for kind in KINDS)
    return {(step, kind): math.log(table.get((step, kind), OUTSIDE) / whole) for step in range(12) for kind in KINDS}


FITS = {False: _logs(MAJOR), True: _logs(MINOR)}


@lru_cache(maxsize=4096)
def fit(root: int, kind: str, bass: int) -> Any:
    import numpy

    return numpy.array([FITS[minor][(root - tonic) % 12, kind] + BASS_ON_TONIC * (bass == tonic)
                        for tonic, minor in STATES])


@lru_cache(maxsize=1024)
def rests(root: int, kind: str) -> Any:
    """1 for each key whose tonic chord this is."""
    import numpy

    return numpy.array([float(root == tonic and kind in HOME_KINDS[minor]) for tonic, minor in STATES])


@lru_cache(maxsize=65536)
def arrives(before: tuple[int, str], root: int, kind: str) -> Any:
    import numpy

    def worth(tonic: int, minor: bool) -> float:
        if root != tonic or kind == "s" or kind not in HOME_KINDS[minor]:
            return 0.0
        step = (before[0] - tonic) % 12
        if step == 7:
            return FROM_DOMINANT if before[1] in ("7", "M", "s", "+") else FROM_MINOR_FIFTH
        if step == 11:
            return 0.5 if before[1] == "o" else 0.0
        return ARRIVALS.get(step, 0.0)
    return numpy.array([worth(*state) for state in STATES])


@lru_cache(maxsize=1024)
def unresolved(root: int, after: int | None) -> Any:
    import numpy

    return numpy.array([float((root - tonic) % 12 == 7 and (after is None or (after - tonic) % 12 not in RESOLVES_TO))
                        for tonic, _ in STATES])


def evidence(held: list[Held], starts: Iterable[float]) -> Any:
    """A row of 24 scores a chord. A chord weighs by the square root of its
    length, so that a held vamp does not outvote a progression."""
    import numpy

    opening = {i for t in starts for i, h in enumerate(held) if h.start <= t + 1 < h.end}
    rows = numpy.zeros((len(held), len(STATES)))
    for i, (start, end, chord) in enumerate(held):
        weight = min(2.0, math.sqrt(max(0.25, end - start) / 2))
        home = rests(chord.root, chord.kind)
        rows[i] = weight * fit(chord.root, chord.kind, chord.bass)
        rows[i] += home * (DWELL * min(end - start, 8) / 4 + SECTION_START * (i in opening))
        if i and start - held[i - 1].end < FOLLOWS:
            before = held[i - 1].chord
            rows[i] += arrives((before.root, before.kind), chord.root, chord.kind)
        if chord.kind == "7":
            follows = i + 1 < len(held) and held[i + 1].start - end < FOLLOWS
            rows[i] -= UNRESOLVED * weight * unresolved(chord.root, held[i + 1].chord.root if follows else None)
    if held:
        rows[0] += FIRST_CHORD * rests(held[0].chord.root, held[0].chord.kind)
        rows[-1] += LAST_CHORD * rests(held[-1].chord.root, held[-1].chord.kind)
    return rows


# -- the key ------------------------------------------------------------------

@lru_cache(maxsize=1)
def change_costs() -> Any:
    import numpy

    def cost(a: tuple[int, bool], b: tuple[int, bool]) -> float:
        if a == b:
            return 0.0
        relative = a[1] != b[1] and (b[0] - a[0]) % 12 == (3 if a[1] else 9)
        if relative or a[0] == b[0]:
            return CHANGE * SAME_NOTES
        return CHANGE * (FIFTH_APART if (b[0] - a[0]) % 12 in (5, 7) else 1)
    return numpy.array([[cost(a, b) for b in STATES] for a in STATES])


def path(scores: Any) -> list[int]:
    """The best key at each chord, each change paid for."""
    import numpy

    costs, best, back = change_costs(), scores[0], []
    every = numpy.arange(len(STATES))
    for row in scores[1:]:
        moves = best[:, None] - costs
        came = moves.argmax(axis=0)
        back.append(came)
        best = moves[came, every] + row
    at = int(best.argmax())
    found = [at]
    for came in reversed(back):
        at = int(came[at])
        found.append(at)
    return found[::-1]


def runs(states: list[int]) -> list[tuple[int, int]]:
    edges = [i for i in range(1, len(states)) if states[i] != states[i - 1]]
    return list(zip([0, *edges], [*edges, len(states)]))


def longest(held: list[Held], states: list[int]) -> int:
    """The key whose parts last longest together, the earlier of two equals.
    Adding up the evidence of parts in different keys would favor a key
    between them, which no part is in."""
    lasts: dict[int, float] = {}
    for first, last in runs(states):
        lasts[states[first]] = lasts.get(states[first], 0.0) + held[last - 1].end - held[first].start
    return max(lasts, key=lasts.__getitem__)


def ranked(scores: Any, best: int | None = None) -> tuple[str, list[tuple[int, bool]]]:
    """`clear` and the best key, or `close` and the best two. `best` is the
    key already chosen for these chords, in view of the ones around them."""
    totals = scores.sum(axis=0)
    order = [int(i) for i in (-totals).argsort(kind="stable")]
    first = order[0] if best is None else best
    second = next(i for i in order if i != first)
    if (totals[first] - totals[second]) / len(scores) < CLOSE:
        return "close", [STATES[first], STATES[second]]
    return "clear", [STATES[first]]


# -- the degrees --------------------------------------------------------------

def described(held: list[Held], state: tuple[int, bool], start: float, end: float) -> dict[str, Any]:
    """A key with the degrees heard against its tonic from `start` to `end`:
    for each, the share of its higher version (a major 3rd, a raised 7th)
    among the two, or None where neither sounds enough."""
    tonic, minor = state
    sounding, whole = [0.0] * 12, 0.0
    for h in held:
        lasts = min(h.end, end) - max(h.start, start)
        if lasts > 0:
            whole += lasts
            for tone in h.chord.tones:
                sounding[(tone - tonic) % 12] += lasts
    degrees = {}
    for name, (low, high) in DEGREES.items():
        both = sounding[low] + sounding[high]
        degrees[name] = round(sounding[high] / both, 2) if both and both >= HEARD * whole else None
    return {"tonic": tonic, "minor": minor, "mode": mode_of(minor, degrees), "degrees": degrees,
            "sides": {name: side_of(share) for name, share in degrees.items()}}


def measured(held: list[Held], parts: Iterable[tuple[float, float]], start: float, end: float,
             states: list[tuple[int, bool]]) -> list[dict[str, Any]]:
    """The parts that lie from `start` to `end`, each with these keys measured
    in it. `differs` names the degrees whose side there is not the one these
    parts play for most of their time, and `comes_in` where each is heard."""
    found = []
    for a, b in parts:
        begins, ends = max(a, start), min(b, end)
        if ends - begins >= LEAST_SECONDS:
            found.append({"start": begins, "end": ends, "keys": [described(held, s, begins, ends) for s in states]})
    for index in range(len(states)):
        usual = {}
        for name in DEGREES:
            time: dict[str, float] = {}
            for part in found:
                side = part["keys"][index]["sides"][name]
                if side is not None:
                    time[side] = time.get(side, 0.0) + part["end"] - part["start"]
            usual[name] = max(time, key=time.__getitem__) if time else None
        for part in found:
            key = part["keys"][index]
            key["differs"] = [name for name in DEGREES if usual[name] in ("low", "high")
                              and key["sides"][name] not in (None, usual[name])]
            key["comes_in"] = [comes_in(held, states[index], name, usual[name] == "low", part["start"], part["end"])
                               for name in key["differs"]]
    return found


def comes_in(held: list[Held], state: tuple[int, bool], name: str, high: bool, start: float, end: float) -> dict[str, Any]:
    """The first chord from `start` to `end` with this version of a degree.
    `dominant` says that it is only the raised 7th of a minor key's V, or of
    the diminished chord on that 7th, which is a V7 without its root. Where
    other chords have it for long enough to count, it is the first of those."""
    tonic, minor = state
    tone = (tonic + DEGREES[name][high]) % 12
    sounding = [h for h in held if min(h.end, end) > max(h.start, start)]
    having = [h for h in sounding if tone in h.chord.tones]

    def is_dominant(chord: Chord) -> bool:
        step = (chord.root - tonic) % 12
        return minor and name == "seventh" and high and (step == 7 or (step == 11 and chord.kind in ("o", "h")))

    def time(chords: list[Held]) -> float:
        return sum(min(h.end, end) - max(h.start, start) for h in chords)

    others = [h for h in having if not is_dominant(h.chord)]
    dominant = len(others) < len(having) and time(others) < HEARD * time(sounding)
    first = (having if dominant else others)[0]
    return {"degree": name, "side": "high" if high else "low", "start": max(first.start, start), "dominant": dominant}


def side_of(share: float | None) -> str | None:
    """Which version of a degree is used, from the share of its higher one."""
    if share is None:
        return None
    return "high" if share >= ONE_VERSION else "low" if share <= 1 - ONE_VERSION else "both"


def mode_of(minor: bool, degrees: dict[str, float | None]) -> str | None:
    """The mode these degrees make, by ADR 0080's names, or None where a
    degree that would decide it is not heard or is heard both ways."""
    def side(name: str) -> bool | None:
        return {"high": True, "low": False}.get(side_of(degrees[name]) or "")

    second, fourth, sixth, seventh = (side(name) for name in ("second", "fourth", "sixth", "seventh"))
    if not minor:
        if seventh is False:
            return "mixolydian"
        return None if seventh is None or fourth is None else "lydian" if fourth else "ionian"
    if sixth is None or seventh is None:
        return None
    if seventh:
        return "melodic minor" if sixth else "harmonic minor"
    if sixth:
        return "dorian"
    return None if second is None else "aeolian" if second else "phrygian"


def spans_of(body: Any) -> list[Span]:
    """The stretches a key request names, each with the key a person gave it, if any (ADR 0140)."""
    given: list[tuple[int, bool] | None] = []

    def plain(span: Any) -> Any:
        if not isinstance(span, dict) or "given" not in span:
            given.append(None)
            return span
        key = span["given"]
        if not (isinstance(key, dict) and set(key) == {"tonic", "minor"} and type(key["tonic"]) is int
                and 0 <= key["tonic"] <= 11 and type(key["minor"]) is bool):
            raise asked.Unreadable("a given key is {tonic, minor}: 0 to 11, C = 0, and true or false")
        given.append((key["tonic"], key["minor"]))
        return {name: value for name, value in span.items() if name != "given"}

    if isinstance(body, dict) and isinstance(body.get("spans"), list):
        body = {**body, "spans": [plain(span) for span in body["spans"]]}
    return [Span(*span, key) for span, key in zip(asked.spans_of(body), given)]
