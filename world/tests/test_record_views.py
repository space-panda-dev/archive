"""The named views of 0.0.10's records, the key parameter of the chord
views, and `world view`, answered from a real projection of World's drafted
0.0.10 records (world/tests/plan0010.py), read back from its records graph."""

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fixture.build import object_id
from world import record_views, view_records, views
from world.tests.plan0010 import ROOT, drafted_export
from world.world import build_projection, query, rebuild_store


def request(name, subject, **parameters):
    version = record_views.RHYTHM if name in ("written_rhythm", "bass_line") else "1"
    return {"view": "archive.view/" + name, "version": version, "subject": subject, "parameters": parameters}


class RecordViews(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.export = drafted_export()
        cls.projection = build_projection(cls.export)
        cls.archive = cls.export["archive_id"]
        cls.operator = next(ref["id"] for r in cls.export["records"] for ref in r["refs"] if ref["role"] == "appoints")
        cls.guest = object_id(cls.archive, "archive.core/entity", "fixture-guest")

    def record(self, namespace, name):
        found = [r for r in self.export["records"] if r["object_id"] == object_id(self.archive, namespace, name)]
        self.assertEqual(len(found), 1, name)
        return found[0]

    def pin(self, namespace, name):
        found = self.record(namespace, name)
        return {"id": found["object_id"], "revision_id": found["revision_id"]}

    def answer(self, body, caller=None, readable=None):
        return view_records.answer(self.projection, body, caller=caller or self.operator, readable=readable)

    def test_the_record_views_join_the_one_registry(self):
        self.assertTrue(set(record_views.VIEWS) <= set(views.VIEWS))
        self.assertEqual(set(record_views.VIEWS), set(record_views.HANDLERS))
        self.assertEqual(set(views.VIEWS), set(views.HANDLERS))
        listed = {(v["view"], v["version"]) for v in views.catalogue()}
        self.assertEqual(listed, set(views.VIEWS))

    def test_an_answer_states_its_snapshot_projection_and_withheld(self):
        chords = self.pin("archive.claim/chord_stacks", "world-fixture-chords-v2")
        result = self.answer(request("standing", {"claim": chords}, at=100))
        self.assertEqual((result["snapshot"], result["projection"], result["withheld"]),
                         (self.export["snapshot"], 6, 0))
        self.assertEqual(result["parameters"], {"judge": self.operator, "at": 100, "reading": None})
        kept = {chords["revision_id"]}
        narrowed = self.answer(request("standing", {"claim": chords}, at=100), readable=kept)
        self.assertEqual(narrowed["withheld"], len(self.export["records"]) - 1)
        # Nothing judging it is readable, so nothing stands.
        self.assertIsNone(narrowed["answer"]["verdict"])

    def test_standing_reads_one_judge_at_one_sample(self):
        chords = self.pin("archive.claim/chord_stacks", "world-fixture-chords-v2")
        judgment = self.record("archive.assessment/judgment", "world-fixture-judgment-v2")
        inside = self.answer(request("standing", {"claim": chords}, at=100))["answer"]
        self.assertEqual((inside["verdict"], inside["judgments"]), ("affirmed", [judgment["revision_id"]]))
        self.assertIsNone(self.answer(request("standing", {"claim": chords}, at=3000))["answer"]["verdict"])
        self.assertIsNone(self.answer(request("standing", {"claim": chords}, at=100, judge=self.guest))["answer"]["verdict"])

    def test_reach_names_the_claims_that_limit_it(self):
        take = object_id(self.archive, "archive.core/artifact", "fixture-take-a")
        sensitivity = self.record("archive.claim/sensitivity", "world-fixture-sensitivity")
        answer = self.answer(request("reach", {"object": take}, on="2026-10-19"))["answer"]
        self.assertEqual(answer["labelled"], "circle")
        self.assertTrue(any(sensitivity["revision_id"] in why for why in answer["why"]))
        recording = object_id(self.archive, "archive.core/artifact", "fixture-recording")
        licence = self.record("archive.claim/rights", "world-w-rights-licence")
        answer = self.answer(request("reach", {"object": recording}, on="2026-10-19"))["answer"]
        self.assertEqual(answer["rights"], "circle")
        self.assertTrue(any(licence["revision_id"] in why for why in answer["why"]))

    def test_the_readable_set_follows_the_approval_and_its_pins(self):
        sheet = self.record("archive.claim/lead_sheet", "world-fixture-lead-sheet")
        sequence = self.record("archive.claim/chord_sequence", "world-fixture-sequence-v2")
        circle = {"destination": "world-circle", "members": [self.guest]}
        answer = self.answer(request("readable_set", {"circle": circle}, reader=self.guest, on="2026-10-19"))["answer"]
        self.assertIn(sheet["revision_id"], answer["revisions"])
        self.assertIn(sequence["revision_id"], answer["revisions"])
        self.assertEqual(answer["why"][sequence["revision_id"]], f"pinned by {sheet['revision_id']}")
        own = {r["revision_id"] for r in self.export["records"] if r["agent"] == self.guest}
        self.assertTrue(own)
        self.assertEqual(set(answer["readable"]), set(answer["revisions"]) | own)
        refused = request("readable_set", {"circle": {"destination": "world-circle", "members": [self.operator]}})
        with self.assertRaises(views.ViewError) as raised:
            self.answer(refused)
        self.assertEqual(raised.exception.code, "view_request_invalid")

    def test_lead_sheet_changes_lists_judgments_of_its_pins(self):
        sheet = self.pin("archive.claim/lead_sheet", "world-fixture-lead-sheet")
        sequence = self.record("archive.claim/chord_sequence", "world-fixture-sequence-v2")
        changes = self.answer(request("lead_sheet_changes", {"lead_sheet": sheet}))["answer"]["changes"]
        verdicts = {(c["role"], c["pinned"], c["kind"], c["verdict"]) for c in changes}
        self.assertIn(("chords", sequence["revision_id"], "judged", "rejected"), verdicts)
        self.assertIn(("chords", sequence["revision_id"], "judged", "affirmed"), verdicts)

    def test_played_sections_unroll_repeats_and_the_jump(self):
        form = self.pin("archive.claim/form", "world-w-form-segno")
        played = self.answer(request("played_sections", {"form": form}))["answer"]["played"]
        # A, B twice; the bridge; back to the segno (A), repeats again, to fine (B).
        self.assertEqual([p["section"] for p in played], [0, 1, 2, 1, 2, 3, 1, 2, 1, 2])
        self.assertEqual(played[3], {"section": 1, "label": "A", "kind": "verse"})

    def test_played_bars_follow_the_pinned_form(self):
        meter = self.pin("archive.claim/meter_layers", "world-fixture-meter-written")
        form = self.pin("archive.claim/form", "world-fixture-form")
        bars = self.answer(request("played_bars", {"meter": meter}))["answer"]
        sections = self.answer(request("played_sections", {"form": form}))["answer"]["played"]
        self.assertEqual(bars["form"], form["revision_id"])
        # Each written bar is in its own section here, so the bars play as the sections do.
        self.assertEqual([b["section"] for b in bars["played"]], [s["section"] for s in sections])
        with self.assertRaises(views.ViewError):
            self.answer(request("played_bars", {"meter": meter}, layer=3))

    def test_a_lead_sheet_version_2_is_read_by_the_lead_sheet_views(self):
        # ADR 0113: a lead sheet may be revised to version 2, and a refused
        # save reads what changed since; neither view may drop it.
        sheet = self.record("archive.claim/lead_sheet", "fixture-lead-sheet-v2")
        work = next(ref["id"] for ref in sheet["refs"] if ref["role"] == "work")
        current = self.answer({"view": "archive.view/lead_sheet_current", "version": "1",
                               "subject": {"work": work}, "parameters": {}})["answer"]
        listed = [c["claim"] for key in ("conflict", "others") for c in current.get(key, [])] \
            + ([current["chosen"]["claim"]] if "chosen" in current else [])
        self.assertIn(sheet["revision_id"], listed)
        pin = {"id": sheet["object_id"], "revision_id": sheet["revision_id"]}
        self.assertIsInstance(self.answer(request("lead_sheet_changes", {"lead_sheet": pin}))["answer"]["changes"], list)

    def test_played_order_version_2_reads_an_open_repeat_and_marks_its_pass(self):
        form = self.pin("archive.claim/form", "fixture-form-open")
        with self.assertRaises(views.ViewError):
            self.answer(request("played_sections", {"form": form}))
        body = {**request("played_sections", {"form": form}), "version": "2"}
        played = self.answer(body)["answer"]["played"]
        # The intro; one pass marked open (the head and the default ending);
        # the last pass (the head and the last-time ending); the coda.
        self.assertEqual([(p["section"], p["open"]) for p in played],
                         [(0, False), (1, True), (2, True), (1, False), (3, False), (4, False)])
        meter = self.pin("archive.claim/meter_layers", "fixture-meter-open")
        with self.assertRaises(views.ViewError):
            self.answer(request("played_bars", {"meter": meter}))
        bars = self.answer({**request("played_bars", {"meter": meter}), "version": "2"})["answer"]
        self.assertEqual(bars["form"], form["revision_id"])
        self.assertEqual([(b["bar"], b["open"]) for b in bars["played"]],
                         [(0, False), (1, True), (2, True), (1, False), (3, False), (4, False)])
        # Version 1 answers a form version 1 as it did, without the mark.
        old = self.answer(request("played_sections", {"form": self.pin("archive.claim/form", "world-w-form-segno")}))
        self.assertNotIn("open", old["answer"]["played"][0])

    def test_the_folded_chart_is_a_named_view(self):
        spans = self.pin("archive.claim/form_spans", "fixture-form-spans-passes")
        answer = self.answer(request("folded_chart", {"form_spans": spans}))
        self.assertEqual(answer["parameters"]["person"], self.operator)
        chart = answer["answer"]
        self.assertEqual((chart["view"], chart["precision"]), (["archive.view/folded_chart", "1"], "approximate"))
        kinds = [item["kind"] for item in chart["chart"]]
        self.assertIn("repeat", kinds)
        departure = next(item for item in chart["chart"] if item.get("written_out") == "departure")
        self.assertEqual(departure["label"], "Extra chorus")
        with self.assertRaises(views.ViewError):
            self.answer(request("folded_chart", {"form_spans": self.pin("archive.claim/form", "fixture-form-open")}))

    def takes(self, change):
        """The view over the drafted placed meter and an altered copy of it."""
        placed = self.pin("archive.claim/meter_layers", "world-fixture-meter-placed")
        world = view_records.records(self.projection)
        other = copy.deepcopy(next(r for r in world if r["revision_id"] == placed["revision_id"]))
        other["revision_id"] = "sha256:" + "0" * 64
        change(other)
        subject = {"from": placed, "to": {"id": placed["id"], "revision_id": other["revision_id"]}}
        return views.run_view(request("bar_counterparts", subject), [*world, other], caller=self.operator)["answer"]

    def test_bar_counterparts_join_two_takes_through_their_chart(self):
        placed = self.pin("archive.claim/meter_layers", "world-fixture-meter-placed")
        written = self.pin("archive.claim/meter_layers", "world-fixture-meter-written")
        answer = self.answer(request("bar_counterparts", {"from": placed, "to": placed}))
        self.assertEqual(answer["parameters"], {"from_layer": 0, "to_layer": 0})
        same = answer["answer"]
        self.assertEqual((same["chart"], same["precision"]), (written, "approximate"))
        self.assertTrue(same["bars"])
        self.assertTrue(all(b["from"] == b["to"] and b["basis"] == "same_count" for b in same["bars"]))

        def machine(record):
            record["payload"]["alignment"] = {"method": "a-tool", "max_error_samples": 40}
            for bar in record["payload"]["layers"][0]["bars"]:
                bar["start_sample"] += 100
                bar["end_sample"] += 100
        moved = self.takes(machine)
        self.assertEqual((moved["from"]["precision"], moved["to"]["precision"], moved["precision"]),
                         ("approximate", "rough", "rough"))
        self.assertEqual(moved["to"]["alignment"]["max_error_samples"], 40)
        self.assertEqual([b["to"]["start_sample"] - b["from"]["start_sample"] for b in moved["bars"]],
                         [100] * len(moved["bars"]))

    def test_bar_counterparts_say_why_there_are_none(self):
        def revised(record):
            next(r for r in record["refs"] if r["role"] == "meter")["revision_id"] = "sha256:" + "1" * 64

        def unplaced(record):
            record["refs"] = [r for r in record["refs"] if r["role"] != "meter"]
        for change, why in ((revised, "different revisions"), (unplaced, "places no chart")):
            with self.subTest(why):
                answer = self.takes(change)
                self.assertEqual((answer["bars"], answer["chart"], answer["precision"]), ([], None, None))
                self.assertIn(why, answer["why"])
        placed = self.pin("archive.claim/meter_layers", "world-fixture-meter-placed")
        written = self.pin("archive.claim/meter_layers", "world-fixture-meter-written")
        for body in (request("bar_counterparts", {"from": placed, "to": written}),
                     request("bar_counterparts", {"from": placed, "to": placed}, to_layer=9),
                     request("bar_counterparts", {"from": placed})):
            with self.assertRaises(views.ViewError) as raised:
                self.answer(body)
            self.assertEqual(raised.exception.code, "view_request_invalid")

    def test_the_readme_query_finds_a_recordings_placed_meters(self):
        text = (ROOT / "world/README.md").read_text(encoding="utf-8")
        block = text[text.index("## Named views"):text.index("## Install")].split("```sparql\n")[1].split("```")[0]
        placed = self.record("archive.claim/meter_layers", "world-fixture-meter-placed")
        chart = self.record("archive.claim/meter_layers", "world-fixture-meter-written")
        source = next(r["id"] for r in placed["refs"] if r["role"] == "source")
        found = query(self.projection, block.replace("{archive}", self.archive).replace("{recording}", source))
        rows = [(r["id"]["value"], r["meter"]["value"], r["chart"]["value"])
                for r in found.data["results"]["bindings"]]
        mine = [row for row in rows if row[0] == placed["object_id"]]
        self.assertEqual(len(mine), 1, rows)
        self.assertTrue(mine[0][1].endswith(placed["revision_id"].split(":")[1]))
        self.assertTrue(mine[0][2].endswith(chart["revision_id"].split(":")[1]))

    def test_a_works_lyric_documents_are_a_named_view(self):
        sheet = self.record("archive.claim/lead_sheet", "fixture-lead-sheet-v2")
        work = next(ref["id"] for ref in sheet["refs"] if ref["role"] == "work")
        lyrics = object_id(self.archive, "archive.core/artifact", "fixture-lyrics")
        found = self.answer(request("lyric_documents", {"work": work}))["answer"]["documents"]
        self.assertIn(lyrics, [entry["document"]["id"] for entry in found])

    def test_the_tune_takes_the_selected_notes(self):
        spans = self.pin("archive.claim/melody_spans", "world-fixture-melody-spans")
        notes = self.record("archive.claim/notes", "world-fixture-notes")
        answer = self.answer(request("tune", {"melody_spans": spans}))["answer"]
        self.assertEqual([(n["onset_sample"], n["from"]) for n in answer["notes"]],
                         [(0, notes["revision_id"]), (1000, notes["revision_id"])])
        self.assertEqual(answer["handoffs"], [])
        self.assertEqual(answer["left_out"], [])          # the operator, a person, chose every span

    def test_written_rhythm_writes_sounded_notes_on_the_beats(self):
        bass = self.pin("archive.claim/notes", "world-w-notes-bass")
        meter = self.pin("archive.claim/meter_layers", "world-fixture-meter-placed")
        written = self.answer(request("written_rhythm", {"notes": bass}, meter=meter))["answer"]
        # Two 4/4 bars of 2000 samples: a beat is 500. Each note is written
        # on its beat, keeping its written accent; none sounds briefly enough
        # to be staccato; the long silence after the second, with no lyrics,
        # is a breath, and the note before it ends on its nearest eighth.
        self.assertEqual([(w["kind"], w["duration"], w.get("articulation"), w.get("boundary"))
                          for w in written["written"]],
                         [("chord", {"count": 1, "unit": 4}, ["accent"], None),
                          ("chord", {"count": 1, "unit": 4}, [], None),
                          ("rest", {"count": 1, "unit": 1}, None, "breath"),
                          ("chord", {"count": 1, "unit": 4}, [], None)])
        self.assertEqual(written["rule"]["version"], "2")
        lyrics = self.pin("archive.claim/timed_lyrics", "world-fixture-timed-lyrics")
        sung = self.answer(request("written_rhythm", {"notes": bass}, meter=meter, lyrics=[lyrics]))["answer"]
        self.assertEqual(sung["written"][2]["boundary"], "line_end")     # the lyric's first line ends there
        self.assertEqual([w.get("lyric") for w in sung["written"]],      # each word on a note
                         [{"line": 1, "word": 1}, {"line": 1, "word": 2}, None, None])
        nothing = self.answer(request("written_rhythm", {"notes": bass}))["answer"]
        self.assertEqual((nothing["written"], nothing["left_out"]), ([], 3))
        self.assertIn("no meter", nothing["why"])

    def test_written_rhythm_version_3_answers_beside_version_2(self):
        # A reader compares the rules by asking both versions the same question.
        bass = self.pin("archive.claim/notes", "world-w-notes-bass")
        meter = self.pin("archive.claim/meter_layers", "world-fixture-meter-placed")
        two = self.answer(request("written_rhythm", {"notes": bass}, meter=meter))["answer"]
        three = self.answer(dict(request("written_rhythm", {"notes": bass}, meter=meter), version="3"))["answer"]
        self.assertEqual((two["rule"]["version"], three["rule"]["version"]), ("2", "3"))
        self.assertIn("measured", three["rule"])
        # Notes on the beats are written the same by both.
        self.assertEqual([(w["kind"], w["position"]) for w in three["written"]],
                         [(w["kind"], w["position"]) for w in two["written"]])

    def test_the_bass_line_is_a_line_of_its_own(self):
        bass = self.record("archive.claim/notes", "world-w-notes-bass")
        other = self.record("archive.claim/notes", "world-fixture-notes")      # a part named bass, not marked
        recording = object_id(self.archive, "archive.core/artifact", "fixture-recording")
        meter = self.pin("archive.claim/meter_layers", "world-fixture-meter-placed")
        lines = self.answer(request("bass_line", {"source": recording}, meter=meter))["answer"]["lines"]
        claims = {line["claim"]: line for line in lines}
        self.assertIn(bass["revision_id"], claims)
        self.assertNotIn(other["revision_id"], claims)
        self.assertEqual(claims[bass["revision_id"]]["clef"], "bass")
        self.assertNotIn("clef_basis", claims[bass["revision_id"]])         # a bass staff, never suggested
        self.assertEqual(claims[bass["revision_id"]]["rule"]["version"], record_views.RHYTHM)
        self.assertEqual(len(claims[bass["revision_id"]]["written"]), 4)

    def test_written_rhythm_switches_by_line_and_reader_and_spare_a_persons_notes(self):
        bass = self.record("archive.claim/notes", "world-w-notes-bass")
        pin = {"id": bass["object_id"], "revision_id": bass["revision_id"]}
        meter = self.pin("archive.claim/meter_layers", "world-fixture-meter-placed")
        written = self.answer(request("written_rhythm", {"notes": pin}, meter=meter))["answer"]
        self.assertEqual(written["rule"]["switches"], {"fill_syllables": False, "fold_octaves": False})
        folding = self.answer(request("written_rhythm", {"notes": pin}, meter=meter, fold_octaves=True))
        self.assertTrue(folding["answer"]["rule"]["switches"]["fold_octaves"])
        self.assertEqual(folding["parameters"]["fold_octaves"], True)
        with self.assertRaises(views.ViewError):
            self.answer(request("written_rhythm", {"notes": pin}, meter=meter, fold_octaves="yes"))
        # The operator asserted it: a person's notes, which nothing folds or fills.
        self.assertEqual(bass["agent"], self.operator)
        world = view_records.records(self.projection)
        projected = next(r for r in world if r.get("revision_id") == bass["revision_id"])
        self.assertFalse(record_views._machine(world, projected))
        self.assertTrue(record_views._machine(world, {**projected, "agent": "pkg:pypi/a-tool@1"}))
        lines = self.answer(request("bass_line", {"source": object_id(self.archive, "archive.core/artifact",
                                                                      "fixture-recording")}, meter=meter))
        line = next(l for l in lines["answer"]["lines"] if l["claim"] == bass["revision_id"])
        self.assertEqual(line["rule"]["switches"], {"fill_syllables": False, "fold_octaves": False})

    def test_may_publish_answers_on_the_day_asked(self):
        v1 = self.pin("archive.transition/publication_approval", "world-publication")
        answer = self.answer(request("may_publish", {"approval": v1}, on="2026-10-19"))["answer"]
        self.assertFalse(answer["may_publish"])
        self.assertTrue(any("version 1" in line for line in answer["blockers"]), answer["blockers"])
        held = self.pin("archive.transition/publication_approval", "world-publication-held")
        answer = self.answer(request("may_publish", {"approval": held}, on="2026-10-19"))["answer"]
        self.assertEqual((answer["class"], answer["may_publish"]), ("open", False))
        self.assertTrue(any("hold_back" in line for line in answer["blockers"]))
        with self.assertRaises(views.ViewError):
            self.answer(request("may_publish", {"approval": self.pin("archive.claim/notes", "world-w-notes-bass")}))

    def test_a_version_2_withdrawal_takes_back_a_version_2_approval(self):
        circle = {"destination": "world-circle-2", "members": [self.guest]}
        answer = self.answer(request("readable_set", {"circle": circle}, on="2026-10-19"))["answer"]
        self.assertEqual(answer["revisions"], [])
        # Anchor: the same lead sheet is readable through the version 1 approval to the first circle.
        first = {"destination": "world-circle", "members": [self.guest]}
        sheet = self.record("archive.claim/lead_sheet", "world-fixture-lead-sheet")
        self.assertIn(sheet["revision_id"],
                      self.answer(request("readable_set", {"circle": first}, on="2026-10-19"))["answer"]["revisions"])

    def test_track_credits_say_why(self):
        recording = object_id(self.archive, "archive.core/entity", "fixture-recording")
        release_credit = self.record("archive.claim/contribution", "fixture-contribution-release")
        credits = self.answer(request("track_credits", {"recording": recording}))["answer"]["credits"]
        by_claim = {c["claim"]: c for c in credits}
        self.assertEqual(by_claim[release_credit["revision_id"]]["via"], "release")
        self.assertIn("tracklist", by_claim[release_credit["revision_id"]]["why"])

    def test_a_subject_world_does_not_hold_or_of_another_kind(self):
        missing = {"id": self.guest, "revision_id": "sha256:" + "0" * 64}
        form = self.pin("archive.claim/form", "world-fixture-form")
        for body, code in ((request("tune", {"melody_spans": missing}), "view_subject_not_found"),
                           (request("tune", {"melody_spans": form}), "view_request_invalid"),
                           (request("track_credits", {"recording": "urn:uuid:00000000-0000-4000-8000-00000000f00d"}),
                            "view_subject_not_found"),
                           (request("reach", {"object": self.guest}, on="19 October"), "view_request_invalid")):
            with self.subTest(view=body["view"]), self.assertRaises(views.ViewError) as raised:
                self.answer(body)
            self.assertEqual(raised.exception.code, code)


class KeySpelling(unittest.TestCase):
    """ADR 0080's spelling served by the chord views (D11.4)."""

    F_MAJOR = {"bass": 5, "tones": [0, 9]}
    C_MAJOR_KEY = {"collection": [0, 2, 4, 5, 7, 9, 11], "tonic": 0, "mode": "major"}

    def names(self, **parameters):
        answer = views.run_view(request("chord_names", {"readings": [self.F_MAJOR]}, **parameters), [])
        return answer["answer"], answer["parameters"]

    def test_the_default_is_unchanged_and_repeated(self):
        answer, parameters = self.names()
        self.assertEqual(parameters, {"transpose": 0, "key": None})
        self.assertEqual(answer["spelling"], "default")
        self.assertEqual(answer["names"][0]["resolutions"][0]["names"][0]["symbol"], "F")

    def test_a_transposed_key_spells_the_moved_chord(self):
        # F up a semitone is F#/Gb: C major moved up is Db major, which names it Gb.
        answer, _ = self.names(transpose=1, key=self.C_MAJOR_KEY)
        self.assertEqual(answer["spelling"], "key")
        self.assertEqual(answer["names"][0]["resolutions"][0]["names"][0]["symbol"], "Gb")
        default, _ = self.names(transpose=1)
        self.assertEqual(default["names"][0]["resolutions"][0]["names"][0]["symbol"], "F#")

    def test_a_key_without_a_collection_spells_by_default(self):
        answer, _ = self.names(key={"no_key": True})
        self.assertEqual(answer["spelling"], "default")

    def test_a_malformed_key_is_refused(self):
        with self.assertRaises(views.ViewError) as raised:
            self.names(key={"collection": [0, 4], "tonic": 2})
        self.assertEqual(raised.exception.code, "view_request_invalid")


class CurrentKey(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.export = drafted_export()
        cls.projection = build_projection(cls.export)
        archive = cls.export["archive_id"]
        cls.operator = next(ref["id"] for r in cls.export["records"] for ref in r["refs"] if ref["role"] == "appoints")
        recording = [r for r in cls.export["records"]
                     if r["object_id"] == object_id(archive, "archive.core/artifact", "fixture-recording")][0]
        cls.source = {"id": recording["object_id"], "revision_id": recording["revision_id"]}
        regions = [r for r in cls.export["records"]
                   if r["object_id"] == object_id(archive, "archive.claim/key_regions", "world-fixture-key-regions")][0]
        cls.regions = {"id": regions["object_id"], "revision_id": regions["revision_id"]}

        # The machine's chords alone: a person with no claims, and its method first.
        cls.guest = object_id(archive, "archive.core/entity", "fixture-guest")
        by_revision = {r["revision_id"]: r for r in cls.export["records"]}
        chords = [r for r in cls.export["records"]
                  if r["object_id"] == object_id(archive, "archive.claim/chord_stacks", "fixture-chords")][0]
        [run] = [by_revision[ref["revision_id"]] for ref in chords["refs"] if ref["role"] == "run"]
        cls.method = run["payload"]["method"]["id"]

    def current(self, **parameters):
        body = request("chords_current", {"source": self.source}, person=self.guest, machine_order=[self.method],
                       **parameters)
        return view_records.answer(self.projection, body, caller=self.operator)

    def test_a_key_claim_spells_each_stretch_by_its_region(self):
        result = self.current(key={"claim": self.regions})
        self.assertEqual(result["parameters"]["key"], {"claim": self.regions})
        spelled = [s for s in result["answer"]["segments"] if "stack" in s]
        self.assertTrue(spelled)
        # Region 0 (0 to 2000) is C major; region 1 asserts no key.
        self.assertEqual([(s["start_sample"], s["end_sample"], s["spelling"]) for s in spelled],
                         [(0, 1000, "key"), (3000, 4000, "default")])

    def test_a_stretch_is_cut_where_the_key_may_change(self):
        d_flat = {"collection": [0, 1, 3, 5, 6, 8, 10], "tonic": 1, "mode": "major"}
        key_at = lambda sample: d_flat if sample < 2000 else None  # noqa: E731
        stretch = {"start_sample": 0, "end_sample": 4000, "chosen": {"claim": "c"},
                   "stack": {"bass": 6, "tones": [1, 10]}}
        cut = views._spell_segments([stretch], key_at, [0, 2000, 4000], 0)
        self.assertEqual([(s["start_sample"], s["end_sample"], s["spelling"]) for s in cut],
                         [(0, 2000, "key"), (2000, 4000, "default")])
        self.assertEqual([s["names"][0]["names"][0]["symbol"] for s in cut], ["Gb", "F#"])
        # C major moved up a semitone is Db major, which names the class Gb;
        # in C major itself it is F#.
        c_major = lambda sample: KeySpelling.C_MAJOR_KEY  # noqa: E731
        self.assertEqual(views._spell_segments([stretch], c_major, [], 0)[0]["names"][0]["names"][0]["symbol"], "F#")
        self.assertEqual(views._spell_segments([stretch], c_major, [], 1)[0]["names"][0]["names"][0]["symbol"], "Gb")
        self.assertNotIn("spelling", json.dumps(self.current()["answer"]))

    def test_a_key_claim_about_another_recording_is_refused(self):
        with self.assertRaises(views.ViewError):
            self.current(key={"claim": {"id": self.source["id"], "revision_id": self.source["revision_id"]}})


class Command(unittest.TestCase):
    def test_world_view_lists_and_answers(self):
        export = drafted_export()
        operator = next(ref["id"] for r in export["records"] for ref in r["refs"] if ref["role"] == "appoints")
        form = [r for r in export["records"]
                if r["object_id"] == object_id(export["archive_id"], "archive.claim/form", "world-w-form-segno")][0]
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "archive").mkdir()
            (tmp / "export.json").write_text(json.dumps(export))
            rebuild_store(tmp / "archive", tmp / "store", export_file=tmp / "export.json")
            world = [sys.executable, str(ROOT / "world/world.py"), "view"]
            listed = subprocess.run(world + ["--list"], capture_output=True, text=True)
            self.assertEqual(listed.returncode, 0, listed.stderr)
            self.assertEqual({(v["view"], v["version"]) for v in json.loads(listed.stdout)["views"]}, set(views.VIEWS))
            (tmp / "request.json").write_text(json.dumps(request(
                "played_sections", {"form": {"id": form["object_id"], "revision_id": form["revision_id"]}})))
            answered = subprocess.run(world + ["--store", str(tmp / "store"), "--request-file", str(tmp / "request.json"),
                                               "--caller", operator], capture_output=True, text=True)
            self.assertEqual(answered.returncode, 0, answered.stderr)
            result = json.loads(answered.stdout)["result"]
            self.assertEqual(len(result["answer"]["played"]), 10)
            (tmp / "unknown.json").write_text(json.dumps(request("tempo", {})))
            refused = subprocess.run(world + ["--store", str(tmp / "store"), "--request-file", str(tmp / "unknown.json")],
                                     capture_output=True, text=True)
            self.assertEqual(refused.returncode, 4)
            self.assertEqual(json.loads(refused.stderr)["code"], "view_unknown")


if __name__ == "__main__":
    unittest.main()
