"""The groove of each part of each section (ADR 0141): the view
`archive.view/grooves` version 1.

A groove is the short figure a part plays round and round. This view reads it
from notes claims that already say which notes sounded where; nothing is
stored (INV-7). For each stretch asked for, and each separated track, it
answers one of three as its `status`:

- `read`: a notes claim has notes there, and each such claim has a groove;
- `silent`: notes claims cover the whole stretch and hold no note in it;
- `not_read`: some of it is covered by no notes claim, and what is covered
  holds no note. This says nothing of whether the instrument plays.

How a groove is found, at version 1:

1. Each note is put on the beats of the named meter, on whichever of the
   grids in GRIDS its part fits best over the stretch.
2. Loops of 1, 2 and 4 bars are tried from every bar. A later stretch of bars
   is a return when it is alike enough (ALIKE, the Dice measure of their
   notes), its bars are as long, one for one, and no gap parts them. The loop
   with the most in common over all its returns is taken, the shorter one when
   two are close (CLOSE).
3. It counts when it returns at least once and its returns fill at least half
   of the bars the part plays in. Otherwise the groove is the whole stretch,
   once (`loop` false), as for most sung lines.
4. The notes are those in more than half of the returns, each with its
   `share` of them.

A person's groove claim about the same notes and meter goes before rule 2, in
every stretch where its figure is played. One whose bars cannot be found is
named in `groove_claims_left_out`. Standard library only.
"""

from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction
from typing import Any

from world import form as forms
from world import notes as rules
from world.caveats import noting
from world.tonality import check_key_reading, key_pitch_names
from world.view_requests import ViewError, _bad, _closed, _pin

AUDIO_STREAM = ("archive.claim/audio_stream", "1")
FORM_SPANS = set(forms.FORM_SPANS_CHECKS)
NOTES = {rules.NOTES, rules.NOTES_V2}
LOOPS = (1, 2, 4)
ALIKE = Fraction(3, 4)
CLOSE = Fraction(1, 20)
MAX_STRETCHES = 200
QUARTER = Fraction(1, 4)
F = Fraction


@dataclass(frozen=True)
class Grid:
    """Where notes may start within a quarter-note beat: `written` is the
    place the answer gives, `sounded` where it is expected to be heard."""

    feel: str
    written: tuple[Fraction, ...]
    sounded: tuple[Fraction, ...]


# In the order they win a near tie: the plainest first.
GRIDS = (
    Grid("straight", (F(0), F(1, 4), F(1, 2), F(3, 4)), (F(0), F(1, 4), F(1, 2), F(3, 4))),
    Grid("swung sixteenths", (F(0), F(1, 4), F(1, 2), F(3, 4)), (F(0), F(1, 3), F(1, 2), F(5, 6))),
    Grid("triplets", (F(0), F(1, 3), F(2, 3)), (F(0), F(1, 3), F(2, 3))),
)
LINES = {"highest": max, "lowest": min}     # a groove claim that follows any other note states no line
BETTER = 0.75       # another grid is taken only when it misses by less than this share of the plainer one


# ---------------------------------------------------------------------------
# The request


def subject(value: Any) -> dict[str, Any]:
    _closed(value, {"source", "stream", "meter"}, {"form_spans", "spans"}, "subject")
    if "form_spans" in value and "spans" in value:
        raise _bad("subject names form_spans or spans, not both")
    found = {name: _pin(value[name], f"subject {name}") for name in ("source", "stream", "meter")}
    if "form_spans" in value:
        found["form_spans"] = _pin(value["form_spans"], "subject form_spans")
    if "spans" in value:
        spans = value["spans"]
        if not isinstance(spans, list) or not 1 <= len(spans) <= MAX_STRETCHES:
            raise _bad(f"subject spans must be a list of 1 to {MAX_STRETCHES} stretches")
        for index, span in enumerate(spans):
            _closed(span, {"start_sample", "end_sample"}, set(), f"subject spans[{index}]")
            start, end = span["start_sample"], span["end_sample"]
            if any(isinstance(x, bool) or not isinstance(x, int) for x in (start, end)) or not 0 <= start < end:
                raise _bad(f"subject spans[{index}] must run forward from a sample of at least 0")
        found["spans"] = [dict(span) for span in spans]
    return found


