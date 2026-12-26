"""A MIDI or Guitar Pro file's notes placed on a recording (`enrich
align-notes`, ADR 0141 section 1): the method on an invented tune and an
invented recording of it, and the command against a scratch archive."""

from __future__ import annotations

import io
import json
import os
import random
import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from fractions import Fraction as F
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "enrich"), str(ROOT)]

import adapter  # noqa: E402
import enrich  # noqa: E402
import note_placement as method  # noqa: E402
import note_placement_command as command  # noqa: E402
import support  # noqa: E402
from support import needs_door  # noqa: E402
from world import form, notes as rules  # noqa: E402

sys.path.append(str(command.READERS))   # as the command does when it reads a document
from transcription import Note  # noqa: E402

RATE = 8000
BEAT = 4000     # half a second
ROOTS = (0, 9, 5, 7, 2, 7, 4, 9, 5, 10, 3, 7, 0, 8, 1, 6)     # one chord a bar, invented
FOUR = method.PlayedBar


def tune(bars: int = 16) -> tuple[list, list]:
    """The played bars and parts of an invented file: a bass, chords, drums,
    and a last bass note held over the bar line."""
    rng = random.Random(5)
    bass, chords, drums = [], [], []
    for bar in range(bars):
        root = ROOTS[bar % len(ROOTS)]
        for at in sorted({F(0), *(F(k, 16) for k in rng.sample(range(1, 16), 4))}):
            bass.append(Note(bar, at, F(1, 16), 36 + (root + rng.choice((0, 0, 7))) % 12, 90))
        chords += [Note(bar, F(0), F(1), 60 + (root + step) % 12, 70) for step in (0, 4, 7)]
        drums.append(Note(bar, F(1, 4), F(1, 4), 38, 80))
    bass.append(Note(3, F(15, 16), F(1, 4), None, None))
    bass.sort(key=lambda n: (n.bar, n.at, -1 if n.pitch is None else n.pitch))
    return ([FOUR(k, 4, 4) for k in range(bars)],
            [method.Part(0, "Bass", "bass", False, tuple(bass), (28, 33, 38, 43)),
             method.Part(1, "Keys", "piano", False, tuple(chords)), method.Part(2, "Kit", "drums", True, tuple(drums))])


