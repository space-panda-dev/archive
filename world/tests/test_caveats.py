"""What does not add up in a claim World still shows (ADR 0145): a check run
strictly refuses it, one run noting keeps a caveat, and the named views read
it and say so. Every example is synthetic (INV-23). That the projection keeps
each broken claim's graph is in the three test_door_agreement modules.

Run from the repository root: python3 -m unittest world.tests.test_caveats.
"""

import copy
import re
import unittest
from pathlib import Path

from fixture.build import object_id
from world import caveats, views
from world.caveats import noting
from world.form import (FormError, bar_order, check_form_v2, check_form_v3, check_meter_layers_v3, folded_chart,
                        form_order)
from world.harmony import HarmonyError, reading_names
from world.notes import beat_grid
from world.tests.plan0010 import drafted_export
from world.tests.test_form import FORM_REF, form_claim, sig, song, untimed_meter
from world.tests.test_form_v2 import jazz
from world.tests.test_record_views import RecordViews, request
from world.view_requests import ViewError
from world.world import build_projection


def noted(check, *args, **kwargs):
    with noting() as found:
        check(*args, **kwargs)
    return [(c["rule"], c["at"], c.get("withholds")) for c in found]


class Caveats(unittest.TestCase):
    def test_endings_that_leave_a_pass_without_one(self):
        form = jazz()
        form["payload"]["repeats"][0]["endings"][0]["passes"] = ["last"]
        with self.assertRaises(FormError):
            check_form_v2(form)
        self.assertEqual(noted(check_form_v2, form), [("repeats", "/repeats/0/endings", "played_order")])
        with self.assertRaises(FormError):  # noting or not, no order is guessed
            form_order(form["payload"])

    def test_a_check_goes_on_past_the_first(self):
        form = jazz(jumps=[{"after": 5, "kind": "da_capo", "then": "fine", "fine": 99}])
        form["payload"]["repeats"][0]["endings"][0]["passes"] = ["last"]
        self.assertEqual([rule for rule, *_ in noted(check_form_v2, form)], ["repeats", "jump"])

    def test_words_no_reader_can_follow_are_a_remark_and_no_error(self):
        form = jazz(jumps=[{"after": 5, "kind": "back to the top", "then": "on cue"}])
        check_form_v3(form)
        self.assertEqual(noted(check_form_v3, form), [("jump_words", "/jumps/0", "played_order")])

    def test_a_pinned_claims_faults_are_its_own(self):
        form = song()
        form["payload"]["jumps"] = [{"after": 99, "kind": "da_capo", "then": "end"}]
        meter = untimed_meter([sig(4, 4, section=0), sig(4, 4, grouping=[3, 2], section=1)], ("form", FORM_REF))
        with self.assertRaises(HarmonyError):
            check_meter_layers_v3(meter, form_claim=form)
        self.assertEqual(noted(check_meter_layers_v3, meter, form_claim=form),
                         [("grouping", "/layers/0/bars/1/grouping", None)])

    def test_what_is_no_musical_rule_still_raises(self):
        with noting() as found, self.assertRaises(ValueError):
            check_form_v2(form_claim([]))
        self.assertEqual(found, [])

    def test_every_rule_is_used_and_every_use_is_a_rule(self):
        root = Path(caveats.__file__).parent
        used = {name for file in ("documents", "form", "harmony", "lead_sheets", "notes", "tonality")
                for name in re.findall(r'(?:judged|remark)\("(\w+)"', (root / f"{file}.py").read_text())}
        self.assertEqual(used, set(caveats.RULES))


class Reading(unittest.TestCase):
    """What World works out from such a claim."""

    def test_a_bar_or_span_of_no_section_is_never_dropped_or_folded(self):
        form = jazz()["payload"]
        with self.assertRaisesRegex(FormError, "section the form does not have"):
            bar_order({"bars": [sig(4, 4, section=0), sig(4, 4, section=99)]}, form)
        claim = {"payload": {"spans": [{"start_sample": 0, "end_sample": 100, "section": 99}],
                             "alignment": {"method": "manual", "precision": "exact"}}, "refs": [{"role": "form"}]}
        [item] = folded_chart(form, claim, lambda start, end: [])["chart"]
        self.assertEqual((item["section"], item["written_out"]), (99, "unmapped"))

    def grid(self, **bar):
        beats, _, _ = beat_grid({"layers": [{"bars": [
            {"start_sample": 0, "end_sample": 400, "numerator": 4, "denominator": 4, **bar}]}]})
        return [beat.sample for beat in beats]

    def test_a_bar_whose_beats_or_groups_do_not_fit_is_read_without_them(self):
        even = [0, 100, 200, 300]
        self.assertEqual(self.grid(), even)
        self.assertEqual(self.grid(beats=[0, 90, 200, 310]), [0, 90, 200, 310])
        for bad in ({"grouping": [3, 2]}, {"beats": [0, 90, 200]}, {"beats": [0, 200, 90, 310]},
                    {"beats": [0, 90, 200, 400]}, {"grouping": [3, 2], "beats": [0, 200]}):
            with self.subTest(bad):
                self.assertEqual(self.grid(**bad), even)

    def test_a_chord_is_named_by_its_tones_when_its_voicing_disagrees(self):
        chord = {"bass": 0, "tones": [4, 7]}
        self.assertEqual(reading_names({**chord, "voicing": [61, 64]}), reading_names(chord))
        asked = {"view": "archive.view/chord_names", "version": "1",
                 "subject": {"readings": [{**chord, "voicing": [61, 64]}]}}
        self.assertEqual(views.run_view(asked, [])["answer"]["names"][0]["resolutions"][0]["names"][0]["symbol"], "C")


class Views(RecordViews):
    """Views of a form that cannot be followed, from a real projection."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.export = copy.deepcopy(drafted_export())
        named = object_id(cls.archive, "archive.claim/form", "fixture-form-open")
        [cls.form] = [r for r in cls.export["records"] if r["object_id"] == named]
        cls.form["payload"]["repeats"][0]["endings"][0]["passes"] = ["last"]
        cls.projection = build_projection(cls.export)

    def test_the_order_is_withheld_with_the_reason(self):
        pin = {"id": self.form["object_id"], "revision_id": self.form["revision_id"]}
        with self.assertRaisesRegex(ViewError, "order played cannot be worked out.*ending"):
            self.answer({**request("played_sections", {"form": pin}), "version": "2"})

    def test_the_folded_chart_folds_nothing_and_says_why(self):
        spans = self.pin("archive.claim/form_spans", "fixture-form-spans-passes")
        answer = self.answer(request("folded_chart", {"form_spans": spans}))
        self.assertNotIn("repeat", [item["kind"] for item in answer["answer"]["chart"]])
        [caveat] = answer["caveats"][self.form["revision_id"]]
        self.assertEqual((caveat["rule"], caveat["withholds"]), ("repeats", "played_order"))


def load_tests(loader, tests, pattern):
    """`Views` borrows RecordViews' helpers, not its tests."""
    suite = unittest.TestSuite(loader.loadTestsFromTestCase(case) for case in (Caveats, Reading))
    suite.addTest(Views("test_the_order_is_withheld_with_the_reason"))
    suite.addTest(Views("test_the_folded_chart_folds_nothing_and_says_why"))
    return suite
