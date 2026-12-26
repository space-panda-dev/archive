"""A transcription file's notes placed on a recording (`enrich align-notes`,
ADR 0141 section 1): the method. The command is `note_placement_command.py`.

A MIDI or Guitar Pro file says which notes each part plays in which bar, and
nothing of when a recording plays them. This finds, for each beat of the
file's played bars, the beat of the recording that sounds like it, from what
the archive already holds: the machine's beats, its chords, its bass line and
its other notes.

1. **Beats.** A played bar has its counted beats (`align.beats_of`); a bar
   that rule cannot count is left out, and so never placed. The machine may
   count twice as fast or slow as the file, or on the offbeat, so its beats
   are tried as they are, halved (GRIDS), every second one, and on the
   offbeat.
2. **Likeness.** Each beat has the pitch classes sounding in it, all parts
   together against the machine's chords, and, where both have one, the bass
   against the bass line, with the quarters of the beat the bass strikes on
   (STRIKES of the whole). Each is taken less its own mean over the song, so a
   pitch class that always sounds says nothing. A beat is judged with its
   neighbours (WINDOW).
3. **Placing.** The best local alignment of the two rows of beats, one beat to
   one beat and in order, skipping stretches of either (GAP_OPEN, GAP_MORE), in
   each of twelve transpositions and on each grid.
4. **Refusing.** Nothing is placed (`Refused`) unless the alignment scores
   MIN_SCORE for each beat of the file, LEAD times the best other
   transposition's, and the file's notes are heard where it puts them: no
   less than HEARD of the share found with every note moved by up to half a
   beat. The last catches a file that runs beside the recording, early or late
   by the same amount throughout.
5. **Bars beside the beat.** The machine's beats can slip to the offbeat for a
   while and come back. The same question is asked of each bar with NEAR_BARS
   on either side; below HEARD_NEAR it is dropped.
6. **Stretches.** Whole bars placed on consecutive beats, each bar starting
   where the one before it ends, make a stretch; one shorter than MIN_BARS is
   dropped. Each part of each stretch is one notes claim over the stretch's
   samples, and the placed bars are one timed meter claim.

What it cannot tell: a song that repeats may have a verse's notes placed on
another verse that sounds the same, and a part the recording does not have is
placed with the others. `heard` counts each part's notes the machine also
heard, so a person can see which parts to doubt.

Pure: the standard library, numpy, and World's modules; no archive access.
"""

from __future__ import annotations

import math
import re
from bisect import bisect_right
from dataclasses import dataclass
from fractions import Fraction
from typing import Any, Iterable, Sequence

import numpy as np

import align

METHOD_ID = "note-placement"
METHOD_VERSION = "1"
AGENT = "pkg:generic/archive-enrich-align-notes@0.1.0"
SOFTWARE = ("archive-enrich-align-notes", "0.1.0")
ALIGNMENT_METHOD = ("note-placement 1: the file's played bars on the machine's beats by local alignment of bass, "
                    "harmony and strikes, best of twelve transpositions (enrich align-notes)")

GRIDS = ("beats", "halved", "even", "odd", "offbeat")
WINDOW = 8
STRIKES = 0.3
SKIP = 0.15
GAP_OPEN, GAP_MORE = 1.2, 0.05
MIN_SCORE = 0.15
LEAD = 1.5
HEARD = 0.85
HEARD_NEAR = 0.7            # lower, since a few bars hold fewer notes to go by
NEAR_BARS = 4
HEARD_SECONDS = 0.06
SHIFTS = tuple(k / 8 for k in range(-4, 4))
MIN_HEARD = 20
MIN_BARS = 4
MAX_UNIT = 1024             # the finest written length a notes claim holds

PARAMETERS = {
    "beats": "a played bar's beats as `enrich align` counts them; the machine's beats as they are, halved, every "
             "second one from the first or the second, and midway between",
    "likeness": "cosine of pitch classes by time sounding in the beat, each less its mean over the song: every pitched "
                "part against the machine's chords (first readings' root and tones), and equally the bass parts "
                "against the bass line where both have one",
    "strikes": "0.3 of the likeness, where both have a bass: which quarters of the beat it strikes on, less their mean",
    "window_beats": "8",
    "beat_cost": "0.15",
    "gap_cost": "1.2, and 0.05 for each beat skipped after the first",
    "min_score": "0.15 for each beat of the file",
    "lead": "1.5 times the best other transposition's score on the same grid",
    "heard": "0.85 of the most of the file's notes found within 60 ms at their pitch class with all moved by one of "
             "-4 to 3 eighths of a beat; asked when at least 20 notes can be looked for",
    "heard_near": "0.7, asked the same way of each bar with the 4 before and the 4 after it; a bar below it is dropped",
    "min_stretch_bars": "4",
}


