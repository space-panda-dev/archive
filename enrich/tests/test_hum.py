"""Finding a hummed line in saved pitch lines (ADR 0137), on made-up melodies."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import hum  # noqa: E402

NAN = float("nan")


def melody(rng: numpy.random.Generator, notes: int) -> numpy.ndarray:
    """Random notes of 0.2 to 0.6 s, as MIDI every 100 ms."""
    steps = rng.choice([-5, -4, -3, -2, -1, 1, 2, 3, 4, 5], notes)
    return numpy.repeat(50 + numpy.cumsum(steps) % 24, rng.integers(2, 7, notes)).astype(float)


def slowly_by_hand(query: numpy.ndarray, bins: numpy.ndarray) -> numpy.ndarray:
    """What `scan` computes, written as its definition, one cell at a time."""
    count, scale = len(query), min(100, 10000 // len(query))
    table, step = numpy.rint(hum.costs(scale)), round(hum.STEP_COST * scale)
    best = numpy.full(len(bins), numpy.inf)
    for key in range(hum.BINS):
        def cost(i: int, t: int) -> float:
            return (round(hum.SILENT_COST * scale) if bins[t] == hum.SILENT
                    else table[(query[i] + key - int(bins[t])) % hum.BINS])
        sums = numpy.full((count, len(bins)), numpy.inf)
        for t in range(len(bins)):
            sums[0, t] = cost(0, t)
            for i in range(1, count):
                ways = [numpy.inf]
                if t >= 1:
                    ways.append(sums[i - 1, t - 1])
                if t >= 2:
                    ways.append(sums[i - 1, t - 2] + step)
                if t >= 1 and i >= 2:
                    ways.append(sums[i - 2, t - 1] + cost(i - 1, t) + step)
                sums[i, t] = min(ways) + cost(i, t)
        best = numpy.minimum(best, sums[-1])
    return best / (scale * count)


class Pitch(unittest.TestCase):
    def test_reads_a_voice_and_not_silence_or_noise(self) -> None:
        t = numpy.arange(hum.HUM_RATE) / hum.HUM_RATE
        for hertz in (98.0, 220.0, 440.0):
            voice = sum(numpy.sin(2 * numpy.pi * hertz * h * t) / h for h in range(1, 6)) * 0.1
            pitch = hum.pitch_of(voice)
            self.assertLess(numpy.abs(pitch - (69 + 12 * numpy.log2(hertz / 440))).max(), 0.1, hertz)
        noise = numpy.random.default_rng(1).normal(0, 0.1, hum.HUM_RATE)
        self.assertLess(numpy.isfinite(hum.pitch_of(noise)).mean(), 0.05)
        self.assertFalse(numpy.isfinite(hum.pitch_of(numpy.zeros(hum.HUM_RATE))).any())
        self.assertEqual(len(hum.pitch_of(numpy.zeros(10))), 0)


class Query(unittest.TestCase):
    def test_a_gap_is_held_briefly_and_the_rest_of_it_cut(self) -> None:
        frames = numpy.array([NAN] * 3 + [60.0] * 10 + [NAN] * 20 + [62.0] * 10 + [NAN] * 4)
        self.assertEqual(hum.query_of(frames).tolist(), [60 * 3 % 36] * 15 + [62 * 3 % 36] * 10)

    def test_too_little_pitch_is_no_query(self) -> None:
        self.assertIsNone(hum.query_of(numpy.array([60.0] * 14 + [NAN] * 50)))


class Search(unittest.TestCase):
    def test_the_scan_is_its_definition(self) -> None:
        rng = numpy.random.default_rng(2)
        line = melody(rng, 30)
        line[rng.random(len(line)) < 0.1] = NAN
        bins, query = hum.bins_of(line), hum.bins_of(melody(rng, 4)).astype(numpy.int64)
        expected = slowly_by_hand(query, bins)
        # A place too near the start for the whole hum is given some cost over 1.
        found, whole = hum.scan(query, bins)[0], numpy.isfinite(expected)
        numpy.testing.assert_allclose(found[whole], expected[whole], atol=1e-9)
        self.assertTrue((found[~whole] > 1).all())

    def test_blocks_and_threads_change_nothing(self) -> None:
        rng = numpy.random.default_rng(3)
        bins, query = hum.bins_of(melody(rng, 3000)), hum.bins_of(melody(rng, 20)).astype(numpy.int64)
        self.assertGreater(len(bins), 2 * hum.BLOCK)
        whole = hum.scan(query, bins, workers=1)
        block, hum.BLOCK = hum.BLOCK, 1000
        self.addCleanup(setattr, hum, "BLOCK", block)
        for one, other in zip(whole, hum.scan(query, bins, workers=3)):
            numpy.testing.assert_array_equal(one, other)

    def test_a_rough_hum_in_another_key_and_tempo_finds_its_place(self) -> None:
        rng = numpy.random.default_rng(4)
        lines = [melody(rng, 800) for _ in range(6)]
        lines[4][:900] = NAN  # long silence is shortened in the search and not in the answer
        searched = hum.Lines([hum.bins_of(line) for line in lines])
        for line, start, key, speed in ((0, 500, 4.3, 0.8), (4, 1500, -3, 1.25), (5, 200, 13, 1.0)):
            with self.subTest(line=line):
                part = lines[line][start:start + 100]
                hummed = part[(numpy.arange(int(100 / speed)) * speed).astype(int)]
                hummed = hummed + key + rng.normal(0, 0.3, len(hummed)) + numpy.linspace(0, 0.4, len(hummed))
                first, *_ = hum.find(hum.query_of(hummed), searched, list(range(6)), 3)
                self.assertEqual(first.line, line)
                self.assertAlmostEqual(first.start, start / 10, delta=1)
                self.assertAlmostEqual(first.end, (start + 100) / 10, delta=1)

    def test_the_parts_of_one_recording_make_one_place(self) -> None:
        line = hum.bins_of(melody(numpy.random.default_rng(5), 200))
        query = line[100:180].astype(numpy.int64)
        searched = hum.Lines([line, line])
        self.assertEqual(len([p for p in hum.find(query, searched, ["a", "a"], 5) if p.distance == 0]), 1)
        self.assertEqual(len([p for p in hum.find(query, searched, ["a", "b"], 5) if p.distance == 0]), 2)

    def test_nothing_to_search_finds_nothing(self) -> None:
        query = numpy.arange(20)
        self.assertEqual(hum.find(query, hum.Lines([]), [], 5), [])
        silent = numpy.full(500, hum.SILENT, dtype=numpy.uint8)
        self.assertEqual(hum.find(query, hum.Lines([silent]), ["a"], 5), [])


class SavedLines(unittest.TestCase):
    def entry(self, extractor: str, hop: int = 160, **series: numpy.ndarray) -> SimpleNamespace:
        return SimpleNamespace(path="entry", manifest={"extractor": {"id": extractor}},
                               grid=lambda name: {"sample_rate": 16000, "hop": hop}, series=series.__getitem__)

    def test_both_trackers_are_read_as_one_kind_of_line(self) -> None:
        voiced = numpy.repeat([1, 0, 1], 10)
        contour = self.entry("vocal-contour", pitch=numpy.repeat([57.0, 60.0, 69.0], 10)[:, None], voiced=voiced[:, None])
        track = self.entry("f0-pesto", f0=numpy.stack([numpy.repeat([220.0, 261.6, 440.0], 10), voiced * 0.9], axis=1))
        expected = [57 * 3 % 36, hum.SILENT, 69 * 3 % 36]
        self.assertEqual(hum.line_of(contour).tolist(), expected)
        self.assertEqual(hum.line_of(track).tolist(), expected)

    def test_another_grid_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            hum.line_of(self.entry("f0-pesto", hop=128))

    def test_the_first_measure_the_bank_holds_is_read(self) -> None:
        store = SimpleNamespace(entry_from=lambda content, feature, extractor: {
            ("stems/vocals", "f0-pesto"): "track"}.get((feature, extractor)))
        self.assertEqual(hum.entry_of(store, "sha256:0", "vocals"), "track")
        self.assertIsNone(hum.entry_of(store, "sha256:0", "bass"))


if __name__ == "__main__":
    unittest.main()
