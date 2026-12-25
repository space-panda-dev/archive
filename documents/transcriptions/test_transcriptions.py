"""The MIDI and Guitar Pro readers, on files made here. Every note is invented."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from fractions import Fraction as F
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]

import documents  # noqa: E402
from gp5 import read_old_guitar_pro  # noqa: E402
from gpif import SECTOR, read_guitar_pro  # noqa: E402
from midi import read_midi  # noqa: E402
from transcription import Bar, Note, Track, TranscriptionError, played_notes, played_order  # noqa: E402


def four(**said) -> Bar:
    return Bar(4, 4, **{k: frozenset(v) if k == "endings" else v for k, v in said.items()})


def order(*bars: Bar) -> list[int]:
    return list(played_order(list(bars)).order)


class PlayedOrder(unittest.TestCase):
    def test_a_repeat_is_played_as_often_as_it_says(self):
        self.assertEqual(order(four(), four(opens=True), four(plays=3), four()), [0, 1, 2, 1, 2, 1, 2, 3])
        self.assertEqual(order(four(), four(plays=2), four()), [0, 1, 0, 1, 2])     # none opened: from the top

    def test_endings_are_taken_in_turn(self):
        self.assertEqual(order(four(opens=True), four(endings={1}, plays=2), four(endings={2}), four()),
                         [0, 1, 0, 2, 3])

    def test_an_ending_marked_on_its_first_bar_holds_to_the_repeat_sign(self):
        self.assertEqual(order(four(opens=True), four(endings={1}), four(plays=2), four(endings={2}), four()),
                         [0, 1, 2, 0, 3, 4])

    def test_a_later_ending_asks_for_another_turn(self):
        self.assertEqual(order(four(opens=True), four(endings={1, 2}, plays=2), four(endings={3}), four()),
                         [0, 1, 0, 1, 0, 2, 3])

    def test_a_last_ending_may_open_the_next_repeat(self):
        self.assertEqual(order(four(opens=True), four(endings={1}, plays=2), four(endings={2}, opens=True),
                               four(plays=2), four()), [0, 1, 0, 2, 3, 2, 3, 4])

    def test_a_jump_ends_the_reading_once_its_repeat_is_done(self):
        played = played_order([four(opens=True), four(plays=2, jump="Da Segno"), four()])
        self.assertEqual((played.order, played.stopped_by), ((0, 1, 0, 1), "Da Segno"))

    def test_repeats_without_end_are_refused(self):
        with self.assertRaises(TranscriptionError):
            played_order([four(plays=20_000)])

    def test_notes_are_played_out_with_their_bars(self):
        track = Track("a part", 0, notes=[Note(1, F(1, 2), F(1, 4), 60), Note(1, F(0), F(1, 4), None)])
        played = played_order([four(), four(plays=2)])
        self.assertEqual([(n.bar, n.at, n.pitch) for n in played_notes(track, played)],
                         [(1, 0, None), (1, F(1, 2), 60), (3, 0, None), (3, F(1, 2), 60)])


# ---------------------------------------------------------------------------
# MIDI


def variable(value: int) -> bytes:
    out = [value & 0x7F]
    while value := value >> 7:
        out.insert(0, value & 0x7F | 0x80)
    return bytes(out)


def smf(*tracks: list[tuple[int, bytes]], division: int = 480, kind: int = 1) -> bytes:
    """Each track: (ticks since the event before, event)."""
    out = b"MThd" + (6).to_bytes(4, "big") + b"".join(x.to_bytes(2, "big") for x in (kind, len(tracks), division))
    for events in tracks:
        body = b"".join(variable(delta) + event for delta, event in [*events, (0, b"\xff\x2f\x00")])
        out += b"MTrk" + len(body).to_bytes(4, "big") + body
    return out


class Midi(unittest.TestCase):
    def test_notes_bars_and_names(self):
        song = read_midi(smf(
            [(0, b"\xff\x58\x04\x03\x02\x18\x08"), (0, b"\xff\x51\x03\x07\xa1\x20")],
            [(0, b"\xff\x03\x04Bass"), (0, b"\xc1\x21"), (0, b"\x91\x28\x50"), (240, b"\x28\x00"),     # running status
             (1200, b"\x91\x2b\x40"), (160, b"\x81\x2b\x00")]))
        self.assertEqual((song.tempo, [(b.numerator, b.denominator) for b in song.bars]), (120.0, [(3, 4), (3, 4)]))
        track, = song.tracks
        self.assertEqual((track.name, track.program, track.percussion), ("Bass", 33, False))
        self.assertEqual(track.notes, [Note(0, F(0), F(1, 8), 40, 80), Note(1, F(0), F(1, 12), 43, 64)])

    def test_a_channel_is_a_track_and_the_tenth_is_percussion(self):
        song = read_midi(smf([(0, b"\x90\x3c\x40"), (0, b"\x99\x24\x40"), (480, b"\x80\x3c\x00"), (0, b"\x89\x24\x00")],
                             kind=0))
        self.assertEqual([t.percussion for t in song.tracks], [False, True])

    def test_a_note_struck_again_ends_there_and_one_let_go_at_once_is_kept(self):
        song = read_midi(smf([(0, b"\x90\x3c\x40"), (480, b"\x90\x3c\x40"), (480, b"\x80\x3c\x00"),
                              (0, b"\x90\x3e\x40"), (0, b"\x80\x3e\x00")]))
        self.assertEqual([(n.pitch, n.duration) for n in song.tracks[0].notes],
                         [(60, F(1, 4)), (60, F(1, 4)), (62, F(1, 1920))])

    def test_a_change_of_metre(self):
        song = read_midi(smf([(0, b"\xff\x58\x04\x06\x02\x18\x08"), (2880, b"\xff\x58\x04\x03\x03\x18\x08"),
                              (0, b"\x90\x3c\x40"), (720, b"\x80\x3c\x00")]))
        self.assertEqual([b.length for b in song.bars], [F(3, 2), F(3, 8)])
        self.assertEqual((song.tracks[0].notes[0].bar, song.tracks[0].notes[0].at), (1, 0))

    def test_what_is_not_one_song_in_beats_is_refused(self):
        for bad in (b"RIFF", smf([], kind=2), smf([], division=0xE728), smf([(0, b"\x90\x3c\x40")])[:-6],
                    smf([(0, b"\x3c\x40")])):
            with self.subTest(bad[:16]), self.assertRaises(TranscriptionError):
                read_midi(bad)


# ---------------------------------------------------------------------------
# Guitar Pro


def note(name: int, inner: str, tie: str = "") -> str:
    return f'<Note id="{name}">{tie}<Properties>{inner}</Properties></Note>'


def fretted(string: int, fret: int) -> str:
    return (f'<Property name="String"><String>{string}</String></Property>'
            f'<Property name="Fret"><Fret>{fret}</Fret></Property>')


TUNED = ('<Properties><Property name="Tuning"><Pitches>28 33 38 43</Pitches></Property>'
         '<Property name="CapoFret"><Fret>1</Fret></Property></Properties>')


def score(tracks: str, cells: str = "0", extra: str = "", beats: str = "0 1 2 3") -> bytes:
    """Two bars, the second a repeat of the first bar's cells and closed."""
    return f"""<?xml version="1.0"?><GPIF>
<MasterTrack><Automations><Automation><Type>Tempo</Type><Value>96 2</Value></Automation></Automations></MasterTrack>
<Tracks>{tracks}</Tracks>
<MasterBars><MasterBar><Time>4/4</Time><Section><Letter>
 </Letter><Text> Verse
 </Text></Section><Repeat start="true" end="false" count="0"/><Bars>{cells}</Bars></MasterBar>
<MasterBar><Time>3/8</Time><Repeat start="false" end="true" count="2"/>{extra}<Bars>{" ".join("-1" for _ in cells.split())}</Bars></MasterBar></MasterBars>
<Bars><Bar id="0"><Voices>0 -1 -1 -1</Voices></Bar><Bar id="1"><Voices>1 -1 -1 -1</Voices></Bar></Bars>
<Voices><Voice id="0"><Beats>{beats}</Beats></Voice><Voice id="1"><Beats>4</Beats></Voice></Voices>
<Beats><Beat id="0"><Rhythm ref="0"/><Notes>0</Notes></Beat><Beat id="1"><Rhythm ref="1"/><Notes>1</Notes></Beat>
<Beat id="2"><Rhythm ref="2"/><Notes>2</Notes></Beat><Beat id="3"><Rhythm ref="2"/></Beat>
<Beat id="4"><Rhythm ref="0"/><Notes>3</Notes></Beat>
<Beat id="5"><GraceNotes>BeforeBeat</GraceNotes><Rhythm ref="2"/><Notes>0</Notes></Beat></Beats>
<Notes>{note(0, fretted(1, 2))}{note(1, fretted(1, 2), '<Tie origin="false" destination="true"/>')}
{note(2, fretted(0, 0) + '<Property name="Muted"><Enable/></Property>')}
{note(3, '<Property name="Tone"><Step>4</Step></Property><Property name="Octave"><Number>5</Number></Property>')}</Notes>
<Rhythms><Rhythm id="0"><NoteValue>Quarter</NoteValue><AugmentationDot count="1"/></Rhythm>
<Rhythm id="1"><NoteValue>Eighth</NoteValue><PrimaryTuplet num="3" den="2"/></Rhythm>
<Rhythm id="2"><NoteValue>16th</NoteValue></Rhythm></Rhythms></GPIF>""".encode()


