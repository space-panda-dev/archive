"""The song bench (ADR 0132): where a machine says each song on a rehearsal
recording starts and ends, scored against the songs a person accepted.

A song set lives under the bench root as `sets/<name>.json` with contract
`archive-bench-song-set/1`. It holds the answers itself: each item is one
recording (its sha256 is the item's id) and the songs on it, in seconds.
`make_set` writes one from an `archive export` a person saved to a file; the
bench opens no archive. Songs come at two levels:

- `rough`: accepted in V2, whose cuts could only land on fixed
  parcels. It says a song is there. Its edges are never scored.
- `exact`: cut in Review, where an edge goes where the person puts it. An
  edge a recorder's rollover made, where the song goes on in another
  recording, is not one a person placed, so it is not scored either; nor is
  one at the recording's own start or end, where there was nothing to cut.

An **offer** is one span a variant suggests as a song. An offer **holds** a
song when it covers at least half of it (`HELD`, Review's own share). Per
recording (`score_item`):

- `missed`: songs whose offers together cover less than half of them;
- `joined`: for each offer, the songs it holds beyond the first, which is
  the number of cuts a person must then add by hand;
- `split`: songs covered by two or more offers that each lie mostly in it;
- `extra`: offers that hold no song and lie mostly in none, counted only on a
  recording a person says is reviewed from end to end (`complete`).
  Elsewhere such an offer may be a song nobody has marked yet, so it is
  `unjudged`, which is no fault;
- `edges`: how far, in seconds, one offer's edge is from each exact edge, for
  songs one offer holds alone.

The gate is on `missed` and `joined` together, the mistakes a person has to
mend by hand: a rise in any group fails. The rest is shown, not gated.

A **trial** (`Finder`) is a finder in a folder anywhere: an extractor
(`docs/adding-an-extractor.md`) with one `spans` output, each span an offer.
It is named on the command line and never registered here, and it is compared
with today's finder song by song (`against`).
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import statistics
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Protocol

from .run import cost
from .sets import BenchError, FileRef, _file, sha256_file

SET_CONTRACT = "archive-bench-song-set/1"
RESULT_CONTRACT = "archive-bench-song-result/1"
LEVELS = ("rough", "exact")
SUBSETS = ("tune", "test")
HELD = 0.5
COUNTS = ("songs", "missed", "joined", "split", "offers", "extra", "unjudged")

OCCURRENCE = "archive.claim/song_occurrence"
SELECTION = "archive.claim/audio_selection"
SUGGESTIONS = "archive.claim/span_suggestions"
STREAM = "archive.claim/audio_stream"
SESSION = "archive.claim/session_parts"
TRANSLATION = "archive.migration/selection_translation"
JUDGMENT = "archive.assessment/judgment"

Span = tuple[float, float]


def _enrich(name: str):
    """A module of `enrich/`, whose modules import each other by bare name."""
    import importlib
    folder = str(Path(__file__).resolve().parents[1])
    if folder not in sys.path:
        sys.path.insert(0, folder)
    return importlib.import_module(name)


# ---------------------------------------------------------------------------
# The set


class SongItem:
    def __init__(self, id: str, label: str, subset: str, complete: bool, recording: FileRef,
                 songs: tuple[dict[str, Any], ...]):
        self.id, self.label, self.subset, self.complete = id, label, subset, complete
        self.recording, self.songs = recording, songs


class SongSet:
    def __init__(self, name: str, digest: str, items: tuple[SongItem, ...]):
        self.name, self.digest, self.items = name, digest, items


def _songs(value: Any, where: str, seconds: float, errors: list[str]) -> None:
    if not isinstance(value, list):
        errors.append(f"{where}: must be a list")
        return
    previous = 0.0
    for n, song in enumerate(value):
        at = f"{where}[{n}]"
        if not isinstance(song, dict) or set(song) != {"start", "end", "level", "scored", "unmoved"}:
            errors.append(f"{at}: must be an object with start, end, level, scored and unmoved")
            return
        start, end = song["start"], song["end"]
        if not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in (start, end)) \
                or not 0 <= start < end <= seconds + 0.001:
            errors.append(f"{at}: needs seconds with 0 <= start < end, inside the recording")
            return
        if start < previous:
            errors.append(f"{at}: songs must be in order of their start")
        previous = start
        if song["level"] not in LEVELS:
            errors.append(f"{at}.level: one of {LEVELS}")
        for key in ("scored", "unmoved"):
            if not isinstance(song[key], list) or not set(map(str, song[key])) <= {"start", "end"}:
                errors.append(f"{at}.{key}: a list of 'start' and 'end'")
        if song["level"] == "rough" and song["scored"]:
            errors.append(f"{at}.scored: a rough song's edges are never scored")


def parse_set(name: str, raw: Any, digest: str = "") -> SongSet:
    """Validate a song set; every problem is reported at once."""
    errors: list[str] = []
    if not isinstance(raw, dict):
        raise BenchError(f"set {name}: the manifest must be a JSON object")
    for key, wanted in (("contract", SET_CONTRACT), ("set", name), ("task", "songs")):
        if raw.get(key) != wanted:
            errors.append(f"{key}: must be {wanted!r}, not {raw.get(key)!r}")
    items_raw = raw.get("items")
    if not isinstance(items_raw, list) or not items_raw:
        errors.append("items: must be a non-empty list")
        items_raw = []
    items, seen = [], set()
    for n, it in enumerate(items_raw):
        if not isinstance(it, dict):
            errors.append(f"items[{n}]: must be an object")
            continue
        where = f"items[{n}] ({it.get('label')})"
        if not isinstance(it.get("label"), str) or not it.get("label"):
            errors.append(f"{where}.label: must be a non-empty string")
        if it.get("subset") not in SUBSETS:
            errors.append(f"{where}.subset: one of {SUBSETS}")
        if not isinstance(it.get("complete"), bool):
            errors.append(f"{where}.complete: true or false")
        recording = _file(f"{where}.recording", it.get("recording"), errors, audio=True)
        if recording is not None:
            if it.get("id") != recording.sha256:
                errors.append(f"{where}.id: must be the sha256 of its recording")
            _songs(it.get("songs"), f"{where}.songs", recording.seconds, errors)
        if it.get("id") in seen:
            errors.append(f"{where}.id: listed twice")
        seen.add(it.get("id"))
        if not errors:
            items.append(SongItem(it["id"], it["label"], it["subset"], it["complete"], recording, tuple(it["songs"])))
    if errors:
        raise BenchError(f"set {name} is not valid:\n  " + "\n  ".join(errors))
    return SongSet(name, digest, tuple(items))


def verify(root: Path, song_set: SongSet) -> None:
    """Every recording present and unchanged, before any variant runs."""
    problems = []
    for item in song_set.items:
        path = root / item.recording.path
        if not path.is_file():
            problems.append(f"{item.label}: the recording {path} is missing")
        elif sha256_file(path) != item.recording.sha256:
            problems.append(f"{item.label}: the recording {path} has changed (its digest is not {item.id})")
    if problems:
        raise BenchError(f"set {song_set.name} cannot run:\n  " + "\n  ".join(problems))


# ---------------------------------------------------------------------------
# Making a set from an export


def _overlap(a: Span, b: Span) -> float:
    return max(0.0, min(a[1], b[1]) - max(a[0], b[0]))


def _extent(song: dict[str, Any]) -> Span:
    return song["start"], song["end"]


def _distinct(songs: Iterable[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """One entry per song: of two that share more than half of the shorter,
    the exact one stays, then the longer. Returns them in order of start, and
    how many were dropped."""
    kept: list[dict[str, Any]] = []
    dropped = 0
    for song in sorted(songs, key=lambda s: (s["level"] != "exact", s["start"] - s["end"], s["start"])):
        a = _extent(song)
        if any(_overlap(a, b) > 0.5 * min(a[1] - a[0], b[1] - b[0]) for b in map(_extent, kept)):
            dropped += 1
        else:
            kept.append(song)
    return sorted(kept, key=lambda s: (s["start"], s["end"])), dropped


def subset_of(name: str) -> str:
    """`tune` or `test`, by the rehearsal's own id, so that every recording of
    one rehearsal is on one side and nothing moves as rehearsals are added."""
    return SUBSETS[hashlib.sha256(name.encode()).digest()[0] % 2]


def make_set(name: str, export: dict[str, Any], complete: Iterable[str] = ()) -> tuple[dict[str, Any], dict[str, int]]:
    """A song set from an export: every accepted song on every recording that
    has one, and every recording in `complete` (sha256 digests), which a
    person says is reviewed from end to end. Also returns what was left out.

    A song is a head `song_occurrence`, at the current revision of each
    selection it names, on that selection's first track: a second track is
    another microphone's copy of the same performance. A song or selection
    whose whole claim a head judgment withdraws or rejects is left out."""
    if export.get("status", "ok") != "ok":
        raise BenchError(f"the export is not complete (status {export.get('status')!r})")
    reader = _enrich("adapter").ArchiveReader.from_export(Path("."), export)

    def cites(record: dict[str, Any], contract: str) -> bool:
        return any(c.get("id") == contract for c in record.get("contracts", []))

    def refs(record: dict[str, Any], role: str) -> list[dict[str, Any]]:
        return [ref for ref in record.get("refs", []) if ref["role"] == role]

    heads: dict[str, list[dict[str, Any]]] = {c: [] for c in (OCCURRENCE, SUGGESTIONS, STREAM, SESSION, TRANSLATION,
                                                             JUDGMENT)}
    for record in reader.heads.values():
        for contract in heads:
            if record["shape"] == "claim" and cites(record, contract):
                heads[contract].append(record)
    translated = {ref["revision_id"] for r in heads[TRANSLATION] for ref in refs(r, "translated")}
    refused = {ref["revision_id"] for r in heads[JUDGMENT] for ref in refs(r, "assessment_of")
               if r["payload"]["verdict"] in ("withdrawn", "rejected")
               and not {"span", "entries", "reading"} & set(r["payload"])}
    session = {part["id"]: refs(r, "session")[0]["id"] for r in heads[SESSION] for part in refs(r, "part")}
    suggested: dict[str, set[float]] = {}
    for record in heads[SUGGESTIONS]:
        rate = record["payload"]["sample_rate"]
        for ref in refs(record, "source"):
            suggested.setdefault(ref["id"], set()).update(
                round(span[key] / rate, 3) for span in record["payload"]["spans"]
                for key in ("start_sample", "end_sample"))

    left_out = {"refused": 0, "duplicates": 0}
    found: dict[str, list[dict[str, Any]]] = {}
    for record in heads[OCCURRENCE]:
        for ref in refs(record, "selection"):
            selection = reader.heads.get(ref["id"])
            if selection is None or not cites(selection, SELECTION):
                raise BenchError(f"the export lacks the selection {ref['id']} of {record['object_id']}")
            if refused & {record["revision_id"], ref["revision_id"], selection["revision_id"]}:
                left_out["refused"] += 1
                continue
            payload = selection["payload"]
            pieces = payload["pieces"] if "pieces" in payload else payload["tracks"][0]["pieces"]
            on = [ref["id"] for ref in refs(selection, "piece")][:len(pieces)]
            if len(on) != len(pieces):
                raise BenchError(f"{selection['object_id']} has {len(pieces)} pieces and {len(on)} references")
            exact = selection["revision_id"] not in translated
            for artifact in dict.fromkeys(on):
                spans = [(p["start_sample"] / p["sample_rate"], p["end_sample"] / p["sample_rate"])
                         for p, a in zip(pieces, on) if a == artifact]
                song = {"start": round(min(s for s, _ in spans), 3), "end": round(max(e for _, e in spans), 3),
                        "level": "exact" if exact else "rough"}
                # An edge where the song goes on in another recording is the recorder's.
                song["scored"] = [edge for edge, own in (("start", on[0] == artifact), ("end", on[-1] == artifact))
                                  if exact and own]
                song["unmoved"] = [edge for edge in song["scored"] if song[edge] in suggested.get(artifact, ())]
                found.setdefault(artifact, []).append(song)

    wanted = set(complete)
    items = []
    for artifact in [r for r in reader.heads.values() if r["shape"] == "artifact"]:
        digest = artifact["payload"].get("content", {}).get("digest")
        if artifact["object_id"] not in found and digest not in wanted:
            continue
        streams = [r["payload"] for r in heads[STREAM]
                   if any(ref["id"] == artifact["object_id"] for ref in refs(r, "artifact"))]
        first = min(streams, key=lambda p: p["stream_index"], default={})
        if not first.get("sample_count"):
            raise BenchError(f"{digest} has no measured audio stream in the export")
        songs, dropped = _distinct(found.get(artifact["object_id"], []))
        left_out["duplicates"] += dropped
        hexdigest = digest.removeprefix("sha256:")
        items.append({"id": digest, "label": hexdigest[:8],
                      "subset": subset_of(session.get(artifact["object_id"], artifact["object_id"])),
                      "complete": digest in wanted,
                      "recording": {"path": f"recordings/{hexdigest}", "sha256": digest,
                                    "seconds": round(first["sample_count"] / first["sample_rate"], 3)},
                      "songs": songs})
    unknown = wanted - {item["id"] for item in items}
    if unknown:
        raise BenchError(f"the export has no recording {', '.join(sorted(unknown))}")
    made = {"contract": SET_CONTRACT, "set": name, "task": "songs", "items": sorted(items, key=lambda i: i["id"])}
    parse_set(name, made)
    return made, left_out


# ---------------------------------------------------------------------------
# Scoring


def score_item(item: SongItem, offers: list[Span]) -> dict[str, Any]:
    """One recording's counts, exact-edge distances and a verdict on each song
    (see the module). Every song of a joined run is `joined`."""
    previous = 0.0
    for start, end in offers:
        if not previous <= start < end:
            raise BenchError(f"{item.label}: offers must rise, not overlap, and not be empty")
        previous = end
    songs = [_extent(song) for song in item.songs]

    def holds(offer: Span, song: Span) -> bool:
        return _overlap(offer, song) >= HELD * (song[1] - song[0])

    def cut(song: dict[str, Any], edge: str) -> bool:
        """Whether the edge lies inside the recording, to the millisecond the
        set keeps, so that somebody had to place it."""
        return song[edge] > 0.001 if edge == "start" else song[edge] < item.recording.seconds - 0.001

    def within(offer: Span, song: Span) -> bool:
        return _overlap(offer, song) >= HELD * (offer[1] - offer[0])

    held = {offer: [song for song in songs if holds(offer, song)] for offer in offers}
    out: dict[str, Any] = {"songs": len(songs), "offers": len(offers), "missed": 0, "split": 0, "edges": [],
                           "verdicts": [],
                           "joined": sum(max(0, len(found) - 1) for found in held.values())}
    for song, extent in zip(item.songs, songs):
        if sum(_overlap(offer, extent) for offer in offers) < HELD * (extent[1] - extent[0]):
            out["missed"] += 1
            out["verdicts"].append("missed")
        elif any(len(found) > 1 and extent in found for found in held.values()):
            out["verdicts"].append("joined")
        elif sum(within(offer, extent) for offer in offers) > 1:
            out["split"] += 1
            out["verdicts"].append("split")
        else:
            out["verdicts"].append("found")
            alone = [offer for offer in offers if held[offer] == [extent]]
            if len(alone) == 1:
                out["edges"] += [{"off": round(alone[0][edge == "end"] - song[edge], 3),
                                  "unmoved": edge in song["unmoved"]} for edge in song["scored"] if cut(song, edge)]
    loose = sum(not held[offer] and not any(within(offer, song) for song in songs) for offer in offers)
    out["extra"], out["unjudged"] = (loose, 0) if item.complete else (0, loose)
    return out


def _totals(rows: list[dict[str, Any]]) -> dict[str, Any]:
    edges = [edge for row in rows for edge in row["edges"]]
    off = [abs(edge["off"]) for edge in edges]
    return {**{key: sum(row[key] for row in rows) for key in COUNTS}, "items": len(rows),
            "complete": sum(row["complete"] for row in rows), "exact_edges": len(edges),
            "unmoved_edges": sum(edge["unmoved"] for edge in edges),
            "edge_median_s": round(statistics.median(off), 3) if off else None,
            "edge_worst_s": max(off) if off else None}


# ---------------------------------------------------------------------------
# Variants: what a machine offers on one recording


class SongVariant(Protocol):
    name: str
    version: str

    def parameters(self) -> dict[str, Any]: ...

    def provenance(self) -> dict[str, Any]: ...

    def offers(self, audio: Path, work: Path) -> list[Span]: ...


def music_runs(spans: Iterable[tuple[int, int, str]]) -> list[tuple[int, int]]:
    """Review's rule for what it offers (its spec, RR-68): adjoining `music`
    and `unknown` spans are one offer; `talk` or `quiet` ends it."""
    out: list[tuple[int, int]] = []
    for start, end, kind in spans:
        if kind not in ("music", "unknown"):
            continue
        if out and out[-1][1] == start:
            out[-1] = (out[-1][0], end)
        else:
            out.append((start, end))
    return out


class Detector:
    """Today's finder: `enrich/detector.py` as `enrich detect` runs it, joined
    by Review's rule. The windows work matching suggests (ADR 0072) are not
    here: they need the archive's other recordings."""

    name = "detector"

    def __init__(self, preset: str = "jam") -> None:
        self.module, self.preset = _enrich("detector"), preset
        self.version = self.module.METHOD_VERSION

    def parameters(self) -> dict[str, Any]:
        return {**self.module.parameters(self.preset), "offers": "adjoining music and unknown spans are one"}

    def provenance(self) -> dict[str, Any]:
        return {"software": [list(entry) for entry in self.module.software()]}

    def offers(self, audio: Path, work: Path) -> list[Span]:
        probe = _enrich("probe")
        streams = probe.audio_streams(audio)
        if not streams:
            raise BenchError(f"{audio} has no audio stream")
        counted, reason = probe.count_stream(audio, streams[0])
        if counted is None:
            raise BenchError(f"{audio}: {reason}")
        stream = self.module.Stream(counted.stream_index, counted.sample_rate, counted.channel_count,
                                    counted.sample_count)
        try:
            found = self.module.detect(audio, stream, self.module.parameters(self.preset)["values"])
        except self.module.DetectorError as exc:
            raise BenchError(f"{audio}: {exc}") from exc
        return [(start / stream.sample_rate, end / stream.sample_rate) for start, end in music_runs(found.spans)]