def parameters(params: dict[str, Any], caller: str | None) -> dict[str, Any]:
    _closed(params, set(), {"layer", "key"}, "parameters")
    layer = params.get("layer", 0)
    if isinstance(layer, bool) or not isinstance(layer, int) or layer < 0:
        raise _bad("parameters layer must be an integer of at least 0")
    key = params.get("key")
    if key is not None:
        try:
            check_key_reading(key, isinstance(key, dict) and "weight" in key, "parameters key")
        except ValueError as error:
            raise _bad(str(error)) from None
    return {"layer": layer, "key": key}


# ---------------------------------------------------------------------------
# Notes on the bars


@dataclass(frozen=True)
class Bar:
    index: int
    start: int
    end: int
    beats: tuple[rules.Beat, ...]
    length: Fraction


def _bars(meter: dict[str, Any], layer: int) -> list[Bar]:
    layers = meter["payload"].get("layers", [])
    if layer >= len(layers) or "bars" not in layers[layer]:
        raise _bad("parameters layer must name a layer of bars")
    try:
        beats, _, _ = rules.beat_grid(meter["payload"], layer)
    except (rules.NotesError, KeyError, TypeError) as error:
        raise _bad(f"the meter cannot place notes: {error}") from None
    held: dict[int, list[rules.Beat]] = defaultdict(list)
    for beat in beats:
        held[beat.bar].append(beat)
    return [Bar(i, bar["start_sample"], bar["end_sample"], tuple(held[i]), sum((b.value for b in held[i]), F(0)))
            for i, bar in enumerate(layers[layer]["bars"])]


@dataclass(frozen=True)
class Heard:
    """One note against the bars: its bar's place in the stretch, its beat's
    offset in that bar and written value, how far into the beat it sounds,
    and how long it lasts, both in beats."""

    bar: int
    offset: Fraction
    value: Fraction
    phase: float
    beats: float
    note: dict[str, Any]


def _heard(notes: list[dict[str, Any]], bars: list[Bar]) -> list[Heard]:
    flat = [(beat.sample, place, sum((b.value for b in bar.beats[:k]), F(0)), beat.value,
             (bar.beats[k + 1].sample if k + 1 < len(bar.beats) else bar.end) - beat.sample)
            for place, bar in enumerate(bars) for k, beat in enumerate(bar.beats)]
    starts = [beat[0] for beat in flat]
    found = []
    for note in notes:
        at = bisect_right(starts, note["onset_sample"]) - 1
        if at < 0:
            # A hair before the first beat belongs to it; anything earlier is another stretch's.
            at = 0
        sample, place, offset, value, length = flat[at]
        phase = (note["onset_sample"] - sample) / length
        if not -0.25 < phase < 1.25:
            continue        # before the stretch, or in a gap between bars
        found.append(Heard(place, offset, value, phase, (note["offset_sample"] - note["onset_sample"]) / length, note))
    return found


def _grid(heard: list[Heard]) -> tuple[Grid, bool]:
    """The grid a part's notes fall on, and whether any note tells: one that
    starts off the beat, in a beat worth a quarter note."""
    phases = [h.phase for h in heard if h.value == QUARTER and 0.1 < h.phase < 0.9]
    if not phases:
        return GRIDS[0], False

    def miss(grid: Grid) -> float:
        return sum(min(abs(p - float(s)) for s in (*grid.sounded, F(1))) for p in phases) / len(phases)

    best, least = GRIDS[0], miss(GRIDS[0])
    for grid in GRIDS[1:]:
        if miss(grid) < BETTER * least:
            best, least = grid, miss(grid)
    return best, True


