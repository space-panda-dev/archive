"""Find where a hummed line was sung or played, by its pitch alone (ADR 0137).

A hum and a recording's saved vocal or bass line are both read as one pitch
class every 100 ms. The hum is laid along each line by subsequence dynamic
time warping, in every key, at half to twice its own tempo, octaves folded. A
place's `distance` is the mean cost of its best alignment: 0 where every tenth
of a second agrees, 1 where every one is 1.5 semitones or more away. It ranks
places and is no probability; nothing here says a place is right.

Only numpy is needed. The scan's steps never stay on one frame of the hum, so
each frame of the hum is a few whole-array operations over the lines.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any, NamedTuple

import numpy

RATE = 10                 # frames a second
BINS = 36                 # thirds of a semitone in an octave
SILENT = 255              # a frame with no pitch
FAR_SEMITONES = 1.5       # where the cost of a wrong pitch reaches 1
SILENT_COST = 0.7         # the cost of a frame with no pitch
STEP_COST = 0.05          # the cost of each step at half or twice the tempo
HOLD_FRAMES = 5           # a gap in the hum is held this long, and cut there
MIN_PITCHED_SECONDS = 1.5
HUM_RATE = 16000          # samples a second of the hum
HUM_HOP = 160
HUM_WINDOW = 1024
HUM_LAGS = (16, 230)      # 1000 Hz down to 70 Hz
APERIODIC_FIRST = 0.15    # YIN's absolute threshold
APERIODIC_MOST = 0.3      # a row less periodic than this has no pitch
QUIET_DB = 30             # nor has one this far under the hum's loud level
BLOCK = 4096              # frames of the lines scanned at once
WORKERS = 2
FAR = numpy.int16(20000)


# The parts searched: the stem each is heard in, and the measures of it that
# give its line, the first the bank holds.
PARTS = {"vocals": ("stems/vocals", ("vocal-contour", "f0-pesto")), "bass": ("stems/bass", ("f0-pesto",))}
SURE = 0.5                # f0-pesto's rows at this confidence have a pitch


class Place(NamedTuple):
    line: int             # which of the lines given
    start: float          # seconds into it
    end: float
    distance: float
    semitones: float      # how far the hum was moved up to match, in [0, 12)


def pitch_of(samples: numpy.ndarray) -> numpy.ndarray:
    """The pitch of one unaccompanied voice, as fractional MIDI every 10 ms,
    NaN where there is none: YIN (de Cheveigne and Kawahara, 2002)."""
    low, high = HUM_LAGS
    signal = numpy.asarray(samples, dtype=numpy.float64)
    rows = (len(signal) - HUM_WINDOW - high) // HUM_HOP + 1
    if rows < 1:
        return numpy.zeros(0)
    frames = numpy.lib.stride_tricks.sliding_window_view(signal, HUM_WINDOW + high)[::HUM_HOP][:rows]
    size = 4096
    head = frames[:, :HUM_WINDOW]
    product = numpy.fft.irfft(numpy.conj(numpy.fft.rfft(head, size)) * numpy.fft.rfft(frames, size), size)[:, :high]
    energy = numpy.concatenate([numpy.zeros((rows, 1)), numpy.cumsum(frames ** 2, axis=1)], axis=1)
    own = energy[:, HUM_WINDOW]
    difference = own[:, None] + energy[:, HUM_WINDOW:HUM_WINDOW + high] - energy[:, :high] - 2 * product
    difference = numpy.maximum(difference, 0)
    aperiodic = difference * numpy.arange(high) / numpy.maximum(numpy.cumsum(difference, axis=1), 1e-12)
    aperiodic[:, 0] = 1
    # The first dip under the threshold, else the deepest.
    here, after = aperiodic[:, low:high - 1], aperiodic[:, low + 1:high]
    dips = (here < APERIODIC_FIRST) & (here <= after)
    lag = low + numpy.where(dips.any(axis=1), dips.argmax(axis=1), here.argmin(axis=1))
    row = numpy.arange(rows)
    a, b, c = aperiodic[row, lag - 1], aperiodic[row, lag], aperiodic[row, lag + 1]
    bend = a - 2 * b + c
    exact = lag + numpy.where(bend > 0, 0.5 * (a - c) / numpy.where(bend > 0, bend, 1), 0)
    level = 10 * numpy.log10(own / HUM_WINDOW + 1e-12)
    pitched = (b <= APERIODIC_MOST) & (level >= numpy.percentile(level, 95) - QUIET_DB) & (own > 0)
    return numpy.where(pitched, 69 + 12 * numpy.log2(HUM_RATE / exact / 440), numpy.nan)


def frames_of(midi: Any, voiced: Any) -> numpy.ndarray:
    """10 ms rows as frames of 100 ms: the median pitch where at least half
    the rows have one, else NaN."""
    per = 100 // RATE
    count = len(midi) // per
    rows = numpy.where(numpy.asarray(voiced, dtype=bool), numpy.asarray(midi, dtype=numpy.float64),
                       numpy.nan)[:count * per].reshape(count, per)
    frames = numpy.full(count, numpy.nan)
    enough = numpy.isfinite(rows).sum(axis=1) * 2 >= per
    if enough.any():
        frames[enough] = numpy.nanmedian(rows[enough], axis=1)
    return frames


def bins_of(frames: numpy.ndarray) -> numpy.ndarray:
    """Each frame's pitch class in thirds of a semitone, SILENT for none."""
    bins = numpy.full(len(frames), SILENT, dtype=numpy.uint8)
    pitched = numpy.isfinite(frames)
    bins[pitched] = numpy.rint(frames[pitched] * (BINS // 12)).astype(numpy.int64) % BINS
    return bins


def entry_of(store: Any, content: str, part: str) -> Any:
    """The bank's entry a recording's line is read from, or None."""
    feature, extractors = PARTS[part]
    for extractor in extractors:
        entry = store.entry_from(content, feature, extractor)
        if entry is not None:
            return entry
    return None


def line_of(entry: Any) -> numpy.ndarray:
    """A saved pitch track as the line that is searched."""
    name = "pitch" if entry.manifest["extractor"]["id"] == "vocal-contour" else "f0"
    grid = entry.grid(name)
    if grid is None or grid["hop"] * 100 != grid["sample_rate"]:
        raise ValueError(f"{entry.path} is not a row every 10 ms")
    if name == "pitch":
        return bins_of(frames_of(entry.series("pitch")[:, 0], entry.series("voiced")[:, 0] > 0))
    hertz, confidence = entry.series("f0").astype(numpy.float64).T
    pitched = (hertz > 0) & (confidence >= SURE)
    return bins_of(frames_of(69 + 12 * numpy.log2(numpy.where(pitched, hertz, 440) / 440), pitched))


def query_of(frames: numpy.ndarray) -> numpy.ndarray | None:
    """The hum as it is searched: silence trimmed from its ends, each gap held
    at the last pitch for up to HOLD_FRAMES and the rest of it cut out. None
    where too little of it has a pitch."""
    pitched = numpy.flatnonzero(numpy.isfinite(frames))
    if len(pitched) < MIN_PITCHED_SECONDS * RATE:
        return None
    kept: list[float] = []
    gap = 0
    for value in frames[pitched[0]:pitched[-1] + 1]:
        gap = 0 if numpy.isfinite(value) else gap + 1
        if gap <= HOLD_FRAMES:
            kept.append(float(value) if gap == 0 else kept[-1])
    return bins_of(numpy.array(kept)).astype(numpy.int64)


def costs(scale: float) -> numpy.ndarray:
    """The cost of a frame of the hum, moved to bin q, on a line's bin b, at
    [(q - b) mod BINS]."""
    away = numpy.arange(BINS) / (BINS // 12)
    return numpy.minimum(numpy.minimum(away, 12 - away) / FAR_SEMITONES, 1) * scale


class Lines:
    """The lines to search, laid end to end with silence between them. Silence
    longer than a second is read as a second: it matches nothing, and most of
    a rehearsal's vocal line is silence."""

    def __init__(self, lines: list[numpy.ndarray]):
        kept, places, owners = [], [], []
        for number, bins in enumerate(lines):
            quiet = bins == SILENT
            index = numpy.arange(len(bins))
            sounding = numpy.maximum.accumulate(numpy.where(quiet, -1, index)) if len(bins) else index
            keep = numpy.flatnonzero(~quiet | ((index - sounding <= RATE) & (sounding >= 0)))
            kept += [bins[keep], numpy.full(RATE, SILENT, dtype=numpy.uint8)]
            places += [keep, numpy.full(RATE, -1)]
            owners += [numpy.full(len(keep) + RATE, number, dtype=numpy.int32)]
        self.bins = numpy.concatenate(kept) if kept else numpy.zeros(0, dtype=numpy.uint8)
        self.frame = numpy.concatenate(places) if places else numpy.zeros(0, dtype=numpy.int64)
        self.owner = numpy.concatenate(owners) if owners else numpy.zeros(0, dtype=numpy.int32)


def scan(query: numpy.ndarray, bins: numpy.ndarray, workers: int = WORKERS) -> tuple[numpy.ndarray, numpy.ndarray]:
    """For each frame of the lines, the mean cost of the best alignment of the
    whole hum that ends there, over every key, and that key (in bins)."""
    count, total = len(query), len(bins)
    scale = min(100, 10000 // count)          # every sum stays under int16's limit
    step = numpy.int16(max(1, round(STEP_COST * scale)))
    table = numpy.rint(costs(scale)).astype(numpy.int16)
    # by_bin[r][b]: the cost of a hum's frame at bin r on a line's bin b, the
    # rows given twice, so that bin q in every key is the 36 rows from q on.
    by_bin = table[(numpy.arange(2 * BINS)[:, None] - numpy.arange(256)[None]) % BINS]
    by_bin[:, BINS:] = round(SILENT_COST * scale)
    best = numpy.full(total, FAR, dtype=numpy.int16)
    key = numpy.zeros(total, dtype=numpy.int8)
    reach = 2 * count                          # how far back an alignment can start

    def block(first: int) -> None:
        low, high = max(0, first - reach), min(total, first + BLOCK)
        width = high - low
        cost = by_bin[:, bins[low:high]]
        # What one frame of the hum costs so far, in every key, at each frame
        # of the block, after two columns no alignment comes from.
        row, before, new = (numpy.full((BINS, width + 2), FAR, dtype=numpy.int16) for _ in range(3))
        spare = numpy.empty((BINS, width), dtype=numpy.int16)
        row[:, 2:] = cost[query[0]:query[0] + BINS]
        for i in range(1, count):
            into = new[:, 2:]
            numpy.add(row[:, :-2], step, out=spare)                    # two frames of the line at once
            numpy.minimum(row[:, 1:-1], spare, out=into)               # or one
            if i >= 2:                                                 # or two of the hum on one of the line's
                numpy.add(before[:, 1:-1], cost[query[i - 1]:query[i - 1] + BINS], out=spare)
                numpy.add(spare, step, out=spare)
                numpy.minimum(into, spare, out=into)
            numpy.add(into, cost[query[i]:query[i] + BINS], out=into)
            before, row, new = row, new, before
        ends = row[:, 2 + first - low:]
        winner = ends.argmin(axis=0)
        best[first:high] = numpy.take_along_axis(ends, winner[None], axis=0)[0]
        key[first:high] = winner

    # numpy lets go of the interpreter in each operation, so threads share the work.
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(block, range(0, total, BLOCK)))
    return best / (scale * count), key


def began(query: numpy.ndarray, bins: numpy.ndarray, end: int, key: int) -> int:
    """The frame that alignment starts on, traced again over its own seconds."""
    low = max(0, end - 2 * len(query))
    part = bins[low:end + 1]
    cost = numpy.where(part[None] == SILENT, SILENT_COST,
                       costs(1)[(query[:, None] + key - part[None].astype(numpy.int64)) % BINS])
    width = len(part)
    sums, starts = [cost[0]], [numpy.arange(width)]

    def back(values: numpy.ndarray, by: int, fill: float) -> numpy.ndarray:
        return numpy.concatenate([numpy.full(min(by, width), fill), values[:-by]])[:width]

    for i in range(1, len(query)):
        ways = [(back(sums[-1], 1, numpy.inf), back(starts[-1], 1, 0)),
                (back(sums[-1], 2, numpy.inf) + STEP_COST, back(starts[-1], 2, 0))]
        if i >= 2:
            ways.append((back(sums[-2], 1, numpy.inf) + cost[i - 1] + STEP_COST, back(starts[-2], 1, 0)))
        options = numpy.stack([way[0] for way in ways])
        chosen = options.argmin(axis=0)
        sums.append(numpy.take_along_axis(options, chosen[None], axis=0)[0] + cost[i])
        starts.append(numpy.take_along_axis(numpy.stack([way[1] for way in ways]), chosen[None], axis=0)[0])
        del sums[:-2], starts[:-2]
    return low + int(starts[-1][-1])


def find(query: numpy.ndarray, lines: Lines, groups: list[Any], limit: int, apart_seconds: float = 30) -> list[Place]:
    """The closest places, best first. Two places of one group (a recording,
    whose lines are its parts) start at least `apart_seconds` apart."""
    distance, key = scan(query, lines.bins)
    distance = numpy.where(lines.frame < 0, numpy.inf, distance)  # an end in the silence between lines is no place
    found: list[Place] = []
    apart = int(apart_seconds * RATE)
    while len(found) < limit and len(distance):
        end = int(distance.argmin())
        if not distance[end] < 1:
            break
        line, frame, close = int(lines.owner[end]), int(lines.frame[end]), float(distance[end])
        start = began(query, lines.bins, end, int(key[end]))
        # Everything ending near here is the same place, however well it fits.
        near = slice(max(0, end - apart), end + apart + 1)
        same = (lines.owner[near] == line) & (numpy.abs(lines.frame[near] - frame) < apart)
        distance[near][same] = numpy.inf
        if lines.owner[start] != line or lines.frame[start] < 0:
            continue
        begins = float(lines.frame[start]) / RATE
        if any(groups[p.line] == groups[line] and abs(p.start - begins) < apart_seconds for p in found):
            continue
        found.append(Place(line, begins, (frame + 1) / RATE, round(close, 3), int(key[end]) / (BINS // 12)))
    return found
