"""A song finder kept in a folder of its own, outside this repository: an
extractor (docs/adding-an-extractor.md) with one `spans` output, each span a
song it found.

`Finder` runs one with the shipped extractors beside it. The song bench scores
it that way (`bench songs try`, ADR 0132). `run` is `enrich suggest`: it
proposes what the finder found as `span_suggestions`, so that a person can
judge it in Review, and only ever to a scratch archive (ADR 0061). A trial's
claims would stay in a real archive for good, and Review shows a recording's
newest suggestions, so they would also hide today's finder's.

The claim says only what the finder says: each song is a `music` span, and the
rest of the recording is left unclassed. Review draws music spans that touch
as one offer, so a song that ends where the next begins ends one sample early.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Callable, Iterable

import adapter
import bank
import extract
import propose
import proposers

AGENT = "pkg:generic/archive-enrich-suggest@0.1.0"
SOFTWARE = ("archive-enrich-suggest", "0.1.0")
SPANS_CONTRACT = ("archive.claim/span_suggestions", "1")
MAX_SPANS = 10000
SCRATCH_PROTOCOL = "archive-scratch/1"  # shadow/scratch.py's, in the file beside each copy


class FinderError(Exception):
    """A finder that cannot be used or failed, or an archive it may not
    propose to. `answer` holds what was done before the failure."""

    def __init__(self, detail: str, answer: dict[str, Any] | None = None):
        super().__init__(detail)
        self.answer = answer or {}


def folder_digest(folder: Path) -> str:
    """A digest of every file in a finder's folder, by path and content,
    leaving out what Python and editors write beside them."""
    hasher = hashlib.sha256()
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        parts = path.relative_to(folder).parts
        if "__pycache__" not in parts and not any(part.startswith(".") for part in parts):
            hasher.update(json.dumps(["/".join(parts), bank.file_digest(path)]).encode() + b"\n")
    return hasher.hexdigest()


class Finder:
    """The extractor in `folder`, run by `extract.py`. It may need any
    measurement the shipped extractors make.

    Its answers and those measurements are kept in the bank at `store`, never
    the live one, where a new entry makes the worker propose again. The
    finder's version is replaced by a digest of its folder's files, so an edit
    always runs again and nobody has to remember to change the version."""

    def __init__(self, folder: Path, store: Path, config: str | None = None) -> None:
        self.folder, self.store = folder.expanduser().resolve(), store.expanduser().resolve()
        try:
            raw = json.loads((self.folder / bank.MANIFEST).read_text(encoding="utf-8"))
            manifest = bank.check_manifest(raw, str(self.folder))
            self.config = extract.load_config(config)
            shipped = bank.Catalog.load([Path(d) for d in self.config.get("extractors", [])] or [bank.EXTRACTORS])
            self.name, self.version = manifest["id"], "trial." + folder_digest(self.folder)[:16]
            spans = [name for name, output in manifest["outputs"].items() if output["kind"] == "spans"]
            if len(spans) != 1:
                raise FinderError(f"{self.folder}: a song finder has one spans output, its songs, not {len(spans)}")
            self.output = spans[0]
            self.catalog = bank.Catalog([*shipped.extractors.values(), bank.Extractor(
                self.folder, {**manifest, "version": self.version})])
            self.catalog.check_overrides(self.config.get("parameters", {}), f"configuration {config}")
        except (OSError, ValueError, bank.BankError, extract.RunError) as exc:
            raise FinderError(f"the finder {self.folder} cannot be used: {exc}") from exc
        self.measurements = self.catalog.order([self.name])[:-1]

    def parameters(self) -> dict[str, Any]:
        return {**self.catalog[self.name].manifest.get("parameters", {}),
                **self.config.get("parameters", {}).get(self.name, {})}

    def find(self, audio: Path, digest: str) -> tuple[bank.Entry, list[str]]:
        """The finder's entry for this recording, made when the bank lacks
        it, and the measurements that had to be made first."""
        programs = {"python": sys.executable, "sh": "/bin/sh", **self.config.get("programs", {})}
        parameters = self.config.get("parameters", {})
        try:
            answer = extract.run_default(self.catalog, self.store, audio, extract.media_type_of(audio), digest,
                                         programs, parameters, None, [self.name], 1, False, False)
            if answer["status"] != "ok":
                raise FinderError(f"{self.name} failed on {audio.name[:8]}: " + "; ".join(
                    f"{name} {got['status']}: {got.get('error', '')}\n{got.get('log', '')}".rstrip()
                    for name, got in answer["extractors"].items() if got["status"] not in ("hit", "ran")))
            entry = bank.Bank(self.store, self.catalog, parameters).entry(digest, self.name)
        except (bank.BankError, extract.RunError) as exc:
            raise FinderError(f"{self.name} on {audio.name[:8]}: {exc}") from exc
        return entry, [name for name in self.measurements if answer["extractors"][name]["status"] == "ran"]


# -- enrich suggest ------------------------------------------------------------

def check_scratch(archive: Path) -> None:
    """Refuse an archive that `shadow/scratch.py` did not make: the file it
    keeps beside each copy names it. The path is resolved first, so a link to
    another archive from inside a scratch directory is refused too."""
    archive = archive.resolve()
    state = archive.parent / "scratch.json"
    try:
        found = json.loads(state.read_text(encoding="utf-8"))
    except FileNotFoundError:
        found = None
    except (OSError, ValueError) as exc:
        raise FinderError(f"{state} could not be read: {exc}") from exc
    if not isinstance(found, dict) or found.get("protocol") != SCRATCH_PROTOCOL or archive.name != "archive" \
            or found.get("name") != archive.parent.name:
        raise FinderError(f"{archive} is not a scratch archive, and a finder on trial proposes to no other; make a "
                          "copy with shadow/scratch.py create")


def spans_of(songs: Iterable[dict[str, Any]], rate: int, count: int) -> list[dict[str, Any]]:
    """The claim's spans: see the module."""
    spans: list[dict[str, Any]] = []
    for song in songs:
        start, end = (proposers.sample_of(song[key], rate, count) for key in ("start", "end"))
        if end <= start:
            continue
        if spans and start < spans[-1]["end_sample"]:
            raise FinderError(f"the songs at {spans[-1]['start_sample'] / rate:.3f} s and {start / rate:.3f} s overlap")
        if spans and start == spans[-1]["end_sample"]:
            spans[-1]["end_sample"] -= 1
            if spans[-1]["end_sample"] == spans[-1]["start_sample"]:
                spans.pop()
        spans.append({"start_sample": start, "end_sample": end, "class": "music"})
    if len(spans) > MAX_SPANS:
        raise FinderError(f"{len(spans)} songs exceed the {MAX_SPANS} spans a suggestions claim holds")
    return spans


