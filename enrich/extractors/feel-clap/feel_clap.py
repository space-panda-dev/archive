#!/usr/bin/env python3
"""The feel-clap extractor: how well plain words fit each part of a recording.

CLAP (Wu et al., ICASSP 2023) places audio and text in one space, so a clip
can be compared with a sentence such as "This is slow blues music." This
program takes a ten-second window every `every_seconds` from the start of the
recording and writes, for each, its level and its likeness to every phrase in
the parameters. It chooses no words: `enrich/feel.py` does, for any span asked
about, so moving a section's edges needs no model.

Every window is exactly `window_seconds` long. The audio is decoded once, from
the start: seeking into a compressed file can return a few milliseconds less
than asked, the model pads that with silence, and so small a gap was measured
to change scores more than the first and second phrase differ. An end shorter
than a window is left out, and so is a recording shorter than one.

The runner starts it with the interpreter the operator configured as
`clap-python` (ADR 0074), so the archive's environment never imports PyTorch,
and passes the model directory configured as `clap-model`, whose files must
have the pinned digests.

Invoked as `<clap-python> feel_clap.py <model directory> <request.json>`.
"""

from __future__ import annotations

import os

THREADS = 1
if __name__ == "__main__":
    for _name in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
        os.environ[_name] = str(THREADS)
    os.environ["HF_HUB_OFFLINE"] = "1"  # the model is a local directory; nothing is fetched

import hashlib  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
import platform  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402
from typing import Any, Iterator, Protocol, Sequence  # noqa: E402

CONTRACT = "archive-feel/1"
RATE = 48000
SILENCE_DB = -120.0
BATCH = 8

GROOVES = ["blues shuffle", "slow blues", "jazz swing", "minor swing", "bossa nova", "Latin groove", "funk groove",
           "soul groove", "reggae", "rock", "hard rock", "folk", "country", "bluegrass", "ambient", "disco", "ballad",
           "waltz", "gospel", "R&B", "psychedelic jam", "free improvisation"]
MOODS = ["upbeat", "mellow", "soulful", "dark", "melancholy", "dreamy", "aggressive", "laid-back", "tense", "joyful",
         "driving", "gentle"]

# The settings, which the manifest must declare exactly.
PARAMETERS: dict[str, Any] = {
    "model": {"name": "laion/larger_clap_music_and_speech", "revision": "195c3a3e68faebb3e2088b9a79e79b43ddbda76b",
              "files": {
                  "pytorch_model.bin": "sha256:b73c5e596fda5b29b522a1ab3f0842977fe2b147bf8b78c2ec5f7ae6267038a1",
                  "config.json": "sha256:04733de73869ed861b469b275a0f31d04a7004f578234bcc3d080fd38da6c4db",
                  "preprocessor_config.json":
                      "sha256:9739f58296aa6f9ac18008fd0150fb2649bc554985fbde86d0a4041c882ac753",
                  "tokenizer.json": "sha256:dc239041d98de27ffc3975473a1a23e3db4c937b23c138c38bbc66588bd247e5",
                  "tokenizer_config.json": "sha256:e2eb445cfdbf4711de620cbdf10478b0423950799e85652d9f28da47066ab86d",
                  "special_tokens_map.json": "sha256:06e405a36dfe4b9604f484f6a1e619af1a7f7d09e34a8555eb0b77b66318067f",
                  "vocab.json": "sha256:ed19656ea1707df69134c4af35c8ceda2cc9860bf2c3495026153a133670ab5e",
                  "merges.txt": "sha256:1ce1664773c50f3e0cc8842619a93edc4624525b728b188a9e0be33b7726adc5"}},
    "window_seconds": 10,
    "every_seconds": 20,
    "groove": {"sentence": "This is {} music.", "words": GROOVES},
    "mood": {"sentence": "This music sounds {}.", "words": MOODS},
    "device": "cpu",
    "threads": THREADS,
}


class FeelError(Exception):
    pass


class Model(Protocol):
    """`likeness` gives, for each window, its cosine likeness to each sentence."""
    software: list[dict[str, str]]

    def likeness(self, windows: Sequence[Any], sentences: Sequence[str]) -> Sequence[Sequence[float]]: ...


def sha256_file(path: Path) -> str:
    hasher = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 22), b""):
            hasher.update(block)
    return "sha256:" + hasher.hexdigest()


