"""Feel descriptions (ADR 0134): the feel-clap extractor, run by the real
runner on synthetic audio with only its model replaced, and the rule that
turns its scores into words. No test loads CLAP."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import numpy

import bank
import extract
import feel

HERE = Path(__file__).resolve().parent
PROGRAM = HERE / "extractors" / "feel-clap" / "feel_clap.py"
spec = importlib.util.spec_from_file_location("feel_clap_program", PROGRAM)
feel_clap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(feel_clap)  # type: ignore[union-attr]

FFMPEG = shutil.which("ffmpeg")
if os.environ.get("ARCHIVE_REQUIRE_INTEGRATION") and not FFMPEG:
    raise RuntimeError("ARCHIVE_REQUIRE_INTEGRATION is set but ffmpeg is not on PATH")

# Scores each window by its length and its first sample, so a test sees
# exactly which samples the model was given.
STAND_IN = r'''#!{python}
import importlib.util, sys
spec = importlib.util.spec_from_file_location("program", sys.argv[1])
program = importlib.util.module_from_spec(spec)
spec.loader.exec_module(program)
class Model:
    software = [{"name": "fake-model", "version": "1"}]
    def likeness(self, windows, sentences):
        assert sentences[0] == "This music sounds upbeat.", sentences[0]
        assert sentences[-1] == "This is free improvisation music.", sentences[-1]
        return [[len(w) / 1e6, float(w[0])] + [0.0] * (len(sentences) - 2) for w in windows]
program.load_model = lambda directory: Model()
sys.exit(program.main(sys.argv[2:]))
'''


def clap_programs(directory: Path) -> list[str]:
    """`--program` arguments that run feel-clap with its model replaced."""
    python = directory / "fake-clap-python"
    python.write_text(STAND_IN.replace("{python}", sys.executable))
    python.chmod(0o755)
    return ["--program", f"clap-python={python}", "--program", f"clap-model={directory}"]


class Extractor(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="feel-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def run_on(self, seconds: float) -> tuple[int, dict]:
        """A WAV whose every sample is its second's number over 100."""
        import wave
        content = self.tmp / "recording.wav"
        values = (numpy.arange(int(seconds * 48000)) // 48000) / 100
        with wave.open(str(content), "wb") as writer:
            writer.setparams((1, 2, 48000, 0, "NONE", ""))
            writer.writeframes((values * 32768).round().astype("<i2").tobytes())
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = extract.main(["run", "feel-clap", "--content", str(content), "--bank", str(self.tmp / "bank"), *clap_programs(self.tmp)])
        return code, json.loads(out.getvalue() or err.getvalue())

    def feel_file(self) -> dict:
        (path,) = (self.tmp / "bank").rglob("feel.json")
        return json.loads(path.read_text())

    @unittest.skipUnless(FFMPEG, "put ffmpeg on PATH")
    def test_every_window_is_whole_and_counted_from_the_start(self) -> None:
        # 55 s: windows at 0, 20 and 40; what would start at 60 is not there.
        code, answer = self.run_on(55)
        self.assertEqual(code, 0, answer)
        made = self.feel_file()
        self.assertEqual([w["at"] for w in made["windows"]], [0, 20, 40])
        for window in made["windows"]:
            self.assertEqual(window["scores"][0], 0.48)  # 480,000 samples, never fewer
            self.assertAlmostEqual(window["scores"][1], window["at"] / 100, places=3)
        self.assertEqual(len(made["phrases"]), len(made["windows"][0]["scores"]))

    @unittest.skipUnless(FFMPEG, "put ffmpeg on PATH")
    def test_an_end_shorter_than_a_window_is_left_out(self) -> None:
        self.assertEqual(self.run_on(29.9)[0], 0)
        self.assertEqual([w["at"] for w in self.feel_file()["windows"]], [0])

    @unittest.skipUnless(FFMPEG, "put ffmpeg on PATH")
    def test_a_recording_shorter_than_a_window_has_none(self) -> None:
        self.assertEqual(self.run_on(3)[0], 0)
        self.assertEqual(self.feel_file()["windows"], [])

    def test_the_manifest_declares_what_the_program_does(self) -> None:
        manifest = bank.Catalog.load()["feel-clap"].manifest
        self.assertEqual(manifest["parameters"], feel_clap.PARAMETERS)

    def test_a_model_that_is_not_the_pinned_one_is_refused(self) -> None:
        with self.assertRaisesRegex(feel_clap.FeelError, "configure clap-model"):
            feel_clap.load_model(self.tmp)
        (self.tmp / "pytorch_model.bin").write_bytes(b"another model")
        with self.assertRaisesRegex(feel_clap.FeelError, "not the pinned file"):
            feel_clap.load_model(self.tmp)


PHRASES = [("mood", "soulful"), ("mood", "dark"), ("groove", "funk groove"), ("groove", "rock")]
AVERAGES = dict(zip(PHRASES, (0.1, 0.3, 0.1, 0.1)))


def made(*windows: tuple[float, list[float]]) -> dict:
    """Ten-second windows every twenty seconds: each a level and its scores."""
    return {"contract": "archive-feel/1", "window_seconds": 10, "every_seconds": 20,
            "phrases": [{"kind": kind, "word": word} for kind, word in PHRASES],
            "windows": [{"at": 20 * n, "level_db": level, "scores": scores}
                        for n, (level, scores) in enumerate(windows)]}


FUNK, ROCK = [0.2, 0.31, 0.3, 0.1], [0.1, 0.5, 0.1, 0.3]


class Words(unittest.TestCase):
    def test_a_phrase_is_judged_against_its_own_average(self) -> None:
        # "dark" scores highest outright, and is ordinary here.
        self.assertEqual(feel.describe(made((-20, FUNK)), AVERAGES, 0, 10), "soulful funk groove")

    def test_only_the_windows_inside_are_read(self) -> None:
        file = made((-20, FUNK), (-20, ROCK))
        self.assertEqual(feel.describe(file, AVERAGES, 0, 25), "soulful funk groove")
        self.assertEqual(feel.describe(file, AVERAGES, 25, 40), "dark rock")
        self.assertIsNone(feel.describe(file, AVERAGES, 6, 24))

    def test_quiet_windows_choose_no_words(self) -> None:
        quiet = (-60, [0.1, 9.0, 0.1, 9.0])
        self.assertEqual(feel.describe(made((-20, FUNK), (-20, FUNK), quiet), AVERAGES, 0, 60), "soulful funk groove")
        self.assertEqual(feel.describe(made((-20, FUNK), quiet, quiet), AVERAGES, 0, 60), "quiet")

    def test_the_configuration_names_an_extractor_and_every_average(self) -> None:
        extractor, averages = feel.choice({"extractor": "feel-clap", "averages": {
            "mood": {"soulful": 0.1, "dark": 0.3}, "groove": {"funk groove": 0.1, "rock": 0.1}}})
        self.assertEqual((extractor, averages), ("feel-clap", AVERAGES))
        feel.check_phrases({"mood": {"words": ["soulful", "dark"]}, "groove": {"words": ["funk groove", "rock"]}}, averages)
        with self.assertRaisesRegex(feel.FeelError, "other phrases"):
            feel.check_phrases({"mood": {"words": ["soulful"]}, "groove": {"words": ["rock"]}}, averages)
        for wrong in ("feel-clap", {"extractor": "feel-clap"},
                      {"extractor": "feel-clap", "averages": {"mood": {"dark": "0.1"}, "groove": {"rock": 0.1}}}):
            with self.subTest(wrong=wrong), self.assertRaises(feel.FeelError):
                feel.choice(wrong)

    def test_what_it_cannot_judge_is_refused(self) -> None:
        with self.assertRaisesRegex(feel.FeelError, "no average"):
            feel.describe(made((-20, FUNK)), {}, 0, 10)
        with self.assertRaisesRegex(feel.FeelError, "not an archive-feel/1"):
            feel.describe({"contract": "archive-feel/2"}, AVERAGES, 0, 10)


if __name__ == "__main__":
    unittest.main()
