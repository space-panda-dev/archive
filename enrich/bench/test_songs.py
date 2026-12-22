"""The song bench on invented records and synthetic audio: the set made from an
export, its validation, the counts, the gate, and the command with today's
finder. Needs numpy; the last class needs ffmpeg. No private data.

Run from the repository root:
    python -m unittest discover -s enrich/bench -p "test_songs.py"
"""

from __future__ import annotations

import copy
import io
import json
import shutil
import tempfile
import unittest
import unittest.mock
import wave
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import numpy as np

from enrich.bench import __main__ as cli
from enrich.bench import songs
from enrich.bench.sets import BenchError, FileRef, sha256_file

RATE = 8000


def digest(name: str) -> str:
    return "sha256:" + name * 64


def artifact(name: str, sha256: str | None = None) -> dict:
    return {"object_id": f"obj-{name}", "revision_id": f"rev-{name}", "shape": "artifact",
            "payload": {"content": {"digest": sha256 or digest(name)}}}


def claim(name: str, contract: str, payload: dict, refs: list[tuple[str, str]], replaces: str | None = None) -> dict:
    """A claim whose references name records by their short names."""
    record = {"object_id": f"obj-{replaces or name}", "revision_id": f"rev-{name}", "shape": "claim",
              "contracts": [{"id": contract, "version": "2"}], "payload": payload,
              "refs": [{"role": role, "id": f"obj-{to}", "revision_id": f"rev-{to}"} for role, to in refs]}
    if replaces:
        record["supersedes"] = [{"revision_id": f"rev-{replaces}"}]
    return record


def stream(of: str, seconds: float = 600) -> dict:
    return claim(f"stream-{of}", songs.STREAM,
                 {"stream_index": 0, "sample_rate": RATE, "sample_count": round(seconds * RATE)}, [("artifact", of)])


def selection(name: str, *tracks: list[tuple[str, float, float]], replaces: str | None = None) -> dict:
    return claim(name, songs.SELECTION, {"tracks": [
        {"pieces": [{"start_sample": round(s * RATE), "end_sample": round(e * RATE), "sample_rate": RATE}
                    for _, s, e in track]} for track in tracks]},
        [("piece", of) for track in tracks for of, _, _ in track], replaces)


def song(name: str, *tracks: list[tuple[str, float, float]], rough: bool = False) -> list[dict]:
    """A selection, the occurrence that says it is a song, and, when rough,
    the migration's translation of it."""
    made = [selection(name, *tracks), claim(f"occ-{name}", songs.OCCURRENCE, {}, [("selection", name)])]
    return made + ([claim(f"from-{name}", songs.TRANSLATION, {}, [("translated", name)])] if rough else [])


def export(*records: dict) -> dict:
    return {"status": "ok", "archive_id": "a", "spec": "0.0.10", "snapshot": None, "contracts": [],
            "records": list(records)}


def answers(made: dict, name: str) -> list[tuple]:
    item = next(i for i in made["items"] if i["id"] == digest(name))
    return [(s["start"], s["end"], s["level"], s["scored"]) for s in item["songs"]]


BOTH = ["start", "end"]


