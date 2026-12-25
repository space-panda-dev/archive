"""Guitar Pro 3, 4 and 5 files (`.gp3` to `.gp5`) into a `Transcription`.

A binary format with no lengths to skip by: each field is read in turn, and
its presence depends on flags before it. It was never published. The layout
followed here is the one PyGuitarPro (LGPL-3.0) works out and documents; no
code is taken from it. What Archive does not use is passed over by its size.

Pitches are what sounds: the open string, the capo and the fret. A drum
track's fret is the MIDI key itself. Left out and counted: grace notes, and
ties that hold on to no note.
"""

from __future__ import annotations

import re
from collections import Counter
from fractions import Fraction

from transcription import MAX_PLAYED, Bar, Note, Track, Transcription, TranscriptionError, to_coda

HEADER = re.compile(rb"FICHIER GUITAR PRO v([345])\.(\d\d)")
PERCUSSION = 9
MAX_TRACKS = 256
MAX_BEATS = 1000
TIE, DEAD = 2, 3
EMPTY = 0
# How many notes stand in the time of how many.
TUPLETS = {3: 2, 5: 4, 6: 4, 7: 4, 9: 8, 10: 8, 11: 8, 12: 8, 13: 8}
JUMPS = ("Da Capo", "Da Capo al Coda", "Da Capo al Double Coda", "Da Capo al Fine", "Da Segno", "Da Segno al Coda",
         "Da Segno al Double Coda", "Da Segno al Fine", "Da Segno Segno", "Da Segno Segno al Coda",
         "Da Segno Segno al Double Coda", "Da Segno Segno al Fine", "Da Coda", "Da Double Coda")


class _Source:
    def __init__(self, data: bytes):
        self.data, self.at = data, 0

    def take(self, count: int) -> bytes:
        if count < 0 or self.at + count > len(self.data):
            raise TranscriptionError("the Guitar Pro file ends early, or is damaged")
        self.at += count
        return self.data[self.at - count:self.at]

    def number(self, size: int) -> int:
        return int.from_bytes(self.take(size), "little", signed=True)

    def flags(self) -> int:
        return self.take(1)[0]

    def text(self) -> str:
        """A length that counts the length byte after it, then the text."""
        held = self.take(max(self.number(4), 1))
        return held[1:1 + held[0]].decode("cp1252", "replace").strip()

    def fixed(self, size: int) -> str:
        held = self.take(1 + size)
        return held[1:1 + min(held[0], size)].decode("cp1252", "replace").strip()

    def count(self, most: int, what: str) -> int:
        value = self.number(4)
        if not 0 <= value <= most:
            raise TranscriptionError(f"the Guitar Pro file says it has {value} {what}, so it is damaged")
        return value


