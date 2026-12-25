"""Standard MIDI files, formats 0 and 1, into a `Transcription`.

Each channel of each MIDI track is a track. The bars follow the file's time
signatures, 4/4 until one is given. A MIDI file has no repeats: it is written
as it is played, and holds no muted hits. Some files let every note go the
moment it is struck; such a note lasts one tick, the least a length can be.
"""

from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from fractions import Fraction

from transcription import MAX_PLAYED, Bar, Note, Track, Transcription, TranscriptionError

PERCUSSION = 9
DATA_BYTES = {0x8: 2, 0x9: 2, 0xA: 2, 0xB: 2, 0xC: 1, 0xD: 1, 0xE: 2}


class _Bytes:
    def __init__(self, data: bytes):
        self.data, self.at = data, 0

    def take(self, count: int) -> bytes:
        if self.at + count > len(self.data):
            raise TranscriptionError("the MIDI file ends in the middle of an event")
        self.at += count
        return self.data[self.at - count:self.at]

    def number(self, count: int) -> int:
        return int.from_bytes(self.take(count), "big")

    def variable(self) -> int:
        value = 0
        for _ in range(4):
            byte = self.number(1)
            value = value << 7 | byte & 0x7F
            if byte < 0x80:
                return value
        raise TranscriptionError("a MIDI length runs past four bytes")


def _events(data: bytes):
    """(tick, status, bytes) of one track chunk; a meta event's status is
    0xFF and its bytes start with its type."""
    source, tick, running = _Bytes(data), 0, 0
    while source.at < len(data):
        tick += source.variable()
        status = source.number(1)
        if status == 0xFF:
            kind = source.take(1)
            body = source.take(source.variable())
            if kind == b"\x2f":
                yield tick, 0xFF, kind
                return
            yield tick, 0xFF, kind + body
        elif status in (0xF0, 0xF7):
            source.take(source.variable())
        else:
            if status < 0x80:
                source.at -= 1
                status = running
            if not 0x80 <= status < 0xF0:
                raise TranscriptionError(f"a MIDI event has the unknown status {status:#04x}")
            running = status
            # Some files hold data bytes over 127; they mean "as much as there is".
            yield tick, status, bytes(min(b, 127) for b in source.take(DATA_BYTES[status >> 4]))


def _text(data: bytes) -> str:
    try:
        return data.decode("utf-8").strip(" \0\r\n\t")
    except UnicodeDecodeError:
        return data.decode("latin-1").strip(" \0\r\n\t")


def _bars(signatures: list[tuple[int, int, int]], whole: int, end: int) -> tuple[list[Bar], list[Fraction]]:
    """The bars up to `end`, in ticks. A signature inside a bar holds from the
    next one, unless it is within a sixty-fourth of the bar line."""
    signatures = sorted(signatures, key=lambda s: s[0])
    bars: list[Bar] = []
    starts: list[Fraction] = []
    at, k, now = Fraction(0), 0, (4, 4)
    while at < end or not bars:
        while k < len(signatures) and signatures[k][0] <= at + Fraction(whole, 64):
            now = signatures[k][1:]
            k += 1
        bars.append(Bar(*now))
        starts.append(at)
        at += bars[-1].length * whole
        if len(bars) > MAX_PLAYED:
            raise TranscriptionError(f"it has more than {MAX_PLAYED} bars")
    return bars, starts


def read_midi(data: bytes) -> Transcription:
    source = _Bytes(data)
    if source.data[:4] != b"MThd":
        raise TranscriptionError("it is not a MIDI file")
    source.take(4)
    header = _Bytes(source.take(source.number(4)))
    kind, _, division = header.number(2), header.number(2), header.number(2)
    if kind not in (0, 1):
        raise TranscriptionError(f"MIDI format {kind} holds separate patterns, not one song")
    if division & 0x8000 or not division:
        raise TranscriptionError("its times are film frames, not beats")
    whole = 4 * division

    signatures: list[tuple[int, int, int]] = []
    tempos: list[tuple[int, float]] = []
    raw: dict[tuple[int, int], list[tuple[int, int, int, int]]] = defaultdict(list)
    names: dict[int, str] = {}
    programs: dict[tuple[int, int], int] = {}
    index = end = 0
    while len(data) - source.at >= 8:
        chunk, size = source.take(4), source.number(4)
        body = source.take(size)
        if chunk != b"MTrk":
            continue
        sounding: dict[tuple[int, int], tuple[int, int]] = {}
        current: dict[int, int] = {}
        tick = 0
        for tick, status, held in _events(body):
            channel = status & 0x0F
            if status == 0xFF:
                if held[0] == 0x03 and index not in names:
                    names[index] = _text(held[1:])
                elif held[0] == 0x51 and len(held) == 4 and any(held[1:]):
                    tempos.append((tick, 60_000_000 / int.from_bytes(held[1:], "big")))
                elif held[0] == 0x58 and len(held) >= 3 and held[1] and held[2] <= 6:
                    signatures.append((tick, held[1], 2 ** held[2]))
            elif status >> 4 == 0xC:
                current[channel] = held[0]
            elif status >> 4 in (0x8, 0x9):
                # Struck again before it was let go, a note ends there.
                if (channel, held[0]) in sounding:
                    start, velocity = sounding.pop((channel, held[0]))
                    raw[index, channel].append((start, tick, held[0], velocity))
                if status >> 4 == 0x9 and held[1]:
                    programs.setdefault((index, channel), current.get(channel, 0))
                    sounding[channel, held[0]] = (tick, held[1])
        for (channel, pitch), (start, velocity) in sounding.items():
            raw[index, channel].append((start, tick, pitch, velocity))
        end = max(end, tick)
        index += 1

    bars, starts = _bars(signatures, whole, end)
    tracks = []
    for (number, channel), played in sorted(raw.items()):
        track = Track(names.get(number, ""), programs[number, channel], channel == PERCUSSION)
        for start, stop, pitch, velocity in sorted(played):
            bar = bisect_right(starts, start) - 1
            track.notes.append(Note(bar, (start - starts[bar]) / whole, Fraction(max(1, stop - start), whole), pitch, velocity))
        if track.notes:
            tracks.append(track)
    tempo = min(tempos, key=lambda t: t[0])[1] if tempos else 120.0
    return Transcription("midi", tempo, bars, tracks)