def _place(h: Heard, grid: Grid) -> tuple[Fraction, Fraction]:
    """Where a note is written, in whole notes from its beat, and the grid's
    step there. A beat that is not a quarter note is cut into sixteenths."""
    if h.value == QUARTER:
        written, sounded = (*grid.written, F(1)), (*grid.sounded, F(1))
        k = min(range(len(written)), key=lambda i: abs(h.phase - float(sounded[i])))
        return written[k] * QUARTER, QUARTER / len(grid.written)
    step = F(1, 16)
    count = max(1, round(h.value / step))
    return F(round(min(max(h.phase, 0), 1) * count), count) * h.value, h.value / count


Key = tuple[Fraction, Any]      # a place in a bar, and a pitch, "muted" or "pitch_unread"


def _sound(note: dict[str, Any]) -> Any:
    return note["pitch"] if "pitch" in note else "muted" if note.get("muted") else "pitch_unread"


def _length(h: Heard, step: Fraction) -> Fraction:
    """What the document wrote, or what sounded, in steps of the grid."""
    written = h.note.get("locator", {}).get("duration")
    if written is not None:
        return F(written["count"], written["unit"])
    return max(1, round(h.beats * float(h.value / step))) * step


def _laid(heard: list[Heard], grid: Grid, bars: list[Bar]) -> list[dict[Key, Fraction]]:
    laid: list[dict[Key, Fraction]] = [{} for _ in bars]
    for h in heard:
        place, step = _place(h, grid)
        bar, at = h.bar, h.offset + place
        if at >= bars[bar].length:
            bar, at = bar + 1, F(0)
            if bar == len(bars):
                continue    # it is the next stretch's first note
        laid[bar].setdefault((at, _sound(h.note)), _length(h, step))
    return laid


# ---------------------------------------------------------------------------
# The loop


Figure = set[tuple[int, Key]]
Shape = list[Fraction]          # how long each bar of a figure is


def _shape(bars: list[Bar], start: int, count: int) -> Shape | None:
    """The lengths of `count` bars, or None where a gap parts them: more than
    a sixteenth of a bar, since edges may be rounded."""
    run = bars[start:start + count]
    whole = all(16 * (b.start - a.end) <= a.end - a.start for a, b in zip(run, run[1:]))
    return [bar.length for bar in run] if whole else None


def _figure(laid: list[dict[Key, Fraction]], start: int, bars: int) -> Figure:
    return {(j, key) for j in range(bars) for key in laid[start + j]}


def _alike(a: Figure, b: Figure) -> Fraction:
    return F(2 * len(a & b), len(a) + len(b)) if a or b else F(0)


def _returns(laid: list[dict[Key, Fraction]], every: list[Bar], figure: Figure, shape: Shape,
             ) -> tuple[list[int], Fraction]:
    """Where a figure is played, not overlapping, from the first bar on, and
    how much those places have in common with it, in bars."""
    found, common, at, bars = [], F(0), 0, len(shape)
    while at + bars <= len(laid):
        alike = _alike(figure, _figure(laid, at, bars)) if _shape(every, at, bars) == shape else F(0)
        if alike >= ALIKE:
            found.append(at)
            common += alike * bars
            at += bars
        else:
            at += 1
    return found, common


def _loop(laid: list[dict[Key, Fraction]], every: list[Bar]) -> tuple[int, list[int]] | None:
    playing = sum(1 for bar in laid if bar)
    best: tuple[Fraction, int, list[int]] | None = None
    for bars in LOOPS:
        chosen: tuple[Fraction, int, list[int]] | None = None
        for start in range(len(laid) - bars + 1):
            figure, shape = _figure(laid, start, bars), _shape(every, start, bars)
            if not figure or shape is None:
                continue
            found, common = _returns(laid, every, figure, shape)
            if chosen is None or common > chosen[0]:
                chosen = (common, bars, found)
        if chosen and len(chosen[2]) > 1 and 2 * bars * len(chosen[2]) >= playing \
                and (best is None or chosen[0] > best[0] + CLOSE * playing):
            best = chosen
    return None if best is None else (best[1], best[2])


