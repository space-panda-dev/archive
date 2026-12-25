"""Guitar Pro 6, 7 and 8 files (`.gpx`, `.gp`) into a `Transcription`.

Both hold one XML score, `score.gpif`: version 7 in a zip, version 6 in its
own packed file system (`BCFZ`, `BCFS`). Guitar Pro 3 to 5 (`.gp3` to `.gp5`)
is another, binary format, and is refused by name.

A pitch is what sounds: the open string, the capo and the fret. A track's
written transposition is about its staff, and changes nothing here. Left out,
and counted in `left_out`: grace notes, which have no length of their own,
and drum notes that name a kit's own element and no MIDI key.
"""

from __future__ import annotations

import io
import xml.etree.ElementTree as ElementTree
import zipfile
from collections import Counter
from fractions import Fraction

from transcription import Bar, Note, Track, Transcription, TranscriptionError

MAX_SCORE = 64 * 1024 * 1024
SECTOR = 0x1000
VALUES = {"Whole": Fraction(1), "Half": Fraction(1, 2), "Quarter": Fraction(1, 4), "Eighth": Fraction(1, 8),
          "16th": Fraction(1, 16), "32nd": Fraction(1, 32), "64th": Fraction(1, 64), "128th": Fraction(1, 128),
          "256th": Fraction(1, 256)}


# ---------------------------------------------------------------------------
# The container


def _unpack(data: bytes) -> bytes:
    """BCFZ: a size, then bits: 1 copies earlier bytes, 0 gives up to three."""
    size = int.from_bytes(data[4:8], "little")
    if size > MAX_SCORE:
        raise TranscriptionError("its score is too large")
    body, at, out = data[8:], 0, bytearray()
    total = 8 * len(body)

    def bits(count: int, low_first: bool = False) -> int:
        nonlocal at
        value = 0
        for k in range(count):
            bit = body[at >> 3] >> (7 - (at & 7)) & 1
            value = value | bit << k if low_first else value << 1 | bit
            at += 1
        return value

    # The last few bits only fill a byte; nothing whole fits in them.
    while len(out) < size and at + 11 <= total:
        if bits(1):
            width = bits(4)
            if at + 2 * width > total:
                break
            back, count = bits(width, True), bits(width, True)
            if not 0 < back <= len(out):
                raise TranscriptionError("its packed score points outside itself")
            start = len(out) - back
            out += out[start:start + min(count, back)]
        else:
            count = bits(2, True)
            if at + 8 * count > total:
                break
            out += bytes(bits(8) for _ in range(count))
    return bytes(out)


def _file_system(data: bytes) -> dict[str, bytes]:
    """BCFS: sectors of 4 KiB; a file's own sector lists those that hold it."""
    data = data[4:]

    def number(at: int) -> int:
        return int.from_bytes(data[at:at + 4], "little")

    files = {}
    for at in range(SECTOR, len(data), SECTOR):
        if number(at) != 2:
            continue
        name = data[at + 4:at + 0x83].split(b"\0")[0].decode("latin-1")
        held = bytearray()
        for entry in range(at + 0x94, min(at + SECTOR, len(data)), 4):
            sector = number(entry) * SECTOR
            if not sector:
                break
            held += data[sector:sector + SECTOR]
        files[name] = bytes(held[:number(at + 0x8C)])
    return files


def score_of(data: bytes) -> bytes:
    """The `score.gpif` of a file."""
    if data[:2] == b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as held:
                if held.getinfo("Content/score.gpif").file_size > MAX_SCORE:
                    raise TranscriptionError("its score is too large")
                return held.read("Content/score.gpif")
        except (KeyError, zipfile.BadZipFile) as error:
            raise TranscriptionError(f"it is a zip without a Guitar Pro score: {error}") from None
    if b"FICHIER GUITAR PRO" in data[:32]:
        raise TranscriptionError("it is a Guitar Pro 3 to 5 file, which is not read yet; "
                                 "saved again by a newer Guitar Pro it can be")
    if data[:4] == b"BCFZ":
        data = _unpack(data)
    if data[:4] != b"BCFS":
        raise TranscriptionError("it is not a MIDI or Guitar Pro file")
    files = _file_system(data)
    if "score.gpif" not in files:
        raise TranscriptionError("it holds no score")
    return files["score.gpif"]


# ---------------------------------------------------------------------------
# The score


def _properties(element: ElementTree.Element) -> dict[str, ElementTree.Element]:
    return {p.get("name", ""): p for p in element.iter("Property")}


def _rhythm(element: ElementTree.Element) -> Fraction:
    length = VALUES[element.findtext("NoteValue", "")]
    dots = element.find("AugmentationDot")
    if dots is not None:
        length *= 2 - Fraction(1, 2 ** int(dots.get("count", "1")))
    tuplet = element.find("PrimaryTuplet")
    if tuplet is not None:
        length *= Fraction(int(tuplet.get("den") or tuplet.findtext("Den", "")),
                           int(tuplet.get("num") or tuplet.findtext("Num", "")))
    return length


