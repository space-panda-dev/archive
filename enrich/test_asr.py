"""The transcript of a recording (ADR 0104): the asr-whisper extractor by the
real runner, and `enrich propose --proposers transcript` through the real
Door. whisper-cli is a script that answers in whisper.cpp's own JSON, and the
weights are a stub: only their digest check is stood in for, by an
interpreter that vouches for that one file. Every word here is invented."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import adapter
import bank
import extract
import propose
import proposers
import support
from support import needs_door, needs_ffmpeg

HERE = Path(__file__).resolve().parent
PROGRAM = HERE / "extractors" / "asr-whisper" / "asr.py"
RATE = 44100


def load() -> types.ModuleType:
    spec = importlib.util.spec_from_file_location("asr_program", PROGRAM)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


asr = load()


def token(text: str, start: int, end: int, p: float = 0.9) -> dict:
    return {"text": text, "timestamps": {}, "offsets": {"from": start, "to": end}, "id": 1, "p": p, "t_dtw": -1}


def segment(text: str, start: int, end: int, tokens: list[dict] | None = None) -> dict:
    """One segment as whisper-cli's --output-json-full writes it, in
    milliseconds; its words evenly spread when no token is given."""
    if tokens is None:
        words = text.split()
        step = (end - start) // max(len(words), 1)
        tokens = [token(" " + word, start + i * step, start + (i + 1) * step) for i, word in enumerate(words)]
    return {"timestamps": {}, "offsets": {"from": start, "to": end}, "text": " " + text,
            "tokens": [token("[_BEG_]", start, start), *tokens, token(f"[_TT_{end // 20}]", end, end)]}


# What the stand-in hears: talk, a tag, a line in a loop, talk.
HEARD = [segment("Okay, that one felt good.", 1000, 3000), segment("(guitar music)", 3000, 9000),
         *[segment("Thank you.", start, start + 1000) for start in range(9000, 14000, 1000)],
         segment("Can we take it from the bridge?", 20000, 22000)]
LINES = ["Okay, that one felt good.", "Thank you.", "Thank you.", "Can we take it from the bridge?"]

WHISPER = r'''#!{python}
import json, os, sys, wave
argv = sys.argv[1:]
value = lambda name: argv[argv.index(name) + 1]
with wave.open(value("--file")) as audio:
    assert (audio.getframerate(), audio.getnchannels(), audio.getsampwidth()) == (16000, 1, 2)
assert os.path.isfile(value("--model")) and value("--language") == "en" and value("--max-context") == "0"
mode = os.environ.get("FAKE_WHISPER", "")
if mode == "exit":
    print("failed to initialize whisper context")
    sys.exit(3)
if mode != "silent-failure":
    heard = [] if mode == "nothing" else {heard}
    with open(value("--output-file") + ".json", "w") as handle:
        json.dump({"result": {"language": "en"}, "transcription": heard}, handle)
'''

# The runner's own interpreter for every program but asr.py, whose weights
# check it answers for the stub alone.
INTERPRETER = r'''#!{python}
import importlib.util, os, sys
if os.path.basename(sys.argv[1]) != "asr.py":
    os.execv({python!r}, [{python!r}, *sys.argv[1:]])
spec = importlib.util.spec_from_file_location("program", sys.argv[1])
program = importlib.util.module_from_spec(spec)
spec.loader.exec_module(program)
measured = program.sha256_file
program.sha256_file = lambda path: (program.PARAMETERS["model"]["weights"]
                                    if str(path) == {stub!r} else measured(path))
sys.exit(program.main(sys.argv[2:]))
'''


def script(path: Path, text: str) -> Path:
    path.write_text(text)
    path.chmod(0o755)
    return path


def asr_programs(directory: Path) -> list[str]:
    """`--program` arguments that run asr-whisper here with whisper replaced."""
    stub = directory / "ggml-stub.bin"
    stub.write_bytes(b"not a model")
    fill = lambda text: (text.replace("{python!r}", repr(sys.executable)).replace("{python}", sys.executable)  # noqa: E731
                         .replace("{stub!r}", repr(str(stub))).replace("{heard}", repr(HEARD)))
    named = {"python": script(directory / "asr-python", fill(INTERPRETER)),
             "whisper-cli": script(directory / "whisper-cli", fill(WHISPER)), "whisper-model": stub}
    return [word for name, path in named.items() for word in ("--program", f"{name}={path}")]


class Lines(unittest.TestCase):
    def test_tags_and_loops_are_dropped_and_the_rest_keep_their_times(self) -> None:
        texts, timing, dropped = asr.lines_of(HEARD, 32 * asr.RATE)
        self.assertEqual((texts, dropped), (LINES, 4))
        self.assertEqual([line["line"] for line in timing], [1, 2, 3, 4])
        self.assertEqual((timing[0]["start"], timing[0]["end"], timing[0]["confidence"]), (16000, 48000, "0.900"))
        self.assertEqual([w["word"] for w in timing[0]["words"]], [1, 2, 3, 4, 5])
        self.assertEqual((timing[3]["start"], timing[3]["end"]), (320000, 352000))

    def test_what_counts_as_said(self) -> None:
        for text in ("(guitar music)", "[BLANK_AUDIO]", "*sighs*", "\u266a \u266a", "...", "[Music] (laughs)"):
            self.assertEqual(asr.spoken(text), "", text)
        self.assertEqual(asr.spoken("(laughs) Let's GO, 4 bars!"), "let's go 4 bars")

    def test_a_loop_is_known_by_its_words_and_ends_when_another_line_comes(self) -> None:
        said = ["Yeah.", "yeah", "Yeah!", "No.", "Yeah."]
        texts, _, dropped = asr.lines_of([segment(t, i * 1000, i * 1000 + 900) for i, t in enumerate(said)], 10 ** 6)
        self.assertEqual((texts, dropped), (["Yeah.", "yeah", "No.", "Yeah."], 1))

    def test_tokens_join_into_the_words_of_the_line(self) -> None:
        tokens = [token(" re", 0, 100, 0.5), token("hearse", 100, 400, 1.0), token(" it", 400, 600), token(".", 600, 700)]
        _, [line], _ = asr.lines_of([segment("rehearse it.", 0, 1000, tokens)], 16000)
        self.assertEqual(line["words"], [{"word": 1, "start": 0, "end": 6400, "confidence": "0.750"},
                                         {"word": 2, "start": 6400, "end": 11200, "confidence": "0.900"}])

    def test_a_line_whose_tokens_do_not_spell_it_keeps_its_own_times_and_no_words(self) -> None:
        _, [line], _ = asr.lines_of([segment("caf\u00e9 later", 0, 1000, [token(" caf\ufffd\ufffd", 0, 400),
                                                                         token(" later", 400, 900)])], 16000)
        self.assertEqual((line["start"], line["end"], line["words"]), (0, 16000, []))

    def test_a_first_word_stretched_back_over_music_is_cut_short_with_its_line(self) -> None:
        # As base.en answered a take of 40 s of chords and then speech.
        tokens = [token(" And", 1000, 21500), token(" so", 21500, 22000)]
        _, [line], _ = asr.lines_of([segment("And so", 0, 22000, tokens)], 30 * asr.RATE)
        self.assertEqual((line["start"], line["end"]), (312000, 352000))
        self.assertEqual([(w["start"], w["end"]) for w in line["words"]], [(312000, 344000), (344000, 352000)])

    def test_times_stay_in_order_and_inside_the_audio(self) -> None:
        texts, timing, dropped = asr.lines_of([segment("one two", 500, 2000), segment("three", 400, 900),
                                               segment("after the end", 5000, 6000)], 16000)
        self.assertEqual((texts, dropped), (["one two", "three"], 1))
        self.assertEqual([(t["start"], t["end"]) for t in timing], [(8000, 16000), (8000, 14400)])
        for line in timing:
            for word in line["words"]:
                self.assertTrue(line["start"] <= word["start"] < word["end"] <= line["end"], line)


@needs_ffmpeg
class Extractor(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = Path(tempfile.mkdtemp(prefix="asr-"))
        self.addCleanup(shutil.rmtree, self.directory, True)
        self.wav = support.sine_wav(self.directory / "take.wav", RATE, "32", channels=2)
        self.bank = self.directory / "bank"
        self.programs = asr_programs(self.directory)

    def run_extract(self, *extra: str, **env: str) -> tuple[int, dict]:
        with patch.dict(os.environ, env):
            done = subprocess.run([sys.executable, str(HERE / "extract.py"), "run", "asr-whisper", "--content",
                                   str(self.wav), "--bank", str(self.bank), *(extra or self.programs)],
                                  capture_output=True, text=True)
        return done.returncode, json.loads(done.stdout or done.stderr)

    def entry(self) -> bank.Entry:
        found = bank.Bank(self.bank).entry(bank.file_digest(self.wav), "asr-whisper")
        self.assertIsNotNone(found)
        return found

    def test_the_manifest_declares_the_settings_the_program_has(self) -> None:
        self.assertEqual(bank.Catalog.load()["asr-whisper"].manifest["parameters"], asr.PARAMETERS)

    def test_the_transcript_its_timing_and_a_second_run_that_launches_nothing(self) -> None:
        code, answer = self.run_extract()
        self.assertEqual(code, 0, answer)
        entry = self.entry()
        text = (entry.path / entry.output("transcript")["file"]).read_text()
        self.assertEqual(text, "\n".join(LINES) + "\n")
        timing = json.loads((entry.path / entry.output("timing")["file"]).read_text())
        self.assertEqual((timing["rate"], len(timing["lines"])), (16000, len(LINES)))
        self.assertEqual((entry.output("line_count")["value"], entry.output("dropped")["value"]), (4, 4))
        with patch.object(extract.subprocess, "Popen", side_effect=AssertionError("ran again")):
            catalog = bank.Catalog.load()
            self.assertEqual(bank.Bank(self.bank, catalog).entry(entry.manifest["content"], "asr-whisper").manifest["key"],
                             entry.manifest["key"])
        code, again = self.run_extract(FAKE_WHISPER="exit")
        self.assertEqual((code, again["extractors"]["asr-whisper"]["status"]), (0, "hit"), again)

    def test_nothing_said_is_an_answer_and_a_failed_program_is_not(self) -> None:
        for mode, says in (("exit", "failed to initialize whisper context"), ("silent-failure", "no readable answer")):
            code, answer = self.run_extract(FAKE_WHISPER=mode)
            self.assertNotEqual(code, 0, answer)
            self.assertIn(says, json.dumps(answer))
        code, answer = self.run_extract(FAKE_WHISPER="nothing")
        self.assertEqual(code, 0, answer)
        self.assertEqual(self.entry().output("line_count")["value"], 0)

    def test_weights_that_are_not_the_pinned_ones_are_refused(self) -> None:
        other = self.directory / "other.bin"
        other.write_bytes(b"another model")
        code, answer = self.run_extract(*self.programs, "--program", f"whisper-model={other}")
        self.assertNotEqual(code, 0)
        self.assertIn("not the pinned ggml-base.en.bin", json.dumps(answer))


@needs_door
class Proposed(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = support.scratch(self, "asr-propose-")
        self.env = {key: value for key, value in support.environment().items() if key != "ARCHIVE_FEATURE_BANK"}
        self.wav = support.sine_wav(self.tmp / "take.wav", RATE, "32", channels=2)
        self.bank = self.tmp / "bank"
        self.root, manifest = support.build_archive(self, {"mix": self.wav})
        self.mix = manifest["objects"]["mix"]
        code, answer = self.enrich("probe", "--ffprobe", support.FFPROBE)
        self.assertEqual(code, 0, answer)

    def fill(self, **env: str) -> None:
        subprocess.run([sys.executable, str(HERE / "extract.py"), "run", "asr-whisper", "--content", str(self.wav),
                        "--bank", str(self.bank), *asr_programs(self.tmp)], check=True, capture_output=True,
                       env={**os.environ, **env})

    def enrich(self, command: str, *extra: str) -> tuple[int, dict]:
        done = subprocess.run(
            [sys.executable, str(HERE / "enrich.py"), command, "--archive", str(self.root), "--door", support.DOOR,
             "--archive-command", support.ARCHIVE, "--ffmpeg", support.FFMPEG, "--staging", str(self.tmp / "staging"),
             "--artifact", self.mix["object_id"], *extra], capture_output=True, text=True, env=self.env)
        return done.returncode, json.loads(done.stdout or done.stderr)

    def propose(self, *extra: str) -> tuple[int, dict]:
        return self.enrich("propose", "--bank", str(self.bank), "--proposers", "transcript", *extra)

    def test_the_document_what_it_is_and_its_times_are_admitted_in_one_batch(self) -> None:
        self.fill()
        head = support.head(self.root)
        code, answer = self.propose("--dry-run")
        self.assertEqual((code, support.head(self.root)), (0, head), answer)
        code, answer = self.propose()
        self.assertEqual((code, answer["status"]), (0, "committed"), answer)

        records = support.export(self.root)["records"]
        run = answer["proposers"][0]["run"]
        made = {r["contracts"][0]["id"]: r for r in records
                if any(ref["role"] == "run" and ref["revision_id"] == run["revision_id"] for ref in r["refs"])}
        self.assertEqual(set(made), {"archive.claim/document_source", "archive.claim/timed_lyrics"})
        said = made["archive.claim/timed_lyrics"]
        pins = {ref["role"]: ref for ref in said["refs"]}
        self.assertEqual((pins["source"]["id"], pins["stream"]["id"]), (self.mix["object_id"], answer["stream"]["id"]))
        self.assertEqual(said["payload"]["alignment"], {"method": "asr"})
        self.assertEqual(said["payload"]["scheme"], "text")
        self.assertEqual([(line["line"], line["start_sample"], line["end_sample"]) for line in said["payload"]["lines"]][::3],
                         [(1, RATE, 3 * RATE), (4, 20 * RATE, 22 * RATE)])
        self.assertEqual(len(said["payload"]["lines"][3]["words"]), 7)

        source = made["archive.claim/document_source"]
        origin = {ref["role"]: ref for ref in source["refs"]}
        self.assertEqual(source["payload"], {"media_type": "text/plain", "kinds": ["transcript"]})
        self.assertEqual(origin["derived_from"]["revision_id"], self.mix["revision_id"])
        self.assertEqual(origin["document"], pins["document"])
        [document] = [r for r in records if r["revision_id"] == pins["document"]["revision_id"]]
        digest = document["payload"]["content"]["digest"]
        stored = (self.root / "content" / "sha256" / digest[7:9] / digest[9:11] / digest[7:]).read_bytes()
        self.assertEqual(stored.decode(), "\n".join(LINES) + "\n")
        # The words are in the document alone: no record's payload carries one.
        self.assertNotIn("bridge", json.dumps(records))

        head = support.head(self.root)
        code, again = self.propose()
        self.assertEqual((code, again["status"], support.head(self.root)), (0, "unchanged", head), again)

    def test_a_backfill_that_asks_only_for_transcripts_makes_and_proposes_them(self) -> None:
        # README.md's configuration, with this machine's programs.
        readme = (HERE / "README.md").read_text(encoding="utf-8")
        section = readme.partition("\n### Transcripts\n")[2]
        config = json.loads(section.partition("```json\n")[2].partition("```")[0])
        self.assertEqual(set(config["programs"]), {"whisper-cli", "whisper-model"})
        words = asr_programs(self.tmp)[1::2]
        config["programs"] = dict(word.split("=", 1) for word in words)
        path = self.tmp / "transcribe.json"
        path.write_text(json.dumps(config))

        def backfill() -> list[dict]:
            done = subprocess.run(
                [sys.executable, str(HERE / "enrich.py"), "backfill", "--archive", str(self.root), "--door", support.DOOR,
                 "--archive-command", support.ARCHIVE, "--ffmpeg", support.FFMPEG, "--staging",
                 str(self.tmp / "staging"), "--bank", str(self.bank), "--config", str(path), "--mode", "eager",
                 "--commit"], capture_output=True, text=True, env=self.env)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            return [json.loads(line) for line in done.stdout.splitlines()]

        [plan] = [event for event in backfill() if event["step"] == "plan"]
        self.assertEqual(plan["by_unit"], {"asr-whisper": 1})
        claims = lambda: sorted(c["id"] for r in support.export(self.root)["records"]  # noqa: E731
                                for c in r.get("contracts", []))
        made = claims()
        self.assertEqual([c for c in made if c in ("archive.claim/document_source", "archive.claim/timed_lyrics")],
                         ["archive.claim/document_source", "archive.claim/timed_lyrics"])
        head = support.head(self.root)
        [plan] = [event for event in backfill() if event["step"] == "plan"]
        self.assertEqual((plan["jobs"], support.head(self.root), claims()), (0, head, made))

    def test_a_recording_in_which_nothing_is_said_has_no_claim(self) -> None:
        self.fill(FAKE_WHISPER="nothing")
        head = support.head(self.root)
        code, answer = self.propose()
        self.assertEqual((answer["status"], support.head(self.root)), ("nothing_proposed", head), answer)
        self.assertIn("heard no words", json.dumps(answer))


class Contents(unittest.TestCase):
    """The adapter admits a run's own bytes only when a claim pins them."""

    def result(self, contents: tuple, roles: tuple) -> adapter.RunResult:
        pin = adapter.Pin("used", "urn:uuid:00000000-0000-4000-8000-000000000001", "sha256:" + "1" * 64)
        output = adapter.Output(("archive.claim/document_source", "1"), "document", {}, (), content_roles=roles)
        return adapter.RunResult(agent=propose.AGENT, method_id="transcript", method_version="1",
                                 software=(propose.SOFTWARE,), started_at="2026-01-01T00:00:00Z",
                                 ended_at="2026-01-01T00:00:01Z", used=(pin,), outputs=(output,), contents=contents)

    def test_an_unpinned_a_missing_and_a_repeated_content_are_refused(self) -> None:
        text = adapter.Content("transcript", b"words\n", ".txt")
        adapter._check_result(self.result((text,), (("document", "transcript"),)))  # anchor: this one passes
        for contents, roles in (((text,), ()), ((), (("document", "transcript"),)),
                                ((text, text), (("document", "transcript"),))):
            with self.subTest(contents=contents, roles=roles), self.assertRaisesRegex(adapter.AdapterError, "contents"):
                adapter._check_result(self.result(contents, roles))


if __name__ == "__main__":
    unittest.main()