class Key(unittest.TestCase):
    def test_a_migrated_cut_is_rough_until_a_person_cuts_it_again(self) -> None:
        records = [artifact("a"), stream("a"), *song("old", [("a", 10, 100)], rough=True),
                   *song("new", [("a", 200.5, 300.25)])]
        made, _ = songs.make_set("s", export(*records))
        self.assertEqual(answers(made, "a"), [(10, 100, "rough", []), (200.5, 300.25, "exact", BOTH)])
        # The occurrence still pins the first revision; the selection's head is what stands.
        records.append(selection("recut", [("a", 12, 90)], replaces="old"))
        made, _ = songs.make_set("s", export(*records))
        self.assertEqual(answers(made, "a")[0], (12, 90, "exact", BOTH))

    def test_a_rollover_edge_is_not_scored_and_a_second_microphone_is_not_read(self) -> None:
        made, _ = songs.make_set("s", export(
            artifact("a"), artifact("b"), artifact("c"), stream("a"), stream("b"), stream("c"),
            *song("long", [("a", 500, 600), ("b", 0, 60)], [("c", 0, 160)])))
        self.assertEqual(answers(made, "a"), [(500, 600, "exact", ["start"])])
        self.assertEqual(answers(made, "b"), [(0, 60, "exact", ["end"])])
        self.assertEqual(len(made["items"]), 2)

    def test_withdrawn_songs_and_duplicates_are_left_out_and_counted(self) -> None:
        def judged(name: str, of: str, verdict: str, **scope) -> dict:
            return claim(name, songs.JUDGMENT, {"verdict": verdict, **scope}, [("assessment_of", of)])
        made, left_out = songs.make_set("s", export(
            artifact("a"), stream("a"), *song("rough", [("a", 10, 100)], rough=True), *song("exact", [("a", 15, 95)]),
            *song("gone", [("a", 200, 300)]), judged("j1", "occ-gone", "withdrawn"),
            *song("kept", [("a", 400, 500)]), judged("j2", "kept", "affirmed"),
            judged("j3", "occ-kept", "rejected", span={"start_sample": 0, "end_sample": 1})))
        self.assertEqual(answers(made, "a"), [(15, 95, "exact", BOTH), (400, 500, "exact", BOTH)])
        self.assertEqual(left_out, {"refused": 1, "duplicates": 1})

    def test_an_edge_left_where_a_suggestion_put_it_is_marked(self) -> None:
        suggested = claim("sugg", songs.SUGGESTIONS, {"sample_rate": RATE, "spans": [
            {"start_sample": 10 * RATE, "end_sample": 90 * RATE, "class": "music"}]}, [("source", "a")])
        made, _ = songs.make_set("s", export(artifact("a"), stream("a"), suggested, *song("x", [("a", 10, 95)])))
        self.assertEqual(made["items"][0]["songs"][0]["unmoved"], ["start"])

    def test_complete_recordings_are_named_and_a_session_stays_on_one_side(self) -> None:
        names = "abcdef"
        records = [r for n in names for r in (artifact(n), stream(n))]
        records.append(claim("session", songs.SESSION, {}, [("session", "night"), *(("part", n) for n in names)]))
        made, _ = songs.make_set("s", export(*records), [digest(n) for n in names])
        self.assertEqual([i["complete"] for i in made["items"]], [True] * 6)
        self.assertEqual({i["subset"] for i in made["items"]}, {songs.subset_of("obj-night")})
        # Anchor: the rule does put rehearsals on both sides.
        self.assertEqual({songs.subset_of(f"obj-{n}") for n in "abcdefghij"}, {"tune", "test"})
        with self.assertRaisesRegex(BenchError, "no recording sha256:9999"):
            songs.make_set("s", export(*records), [digest("9")])

    def test_a_bad_set_names_every_problem(self) -> None:
        made, _ = songs.make_set("s", export(artifact("a"), stream("a"), *song("x", [("a", 10, 95)], rough=True)))
        bad = copy.deepcopy(made)
        bad["items"][0]["songs"][0]["scored"] = ["start"]
        bad["items"][0]["subset"] = "all"
        with self.assertRaises(BenchError) as caught:
            songs.parse_set("s", bad)
        self.assertIn("never scored", str(caught.exception))
        self.assertIn("subset", str(caught.exception))


def item(*spans: tuple[float, float], complete: bool = True, level: str = "exact") -> songs.SongItem:
    return songs.SongItem(digest("a"), "a", "tune", complete, FileRef("r", digest("a"), 1000.0), tuple(
        {"start": s, "end": e, "level": level, "scored": BOTH if level == "exact" else [], "unmoved": []}
        for s, e in spans))


def counts(of: songs.SongItem, *offers: tuple[float, float]) -> dict:
    scored = songs.score_item(of, list(offers))
    return {k: scored[k] for k in ("missed", "joined", "split", "extra", "unjudged") if scored[k]}


