#!/usr/bin/env python3
"""The talk-vibe extractor: where people talk in a recording, by its sound
(ADR 0134).

vibe-embed (Divi19, Apache-2.0) places ten seconds of audio in the same space
as a sentence. `direction.json` holds one direction in that space: from three
sentences about people talking towards three about a band playing. A window's
score is how far it lies along it, so a low score is talk. The sentences are
fixed, so their part of the model is not needed here, only the 35 MB one for
audio.

Each window's score is averaged with those of the windows beside it, and talk
is a stretch of `shortest_windows` or more at or under `cutoff`. The scores
are kept too, so another rule can be tried without the model.

What the model hears is fixed to what was measured. The audio is decoded once
from the start, since seeking in a compressed file gives short windows. Two
windows at a time share one gain. Windows go to the model eight at a time: its
8-bit arithmetic answers a little differently for other batches.

The runner starts it with the interpreter the operator configured as
`vibe-python`, as `<python> talk_vibe.py <audio_encoder_int8.onnx>
<request.json>`. The settings are fixed: a request naming others, or a model
file that is not the pinned bits, is refused. Nothing is sent anywhere.
"""

from __future__ import annotations

import base64
import hashlib
import json
import platform
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Iterator

import numpy

RATE = 32000
WINDOW = 10                      # seconds
SAMPLES = WINDOW * RATE
PAIR = 2
BATCH = 8
THREADS = 2
SIZE = 512

# The settings, which the manifest must declare exactly.
PARAMETERS: dict[str, Any] = {
    "model": {"name": "Divi19/vibe-embed", "revision": "8732fc14f199cd3a55b373ea3891b98fc177522e",
              "file": "mn20_as/audio_encoder_int8.onnx",
              "weights": "sha256:8ab03373ced4e37538e43f7a757ee030e62eaa21801bef793e8256fe1496f697"},
    "direction": "sha256:87de940722817457a4467005fe722e06881ded9fa2c36c447ea0ec2f9e1f1ecd",
    "window_seconds": WINDOW,
    "windows_per_gain": PAIR,
    "peak_dbfs": -1,
    "batch": BATCH,
    "cutoff": "0.049309272",
    "beside": 1,
    "shortest_windows": 3,
    "threads": THREADS,
}

Model = Callable[[Any], Any]     # (windows, samples) float32 to (windows, SIZE)


class TalkError(Exception):
    pass


def sha256(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def direction() -> Any:
    held = json.loads(Path(__file__).with_name("direction.json").read_text(encoding="utf-8"))
    data = base64.b64decode(held["vector"], validate=True)
    if sha256(data) != PARAMETERS["direction"]:
        raise TalkError("direction.json does not hold the pinned direction")
    return numpy.frombuffer(data, "<f4")


def load_model(path: Path) -> tuple[Model, list[dict[str, str]]]:
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise TalkError(f"the model cannot be read ({exc}); configure vibe-model") from exc
    if sha256(data) != PARAMETERS["model"]["weights"]:
        raise TalkError(f"{path} is not the pinned {PARAMETERS['model']['file']}")
    try:
        import onnxruntime
    except ImportError as exc:
        raise TalkError(f"this interpreter has no onnxruntime ({exc}); configure vibe-python") from exc
    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = THREADS
    options.inter_op_num_threads = 1
    session = onnxruntime.InferenceSession(data, options, providers=["CPUExecutionProvider"])
    return (lambda windows: session.run(["vibe_vector"], {"audio_32k": windows})[0],
            [{"name": "onnxruntime", "version": onnxruntime.__version__}])


def windows_of(path: str) -> Iterator[Any]:
    """Every whole window's mono samples, in order; a shorter end is left out."""
    decoder = subprocess.Popen(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-threads", "1", "-i", path,
                                "-map", "0:a:0", "-ac", "1", "-ar", str(RATE), "-f", "f32le", "-"],
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
    assert decoder.stdout is not None
    try:
        # A buffered read returns fewer bytes only at the end of the stream.
        while len(data := decoder.stdout.read(4 * SAMPLES)) == 4 * SAMPLES:
            yield numpy.frombuffer(data, "<f4")
        if decoder.wait() != 0:
            raise TalkError(f"ffmpeg could not decode the recording (exit {decoder.returncode})")
    finally:
        decoder.stdout.close()
        if decoder.poll() is None:
            decoder.kill()
            decoder.wait()


def levelled(windows: list[Any]) -> Any:
    """The windows as the model takes them: each pair, from the first, made to
    peak at `peak_dbfs`."""
    out = numpy.stack(windows).astype("f4")
    for at in range(0, len(out), PAIR):
        peak = float(numpy.abs(out[at:at + PAIR]).max())
        out[at:at + PAIR] *= numpy.float32(10 ** (PARAMETERS["peak_dbfs"] / 20) / max(peak, 1e-9))
    return out


def scores_of(path: str, model: Model) -> Any:
    towards = direction()
    scores: list[Any] = []
    batch: list[Any] = []

    def flush() -> None:
        if batch:
            vectors = numpy.asarray(model(levelled(batch)), "f4")
            if vectors.shape != (len(batch), SIZE) or not numpy.isfinite(vectors).all():
                raise TalkError(f"the model answered {vectors.shape}, or a value that is not a number")
            scores.append(vectors / numpy.maximum(numpy.linalg.norm(vectors, axis=1, keepdims=True), 1e-12) @ towards)
            batch.clear()

    for window in windows_of(path):
        batch.append(window)
        if len(batch) == BATCH:
            flush()
    flush()
    return numpy.concatenate(scores).astype("<f4") if scores else numpy.zeros(0, "<f4")


def talk_in(scores: Any) -> list[dict[str, int]]:
    """Where people talk, in seconds: see the module's first lines."""
    beside, count = PARAMETERS["beside"], len(scores)
    low = [float(numpy.mean(scores[max(0, k - beside):k + beside + 1])) <= float(PARAMETERS["cutoff"])
           for k in range(count)]
    found, start = [], None
    for k in range(count + 1):
        if k < count and low[k]:
            start = k if start is None else start
        elif start is not None:
            if k - start >= PARAMETERS["shortest_windows"]:
                found.append({"start": start * WINDOW, "end": k * WINDOW})
            start = None
    return found


def ffmpeg_version() -> str:
    shown = subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True).stdout
    match = re.match(r"ffmpeg version (\S+)", shown)
    return match.group(1) if match else "unknown"


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: talk_vibe.py <audio_encoder_int8.onnx> <request.json>", file=sys.stderr)
        return 2
    request = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    if request.get("parameters") != PARAMETERS:
        print("talk-vibe 1 has fixed settings; the request names others", file=sys.stderr)
        return 1
    try:
        model, software = load_model(Path(argv[0]))
        scores = scores_of(request["input"]["path"], model)
    except TalkError as exc:
        print(f"talk-vibe: {exc}", file=sys.stderr)
        return 1
    output = Path(request["output_dir"])
    scores.tofile(output / "playing.f32")
    (output / "talk.json").write_text(json.dumps(talk_in(scores)), encoding="utf-8")
    (output / "result.json").write_text(json.dumps({
        "contract": "archive-extractor-result/1",
        "software": [*software, {"name": "numpy", "version": numpy.__version__},
                     {"name": "ffmpeg", "version": ffmpeg_version()},
                     {"name": "python", "version": platform.python_version()}],
        "grids": {"windows": {"sample_rate": RATE, "hop": SAMPLES, "frame": SAMPLES, "first_centre": SAMPLES // 2}},
        "outputs": {"playing": {"shape": [len(scores), 1]}, "talk": {}}}), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
