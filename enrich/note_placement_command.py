"""`enrich align-notes`: place a MIDI or Guitar Pro document's notes on a
recording (ADR 0141 section 1; the method is `note_placement.py`) and propose
them to Door under one derivation run.

It reads the document's bytes with the readers in `documents/transcriptions`,
and from the archive, about the mix's stream: one machine meter claim with a
beat-only layer (`--beats` when there are several), every machine chord claim,
and every machine notes claim, those that say `bass` as the bass line. A claim
that itself places a document is never read, so an earlier placement does not
bear out a later one. The run's `used` pins the mix, the stream, the document
and each of those claims; the outputs cite the meter claim in `derived_from`.

It proposes one timed meter claim with the placed bars, and one notes version
2 claim for each part of each placed stretch, its `track` guessed from the
part's name and instrument. `--arrangement` says the document rewrites the
song for its instrument, which nothing in a file tells. The answer's `parts`
gives each part's track and how many of its notes the machine also heard, in
place and moved, so a person can see which to doubt.

No released specification installs notes version 2 yet. Against an archive
without it the command is refused; `--report` places the document and prints
the answer all the same, and proposes nothing.

A document the method refuses proposes nothing and answers `nothing_proposed`
with `code` `low_confidence`, the reason and the numbers. A rerun on the same
inputs is `unchanged`.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Callable

import adapter
from align_command import (CHORDS_V1, CHORDS_V2, METER_V1, METER_V2, METER_V3, AlignCommandError, _about, _choose,
                           _ref)

READERS = Path(__file__).resolve().parents[1] / "documents" / "transcriptions"
NOTES_V1 = ("archive.claim/notes", "1")
NOTES_V2 = ("archive.claim/notes", "2")


class AlignNotesError(Exception):
    pass


def add_arguments(command: argparse.ArgumentParser) -> None:
    command.add_argument("--artifact", required=True, help="the mix Artifact's object identifier")
    command.add_argument("--stream", help="its audio_stream claim, when it has several")
    command.add_argument("--document", required=True, help="the MIDI or Guitar Pro document Artifact")
    command.add_argument("--beats", help="the machine's timed meter_layers claim to place on, when there are several")
    command.add_argument("--arrangement", action="store_true",
                         help="the document rewrites the song for its instrument: say so in every notes claim")
    command.add_argument("--report", action="store_true", help="place the document and print the answer; propose nothing")


def read_document(data: bytes) -> tuple[list[Any], list[Any], dict[str, Any]]:
    """The file's played bars and parts, and what a person should know of the
    reading."""
    if str(READERS) not in sys.path:
        sys.path.append(str(READERS))   # last, so that its plain names shadow nothing
    import reading
    import transcription
    import note_placement as method
    try:
        found = reading.read(data)
        played = transcription.played_order(found.bars)
    except transcription.TranscriptionError as exc:
        raise AlignNotesError(f"the document cannot be read: {exc}") from exc
    bars = [method.PlayedBar(k, found.bars[k].numerator, found.bars[k].denominator) for k in played.order]
    parts = [method.Part(index, track.name, method.track_of(track.name, track.program, track.percussion),
                         track.percussion, tuple(transcription.played_notes(track, played)), tuple(track.strings),
                         track.capo)
             for index, track in enumerate(found.tracks)]
    return bars, parts, {"stopped_by": played.stopped_by, "left_out": found.left_out}


def recording_of(stream: dict[str, Any], beats: dict[str, Any], chords: list[dict[str, Any]],
                 notes: list[dict[str, Any]]) -> Any:
    """The payloads of the machine's claims as the method reads them."""
    import note_placement as method
    layer = next(layer for layer in beats["layers"] if "beats" in layer)
    spans = []
    for payload in chords:
        for span in payload["spans"]:
            first = span["readings"][0]
            tones = {*first.get("tones", ()), *([first["root"]] if "root" in first else ())}
            if tones:
                spans.append((span["start_sample"], span["end_sample"], frozenset(tones)))

    def heard(payloads: list[dict[str, Any]]) -> tuple[Any, ...]:
        return tuple(method.Heard(n["onset_sample"], n["offset_sample"], n["pitch"])
                     for payload in payloads if "unpitched" not in payload for n in payload["notes"] if "pitch" in n)

    return method.Recording(stream["sample_rate"], stream["sample_count"], tuple(layer["beats"]), tuple(spans),
                            heard([payload for payload in notes if "bass" in payload]), heard(notes))