@dataclass(frozen=True)
class Part:
    """One track of the file, its notes by played bar. `pitch` is None for a
    muted hit; an unpitched part's pitches are its instruments' MIDI keys."""
    index: int
    name: str
    track: str
    unpitched: bool
    notes: tuple[Any, ...]      # (bar, at, duration, pitch, velocity), as `transcription.Note`
    strings: tuple[int, ...] = ()
    capo: int = 0


@dataclass(frozen=True)
class PlayedBar:
    written: int                # index of the document's bar
    numerator: int
    denominator: int

    @property
    def length(self) -> Fraction:
        return Fraction(self.numerator, self.denominator)


@dataclass(frozen=True)
class Heard:
    """A saved note of the recording, in samples."""
    onset: int
    offset: int
    pitch: int


@dataclass(frozen=True)
class Recording:
    sample_rate: int
    sample_count: int
    beats: tuple[int, ...]
    chords: tuple[tuple[int, int, frozenset[int]], ...]     # (start, end, pitch classes)
    bass: tuple[Heard, ...]
    notes: tuple[Heard, ...]


@dataclass(frozen=True)
class Stretch:
    """Played bars `first` to `last`, inclusive, one after the other."""
    first: int
    last: int
    start: int
    end: int


@dataclass(frozen=True)
class Refused:
    detail: str
    numbers: dict[str, Any]


@dataclass(frozen=True)
class Placement:
    transposition: int          # semitones the file's notes move to sound as the recording, -5 to 6
    grid: str
    score: float
    second: float
    starts: dict[int, tuple[int, ...]]      # played bar: its beats' samples, and its end
    stretches: tuple[Stretch, ...]
    heard: dict[int, tuple[int, float, float]]      # part: notes looked for, share found in place, most found moved
    bars: int

    def numbers(self) -> dict[str, Any]:
        return {"transposition": self.transposition, "grid": self.grid, "score": round(self.score, 4),
                "second": round(self.second, 4), "played_bars": self.bars,
                "placed_bars": sum(s.last - s.first + 1 for s in self.stretches),
                "stretches": [{"first_bar": s.first, "last_bar": s.last, "start_sample": s.start, "end_sample": s.end}
                              for s in self.stretches]}


# ---------------------------------------------------------------------------
# Which track a part is

# Looked for in this order: a "bass guitar" is a bass, a "guitar solo" a guitar.
NAMES = (("vocals", r"vocal|voice|voix|vox\b|sing(er|ing)|choir|lyric"),
         ("bass", r"bass\b"),
         ("guitar", r"guitar|guit\b|gtr"),
         ("piano", r"piano|rhodes|wurli|clavi|keys\b|keyboard"),
         ("other", r"horn|brass|sax|trumpet|trombone|flute|strings|organ|synth"))
PROGRAMS = (("piano", range(0, 8)), ("guitar", range(24, 32)), ("bass", range(32, 40)), ("vocals", range(52, 55)))


def track_of(name: str, program: int | None, percussion: bool) -> str:
    """The separated track a part is probably heard in: by its name, else by
    its General MIDI instrument, else `other`. A person corrects it."""
    if percussion:
        return "drums"
    for track, pattern in NAMES:
        if re.search(pattern, name, re.IGNORECASE):
            return track
    return next((track for track, programs in PROGRAMS if program in programs), "other")


# ---------------------------------------------------------------------------
# Beats and what sounds in them


def _unit(rows: np.ndarray) -> np.ndarray:
    size = np.linalg.norm(rows, axis=1, keepdims=True)
    return np.where(size > 1e-9, rows / np.maximum(size, 1e-9), 0.0)


def _apart(rows: np.ndarray) -> np.ndarray:
    """Unit rows less the mean of those that sound; a silent one stays zero."""
    rows = _unit(rows)
    sounding = np.abs(rows).sum(axis=1) > 0
    if not sounding.any():
        return rows
    return _unit(np.where(sounding[:, None], rows - rows[sounding].mean(axis=0), 0.0))


