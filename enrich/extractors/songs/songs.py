"""The songs extractor: where songs start and end in a long recording.

It cuts where the level dips or steps against the playing nearby. "Nearby" is
the `near_seconds` before a moment and the `near_seconds` after it, each
summed up by its `playing_percentile` level. No level of the whole recording
is used, so a quiet song on a loud recording is judged like any other.

- A dip is a pause: the level is below the playing on both sides.
- A step is a change of level that lasts: one side is louder than the other,
  as where a loud song meets a quiet one, or talk.

Either one cuts when its size in dB, plus what the change of notes across it
is worth (at most `notes_db`), reaches `cut_db`. Every stretch between cuts of
at least `shortest_seconds` is offered, however quiet: a missed song costs a
person more than an offer too many. For the same reason long talk or noodling
is offered as a song.

Requires numpy; `frames` and `tonal` decode, this does not."""

from __future__ import annotations

import json
import platform
import sys
from pathlib import Path
from typing import Any, Iterator

import numpy

PARAMETERS = ("near_seconds", "smooth_seconds", "playing_percentile", "cut_db", "notes_db", "shortest_seconds")
TYPES = {"f32": "<f4", "u8": "u1"}


class SongsError(Exception):
    pass


def checked(parameters: dict[str, Any]) -> dict[str, int]:
    if set(parameters) != set(PARAMETERS):
        raise SongsError(f"songs takes exactly the parameters {', '.join(PARAMETERS)}, not "
                         f"{', '.join(sorted(parameters))}")
    for name, value in parameters.items():
        if type(value) is not int or value < 0:
            raise SongsError(f"{name} must be a whole number, zero or more, not {value!r}")
    if parameters["near_seconds"] < 1 or parameters["smooth_seconds"] % 2 != 1 \
            or parameters["playing_percentile"] > 100:
        raise SongsError("near_seconds must be at least 1, smooth_seconds odd, and playing_percentile at most 100")
    return parameters


def series(needs: dict[str, Any], name: str) -> tuple[numpy.ndarray, numpy.ndarray]:
    """A needed series: each frame's centre in seconds, and its values."""
    need = needs[name]
    grid = need["grid"]
    values = numpy.fromfile(need["path"], TYPES[need["dtype"]]).reshape(need["shape"]).astype(float)
    return (numpy.arange(len(values)) * grid["hop"] + grid["first_centre"]) / grid["sample_rate"], values


def by_second(times: numpy.ndarray, level: numpy.ndarray) -> numpy.ndarray:
    """The level in dB, one value a second."""
    second, seconds = times.astype(int), max(1, int(times[-1])) if len(times) else 1
    inside = second < seconds
    power = numpy.bincount(second[inside], 10 ** (level.ravel()[inside] / 10), seconds)
    return 10 * numpy.log10(power / numpy.maximum(numpy.bincount(second[inside], minlength=seconds), 1) + 1e-12)


def sides(level: numpy.ndarray, p: dict[str, int]) -> tuple[numpy.ndarray, numpy.ndarray]:
    """The playing before each second and after it; at an end, the one side
    there is."""
    near = p["near_seconds"]
    windows = numpy.lib.stride_tricks.sliding_window_view(
        numpy.pad(level, near, constant_values=numpy.nan), near)
    # seen[k] is the near seconds up to and with second k.
    seen = numpy.nanpercentile(windows[1:-1], p["playing_percentile"], axis=1)
    before, after = seen[:len(level) - 1], seen[near:]
    return numpy.r_[after[:1], before], numpy.r_[after, before[-1:]]


def runs(mask: numpy.ndarray) -> Iterator[tuple[int, int]]:
    edges = numpy.flatnonzero(numpy.diff(numpy.r_[0, mask, 0])).tolist()
    return zip(edges[0::2], edges[1::2])


def decide(level: numpy.ndarray, chroma: tuple[numpy.ndarray, numpy.ndarray], p: dict[str, int]
           ) -> tuple[list[tuple[float, float]], list[str]]:
    """The songs as (start, end) in seconds, and a line of reason for each
    decision."""
    if len(level) < 2:
        return [(0.0, 1.0)], ["0-1: offered, too short to judge"]
    times, notes = chroma

    def evidence(size: float, start: int, end: int) -> float:
        a, b = (notes[(times >= low) & (times < high)].sum(axis=0)
                for low, high in ((start - p["near_seconds"], start), (end, end + p["near_seconds"])))
        if not (a.any() and b.any()):  # no notes heard on one side: no evidence from them
            return size
        a, b = (v / v.sum() - 1 / 12 for v in (a, b))
        return size + p["notes_db"] * min(1, 1 - a @ b / (numpy.linalg.norm(a) * numpy.linalg.norm(b) + 1e-9))

    before, after = sides(level, p)
    smooth = numpy.median(numpy.lib.stride_tricks.sliding_window_view(
        numpy.pad(level, p["smooth_seconds"] // 2, mode="edge"), p["smooth_seconds"]), axis=1)
    dip, step = numpy.minimum(before, after) - smooth, abs(before - after)
    worth = p["cut_db"] - p["notes_db"]  # less than this cannot reach a cut whatever the notes do
    found = [("dip", a, b, dip[a:b].max()) for a, b in runs(dip >= worth)]
    for a, b in runs(step >= worth):
        at = a + int(step[a:b].argmax())
        found.append(("step", at, at, step[at]))
    cuts, reasons = [], []
    for kind, a, b, size in sorted(found, key=lambda f: f[1:3]):
        total = evidence(size, a, b)
        if total >= p["cut_db"]:
            cuts.append((a, b))
        reasons.append(f"{a}-{b}: {kind} of {size:.1f} dB, {total:.1f} with the notes: "
                       f"{'cut' if total >= p['cut_db'] else 'no cut'}")

    whole, start = [], 0
    for a, b in [*cuts, (len(level), len(level))]:
        if a > start:
            whole.append((start, a))
        start = max(start, b)
    songs = [s for s in whole if s[1] - s[0] >= p["shortest_seconds"]]
    if not songs and whole:  # a recording of one short song still gets an offer
        songs = [max(whole, key=lambda s: s[1] - s[0])]
    reasons += [f"{s[0]}-{s[1]}: {'offered' if s in songs else 'left out'}, {s[1] - s[0]} s long" for s in whole]
    return [(float(a), float(b)) for a, b in songs], reasons


def main(path: str) -> int:
    request = json.loads(Path(path).read_text(encoding="utf-8"))
    needs, out = request["needs"], Path(request["output_dir"])
    try:
        parameters = checked(request["parameters"])
    except SongsError as exc:
        print(exc, file=sys.stderr)
        return 1
    songs, reasons = decide(by_second(*series(needs, "frames/rms_db")), series(needs, "tonal/chroma"), parameters)
    (out / "songs.json").write_text(json.dumps([{"start": a, "end": b} for a, b in songs]), encoding="utf-8")
    (out / "reasons.txt").write_text("\n".join(reasons) + "\n", encoding="utf-8")
    (out / "result.json").write_text(json.dumps({
        "contract": "archive-extractor-result/1", "outputs": {"songs": {}, "reasons": {}},
        "software": [{"name": "python", "version": platform.python_version()},
                     {"name": "numpy", "version": numpy.__version__}]}), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
