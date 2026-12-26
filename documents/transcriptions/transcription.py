"""What a transcription file says, whatever its format (ADR 0141, section 1):
its written bars, the order they are played in, and each track's notes.

A reader (`midi.py`, `gpif.py`, `gp5.py`) gives the written bars and notes;
`played_order` plays out the repeats. Places and lengths are exact fractions
of a whole note, so triplets need no rounding. Nothing here knows a
recording: placing the notes on one is another step.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction

MAX_PLAYED = 10_000         # bars; a file that plays more is damaged, not long


class TranscriptionError(ValueError):
    """The file cannot be read by the rules here; the message says why."""


@dataclass(frozen=True)
class Bar:
    """One written bar. `plays`: how many times the repeat closing here is
    played in all, 0 for none. `endings`: the passes it belongs to, empty when
    it says none. `jump`: the direction leaving it, such as "Da Segno"."""

    numerator: int
    denominator: int
    label: str | None = None
    opens: bool = False
    plays: int = 0
    endings: frozenset[int] = frozenset()
    jump: str | None = None

    @property
    def length(self) -> Fraction:
        return Fraction(self.numerator, self.denominator)


@dataclass(frozen=True)
class Note:
    """`bar` is an index into the written bars, `at` its offset from that
    bar's downbeat. `pitch` is None for a muted hit."""

    bar: int
    at: Fraction
    duration: Fraction
    pitch: int | None
    velocity: int | None = None


@dataclass
class Track:
    name: str
    program: int | None         # General MIDI, 0 to 127
    percussion: bool = False
    strings: tuple[int, ...] = ()
    capo: int = 0
    notes: list[Note] = field(default_factory=list)


@dataclass
class Transcription:
    format: str
    tempo: float | None         # quarter notes a minute, at the start
    bars: list[Bar]
    tracks: list[Track]
    left_out: list[str] = field(default_factory=list)      # what the file holds and this did not read


@dataclass(frozen=True)
class Played:
    """Indices of written bars in the order they are played, and the jump
    that ended the reading, if one did."""

    order: tuple[int, ...]
    stopped_by: str | None = None


def to_coda(direction: str) -> bool:
    """"Da Coda" and "Da Double Coda" are passed over until a D.S. or D.C. was
    taken, so they never end a reading that stops at those."""
    return direction.replace(" ", "") in ("DaCoda", "DaDoubleCoda")


def _endings(bars: list[Bar]) -> list[frozenset[int]]:
    """Each bar's passes: an ending marked on its first bar only holds until
    the repeat closes. A mark on a bar that opens a repeat is about the one
    before it, whose last ending that bar is, and is not asked of its own."""
    found, held = [], frozenset()
    for bar in bars:
        held = frozenset() if bar.opens else bar.endings or held
        found.append(held)
        if bar.plays:
            held = frozenset()
    return found


def played_order(bars: list[Bar]) -> Played:
    """The bars with every repeat played out. A jump (D.S., D.C., to a coda)
    is not followed: the order ends with the bar that holds it."""
    endings = _endings(bars)
    order: list[int] = []
    start, turn, i = 0, 1, 0
    while i < len(bars):
        bar = bars[i]
        if bar.opens and i != start:
            start, turn = i, 1
        if endings[i] and turn not in endings[i]:
            i += 1
            continue
        order.append(i)
        if len(order) > MAX_PLAYED:
            raise TranscriptionError(f"its repeats play more than {MAX_PLAYED} bars")
        if bar.plays:
            # A later ending may ask for more turns than the sign itself says.
            total, k = max(bar.plays, *endings[i], 0), i + 1
            while k < len(bars) and endings[k] and not bars[k].opens:
                total = max(total, *endings[k])
                k += 1
            if turn < total:
                i, turn = start, turn + 1
                continue
            start, turn, after = k, 1, k
        else:
            after = i + 1
        if bar.jump:            # taken once the repeat it stands in is done
            return Played(tuple(order), bar.jump)
        i = after
    return Played(tuple(order))


def played_notes(track: Track, played: Played) -> list[Note]:
    """A track's notes with `bar` an index into the played bars, in order."""
    held: dict[int, list[Note]] = {}
    for note in track.notes:
        held.setdefault(note.bar, []).append(note)
    return [Note(k, n.at, n.duration, n.pitch, n.velocity) for k, written in enumerate(played.order)
            for n in sorted(held.get(written, []), key=lambda n: (n.at, -1 if n.pitch is None else n.pitch))]
