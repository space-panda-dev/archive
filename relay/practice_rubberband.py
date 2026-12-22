#!/usr/bin/env python3
"""Renderer `practice-rubberband` version 1 (ADR 0089): one practice render
from the stems a practice request names.

The relay runs it as `practice_rubberband.py <input.json> <output.flac>`
(`relay/practice.py`), the input holding the checked request, each stem's
path, and the stems to pitch-shift. It needs `ffmpeg` and Rubber Band's
`rubberband` program, version 3 or later, on PATH.

- Each stem is decoded at its own rate and multiplied by its gain. The stems
  that are pitch-shifted are summed and the others are summed apart, so drums
  are stretched and never shifted (D11.4).
- Rubber Band's finer engine, reading the whole file, shifts and stretches
  each sum. It keeps the start, and the length to a sample, which "the same
  musical position" needs; its real-time mode, which ffmpeg's filter uses,
  put onsets tens of milliseconds late at half speed. A sum that neither
  moves nor stretches is not touched.
- The result is written as 16-bit FLAC. When its peak would clip, the whole
  file is turned down by one constant gain to just under full scale, so the
  balance the person chose is kept; it is never turned up.

The version stands for this code: a change that can alter a render's sound is
a new version (ADR 0073's rule). Standard library only.
"""

from __future__ import annotations

import json
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

ID = "practice-rubberband"
VERSION = "1"
# Full scale less this many decibels is where a render that would clip peaks.
HEADROOM_DB = 0.1


class RenderError(Exception):
    pass


def _run(command: list[str]) -> str:
    done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True)
    if done.returncode != 0:
        raise RenderError(f"{Path(command[0]).name} exited {done.returncode}: {done.stderr.strip()[-400:]}")
    return done.stderr


def _program(name: str) -> str:
    found = shutil.which(name)
    if found is None:
        raise RenderError(f"no {name} on PATH")
    return found


def _mix(ffmpeg: str, level: str, inputs: list[tuple[Path, str]], after: str, output: list[str]) -> str:
    """Sum the inputs, each through its own filter, then `after`."""
    graph = [f"[{n}:a:0]{own}[s{n}]" for n, (_, own) in enumerate(inputs)]
    graph.append("".join(f"[s{n}]" for n in range(len(inputs)))
                 + f"amix=inputs={len(inputs)}:normalize=0:duration=longest{after}[out]")
    return _run([ffmpeg, "-nostdin", "-hide_banner", "-nostats", "-loglevel", level, "-y",
                 *[item for path, _ in inputs for item in ("-i", str(path))],
                 "-filter_complex", ";".join(graph), "-map", "[out]", "-map_metadata", "-1", "-bitexact", *output])


def _peak_db(measured: str) -> float:
    """The peak, in dB of full scale, that ffmpeg's astats filter reported."""
    found = re.findall(r"Peak level dB: (-?inf|-?[0-9.]+)", measured)
    if not found:
        raise RenderError("ffmpeg reported no peak level")
    return float(found[-1])


def render(given: dict[str, Any], output: Path) -> None:
    request = given["request"]
    if request["renderer"] != {"id": ID, "version": VERSION}:
        raise RenderError(f"this is {ID} version {VERSION}, not {request['renderer']}")
    ffmpeg, rubberband = _program("ffmpeg"), _program("rubberband")
    speed, semitones = request["speed"], request["semitones"]
    shifted = set(given["shifted"]) if semitones else set()
    # The working files are 32-bit float and can be large, so they are made
    # beside the output, on the disk that must hold the render anyway.
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".practice-") as scratch:
        def part(name: str, stems: list[str], pitch: int) -> Path:
            summed = Path(scratch) / f"{name}.wav"
            # RF64: a WAV whose size may pass 4 GiB, which float audio does within hours.
            _mix(ffmpeg, "error", [(Path(given["inputs"][s]), f"volume={request['gains'][s]}/100") for s in stems], "",
                 ["-c:a", "pcm_f32le", "-rf64", "always", str(summed)])
            if not pitch and speed == 100:
                return summed
            moved = Path(scratch) / f"{name}-moved.wav"
            _run([rubberband, "--fine", "--quiet", "--time", repr(100 / speed), "--pitch", str(pitch),
                  str(summed), str(moved)])
            summed.unlink()
            return moved

        # Rubber Band is most of the work and uses one core, so the two sums run together.
        with ThreadPoolExecutor() as pool:
            parts = [job.result() for job in [
                pool.submit(part, name, stems, pitch)
                for name, stems, pitch in (("shifted", sorted(shifted), semitones),
                                           ("unshifted", sorted(set(request["gains"]) - shifted), 0)) if stems]]
        inputs = [(path, "anull") for path in parts]
        peak = _peak_db(_mix(ffmpeg, "info", inputs, ",astats=measure_perchannel=none:measure_overall=Peak_level",
                             ["-f", "null", "-"]))
        over = peak + HEADROOM_DB
        _mix(ffmpeg, "error", inputs, f",volume={-over:.4f}dB" if over > 0 else "",
             ["-c:a", "flac", "-sample_fmt", "s16", "-f", "flac", str(output)])


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: practice_rubberband.py <input.json> <output.flac>", file=sys.stderr)
        return 2
    # The relay stops a render that ran too long with SIGTERM; leaving by an
    # exception removes the working files.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    try:
        render(json.loads(Path(argv[0]).read_text(encoding="utf-8")), Path(argv[1]))
    except (RenderError, OSError, ValueError, KeyError) as error:
        print(f"{ID}: {error if isinstance(error, RenderError) else repr(error)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
