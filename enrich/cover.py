"""Cover similarity: Essentia's profiles, the quarter-rate distance, and the
bit-exact port of Essentia's distance (ADR 0071, amendment of 2026-10-18).

A tool, not an Archive client: it takes audio and returns plain numbers.
`windows.py` searches a recording with these measures, and `enrich
match-windows` reads the archive and proposes what it finds.

The profiles are the V2 system's measure:

1. ffmpeg decodes a span to mono 16-bit PCM at 22,050 Hz, which is divided by
   32,768. This is exactly what the V2 system's loader read from the WAV
   file ffmpeg wrote for it.
2. Frames of 4,096 samples with a hop of 2,048, as Essentia's frame
   generator cuts them, each through a Blackman-Harris 62 dB window, the
   magnitude spectrum, spectral peaks, and a pitch-class profile (HPCP).
   `measure_whole` measures a whole recording that way in blocks, so memory
   holds the profiles and one block, not the audio.

Two distances compare profiles:

- **The exact distance** (`Analyser.distance`): `ChromaCrossSimilarity` with
  the optimal transposition index, then `CoverSongSimilarity` with the
  serra09 alignment and the asymmetric distance, in both directions, the
  smaller kept. The cross-similarity is Essentia's, reproduced bit for bit in
  NumPy; its dot products are summed once and serve both directions. The
  alignment is Essentia's recurrence ported to NumPy (`serra09`), which
  answers Essentia's scores and distances to the bit; `alignment` says where
  in the matrix the best alignment lies.
- **The quarter-rate distance** (`QuarterRate`): the profiles averaged over
  groups of 4 frames, float32 stack distances from one matrix product, exact
  order statistics, and the same serra09; about a hundred times cheaper. Its
  low bits depend on the BLAS library numpy uses, which `software` names.

A score is a distance rounded half to even to four places. Lower is closer.

Only Essentia 2.1b6.dev1438 is accepted: every threshold was fitted on
profiles it measured, and another build is another method version.

`cover.py [--bank <dir>] <query> <reference>...` prints the exact distance of
each whole file, under the `archive-enrich/essentia-serra09` method. With
`--bank`, a file's profiles come from the feature bank's `frames/hpcp` when it
holds them, and are measured otherwise; they are the same bits either way
(ADR 0074).
"""

from __future__ import annotations

import ctypes
import importlib.metadata
import json
import math
import os
import platform
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal
from pathlib import Path
from typing import Any, Sequence

# The quarter-rate distance's float32 matrix products run on one BLAS thread
# in every process, as its cost and its answers were measured. A BLAS library
# reads its thread count when it loads, so this must happen before numpy is
# imported; the variables are inherited by every worker process. `software`
# refuses to name a run whose BLAS was loaded before the pin.
BLAS_THREAD_VARIABLES = ("OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS")
_BLAS_PINNED_AT_LOAD = "numpy" not in sys.modules or all(os.environ.get(v) == "1" for v in BLAS_THREAD_VARIABLES)
for _variable in BLAS_THREAD_VARIABLES:
    os.environ[_variable] = "1"

import numpy  # noqa: E402

AGENT = "pkg:generic/archive-enrich-cover@0.2.0"
# The window matcher's method (ADR 0072, amendments of 2026-10-18 and, for
# version 2, 2026-12-22).
METHOD_ID = "archive-enrich/whole-recording-serra09"
METHOD_VERSION = "2"
QUARTER_RATE_SCALE = "archive-enrich/whole-recording-serra09/quarter-rate-distance"
# Essentia's distance: the scale of a confirmed near tie, and the method
# `cover.py <query> <reference>...` prints under.
EXACT_METHOD_ID = "archive-enrich/essentia-serra09"
EXACT_METHOD_VERSION = "1"
EXACT_SCALE = "archive-enrich/essentia-serra09/smaller-asymmetric-distance"
DIRECTION = "lower_is_closer"
ESSENTIA_BUILD = "2.1b6.dev1438"

# Settings, as decimal text where a value is not an integer: canonical JSON
# holds no floating-point numbers, and the text is what a run records.
# The profiles' settings are the V2 system's; none may change without a new
# method version and a new calibration.
ANALYSIS: dict[str, Any] = {
    "analysis_rate": 22050,
    "frame_size": 4096,
    "hop_size": 2048,
    "windowing": {"type": "blackmanharris62"},
    "spectral_peaks": {"orderBy": "magnitude", "magnitudeThreshold": "0.00001", "minFrequency": 40,
                       "maxFrequency": 5000, "maxPeaks": 10000},
    "hpcp": {},
    "chroma_cross_similarity": {"oti": True, "otiBinary": False, "binarizePercentile": "0.095",
                                "frameStackSize": 9},
    "cover_song_similarity": {"distanceType": "asymmetric", "alignmentType": "serra09"},
    "score_places": 4,
}
# The whole-recording search (windows.py; ADR 0072, amendment of 2026-10-18).
# The hit distance, the suggestion distance, and the near-tie margin were
# chosen on the calibration workset's 98 accepted occurrences and are on the
# quarter-rate scale (the operator set the margin to 0.02 on 2026-10-18); the exact suggestion distance is the V2 system's, one
# false positive in 2,779 controlled pairs of the operator's own recordings.
SEARCH: dict[str, Any] = {
    "span_classes": ["music", "unknown"],
    "quarter_rate_frames": 4,
    "chunk_length": "2",
    "chunk_hop": "1",
    "alignments_per_chunk": 2,
    "hit_distance": "0.20",
    "works_per_region": 5,
    "works_per_window": 8,
    "suggestion_distance": "0.118",
    "near_tie_margin": "0.02",
    "exact_suggestion_distance": "0.08",
    "prefilter_retention": "0.5",
}
_FLOAT_OPTIONS = {"magnitudeThreshold", "binarizePercentile"}


class CoverError(Exception):
    """Audio could not be read or analysed, or Essentia is not the pinned
    build, so nothing is measured."""


class TooShort(CoverError):
    """The audio is too short for the alignment to find anything."""