def _sounding(events: Iterable[tuple[float, float, int]], edges: Sequence[float]) -> np.ndarray:
    """How long each pitch class sounds in each beat, from (start, end, pitch)."""
    found = np.zeros((len(edges) - 1, 12))
    for start, end, pitch in events:
        beat = max(0, bisect_right(edges, start) - 1)
        while beat < len(found) and edges[beat] < end:
            found[beat, pitch % 12] += max(0, min(end, edges[beat + 1]) - max(start, edges[beat]))
            beat += 1
    return found


def _strikes(onsets: Iterable[float], edges: Sequence[float]) -> np.ndarray:
    """Which quarters of each beat something starts on, to the nearest."""
    found = np.zeros((len(edges) - 1, 4))
    for onset in onsets:
        beat = bisect_right(edges, onset) - 1
        if not 0 <= beat < len(found):
            continue
        quarter = round(float((onset - edges[beat]) / (edges[beat + 1] - edges[beat])) * 4)
        beat, quarter = beat + quarter // 4, quarter % 4
        if beat < len(found):
            found[beat, quarter] = 1.0
    return found


@dataclass(frozen=True)
class _File:
    beats: tuple[tuple[int, int], ...]      # (played bar, beat of the bar)
    counts: dict[int, int]                  # played bar: its beats, for those that can be counted
    harmony: np.ndarray
    bass: np.ndarray | None
    strikes: np.ndarray | None


def _file(bars: Sequence[PlayedBar], parts: Sequence[Part]) -> _File:
    """Everything here is counted in beats from the first counted bar."""
    counts, first, beats = {}, {}, []
    for index, bar in enumerate(bars):
        try:
            counts[index] = align.beats_of({"numerator": bar.numerator, "denominator": bar.denominator})
        except align.AlignError:
            continue
        first[index] = len(beats)
        beats += [(index, beat) for beat in range(counts[index])]
    edges = range(len(beats) + 1)

    def events(chosen: Iterable[Part]) -> list[tuple[float, float, int]]:
        found = []
        for part in chosen:
            for note in part.notes:
                if note.pitch is not None and note.bar in counts:
                    rate = counts[note.bar] / bars[note.bar].length
                    start = first[note.bar] + float(note.at * rate)
                    found.append((start, start + float(note.duration * rate), note.pitch))
        return found

    pitched = [part for part in parts if not part.unpitched]
    low = events(part for part in pitched if part.track == "bass")
    return _File(tuple(beats), counts, _apart(_sounding(events(pitched), edges)),
                 _apart(_sounding(low, edges)) if low else None,
                 _apart(_strikes([start for start, _, _ in low], edges)) if low else None)