BASS = f'<Track id="0"><Name>Bass</Name><GeneralMidi><Program>33</Program></GeneralMidi>{TUNED}</Track>'
PIANO = '<Track id="1"><Name>Piano</Name><Instrument ref="a-piano-gs"/></Track>'


def zipped(gpif: bytes) -> bytes:
    held = io.BytesIO()
    with zipfile.ZipFile(held, "w") as out:
        out.writestr("Content/score.gpif", gpif)
    return held.getvalue()


def packed(gpif: bytes) -> bytes:
    """Version 6: the file system, then BCFZ with nothing but plain bytes and
    one copy, of the four zero bytes just before."""
    sectors = [gpif[i:i + SECTOR] for i in range(0, len(gpif), SECTOR)]
    entry = bytearray(SECTOR)
    entry[0:4] = (2).to_bytes(4, "little")
    entry[4:14] = b"score.gpif"
    entry[0x8C:0x90] = len(gpif).to_bytes(4, "little")
    for k in range(len(sectors)):
        entry[0x94 + 4 * k:0x98 + 4 * k] = (k + 2).to_bytes(4, "little")
    system = b"BCFS" + bytes(SECTOR) + bytes(entry) + b"".join(s.ljust(SECTOR, b"\0") for s in sectors)
    bits, at = [], 0

    def put(value: int, count: int, low_first: bool = False) -> None:
        bits.extend(value >> (k if low_first else count - 1 - k) & 1 for k in range(count))

    while at < len(system):
        if system[at:at + 4] == system[at - 4:at] and at >= 4 and at + 4 <= len(system):
            put(1, 1), put(3, 4), put(4, 3, True), put(4, 3, True)
            at += 4
        else:
            some = system[at:at + 3]
            put(0, 1), put(len(some), 2, True)
            for byte in some:
                put(byte, 8)
            at += len(some)
    bits += [0] * (-len(bits) % 8)
    return b"BCFZ" + len(system).to_bytes(4, "little") + bytes(
        sum(bit << (7 - k) for k, bit in enumerate(bits[i:i + 8])) for i in range(0, len(bits), 8))