def decode_arguments(path: str, start: int | str, end: int | str) -> list[str]:
    """The ffmpeg arguments after the program name: the file's first audio
    stream, trimmed to `[start, end)` in samples at its own rate, downmixed
    to mono and resampled to the analysis rate, as 16-bit samples on standard
    output."""
    return ["-nostdin", "-hide_banner", "-nostats", "-loglevel", "error", "-i", path, "-map", "0:a:0",
            "-af", f"atrim=start_sample={start}:end_sample={end},asetpts=PTS-STARTPTS",
            "-ac", "1", "-ar", str(ANALYSIS["analysis_rate"]), "-c:a", "pcm_s16le", "-f", "s16le", "-"]


def parameters() -> dict[str, Any]:
    """The run's configuration (ADR 0006): the measure, the decoder
    invocation, and the search. Every leaf is read by the code."""
    return {**ANALYSIS, "decoder": "ffmpeg", "decode_arguments": decode_arguments("{input}", "{start}", "{end}"),
            "sample_scale": 32768, "search": SEARCH}


def essentia_module() -> Any:
    """`essentia.standard`, refused unless it is the pinned build."""
    try:
        import essentia
        # Its info log would otherwise print a line on stderr at import (on
        # Linux), ahead of the one JSON answer a command writes there.
        essentia.log.infoActive = False
        import essentia.standard as standard
        installed = importlib.metadata.version("essentia")
    except (ImportError, importlib.metadata.PackageNotFoundError) as exc:
        raise CoverError(f"Essentia is not importable here ({exc}); install enrich/requirements-match.txt "
                         "under CPython 3.14 (ADR 0071)") from exc
    if installed != ESSENTIA_BUILD:
        raise CoverError(f"Essentia {installed} is installed, but the method is calibrated with "
                         f"{ESSENTIA_BUILD} (ADR 0071)")
    return standard


def profile_software() -> tuple[tuple[str, str], ...]:
    """The libraries the profiles and the exact distance depend on, as
    installed now."""
    essentia_module()
    return (("essentia", importlib.metadata.version("essentia")), ("numpy", numpy.__version__))


def blas() -> tuple[str, str]:
    """The BLAS library numpy was built with, which the quarter-rate
    distance's float32 matrix products depend on, and its version. Accelerate
    reports none, so the macOS release that ships it stands in."""
    found = numpy.show_config(mode="dicts")["Build Dependencies"]["blas"]
    name, version = str(found.get("name", "unknown")), str(found.get("version", "unknown"))
    if name == "accelerate" and version == "unknown" and platform.mac_ver()[0]:
        version = "macOS " + platform.mac_ver()[0]
    return name, version


def _openblas_runtime() -> tuple[str, int] | None:
    """The kernel OpenBLAS chose for this CPU and its thread count, asked of
    the library numpy loaded, or None when it cannot be found. OpenBLAS
    built for several CPUs picks its kernels when it loads."""
    libraries = Path(numpy.__file__).resolve().parent.parent / "numpy.libs"
    for path in sorted(libraries.glob("lib*openblas*.so*")):
        try:
            library = ctypes.CDLL(str(path))
        except OSError:
            continue
        for prefix, suffix in (("scipy_", "64_"), ("scipy_", ""), ("", "64_"), ("", "")):
            corename = getattr(library, f"{prefix}openblas_get_corename{suffix}", None)
            threads = getattr(library, f"{prefix}openblas_get_num_threads{suffix}", None)
            if corename is not None and threads is not None:
                corename.restype = ctypes.c_char_p
                return corename().decode("ascii", "replace"), int(threads())
    return None


def _cpu_brand() -> str | None:
    """The CPU's model, as macOS names it, or None."""
    try:
        completed = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True,
                                   timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if completed.returncode != 0:
        return None
    return completed.stdout.strip() or None


def blas_runtime() -> str:
    """What else the BLAS library's float32 products depend on: the kernel it
    runs (OpenBLAS's runtime choice, or the CPU model for Accelerate, which
    picks its own), and the one thread every process uses. "unknown kernel"
    is recorded where the kernel cannot be asked. Refused when numpy loaded
    BLAS before this module pinned its threads."""
    if not _BLAS_PINNED_AT_LOAD:
        raise CoverError("numpy was imported before cover.py pinned BLAS to one thread; import cover first, or set "
                         + ", ".join(f"{v}=1" for v in BLAS_THREAD_VARIABLES))
    name = blas()[0]
    kernel = None
    if "openblas" in name:
        found = _openblas_runtime()
        if found is not None:
            kernel, threads = found
            if threads != 1:
                raise CoverError(f"OpenBLAS runs {threads} threads; the matcher is measured with one")
    elif name == "accelerate":
        kernel = _cpu_brand()
    kernel = kernel or f"unknown kernel on {platform.machine() or 'an unknown machine'}"
    return f"{kernel}, 1 thread"[:100]


def software() -> tuple[tuple[str, str], ...]:
    """The libraries the window matcher's answers depend on, as installed
    now: the profiles', the BLAS library's, and how BLAS runs."""
    return (*profile_software(), blas(), ("blas-runtime", blas_runtime()))


def rounded(distance: float) -> Decimal:
    """A distance as the score text's value: the float's exact value, rounded
    half to even to the score's places."""
    if not math.isfinite(distance) or distance < 0:
        raise CoverError(f"Essentia answered a distance of {distance}")
    return Decimal(distance).quantize(Decimal(1).scaleb(-ANALYSIS["score_places"]), rounding=ROUND_HALF_EVEN)


# -- audio -------------------------------------------------------------------

@dataclass(frozen=True)
class Piece:
    """A span of one file's first audio stream, in samples at `sample_rate`."""
    path: Path
    start_sample: int
    end_sample: int
    sample_rate: int


