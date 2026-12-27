"""Specification 0.0.10's claims in World (projection 6, revision 6).

The records are world/tests/plan0010.py's drafts of the fixture plan and of
World's 0.0.10 plan, so their identities, pins, and citations are the ones
fixture/build.py would propose; World re-checks each by its own module before
it projects it. The catalogs, not a list here, say which contracts are new.
"""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pyoxigraph import Literal, NamedNode

from world import contract_graphs, conformance, view_records, views
from world.tests.plan0010 import ROOT, SPEC, drafted_export
from world.tests.test_world import fake_archive
from world.world import (PROJECTION_VERSION, ProjectionError, _read_current, build_projection, nquads,
                         rebuild_store, refresh_store, unread_claims)

ARCH = "urn:uuid:3e8b29f8-70c9-403e-bb4c-2280d59eca7f#"
RDF = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
RDFS = "http://www.w3.org/2000/01/rdf-schema#"
SKOS = "http://www.w3.org/2004/02/skos/core#"


def catalog(version):
    return {(c["id"], c["version"]) for c in
            json.loads((ROOT / "spec" / version / "contracts.json").read_text())["contracts"]}


NEW = catalog("0.0.11") - catalog("0.0.9") | catalog(SPEC) - catalog("0.0.12")


def cites(record):
    return contract_graphs.contract_of(record)