def played(parts: list, *, up: int = 0, intro: int = 4, late: float = 0.0, skip: int | None = None, every: int = 1,
           beats: int = 80) -> method.Recording:
    """A recording of them: `intro` beats first, moved `up`, `late` beats
    behind the machine's beats. An extra beat stands before bar `skip`. The
    machine counts `every`-th of a beat."""
    grid = tuple(range(1000, 1000 + BEAT * beats, BEAT // every))

    def sample(note, end: bool = False) -> int:
        at = note.bar * 4 + (note.at + (note.duration if end else 0)) * 4
        return 1000 + round((float(at) + intro + late + (skip is not None and note.bar >= skip)) * BEAT)

    heard = [[method.Heard(sample(n), sample(n, True), n.pitch + up) for n in part.notes if n.pitch is not None]
             for part in parts[:2]]
    chords: dict[tuple[int, int], set[int]] = {}
    for note in heard[1]:
        chords.setdefault((note.onset, note.offset), set()).add(note.pitch % 12)
    return method.Recording(RATE, 1000 + BEAT * (beats + 1), grid,
                            tuple((*span, frozenset(tones)) for span, tones in sorted(chords.items())),
                            tuple(heard[0]), tuple(heard[0] + heard[1]))


class Method(unittest.TestCase):
    def placed(self, recording, bars=None, parts=None) -> method.Placement:
        found = method.place(*(tune() if bars is None else (bars, parts)), recording)
        self.assertIsInstance(found, method.Placement, found)
        return found

    def test_a_file_is_placed_after_an_intro_in_its_own_key(self) -> None:
        _, parts = tune()
        found = self.placed(played(parts, up=-3))
        self.assertEqual((found.transposition, found.grid), (-3, "beats"))
        self.assertEqual(found.stretches, (method.Stretch(0, 15, 1000 + 4 * BEAT, 1000 + 68 * BEAT),))
        self.assertEqual(found.heard[0][1:], (1.0, 1.0))
        self.assertNotIn(2, found.heard)        # drums have no pitch to look for

    def test_an_extra_beat_parts_two_stretches(self) -> None:
        _, parts = tune()
        found = self.placed(played(parts, skip=8))
        # The bar at the join is judged with both sides, and may be lost.
        before, after = found.stretches
        self.assertEqual((before.first, before.start, after.last, after.end),
                         (0, 1000 + 4 * BEAT, 15, 1000 + 69 * BEAT))
        self.assertGreaterEqual(before.last, 6)
        self.assertLessEqual(after.first, 9)

    def test_a_machine_that_counts_twice_as_fast_is_read_at_the_files_pace(self) -> None:
        _, parts = tune()
        found = self.placed(played(parts, every=2))
        self.assertEqual((found.grid, found.starts[0][0]), ("even", 1000 + 4 * BEAT))

    def test_another_tune_is_refused(self) -> None:
        bars, parts = tune()
        rng = random.Random(1)
        other = [method.Part(p.index, p.name, p.track, p.unpitched,
                             tuple(Note(n.bar, F(rng.randrange(16), 16), n.duration, rng.randrange(40, 80), 80)
                                   for n in p.notes)) for p in parts]
        found = method.place(bars, other, played(parts))
        self.assertIsInstance(found, method.Refused)
        self.assertIn("score", found.numbers)

    def test_a_file_without_a_clear_key_is_refused(self) -> None:
        # Every pitch class in every beat: no key is better than the others.
        bars, parts = tune()
        flat = [method.Part(0, "All", "piano", False,
                            tuple(Note(k, F(0), F(1), 60 + step, 80) for k in range(16) for step in range(12)))]
        self.assertIsInstance(method.place(bars, flat, played(parts)), method.Refused)

    def test_a_recording_beside_its_beats_is_refused(self) -> None:
        bars, parts = tune()
        found = method.place(bars, parts, played(parts, late=0.25))
        self.assertIsInstance(found, method.Refused)
        self.assertIn("early or late", found.detail)

    def test_bars_where_the_beats_slip_are_dropped(self) -> None:
        bars, parts = tune(32)
        recording = played(parts, beats=140)
        def slip(note):
            late = BEAT // 4 if 1000 + 68 * BEAT <= note.onset else 0       # from bar 16 on
            return method.Heard(note.onset + late, note.offset + late, note.pitch)
        recording = method.Recording(RATE, recording.sample_count, recording.beats, recording.chords,
                                     tuple(map(slip, recording.bass)), tuple(map(slip, recording.notes)))
        file = method._file(bars, parts)
        starts = {bar: tuple(1000 + (4 + 4 * bar + k) * BEAT for k in range(5)) for bar in file.counts}
        beside = method._beside(method._hits(bars, parts, starts, 0, recording), starts)
        self.assertLessEqual(set(range(20, 32)), beside)
        self.assertFalse(set(range(12)) & beside)

    def test_a_bar_whose_beats_cannot_be_counted_is_never_placed(self) -> None:
        bars, parts = tune()
        bars[7] = FOUR(7, 7, 8)
        found = method.place(bars, parts, played(parts))
        self.assertNotIn(7, getattr(found, "starts", {}))

    def test_a_track_is_guessed_from_the_name_then_the_instrument(self) -> None:
        guess = method.track_of
        self.assertEqual(guess("Lead Vocal", 65, False), "vocals")
        self.assertEqual(guess("Bass guitar", 27, False), "bass")
        self.assertEqual(guess("Horn Section", 0, False), "other")
        self.assertEqual(guess("", 33, False), "bass")
        self.assertEqual(guess("Tune", 7, False), "piano")
        self.assertEqual(guess("Tune", None, False), "other")
        self.assertEqual(guess("Bass drum", 0, True), "drums")

    def test_the_payloads_pass_worlds_checks_and_say_where_each_note_is_written(self) -> None:
        bars, parts = tune()
        recording = played(parts, up=2, skip=8)
        found = self.placed(recording)
        made = dict(method.notes_payloads(bars, parts, recording, found, arrangement=True))
        self.assertEqual(sorted(made), [f"notes-{p}-{s}" for p in range(3) for s in range(2)])
        pin = lambda role, k: {"role": role, "id": f"urn:uuid:00000000-0000-4000-8000-{k:012d}",
                               "revision_id": f"sha256:{k:064x}"}
        stream = {"payload": {"sample_rate": RATE, "sample_count": recording.sample_count},
                  "refs": [pin("artifact", 1)]}
        refs = [pin("source", 1), pin("stream", 2), pin("document", 3), pin("derived_from", 4)]
        for payload in made.values():
            rules.check_notes({"payload": payload, "refs": refs}, stream, version="2")
        meter = method.meter_payload(bars, recording, found)
        form.check_meter_layers_v2({"payload": meter, "refs": refs}, stream)
        self.assertEqual(len(meter["layers"][0]["bars"]), found.numbers()["placed_bars"])

        bass = made["notes-0-0"]
        self.assertEqual((bass["track"], bass["bass"], bass["arrangement"]), ("bass", True, True))
        self.assertNotIn("strings", bass)       # a step up from the file's own, they are not these strings
        first = bass["notes"][0]
        self.assertEqual(first["locator"]["at"], {"count": 0, "unit": 1})
        self.assertEqual(first["pitch"], parts[0].notes[0].pitch + 2)
        self.assertEqual(first["onset_sample"], 1000 + 4 * BEAT)
        [muted] = [n for n in bass["notes"] if "muted" in n]
        self.assertEqual(muted["offset_sample"] - muted["onset_sample"], BEAT)     # over the bar line
        self.assertEqual({n["pitch"] for n in made["notes-2-0"]["notes"]}, {38})    # a drum key does not move

    def test_a_part_silent_in_a_stretch_makes_no_claim_there(self) -> None:
        bars, parts = tune()
        parts.append(method.Part(3, "Solo", "other", False, (Note(2, F(0), F(1, 4), 60, 80),)))
        recording = played(parts, skip=8)
        names = [n for n, _ in method.notes_payloads(bars, parts, recording, self.placed(recording, bars, parts))]
        self.assertIn("notes-3-0", names)
        self.assertNotIn("notes-3-1", names)


# ---------------------------------------------------------------------------
# The command


def midi(bars: list, parts: list) -> bytes:
    """The parts as a MIDI file of format 1, one track each."""
    def variable(value: int) -> bytes:
        out = [value & 0x7F]
        while value := value >> 7:
            out.insert(0, value & 0x7F | 0x80)
        return bytes(out)

    chunks = []
    for channel, part in zip((0, 1, 9), parts):
        events = []
        for note in part.notes:
            if note.pitch is not None:
                start = int((note.bar + note.at) * 1920)
                events += [(start, 1, bytes([0x90 | channel, note.pitch, note.velocity])),
                           (start + int(note.duration * 1920), 0, bytes([0x80 | channel, note.pitch, 0]))]
        name = part.name.encode()
        body, at = b"\0\xff\x03" + bytes([len(name)]) + name, 0
        for tick, _, event in sorted(events):
            body, at = body + variable(tick - at) + event, tick
        body += b"\0\xff\x2f\0"
        chunks.append(b"MTrk" + len(body).to_bytes(4, "big") + body)
    return b"MThd" + (6).to_bytes(4, "big") + b"\0\1" + len(chunks).to_bytes(2, "big") + b"\1\xe0" + b"".join(chunks)


@needs_door
class Command(unittest.TestCase):
    """The recording's machine claims are admitted through Door. No released
    specification installs notes version 2, so the placement is reported and
    the proposal is refused."""

    def setUp(self) -> None:
        self.tmp = support.scratch(self, "place-")
        self.env = support.environment()
        bars, parts = tune()
        recording = played(parts, up=1)
        wav = support.sine_wav(self.tmp / "take.wav", RATE, str(recording.sample_count / RATE))
        document = self.tmp / "invented.mid"
        document.write_bytes(midi(bars, parts))
        self.root, manifest = support.build_archive(self, {"mix": wav, "document": document}, ())
        self.objects = manifest["objects"]
        code, answer = self.enrich("probe", "--artifact", self.objects["mix"]["object_id"],
                                   "--ffprobe", support.FFPROBE)
        self.assertEqual(code, 0, answer)
        reader = adapter.ArchiveReader(self.root, support.ARCHIVE, self.env)
        mix = reader.head(self.objects["mix"]["object_id"])
        [stream] = [r for r in reader.records if r["shape"] == "claim"
                    and any(c["id"] == "archive.claim/audio_stream" for c in r.get("contracts", []))]
        pins = (adapter.Pin("source", mix["object_id"], mix["revision_id"]),
                adapter.Pin("stream", stream["object_id"], stream["revision_id"]))

        def line(part: str, notes) -> dict:
            found = {(n.onset, n.pitch): {"onset_sample": n.onset, "offset_sample": n.offset, "pitch": n.pitch}
                     for n in notes}
            return {"sample_rate": RATE, "part": part, "notes": [found[k] for k in sorted(found)]}

        chords = [{"start_sample": start, "end_sample": end,
                   "readings": [{"bass": min(tones), "tones": sorted(tones - {min(tones)})}]}
                  for start, end, tones in recording.chords]
        adapter.propose(reader, adapter.RunResult(
            agent="pkg:generic/test-machine@1", method_id="test-machine", method_version="1",
            software=(("test-machine", "1"),), started_at=adapter.now(), ended_at=adapter.now(),
            used=(adapter.Pin("used", mix["object_id"], mix["revision_id"]),),
            outputs=(adapter.Output(("archive.claim/meter_layers", "2"), "beats",
                                    {"sample_rate": RATE, "layers": [{"beats": list(recording.beats)}]}, pins),
                     adapter.Output(("archive.claim/chord_stacks", "2"), "chords",
                                    {"sample_rate": RATE, "spans": chords}, pins),
                     adapter.Output(("archive.claim/notes", "1"), "bass",
                                    {**line("bass", recording.bass), "bass": True}, pins),
                     adapter.Output(("archive.claim/notes", "1"), "keys", line("other", recording.notes), pins))),
            door=support.DOOR, staging=None, dry_run=False, env=self.env)

    def enrich(self, name: str, *extra: str) -> tuple[int, dict]:
        completed = subprocess.run(
            [sys.executable, str(ROOT / "enrich" / "enrich.py"), name, "--archive", str(self.root),
             "--door", support.DOOR, "--archive-command", support.ARCHIVE, "--staging", str(self.tmp / "staging"),
             *extra], capture_output=True, text=True, env=self.env)
        return completed.returncode, json.loads(completed.stdout or completed.stderr)

    def test_it_reports_a_placement_and_proposes_nothing_without_notes_2(self) -> None:
        before = support.head(self.root)
        about = ("--artifact", self.objects["mix"]["object_id"], "--document", self.objects["document"]["object_id"])
        code, answer = self.enrich("align-notes", *about, "--report")
        self.assertEqual((code, answer["status"], answer["transposition"]), (0, "placed", 1), answer)
        self.assertEqual((answer["placed_bars"], answer["claims"]), (16, 4))
        self.assertEqual([p["track"] for p in answer["parts"]], ["bass", "piano", "drums"])
        self.assertGreater(answer["parts"][0]["heard"], 0.9)
        code, answer = self.enrich("align-notes", *about)
        self.assertEqual((code, answer["status"]), (1, "failed"), answer)
        self.assertIn("archive.claim/notes version 2", answer["detail"])
        self.assertEqual(support.head(self.root), before)

    def test_door_admits_a_placement_and_a_rerun_is_unchanged(self) -> None:
        # As version 1 and without what only version 2 holds, until a
        # specification installs version 2: the run, its pins and the rerun.
        made = method.notes_payloads

        def older(*args) -> list:
            return [(name, {**{k: v for k, v in payload.items() if k != "track"},
                            "notes": [n for n in payload["notes"] if "pitch" in n]}) for name, payload in made(*args)]

        arguments = ["align-notes", "--archive", str(self.root), "--door", support.DOOR, "--archive-command",
                     support.ARCHIVE, "--staging", str(self.tmp / "staging"), "--artifact",
                     self.objects["mix"]["object_id"], "--document", self.objects["document"]["object_id"]]

        def run() -> tuple[int, dict]:
            out = io.StringIO()
            with mock.patch.object(command, "NOTES_V2", command.NOTES_V1), redirect_stdout(out), \
                    mock.patch.object(method, "notes_payloads", older), mock.patch.dict(os.environ, self.env):
                code = enrich.main(arguments)
            return code, json.loads(out.getvalue())

        code, answer = run()
        self.assertEqual((code, answer["status"], len(answer["outputs"])), (0, "committed", 4), answer)
        records = support.export(self.root)["records"]
        placed = [r for r in records if any(ref["role"] == "run" and ref["revision_id"] == answer["run"]["revision_id"]
                                            for ref in r["refs"])]
        self.assertEqual({tuple(sorted(ref["role"] for ref in r["refs"])) for r in placed},
                         {("derived_from", "document", "run", "source", "stream")})
        [run_record] = [r for r in records if r["revision_id"] == answer["run"]["revision_id"]]
        self.assertEqual(sum(ref["role"] == "used" for ref in run_record["refs"]), 7)
        code, again = run()
        self.assertEqual((code, again["status"]), (0, "unchanged"), again)


if __name__ == "__main__":
    unittest.main()