def suggest_one(finder: Finder, reader: adapter.ArchiveReader, artifact: dict[str, Any], stream: dict[str, Any],
                audio: Path, args: argparse.Namespace, staging: adapter.Staging | None,
                env: dict[str, str]) -> dict[str, Any]:
    answer: dict[str, Any] = {"artifact": propose.pin(artifact), "stream": propose.pin(stream)}
    started = adapter.now()
    entry, made = finder.find(audio, artifact["payload"]["content"]["digest"])
    answer["measured"] = made
    spans = spans_of(entry.items(finder.output), stream["payload"]["sample_rate"], stream["payload"]["sample_count"])
    if not spans:
        return {**answer, "status": "nothing_proposed", "detail": "the finder found no song"}
    made_by = entry.provenance(finder.output)
    refs = (adapter.Pin("source", artifact["object_id"], artifact["revision_id"]),
            adapter.Pin("stream", stream["object_id"], stream["revision_id"]))
    run = adapter.RunResult(
        agent=AGENT, method_id=f"trial/{finder.name}", method_version=finder.version,
        software=(SOFTWARE, *((item["name"], item["version"]) for item in made_by["software"])),
        started_at=started, ended_at=adapter.now(),
        used=tuple(adapter.Pin("used", ref.object_id, ref.revision_id) for ref in refs),
        outputs=(adapter.Output(contract=SPANS_CONTRACT, name="spans", refs=refs, payload={
            "sample_rate": stream["payload"]["sample_rate"], "spans": spans}),),
        parameters={"finder": finder.name, "parameters": finder.parameters(),
                    "feature": {key: made_by[key] for key in ("feature", "extractor", "entry")}})
    previous = reader.equivalent_run(run)
    if previous is not None:
        [claim] = [record for record in reader.records if reader.cites(record, SPANS_CONTRACT)
                   and any(ref["role"] == "run" and ref["revision_id"] == previous["revision_id"]
                           for ref in record["refs"])]
        return {**answer, "status": "unchanged", "songs": len(spans), "suggestions": propose.pin(claim)}
    admission = adapter.propose(reader, run, door=args.door, staging=staging, dry_run=args.dry_run, env=env)
    if not args.dry_run:
        reader.refresh(args.archive_command, env)
    [output] = admission.outputs
    return {**answer, "status": admission.status, "songs": len(spans),
            "suggestions": {"id": output["object_id"], "revision_id": output["revision_id"]}}


def run(args: argparse.Namespace, env: dict[str, str], reader_of: Callable[[], adapter.ArchiveReader],
        staging: adapter.Staging | None, stream_claims: Callable[..., list[dict[str, Any]]],
        choose_stream: Callable[..., dict[str, Any]], content_path: Callable[..., Path]) -> tuple[int, dict[str, Any]]:
    check_scratch(Path(args.archive))
    finder = Finder(Path(args.finder), Path(args.bank), args.config)
    reader = reader_of()
    for contract in (adapter.RUN_CONTRACT, SPANS_CONTRACT):
        reader.citation(contract)
    wanted = args.artifact or [record["object_id"] for record in reader.records if record["shape"] == "artifact"
                               and reader.heads.get(record["object_id"]) is record and stream_claims(reader, record)]
    answers: list[dict[str, Any]] = []
    for object_id in wanted:
        artifact = reader.head(object_id)
        if artifact["shape"] != "artifact":
            raise FinderError(f"{object_id} is a {artifact['shape']}, not an Artifact")
        try:
            stream = choose_stream(reader, artifact, None)
            propose.first_stream(stream_claims(reader, artifact), stream)
            answers.append(suggest_one(finder, reader, artifact, stream, content_path(reader.root, artifact), args,
                                       staging, env))
        except Exception as exc:
            # What was committed before it stays, and is said.
            raise FinderError(f"{object_id}: {exc}", {"recordings": answers}) from exc
    status = propose.strongest([answer["status"] for answer in answers])
    return (propose.NOTHING_PROPOSED if status == "nothing_proposed" else 0), {
        "status": status, "finder": {"id": finder.name, "version": finder.version}, "recordings": answers}


def add_arguments(command: argparse.ArgumentParser) -> None:
    command.add_argument("--finder", required=True, help="the folder that holds the finder")
    target = command.add_mutually_exclusive_group(required=True)
    target.add_argument("--artifact", action="append", help="a recording's object identifier; may be repeated")
    target.add_argument("--all", action="store_true", help="every Artifact with an audio stream claim")
    command.add_argument("--bank", required=True, help="where its answers and measurements are kept: never the live "
                                                       "feature bank")
    command.add_argument("--config", help="the extractor runner's configuration (extract.py --config)")
