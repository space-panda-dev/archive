"""Small copies of the separated tracks (ADR 0135), on synthetic entries and
tones, with the real ffmpeg and ffprobe (skipped and refused as
`test_media_backfill.py` says)."""

from __future__ import annotations

import io
import json
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from test_media_backfill import FFMPEG, FFPROBE, Scratch, artifact, export, needs_ffmpeg, stream

import bank  # noqa: E402
import derived  # noqa: E402
import media  # noqa: E402
import track_copies  # noqa: E402

DIGEST = "sha256:" + "6" * 64
RATE = 44100


@needs_ffmpeg
class TrackCopies(Scratch):
    def click(self, at: float, seconds: float = 6.0) -> bytes:
        """A stereo FLAC of silence but for a burst starting at `at`."""
        path = self.dir / "click.flac"
        subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i",
                        f"aevalsrc='if(between(t,{at},{at + 0.05}),0.8*sin(2*PI*1000*t),0)':s={RATE}:d={seconds}",
                        "-ac", "2", "-sample_fmt", "s16", str(path)], check=True)
        return path.read_bytes()

    def entry(self, track: bytes, extractor_id: str = "stems") -> str:
        """A whole entry whose every stem is this track."""
        catalog = bank.Catalog.load()
        key = catalog.keys(DIGEST, [extractor_id])[extractor_id]
        directory = bank.entry_directory(self.root, DIGEST, extractor_id, key)
        directory.mkdir(parents=True)
        outputs = {}
        for name, declared in catalog[extractor_id].outputs.items():
            outputs[name] = {k: v for k, v in declared.items() if k != "description"}
            if declared["kind"] == "file":
                (directory / f"{name}.flac").write_bytes(track)
                outputs[name] |= {"file": f"{name}.flac", "bytes": len(track), "sha256": bank.digest_of(track)}
        (directory / bank.ENTRY).write_text(json.dumps({
            "contract": bank.ENTRY_CONTRACT, "key": key,
            "extractor": {"id": extractor_id, "version": catalog[extractor_id].version},
            "parameters": catalog.parameters(extractor_id), "content": DIGEST, "media_type": "audio/wav", "needs": {},
            "software": [], "grids": {}, "outputs": outputs, "started_at": "2026-01-01T00:00:00Z",
            "ended_at": "2026-01-01T00:00:01Z", "runner": "test"}))
        return key

    def copies(self, *args: str) -> tuple[int, dict]:
        held = self.write_export(export(artifact("a", DIGEST, 1), stream("s", "a")))
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            code = track_copies.main(["--archive", str(self.archive), "--root", str(self.root),
                                      "--export", str(held), *args])
        return code, json.loads(out.getvalue())

    def test_every_track_gets_one_copy_and_a_rerun_writes_nothing(self) -> None:
        key = self.entry(self.click(1.0))
        targets = [derived.track_copy(self.root, DIGEST, "stems", key, name)
                   for name in ("bass", "drums", "other", "vocals")]
        code, planned = self.copies("--dry-run")
        self.assertEqual((code, planned["status"], planned["tracks"], planned["missing"]), (0, "dry-run", 4, 4))
        self.assertFalse(any(t.exists() for t in targets))
        code, made = self.copies()
        self.assertEqual((code, [i["status"] for i in made["items"]]), (0, ["written"] * 4))
        self.assertTrue(all(media.fragmented_complete(t) for t in targets))
        stamps = [t.stat().st_mtime_ns for t in targets]
        code, again = self.copies()
        self.assertEqual((code, again["missing"], [t.stat().st_mtime_ns for t in targets]), (0, 0, stamps))

    def test_a_copy_starts_when_the_track_does(self) -> None:
        # A player moves between the copy, the track, and the recording at one second.
        import numpy
        key = self.entry(self.click(5.0))
        self.copies("--extractor", "stems")
        copy = derived.track_copy(self.root, DIGEST, "stems", key, "bass")
        heard = subprocess.run([FFMPEG, "-v", "error", "-i", str(copy), "-ac", "1", "-f", "f32le", "-"],
                               check=True, capture_output=True).stdout
        samples = numpy.abs(numpy.frombuffer(heard, "<f4"))
        self.assertAlmostEqual(int((samples > 0.4).argmax()) / RATE, 5.0, delta=0.003)

    def test_a_track_that_cannot_be_read_fails_and_leaves_nothing(self) -> None:
        key = self.entry(b"not audio")
        code, made = self.copies()
        self.assertEqual((code, made["status"]), (1, "failed"))
        self.assertTrue(all(i["status"].startswith("failed") for i in made["items"]))
        self.assertFalse(derived.track_copy(self.root, DIGEST, "stems", key, "bass").exists())
        self.assertEqual(list(self.root.rglob("*.tmp")), [])


if __name__ == "__main__":
    unittest.main()