def run(args: argparse.Namespace, env: dict[str, str], reader: adapter.ArchiveReader,
        staging: adapter.Staging | None, choose_stream: Callable,
        content_path: Callable) -> tuple[int, dict[str, Any]]:
    import align  # loads numpy, so not at the top (see align_command.py)
    import note_placement as method
    form, rules = align.world_module("form"), align.world_module("notes")
    if not args.report:
        for contract in (adapter.RUN_CONTRACT, METER_V2, NOTES_V2):
            reader.citation(contract)
    started = adapter.now()
    artifact, document = reader.head(args.artifact), reader.head(args.document)
    for record in (artifact, document):
        if record["shape"] != "artifact":
            raise AlignNotesError(f"{record['object_id']} is a {record['shape']}, not an Artifact")
    if document["object_id"] == artifact["object_id"]:
        raise AlignNotesError("the document and the mix are one Artifact")
    stream = choose_stream(reader, artifact, args.stream)

    def machine(record: dict[str, Any]) -> bool:
        return (_about(record, artifact, stream)
                and not any(_ref(record, role) for role in ("document", "meter", "sequence")))

    try:
        beats = _choose(reader, args.beats, (METER_V1, METER_V2, METER_V3),
                        lambda r: machine(r) and any("beats" in layer for layer in r["payload"].get("layers", [])),
                        "a machine meter_layers claim with a beat-only layer about this stream")
    except AlignCommandError as exc:
        raise AlignNotesError(str(exc)) from exc

    def every(*contracts: tuple[str, str]) -> list[dict[str, Any]]:
        return sorted((r for r in reader.heads.values() if r["shape"] == "claim"
                       and any(reader.cites(r, c) for c in contracts) and machine(r)), key=lambda r: r["object_id"])

    chords, notes = every(CHORDS_V1, CHORDS_V2), every(NOTES_V1, NOTES_V2)
    bars, parts, read = read_document(content_path(reader.root, document).read_bytes())
    recording = recording_of(stream["payload"], beats["payload"], [r["payload"] for r in chords],
                             [r["payload"] for r in notes])
    pin = lambda record: {"id": record["object_id"], "revision_id": record["revision_id"]}
    answer: dict[str, Any] = {"artifact": pin(artifact), "document": pin(document), **read}
    found = method.place(bars, parts, recording)
    if isinstance(found, method.Refused):
        return 3, {**answer, "status": "nothing_proposed", "code": "low_confidence", "detail": found.detail,
                   **found.numbers}
    answer.update(found.numbers())
    answer["parts"] = [{"part": part.index, "name": part.name, "track": part.track,
                        **({"notes": found.heard[part.index][0], "heard": round(found.heard[part.index][1], 2),
                            "heard_moved": round(found.heard[part.index][2], 2)} if part.index in found.heard else {})}
                       for part in parts]
    to = lambda role, record: adapter.Pin(role, record["object_id"], record["revision_id"])
    refs = (to("source", artifact), to("stream", stream), to("document", document), to("derived_from", beats))
    outputs = [adapter.Output(METER_V2, "meter", method.meter_payload(bars, recording, found), refs)]
    outputs += [adapter.Output(NOTES_V2, name, payload, refs)
                for name, payload in method.notes_payloads(bars, parts, recording, found, args.arrangement)]
    about = {"payload": stream["payload"], "refs": stream["refs"], "revision_id": stream["revision_id"]}
    for output in outputs:
        claim = {"payload": output.payload, "refs": [ref.ref() for ref in output.refs]}
        try:
            if output.contract == NOTES_V2:
                rules.check_notes(claim, about, version="2")
            else:
                form.check_meter_layers_v2(claim, about)
        except ValueError as exc:
            raise AlignNotesError(f"World refuses the placement's {output.name} claim: {exc}") from exc
    if args.report:
        return 0, {**answer, "status": "placed", "claims": len(outputs)}
    import numpy
    result = adapter.RunResult(
        agent=method.AGENT, method_id=method.METHOD_ID, method_version=method.METHOD_VERSION,
        software=(method.SOFTWARE, ("numpy", numpy.__version__)), started_at=started, ended_at=adapter.now(),
        used=tuple(to("used", r) for r in (artifact, stream, document, beats, *chords, *notes)),
        outputs=tuple(outputs), parameters={**method.PARAMETERS, "arrangement": args.arrangement,
                                            "transposition": found.transposition})
    previous = reader.equivalent_run(result)
    if previous is not None:
        return 0, {**answer, "status": "unchanged", "run": pin(previous)}
    admission = adapter.propose(reader, result, door=args.door, staging=staging, dry_run=args.dry_run, env=env)
    return 0, {**answer, **admission.as_json()}