class Projected(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.export = drafted_export()
        cls.projection = build_projection(cls.export)
        cls.store = cls.projection.store
        cls.new = [r for r in cls.export["records"] if cites(r) in NEW]

    def graph(self, record):
        return NamedNode(self.projection.archive_id + "#revision=" + record["revision_id"])

    def quads(self, record, subject=None, predicate=None):
        return list(self.store.quads_for_pattern(subject, None if predicate is None else NamedNode(predicate),
                                                 None, self.graph(record)))

    def named(self, name):
        from fixture.build import object_id
        found = [r for r in self.export["records"]
                 if r["object_id"] == object_id(self.export["archive_id"], name[0], name[1])]
        self.assertEqual(len(found), 1, name)
        return found[0]

    def test_every_new_contract_is_rechecked_and_cited(self):
        # Enumerate the catalogs: a contract a release adds is never
        # projected without its module's re-check.
        self.assertTrue(NEW)
        self.assertEqual(set(contract_graphs.RECHECKS), NEW)
        self.assertEqual({cites(r) for r in self.new}, NEW)

    def test_the_projection_conforms_and_every_declared_term_appears(self):
        report = conformance.check_store(self.store, self.projection.archive_id, PROJECTION_VERSION)
        self.assertEqual(report.problems, [])
        missing = set()
        for kind, (predicates, classes) in conformance.declared(PROJECTION_VERSION).items():
            missing |= {p for p in predicates - report.predicates.get(kind, set())}
        # Only the destroy roles the fixture cannot hold, and the reason of a
        # claim World cannot read (test_conformance).
        self.assertEqual(missing, {ARCH + "dependent_destroy", ARCH + "dependent_source_gone",
                                   ARCH + "external_survivor", ARCH + "unread"})

    def test_each_new_claim_projects_in_its_own_graph(self):
        for record in self.new:
            with self.subTest(contract=cites(record)):
                quads = self.quads(record)
                self.assertTrue(quads)
                typed = self.quads(record, self.graph(record), RDF + "type")
                if cites(record) in contract_graphs.SECOND_VERSIONS:
                    self.assertEqual(typed, [])
                else:
                    self.assertEqual([q.object for q in typed], [NamedNode(ARCH + "Claim")])

    def test_notes_by_track_and_their_groove(self):
        track = self.named(("archive.claim/notes", "fixture-notes-track"))
        said = {q.predicate.value.removeprefix(ARCH): q.object.value for q in self.quads(track, self.graph(track))}
        self.assertEqual((said["instrument_track"], said["played_by"]), ("piano", "clavinet"))
        muted = NamedNode(self.graph(track).value + ":note=1")
        self.assertEqual([q.object for q in self.quads(track, muted, ARCH + "muted")], [Literal(True)])
        self.assertEqual(self.quads(track, muted, ARCH + "midi_pitch"), [])
        groove = self.named(("archive.claim/groove", "fixture-groove"))
        [notes] = self.quads(groove, self.graph(groove), ARCH + "groove_notes")
        self.assertEqual(notes.object, self.graph(track))

    def test_the_musical_rules_door_leaves_out_are_checked_here(self):
        lookups = contract_graphs.Lookups({r["revision_id"]: r for r in self.export["records"]},
                                          lambda _: None, lambda: None)
        track, groove = ("archive.claim/notes", "fixture-notes-track"), ("archive.claim/groove", "fixture-groove")
        for name, change, rule in (
                (track, lambda p: p.update(track="kazoo"), "track"),
                (track, lambda p: p["notes"][0].update(pitch=200), "pitch"),
                (track, lambda p: p["notes"][1].pop("muted"), "pitch"),
                (track, lambda p: p["notes"].reverse(), "order"),
                (groove, lambda p: p.update(start_bar=9), "groove_bars"),
                (groove, lambda p: p.update(select="loudest"), "select")):
            record = copy.deepcopy(self.named(name))
            self.assertEqual(contract_graphs.recheck(record, cites(record), lookups), [])
            change(record["payload"])
            with self.subTest(name, rule=rule):
                self.assertEqual({c["rule"] for c in contract_graphs.recheck(record, cites(record), lookups)}, {rule})

    def test_an_index_names_the_node_it_counts(self):
        form = self.named(("archive.claim/form", "world-w-form-segno"))
        repeat = NamedNode(self.graph(form).value + ":repeat=0")
        [first] = self.quads(form, repeat, ARCH + "first_section")
        self.assertEqual(first.object, NamedNode(self.graph(form).value + ":section=1"))
        self.assertEqual([q.object for q in self.quads(form, first.object, RDFS + "label")], [Literal("A")])
        placed = self.named(("archive.claim/meter_layers", "world-fixture-meter-placed"))
        written = self.named(("archive.claim/meter_layers", "world-fixture-meter-written"))
        bar = NamedNode(self.graph(placed).value + ":layer=0:bar=1")
        [source] = self.quads(placed, bar, ARCH + "placed_from")
        self.assertEqual(source.object, NamedNode(self.graph(written).value + ":layer=0:bar=1"))
        # The node it names is the written bar, in the written meter's graph.
        self.assertTrue(self.quads(written, source.object, ARCH + "numerator"))

    def test_a_rights_statement_is_a_concept_of_the_rights_scheme(self):
        rights = self.named(("archive.claim/rights", "world-fixture-rights"))
        [statement] = self.quads(rights, self.graph(rights), ARCH + "rights_statement")
        self.assertEqual(statement.object, NamedNode(ARCH + "rights-InC"))
        domain = self.projection.domain_graph
        match = list(self.store.quads_for_pattern(statement.object, NamedNode(SKOS + "exactMatch"), None, domain))
        self.assertEqual([q.object for q in match], [NamedNode("http://rightsstatements.org/vocab/InC/1.0/")])
        licence = NamedNode(ARCH + "rights-personal-use-licence")
        self.assertTrue(list(self.store.quads_for_pattern(licence, NamedNode(SKOS + "inScheme"), None, domain)))
        self.assertFalse(list(self.store.quads_for_pattern(licence, NamedNode(SKOS + "exactMatch"), None, domain)))

    def test_ordered_values_keep_their_order(self):
        key = self.named(("archive.claim/key_sequence", "world-fixture-key-sequence"))
        reading = NamedNode(self.graph(key).value + ":region=0:reading=0")
        self.assertEqual([q.object for q in self.quads(key, reading, ARCH + "spelling")], [Literal("C D E F G A B")])
        meter = self.named(("archive.claim/meter_layers", "world-fixture-meter-written"))
        bar = NamedNode(self.graph(meter).value + ":layer=0:bar=4")
        self.assertEqual([q.object for q in self.quads(meter, bar, ARCH + "grouping")], [Literal("3+3")])

    def test_records_read_back_as_committed(self):
        read = {r["revision_id"]: r for r in view_records.records(self.projection)}
        self.assertEqual(set(read), {r["revision_id"] for r in self.export["records"]})
        for record in self.export["records"]:
            got = read[record["revision_id"]]
            self.assertEqual((got["refs"], got["supersedes"], got["payload"], got["agent"], got["shape"]),
                             (record["refs"], record.get("supersedes", []), record["payload"], record["agent"],
                              record["shape"]), record["revision_id"])


class Refused(unittest.TestCase):
    """A claim World's module refuses is never projected in part. A reading of
    music is set aside, saying why (ADR 0142); any other claim fails the
    projection, naming why."""

    def setUp(self):
        self.export = drafted_export()

    def mutate(self, name, change):
        from fixture.build import object_id
        target = object_id(self.export["archive_id"], name[0], name[1])
        [record] = [r for r in self.export["records"] if r["object_id"] == target]
        change(record)
        return record

    def assertRefused(self, pattern):
        with self.assertRaisesRegex(ProjectionError, pattern):
            build_projection(self.export)

    def assertUnread(self, record, pattern):
        projection = build_projection(self.export)
        [found] = [r for r in view_records.records(projection) if "unread" in r]
        self.assertEqual(found["revision_id"], record["revision_id"])
        self.assertRegex(found["unread"], pattern)
        graph = NamedNode(projection.archive_id + "#revision=" + record["revision_id"])
        self.assertFalse(list(projection.store.quads_for_pattern(None, None, None, graph)))
        self.assertEqual(unread_claims(projection), 1)
        return projection

    def assertShown(self, record, caveats):
        """Shown as written, in a graph that keeps every shape."""
        projection = build_projection(self.export)
        self.assertEqual(unread_claims(projection), 0)
        [found] = [r for r in view_records.records(projection) if r["revision_id"] == record["revision_id"]]
        self.assertEqual([(c["rule"], c["at"], c.get("withholds")) for c in found["caveats"]], caveats)
        self.assertEqual(found["payload"], record["payload"])
        graph = NamedNode(projection.archive_id + "#revision=" + record["revision_id"])
        self.assertTrue(list(projection.store.quads_for_pattern(None, None, None, graph)))
        self.assertEqual(conformance.check_store(projection.store, projection.archive_id, PROJECTION_VERSION).problems, [])
        return projection

    def test_what_points_at_nothing_in_the_claim_it_pins_is_shown_with_no_edge(self):
        key, meter = ("archive.claim/key_sequence", "world-fixture-key-sequence"), \
            ("archive.claim/meter_layers", "world-fixture-meter-written")
        placed = ("archive.claim/meter_layers", "world-fixture-meter-placed")
        for name, change, at, node, term in (
                (key, lambda p: p["regions"][1].update(last=99), "/regions/1/last", ":region=1", "last_position"),
                (("archive.claim/form_spans", "world-fixture-form-spans"), lambda p: p["spans"][0].update(section=99),
                 "/spans/0/section", ":span=0", "form_section"),
                (meter, lambda p: p["layers"][0]["bars"][-1].update(section=99),
                 "/layers/0/bars/{last}/section", ":layer=0:bar={last}", "form_section"),
                (placed, lambda p: p["layers"][0]["bars"][1].update(placed={"layer": 0, "bar": 99}),
                 "/layers/0/bars/1/placed", ":layer=0:bar=1", "placed_from")):
            self.setUp()
            before = self.edges(build_projection(self.export), self.mutate(name, lambda r: None), node, term)
            record = self.mutate(name, lambda r: change(r["payload"]))
            with self.subTest(at):
                self.assertTrue(before)
                last = len(record["payload"].get("layers", [{}])[0].get("bars", [])) - 1
                projection = self.assertShown(record, [("anchor", at.format(last=last), "anchor")])
                self.assertEqual(self.edges(projection, record, node, term), [])

    def edges(self, projection, record, node, term):
        last = len(record["payload"].get("layers", [{}])[0].get("bars", [])) - 1
        subject = NamedNode(projection.archive_id + "#revision=" + record["revision_id"] + node.format(last=last))
        return list(projection.store.quads_for_pattern(subject, NamedNode(ARCH + term), None))

    def test_words_and_a_tune_with_no_note_there_are_shown(self):
        def carried(record):
            record["payload"]["lines"][0]["words"][0]["syllables"][0]["carried_by"]["onsets"] = [1]
        lyrics = next(r for r in self.export["records"] if cites(r) == ("archive.claim/timed_lyrics", "1")
                      and "carried_by" in json.dumps(r["payload"]))
        carried(lyrics)
        self.assertShown(lyrics, [("word_placement", "/lines/0/words/0/syllables/0/carried_by/onsets/0",
                                   "word_placement")])
        self.setUp()
        spans = self.mutate(("archive.claim/melody_spans", "world-fixture-melody-spans"), lambda r: None)
        notes = next(r for r in self.export["records"] if r["revision_id"] == spans["payload"]["spans"][0]["notes"])
        notes["payload"]["range"] = {"start_sample": 0, "end_sample": spans["payload"]["spans"][0]["end_sample"] - 1}
        self.assertShown(spans, [("unread_notes", "/spans/0", "notes")])

    def test_the_unmutated_drafts_project(self):
        self.assertEqual(unread_claims(build_projection(self.export)), 0)

    def test_a_region_that_ends_before_it_starts(self):
        def change(record):
            record["payload"]["regions"][0]["end_sample"] = 0
        record = self.mutate(("archive.claim/key_regions", "world-fixture-key-regions"), change)
        projection = self.assertUnread(record, "key_regions")
        self.assertEqual(conformance.check_store(projection.store, projection.archive_id, PROJECTION_VERSION).problems, [])

    def test_a_0_0_9_reading_of_music(self):
        record = next(r for r in self.export["records"] if cites(r) == ("archive.claim/chord_stacks", "1"))
        record["payload"]["spans"][0]["end_sample"] = 0
        self.assertUnread(record, "chord stacks")

    def test_a_payload_of_another_form(self):
        self.assertUnread(self.mutate(("archive.claim/key_regions", "world-fixture-key-regions"),
                                      lambda r: r.__setitem__("payload", [])), "key_regions")

    def test_a_pin_world_does_not_hold_is_never_set_aside(self):
        def change(record):
            record["refs"] = [r for r in record["refs"] if r["role"] != "stream"]
        self.mutate(("archive.claim/key_regions", "world-fixture-key-regions"), change)
        self.assertRefused("must pin one stream")

    def test_a_view_of_music_leaves_it_out_and_says_so(self):
        def change(record):
            record["payload"]["regions"][0]["end_sample"] = 0
        record = self.mutate(("archive.claim/key_regions", "world-fixture-key-regions"), change)
        projection = build_projection(self.export)
        seen = {}

        def handler(world, subject, parameters):
            seen["revisions"] = {r["revision_id"] for r in world}
            return {}
        for name, version, there in (("stale_lyric_links", "1", False), ("reach", "1", True)):
            with self.subTest(view=name), patch.dict(views.HANDLERS, {(views.VIEW + name, version): handler}):
                subject = {} if name == "stale_lyric_links" else {"object": record["object_id"]}
                answer = view_records.answer(projection, {"view": views.VIEW + name, "version": version, "subject": subject})
                self.assertEqual((answer["unread"], record["revision_id"] in seen["revisions"]), (1, there))
        withheld = view_records.answer(projection, {"view": views.VIEW + "stale_lyric_links", "version": "1", "subject": {}},
                                       readable=[])
        self.assertNotIn("unread", withheld)

    def test_what_may_be_set_aside_limits_and_permits_nothing(self):
        ids = {contract for contract, _ in contract_graphs.RECHECKS}
        self.assertEqual(ids - contract_graphs.SET_ASIDE, {"archive." + name for name in (
            "claim/document_source", "claim/sensitivity", "claim/rights", "claim/tracklist", "claim/recording_audio",
            "claim/catalogue_correspondence", "claim/work_origin", "claim/sharing_consent", "claim/export",
            "transition/publication_approval", "transition/publication_withdrawal")})

    def test_a_groove_past_the_meters_bars_is_shown(self):
        record = self.mutate(("archive.claim/groove", "fixture-groove"), lambda r: r["payload"].update(start_bar=9))
        self.assertShown(record, [("groove_bars", "/start_bar", "figure")])

    def test_a_part_whose_notes_do_not_add_up_is_shown(self):
        def change(record):
            record["payload"]["notes"][0].update(pitch=200, cents="a little", velocity=0)
        record = self.mutate(("archive.claim/notes", "fixture-notes-track"), change)
        self.assertShown(record, [("pitch", "/notes/0", "pitch"), ("cents", "/notes/0/cents", "cents"),
                                  ("velocity", "/notes/0/velocity", None)])

    def test_a_lead_sheet_asserted_by_software(self):
        record = self.mutate(("archive.claim/lead_sheet", "world-fixture-lead-sheet"),
                             lambda r: r.__setitem__("agent", "pkg:generic/some-tool@1"))
        self.assertUnread(record, "lead_sheet.*person or a band")

    def test_a_consent_by_the_operator(self):
        operator = next(ref["id"] for r in self.export["records"] for ref in r["refs"] if ref["role"] == "appoints")
        self.mutate(("archive.claim/sharing_consent", "world-fixture-consent"), lambda r: r.__setitem__("agent", operator))
        self.assertRefused("sharing_consent")

    def test_an_export_whose_key_is_not_its_request(self):
        def change(record):
            record["payload"]["key"] = "sha256:" + "0" * 64
        self.mutate(("archive.claim/export", "world-fixture-export"), change)
        self.assertRefused("export.*key")

    def test_a_judgment_withdrawn_by_someone_else(self):
        from fixture.build import object_id
        guest = object_id(self.export["archive_id"], "archive.core/entity", "fixture-guest")

        def change(record):
            record["payload"]["verdict"] = "withdrawn"
            record["agent"] = guest
        record = self.mutate(("archive.assessment/judgment", "world-w-judgment-entries"), change)
        self.assertUnread(record, "judgment")


class IncrementalRefresh(unittest.TestCase):
    """ADR 0055 with 0.0.10's claims: a refresh that projects only the records
    added since a cut equals a full rebuild, though the export since the cut
    holds neither the agents' Entities nor the operator's appointment, which
    World then reads from the generation it extends."""

    # Added since the cut: records whose agents' Entities and the operator's
    # appointment are pinned by nothing added, and a lead sheet, whose rule
    # needs its agent's kind; the export that renders it comes with it.
    ADDED = (("archive.claim/sharing_consent", "world-w-consent-refused"),
             ("archive.claim/sensitivity", "world-fixture-sensitivity"),
             ("archive.claim/span_annotation", "world-w-mark-entries"),
             ("archive.claim/lead_sheet", "world-w-lead-sheet-timed"),
             ("archive.claim/export", "world-w-export-pdf"))

    def test_incremental_equals_full(self):
        from fixture.build import object_id
        final = drafted_export()
        final["snapshot"] = "b" * 40
        objects = {object_id(final["archive_id"], *name) for name in self.ADDED}
        new = [r for r in final["records"] if r["object_id"] in objects]
        self.assertEqual(len(new), len(self.ADDED))
        added = {r["revision_id"] for r in new}
        cut = dict(final, snapshot="a" * 40, records=[r for r in final["records"] if r["revision_id"] not in added])
        self.assertFalse([r for r in cut["records"] for ref in r["refs"] if ref.get("revision_id") in added])
        by_revision = {r["revision_id"]: r for r in final["records"]}
        pinned = {ref["revision_id"] for r in new for ref in r["refs"] + r.get("supersedes", [])} - added
        since = dict(final, since=cut["snapshot"], records=new,
                     pinned_records=[by_revision[rid] for rid in sorted(pinned)])
        # Anchor the chain: what the re-checks read is outside the export.
        held = {r["object_id"] for r in since["pinned_records"]}
        self.assertFalse({r["agent"] for r in new} & held)
        self.assertFalse([r for r in since["pinned_records"]
                          if any(c["id"] == "archive.transition/operator_initialization" for c in r.get("contracts", []))])
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "archive").mkdir()
            for name, value in (("cut.json", cut), ("since.json", since), ("final.json", final)):
                (tmp / name).write_text(json.dumps(value))
            store = tmp / "world"
            rebuild_store(tmp / "archive", store, export_file=tmp / "cut.json")
            command, log = fake_archive(tmp / "bin", None, {cut["snapshot"]: tmp / "since.json"})
            refreshed = refresh_store(tmp / "archive", store, archive_command=command)
            self.assertEqual(refreshed.mode, "incremental")
            full = rebuild_store(tmp / "archive", tmp / "full", export_file=tmp / "final.json")
            self.assertEqual(nquads(_read_current(store)), nquads(full))


if __name__ == "__main__":
    unittest.main()
