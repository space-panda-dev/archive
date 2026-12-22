"""A song finder on trial (`finder.py`): what its claim says, where it may be
proposed, and `enrich suggest` end to end through the real Door."""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

import finder
import support
from support import needs_door

HERE = Path(__file__).resolve().parent
RATE = 8000


def trial(folder: Path, body: str, **changes) -> Path:
    """A finder outside the repository: `body` is Python that sets `songs`."""
    folder.mkdir(exist_ok=True)
    (folder / "extractor.json").write_text(json.dumps({
        "contract": "archive-extractor/1", "id": "my-idea", "version": "1", "command": ["${python}", "find.py"],
        "accepts": ["audio/*"], "needs": [], "parameters": {"shortest_ms": 500},
        "outputs": {"songs": {"kind": "spans"}}, **changes}))
    (folder / "find.py").write_text(
        "import json, sys\nfrom pathlib import Path\nrequest = json.loads(Path(sys.argv[1]).read_text())\n"
        f"{body}\nout = Path(request['output_dir'])\n"
        "(out / 'songs.json').write_text(json.dumps([{'start': a, 'end': b} for a, b in songs]))\n"
        "(out / 'result.json').write_text(json.dumps({'contract': 'archive-extractor-result/1',\n"
        "    'software': [{'name': 'python', 'version': '3'}], 'outputs': {'songs': {}}}))\n")
    return folder


def as_scratch(root: Path) -> None:
    """Lay out an archive's directory as `shadow/scratch.py` lays out a copy."""
    (root.parent / "scratch.json").write_text(json.dumps({"protocol": finder.SCRATCH_PROTOCOL,
                                                          "name": root.parent.name}))


class Spans(unittest.TestCase):
    def spans(self, *songs: tuple[float, float], count: int = 100 * RATE) -> list[tuple[int, int]]:
        found = finder.spans_of([{"start": a, "end": b} for a, b in songs], RATE, count)
        self.assertEqual({span["class"] for span in found} - {"music"}, set())
        return [(span["start_sample"], span["end_sample"]) for span in found]

    def test_only_songs_are_said_and_touching_songs_stay_two(self) -> None:
        # Review joins music spans that touch; these it must not.
        self.assertEqual(self.spans((1, 10), (10, 20), (30, 40)),
                         [(RATE, 10 * RATE - 1), (10 * RATE, 20 * RATE), (30 * RATE, 40 * RATE)])

    def test_songs_are_kept_inside_the_stream(self) -> None:
        self.assertEqual(self.spans((90, 100.5), (100.5, 101)), [(90 * RATE, 100 * RATE)])

    def test_overlapping_songs_are_refused(self) -> None:
        with self.assertRaisesRegex(finder.FinderError, "overlap"):
            self.spans((0, 10), (9, 20))