class Clap:
    def __init__(self, directory: Path):
        import numpy
        import torch
        import transformers

        torch.set_num_threads(THREADS)
        self.torch = torch
        # The pinned weights file, never another format lying beside it.
        self.model = transformers.ClapModel.from_pretrained(directory, use_safetensors=False).eval()
        self.processor = transformers.ClapProcessor.from_pretrained(directory)
        self.text: tuple[tuple[str, ...], Any] | None = None
        self.software = [{"name": "torch", "version": torch.__version__},
                         {"name": "transformers", "version": transformers.__version__},
                         {"name": "numpy", "version": numpy.__version__},
                         {"name": "python", "version": platform.python_version()}]

    def _unit(self, features: Any) -> Any:
        # transformers 5 answers an object, earlier versions the tensor itself.
        vectors = features if self.torch.is_tensor(features) else features.pooler_output
        return vectors / vectors.norm(dim=-1, keepdim=True)

    def likeness(self, windows: Sequence[Any], sentences: Sequence[str]) -> Sequence[Sequence[float]]:
        with self.torch.inference_mode():
            if self.text is None or self.text[0] != tuple(sentences):
                tokens = self.processor.tokenizer(list(sentences), padding=True, return_tensors="pt")
                self.text = (tuple(sentences), self._unit(self.model.get_text_features(**tokens)))
            sound = self.processor.feature_extractor(list(windows), sampling_rate=RATE, return_tensors="pt")
            return (self._unit(self.model.get_audio_features(**sound)) @ self.text[1].T).tolist()


def load_model(directory: Path) -> Model:
    for name, digest in PARAMETERS["model"]["files"].items():
        path = directory / name
        if not path.is_file():
            raise FeelError(f"no {name} in {directory}; configure clap-model")
        if sha256_file(path) != digest:
            raise FeelError(f"{path} is not the pinned file {digest}")
    try:
        return Clap(directory)
    except ImportError as exc:
        raise FeelError(f"this interpreter cannot load CLAP ({exc}); configure clap-python") from exc


def read_exactly(stream: Any, size: int) -> bytes:
    """`size` bytes, or fewer only at the end of the stream."""
    parts = []
    while size:
        part = stream.read(size)
        if not part:
            break
        parts.append(part)
        size -= len(part)
    return b"".join(parts)


def windows_of(path: str) -> Iterator[tuple[int, Any]]:
    """Each whole window's start in seconds and its mono samples."""
    import numpy
    window, every = PARAMETERS["window_seconds"], PARAMETERS["every_seconds"]
    decoder = subprocess.Popen(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-threads", "1", "-i", path,
                                "-map", "0:a:0", "-ac", "1", "-ar", str(RATE), "-f", "f32le", "-"],
                               stdout=subprocess.PIPE)
    assert decoder.stdout is not None
    at, size = 0, window * RATE * 4
    try:
        while len(data := read_exactly(decoder.stdout, size)) == size:
            yield at, numpy.frombuffer(data, "<f4")
            read_exactly(decoder.stdout, (every - window) * RATE * 4)
            at += every
        if decoder.wait() != 0:
            raise FeelError(f"ffmpeg could not decode the recording (exit {decoder.returncode})")
    finally:
        decoder.stdout.close()
        if decoder.poll() is None:
            decoder.kill()
            decoder.wait()


def level_db(samples: Any) -> float:
    power = float((samples.astype("f8") ** 2).mean())
    return round(max(SILENCE_DB, 10 * math.log10(power)), 1) if power > 0 else SILENCE_DB


def measure(path: str, model: Model) -> dict[str, Any]:
    phrases = [{"kind": kind, "word": word} for kind in ("mood", "groove") for word in PARAMETERS[kind]["words"]]
    sentences = [PARAMETERS[phrase["kind"]]["sentence"].format(phrase["word"]) for phrase in phrases]
    measured: list[dict[str, Any]] = []
    batch: list[tuple[int, Any]] = []

    def flush() -> None:
        if batch:
            scores = model.likeness([samples for _, samples in batch], sentences)
            measured.extend({"at": at, "level_db": level_db(samples), "scores": [round(float(s), 5) for s in row]}
                            for (at, samples), row in zip(batch, scores, strict=True))
            batch.clear()

    for item in windows_of(path):
        batch.append(item)
        if len(batch) == BATCH:
            flush()
    flush()
    return {"contract": CONTRACT, "window_seconds": PARAMETERS["window_seconds"],
            "every_seconds": PARAMETERS["every_seconds"], "phrases": phrases, "windows": measured}


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: feel_clap.py <model directory> <request.json>", file=sys.stderr)
        return 2
    request = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    if request.get("parameters") != PARAMETERS:
        print("feel-clap 1 has fixed settings; the request names others", file=sys.stderr)
        return 1
    try:
        model = load_model(Path(argv[0]))
        feel = measure(request["input"]["path"], model)
    except FeelError as exc:
        print(f"feel-clap: {exc}", file=sys.stderr)
        return 1
    output = Path(request["output_dir"])
    (output / "feel.json").write_text(json.dumps(feel, separators=(",", ":")), encoding="utf-8")
    (output / "result.json").write_text(json.dumps({
        "contract": "archive-extractor-result/1", "software": model.software, "grids": {},
        "outputs": {"feel": {}, "window_count": {"value": len(feel["windows"])}}}), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