VARIANTS: dict[str, Callable[[], SongVariant]] = {Detector.name: Detector}


class Finder:
    """A trial: the extractor in `folder`, run by `enrich/extract.py` with the
    shipped extractors beside it, so it may need any measurement they make.

    Its answers and the measurements are kept in the bench's own bank, never
    the live one, where a new entry makes the worker propose again. The
    measurements are reused from run to run. The finder's version is replaced
    by a digest of its folder's files, so an edit always runs again and nobody
    has to remember to change the version.

    The root's `config.json` may give `variants.finder` a `bank` (default
    `bank`, a folder under the root) and a `config`, the runner's own
    configuration file, for programs and parameters."""

    def __init__(self, root: Path, folder: Path) -> None:
        from .variants import load_config
        self.bank, self.extract = _enrich("bank"), _enrich("extract")
        settings = load_config(root)["variants"].get("finder", {}) if (root / "config.json").is_file() else {}
        self.store = (root / settings.get("bank", "bank")).expanduser().resolve()
        config = str((root / settings["config"]).expanduser()) if "config" in settings else None
        folder = folder.expanduser().resolve()
        try:
            raw = json.loads((folder / self.bank.MANIFEST).read_text(encoding="utf-8"))
            manifest = self.bank.check_manifest(raw, str(folder))
            self.config = self.extract.load_config(config)
            shipped = self.bank.Catalog.load([Path(d) for d in self.config.get("extractors", [])]
                                             or [self.bank.EXTRACTORS])
            self.name, self.version = manifest["id"], "trial." + folder_digest(folder)[:16]
            if self.name in VARIANTS:
                raise BenchError(f"{folder}: the id {self.name!r} is a registered variant's; give the trial its own")
            spans = [name for name, output in manifest["outputs"].items() if output["kind"] == "spans"]
            if len(spans) != 1:
                raise BenchError(f"{folder}: a song finder has one spans output, its songs, not {len(spans)}")
            self.output = spans[0]
            self.catalog = self.bank.Catalog([*shipped.extractors.values(), self.bank.Extractor(
                folder, {**manifest, "version": self.version})])
            self.catalog.check_overrides(self.config.get("parameters", {}), f"configuration {config}")
        except (OSError, ValueError, self.bank.BankError, self.extract.RunError) as exc:
            raise BenchError(f"the finder {folder} cannot be used: {exc}") from exc
        self.own_seconds, self.made = 0.0, dict.fromkeys(self.catalog.order([self.name])[:-1], 0)

    def parameters(self) -> dict[str, Any]:
        return {**self.catalog[self.name].manifest.get("parameters", {}),
                **self.config.get("parameters", {}).get(self.name, {})}

    def provenance(self) -> dict[str, Any]:
        return {"folder": str(self.catalog[self.name].directory),
                "measurements": {name: self.catalog[name].version for name in self.catalog.order([self.name])[:-1]}}

    def offers(self, audio: Path, work: Path) -> list[Span]:
        programs = {"python": sys.executable, "sh": "/bin/sh", **self.config.get("programs", {})}
        parameters = self.config.get("parameters", {})
        digest = sha256_file(audio)
        try:
            answer = self.extract.run_default(self.catalog, self.store, audio, self.extract.media_type_of(audio),
                                              digest, programs, parameters, None, [self.name], 1, False, False)
            if answer["status"] != "ok":
                raise BenchError(f"{self.name} failed on {audio.name[:8]}: " + "; ".join(
                    f"{name} {got['status']}: {got.get('error', '')}\n{got.get('log', '')}".rstrip()
                    for name, got in answer["extractors"].items() if got["status"] not in ("hit", "ran")))
            entry = self.bank.Bank(self.store, self.catalog, parameters).entry(digest, self.name)
            started, ended = (datetime.fromisoformat(entry.manifest[key]) for key in ("started_at", "ended_at"))
            self.own_seconds += (ended - started).total_seconds()
            for name in self.made:
                self.made[name] += answer["extractors"][name]["status"] == "ran"
            return [(span["start"], span["end"]) for span in entry.items(self.output)]
        except (self.bank.BankError, self.extract.RunError) as exc:
            raise BenchError(f"{self.name} on {audio.name[:8]}: {exc}") from exc


    def effort(self, audio_seconds: float) -> str:
        """What the finder itself costs, from when it last ran, and which
        measurements had to be made first: a rerun's own time says neither."""
        made = ", ".join(f"{name} on {count}" for name, count in self.made.items() if count) or "none"
        return (f"  finder {cost(self.own_seconds, audio_seconds)} s per minute of audio by itself; "
                f"measurements made this time: {made}")