class GuitarPro(unittest.TestCase):
    def test_a_score_from_either_container(self):
        for name, wrap in (("7", zipped), ("6", packed)):
            with self.subTest(name):
                song = read_guitar_pro(wrap(score(BASS)))
                self.assertEqual((song.tempo, [b.length for b in song.bars], song.bars[0].label, song.bars[1].label),
                                 (96.0, [F(1), F(3, 8)], "Verse", None))
                self.assertEqual(played_order(song.bars).order, (0, 1, 0, 1))
                track, = song.tracks
                self.assertEqual((track.name, track.program, track.strings, track.capo),
                                 ("Bass", 33, (28, 33, 38, 43), 1))
                # A dotted quarter tied to an eighth triplet, then a muted hit.
                self.assertEqual(track.notes, [Note(0, F(0), F(3, 8) + F(1, 12), 36),
                                               Note(0, F(3, 8) + F(1, 12), F(1, 16), None)])

    def test_a_grand_staff_of_version_6_has_two_staves(self):
        song = read_guitar_pro(zipped(score(PIANO + BASS, cells="1 1 0")))
        piano, bass = song.tracks
        self.assertEqual([n.pitch for n in piano.notes], [64, 64])
        self.assertEqual([n.pitch for n in bass.notes], [36, None])

    def test_staves_that_do_not_add_up_are_refused(self):
        with self.assertRaisesRegex(TranscriptionError, "whose notes"):
            read_guitar_pro(zipped(score(BASS, cells="0 1")))

    def test_what_is_left_out_is_counted(self):
        song = read_guitar_pro(zipped(score(BASS, beats="5 0")))
        self.assertEqual((song.left_out, len(song.tracks[0].notes)), (["1 grace notes"], 1))

    def test_a_target_is_no_jump(self):
        said = lambda inner: read_guitar_pro(zipped(score(BASS, extra=f"<Directions>{inner}</Directions>"))).bars[1].jump
        self.assertIsNone(said("<Target>Segno</Target>"))
        self.assertEqual(said("<Jump>DaSegno</Jump>"), "DaSegno")

    def test_other_files_are_refused_by_name(self):
        for bad, why in ((b"MThd", "not a MIDI or Guitar Pro"), (zipped(b"<GPIF/>"), "no bars"),
                         (zipped(b"<GPIF>"), "malformed"), (zipped(b"<!DOCTYPE x><GPIF/>"), "entities"),
                         (b"PK\x03\x04", "without"), (packed(score(BASS))[:400], "Guitar Pro|holds no score")):
            with self.subTest(why), self.assertRaisesRegex(TranscriptionError, why):
                read_guitar_pro(bad)