class Scoring(unittest.TestCase):
    THREE = ((0, 100), (110, 200), (300, 400))

    def test_each_mistake_is_counted_as_itself(self) -> None:
        three = item(*self.THREE)
        self.assertEqual(counts(three, *self.THREE), {})
        self.assertEqual(counts(three), {"missed": 3})
        self.assertEqual(counts(three, (0, 1000)), {"joined": 2})
        self.assertEqual(counts(three, (0, 200), (300, 400)), {"joined": 1})
        self.assertEqual(counts(three, (0, 100), (110, 150), (150, 200), (300, 400)), {"split": 1})
        self.assertEqual(counts(three, *self.THREE, (500, 600)), {"extra": 1})

    def test_an_extra_offer_is_only_unjudged_where_the_review_is_not_complete(self) -> None:
        self.assertEqual(counts(item((0, 100), complete=False), (0, 100), (500, 600)), {"unjudged": 1})

    def test_edges_are_measured_for_exact_songs_offered_alone(self) -> None:
        offs = lambda of, *offers: [e["off"] for e in songs.score_item(of, list(offers))["edges"]]
        self.assertEqual(offs(item((10, 100)), (8, 101.5)), [-2, 1.5])
        self.assertEqual(offs(item((10, 100), level="rough"), (8, 101.5)), [])
        self.assertEqual(offs(item((10, 100), (110, 200)), (8, 200)), [])

    def test_a_song_that_fills_its_recording_has_no_edge_to_measure(self) -> None:
        self.assertEqual(songs.score_item(item((0, 1000)), [(0, 1000)])["edges"], [])
        self.assertEqual([e["off"] for e in songs.score_item(item((0, 400)), [(0, 401)])["edges"]], [1])

    def test_offers_that_overlap_are_refused(self) -> None:
        with self.assertRaisesRegex(BenchError, "must rise"):
            songs.score_item(item((0, 10)), [(0, 10), (5, 20)])

    def test_reviews_rule_joins_music_and_unknown_until_talk_or_quiet(self) -> None:
        self.assertEqual(songs.music_runs([(0, 1, "music"), (1, 2, "unknown"), (2, 3, "talk"), (3, 4, "music"),
                                           (4, 5, "quiet"), (5, 6, "unknown")]), [(0, 2), (3, 4), (5, 6)])


class Fixed:
    """A variant that offers what the test says."""
    name, version = "fixed", "1"

    def __init__(self, *offers: tuple[float, float]) -> None:
        self.given = list(offers)

    def parameters(self) -> dict:
        return {}

    def provenance(self) -> dict:
        return {}

    def offers(self, audio: Path, work: Path) -> list:
        return self.given


class Gate(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "r").write_bytes(b"synthetic")
        sha256 = sha256_file(self.root / "r")
        self.set = songs.SongSet("s", digest("5"), (songs.SongItem(
            sha256, "a", "tune", True, FileRef("r", sha256, 1000.0), item((0, 100), (110, 200)).songs),))

    def run_with(self, *offers: tuple[float, float]) -> dict:
        return songs.run_set(self.root, self.set, Fixed(*offers), log=lambda _: None)

    def test_more_missed_or_joined_songs_fail_and_an_extra_offer_does_not(self) -> None:
        good = self.run_with((0, 100), (110, 200))
        self.assertEqual(songs.compare(good, good), [])
        self.assertEqual(songs.compare(self.run_with((0, 100), (110, 200), (500, 600)), good), [])
        self.assertIn("all: missed 0 and joined 1", songs.compare(self.run_with((0, 200)), good)[0])
        self.assertIn("all: missed 1 and joined 0", songs.compare(self.run_with((0, 100)), good)[0])
        self.assertEqual(songs.compare(good, self.run_with()), [])

    def test_other_answers_are_not_compared(self) -> None:
        good = self.run_with((0, 100), (110, 200))
        with self.assertRaisesRegex(BenchError, "the set has changed"):
            songs.compare(good, {**good, "set_sha256": digest("6")})

    def test_a_changed_recording_stops_the_run(self) -> None:
        (self.root / "r").write_bytes(b"other")
        with self.assertRaisesRegex(BenchError, "has changed"):
            self.run_with()


