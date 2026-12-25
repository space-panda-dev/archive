"""The renderer `practice-rubberband` (ADR 0089): what a practice render
sounds like, measured on synthetic stems, and how the relay stops a renderer
that runs too long.

The sound tests run the real ffmpeg and rubberband; without them they are
skipped and say so, unless ARCHIVE_REQUIRE_RUBBERBAND is set, when they fail.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from fractions import Fraction
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
for path in (ROOT, ROOT / "relay", ROOT / "enrich"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import practice  # noqa: E402
import practice_rubberband as renderer  # noqa: E402
from world import exports  # noqa: E402

FFMPEG, RUBBERBAND = shutil.which("ffmpeg"), shutil.which("rubberband")
if os.environ.get("ARCHIVE_REQUIRE_RUBBERBAND") and not (FFMPEG and RUBBERBAND):
    raise RuntimeError("ARCHIVE_REQUIRE_RUBBERBAND is set but ffmpeg or rubberband is not on PATH")
needs_programs = unittest.skipUnless(FFMPEG and RUBBERBAND, "put ffmpeg and rubberband on PATH to make a render")

RATE = 44100
SECONDS = 6
KEY = "sha256:" + "a" * 64


def bursts(frequency: float, times: list[float], level: float = 0.3) -> np.ndarray:
    """Short decaying tones starting at `times`, both channels alike."""
    out = np.zeros(RATE * SECONDS)
    length = int(0.25 * RATE)
    at = np.arange(length) / RATE
    burst = level * np.exp(-at / 0.08) * np.sin(2 * np.pi * frequency * at)
    for start in times:
        out[int(start * RATE):int(start * RATE) + length] += burst
    return np.stack([out, out], axis=1)


def heard(samples: np.ndarray, frequency: float) -> float:
    """How much of one frequency a recording holds."""
    mono = samples.mean(axis=1)
    at = np.arange(len(mono)) / RATE
    spectrum = np.abs(np.fft.rfft(mono * np.hanning(len(mono))))
    hertz = np.fft.rfftfreq(len(at), 1 / RATE)
    return float(spectrum[np.abs(hertz - frequency) < 4].max())


@needs_programs
class PracticeRubberband(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)

    def stem(self, name: str, samples: np.ndarray) -> Path:
        path = self.root / f"{name}.flac"
        subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "f32le", "-ar", str(RATE), "-ac", "2", "-i", "-",
                        "-sample_fmt", "s16", str(path)], input=samples.astype("<f4").tobytes(), check=True)
        return path

    def run_it(self, stems: dict[str, Path], **changes) -> tuple[subprocess.CompletedProcess, Path]:
        request = exports.check_practice_request({
            "content": KEY, "stems": {"extractor": "stems", "key": KEY}, "gains": {name: 100 for name in stems},
            "renderer": {"id": renderer.ID, "version": renderer.VERSION}, **changes})
        given, output = self.root / "input.json", self.root / "made" / "render.flac"
        output.parent.mkdir(exist_ok=True)
        given.write_text(json.dumps({"request": request, "key": exports.practice_key(request),
                                     "inputs": {name: str(path) for name, path in stems.items()},
                                     "shifted": exports.shifted_outputs(request)}))
        done = subprocess.run([sys.executable, str(ROOT / "relay/practice_rubberband.py"), str(given), str(output)],
                              capture_output=True, text=True)
        self.assertEqual([p.name for p in output.parent.iterdir()], ["render.flac"] if done.returncode == 0 else [])
        return done, output

    def render(self, stems: dict[str, Path], **changes) -> np.ndarray:
        done, output = self.run_it(stems, **changes)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        shown = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                                "stream=codec_name,sample_fmt,sample_rate,channels", "-of", "json", str(output)],
                               capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(shown.stdout)["streams"], [
            {"codec_name": "flac", "sample_fmt": "s16", "sample_rate": str(RATE), "channels": 2}])
        raw = subprocess.run([FFMPEG, "-v", "error", "-i", str(output), "-f", "f32le", "-"], capture_output=True,
                             check=True).stdout
        return np.frombuffer(raw, "<f4").reshape(-1, 2)

    def test_pitch_moves_drums_do_not_and_every_onset_is_where_a_client_seeks(self) -> None:
        times = [1.0, 2.0, 3.5, 5.0]
        stems = {"other": self.stem("other", bursts(440, times)), "drums": self.stem("drums", bursts(1500, times))}
        for speed in (50, 75, 150):
            with self.subTest(speed=speed):
                made = self.render(stems, semitones=-2, speed=speed)
                self.assertEqual(len(made), round(exports.render_seconds(Fraction(SECONDS), speed) * RATE))
                moved = 440 * 2 ** (-2 / 12)
                self.assertGreater(heard(made, moved), 5 * heard(made, 440))
                self.assertGreater(heard(made, 1500), 5 * heard(made, 1500 * 2 ** (-2 / 12)))
                level = np.abs(made).max(axis=1)
                for second in times:
                    due = float(exports.render_seconds(Fraction(second), speed))
                    around = level[int((due - 0.1) * RATE):int((due + 0.1) * RATE)]
                    onset = np.argmax(around > 0.3 * around.max()) / RATE - 0.1
                    self.assertLess(abs(onset), 0.02, f"an onset at {second} s is {onset * 1000:.0f} ms off")

    def test_a_mix_that_neither_moves_nor_stretches_is_its_stems_times_their_gains(self) -> None:
        a, b = bursts(440, [1.0]), bursts(300, [2.0])
        made = self.render({"bass": self.stem("bass", a), "vocals": self.stem("vocals", b)},
                           gains={"bass": 50, "vocals": 200})
        self.assertEqual(len(made), RATE * SECONDS)
        self.assertLess(np.abs(made - (0.5 * a + 2 * b)).max(), 3 / 32768)

    def test_a_mix_that_would_clip_is_turned_down_whole(self) -> None:
        loud, soft = bursts(440, [1.0], 0.9), bursts(300, [3.0], 0.2)
        made = self.render({"bass": self.stem("bass", loud), "other": self.stem("other", soft)},
                           gains={"bass": 200, "other": 200})
        self.assertAlmostEqual(np.abs(made).max(), 10 ** (-renderer.HEADROOM_DB / 20), places=3)
        first, second = np.abs(made[:2 * RATE]).max(), np.abs(made[2 * RATE:]).max()
        self.assertAlmostEqual(first / second, np.abs(loud).max() / np.abs(soft).max(), places=1)

    def test_the_relay_runs_it_and_files_the_render_under_its_key(self) -> None:
        stems = {"bass": self.stem("bass", bursts(440, [1.0])), "drums": self.stem("drums", bursts(1500, [2.0]))}
        installed = practice.Renderer(practice.check_renderers({renderer.ID: {
            "version": renderer.VERSION, "command": [sys.executable, str(ROOT / "relay/practice_rubberband.py")]}},
            "renderers"), self.root / "derived", 600)
        self.addCleanup(installed.stop)
        checked = exports.check_practice_request({
            "content": KEY, "stems": {"extractor": "stems", "key": KEY}, "gains": {"bass": 100, "drums": 60},
            "semitones": 3, "speed": 80, "renderer": {"id": renderer.ID, "version": renderer.VERSION}})
        self.assertEqual(installed.request(checked, stems)["status"], "rendering")
        installed.work.join()
        answer = installed.request(checked, stems)
        path = exports.practice_path(self.root / "derived", checked)
        self.assertEqual((answer["status"], answer["bytes"]), ("ready", path.stat().st_size))
        self.assertEqual(path.read_bytes()[:4], b"fLaC")
        self.assertEqual({p.name for p in path.parent.iterdir()},
                         {path.name, path.with_suffix(".json").name, practice.derived.render_copy(path).name})

    def test_a_render_that_cannot_be_made_says_why_and_leaves_nothing(self) -> None:
        stem = self.stem("bass", bursts(440, [1.0]))
        done, _ = self.run_it({"bass": stem}, renderer={"id": renderer.ID, "version": "2"})
        self.assertEqual(done.returncode, 1)
        self.assertIn("version 1", done.stderr)
        done, _ = self.run_it({"bass": self.root / "absent.flac"}, semitones=1)
        self.assertEqual(done.returncode, 1)
        self.assertIn("ffmpeg exited", done.stderr)


class RunGroup(unittest.TestCase):
    def test_a_renderer_past_its_time_is_stopped_with_the_programs_it_runs(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            alive = Path(scratch) / "alive"
            child = f"import time, pathlib\nwhile True: pathlib.Path({str(alive)!r}).touch(); time.sleep(0.05)"
            parent = f"import subprocess, sys; subprocess.run([sys.executable, '-c', {child!r}])"
            with self.assertRaisesRegex(RuntimeError, "ran past 1 seconds"):
                practice.run_group([sys.executable, "-c", parent], 1)
            self.assertTrue(alive.exists())
            alive.unlink()
            time.sleep(0.3)
            self.assertFalse(alive.exists(), "a program the renderer started still runs")

    def test_a_status_and_what_was_printed_come_back(self) -> None:
        self.assertEqual(practice.run_group([sys.executable, "-c", "import sys; sys.exit('no')"], 30), (1, "no\n"))


if __name__ == "__main__":
    unittest.main()