class OnlyScratch(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = support.scratch(self, "enrich-finder-")
        self.root = self.tmp / "trial" / "archive"
        self.root.mkdir(parents=True)

    def test_a_copy_the_scratch_tool_made_is_accepted(self) -> None:
        as_scratch(self.root)
        finder.check_scratch(self.root)
        sys.path.insert(0, str(HERE.parent / "shadow"))
        self.addCleanup(sys.path.remove, str(HERE.parent / "shadow"))
        import scratch
        self.assertEqual((scratch.PROTOCOL, scratch.STATE), (finder.SCRATCH_PROTOCOL, "scratch.json"))

    def test_every_other_archive_is_refused(self) -> None:
        with self.assertRaisesRegex(finder.FinderError, "not a scratch archive"):
            finder.check_scratch(self.root)
        as_scratch(self.root)
        # Anchor: the copy itself passes, so each refusal below is the case's own.
        finder.check_scratch(self.root)
        real = self.tmp / "real" / "archive"
        real.mkdir(parents=True)
        beside = self.root.parent / "real"
        beside.mkdir()
        linked = self.tmp / "linked" / "archive"
        linked.parent.mkdir()
        linked.symlink_to(real)
        as_scratch(linked)
        for other in (beside, linked, self.tmp):
            with self.subTest(other), self.assertRaisesRegex(finder.FinderError, "not a scratch archive"):
                finder.check_scratch(other)


@needs_door
class SuggestCommand(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = support.scratch(self, "enrich-suggest-")
        self.env = support.environment()
        one = support.sine_wav(self.tmp / "one.wav", RATE, "30")
        two = support.sine_wav(self.tmp / "two.wav", RATE, "20")
        self.root, manifest = support.build_archive(self, {"one": one, "two": two})
        self.objects = {key: manifest["objects"][key]["object_id"] for key in ("one", "two")}
        for key in self.objects:
            code, answer = self.enrich("probe", "--artifact", self.objects[key], "--ffprobe", support.FFPROBE)
            self.assertEqual(code, 0, answer)
        self.idea = self.tmp / "idea"

    def enrich(self, command: str, *arguments: str) -> tuple[int, dict]:
        completed = subprocess.run(
            [sys.executable, str(HERE / "enrich.py"), command, "--archive", str(self.root), "--door", support.DOOR,
             "--archive-command", support.ARCHIVE, "--ffmpeg", support.FFMPEG,
             "--staging", str(self.tmp / "staging"), *arguments], capture_output=True, text=True, env=self.env)
        return completed.returncode, json.loads(completed.stdout or completed.stderr)

    def suggest(self, *arguments: str) -> tuple[int, dict]:
        return self.enrich("suggest", "--finder", str(self.idea), "--bank", str(self.tmp / "bank"),
                           *(arguments or ("--all",)))

    def test_every_recordings_songs_are_admitted_once(self) -> None:
        trial(self.idea, "songs = [(0, 8), (8, 19.5)]")
        as_scratch(self.root)
        code, answer = self.suggest()
        self.assertEqual((code, answer["status"]), (0, "committed"), answer)
        self.assertEqual([r["songs"] for r in answer["recordings"]], [2, 2])
        records = {r["revision_id"]: r for r in support.export(self.root)["records"]}
        for recording in answer["recordings"]:
            claim = records[recording["suggestions"]["revision_id"]]
            self.assertEqual(claim["payload"], {"sample_rate": RATE, "spans": [
                {"start_sample": 0, "end_sample": 8 * RATE - 1, "class": "music"},
                {"start_sample": 8 * RATE, "end_sample": 19 * RATE + RATE // 2, "class": "music"}]})
            [run] = [records[ref["revision_id"]] for ref in claim["refs"] if ref["role"] == "run"]
            self.assertEqual(run["payload"]["method"], {"id": "trial/my-idea", "version": answer["finder"]["version"]})
        self.assertEqual({ref["id"] for r in answer["recordings"]
                          for ref in records[r["suggestions"]["revision_id"]]["refs"] if ref["role"] == "source"},
                         set(self.objects.values()))
        # Unchanged, nothing is written; edited, it is another run beside the first.
        head = support.head(self.root)
        code, again = self.suggest()
        self.assertEqual((code, again["status"]), (0, "unchanged"), again)
        self.assertEqual([r["suggestions"] for r in again["recordings"]],
                         [r["suggestions"] for r in answer["recordings"]])
        self.assertEqual(support.head(self.root), head)
        trial(self.idea, "songs = [(1, 19)]")
        code, edited = self.suggest("--artifact", self.objects["one"])
        self.assertEqual((code, edited["status"], len(edited["recordings"])), (0, "committed", 1), edited)

    def test_nothing_reaches_an_archive_that_is_not_scratch(self) -> None:
        trial(self.idea, "songs = [(0, 8)]")
        head = support.head(self.root)
        code, answer = self.suggest()
        self.assertEqual(code, 1)
        self.assertIn("not a scratch archive", answer["detail"])
        self.assertFalse((self.tmp / "bank").exists())
        self.assertEqual(support.head(self.root), head)
        # Anchor: the same command is admitted once the archive is a copy.
        as_scratch(self.root)
        self.assertEqual(self.suggest()[1]["status"], "committed")

    def test_a_dry_run_and_a_finder_that_finds_nothing_write_nothing(self) -> None:
        as_scratch(self.root)
        head = support.head(self.root)
        trial(self.idea, "songs = [(0, 8)]")
        code, answer = self.suggest("--all", "--dry-run")
        self.assertEqual((code, answer["status"]), (0, "predicted"), answer)
        trial(self.idea, "songs = []")
        code, answer = self.suggest()
        self.assertEqual((code, answer["status"]), (3, "nothing_proposed"), answer)
        self.assertEqual(support.head(self.root), head)

    def test_a_failure_says_what_was_admitted_before_it(self) -> None:
        as_scratch(self.root)
        # The two recordings differ in length, so it fails on one of them only.
        trial(self.idea, "if Path(request['input']['path']).stat().st_size < 400000: raise SystemExit('no tempo')\n"
                         "songs = [(0, 8)]")
        code, answer = self.suggest("--artifact", self.objects["one"], "--artifact", self.objects["two"])
        self.assertEqual((code, answer["status"]), (1, "failed"), answer)
        self.assertIn("no tempo", answer["detail"])
        self.assertEqual([r["status"] for r in answer["recordings"]], ["committed"])


if __name__ == "__main__":
    unittest.main()