class _Reader:
    def __init__(self, data: bytes):
        self.source = _Source(data)
        found = HEADER.match(self.source.fixed(30).encode("cp1252", "replace"))
        if not found:
            raise TranscriptionError("it is not a whole Guitar Pro 3 to 5 file")
        self.version = int(found[1])
        self.first_five = self.version == 5 and found[2] == b"00"
        self.left_out: Counter[str] = Counter()

    # --- the song -----------------------------------------------------------

    def song(self) -> Transcription:
        source, version = self.source, self.version
        for _ in range(9 if version == 5 else 8):       # title to instructions
            source.text()
        for _ in range(source.count(10_000, "notice lines")):
            source.text()
        if version < 5:
            source.take(1)                              # triplet feel
        if version > 3:
            source.take(4)                              # lyrics: a track, then five lines
            for _ in range(5):
                source.take(4)
                source.take(source.number(4))
        if version == 5:
            source.take(0 if self.first_five else 19)   # master volume and equalizer
            source.take(30)                             # page setup
            for _ in range(11):                         # its ten lines, and the tempo's name
                source.text()
        tempo = source.number(4)
        if version == 5 and not self.first_five:
            source.take(1)
        source.take(4 if version == 3 else 5)           # key, octave
        programs = [(source.number(4), source.take(8))[0] for _ in range(64)]
        jumps: dict[int, str] = {}
        if version == 5:
            source.take(10)                             # where the coda, segno and fine signs stand
            for name in JUMPS:
                if (number := source.number(2)) > 0 and not to_coda(name):
                    jumps[number - 1] = name
            source.take(4)
        bar_count = source.count(MAX_PLAYED, "bars")
        track_count = source.count(MAX_TRACKS, "tracks")
        if not bar_count:
            raise TranscriptionError("its score has no bars")
        bars = self.bars(bar_count, jumps)
        tracks = [self.track(index, programs) for index in range(track_count)]
        if version == 5:
            source.take(2 if self.first_five else 1)
        last: list[dict[tuple[int, int], int]] = [{} for _ in tracks]
        for index in range(bar_count):
            for track, held in zip(tracks, last):
                for voice in range(2 if version == 5 else 1):
                    at = Fraction(0)
                    for _ in range(source.count(MAX_BEATS, "beats in a bar")):
                        at += self.beat(track, held, index, voice, at)
                if version == 5 and source.at < len(source.data):
                    source.take(1)                      # line break; the last one may be missing
        return Transcription("guitar-pro", float(tempo), bars, [t for t in tracks if t.notes],
                             [f"{count} {what}" for what, count in sorted(self.left_out.items())])

    def bars(self, count: int, jumps: dict[int, str]) -> list[Bar]:
        source, bars = self.source, []
        numerator, denominator, taken = 4, 4, frozenset()
        for index in range(count):
            if self.version == 5 and index:
                source.take(1)
            flags = source.flags()
            if flags & 0x01:
                numerator = source.number(1)
            if flags & 0x02:
                denominator = source.number(1)
            if numerator < 1 or denominator < 1:
                raise TranscriptionError(f"bar {index + 1} has the time signature {numerator}/{denominator}")
            opens = bool(flags & 0x04)
            # Versions 3 and 4 count the times it goes back, version 5 the times it is played.
            plays = max(2, source.number(1) + (self.version < 5)) if flags & 0x08 else 0
            endings, label = frozenset(), None
            if opens:
                taken = frozenset()
            if flags & 0x10 and self.version < 5:
                # "Up to the third time": those that no ending before it has.
                endings = frozenset(range(1, min(source.flags(), 8) + 1)) - taken
                taken |= endings
            if flags & 0x20:
                label = source.text() or None
                source.take(4)
            if flags & 0x40:
                source.take(2)
            if self.version == 5:
                if flags & 0x10:
                    mask = source.flags()
                    endings = frozenset(k + 1 for k in range(8) if mask >> k & 1)
                if flags & 0x03:
                    source.take(4)
                source.take(1 if flags & 0x10 else 2)   # triplet feel
            bars.append(Bar(numerator, denominator, label, opens, plays, endings, jumps.get(index)))
        return bars

    def track(self, index: int, programs: list[int]) -> Track:
        source = self.source
        if self.version == 5 and (index == 0 or self.first_five):
            source.take(1)
        flags = source.flags()
        name = source.fixed(40)
        strings = source.count(7, "strings")
        tuning = tuple(source.number(4) for _ in range(7))[:strings]
        source.take(4)
        channel = source.number(4) - 1
        source.take(8)
        capo = source.number(4)
        source.take(4)
        if self.version == 5:
            source.take(44 if self.first_five else 45)
            source.take(0 if self.first_five else 4)
            if not self.first_five:
                source.text(), source.text()
        program = programs[channel] if 0 <= channel < len(programs) else None
        # The first string is the highest here; `strings` begins with the lowest.
        return Track(name, program if program is not None and 0 <= program < 128 else None,
                     bool(flags & 0x01) or channel % 16 == PERCUSSION, tuning[::-1], capo)

    # --- a beat -------------------------------------------------------------

    def beat(self, track: Track, last: dict[tuple[int, int], int], bar: int, voice: int, at: Fraction) -> Fraction:
        source = self.source
        flags = source.flags()
        status = source.flags() if flags & 0x40 else None
        value = source.number(1)
        if not -2 <= value <= 5:
            raise TranscriptionError(f"bar {bar + 1} holds a length that is none, so the file is damaged")
        length = Fraction(1, 2 ** (value + 2))
        if flags & 0x01:
            length *= Fraction(3, 2)
        if flags & 0x20:
            count = source.number(4)
            length *= Fraction(TUPLETS.get(count, count), count) if count > 0 else 1
        if flags & 0x02:
            self.chord()
        if flags & 0x04:
            source.text()
        if flags & 0x08:
            self.beat_effects()
        if flags & 0x10:
            self.mix_change()
        played = source.flags()
        for string in range(1, 8):
            if played & 1 << 7 - string and string <= len(track.strings):
                self.note(track, last, bar, voice, string, at, length)
        if self.version == 5 and source.number(2) & 0x0800:
            source.take(1)
        return Fraction(0) if status == EMPTY else length

    def note(self, track: Track, last: dict[tuple[int, int], int], bar: int, voice: int, string: int, at: Fraction,
             length: Fraction) -> None:
        source = self.source
        flags = source.flags()
        kind = source.flags() if flags & 0x20 else 0
        if flags & 0x01 and self.version < 5:
            source.take(2)
        if flags & 0x10:
            source.take(1)
        fret = source.number(1) if flags & 0x20 else 0
        if flags & 0x80:
            source.take(2)
        if self.version == 5:
            source.take(9 if flags & 0x01 else 1)
        if flags & 0x08:
            self.note_effects()
        key = (voice, string)
        if kind == TIE:
            if key not in last:
                self.left_out["ties to no note"] += 1
                return
            before = track.notes[last[key]]
            track.notes[last[key]] = Note(before.bar, before.at, before.duration + length, before.pitch)
        elif kind:
            pitch = track.strings[-string] + track.capo + max(fret, 0)
            if kind == DEAD and not track.percussion:
                pitch = None
            elif not 0 <= pitch <= 127:
                raise TranscriptionError(f"bar {bar + 1} holds the pitch {pitch}, so the file is damaged")
            last[key] = len(track.notes)
            track.notes.append(Note(bar, at, length, pitch))

    # --- what is passed over ------------------------------------------------

    def chord(self) -> None:
        source = self.source
        if source.flags():
            source.take(124 if self.version == 3 else 106)
        else:
            source.text()
            if source.number(4):
                source.take(24)

    def bend(self) -> None:
        self.source.take(5)
        self.source.take(9 * self.source.count(1000, "points in a bend"))

    def beat_effects(self) -> None:
        source = self.source
        flags = source.flags()
        more = source.flags() if self.version > 3 else 0
        if flags & 0x20:
            source.take(1 if self.version > 3 else 5)
        if more & 0x04:
            self.bend()
        if flags & 0x40:
            source.take(2)
        if more & 0x02:
            source.take(1)

    def mix_change(self) -> None:
        source = self.source
        source.take(1)
        if self.version == 5:
            source.take(16)
        changes = [source.number(1) for _ in range(6)]
        if self.version == 5:
            source.text()
        source.take(sum(1 for change in changes if change >= 0) if (tempo := source.number(4)) < 0 else
                    sum(1 for change in changes if change >= 0) + 1)
        if self.version == 5 and not self.first_five and tempo >= 0:
            source.take(1)
        source.take({3: 0, 4: 1, 5: 2}[self.version])
        if self.version == 5 and not self.first_five:
            source.text(), source.text()

    def note_effects(self) -> None:
        source = self.source
        flags = source.flags()
        more = source.flags() if self.version > 3 else 0
        if flags & 0x01:
            self.bend()
        if flags & 0x10:
            source.take(5 if self.version == 5 else 4)
            self.left_out["grace notes"] += 1
        if more & 0x04:
            source.take(1)
        if more & 0x08:
            source.take(1)
        if more & 0x10:
            kind = source.flags()
            if self.version == 5:
                source.take({2: 3, 3: 1}.get(kind, 0))
        if more & 0x20:
            source.take(2)


def read_old_guitar_pro(data: bytes) -> Transcription:
    return _Reader(data).song()