def folder_digest(folder: Path) -> str:
    """A digest of every file in a finder's folder, by path and content,
    leaving out what Python and editors write beside them."""
    hasher = hashlib.sha256()
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        parts = path.relative_to(folder).parts
        if "__pycache__" not in parts and not any(part.startswith(".") for part in parts):
            hasher.update(json.dumps(["/".join(parts), sha256_file(path)]).encode() + b"\n")
    return hasher.hexdigest()


def build(name: str) -> SongVariant:
    if name not in VARIANTS:
        raise BenchError(f"no song variant {name!r}; known: {', '.join(sorted(VARIANTS))}")
    return VARIANTS[name]()


# ---------------------------------------------------------------------------
# Running, recording, the gate


def _cpu() -> float:
    """CPU seconds of this process and the programs it has waited for."""
    return sum(os.times()[:4])


def run_set(root: Path, song_set: SongSet, variant: SongVariant, log=print) -> dict[str, Any]:
    verify(root, song_set)
    rows = []
    for item in song_set.items:
        with tempfile.TemporaryDirectory(prefix="bench-songs-") as work:
            started, cpu = time.monotonic(), _cpu()
            offers = variant.offers(root / item.recording.path, Path(work))
            seconds, cpu = time.monotonic() - started, _cpu() - cpu
        row = {"id": item.id, "label": item.label, "subset": item.subset, "complete": item.complete,
               **score_item(item, offers), "offered": [[round(s, 3), round(e, 3)] for s, e in offers],
               "seconds": round(seconds, 2), "cpu_seconds": round(cpu, 2), "audio_seconds": item.recording.seconds}
        rows.append(row)
        log(f"  {item.label:<10} {row['songs']} songs: missed {row['missed']}, joined {row['joined']}, "
            f"split {row['split']}")
    groups = {"all": rows, **{s: [r for r in rows if r["subset"] == s] for s in SUBSETS}}
    audio = sum(r["audio_seconds"] for r in rows)
    return {"contract": RESULT_CONTRACT, "set": song_set.name, "set_sha256": song_set.digest, "input": "recording",
            "variant": {"name": variant.name, "version": variant.version, "parameters": variant.parameters(),
                        "provenance": variant.provenance()},
            "scoring": {"held": HELD},
            "finished": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "machine": platform.machine(),
            "items": rows, "totals": {name: _totals(found) for name, found in groups.items() if found},
            "cost": {"seconds_per_minute": cost(sum(r["seconds"] for r in rows), audio),
                     "cpu_seconds_per_minute": cost(sum(r["cpu_seconds"] for r in rows), audio)}}