def _grid(name: str, beats: Sequence[int]) -> list[int]:
    middles = [(a + b) // 2 for a, b in zip(beats, beats[1:])]
    return {"beats": list(beats), "halved": sorted([*beats, *middles]), "even": list(beats[::2]),
            "odd": list(beats[1::2]), "offbeat": middles}[name]


def _closed_grid(grid: list[int], sample_count: int) -> list[int]:
    """The grid with the end of its last beat, as long as a usual one."""
    end = min(sample_count, grid[-1] + int(np.median(np.diff(grid))))
    return [*grid, end] if end > grid[-1] else grid


# ---------------------------------------------------------------------------
# Placing


def _with_neighbours(likeness: np.ndarray) -> np.ndarray:
    """Each pair of beats by the mean along its diagonal over WINDOW beats."""
    rows, columns = likeness.shape
    total, count = np.zeros_like(likeness), np.zeros_like(likeness)
    for step in range(-(WINDOW // 2), WINDOW - WINDOW // 2):
        i0, i1, j0, j1 = max(0, -step), min(rows, rows - step), max(0, -step), min(columns, columns - step)
        if i0 < i1 and j0 < j1:
            total[i0:i1, j0:j1] += likeness[i0 + step:i1 + step, j0 + step:j1 + step]
            count[i0:i1, j0:j1] += 1
    return total / count


def _best_path(gain: np.ndarray) -> tuple[float, list[tuple[int, int]]]:
    """The local alignment of most total gain: pairs in order, with skipped
    stretches of either side paid for (Smith and Waterman, affine gaps)."""
    rows, columns = gain.shape
    best = np.zeros((rows + 1, columns + 1))
    down = np.full((rows + 1, columns + 1), -np.inf)        # in a gap of the file's beats
    across = np.full((rows + 1, columns + 1), -np.inf)      # in a gap of the recording's
    at = np.arange(columns + 1)
    for i in range(1, rows + 1):
        down[i] = np.maximum(best[i - 1] - GAP_OPEN, down[i - 1] - GAP_MORE)
        here = np.maximum(down[i], 0.0)
        here[1:] = np.maximum(here[1:], best[i - 1, :-1] + gain[i - 1])
        across[i, 1:] = np.maximum.accumulate(here + GAP_MORE * at)[:-1] - GAP_OPEN - GAP_MORE * (at[1:] - 1)
        best[i] = np.maximum(here, across[i])
    i, j = (int(k) for k in np.unravel_index(int(best.argmax()), best.shape))
    score, path, where = float(best[i, j]), [], "best"
    while i > 0 and j > 0:
        if where == "best":
            if best[i, j] <= 0:
                break
            if math.isclose(best[i, j], best[i - 1, j - 1] + gain[i - 1, j - 1], abs_tol=1e-9):
                i, j = i - 1, j - 1
                path.append((i, j))
            else:
                where = "across" if math.isclose(best[i, j], across[i, j], abs_tol=1e-9) else "down"
        elif where == "across":
            where = "best" if math.isclose(across[i, j], best[i, j - 1] - GAP_OPEN, abs_tol=1e-9) else where
            j -= 1
        else:
            where = "best" if math.isclose(down[i, j], best[i - 1, j] - GAP_OPEN, abs_tol=1e-9) else where
            i -= 1
    return score, path[::-1]


def _on_grid(file: _File, recording: Recording, edges: list[int]) -> list[tuple[float, int, list[tuple[int, int]]]]:
    """(score, transposition, path) on one grid, the best first."""
    harmony = _apart(_sounding(((start, end, tone) for start, end, tones in recording.chords for tone in tones), edges))
    both = file.bass is not None and bool(recording.bass)
    if both:
        bass = _apart(_sounding(((n.onset, n.offset, n.pitch) for n in recording.bass), edges))
        strikes = file.strikes @ _apart(_strikes([n.onset for n in recording.bass], edges)).T
    found = []
    for up in range(12):
        likeness = np.roll(file.harmony, up, axis=1) @ harmony.T
        if both:
            likeness = (likeness + np.roll(file.bass, up, axis=1) @ bass.T) / 2
            likeness = (1 - STRIKES) * likeness + STRIKES * strikes
        score, path = _best_path(_with_neighbours(likeness) - SKIP)
        found.append((score, up, path))
    return sorted(found, key=lambda f: (-f[0], f[1]))


def _starts(file: _File, path: list[tuple[int, int]], edges: list[int]) -> dict[int, tuple[int, ...]]:
    """Each bar whose beats all fell on consecutive beats: their samples, and
    the bar's end."""
    on = {file.beats[i]: j for i, j in path}
    found = {}
    for bar, count in file.counts.items():
        at = [on.get((bar, beat)) for beat in range(count)]
        if None not in at and at[-1] - at[0] == count - 1:
            found[bar] = tuple(edges[at[0]:at[-1] + 2])
    return found


def _stretches(starts: dict[int, tuple[int, ...]]) -> tuple[Stretch, ...]:
    found: list[Stretch] = []
    for bar in sorted(starts):
        start, end = starts[bar][0], starts[bar][-1]
        if found and found[-1].last == bar - 1 and found[-1].end == start:
            found[-1] = Stretch(found[-1].first, bar, found[-1].start, end)
        else:
            found.append(Stretch(bar, bar, start, end))
    return tuple(s for s in found if s.last - s.first + 1 >= MIN_BARS)


def _sample(bar: PlayedBar, starts: tuple[int, ...], at: Fraction, shift: float = 0.0) -> int:
    """The sample `at` into a placed bar, moved by `shift` beats; past the
    bar's ends its first and last beats go on."""
    beat = float(at / bar.length) * (len(starts) - 1) + shift
    whole = min(max(math.floor(beat), 0), len(starts) - 2)
    return starts[whole] + round((beat - whole) * (starts[whole + 1] - starts[whole]))


def _hits(bars: Sequence[PlayedBar], parts: Sequence[Part], starts: dict[int, tuple[int, ...]], up: int,
          recording: Recording) -> dict[tuple[int, int], np.ndarray]:
    """For each pitched part and placed bar: how many notes it has there, then
    how many of them the machine also heard with all moved by each of SHIFTS."""
    onsets: list[list[int]] = [[] for _ in range(12)]
    for note in recording.notes:
        onsets[note.pitch % 12].append(note.onset)
    for of_class in onsets:
        of_class.sort()
    near = HEARD_SECONDS * recording.sample_rate

    def found(sample: int, pitch: int) -> bool:
        of_class = onsets[pitch % 12]
        k = bisect_right(of_class, sample)
        return any(abs(of_class[i] - sample) < near for i in (k - 1, k) if 0 <= i < len(of_class))

    hits: dict[tuple[int, int], np.ndarray] = {}
    for part in parts:
        for note in part.notes:
            if part.unpitched or note.pitch is None or note.bar not in starts:
                continue
            hits.setdefault((part.index, note.bar), np.zeros(1 + len(SHIFTS), dtype=int))[:] += [1, *(
                found(_sample(bars[note.bar], starts[note.bar], note.at, shift), note.pitch + up) for shift in SHIFTS)]
    return hits


def _shares(hits: Iterable[np.ndarray]) -> tuple[int, float, float]:
    """Notes looked for, the share heard in place, and the most with all moved."""
    total = sum(hits, np.zeros(1 + len(SHIFTS), dtype=int))
    looked = int(total[0])
    return looked, float(total[1 + SHIFTS.index(0)]) / max(looked, 1), float(total[1:].max()) / max(looked, 1)


def _beside(hits: dict[tuple[int, int], np.ndarray], starts: dict[int, tuple[int, ...]]) -> set[int]:
    """The bars where the file runs beside the recording for a while."""
    by_bar: dict[int, np.ndarray] = {}
    for (_, bar), row in hits.items():
        by_bar[bar] = by_bar.get(bar, 0) + row
    found = set()
    for bar in starts:
        looked, here, most = _shares(by_bar[b] for b in range(bar - NEAR_BARS, bar + NEAR_BARS + 1) if b in by_bar)
        if looked >= MIN_HEARD and here < HEARD_NEAR * most:
            found.add(bar)
    return found


def place(bars: Sequence[PlayedBar], parts: Sequence[Part], recording: Recording) -> Placement | Refused:
    """Where the file's bars are played on the recording, or why it cannot be
    said."""
    file = _file(bars, parts)
    if not file.beats or not np.any(file.harmony):
        return Refused("the file has no pitched note in a bar whose beats can be counted", {})
    if not recording.chords:
        return Refused("the recording has no chords to compare with", {})
    results = []
    for name in GRIDS:
        grid = _grid(name, recording.beats)
        if len(grid) >= 2:
            edges = _closed_grid(grid, recording.sample_count)
            (score, up, path), (second, _, _) = _on_grid(file, recording, edges)[:2]
            results.append((score, second, name, up, path, edges))
    if not results:
        return Refused("the recording has fewer than two beats", {})
    score, second, name, up, path, edges = max(results, key=lambda r: r[0])     # the first grid of equals
    each, transposition = score / len(file.beats), up - 12 if up > 6 else up
    numbers = {"transposition": transposition, "grid": name, "score": round(each, 4),
               "second": round(second / len(file.beats), 4)}
    if each < MIN_SCORE:
        return Refused(f"the best placement scores {each:.3f} for each beat of the file, under {MIN_SCORE}", numbers)
    if score < LEAD * second:
        return Refused(f"the best transposition scores {score / second:.2f} times the second, under {LEAD}", numbers)
    starts = _starts(file, path, edges)
    hits = _hits(bars, parts, starts, transposition, recording)
    looked, here, most = _shares(hits.values())
    if recording.notes and looked >= MIN_HEARD and here < HEARD * most:
        return Refused(f"{here:.0%} of the file's notes are heard where it was placed, and {most:.0%} beside it: it "
                       "runs early or late against the recording", numbers)
    beside = _beside(hits, starts)
    starts = {bar: at for bar, at in starts.items() if bar not in beside}
    stretches = _stretches(starts)
    if not stretches:
        return Refused(f"no {MIN_BARS} bars were placed one after the other", numbers)
    starts = {bar: at for bar, at in starts.items() if any(s.first <= bar <= s.last for s in stretches)}
    shares = {part.index: _shares(row for (index, bar), row in hits.items() if index == part.index and bar in starts)
              for part in parts}
    return Placement(transposition, name, each, second / len(file.beats), starts, stretches,
                     {index: share for index, share in shares.items() if share[0]}, len(bars))


# ---------------------------------------------------------------------------
# Claims


def _length(value: Fraction) -> dict[str, int]:
    value = value.limit_denominator(MAX_UNIT)
    return {"count": value.numerator, "unit": value.denominator}


def _clip(text: str, maximum: int = 100) -> str:
    return text if len(text) <= maximum else text[:maximum - 1] + "…"


def meter_payload(bars: Sequence[PlayedBar], recording: Recording, placement: Placement) -> dict[str, Any]:
    """The placed bars, as a timed meter claim's payload."""
    timed = []
    for bar, starts in sorted(placement.starts.items()):
        written = bars[bar]
        entry: dict[str, Any] = {"start_sample": starts[0], "end_sample": starts[-1], "numerator": written.numerator,
                                 "denominator": written.denominator}
        if len(starts) - 1 == written.numerator:
            entry["beats"] = list(starts[:-1])
        timed.append(entry)
    return {"sample_rate": recording.sample_rate, "alignment": {"method": ALIGNMENT_METHOD},
            "layers": [{"role": "written", "bars": timed}]}


def notes_payloads(bars: Sequence[PlayedBar], parts: Sequence[Part], recording: Recording, placement: Placement,
                   arrangement: bool = False) -> list[tuple[str, dict[str, Any]]]:
    """A name and a notes version 2 payload for each part of each stretch.
    A part with no note in a stretch gives none: such a claim cannot be made,
    so the stretch stays unread for it. A note held past its stretch is cut
    at the stretch's end."""
    made = []
    for number, stretch in enumerate(placement.stretches):
        for part in parts:
            up = 0 if part.unpitched else placement.transposition
            found: dict[tuple[int, int], dict[str, Any]] = {}
            for note in part.notes:
                if not stretch.first <= note.bar <= stretch.last:
                    continue
                pitch = None if note.pitch is None else note.pitch + up
                if pitch is not None and not 0 <= pitch <= 127:
                    continue
                bar, starts = bars[note.bar], placement.starts[note.bar]
                onset = _sample(bar, starts, note.at)
                if onset >= stretch.end:
                    continue
                bar_end, end_at, end = note.bar, note.at + note.duration, stretch.end
                while bar_end <= stretch.last:
                    if end_at <= bars[bar_end].length:
                        end = _sample(bars[bar_end], placement.starts[bar_end], end_at)
                        break
                    end_at -= bars[bar_end].length
                    bar_end += 1
                entry: dict[str, Any] = {"onset_sample": onset, "offset_sample": max(onset + 1, min(end, stretch.end))}
                entry.update({"muted": True} if pitch is None else {"pitch": pitch})
                if note.velocity is not None and 1 <= note.velocity <= 127:
                    entry["velocity"] = note.velocity
                entry["locator"] = {"bar": bar.written + 1, "at": _length(note.at),
                                    "duration": _length(max(note.duration, Fraction(1, MAX_UNIT)))}
                key = (onset, -1 if pitch is None else pitch)
                # Two voices on one pitch are one note, the longer.
                if key not in found or found[key]["offset_sample"] < entry["offset_sample"]:
                    found[key] = entry
            if not found:
                continue
            payload: dict[str, Any] = {
                "sample_rate": recording.sample_rate, "part": _clip(part.name or f"track {part.index + 1}"),
                "track": part.track, "alignment": {"method": ALIGNMENT_METHOD},
                "range": {"start_sample": stretch.start, "end_sample": stretch.end},
                "notes": [found[key] for key in sorted(found)]}
            if part.unpitched:
                payload["unpitched"] = True
            if part.track == "bass":
                payload["bass"] = True
            if arrangement:
                payload["arrangement"] = True
            if part.strings and not up:     # moved, the file's strings are not the ones that sound
                payload["strings"] = list(part.strings)
                if part.capo:
                    payload["capo"] = part.capo
            made.append((f"notes-{part.index}-{number}", payload))
    return made
