"""The talk-vibe extractor (ADR 0134), run by the real runner on synthetic
audio with only its model replaced. No test loads vibe-embed."""

from __future__ import annotations

import importlib.util
import io
import json
import shutil
import sys
import tempfile
import unittest
import wave
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import numpy

import bank
import extract
from support import needs_ffmpeg

HERE = Path(__file__).resolve().parent
PROGRAM = HERE / "extractors" / "talk-vibe" / "talk_vibe.py"
spec = importlib.util.spec_from_file_location("talk_vibe_program", PROGRAM)
talk_vibe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(talk_vibe)  # type: ignore[union-attr]

PLAYS, TALKS = 0.5, -0.5

# Hears a positive first sample as playing and a negative one as talk, and
# refuses windows that are not whole or not levelled.
STAND_IN = r'''#!{python}
import importlib.util, sys
import numpy
spec = importlib.util.spec_from_file_location("program", sys.argv[1])
program = importlib.util.module_from_spec(spec)
spec.loader.exec_module(program)
def model(windows):
    assert windows.shape[1] == 320000 and windows.dtype == numpy.float32 and len(windows) <= 8, windows.shape
    assert numpy.abs(windows).max() < 0.9
    return numpy.sign(windows[:, :1]) * program.direction()
program.load_model = lambda path: (model, [{"name": "fake-model", "version": "1"}])
sys.exit(program.main(sys.argv[2:]))
'''


def talk_programs(directory: Path) -> list[str]:
    """`--program` arguments that run talk-vibe with its model replaced."""
    python = directory / "fake-vibe-python"
    python.write_text(STAND_IN.replace("{python}", sys.executable))
    python.chmod(0o755)
    return ["--program", f"vibe-python={python}", "--program", f"vibe-model={directory / 'vibe.onnx'}"]


@needs_ffmpeg
class Extractor(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="talk-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def made(self, tens: list[float], more: float = 0) -> bank.Entry:
        """The entry of a recording with one level for each ten seconds, and `more` seconds."""
        rate = talk_vibe.RATE
        values = numpy.concatenate([numpy.repeat(tens, 10 * rate), numpy.full(int(more * rate), TALKS)])
        content = self.tmp / "recording.wav"
        with wave.open(str(content), "wb") as writer:
            writer.setparams((1, 2, rate, 0, "NONE", ""))
            writer.writeframes((values * 32767).round().astype("<i2").tobytes())
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = extract.main(["run", "talk-vibe", "--content", str(content), "--bank", str(self.tmp / "bank"),
                                 *talk_programs(self.tmp)])
        self.assertEqual(code, 0, out.getvalue() + err.getvalue())
        entry = bank.Bank(self.tmp / "bank").entry(bank.file_digest(content), "talk-vibe")
        assert entry is not None
        return entry

    def test_talk_is_found_where_it_is_and_every_score_is_kept(self) -> None:
        entry = self.made([PLAYS] * 6 + [TALKS] * 5 + [PLAYS] * 6)
        self.assertEqual(entry.items("talk"), [{"start": 60, "end": 110}])
        scores = entry.series("playing")[:, 0]
        self.assertEqual([score > 0 for score in scores], [True] * 6 + [False] * 5 + [True] * 6)
        self.assertEqual(entry.grid("playing")["first_centre"], 5 * talk_vibe.RATE)

    def test_an_end_shorter_than_a_window_is_left_out(self) -> None:
        self.assertEqual(self.made([PLAYS] * 3, 9.9).series("playing").shape, (3, 1))

    def test_a_recording_shorter_than_a_window_says_nothing(self) -> None:
        entry = self.made([], 5)
        self.assertEqual((entry.items("talk"), entry.series("playing").shape), ([], (0, 1)))


class Rule(unittest.TestCase):
    def talk(self, *scores: float) -> list[tuple[int, int]]:
        return [(x["start"], x["end"]) for x in talk_vibe.talk_in(numpy.array(scores, "f4"))]

    def test_less_than_half_a_minute_is_left_alone(self) -> None:
        self.assertEqual(self.talk(1, 1, -1, -1, 1, 1), [])
        self.assertEqual(self.talk(1, 1, -1, -1, -1, 1, 1), [(20, 50)])

    def test_one_loud_window_does_not_end_the_talk(self) -> None:
        self.assertEqual(self.talk(-1, -1, -1, 0.5, -1, -1, -1), [(0, 70)])

    def test_a_score_at_the_cutoff_is_talk(self) -> None:
        cutoff = float(talk_vibe.PARAMETERS["cutoff"])
        self.assertEqual(self.talk(*[cutoff - 1e-6] * 4), [(0, 40)])
        self.assertEqual(self.talk(*[cutoff + 1e-6] * 4), [])


class Pins(unittest.TestCase):
    def test_the_manifest_declares_what_the_program_does(self) -> None:
        self.assertEqual(bank.Catalog.load()["talk-vibe"].manifest["parameters"], talk_vibe.PARAMETERS)

    def test_the_direction_is_the_pinned_one(self) -> None:
        self.assertEqual(talk_vibe.direction().shape, (talk_vibe.SIZE,))

    def test_two_windows_share_a_gain(self) -> None:
        made = talk_vibe.levelled([numpy.full(4, level, "f4") for level in (0.1, 0.2, 0.4)])
        top = 10 ** (-1 / 20)
        for row, expected in zip(made[:, 0], (top / 2, top, top), strict=True):
            self.assertAlmostEqual(float(row), expected, places=6)

    def test_a_model_that_is_not_the_pinned_one_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "model.onnx"
            with self.assertRaisesRegex(talk_vibe.TalkError, "configure vibe-model"):
                talk_vibe.load_model(path)
            path.write_bytes(b"another model")
            with self.assertRaisesRegex(talk_vibe.TalkError, "not the pinned"):
                talk_vibe.load_model(path)


if __name__ == "__main__":
    unittest.main()