# ---------------------------------------------------------------------------
# Guitar Pro 3 to 5


def int4(*values: int) -> bytes:
    return b"".join(v.to_bytes(4, "little", signed=True) for v in values)


def said(text: str) -> bytes:
    return int4(len(text) + 1) + bytes([len(text)]) + text.encode()


def old_score(version: str, jump: int = -1) -> bytes:
    """One bass over three bars of 4/4: the first opens a repeat, the second
    is its first ending and closes it, the third its second. The first bar
    has a dotted quarter with a chord name, a bend and a grace note; an
    eighth triplet tied to it; a muted hit with a change of volume and tempo;
    and an empty beat, which takes no time. The other bars hold one note."""
    major, five, first = int(version[0]), version[0] == "5", version == "5.00"
    after_note, after_beat = b"\0" if five else b"", b"\0\0" if five else b""
    rse = b"" if first or not five else said("") + said("")

    def beat(flags: int, value: int, before: bytes = b"", played: bytes = b"", tail: bytes = b"") -> bytes:
        return bytes([flags]) + tail + value.to_bytes(1, "little", signed=True) + before + (
            b"\x20" + played if played else b"\0") + after_beat

    def note(kind: int, fret: int, flags: int = 0, effects: bytes = b"") -> bytes:      # on the second string
        return bytes([0x20 | flags, kind, fret]) + after_note + effects

    effects = (b"\x11" + (b"\0" if major > 3 else b"") + b"\1" + int4(100, 2) + 2 * (int4(0, 0) + b"\0")
               + bytes(5 if five else 4))
    chord = b"\1" + bytes(124 if major == 3 else 106)
    change = (b"\xff" + (bytes(16) if five else b"") + b"\x08" + b"\xff" * 5 + (said("") if five else b"")
              + int4(120) + b"\0\0" + (b"\0" if five and not first else b"") + bytes({3: 0, 4: 1, 5: 2}[major]) + rse)
    whole = int4(1) + beat(0, -2, played=note(1, 5))
    bars = [int4(4) + beat(0x03, 0, chord, note(1, 3, 0x08, effects)) + beat(0x20, 1, int4(3), note(2, 0))
            + beat(0x10, 2, change, note(3, 0)) + beat(0x40, 0, tail=b"\0"), whole, whole]
    second = int4(0) if five else b""

    out = f"FICHIER GUITAR PRO v{version}".encode()
    out = bytes([len(out)]) + out.ljust(30, b"\0") + said("Invented") + said("") * (8 if five else 7) + int4(1) + said("x")
    out += b"" if five else b"\0"
    out += int4(1) + 5 * (int4(1) + int4(2) + b"la") if major > 3 else b""
    if five:
        out += (b"" if first else bytes(19)) + bytes(30) + said("") * 11
    out += int4(96) + (b"" if first or not five else b"\0") + bytes(4 if major == 3 else 5)
    out += b"".join(int4(33 if k == 0 else 0) + bytes(8) for k in range(64))
    if five:
        out += b"\xff" * 10 + b"".join((3 if k == jump else -1).to_bytes(2, "little", signed=True) for k in range(14))
        out += int4(0)
    out += int4(3, 1)
    end = b"\0\0" if five else b""
    if five:
        out += b"\x27\4\4" + said("Verse") + bytes(4) + bytes(4) + end
        out += b"\0\x18\2\1\0" + b"\0\x10\2\0"
    else:
        out += b"\x27\4\4" + said("Verse") + bytes(4) + b"\x18\1\1" + b"\x10\2"
    name = b"\4Bass".ljust(41, b"\0")
    out += (b"\0" if five else b"") + b"\0" + name + int4(4, 43, 38, 33, 28, 0, 0, 0, 1, 1, 2, 24, 1) + bytes(4)
    if five:
        out += bytes(44 if first else 49) + rse + bytes(2 if first else 1)
    return out + b"".join(bar + second + (b"\0" if five else b"") for bar in bars)