def compare(result: dict[str, Any], baseline: dict[str, Any]) -> list[str]:
    """The groups where more songs are missed or joined; empty when none is.
    Raises when the two were not scored against the same answers."""
    if result["variant"]["name"] != baseline["variant"]["name"]:
        raise BenchError(f"cannot compare {result['variant']['name']} with a baseline of {baseline['variant']['name']}")
    if (result["set_sha256"], result["scoring"]) != (baseline["set_sha256"], baseline["scoring"]):
        raise BenchError("the set has changed since the baseline; record it again")
    failures = []
    for group, base in baseline["totals"].items():
        now = result["totals"][group]
        if now["missed"] + now["joined"] > base["missed"] + base["joined"]:
            failures.append(f"{group}: missed {now['missed']} and joined {now['joined']}, "
                            f"up from {base['missed']} and {base['joined']}")
    return failures


def check_same_answers(song_set: SongSet, today: dict[str, Any]) -> None:
    if today["set_sha256"] != song_set.digest:
        raise BenchError(f"the set has changed since {today['variant']['name']}'s baseline; record it again")


def against(song_set: SongSet, result: dict[str, Any], today: dict[str, Any]) -> tuple[list[str], bool]:
    """A trial beside another variant's result on the same answers: lines to
    print, and whether it misses or joins more songs, in all the recordings
    the trial ran on. The other result is scored again here from what it
    offered, so both are judged by the same rules."""
    check_same_answers(song_set, today)
    offered = {row["id"]: [tuple(span) for span in row["offered"]] for row in today["items"]}
    ran = {row["id"]: row for row in result["items"]}
    pairs = []
    for item in song_set.items:
        if item.id in ran:
            old = {"complete": item.complete, "subset": item.subset, **score_item(item, offered[item.id])}
            pairs.append((item, old, ran[item.id]))
    old, new = _totals([o for _, o, _ in pairs]), _totals([n for _, _, n in pairs])
    lines = [f"  beside {today['variant']['name']}, on {len(pairs)} recordings:"]
    for key in ("missed", "joined", "split", "extra", "unjudged"):
        lines.append(f"    {key:<8} {old[key]:>4} -> {new[key]:<4} {new[key] - old[key]:+d}")
    if old["exact_edges"] or new["exact_edges"]:
        lines.append(f"    edges    {old['edge_median_s']} s -> {new['edge_median_s']} s median")
    better, worse = [], []
    for item, o, n in pairs:
        for song, was, now in zip(item.songs, o["verdicts"], n["verdicts"]):
            if (was == "found") != (now == "found"):
                (better if now == "found" else worse).append(
                    f"      {item.label}  {_clock(song['start'])} to {_clock(song['end'])}  {was} -> {now}")
    for name, found in (("songs it now gets right", better), ("songs it now gets wrong", worse)):
        lines += [f"    {name}: {len(found)}", *found]
    return lines, new["missed"] + new["joined"] > old["missed"] + old["joined"]


def _clock(seconds: float) -> str:
    whole = int(seconds)
    return f"{whole // 3600}:{whole // 60 % 60:02d}:{whole % 60:02d}"


def summary(result: dict[str, Any]) -> str:
    lines = [f"{result['set']} · {result['variant']['name']} ({result['variant']['version']})"]
    for group, t in result["totals"].items():
        lines.append(f"  {group:<5} {t['songs']} songs on {t['items']} recordings: missed {t['missed']}, "
                     f"joined {t['joined']}, split {t['split']}")
        extra = f"extra {t['extra']} on {t['complete']} complete recordings" if t["complete"] \
            else "extra not known (no recording is marked complete)"
        lines.append(f"        {t['offers']} offers: {extra}, {t['unjudged']} unjudged elsewhere")
        lines.append("        no exact edges yet" if not t["exact_edges"] else
                     f"        edges off by {t['edge_median_s']} s median, {t['edge_worst_s']} s worst, over "
                     f"{t['exact_edges']} exact edges ({t['unmoved_edges']} kept where a suggestion had put them)")
    lines.append(f"  cost  {result['cost']['cpu_seconds_per_minute']} CPU-seconds and "
                 f"{result['cost']['seconds_per_minute']} s per minute of audio")
    return "\n".join(lines)
