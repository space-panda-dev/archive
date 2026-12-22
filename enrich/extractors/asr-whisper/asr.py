#!/usr/bin/env python3
"""The asr-whisper extractor: the words said (and sung) in a recording, with
their times, by whisper.cpp (ADR 0104).

It decodes the first audio stream to 16 kHz mono, runs the operator's own
`whisper-cli` on it with the pinned base.en weights, and writes the
transcript as plain text, one line per segment, and each line's and word's
span. Everything happens on this machine: nothing is sent anywhere. The
model is the one the V2 system's comparison of five sizes on real rehearsal
talk chose: the larger ones dropped talk or repeated themselves.

Whisper answers for music too: a tag such as `(guitar music)`, or one line
over and over. It also begins the first line after music back in the music,
its first word stretched over it, so that word is cut short (`LEAD`). Lines
holding no word outside a tag are left out, and so is a
line that repeats the two before it (`KEEP`); `dropped` counts them.

The runner starts it with its own interpreter, as
`<python> asr.py <whisper-cli> <ggml-base.en.bin> <request.json>`. The
settings are fixed: a request naming others, or a weights file that is not
the pinned bits, is refused. Standard library only.
"""

from __future__ import annotations

import hashlib
import json
import platform
import re
import subprocess
import sys
import tempfile
import wave
from pathlib import Path
from typing import Any

RATE = 16000
PER_MS = RATE // 1000
MAX_WORDS = 200          # a timed_lyrics line places at most this many words
LEAD = 2 * RATE          # the longest a line's first word may last
REPEATS = 2              # how many of one line in a row are kept

KEEP = ("a segment is a line, its white space collapsed; one with no letter or digit outside (...), [...], *...* "
        "and note signs is dropped, and so is one whose words equal those of the two lines kept before it; a line "
        "whose first word lasts over 2 s begins, with that word, 2 s before the word's end")

# The settings, which the manifest must declare exactly.
PARAMETERS: dict[str, Any] = {
    "engine": "whisper.cpp whisper-cli",
    "model": {"name": "base.en", "file": "ggml-base.en.bin",
              "weights": "sha256:a03779c86df3323075f5e796cb2ce5029f00ec8869eee3fdfb897afe36c6d002"},
    "language": "en",
    # No text carried from one window to the next, so a repetition cannot
    # feed itself; whisper-cli's other decoding defaults stand.
    "arguments": ["--language", "en", "--max-context", "0", "--output-json-full", "--no-prints"],
    "threads": 4,
    "decode_arguments": ["-nostdin", "-hide_banner", "-nostats", "-loglevel", "error", "-i", "{input}", "-map",
                         "0:a:0", "-ac", "1", "-ar", str(RATE), "-c:a", "pcm_s16le", "-f", "wav", "{output}"],
    "lines": KEEP,
    "confidence": "mean probability of the tokens of the word, or of the line, 0 to 1, to 3 places",
}

TAG = re.compile(r"\([^()]*\)|\[[^\[\]]*\]|\*[^*]*\*|[\u2669-\u266f]")
SPECIAL = re.compile(r"\[_.*\]|<\|.*\|>")   # whisper's own markers, such as [_BEG_] and [_TT_150]


class AsrError(Exception):
    pass


def sha256_file(path: Path) -> str:
    hasher = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 22), b""):
            hasher.update(block)
    return "sha256:" + hasher.hexdigest()


def spoken(text: str) -> str:
    """What is compared and counted as said: letters, digits and apostrophes
    outside tags, lower case."""
    return " ".join(re.findall(r"[^\W_]+(?:['\u2019][^\W_]+)*", TAG.sub(" ", text).lower()))


def decimal(values: list[float]) -> str:
    return f"{min(max(sum(values) / len(values), 0.0), 1.0):.3f}" if values else "0.000"


def span(offsets: Any, low: int, high: int) -> tuple[int, int]:
    """whisper's milliseconds as samples, held within `low` and `high`."""
    start, end = (min(max(int(offsets[side]) * PER_MS, low), high) for side in ("from", "to"))
    return start, end


def words_of(tokens: list[dict[str, Any]], text: str, start: int, end: int) -> list[dict[str, Any]]:
    """The line's words with their spans. A token that begins with a space
    begins a word. When the tokens do not spell the line's words, which a
    character split between tokens can cause, the line keeps none rather
    than wrong ones; a word left without a span of its own is left out."""
    groups: list[tuple[str, list[dict[str, Any]]]] = []
    for token in tokens:
        piece = token.get("text", "")
        if SPECIAL.fullmatch(piece) or not piece:
            continue
        if piece[0].isspace() or not groups:
            groups.append((piece, [token]))
        else:
            groups[-1] = (groups[-1][0] + piece, [*groups[-1][1], token])
    groups = [(piece.strip(), found) for piece, found in groups if piece.strip()]
    if [piece for piece, _ in groups] != text.split():
        return []
    words, previous = [], start
    for number, (_, found) in enumerate(groups[:MAX_WORDS], 1):
        timed = [token["offsets"] for token in found if "offsets" in token]
        if not timed:
            continue
        first, last = span({"from": timed[0]["from"], "to": timed[-1]["to"]}, previous, end)
        if last <= first:
            continue
        words.append({"word": number, "start": first, "end": last, "confidence": decimal([t["p"] for t in found])})
        previous = last
    return words