class OldGuitarPro(unittest.TestCase):
    def test_every_version_reads_the_same(self):
        for version in ("3.00", "4.00", "4.06", "5.00", "5.10"):
            with self.subTest(version):
                song = read_old_guitar_pro(old_score(version))
                self.assertEqual((song.tempo, [b.length for b in song.bars], song.bars[0].label),
                                 (96.0, [F(1)] * 3, "Verse"))
                self.assertEqual(played_order(song.bars).order, (0, 1, 0, 2))
                track, = song.tracks
                self.assertEqual((track.name, track.program, track.strings, track.capo, track.percussion),
                                 ("Bass", 33, (28, 33, 38, 43), 1, False))
                self.assertEqual(track.notes, [Note(0, F(0), F(3, 8) + F(1, 12), 42),
                                               Note(0, F(3, 8) + F(1, 12), F(1, 16), None),
                                               Note(1, F(0), F(1), 44), Note(2, F(0), F(1), 44)])
                self.assertEqual(song.left_out, ["1 grace notes"])

    def test_a_da_segno_ends_the_reading_and_a_da_coda_does_not(self):
        played = lambda jump: played_order(read_old_guitar_pro(old_score("5.10", jump)).bars).stopped_by
        self.assertEqual((played(4), played(12)), ("Da Segno", None))

    def test_a_damaged_file_is_refused(self):
        whole = old_score("5.10")
        for bad in (whole[:-3], whole[:900], b"\x18FICHIER GUITAR PRO v9.99" + bytes(9000)):
            with self.subTest(len(bad)), self.assertRaises(TranscriptionError):
                read_old_guitar_pro(bad)


class Command(unittest.TestCase):
    def test_read_says_what_files_hold_and_fails_when_one_is_not_read(self):
        with tempfile.TemporaryDirectory() as held:
            good, bad = Path(held, "a.gp"), Path(held, "b.gp5")
            good.write_bytes(zipped(score(BASS)))
            bad.write_bytes(old_score("5.10")[:300])
            out = io.StringIO()
            with redirect_stdout(out):
                codes = [documents.main(["transcription", "read", str(good)]),
                         documents.main(["transcription", "read", str(good), str(bad)])]
        first, second = (json.loads(line)["files"] for line in out.getvalue().splitlines())
        self.assertEqual(codes, [0, 1])
        self.assertEqual((first[0]["written_bars"], first[0]["played_bars"], first[0]["stopped_by"]), (2, 4, None))
        self.assertEqual(first[0]["tracks"], [{"track": 0, "name": "Bass", "program": 33, "percussion": False,
                                               "notes": 4, "muted": 2, "lowest": 36, "highest": 36}])
        self.assertIn("ends early", second[1]["reason"])


if __name__ == "__main__":
    unittest.main()