def _track(element: ElementTree.Element) -> tuple[Track, list[tuple[Track, tuple[int, ...], int]]]:
    """A track, and its staves with each one's strings and capo."""
    program = element.find(".//Program")
    kit = "drum" in element.findtext("InstrumentSet/Type", "").lower()
    general = element.find("GeneralMidi")
    channel = element.findtext("GeneralMidi/PrimaryChannel") or element.findtext("MidiConnection/PrimaryChannel")
    track = Track((element.findtext("Name") or "").strip(), None if program is None else int(program.text or 0),
                  kit or channel == "9" or (general is not None and general.get("table") == "Percussion"))
    staves = []
    # Version 6 lists no staves: an instrument whose name ends in "gs", a grand staff, has two.
    instrument = element.find("Instrument")
    grand = instrument is not None and (instrument.get("ref") or "").endswith("-gs")
    for staff in element.findall("Staves/Staff") or [element] * (2 if grand else 1):
        held = _properties(staff)
        tuning, capo = held.get("Tuning"), held.get("CapoFret")
        strings = tuple(int(p) for p in (tuning.findtext("Pitches") or "").split()) if tuning is not None else ()
        staves.append((track, strings, int(capo.findtext("Fret") or 0) if capo is not None else 0))
    if len(staves) == 1:
        _, track.strings, track.capo = staves[0]
    return track, staves


def _pitch(held: dict[str, ElementTree.Element], strings: tuple[int, ...], capo: int) -> int | None:
    if "Midi" in held:
        return int(held["Midi"].findtext("Number", ""))
    if "Fret" in held and "String" in held and strings:
        return strings[int(held["String"].findtext("String", ""))] + capo + int(held["Fret"].findtext("Fret", ""))
    if "Tone" in held and "Octave" in held:
        return 12 * int(held["Octave"].findtext("Number", "")) + int(held["Tone"].findtext("Step", ""))
    return None


def _bar(element: ElementTree.Element) -> Bar:
    numerator, denominator = (int(x) for x in element.findtext("Time", "").split("/"))
    repeat = element.find("Repeat")
    closes = repeat is not None and repeat.get("end") == "true"
    jumps = [j.text or "" for j in element.findall("Directions/Jump")]
    return Bar(numerator, denominator,
               label=next((said for part in ("Text", "Letter")
                           if (said := " ".join(element.findtext(f"Section/{part}", "").split()))), None),
               opens=repeat is not None and repeat.get("start") == "true",
               plays=max(2, int(repeat.get("count") or 2)) if closes else 0,
               endings=frozenset(int(e) for e in (element.findtext("AlternateEndings") or "").split()),
               jump=jumps[0] if jumps else None)


def _read(root: ElementTree.Element) -> Transcription:
    def table(path: str) -> dict[str | None, ElementTree.Element]:
        return {e.get("id"): e for e in root.findall(path)}

    bars, voices, beats = table("Bars/Bar"), table("Voices/Voice"), table("Beats/Beat")
    notes = table("Notes/Note")
    rhythms = {k: _rhythm(e) for k, e in table("Rhythms/Rhythm").items()}
    pairs = [_track(e) for e in root.findall("Tracks/Track")]
    tracks = [track for track, _ in pairs]
    staves = [staff for _, held in pairs for staff in held]
    # The last note of each staff, voice, string and pitch: what a tie goes on from.
    last: list[dict[tuple, int]] = [{} for _ in staves]
    left_out: Counter[str] = Counter()
    written = []
    for index, master in enumerate(root.findall("MasterBars/MasterBar")):
        written.append(_bar(master))
        cells = master.findtext("Bars", "").split()
        if len(cells) != len(staves):
            raise TranscriptionError(f"bar {index + 1} is written on {len(cells)} staves, but its tracks have "
                                     f"{len(staves)}: whose notes are whose is not known")
        for number, bar in enumerate(cells):
            if bar == "-1":
                continue
            track, strings, capo = staves[number]
            for voice_index, voice in enumerate(bars[bar].findtext("Voices", "").split()):
                if voice == "-1":
                    continue
                at = Fraction(0)
                for reference in voices[voice].findtext("Beats", "").split():
                    beat = beats[reference]
                    held = (beat.findtext("Notes") or "").split()
                    if beat.find("GraceNotes") is not None:
                        left_out["grace notes"] += len(held)
                        continue
                    length = rhythms[beat.find("Rhythm").get("ref")]
                    for name in held:
                        element = notes[name]
                        told = _properties(element)
                        pitch = _pitch(told, strings, capo)
                        muted = "Muted" in told and not track.percussion
                        if pitch is None and not muted:
                            left_out["drum notes with no MIDI key" if track.percussion else "notes with no pitch"] += 1
                            continue
                        string = told["String"].findtext("String") if "String" in told else None
                        key = (voice_index, string, pitch)
                        tie = element.find("Tie")
                        if tie is not None and tie.get("destination") == "true" and key in last[number]:
                            place = last[number][key]
                            before = track.notes[place]
                            track.notes[place] = Note(before.bar, before.at, before.duration + length, before.pitch)
                            continue
                        last[number][key] = len(track.notes)
                        track.notes.append(Note(index, at, length, None if muted else pitch))
                    at += length
    if not written:
        raise TranscriptionError("its score has no bars")
    tempo = next((float(a.findtext("Value", "").split()[0])
                  for a in root.findall("MasterTrack/Automations/Automation") if a.findtext("Type") == "Tempo"), None)
    return Transcription("guitar-pro", tempo, written, [t for t in tracks if t.notes],
                         [f"{count} {what}" for what, count in sorted(left_out.items())])


def read_guitar_pro(data: bytes) -> Transcription:
    score = score_of(data)
    if b"<!DOCTYPE" in score or b"<!ENTITY" in score:
        raise TranscriptionError("its score declares entities, which no Guitar Pro score does")
    try:
        return _read(ElementTree.fromstring(score))
    except TranscriptionError:
        raise
    except (ElementTree.ParseError, KeyError, ValueError, IndexError, AttributeError, ZeroDivisionError) as error:
        raise TranscriptionError(f"its score is malformed: {type(error).__name__} {error}") from None
