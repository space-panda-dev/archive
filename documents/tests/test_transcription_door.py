"""`documents transcription import` through the real Door, into a scratch
archive. The files are made here and every note is invented."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "transcriptions")]

import test_ireal_door as scratch  # noqa: E402  (the scratch archive; by module, so its tests are not run twice)
from test_transcriptions import old_score, smf  # noqa: E402


@scratch.needs_door
class Import(unittest.TestCase):
    _remove = staticmethod(scratch.Import._remove)
    setUp, command, export, claims = (scratch.Import.setUp, scratch.Import.command, scratch.Import.export,
                                      scratch.Import.claims)

    def importing(self, *files: Path, extra: tuple[str, ...] = ()) -> tuple[int, dict]:
        return self.command("transcription", "import", *map(str, files), "--archive", str(self.root), "--staging",
                            str(self.tmp / "staging"), "--door", scratch.DOOR, "--archive-command", scratch.ARCHIVE,
                            *extra)

    def files(self) -> tuple[Path, Path, Path]:
        midi, tab, text = self.tmp / "invented.mid", self.tmp / "invented.gp5", self.tmp / "invented.txt"
        midi.write_bytes(smf([(0, b"\x90\x3c\x40"), (480, b"\x80\x3c\x00")]))
        tab.write_bytes(old_score("5.00"))
        text.write_text("e|--0--|\n")
        return midi, tab, text

    def test_files_are_admitted_with_their_source_and_a_rerun_writes_nothing(self):
        midi, tab, text = self.files()
        code, answer = self.importing(midi, tab, text, midi, extra=("--retrieved-at", "2001-02-03"))
        self.assertEqual((code, [f["status"] for f in answer["files"]]),
                         (1, ["committed", "committed", "unread", "duplicate"]), answer)
        self.assertIn("reason", answer["files"][2])
        sources = sorted((s["payload"] for s in self.claims("archive.claim/document_source")),
                         key=lambda p: p["filename"])
        self.assertEqual(sources, [
            {"media_type": "application/x-guitar-pro", "kinds": ["tablature"], "filename": "invented.gp5",
             "retrieved_at": "2001-02-03"},
            {"media_type": "audio/midi", "kinds": ["score"], "filename": "invented.mid", "retrieved_at": "2001-02-03"}])
        before = self.export()["records"]
        code, answer = self.importing(midi, tab)
        self.assertEqual((code, [f["status"] for f in answer["files"]]), (0, ["unchanged"] * 2), answer)
        self.assertEqual(self.export()["records"], before)

    def test_a_dry_run_writes_nothing(self):
        midi, _, _ = self.files()
        before = self.export()["records"]
        code, answer = self.importing(midi, extra=("--dry-run",))
        self.assertEqual((code, answer["files"][0]["status"]), (0, "predicted"), answer)
        self.assertEqual(self.export()["records"], before)
        self.assertFalse((self.tmp / "staging").exists())


if __name__ == "__main__":
    unittest.main()
