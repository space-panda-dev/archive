"""Whether a stretch of a recording swings, from its saved beats and onsets
(ADR 0136).

Swing is where the note between two beats falls: half way when the eighths are
straight, and later the more they swing, to two thirds in a shuffle. The
feature bank's `rhythm` entry already holds the beats (`pulse`) and the onsets,
so nothing is decoded and no extractor runs.

Only a clear answer is given. A stretch with too few onsets, no one place where
the offbeats gather, halves that disagree, or eighths that are straight over
swung sixteenths is neither `swung` nor `straight`: its `reading` is None.
"""

from __future__ import annotations

from typing import Any, Iterable

import bank

# The beat is read at the octave from 80 to 160 BPM: a tracker may count twice
# as fast or half as fast as a musician would.
SLOWEST_BPM, FASTEST_BPM = 80.0, 160.0
LEAST_BEATS, LEAST_ONSETS = 32, 60
# A beat longer than this many median beats is a break in the tracking.
LONGEST_BEAT = 1.5
# Where in the beat the offbeat is looked for, and how wide one player's
# offbeats spread.
OFFBEAT = (0.42, 0.76)
SPREAD = 0.025
# Onsets this near a beat are on it; their median distance is the constant lag
# of the onsets behind the beats, and is taken off.
ON_BEAT, LEAST_ON_BEAT = 0.12, 15
# How far the offbeats' peak must stand over the mean of the beat's middle.
CLEAR = 2.0
# Measured on 47 takes, straight ones peak at 0.49 to 0.545 and swung ones at
# 0.62 to 0.675, with none between.
STRAIGHT = (0.45, 0.56)
SWUNG = (0.58, 0.74)
# Between the halves of a beat, the same place says the sixteenths swing.
SWUNG_SIXTEENTHS = (0.60, 0.74)

STEPS = 200


def of(reader: bank.Bank, digest: str, spans: Iterable[tuple[float, float]]) -> list[dict[str, Any]] | None:
    """A reading of each span of this content, in order, or None when its
    rhythm is not measured."""
    import numpy

    entry = reader.entry(digest, "rhythm")
    if entry is None:
        return None
    onsets, beats = (numpy.array([x["time"] for x in entry.items(name)], dtype=float) for name in ("onsets", "pulse"))
    return [{"start": start, "end": end, **read(within(onsets, start, end), within(beats, start, end))}
            for start, end in spans]


def within(times: Any, start: float, end: float) -> Any:
    return times[(times >= start) & (times < end)]


def read(onsets: Any, beats: Any) -> dict[str, Any]:
    """`offbeat`, where in the beat the note between beats falls (None when
    no place is clear), and `reading`, what that says."""
    nothing = {"reading": None, "offbeat": None}
    if len(beats) < LEAST_BEATS:
        return nothing
    beats = counted(beats)
    offbeat = gathered(onsets, beats)
    reading = named(offbeat)
    if reading is None:
        return {**nothing, "offbeat": None if offbeat is None else round(offbeat, 3)}
    middle = (onsets[0] + onsets[-1]) / 2
    halves = {named(gathered(onsets[side(onsets)], beats[side(beats)]))
              for side in (lambda t: t < middle, lambda t: t >= middle)}
    if halves - {None, reading} or (reading == "straight" and sixteenths_swing(onsets, beats)):
        reading = None
    return {"reading": reading, "offbeat": round(offbeat, 3)}


def named(offbeat: float | None) -> str | None:
    if offbeat is None:
        return None
    if STRAIGHT[0] <= offbeat <= STRAIGHT[1]:
        return "straight"
    return "swung" if SWUNG[0] <= offbeat <= SWUNG[1] else None


def sixteenths_swing(onsets: Any, beats: Any) -> bool:
    place = gathered(onsets, halved(beats))
    return place is not None and SWUNG_SIXTEENTHS[0] <= place <= SWUNG_SIXTEENTHS[1]


def counted(beats: Any) -> Any:
    """The beats at the octave from SLOWEST_BPM to FASTEST_BPM."""
    import numpy

    bpm = 60 / numpy.median(numpy.diff(beats))
    if bpm >= FASTEST_BPM:
        return beats[::2]
    return halved(beats) if bpm < SLOWEST_BPM else beats


def halved(beats: Any) -> Any:
    import numpy

    return numpy.interp(numpy.arange(0, len(beats) - 0.75, 0.5), numpy.arange(len(beats)), beats)


def gathered(onsets: Any, beats: Any) -> float | None:
    """Where in the beat, from 0 to 1, the offbeat onsets gather, or None
    where there are too few or they gather nowhere."""
    import numpy

    if len(beats) < 2:
        return None
    index = numpy.searchsorted(beats, onsets, side="right") - 1
    inside = (index >= 0) & (index < len(beats) - 1)
    index, onsets = index[inside], onsets[inside]
    lengths = numpy.diff(beats)
    steady = lengths[index] < LONGEST_BEAT * numpy.median(lengths)
    places = ((onsets - beats[index]) / lengths[index])[steady]
    if len(places) < LEAST_ONSETS:
        return None
    signed = numpy.where(places > 0.5, places - 1, places)
    on_beat = signed[numpy.abs(signed) < ON_BEAT]
    if len(on_beat) > LEAST_ON_BEAT:
        places = (places - numpy.median(on_beat)) % 1
    grid = numpy.arange(STEPS) / STEPS
    # A smoothed histogram around the beat: 0 and 1 are one place.
    away = numpy.abs(places[:, None] - grid[None])
    away = numpy.minimum(away, 1 - away)
    density = numpy.exp(-0.5 * (away / SPREAD) ** 2).sum(0)
    offbeats = numpy.flatnonzero((grid >= OFFBEAT[0]) & (grid <= OFFBEAT[1]))
    peak = offbeats[numpy.argmax(density[offbeats])]
    middle = density[(grid > 0.15) & (grid < 0.85)].mean()
    return float(grid[peak]) if density[peak] >= CLEAR * middle else None