def _written(laid: list[dict[Key, Fraction]], starts: list[int], bars: int, select: str,
             names: tuple[str, ...], pitched: bool) -> list[dict[str, Any]]:
    held: dict[tuple[int, Key], list[Fraction]] = defaultdict(list)
    for start in starts:
        for j in range(bars):
            for key, length in laid[start + j].items():
                held[(j, key)].append(length)
    kept = {place: lengths for place, lengths in held.items() if 2 * len(lengths) > len(starts)}
    together: dict[tuple[int, Fraction], list[int]] = defaultdict(list)
    for j, (at, sound) in kept:
        if isinstance(sound, int):
            together[(j, at)].append(sound)
    notes = []
    for (j, (at, sound)), lengths in sorted(kept.items(), key=lambda kv: (
            kv[0][0], kv[0][1][0], kv[0][1][1] if isinstance(kv[0][1][1], int) else -1)):
        pitches = together[(j, at)]
        note: dict[str, Any] = {"bar": j, "at": rules._length(at),
                                "duration": rules._length(sorted(lengths)[(len(lengths) - 1) // 2]),
                                "share": {"count": len(lengths), "of": len(starts)}}
        if isinstance(sound, int):
            note["pitch"] = sound
            if pitched:
                note["name"] = names[sound % 12]
        else:
            note[sound] = True
        if select in LINES:
            note["line"] = sound == LINES[select](pitches) if isinstance(sound, int) else not pitches
        notes.append(note)
    return notes


# ---------------------------------------------------------------------------
# The view


def _contract(record: dict[str, Any]) -> tuple[str, str]:
    contract = record.get("contract") or ("", "")
    return contract[0], contract[1]


def _refs(record: dict[str, Any], role: str) -> list[dict[str, Any]]:
    return [r for r in record.get("refs", []) if r.get("role") == role]


def _pin_of(record: dict[str, Any]) -> dict[str, Any]:
    return {"id": record.get("id", record.get("object_id")), "revision_id": record["revision_id"]}


def _about(record: dict[str, Any], source: dict[str, str]) -> bool:
    return [(r["id"], r.get("revision_id")) for r in _refs(record, "source")] == [(source["id"], source["revision_id"])]


def _plain(record: dict[str, Any]) -> dict[str, Any]:
    return {k: record[k] for k in ("payload", "refs", "revision_id", "agent") if k in record}


def _pinned(world: list[dict[str, Any]], pin: dict[str, Any], contracts: Any, what: str) -> dict[str, Any]:
    found = next((r for r in world if r.get("revision_id") == pin["revision_id"]), None)
    if found is None or found.get("id", found.get("object_id")) != pin["id"]:
        raise ViewError("view_subject_not_found", f"no record is {pin['revision_id']}")
    if _contract(found) not in contracts:
        raise _bad(f"{pin['revision_id']} is not {what}")
    return found


def track_of(payload: dict[str, Any]) -> str:
    """Which separated track a part is heard in: what version 2 says, or for a
    claim that does not say, its stem, its bass mark, or a part of that very
    name; anything else is `other`."""
    stem = payload.get("stem")
    said = (payload.get("track"), stem.get("output") if isinstance(stem, dict) else None,
            "bass" if payload.get("bass") else None, payload.get("part"),
            "drums" if payload.get("unpitched") else None)
    return next((name for name in said if name in rules.TRACKS), "other")


def _origin(claim: dict[str, Any]) -> str:
    return "document" if _refs(claim, "document") else "machine" if _refs(claim, "run") else "person"


ORDER = ("person", "document", "machine")


@dataclass
class _Part:
    claim: dict[str, Any]
    range: tuple[int, int]
    notes: list[dict[str, Any]]        # its notes, less what its caveats withhold
    chosen: list[dict[str, Any]]       # groove claims about it, a person's first


def _unread(parts: list[_Part], start: int, end: int) -> list[dict[str, int]]:
    """What no notes claim of a track covers of a stretch."""
    gaps, at = [], start
    for low, high in sorted(p.range for p in parts):
        if low > at:
            gaps.append({"start_sample": at, "end_sample": min(low, end)})
        at = max(at, high)
        if at >= end:
            break
    if at < end:
        gaps.append({"start_sample": at, "end_sample": end})
    return [g for g in gaps if g["start_sample"] < g["end_sample"]]


def _chosen_loop(part: _Part, every: list[Bar], bars: list[Bar], grid: Grid,
                 laid: list[dict[Key, Fraction]]) -> tuple[int, list[int], dict[str, Any]] | None:
    """The first groove claim about this part whose figure is played here."""
    for claim in part.chosen:
        payload = claim["payload"]
        there = every[payload["start_bar"]:payload["start_bar"] + payload["bars"]]
        low, high = there[0].start, there[-1].end
        inside = [n for n in part.notes if low - (high - low) <= n["onset_sample"] < high]
        figure = _figure(_laid(_heard(inside, there), grid, there), 0, len(there))
        shape = _shape(there, 0, len(there))
        found = _returns(laid, bars, figure, shape)[0] if figure and shape is not None else []
        if found:
            return len(there), found, claim
    return None


def _groove(part: _Part, every: list[Bar], bars: list[Bar], names: tuple[str, ...]) -> dict[str, Any] | None:
    payload = part.claim["payload"]
    # The beat before the stretch is offered too: a note a hair early is its first.
    early = (bars[0].end - bars[0].start) // 4
    near = [n for n in part.notes if bars[0].start - early <= n["onset_sample"] < bars[-1].end]
    heard = _heard(near, bars)
    grid, tells = _grid(heard)
    laid = _laid(heard, grid, bars)
    if not any(laid):
        return None
    chosen = _chosen_loop(part, every, bars, grid, laid)
    if chosen is not None:
        count, starts, claim = chosen
        select = claim["payload"].get("select", "highest")
    else:
        found, claim, select = _loop(laid, bars), None, "highest"
        count, starts = found if found is not None else (len(bars), [0])
    answer = {
        "notes_claim": _pin_of(part.claim),
        "part": payload["part"], "from": _origin(part.claim), "agent": part.claim.get("agent"),
        "bars": count, "bar_lengths": [rules._length(bar.length) for bar in bars[starts[0]:starts[0] + count]],
        "loop": len(starts) > 1 or claim is not None,
        "feel": grid.feel if tells else None,
        "returns": [{"bar": s, "start_sample": bars[s].start, "end_sample": bars[s + count - 1].end} for s in starts],
        "notes": _written(laid, starts, count, select, names, "unpitched" not in payload),
    }
    if "played_by" in payload:
        answer["played_by"] = payload["played_by"]
    if claim is not None:
        answer["groove_claim"] = _pin_of(claim)
        if "label" in claim["payload"]:
            answer["label"] = claim["payload"]["label"]
    return answer


def _parts(world: list[dict[str, Any]], source: dict[str, str], stream: dict[str, Any], meter: dict[str, Any],
           layer: int) -> tuple[dict[str, list[_Part]], int, list[dict[str, Any]]]:
    """The parts of this recording by track; how many arrangements were left
    out, since a document that rewrites the song for one instrument does not
    say what that instrument plays here; and the groove claims whose bars
    cannot be found, or were not read (`world/caveats.py`)."""
    heads = [r for r in world if r.get("head", True)]
    grooves = [r for r in heads if _contract(r) == rules.GROOVE and _about(r, source)]
    by_track: dict[str, list[_Part]] = {name: [] for name in rules.TRACKS}
    arrangements, lost = 0, []
    for claim in heads:
        if _contract(claim) not in NOTES or not _about(claim, source):
            continue
        try:
            with noting() as caveats:
                rules.check_notes(_plain(claim), _plain(stream), version=_contract(claim)[1])
            named = [g for g in grooves if _refs(g, "notes")[0]["revision_id"] == claim["revision_id"]
                      and _refs(g, "meter")[0]["revision_id"] == meter["revision_id"]
                      and g["payload"].get("layer", 0) == layer]
            chosen = []
            for groove in named:
                with noting() as wrong:
                    rules.check_groove(_plain(groove), _plain(stream), _plain(claim), _plain(meter))
                (lost if any(c.get("withholds") in ("figure", "notes") for c in wrong) else chosen).append(groove)
        except (ValueError, KeyError, TypeError, IndexError) as error:
            raise _bad(f"a record the view reads is malformed: {error}") from None
        if claim["payload"].get("arrangement"):
            arrangements += 1
            continue
        chosen.sort(key=lambda g: (ORDER.index(_origin(g)), g["revision_id"]))
        by_track[track_of(claim["payload"])].append(
            _Part(claim, rules.notes_range(claim, stream["payload"]["sample_count"]),
                  rules.as_read(claim["payload"]["notes"], caveats), chosen))
    for parts in by_track.values():
        parts.sort(key=lambda p: (ORDER.index(_origin(p.claim)), p.claim["payload"]["part"], p.claim["revision_id"]))
    return by_track, arrangements, lost


def grooves(world: list[dict[str, Any]], subject: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    source = subject["source"]
    meter = _pinned(world, subject["meter"], rules.TIMED_METER, "a timed meter layers claim")
    if not _about(meter, source):
        raise _bad("subject meter must be a timed meter layers claim about the source")
    streams = _refs(meter, "stream")
    if len(streams) != 1:
        raise _bad("subject meter must pin one stream")
    stream = _pinned(world, subject["stream"], {AUDIO_STREAM}, "an audio stream claim")
    if streams[0]["revision_id"] != stream["revision_id"]:
        raise _bad("subject stream must be the one the meter counts its samples in")
    every = _bars(meter, params["layer"])
    if "form_spans" in subject:
        spans_claim = _pinned(world, subject["form_spans"], FORM_SPANS, "a form spans claim")
        if not _about(spans_claim, source):
            raise _bad("subject form_spans must be about the source")
        stretches = [{k: span[k] for k in ("start_sample", "end_sample", "label") if k in span}
                     for span in spans_claim["payload"]["spans"]]
    else:
        stretches = subject.get("spans") or [{"start_sample": every[0].start, "end_sample": every[-1].end}]
    by_track, arrangements, lost = _parts(world, source, stream, meter, params["layer"])
    names = key_pitch_names(params["key"])
    answered = []
    for stretch in stretches:
        start, end = stretch["start_sample"], stretch["end_sample"]
        # A bar is in the stretch that holds its middle, so an edge a little
        # off its downbeat costs no bar.
        bars = [bar for bar in every if start <= (bar.start + bar.end) // 2 < end]
        low, high = (bars[0].start, bars[-1].end) if bars else (start, end)
        tracks = []
        for name, parts in by_track.items():
            here = [p for p in parts if p.range[0] < high and p.range[1] > low]
            unread = _unread(here, low, high)
            sounding = [p for p in here if any(low <= n["onset_sample"] < high for n in p.notes)]
            found = [g for g in (_groove(p, every, bars, names) for p in sounding) if g] if bars else []
            tracks.append({"track": name, "status": "read" if sounding else "not_read" if unread else "silent",
                           "grooves": found, "unread": unread})
        answered.append({**stretch, "bars": len(bars), "tracks": tracks})
    return {"sample_rate": stream["payload"]["sample_rate"], "stretches": answered, "arrangements_left_out": arrangements,
            **({"groove_claims_left_out": [_pin_of(g) for g in lost]} if lost else {}),
            "rule": "the 1, 2 or 4 bar loop with the most in common over its returns, else the whole stretch"}


QUESTION = "What does each part play round and round in each section, and which parts has nobody read?"