def stream_rate(path: Path, ffprobe: str = "ffprobe") -> int:
    try:
        completed = subprocess.run([ffprobe, "-v", "error", "-select_streams", "a:0", "-show_entries",
                                    "stream=sample_rate", "-of", "json", str(path)],
                                   stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace")
    except OSError as exc:
        raise CoverError(f"ffprobe could not run: {exc}") from exc
    try:
        streams = json.loads(completed.stdout)["streams"]
        rate = int(streams[0]["sample_rate"]) if streams else None
    except (ValueError, KeyError, TypeError, IndexError):
        raise CoverError(f"ffprobe could not read {path}: {completed.stderr.strip()[:300]}") from None
    if completed.returncode != 0 or rate is None:
        raise CoverError(f"{path} has no audio stream")
    return rate


def decode(piece: Piece, ffmpeg: str = "ffmpeg", ffprobe: str = "ffprobe") -> numpy.ndarray:
    """The piece's samples, mono, at the analysis rate. A piece whose rate is
    not its file's, or that runs past the file's end, is refused: the span
    would not denote the audio it names."""
    if not 0 <= piece.start_sample < piece.end_sample:
        raise CoverError(f"span {piece.start_sample}..{piece.end_sample} of {piece.path} is empty")
    rate = stream_rate(piece.path, ffprobe)
    if rate != piece.sample_rate:
        raise CoverError(f"{piece.path} is sampled at {rate} Hz, but its span is in samples at {piece.sample_rate} Hz")
    try:
        completed = subprocess.run([ffmpeg, *decode_arguments(str(piece.path), piece.start_sample, piece.end_sample)],
                                   stdin=subprocess.DEVNULL, capture_output=True)
    except OSError as exc:
        raise CoverError(f"ffmpeg could not run: {exc}") from exc
    if completed.returncode != 0:
        raise CoverError(f"ffmpeg could not decode {piece.path}: "
                         f"{completed.stderr.decode('utf-8', 'replace').strip()[:300]}")
    samples = numpy.frombuffer(completed.stdout, dtype="<i2").astype(numpy.float32) / numpy.float32(32768)
    # The resampler may round the length by a sample; a span past the end
    # of the audio is short by far more.
    wanted = (piece.end_sample - piece.start_sample) * ANALYSIS["analysis_rate"] / piece.sample_rate
    if abs(len(samples) - wanted) > 1:
        raise CoverError(f"span {piece.start_sample}..{piece.end_sample} of {piece.path} runs past its audio "
                         f"({len(samples)} of about {round(wanted)} samples decoded)")
    return samples


def load(pieces: Sequence[Piece], ffmpeg: str = "ffmpeg", ffprobe: str = "ffprobe") -> numpy.ndarray:
    if not pieces:
        raise CoverError("no audio to analyse")
    return numpy.concatenate([decode(piece, ffmpeg, ffprobe) for piece in pieces])


# -- the measure -------------------------------------------------------------

@dataclass(frozen=True)
class Features:
    """One span's pitch-class profiles, a (frames, 12) array, and their mean,
    which the prefilter compares."""
    profiles: numpy.ndarray
    mean: tuple[float, ...]


def _options(options: dict[str, Any]) -> dict[str, Any]:
    return {key: float(value) if key in _FLOAT_OPTIONS else value for key, value in options.items()}


# -- the cross-similarity ----------------------------------------------------
#
# Essentia's ChromaCrossSimilarity, as the method configures it, in NumPy
# (src/algorithms/highlevel/chromacrosssimilarity.cpp and essentiamath.h).
# Every step keeps Essentia's arithmetic, so the matrices are the same bits:
#
# - The transposition index: each profile's frames summed in float32, frame
#   by frame, divided by the largest bin, and the reference's sum rotated by
#   0 to 12 bins; the first largest dot product wins and the reference's
#   frames are rotated by it.
# - Nine consecutive frames stack into one vector; a profile of n frames has
#   n - 9 stacks, and fewer than ten frames are refused.
# - The distance of two stacks is the square root, in float32, of
#   x.x - 2 x.y + y.y, each dot product a sum in double of float32 products,
#   rounded to float32.
# - A cell is 1 when its distance is at most the 9.5th percentile of its
#   column and of its row, the percentile interpolated in float32 as
#   Essentia's `percentile` does (which answers 0 when its index is whole).
#
# The cross dot products are summed per frame and then per stack, not in
# Essentia's order. All products are non-negative, so both sums lie within
# 2^-45 of the exact one, relative; wherever that interval could round to
# two float32 values, the dot product is summed again in Essentia's order.
#
# The bits have been compared only with the pinned macOS arm64 wheel. The
# x86_64 Linux wheel is another compilation of the same float32 arithmetic,
# and whether its compiler fused any of it (such as the percentile's two
# products into one) has not been checked.

_STACK = ANALYSIS["chroma_cross_similarity"]["frameStackSize"]
_BINS = 12
_TOLERANCE = 2.0 ** -43
_PERCENTILE = numpy.float32(numpy.float32(float(ANALYSIS["chroma_cross_similarity"]["binarizePercentile"]))
                            * numpy.float32(100))


def _ordered_dot(x: numpy.ndarray, y: numpy.ndarray) -> numpy.ndarray:
    """Essentia's dot product along the last axis: float32 products added
    in order to a double, rounded to float32."""
    products = (x * y).astype(numpy.float32)
    total = numpy.zeros(products.shape[:-1])
    for index in range(products.shape[-1]):
        total += products[..., index]
    return total.astype(numpy.float32)


def transposition_index(query: numpy.ndarray, reference: numpy.ndarray) -> int:
    """The bins to rotate the reference's frames by (Essentia's
    `optimalTranspositionIndex`, twelve shifts)."""
    def global_chroma(profiles: numpy.ndarray) -> numpy.ndarray:
        summed = numpy.add.accumulate(profiles, axis=0, dtype=numpy.float32)[-1]
        largest = summed.max()
        return summed / largest if largest != 0 else summed
    a, b = global_chroma(query), global_chroma(reference)
    values = _ordered_dot(a, numpy.stack([numpy.roll(b, shift) for shift in range(_BINS + 1)]))
    return int(numpy.argmax(values))


def _stacks(profiles: numpy.ndarray) -> numpy.ndarray:
    count = len(profiles) - _STACK
    return numpy.concatenate([profiles[offset:offset + count] for offset in range(_STACK)], axis=1)


def _cross_dots(query: numpy.ndarray, reference: numpy.ndarray) -> tuple[numpy.ndarray, numpy.ndarray]:
    """The stacks' cross dot products in double, summed per frame and then
    along the stack, and where each may round otherwise in Essentia's order."""
    rows, columns = len(query) - _STACK, len(reference) - _STACK
    dots = numpy.empty((rows, columns))
    block = 128
    for start in range(0, rows, block):
        stop = min(start + block, rows)
        frames = query[start:stop + _STACK]
        per_frame = numpy.zeros((len(frames), len(reference)))
        for bin_ in range(_BINS):
            per_frame += numpy.multiply.outer(frames[:, bin_], reference[:, bin_])
        out = dots[start:stop]
        out[...] = per_frame[:stop - start, :columns]
        for offset in range(1, _STACK):
            out += per_frame[offset:offset + stop - start, offset:offset + columns]
    unsure = ((dots * (1 - _TOLERANCE)).astype(numpy.float32) != (dots * (1 + _TOLERANCE)).astype(numpy.float32))
    return dots, unsure


def _binarise(distances: numpy.ndarray) -> numpy.ndarray:
    """1 where a distance is at most both its column's and its row's
    threshold."""
    def thresholds(axis: int) -> numpy.ndarray:
        length = distances.shape[axis]
        quantile = numpy.float32(float(_PERCENTILE) / 100.0)
        k = numpy.float32(numpy.float32(length - 1 if length > 1 else length) * quantile)
        low, high = int(numpy.floor(k)), int(numpy.ceil(k))
        ordered = numpy.partition(distances, sorted({low, high}), axis=axis)
        below = numpy.take(ordered, low, axis=axis) * numpy.float32(numpy.float32(high) - k)
        above = numpy.take(ordered, high, axis=axis) * numpy.float32(k - numpy.float32(low))
        return (below + above).astype(numpy.float32)
    columns, rows = thresholds(0), thresholds(1)
    return ((distances <= columns[None, :]) & (distances <= rows[:, None])).astype(numpy.float32)


def _matrix(query_norms: numpy.ndarray, cross: numpy.ndarray, reference_norms: numpy.ndarray) -> numpy.ndarray:
    with numpy.errstate(invalid="ignore"):
        return numpy.sqrt(query_norms[:, None] - numpy.float32(2) * cross + reference_norms[None, :])


def _profiles(profiles: numpy.ndarray) -> numpy.ndarray:
    array = numpy.asarray(profiles, dtype=numpy.float32)
    if array.ndim != 2 or array.shape[1] != _BINS:
        raise CoverError(f"profiles of shape {array.shape} are not ({_BINS} bins) frames")
    if len(array) <= _STACK:
        raise TooShort(f"{len(array)} frames make no stack of {_STACK}; the cross-similarity needs more than {_STACK}")
    if not numpy.isfinite(array).all() or (array < 0).any():
        raise CoverError("pitch-class profiles must be finite and non-negative")
    return numpy.ascontiguousarray(array)


def _essentia_cross(query: numpy.ndarray, reference: numpy.ndarray) -> numpy.ndarray:
    return essentia_module().ChromaCrossSimilarity(**_options(ANALYSIS["chroma_cross_similarity"]))(query, reference)


@dataclass(frozen=True)
class _Forward:
    """One direction's cross-similarity, and what the other direction can
    reuse of it."""
    matrix: numpy.ndarray
    index: int
    cross: numpy.ndarray  # the stacks' cross dot products, float32
    unsure: tuple[numpy.ndarray, numpy.ndarray]  # where they were summed again
    query_norms: numpy.ndarray
    reference_norms: numpy.ndarray


def _forward(a: numpy.ndarray, b: numpy.ndarray) -> _Forward | None:
    """`a` against `b`, or None where Essentia must answer: a distance that
    is not a number (a stack and a nearly identical one can make
    x.x - 2 x.y + y.y negative) has no defined place in Essentia's sort,
    and a profile of exactly ten frames gives a row or column of one
    distance, whose percentile Essentia reads from past the end of it."""
    if min(len(a), len(b)) == _STACK + 1:
        return None
    index = transposition_index(a, b)
    turned = numpy.roll(b, index, axis=1)
    stacks_a, stacks_turned = _stacks(a), _stacks(turned)
    dots, unsure = _cross_dots(a, turned)
    cross = dots.astype(numpy.float32)
    rows, columns = numpy.nonzero(unsure)
    cross[rows, columns] = _ordered_dot(stacks_a[rows], stacks_turned[columns])
    norms_a, norms_turned = _ordered_dot(stacks_a, stacks_a), _ordered_dot(stacks_turned, stacks_turned)
    distances = _matrix(norms_a, cross, norms_turned)
    if numpy.isnan(distances).any():
        return None
    return _Forward(_binarise(distances), index, cross, (rows, columns), norms_a, norms_turned)


def cross_similarity(a: numpy.ndarray, b: numpy.ndarray) -> numpy.ndarray:
    """Essentia's binary cross-similarity of `a` (the query) against `b`
    (the reference), a float32 matrix of 0 and 1 with a row for each of
    `a`'s stacks and a column for each of `b`'s."""
    a, b = _profiles(a), _profiles(b)
    forward = _forward(a, b)
    return _essentia_cross(a, b) if forward is None else forward.matrix


def cross_similarities(a: numpy.ndarray, b: numpy.ndarray) -> tuple[numpy.ndarray, numpy.ndarray]:
    """`cross_similarity(a, b)` and `cross_similarity(b, a)`, the second
    from the first's dot products wherever they are the same bits.

    Both directions compare the same pairs of stacks, and when the two
    transposition indices undo each other every dot product has the same
    products, only summed in another order. The first's dot products are
    reused when, besides, rotating the stacks leaves their norms' bits alone
    and no re-summed cross dot product changes in the other order; otherwise
    the other direction is measured on its own. The binary matrix is never
    simply transposed: the other direction adds the norms in the other order,
    x.x - 2 x.y + y.y against y.y - 2 x.y + x.x, which in float32 can differ
    in the last bit and move a threshold, so its distances are added again."""
    a, b = _profiles(a), _profiles(b)
    forward = _forward(a, b)
    if forward is None:
        return _essentia_cross(a, b), cross_similarity(b, a)
    index = transposition_index(b, a)
    if index == (-forward.index) % _BINS:
        stacks_b, stacks_turned = _stacks(b), _stacks(numpy.roll(a, index, axis=1))
        rows, columns = forward.unsure
        if (numpy.array_equal(_ordered_dot(stacks_b, stacks_b), forward.reference_norms)
                and numpy.array_equal(_ordered_dot(stacks_turned, stacks_turned), forward.query_norms)
                and numpy.array_equal(_ordered_dot(stacks_b[columns], stacks_turned[rows]),
                                      forward.cross[rows, columns])):
            cross = numpy.ascontiguousarray(forward.cross.T)
            distances = _matrix(forward.reference_norms, cross, forward.query_norms)
            if not numpy.isnan(distances).any():
                return forward.matrix, _binarise(distances)
    return forward.matrix, cross_similarity(b, a)


# -- the alignment -----------------------------------------------------------
#
# Essentia's `CoverSongSimilarity` with the serra09 alignment and the
# asymmetric distance (coversongsimilarity.cpp), in NumPy, checked against
# the pinned build by test_cover.Alignment.
# A cell of the score matrix outside the first two rows and columns is the
# best of the cells at (i-1, j-1), (i-2, j-1) and (i-1, j-2), plus one where
# the binary matrix matches, or less the disruption penalty, floored at zero,
# where it does not. Essentia's onset and extension penalties are both 0.5,
# its defaults, which the method keeps, so the penalty does not depend on the
# matrix. Every score is a multiple of 0.5, which float32 holds exactly, so
# the scores are Essentia's to the bit in any order of evaluation.
_DISRUPTION = numpy.float32(0.5)


def _turned(rows: int, columns: int) -> bool:
    """Whether the recurrence is cheaper over the transposed matrix. No cell
    depends on its own row, so each row is one vector step, and the set of
    cells a cell depends on is its own transpose, so the transposed matrix's
    scores are the transposed scores. A step costs about as much as copying
    a thousand transposed cells (measured on Apple silicon), so a matrix much
    taller than it is wide runs turned."""
    return (rows - columns) * 1000 > rows * columns


def serra09(matrix: numpy.ndarray) -> tuple[numpy.ndarray, float]:
    """Essentia's answer for a binary cross-similarity matrix whose rows are
    the query and columns the reference: the score matrix, and the square
    root of the number of columns over its highest score, as float32. With
    no match anywhere the highest score is zero, and the distance is positive
    infinity, as Essentia's is. A matrix that is empty or not binary is
    refused, as Essentia refuses it."""
    matrix = numpy.asarray(matrix, dtype=numpy.float32)
    if matrix.ndim != 2 or matrix.size == 0:
        raise CoverError(f"the cross-similarity matrix is empty or not a matrix ({matrix.shape})")
    # Every non-zero cell is a one: no NaN, no other value.
    if numpy.count_nonzero(matrix) != numpy.count_nonzero(matrix == 1):
        raise CoverError("the cross-similarity matrix is not binary")
    rows, columns = matrix.shape
    turned = _turned(rows, columns)
    # One where it matches, minus the penalty where it does not.
    gain = numpy.multiply(matrix.T if turned else matrix, 1 + _DISRUPTION, order="C")
    gain -= _DISRUPTION
    scores = numpy.zeros(gain.shape, numpy.float32)
    zero = numpy.float32(0)
    for i in range(2, len(scores)):
        cell = scores[i, 2:]
        numpy.maximum(scores[i - 1, 1:-1], scores[i - 2, 1:-1], out=cell)
        numpy.maximum(cell, scores[i - 1, :-2], out=cell)
        cell += gain[i, 2:]
        # A match is at least one, so only a disruption is floored.
        numpy.maximum(cell, zero, out=cell)
    if turned:
        scores = scores.T
    best = float(scores.max())
    # Essentia divides the double square root of the column count by the
    # float32 best score in double, and stores the quotient as float32.
    distance = float(numpy.float32(math.sqrt(columns) / best)) if best > 0 else math.inf
    return scores, distance


@dataclass(frozen=True)
class Alignment:
    """The best local alignment in a score matrix, as (row, column) cells:
    the match it starts at and the cell it ends at, and its score. Row r of a
    cross-similarity matrix is the query's stacked profiles r to r + 8, and
    column c the reference's."""
    start: tuple[int, int]
    end: tuple[int, int]
    score: float


def alignment(scores: numpy.ndarray) -> Alignment | None:
    """Where the alignment that Essentia's distance divides by lies in
    `serra09`'s score matrix, or None when nothing matched. It ends at the
    first cell, in row order, holding the highest score, the one Essentia
    finds; it starts where tracing back from there reaches a match that
    follows no score. Tracing back steps to a predecessor holding the score
    the cell was made from, preferring (i-1, j-1), then (i-2, j-1), then
    (i-1, j-2). Essentia keeps no path, so where two predecessors tie, the
    start is this order's choice among equally good ones."""
    end = numpy.unravel_index(int(numpy.argmax(scores)), scores.shape)
    score = float(scores[end])
    if score <= 0:
        return None
    i, j = int(end[0]), int(end[1])
    while True:
        here = float(scores[i, j])
        steps = ((i - 1, j - 1), (i - 2, j - 1), (i - 1, j - 2))
        before = [float(scores[cell]) for cell in steps]
        best = max(before)
        if best == 0 and here == 1:
            break
        i, j = steps[before.index(best)]
    return Alignment((i, j), (int(end[0]), int(end[1])), score)


def features_of(profiles: numpy.ndarray, source: str) -> Features:
    """Profiles measured here or read from the feature bank, refused when
    too few for the alignment."""
    stack = ANALYSIS["chroma_cross_similarity"]["frameStackSize"]
    if len(profiles) <= stack:
        raise TooShort(f"{source} make {len(profiles)} frames; the alignment needs more than {stack}")
    return Features(profiles, tuple(float(value) for value in profiles.mean(axis=0)))


def banked_profiles(root: Path, path: str) -> numpy.ndarray | None:
    """A whole file's profiles from the feature bank's `frames/hpcp`, which
    holds what `Analyser.features` makes of the whole file decoded as `main`
    decodes it (ADR 0074), or None when the bank has no entry for it."""
    import bank
    try:
        found = bank.Bank(root).feature(bank.file_digest(Path(path)), "frames/hpcp")
        return None if found is None else found[0].series(found[1])
    except (bank.BankError, OSError) as exc:
        raise CoverError(f"the feature bank at {root} cannot answer for {path}: {exc}") from exc


class Analyser:
    """Essentia's algorithms, configured once with the method's settings,
    and the cross-similarity's and the alignment's ports."""

    def __init__(self) -> None:
        es = essentia_module()
        self.es = es
        self.windowing = es.Windowing(**_options(ANALYSIS["windowing"]))
        self.spectrum = es.Spectrum()
        self.peaks = es.SpectralPeaks(**_options(ANALYSIS["spectral_peaks"]))
        self.hpcp = es.HPCP(**_options(ANALYSIS["hpcp"]))

    def profile(self, frame: numpy.ndarray) -> numpy.ndarray:
        """One frame's pitch-class profile."""
        return self.hpcp(*self.peaks(self.spectrum(self.windowing(frame))))

    def features(self, audio: numpy.ndarray) -> Features:
        frames = [self.profile(frame)
                  for frame in self.es.FrameGenerator(audio, frameSize=ANALYSIS["frame_size"],
                                                      hopSize=ANALYSIS["hop_size"])]
        return features_of(numpy.array(frames), f"{len(audio)} samples")

    def cross(self, a: numpy.ndarray, b: numpy.ndarray) -> numpy.ndarray:
        return cross_similarity(a, b)

    def distance(self, a: numpy.ndarray, b: numpy.ndarray) -> float:
        """The smaller of the two directions' distances. The stacks' dot
        products are summed once and serve both directions."""
        forward, backward = cross_similarities(a, b)
        _, ab = self.cover(forward)
        _, ba = self.cover(backward)
        return min(float(ab), float(ba))

    def cover(self, matrix: numpy.ndarray) -> tuple[numpy.ndarray, float]:
        """Essentia's `CoverSongSimilarity` answer, its score matrix and
        distance, from `serra09`."""
        return serra09(matrix)


def transposition_invariant_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    """The cosine of two mean-chroma vectors at the best of twelve circular
    rotations, the same invariance the alignment's transposition index gives.
    It screens; it cannot rank (the V2 system measured no separation)."""
    norm_a = sum(value * value for value in a) ** 0.5 + 1e-9
    norm_b = sum(value * value for value in b) ** 0.5 + 1e-9
    unit_a = [value / norm_a for value in a]
    unit_b = [value / norm_b for value in b]
    best = None
    for shift in range(len(unit_b)):
        rotated = unit_b[-shift:] + unit_b[:-shift] if shift else unit_b
        score = sum(x * y for x, y in zip(unit_a, rotated, strict=True))
        best = score if best is None or score > best else best
    return float(best) if best is not None else 0.0


def prefilter(query: Sequence[float], corpus: dict[str, Sequence[float]], retention: Decimal) -> list[str]:
    """The corpus entries worth an alignment for this query: the closest
    `retention` share by mean chroma, rounded up, never none of a non-empty
    corpus. Ties go to the smaller identifier. Returned in identifier order."""
    ids = sorted(corpus)
    if not ids or retention >= 1:
        return ids
    scored = sorted(ids, key=lambda key: (-transposition_invariant_similarity(query, corpus[key]), key))
    keep = max(1, math.ceil(len(scored) * retention))
    kept = set(scored[:keep])
    return [key for key in ids if key in kept]


# -- the search's inputs ------------------------------------------------------

@dataclass(frozen=True)
class Span:
    start_sample: int
    end_sample: int
    kind: str  # the suggested class


@dataclass(frozen=True)
class Distance:
    corpus_id: str
    raw: float
    value: Decimal  # rounded to the score's places


def unaligned(distance: float) -> bool:
    """Whether nothing aligned at all. A serra09 distance divides by the best
    alignment score, so a cross-similarity with no match answers positive
    infinity. That is an answer, the farthest there is, not a failure;
    anything else non-finite still is."""
    return distance == math.inf


def ranked(raw: dict[str, float]) -> tuple[list[Distance], list[str]]:
    """The aligned entries closest first, ties by the raw float, then by
    identifier; and the entries that did not align, sorted."""
    aligned = {key: value for key, value in raw.items() if not unaligned(value)}
    order = sorted(aligned.items(), key=lambda kv: (kv[1], kv[0]))
    return ([Distance(key, value, rounded(value)) for key, value in order],
            sorted(key for key in raw if key not in aligned))


# -- the quarter-rate distance ------------------------------------------------
#
# ADR 0071's amendment states it step by step. The candidate pass in
# windows.py uses the same pieces with Essentia's transposition index, n - 9
# stacks, and no - 1 on the order statistic's index.

_KAPPA = float(ANALYSIS["chroma_cross_similarity"]["binarizePercentile"])


def checked_profiles(profiles: numpy.ndarray, what: str) -> numpy.ndarray:
    """Profiles as contiguous float32 frames of 12 bins, refused unless every
    value is finite and non-negative, as HPCP values are. A NaN would sort
    among the distances by its bits and could count as the closest."""
    array = numpy.ascontiguousarray(profiles, dtype=numpy.float32)
    if array.ndim != 2 or array.shape[1] != _BINS:
        raise CoverError(f"{what} profiles of shape {array.shape} are not ({_BINS} bins) frames")
    if not numpy.isfinite(array).all() or (array < 0).any():
        raise CoverError(f"{what} profiles must be finite and non-negative")
    return array


def quarter_rate(profiles: numpy.ndarray, frames: int | None = None) -> numpy.ndarray:
    """The mean of every `frames` frames (the search's
    `quarter_rate_frames`), each divided by its largest bin, as HPCP frames
    are; a frame of zeros stays zero, and a trailing group of fewer frames is
    dropped. float32."""
    group = SEARCH["quarter_rate_frames"] if frames is None else frames
    x = numpy.asarray(profiles, numpy.float32)
    count = len(x) // group * group
    y = x[:count].reshape(-1, group, _BINS).mean(1)
    return numpy.ascontiguousarray((y / numpy.maximum(y.max(1, keepdims=True), 1e-9)).astype(numpy.float32))


def order_keys(d: numpy.ndarray) -> numpy.ndarray:
    """int32 keys that sort exactly as the float32 values do, with -0 made +0
    first so equal floats get equal keys. Sorting them is faster than
    numpy.partition on float32, and gives the same order statistics. `d` is
    changed in place (-0 becomes +0)."""
    d += numpy.float32(0)
    i = d.view(numpy.int32)
    return i ^ ((i >> 31) & numpy.int32(0x7FFFFFFF))


def binary_within(a: numpy.ndarray, an: numpy.ndarray, b: numpy.ndarray, bn: numpy.ndarray, shift: int
                  ) -> numpy.ndarray:
    """1 where a squared stack distance |a|^2 + |b|^2 - 2 a.b, in float32,
    is at most both its row's and its column's order statistic: for a row or
    column of m values, the value at index int(0.095 m) - shift, never below
    0, among them sorted, with no interpolation."""
    d = an[:, None] + bn[None, :]
    d -= numpy.float32(2) * (a @ b.T)
    kr = max(0, int(_KAPPA * d.shape[1]) - shift)
    kc = max(0, int(_KAPPA * d.shape[0]) - shift)
    key = order_keys(d)
    rows = numpy.sort(key, axis=1)[:, kr]
    cols = numpy.sort(numpy.ascontiguousarray(key.T), axis=1)[:, kc]
    return ((key <= rows[:, None]) & (key <= cols[None, :])).astype(numpy.float32)


def _window_stacks(x: numpy.ndarray) -> tuple[numpy.ndarray, numpy.ndarray]:
    """The quarter-rate distance's stacks, n - 8 of them, and their squared
    norms."""
    count = len(x) - _STACK + 1
    s = numpy.ascontiguousarray(numpy.concatenate([x[o:o + count] for o in range(_STACK)], axis=1))
    return s, (s * s).sum(1)


def key_shift(query: numpy.ndarray, reference: numpy.ndarray) -> int:
    """The bins to rotate the reference by: the first of twelve rotations of
    its mean frame with the largest dot product with the query's."""
    ma, mb = query.mean(0), reference.mean(0)
    return int(numpy.argmax([numpy.dot(ma, numpy.roll(mb, s)) for s in range(_BINS)]))


class QuarterRate:
    """The quarter-rate distance against a corpus of full-rate profiles,
    each reduced once by `frames` (the search's `quarter_rate_frames`) as the
    query must be, with its stacks cached per key shift. `cells` and
    `comparisons` count the work done."""

    def __init__(self, corpus: dict[str, numpy.ndarray], frames: int | None = None):
        self.corpus = {key: checked_profiles(profiles, key) for key, profiles in corpus.items()}
        self.group = SEARCH["quarter_rate_frames"] if frames is None else frames
        self.reduced: dict[str, numpy.ndarray] = {}
        self.turned: dict[tuple[str, int], tuple[numpy.ndarray, numpy.ndarray]] = {}
        self.cells = 0
        self.comparisons = 0

    def reference(self, key: str) -> numpy.ndarray:
        if key not in self.reduced:
            self.reduced[key] = quarter_rate(self.corpus[key], self.group)
        return self.reduced[key]

    def distances(self, query: numpy.ndarray, keys: Sequence[str]) -> dict[str, float]:
        """The distance of the quarter-rate `query` to each corpus entry in
        `keys`: positive infinity where nothing matches. Raises TooShort when
        the query is too short, and leaves out an entry that is."""
        if len(query) <= _STACK + 1:
            raise TooShort(f"{len(query)} quarter-rate frames are too short; the distance needs more than "
                           f"{_STACK + 1}")
        a, an = _window_stacks(query)
        answers = {}
        for key in keys:
            reference = self.reference(key)
            if len(reference) <= _STACK + 1:
                continue
            index = key_shift(query, reference)
            if (key, index) not in self.turned:
                self.turned[(key, index)] = _window_stacks(numpy.roll(reference, index, axis=1))
            b, bn = self.turned[(key, index)]
            matrix = binary_within(a, an, b, bn, shift=1)
            scores, _ = serra09(matrix)
            self.cells += matrix.size
            self.comparisons += 1
            best = float(scores.max())
            # The other direction's matrix is this one transposed, and its
            # scores transpose with it: the smaller distance divides the
            # smaller dimension's root.
            answers[key] = float(numpy.float32(math.sqrt(min(matrix.shape)) / best)) if best > 0 else math.inf
        return answers

    def too_short(self, keys: Sequence[str]) -> list[str]:
        """The entries too short to compare."""
        return sorted(key for key in keys if len(self.reference(key)) <= _STACK + 1)


# -- measuring a whole recording ----------------------------------------------

def measure_whole(path: Path, sample_rate: int, sample_count: int, ffmpeg: str = "ffmpeg",
                  ffprobe: str = "ffprobe", block_samples: int = 1 << 20,
                  analyser: "Analyser | None" = None) -> numpy.ndarray:
    """The profiles of the file's first audio stream from sample 0 to
    `sample_count` (at `sample_rate`), bit for bit what
    `Analyser().features(load([Piece(path, 0, sample_count, sample_rate)]))`
    gives, decoded in blocks of `block_samples` analysis samples so that
    memory holds the profiles and one block, not the audio.

    Frames are cut as Essentia's frame generator cuts them: frame k covers
    analysis samples [k * hop - frame / 2, k * hop + frame / 2), zero-padded
    outside the audio, and n samples make ceil(n / hop) + 1 frames."""
    if sample_count <= 0:
        raise CoverError(f"span 0..{sample_count} of {path} is empty")
    rate = stream_rate(path, ffprobe)
    if rate != sample_rate:
        raise CoverError(f"{path} is sampled at {rate} Hz, but its span is in samples at {sample_rate} Hz")
    analyser = Analyser() if analyser is None else analyser
    frame, hop = ANALYSIS["frame_size"], ANALYSIS["hop_size"]
    half = frame // 2
    profiles: list[numpy.ndarray] = []
    # The samples from analysis index `first` on; the zero padding before
    # sample 0 is part of it.
    held = numpy.zeros(half, numpy.float32)
    first = -half
    total = 0
    spare = b""
    with tempfile.TemporaryFile() as errors:
        try:
            process = subprocess.Popen([ffmpeg, *decode_arguments(str(path), 0, sample_count)],
                                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errors)
        except OSError as exc:
            raise CoverError(f"ffmpeg could not run: {exc}") from exc
        assert process.stdout is not None
        with process:
            while True:
                data = process.stdout.read(2 * block_samples)
                if not data:
                    break
                data = spare + data
                usable = len(data) // 2 * 2
                spare = data[usable:]
                samples = numpy.frombuffer(data[:usable], dtype="<i2").astype(numpy.float32) / numpy.float32(32768)
                total += len(samples)
                held = numpy.concatenate([held, samples])
                # Every frame whose samples are all here.
                k = len(profiles)
                while k * hop + half <= first + len(held):
                    at = k * hop - half - first
                    profiles.append(analyser.profile(held[at:at + frame]))
                    k += 1
                drop = k * hop - half - first
                held, first = held[drop:], first + drop
        errors.seek(0)
        detail = errors.read().decode("utf-8", "replace").strip()[:300]
    if process.returncode != 0:
        raise CoverError(f"ffmpeg could not decode {path}: {detail}")
    wanted = sample_count * ANALYSIS["analysis_rate"] / sample_rate
    if abs(total - wanted) > 1:
        raise CoverError(f"span 0..{sample_count} of {path} runs past its audio "
                         f"({total} of about {round(wanted)} samples decoded)")
    count = -(-total // hop) + 1
    held = numpy.concatenate([held, numpy.zeros(count * hop + half - first - len(held), numpy.float32)])
    for k in range(len(profiles), count):
        at = k * hop - half - first
        profiles.append(analyser.profile(held[at:at + frame]))
    return numpy.array(profiles)


# -- comparing in parallel ---------------------------------------------------

_ANALYSER: Analyser | None = None
_CORPUS: dict[str, numpy.ndarray] = {}


def _start_worker(corpus: dict[str, numpy.ndarray]) -> None:
    global _ANALYSER, _CORPUS
    _ANALYSER = Analyser()
    _CORPUS = corpus


def _compare(profiles: numpy.ndarray, key: str) -> float:
    assert _ANALYSER is not None
    return _ANALYSER.distance(profiles, _CORPUS[key])


def _features_of(pieces: tuple[Piece, ...], ffmpeg: str, ffprobe: str) -> Features:
    global _ANALYSER
    if _ANALYSER is None:
        _ANALYSER = Analyser()
    return _ANALYSER.features(load(pieces, ffmpeg, ffprobe))


class Comparer:
    """Measures audio and compares profiles, `jobs` processes at a time, or
    in this process when `jobs` is 1. The results do not depend on `jobs`."""

    def __init__(self, jobs: int, ffmpeg: str = "ffmpeg", ffprobe: str = "ffprobe"):
        if jobs < 1:
            raise CoverError("jobs must be at least 1")
        self.jobs, self.ffmpeg, self.ffprobe = jobs, ffmpeg, ffprobe
        self.analyser = Analyser()
        self.pool: ProcessPoolExecutor | None = None
        self.corpus: dict[str, Features] = {}

    def __enter__(self) -> "Comparer":
        return self

    def __exit__(self, *_: Any) -> None:
        if self.pool is not None:
            self.pool.shutdown(cancel_futures=True)

    def features(self, pieces: Sequence[Piece]) -> Features:
        return self.analyser.features(load(pieces, self.ffmpeg, self.ffprobe))

    def measure_corpus(self, corpus: dict[str, tuple[Piece, ...]]) -> dict[str, Features | CoverError]:
        """Every corpus entry's features, or the error that kept it from
        being measured, and the workers that compare against them."""
        measured: dict[str, Features | CoverError] = {}
        keys = sorted(corpus)
        if self.jobs == 1:
            for key in keys:
                try:
                    measured[key] = self.features(corpus[key])
                except CoverError as exc:
                    measured[key] = exc
        else:
            with ProcessPoolExecutor(max_workers=self.jobs) as pool:
                futures = {key: pool.submit(_features_of, corpus[key], self.ffmpeg, self.ffprobe) for key in keys}
                for key in keys:
                    try:
                        measured[key] = futures[key].result()
                    except CoverError as exc:
                        measured[key] = exc
        self.use_corpus({key: value for key, value in measured.items() if isinstance(value, Features)})
        return measured

    def measure_windows(self, path: Path, sample_rate: int, windows: list[tuple[int, int]]
                        ) -> dict[tuple[int, int], Features]:
        """The features of each window `[start, end)` of one file."""
        pieces = {window: (Piece(path, window[0], window[1], sample_rate),) for window in windows}
        if self.jobs == 1:
            return {window: self.features(piece) for window, piece in pieces.items()}
        with ProcessPoolExecutor(max_workers=self.jobs) as pool:
            futures = {window: pool.submit(_features_of, piece, self.ffmpeg, self.ffprobe)
                       for window, piece in pieces.items()}
            return {window: future.result() for window, future in futures.items()}

    def use_corpus(self, corpus: dict[str, Features]) -> None:
        """Compare against these features, measured here or elsewhere."""
        if self.pool is not None:
            self.pool.shutdown(cancel_futures=True)
            self.pool = None
        self.corpus = corpus
        if self.jobs > 1:
            self.pool = ProcessPoolExecutor(max_workers=self.jobs, initializer=_start_worker,
                                            initargs=({key: f.profiles for key, f in corpus.items()},))

    def distances(self, features: Features, keys: list[str]) -> dict[str, float]:
        if self.pool is None:
            return {key: self.analyser.distance(features.profiles, self.corpus[key].profiles) for key in keys}
        futures = {key: self.pool.submit(_compare, features.profiles, key) for key in keys}
        return {key: future.result() for key, future in futures.items()}


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    root = None
    if arguments[:1] == ["--bank"] and len(arguments) > 1:
        root, arguments = Path(arguments[1]), arguments[2:]
    if len(arguments) < 2:
        print("usage: cover.py [--bank <dir>] <query> <reference>...", file=sys.stderr)
        return 2
    try:
        analyser = Analyser()

        def whole(path: str) -> Features:
            banked = None if root is None else banked_profiles(root, path)
            if banked is not None:
                return features_of(banked, path)
            completed = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", path, "-map", "0:a:0", "-ac", "1",
                                        "-ar", str(ANALYSIS["analysis_rate"]), "-c:a", "pcm_s16le", "-f", "s16le",
                                        "-"], capture_output=True)
            if completed.returncode != 0:
                raise CoverError(f"ffmpeg could not decode {path}")
            samples = numpy.frombuffer(completed.stdout, dtype="<i2").astype(numpy.float32) / numpy.float32(32768)
            return analyser.features(samples)
        query = whole(arguments[0])
        distances = {path: analyser.distance(query.profiles, whole(path).profiles) for path in arguments[1:]}
        # null: no alignment at all.
        scores = {path: None if unaligned(value) else str(rounded(value)) for path, value in distances.items()}
    except CoverError as exc:
        print(json.dumps({"status": "failed", "detail": str(exc)}), file=sys.stderr)
        return 1
    print(json.dumps({"method": {"id": EXACT_METHOD_ID, "version": EXACT_METHOD_VERSION}, "scale": EXACT_SCALE,
                      "direction": DIRECTION, "scores": scores}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