def finder(folder: Path, body: str, needs: list[str] | None = None, **changes) -> Path:
    """A trial finder: `body` is Python that sets `songs` from `request`."""
    folder.mkdir(exist_ok=True)
    (folder / "extractor.json").write_text(json.dumps({
        "contract": "archive-extractor/1", "id": "my-idea", "version": "1", "command": ["${python}", "find.py"],
        "accepts": ["audio/*"], "needs": needs or [], "parameters": {},
        "outputs": {"songs": {"kind": "spans"}}, **changes}))
    (folder / "find.py").write_text(
        "import json, sys\nfrom pathlib import Path\nrequest = json.loads(Path(sys.argv[1]).read_text())\n"
        f"{body}\nout = Path(request['output_dir'])\n"
        "(out / 'songs.json').write_text(json.dumps([{'start': a, 'end': b} for a, b in songs]))\n"
        "(out / 'result.json').write_text(json.dumps({'contract': 'archive-extractor-result/1',\n"
        "    'software': [{'name': 'python', 'version': '3'}], 'outputs': {'songs': {}}}))\n")
    return folder


class Trial(unittest.TestCase):
    """A finder outside the repository, by the real runner, beside a baseline
    that ran the two songs of each rehearsal together."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "root"
        (self.root / "sets").mkdir(parents=True)
        (self.root / "recordings").mkdir()
        self.idea = Path(folder.name) / "idea"
        items = []
        for n, subset in enumerate(songs.SUBSETS):
            with wave.open(str(Path(folder.name) / f"{n}.wav"), "wb") as out:
                out.setnchannels(1)
                out.setsampwidth(2)
                out.setframerate(RATE)
                out.writeframes(np.full(20 * RATE, n + 1, "<i2").tobytes())
            sha256 = sha256_file(Path(folder.name) / f"{n}.wav")
            path = f"recordings/{sha256.removeprefix('sha256:')}"
            (self.root / path).symlink_to(Path(folder.name) / f"{n}.wav")   # as the archive's content is linked
            items.append({"id": sha256, "label": f"night-{n}", "subset": subset, "complete": True,
                          "recording": {"path": path, "sha256": sha256, "seconds": 20.0},
                          "songs": [{"start": s, "end": e, "level": "rough", "scored": [], "unmoved": []}
                                    for s, e in ((0, 8), (10, 20))]})
        (self.root / "sets/s.json").write_text(json.dumps(
            {"contract": songs.SET_CONTRACT, "set": "s", "task": "songs", "items": items}))
        self.set = songs.parse_set("s", json.loads((self.root / "sets/s.json").read_text()),
                                   sha256_file(self.root / "sets/s.json"))
        base = Fixed((0, 20))
        base.name = "detector"
        cli.record_baseline(self.root, songs.run_set(self.root, self.set, base, log=lambda _: None))

    def attempt(self, *arguments: str) -> tuple[int, str]:
        printed = io.StringIO()
        with redirect_stdout(printed), redirect_stderr(printed):
            status = cli.main(["--root", str(self.root), "songs", "try", "s", str(self.idea), *arguments])
        return status, printed.getvalue()

    def test_a_folder_is_scored_beside_todays_finder_song_by_song(self) -> None:
        finder(self.idea, "songs = [(0, 9), (9, 20)]")
        status, text = self.attempt()
        self.assertEqual(status, 0, text)
        self.assertRegex(text, r"joined +2 -> 0 +-2")
        self.assertIn("measurements made this time: none", text)
        self.assertIn("songs it now gets right: 4", text)
        self.assertIn("night-0  0:00:10 to 0:00:20  joined -> found", text)
        # An edit runs again though the manifest still says version 1, and a worse idea exits 1.
        finder(self.idea, "songs = []")
        status, text = self.attempt("--subset", "tune")
        self.assertEqual(status, 1, text)
        self.assertRegex(text, r"missed +0 -> 2 +\+2")
        self.assertIn("on 1 recordings", text)

    def test_an_unchanged_finder_is_not_run_again(self) -> None:
        finder(self.idea, "songs = [(0, 20)]")
        self.assertEqual(self.attempt()[0], 0)
        runner = songs._enrich("extract")
        with unittest.mock.patch.object(runner, "run_program", side_effect=AssertionError("ran")):
            self.assertEqual(self.attempt()[0], 0)

    def test_a_finder_that_fails_stops_the_run_with_its_own_words(self) -> None:
        finder(self.idea, "raise SystemExit('no tempo here')")
        status, text = self.attempt()
        self.assertEqual(status, 2, text)
        self.assertIn("no tempo here", text)

    def test_folders_that_are_not_a_trial_finder_are_refused(self) -> None:
        self.idea.mkdir()
        self.assertEqual(self.attempt()[0], 2)
        finder(self.idea, "songs = []", id="detector")
        self.assertIn("registered variant", self.attempt()[1])
        finder(self.idea, "songs = []", outputs={"tempo": {"kind": "scalar"}})
        self.assertIn("one spans output", self.attempt()[1])

    def test_a_trial_is_not_compared_with_other_answers(self) -> None:
        finder(self.idea, "songs = []")
        path = self.root / "sets/s.json"
        path.write_text(path.read_text() + "\n")
        status, text = self.attempt()
        self.assertEqual(status, 2)
        self.assertIn("the set has changed", text)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg and ffprobe are needed")
class Command(unittest.TestCase):
    def test_todays_finder_from_an_export_to_a_baseline(self) -> None:
        """Two invented songs with 40 s of near silence between them."""
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            rng = np.random.default_rng(1)
            t = np.arange(90 * RATE) / RATE
            tune = lambda notes: 0.2 * sum(np.sin(2 * np.pi * f * t) for f in notes)
            quiet = 0.0005 * rng.standard_normal(40 * RATE)
            audio = np.concatenate([tune((220, 277, 330)), quiet, tune((196, 247, 294))])
            with wave.open(str(root / "take.wav"), "wb") as out:
                out.setnchannels(1)
                out.setsampwidth(2)
                out.setframerate(RATE)
                out.writeframes((audio * 32767).astype("<i2").tobytes())
            sha256 = sha256_file(root / "take.wav")
            (root / "export.json").write_text(json.dumps(export(
                artifact("a", sha256), stream("a", 220), *song("one", [("a", 0, 90)], rough=True),
                *song("two", [("a", 130, 220)]))))

            def bench(*arguments: str) -> tuple[int, str]:
                printed = io.StringIO()
                with redirect_stdout(printed), redirect_stderr(printed):
                    status = cli.main(["--root", str(root), "songs", *arguments])
                return status, printed.getvalue()

            make = ("key", "s", "--export", str(root / "export.json"), "--complete", sha256)
            status, text = bench(*make)
            self.assertEqual(status, 0, text)
            self.assertIn("2 songs on 1 recordings, 1 rough and 1 exact", text)
            named = root / "recordings" / sha256.removeprefix("sha256:")
            self.assertIn(named.name, text)
            self.assertEqual(bench(*make)[0], 2)   # never over a set that exists
            self.assertEqual(bench("validate", "s")[0], 2)   # its recording is not there yet
            named.parent.mkdir()
            (root / "take.wav").rename(named)
            self.assertEqual(bench("validate", "s")[0], 0)
            status, text = bench("run", "s", "--variant", "detector", "--record-baseline")
            self.assertEqual(status, 0, text)
            self.assertIn("2 songs on 1 recordings", text)
            status, text = bench("check", "s")
            self.assertEqual(status, 0, text)
            self.assertIn("ok: no more songs", text)
