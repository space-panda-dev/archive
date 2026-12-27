"""What scripts/check.py refuses in the decision records, on invented ones."""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import decisions

ACCEPTED = "Status: accepted (operator, by merging, 2026-12-27)"


class Decisions(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        (self.directory / "README.md").write_text("# Decisions\n")

    def write(self, name, status=ACCEPTED, heading=None, rest=""):
        heading = heading or f"# {name[:4]}. A title"
        (self.directory / name).write_text(f"{heading}\n\n{status}\n\nWhy.\n\n## Decision\n\n{rest}\n")

    def refused(self, *expected):
        found = decisions.problems(self.directory)
        self.assertEqual(len(found), len(expected), found)
        for text, part in zip(found, expected):
            self.assertIn(part, text)

    def test_sound_records_pass(self):
        self.write("0001-a.md")
        self.write("0002-b.md", "Status: proposed; amends ADR 0001", "# ADR 0002: Another form")
        self.write("0003-c.md", "Status: superseded by [ADR 0001](0001-a.md)")
        self.write("0004-d.md", "Status: accepted (operator,\n2026-12-25, by merging the proposal)")
        self.refused()

    def test_two_records_with_one_number(self):
        self.write("0001-a.md")
        self.write("0001-b.md")
        self.refused("0001-b.md: number 0001 is already 0001-a.md")

    def test_heading_number_differs_from_filename(self):
        self.write("0002-a.md", heading="# 0001. A title")
        self.refused("the heading says 0001")

    def test_heading_without_a_number(self):
        self.write("0001-a.md", heading="# A title")
        self.refused("the first line is not")

    def test_status_must_start_with_a_known_word(self):
        for status in ("Status: done", "Status: acceptedish", "Status: superseded"):
            with self.subTest(status=status):
                self.write("0001-a.md", status)
                self.refused("must start with accepted")

    def test_an_amendments_status_is_not_the_records(self):
        self.write("0001-a.md", "No status here.", rest=ACCEPTED)
        self.refused("no 'Status:' line")

    def test_proposed_while_merging_accepts(self):
        for status in ("Status: proposed, 2026-12-25; built with this record. Merging it\naccepts it.",
                       "Status: proposed (the operator chose this; merging this accepts it)."):
            with self.subTest(status=status):
                self.write("0001-a.md", status)
                self.refused("merging accepts it")

    def test_proposed_amendment_while_merging_accepts(self):
        self.write("0001-a.md", rest="## Amendment\n\nStatus: proposed. Merging it accepts it.")
        self.refused("merging accepts it")

    def test_lookup_reads_title_and_status(self):
        self.write("0001-a.md", heading="# 0001. Stems are content")
        self.write("0002-b.md", "Status: accepted; amended by [ADR 0001](0001-a.md) (tempo)")
        for words, code, expected in (
                ([], 0, "0001  accepted    Stems are content\n0002  accepted    A title\n"),
                (["TEMPO", "title"], 0, "0002  accepted    A title\n      accepted; amended by ADR 0001 (tempo)\n"),
                (["nothing"], 1, "")):
            with self.subTest(words=words), patch.object(decisions, "records", lambda r=decisions.records: r(self.directory)), \
                    contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(decisions.main(words), code)
                self.assertEqual(out.getvalue(), expected)


if __name__ == "__main__":
    unittest.main()
