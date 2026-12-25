"""Notes version 2, the groove claim, and the grooves view (ADR 0141).

Run from the repository root: python3 -m unittest world.tests.test_grooves.
Every example is synthetic (INV-23): sixteen bars of 4/4 at one bar a second,
and figures made up for these tests.
"""

import copy
import unittest

from world import notes as rules
from world.notes import NotesError, check_groove, check_notes
from world.tests.test_harmony import RATE, SOURCE, STREAM, fixture_stream, refs
from world.views import ViewError, run_view

BAR = RATE // 4             # short bars: the fixture stream is short
SIXTEENTH = BAR // 16


def uid(n: int) -> str:
    return f"urn:uuid:00000000-0000-4000-8000-{n:012x}"


def rev(n: int) -> str:
    return "sha256:" + f"{n:02x}" * 32


class World:
    def __init__(self, bars: int = 16, metres: dict | None = None, gaps: tuple = ()):
        """`metres`: bars that are not 4/4, by index; `gaps`: bars the meter leaves out."""
        self.stream = {**fixture_stream(), "id": STREAM["id"], "shape": "claim",
                       "contract": ["archive.claim/audio_stream", "1"]}
        self.stream["revision_id"] = STREAM["revision_id"]
        self.bars = min(bars, self.stream["payload"]["sample_count"] // BAR)
        self.n = 0x10
        self.records = [self.stream]
        self.meter = self.add("archive.claim/meter_layers", "1", {"sample_rate": RATE, "layers": [{"bars": [
            {"start_sample": i * BAR, "end_sample": (i + 1) * BAR,
             **dict(zip(("numerator", "denominator"), (metres or {}).get(i, (4, 4))))}
            for i in range(self.bars) if i not in gaps]}]})

    def add(self, contract: str, version: str, payload: dict, *extra, agent: str = uid(0x501)) -> dict:
        self.n += 1
        record = {"id": uid(self.n), "revision_id": rev(self.n), "shape": "claim", "contract": [contract, version],
                  "agent": agent, "payload": payload, "refs": refs(*extra)}
        self.records.append(record)
        return record

    def notes(self, played: list, *extra, version: str = "2", **payload) -> dict:
        """`played`: (bar, sixteenth, length in sixteenths, pitch or "muted" or "pitch_unread")."""
        notes = []
        for bar, at, length, sound in played:
            onset = round(bar * BAR + at * SIXTEENTH)
            notes.append({"onset_sample": onset, "offset_sample": onset + round(length * SIXTEENTH),
                          **({"pitch": sound} if isinstance(sound, int) else {sound: True})})
        notes.sort(key=rules.note_key)
        record = self.add("archive.claim/notes", version,
                          {"sample_rate": RATE, "part": "a part", "notes": notes, **payload}, *extra)
        check_notes(plain(record), plain(self.stream), version=version)
        return record

    def groove(self, notes: dict, start: int, bars: int, **payload) -> dict:
        return self.add("archive.claim/groove", "1",
                        {"sample_rate": RATE, "start_bar": start, "bars": bars, **payload},
                        ("notes", pin(notes)), ("meter", pin(self.meter)))

    def ask(self, key=None, **subject) -> dict:
        request = {"view": "archive.view/grooves", "version": "1",
                   "subject": {"source": SOURCE, "stream": STREAM, "meter": pin(self.meter), **subject},
                   "parameters": {} if key is None else {"key": key}}
        return run_view(request, self.records)["answer"]

    def track(self, name: str, **subject) -> dict:
        return by_name(self.ask(**subject)["stretches"][0])[name]


def pin(record: dict) -> dict:
    return {"id": record["id"], "revision_id": record["revision_id"]}


def by_name(stretch: dict) -> dict:
    return {t["track"]: t for t in stretch["tracks"]}


def plain(record: dict) -> dict:
    return {k: record[k] for k in ("payload", "refs", "revision_id", "agent") if k in record}


def spans(*edges: tuple) -> list:
    return [{"start_sample": a * BAR, "end_sample": b * BAR} for a, b in edges]


def places(groove: dict) -> list:
    return [(n["bar"], n["at"]["count"] * 16 / n["at"]["unit"], n.get("pitch")) for n in groove["notes"]]


TWO_BARS = [(0, 0, 2, 40), (0, 6, 2, 43), (0, 10, 2, 45), (1, 0, 4, 38), (1, 8, 2, 40), (1, 12, 2, 38)]


def repeated(figure: list, times: int, bars: int = 2) -> list:
    return [(b + bars * k, a, l, p) for k in range(times) for b, a, l, p in figure]


class NotesVersion2(unittest.TestCase):
    def refused(self, version: str = "2", change=lambda claim: None, **payload):
        world = World()
        claim = plain(world.notes(TWO_BARS))
        claim = copy.deepcopy(claim)
        claim["payload"].update(payload)
        change(claim["payload"]["notes"][0])
        with self.assertRaises(NotesError):
            check_notes(claim, plain(world.stream), version=version)

    def test_a_muted_hit_and_an_unread_pitch_need_no_pitch(self):
        World().notes([(0, 0, 1, 40), (0, 2, 1, "muted"), (0, 4, 1, "pitch_unread")],
                      track="piano", played_by="clavinet")

    def test_a_note_with_no_pitch_says_why_and_once(self):
        self.refused(change=lambda n: n.pop("pitch"))
        self.refused(change=lambda n: (n.pop("pitch"), n.update(muted=True, pitch_unread=True)))
        self.refused(change=lambda n: n.update(muted=True))
        self.refused(change=lambda n: (n.pop("pitch"), n.update(muted=False)))

    def test_fields_are_closed(self):
        self.refused(track="clavinet")
        self.refused(played_by="")
        self.refused(arrangement=True)      # no document is pinned

    def test_version_1_is_unchanged(self):
        self.refused(version="1", track="piano")
        self.refused(version="1", change=lambda n: (n.pop("pitch"), n.update(muted=True)))


class GrooveClaim(unittest.TestCase):
    def check(self, notes_payload=None, **payload):
        world = World()
        notes = world.notes(repeated(TWO_BARS, 3), **(notes_payload or {}))
        claim = world.groove(notes, **{"start": 0, "bars": 2, **payload})
        return check_groove(plain(claim), plain(world.stream), plain(notes), plain(world.meter))

    def test_it_answers_its_samples(self):
        self.assertEqual(self.check(start=2, select="lowest", label="chorus"), (2 * BAR, 4 * BAR))

    def test_it_stays_inside_the_meter_and_what_was_read(self):
        for bad in ({"start": 99}, {"start": 0, "bars": 33}, {"layer": 1}, {"select": "all"}, {"label": ""},
                    {"start": 5, "bars": 2, "notes_payload": {"range": {"start_sample": 0, "end_sample": 6 * BAR}}}):
            with self.subTest(bad), self.assertRaises(NotesError):
                self.check(**bad)


class Grooves(unittest.TestCase):
    def test_the_loop_is_found_with_its_returns(self):
        world = World()
        world.notes(repeated(TWO_BARS, 4), track="bass")
        found = world.track("bass", spans=spans((0, 8)))
        self.assertEqual(found["status"], "read")
        groove = found["grooves"][0]
        self.assertEqual((groove["bars"], groove["loop"], [r["bar"] for r in groove["returns"]]), (2, True, [0, 2, 4, 6]))
        self.assertEqual(places(groove), [(b, a, p) for b, a, _, p in TWO_BARS])
        self.assertEqual([n["duration"] for n in groove["notes"]][3], {"count": 1, "unit": 4})
        self.assertEqual(groove["returns"][1], {"bar": 2, "start_sample": 2 * BAR, "end_sample": 4 * BAR})

    def test_a_note_in_few_returns_is_left_out(self):
        world = World()
        world.notes(repeated(TWO_BARS, 4) + [(3, 14, 1, 50)], track="bass")
        groove = world.track("bass", spans=spans((0, 8)))["grooves"][0]
        self.assertNotIn(50, [n["pitch"] for n in groove["notes"]])
        self.assertTrue(all(n["share"] == {"count": 4, "of": 4} for n in groove["notes"]))

    def test_a_line_that_never_returns_is_the_whole_stretch(self):
        world = World()
        world.notes([(b, a, 2, 60 + 3 * b + a // 4) for b in range(6) for a in (0, 5, 9)], track="vocals")
        groove = world.track("vocals", spans=spans((0, 6)))["grooves"][0]
        self.assertEqual((groove["bars"], groove["loop"], len(groove["notes"])), (6, False, 18))

    def test_each_section_has_its_own(self):
        world = World()
        world.notes(repeated(TWO_BARS, 2) + [(b, a, 1, 50) for b in range(4, 8) for a in (2, 6)], track="bass")
        first, second = world.ask(spans=spans((0, 4), (4, 8)))["stretches"]
        self.assertEqual(by_name(first)["bass"]["grooves"][0]["bars"], 2)
        self.assertEqual(places(by_name(second)["bass"]["grooves"][0]), [(0, 2, 50), (0, 6, 50)])

    def test_silent_is_not_unread(self):
        world = World()
        world.notes(repeated(TWO_BARS, 1), track="bass")
        world.notes([(0, 0, 4, 60)], track="vocals", range={"start_sample": 0, "end_sample": 5 * BAR})
        later = by_name(world.ask(spans=spans((4, 8)))["stretches"][0])
        self.assertEqual((later["bass"]["status"], later["bass"]["unread"]), ("silent", []))
        self.assertEqual((later["vocals"]["status"], later["vocals"]["unread"]),
                         ("not_read", [{"start_sample": 5 * BAR, "end_sample": 8 * BAR}]))
        self.assertEqual(later["guitar"]["status"], "not_read")

    def test_notes_without_a_pitch_keep_their_place_and_have_no_name(self):
        world = World()
        world.notes(repeated([(0, 0, 1, 40), (0, 3, 1, "muted"), (0, 8, 1, "pitch_unread")], 4, 1), track="guitar")
        notes = world.track("guitar", spans=spans((0, 4)))["grooves"][0]["notes"]
        self.assertEqual([(n.get("name"), n.get("muted"), n.get("pitch_unread"), n["line"]) for n in notes],
                         [("E", None, None, True), (None, True, None, True), (None, None, True, True)])

    def test_the_line_is_the_top_note_unless_a_person_says_the_lowest(self):
        world = World()
        notes = world.notes(repeated([(0, 0, 2, 40), (0, 0, 2, 47), (0, 8, 2, 41), (0, 8, 2, 48)], 4, 1), track="piano")
        line = lambda: [n["pitch"] for n in world.track("piano", spans=spans((0, 4)))["grooves"][0]["notes"] if n["line"]]
        self.assertEqual(line(), [47, 48])
        world.groove(notes, 0, 1, select="lowest")
        self.assertEqual(line(), [40, 41])

    def test_a_persons_bars_go_before_the_rule(self):
        world = World()
        four = TWO_BARS + [(b + 2, a, l, p) for b, a, l, p in TWO_BARS] + [(3, 13, 1, 52)]
        notes = world.notes(repeated(four, 2, 4), track="bass")
        rule = world.track("bass", spans=spans((0, 8)))["grooves"][0]
        claim = world.groove(notes, 4, 4, label="the long one")
        chosen = world.track("bass", spans=spans((0, 8)))["grooves"][0]
        self.assertEqual(rule["bars"], 2)
        self.assertNotIn("groove_claim", rule)
        self.assertEqual((chosen["bars"], chosen["label"], chosen["groove_claim"]), (4, "the long one", pin(claim)))
        self.assertIn(52, [n["pitch"] for n in chosen["notes"]])

    def test_bars_of_other_lengths_say_so_and_only_return_as_long(self):
        figure = [(0, 0, 2, 40), (0, 4, 2, 43), (1, 0, 2, 45), (1, 8, 2, 47)]
        world = World(metres={1: (6, 4), 3: (6, 4), 5: (6, 4), 7: (3, 8)})
        world.notes(repeated(figure, 4), track="bass")
        groove = world.track("bass", spans=spans((0, 8)))["grooves"][0]
        self.assertEqual((groove["bars"], [r["bar"] for r in groove["returns"]]), (2, [0, 2, 4]))
        self.assertEqual(groove["bar_lengths"], [{"count": 1, "unit": 1}, {"count": 3, "unit": 2}])
        self.assertEqual(places(groove)[-1], (1, 12, 47))       # half way through a bar of six quarters
        short = world.track("bass", spans=spans((7, 8)))["grooves"][0]
        self.assertEqual(short["bar_lengths"], [{"count": 3, "unit": 8}])

    def test_no_return_runs_over_a_gap_in_the_bars(self):
        world = World(gaps=(3,))
        world.notes([n for n in repeated(TWO_BARS, 4) if n[0] != 3], track="bass")
        groove = world.track("bass", spans=spans((0, 8)))["grooves"][0]
        self.assertEqual([r["start_sample"] // BAR for r in groove["returns"]], [0, 4, 6])

    def test_the_stream_is_the_meters_own(self):
        world = World()
        self.assertEqual(world.ask()["sample_rate"], RATE)
        other = {**world.stream, "id": uid(0x700), "revision_id": rev(0x70)}
        world.records.append(other)
        with self.assertRaises(ViewError):
            world.ask(stream=pin(other))

    def test_feel(self):
        def feel(places):
            world = World()
            world.notes(repeated([(0, at, 1, 40 + i) for i, at in enumerate(places)], 4, 1), track="bass")
            groove = world.track("bass", spans=spans((0, 4)))["grooves"][0]
            return groove["feel"], [n["at"] for n in groove["notes"]]
        self.assertEqual(feel([0, 3, 6, 9])[0], "straight")
        swung, at = feel([0, 3 + 1 / 3, 6, 9 + 1 / 3, 15 + 1 / 3])
        self.assertEqual((swung, at[1]), ("swung sixteenths", {"count": 3, "unit": 16}))
        triplets, at = feel([0, 4 / 3, 8 / 3, 4, 20 / 3])
        self.assertEqual((triplets, at[1]), ("triplets", {"count": 1, "unit": 12}))
        self.assertIsNone(feel([0, 4, 8])[0])       # nothing off the beat to tell by

    def test_a_note_a_hair_early_belongs_to_the_bar_it_leads(self):
        world = World()
        early = [(b, a - 0.2 if (b, a) != (0, 0) else a, l, p) for b, a, l, p in repeated(TWO_BARS, 4)]
        world.notes(early, track="bass")
        second = world.track("bass", spans=spans((2, 8)))["grooves"][0]
        self.assertEqual(places(second), [(b, a, p) for b, a, _, p in TWO_BARS])

    def test_the_name_follows_the_key(self):
        world = World()
        world.notes(repeated([(0, 0, 2, 42), (0, 8, 2, 46)], 4, 1), track="bass")
        names = lambda key=None: [n["name"] for n in by_name(world.ask(key, spans=spans((0, 4)))["stretches"][0])
                                  ["bass"]["grooves"][0]["notes"]]
        self.assertEqual(names({"collection": [1, 3, 4, 6, 8, 10, 11], "tonic": 11}), ["F#", "A#"])
        self.assertEqual(names({"collection": [0, 2, 3, 5, 7, 9, 10], "tonic": 10})[1], "Bb")

    def test_an_arrangement_is_not_what_the_instrument_plays(self):
        world = World()
        document = {"id": uid(0x601), "revision_id": rev(0x61)}
        world.notes(TWO_BARS, ("document", document), track="guitar", arrangement=True, alignment={"method": "manual"})
        answer = world.ask(spans=spans((0, 2)))
        self.assertEqual(answer["arrangements_left_out"], 1)
        self.assertEqual(by_name(answer["stretches"][0])["guitar"]["status"], "not_read")

    def test_version_1_notes_find_their_track_and_a_person_comes_first(self):
        world = World()
        run = world.add("archive.claim/derivation_run", "1", {})
        stem = {"extractor": "stems", "key": "sha256:" + "ab" * 32, "output": "vocals", "sha256": "sha256:" + "cd" * 32}
        world.notes(TWO_BARS, ("run", pin(run)), version="1", part="lead", stem=stem)
        world.notes(TWO_BARS, version="1", part="vocals")
        world.notes(TWO_BARS, version="1", part="bass guitar", bass=True)
        world.notes(TWO_BARS, version="1", part="accordion")
        tracks = by_name(world.ask(spans=spans((0, 2)))["stretches"][0])
        self.assertEqual([g["from"] for g in tracks["vocals"]["grooves"]], ["person", "machine"])
        self.assertEqual([len(tracks[t]["grooves"]) for t in ("bass", "other", "piano")], [1, 1, 0])

    def test_a_superseded_claim_is_not_read(self):
        world = World()
        world.notes(TWO_BARS, track="bass")["head"] = False
        self.assertEqual(world.track("bass", spans=spans((0, 2)))["status"], "not_read")

    def test_requests_fail_closed(self):
        world = World()
        for bad in ({"spans": []}, {"spans": [{"start_sample": 5, "end_sample": 5}]},
                    {"spans": spans((0, 1)), "form_spans": pin(world.meter)}, {"form_spans": pin(world.meter)},
                    {"meter": pin(world.stream)}):
            with self.subTest(bad), self.assertRaises(ViewError):
                world.ask(**bad)

    def test_a_stretch_with_no_bars_has_no_groove(self):
        world = World()
        world.notes(TWO_BARS, track="bass")
        answer = world.ask(spans=[{"start_sample": 0, "end_sample": 5}])["stretches"][0]
        self.assertEqual((answer["bars"], by_name(answer)["bass"]["grooves"]), (0, []))


if __name__ == "__main__":
    unittest.main()