def lines_of(segments: list[dict[str, Any]], samples: int) -> tuple[list[str], list[dict[str, Any]], int]:
    """The transcript's lines, their timing, and how many segments were
    dropped: nothing said in them, a repetition, or no time inside the audio."""
    texts: list[str] = []
    timing: list[dict[str, Any]] = []
    said: list[str] = []
    dropped = previous = 0
    for segment in segments:
        text = " ".join(segment["text"].split())
        words = spoken(text)
        start, end = span(segment["offsets"], previous, samples)
        if not words or end <= start or said[-REPEATS:] == [words] * REPEATS:
            dropped += 1
            continue
        previous = start
        said.append(words)
        texts.append(text)
        tokens = [t for t in segment.get("tokens", []) if not SPECIAL.fullmatch(t.get("text", ""))]
        placed = words_of(tokens, text, start, end)
        if placed and placed[0]["word"] == 1 and placed[0]["end"] - placed[0]["start"] > LEAD:
            start = previous = placed[0]["start"] = placed[0]["end"] - LEAD
        timing.append({"line": len(texts), "start": start, "end": end, "confidence": decimal([t["p"] for t in tokens]),
                       "words": placed})
    return texts, timing, dropped


def run(command: list[str], what: str) -> None:
    done = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if done.returncode != 0:
        raise AsrError(f"{what} exited {done.returncode}: {done.stdout[-1500:].decode('utf-8', 'replace').strip()}")


def transcribe(engine: str, model: Path, source: str) -> tuple[list[dict[str, Any]], int]:
    """whisper's segments for the decoded audio, and its samples. The decoded
    copy and whisper's own answer are removed whatever happens."""
    with tempfile.TemporaryDirectory(prefix="asr-", dir=".") as scratch:
        audio, answer = Path(scratch) / "audio.wav", Path(scratch) / "answer"
        run(["ffmpeg", *(word.format(input=source, output=audio) for word in PARAMETERS["decode_arguments"])], "ffmpeg")
        with wave.open(str(audio), "rb") as reader:
            samples = reader.getnframes()
        if samples == 0:
            raise AsrError("the first audio stream decodes to no sample")
        run([engine, *PARAMETERS["arguments"], "--threads", str(PARAMETERS["threads"]), "--model", str(model),
             "--output-file", str(answer), "--file", str(audio)], "whisper-cli")
        try:
            # whisper prints a token as its bytes, which may be part of a character.
            found = json.loads(answer.with_suffix(".json").read_text(encoding="utf-8", errors="replace"), strict=False)
            return found["transcription"], samples
        except (OSError, ValueError, KeyError) as exc:
            raise AsrError(f"whisper-cli left no readable answer: {exc}") from exc


def ffmpeg_version() -> str:
    shown = subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True).stdout
    match = re.match(r"ffmpeg version (\S+)", shown)
    return match.group(1) if match else "unknown"


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("usage: asr.py <whisper-cli> <ggml-base.en.bin> <request.json>", file=sys.stderr)
        return 2
    engine, model = argv[0], Path(argv[1])
    request = json.loads(Path(argv[2]).read_text(encoding="utf-8"))
    if request.get("parameters") != PARAMETERS:
        print("asr-whisper 1 has fixed settings; the request names others", file=sys.stderr)
        return 1
    output = Path(request["output_dir"])
    try:
        weights = sha256_file(model)
        if weights != PARAMETERS["model"]["weights"]:
            raise AsrError(f"{model} is {weights}, not the pinned {PARAMETERS['model']['file']}")
        segments, samples = transcribe(engine, model, request["input"]["path"])
        texts, timing, dropped = lines_of(segments, samples)
        # whisper-cli states no version, so the program's own bits stand for one.
        software = [{"name": "whisper.cpp whisper-cli", "version": sha256_file(Path(engine).resolve())},
                    {"name": "ffmpeg", "version": ffmpeg_version()},
                    {"name": "python", "version": platform.python_version()}]
    except (AsrError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1
    # A recording in which nothing is said has one empty line and no timing.
    (output / "transcript.txt").write_text("\n".join(texts) + "\n", encoding="utf-8")
    (output / "timing.json").write_text(json.dumps({"rate": RATE, "lines": timing}), encoding="utf-8")
    (output / "result.json").write_text(json.dumps({
        "contract": "archive-extractor-result/1", "software": software, "grids": {},
        "outputs": {"transcript": {}, "timing": {}, "line_count": {"value": len(texts)},
                    "dropped": {"value": dropped}, "seconds": {"value": round(samples / RATE, 3)}}}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
