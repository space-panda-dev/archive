"""The songs extractor's rule, on stated levels and notes. The runner's side
of it is in test_extractors.py, and what is proposed in test_detect_cli.py."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

import numpy

FOLDER = Path(__file__).resolve().parent / "extractors" / "songs"
sys.path.insert(0, str(FOLDER))

import songs  # noqa: E402

P = json.loads((FOLDER / "extractor.json").read_text())["parameters"]
A, B = 0, 6  # two pitch classes far apart


def decide(*parts: tuple[int, float, int | None], p: dict = P) -> tuple[list[tuple[float, float]], list[str]]:
    """`parts` are (seconds, level in dB, pitch class heard or None)."""
    level = numpy.concatenate([numpy.full(seconds, float(db)) for seconds, db, _ in parts])
    notes = numpy.zeros((len(level), 12))
    at = 0
    for seconds, _, pitch in parts:
        if pitch is not None:
            notes[at:at + seconds, pitch] = 1
        at += seconds
    return songs.decide(level, (numpy.arange(len(level)) + 0.5, notes), p)


class Decide(unittest.TestCase):
    def assert_near(self, found: list[tuple[float, float]], wanted: list[tuple[float, float]]) -> None:
        self.assertEqual(len(found), len(wanted), found)
        for (a, b), (c, d) in zip(found, wanted):
            self.assertLessEqual(max(abs(a - c), abs(b - d)), P["smooth_seconds"], (found, wanted))

    def test_a_pause_between_songs_cuts(self) -> None:
        self.assert_near(decide((240, -20, A), (15, -50, None), (240, -20, B))[0], [(0, 240), (255, 495)])

    def test_a_dip_too_short_to_be_a_pause_does_not(self) -> None:
        self.assert_near(decide((240, -20, A), (3, -50, None), (240, -20, A))[0], [(0, 483)])

    def test_notes_decide_a_shallow_dip(self) -> None:
        shallow = -20 - (P["cut_db"] - P["notes_db"] + 1)
        self.assertEqual(len(decide((240, -20, A), (15, shallow, None), (240, -20, B))[0]), 2)
        self.assertEqual(len(decide((240, -20, A), (15, shallow, None), (240, -20, A))[0]), 1)

    def test_a_lasting_change_of_level_cuts(self) -> None:
        self.assertEqual(len(decide((240, -20, A), (240, -40, A))[0]), 2)

    def test_a_quiet_song_on_a_loud_recording_is_offered(self) -> None:
        found = decide((600, -15, A), (15, -60, None), (200, -45, B), (15, -60, None), (600, -15, A))[0]
        # A step is placed where the louder side first outweighs the window, so
        # beside a much louder song a cut can come early and leave the song's
        # end as an offer of its own (ADR 0133). No offer holds two songs.
        whole = [(0, 600), (615, 815), (830, 1430)]
        for start, end in found:
            self.assertTrue(any(a - P["smooth_seconds"] <= start and end <= b + P["smooth_seconds"]
                                for a, b in whole), found)
        for a, b in whole:
            self.assertGreater(max(min(end, b) - max(start, a) for start, end in found), (b - a) / 2, found)

    def test_a_stretch_under_the_shortest_length_is_left_out_and_said(self) -> None:
        for short, offered in ((P["shortest_seconds"] - 20, 2), (P["shortest_seconds"] + 20, 3)):
            with self.subTest(short=short):
                found, reasons = decide((240, -20, A), (15, -60, None), (short, -20, B), (15, -60, None),
                                        (240, -20, A))
                self.assertEqual(len(found), offered, reasons)
                self.assertEqual(sum("left out" in reason for reason in reasons), 3 - offered)

    def test_a_short_recording_is_still_one_offer(self) -> None:
        self.assertEqual(decide((30, -20, A))[0], [(0, 30)])
        self.assertEqual(decide((1, -20, A))[0], [(0, 1)])

    def test_silence_is_judged_without_dividing_by_nothing(self) -> None:
        with numpy.errstate(all="raise"):
            self.assertEqual(decide((300, -120, None))[0], [(0, 300)])


class Parameters(unittest.TestCase):
    def test_only_the_settings_it_has_are_taken(self) -> None:
        self.assertEqual(songs.checked(dict(P)), P)
        for wrong in ({**P, "extra": 1}, {k: v for k, v in P.items() if k != "cut_db"}, {**P, "cut_db": "12"},
                      {**P, "cut_db": True}, {**P, "near_seconds": 0}, {**P, "smooth_seconds": 8},
                      {**P, "playing_percentile": 101}, {**P, "notes_db": -1}):
            with self.subTest(wrong), self.assertRaises(songs.SongsError):
                songs.checked(wrong)

    def test_every_setting_changes_what_is_found(self) -> None:
        parts = ((240, -20, A), (15, -34, None), (100, -20, B), (6, -60, None), (30, -22, A), (90, -30, A),
                 (15, -29, None), (240, -20, B))
        usual = decide(*parts)
        for name, value in {"near_seconds": 30, "smooth_seconds": 21, "playing_percentile": 20, "cut_db": 20,
                            "notes_db": 0, "shortest_seconds": 200}.items():
            with self.subTest(name):
                self.assertNotEqual(decide(*parts, p={**P, name: value}), usual)


if __name__ == "__main__":
    unittest.main()
