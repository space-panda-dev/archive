"""`enrich propose`: bank features proposed as claims (ADR 0079, D1.4).

    enrich propose --archive <dir> (--artifact <object id> [--stream <claim id>] | --all)
                   [--proposers chords-jiang,chords-chordino,beats,bass] [--bank <root>] [--config <file>]
                   [--staging <annex>] [--export <file>] [--dry-run]

For each Artifact, each named proposer (`proposers.py`) reads the bank
entries of the Artifact's content and, when it finds what it needs, its
claims are proposed with one derivation run in one Door batch: the run's
method is the proposer's id and version, its `used` pins the mix Artifact
revision and the stream claim, its parameters Artifact holds the proposer's
settings and every feature it read, and its software is the proposer's and
every read entry's recorded software. Each claim pins the mix as `source`,
the stream claim as `stream`, and the run, and has the tool's Package URL as
its agent. World's own check of each contract runs before Door sees it. The
`transcript` proposer also admits its document, as an Artifact in the same
batch, which its claims pin (ADR 0104).

A recording made under `enrich backfill --songs` holds its expensive
features (stems, chords-jiang, pitch, notes) as region entries, made over its
song regions only (ADR 0112). Where a proposer lacks a whole-recording
feature, it is run again over each region the bank holds entries for
(`bank.regions`), reading through `bank.RegionView`: the whole entry wherever
one exists, else the region's. Each region is its own run, its settings
naming the region; region times are placed on the stream by the region's
start, so its claims say the same samples a whole run would over that span.
Whole entries are preferred: a proposer that finds what it needs whole is
never run per region. An explicit --region request instead selects only keys
made for that exact region (including its own stem placement); it neither
falls back to a whole entry nor changes automatic backfill precedence.

A run equivalent to a recorded one (same method, parameters, and inputs)
proposes nothing and answers `unchanged`: history stays quiet. A new
extractor version or a stem made again with other bits is a new key or
digest, so a new run, whose claims sit beside the old ones.

Under `--all` a recording that fails does not stop the others: each is tried,
and the command then fails, naming those that did. Only an archive that can no
longer be read stops it, since every later answer would rest on an old read.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Callable

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import adapter  # noqa: E402
import bank  # noqa: E402
import extract  # noqa: E402
import proposers  # noqa: E402

AGENT = "pkg:generic/archive-enrich-propose@0.1.0"
SOFTWARE = ("archive-enrich-propose", "0.1.0")
NOTHING_PROPOSED = 3
FAILURES_NAMED = 3  # in `detail`; `artifacts` holds every one
STRENGTH = ("nothing_proposed", "unchanged", "predicted", "committed")
STREAM_CONTRACT = ("archive.claim/audio_stream", "1")

# World's check of each contract a proposer makes, given the claim and the
# stream claim it pins: (module, function).
CHECKS: dict[tuple[str, str], tuple[str, str]] = {
    proposers.CHORD_STACKS: ("harmony", "check_chord_stacks_v2"),
    proposers.METER_LAYERS: ("form", "check_meter_layers_v2"),
    proposers.KEY_REGIONS: ("tonality", "check_key_regions"),
    proposers.TUNING: ("tonality", "check_tuning"),
    proposers.NOTES: ("notes", "check_notes"),
    proposers.FORM_SPANS: ("form", "check_form_spans"),
}


# Those whose check reads what the claim pins, given (claim, targets by revision).
TARGET_CHECKS: dict[tuple[str, str], tuple[str, str]] = {
    proposers.DOCUMENT_SOURCE: ("documents", "check_document_source"),
    proposers.TIMED_LYRICS: ("documents", "check_timed_lyrics"),
}


def check_planned(planned: proposers.Planned, documents: dict[str, bytes], artifact: dict[str, Any],
                  stream: dict[str, Any]) -> None:
    """World's own check of one planned claim. What the batch itself will
    hold (its documents and its run) has no revision yet, so each stands in
    the check under a name of its own."""
    if planned.contract in CHECKS:
        pins = {"artifact": pin(artifact), "stream": pin(stream)}
        world_check(planned.contract)(
            {"payload": planned.payload, "refs": [{"role": role, **pins[what]} for role, what in planned.pins]},
            {"payload": stream["payload"], "refs": stream["refs"], "revision_id": stream["revision_id"]})
        return
    target = lambda record, contract=None: {"id": record["object_id"], "shape": record["shape"],  # noqa: E731
                                            "payload": record["payload"], "refs": record["refs"],
                                            **({"contract": contract} if contract else {})}
    pins = {"artifact": pin(artifact), "stream": pin(stream)}
    targets = {artifact["revision_id"]: target(artifact), stream["revision_id"]: target(stream, STREAM_CONTRACT)}
    for name in [*documents, "run"]:
        revision = adapter.digest_of(name.encode())
        pins[name] = {"id": adapter.object_id(artifact["object_id"], "planned", name), "revision_id": revision}
        targets[revision] = {"id": pins[name]["id"], **({"shape": "claim", "contract": adapter.RUN_CONTRACT}
                                                       if name == "run" else {"shape": "artifact"})}
    claim = {"payload": planned.payload, "refs": [{"role": role, **pins[what]} for role, what in planned.pins]}
    module, function = TARGET_CHECKS[planned.contract]
    checks = proposers.world_module(module)
    claim["refs"].append({"role": "run", **pins["run"]})
    getattr(checks, function)(claim, targets)
    if planned.contract == proposers.TIMED_LYRICS:
        checks.check_locators(claim, documents[dict(planned.pins)["document"]])


def world_check(contract: tuple[str, str]) -> Callable[[dict[str, Any], dict[str, Any]], Any]:
    module, function = CHECKS[contract]
    return getattr(proposers.world_module(module), function)


class ProposeError(Exception):
    """The command refused, or a proposer failed; `answer` holds what the
    proposers before it made, which is kept."""

    def __init__(self, detail: str, answer: dict[str, Any] | None = None):
        super().__init__(detail)
        self.answer = answer or {}


class ArchiveUnread(ProposeError):
    """The archive could not be read again after a commit: no recording's
    fault, and nothing more can be proposed from the reader."""


def proposer_names(text: str) -> list[str]:
    names = [name.strip() for name in text.split(",") if name.strip()]
    unknown = [name for name in names if name not in proposers.PROPOSERS]
    if not names or unknown or len(set(names)) != len(names):
        raise ProposeError(f"--proposers takes distinct names among {', '.join(proposers.PROPOSERS)}, "
                           f"not {text!r}")
    return names


def bank_of(args: argparse.Namespace) -> bank.Bank:
    """The bank, read with the catalog and parameters the extractor runner
    is configured with, so entries are found by the keys it gives them."""
    root = Path(args.bank) if args.bank else bank.environment_root()
    if root is None:
        raise ProposeError("no feature bank: give --bank or set ARCHIVE_FEATURE_BANK")
    if not root.is_dir():
        raise ProposeError(f"the feature bank {root} is not a directory")
    try:
        config = extract.load_config(args.config)
        directories = [Path(d) for d in config.get("extractors", [])]
        catalog = bank.Catalog.load(directories or [bank.EXTRACTORS])
        catalog.check_overrides(config.get("parameters", {}), f"configuration {args.config}")
    except (extract.RunError, bank.BankError) as exc:
        raise ProposeError(str(exc)) from exc
    return bank.Bank(root, catalog, config.get("parameters", {}))


def first_stream(claims: list[dict[str, Any]], chosen: dict[str, Any]) -> None:
    """The bank measures the first audio stream (every extractor decodes
    `0:a:0`), so its times are about that stream and no other."""
    first = min(claim["payload"]["stream_index"] for claim in claims)
    if chosen["payload"]["stream_index"] != first:
        raise ProposeError(f"{chosen['object_id']} describes stream {chosen['payload']['stream_index']}, but the bank "
                           f"measures the first audio stream ({first})")


def pin(record: dict[str, Any]) -> dict[str, str]:
    return {"id": record["object_id"], "revision_id": record["revision_id"]}


def strongest(statuses: list[str]) -> str:
    return max(statuses, key=STRENGTH.index, default="nothing_proposed")


def run_result(proposer: proposers.Proposer, context: proposers.Context,
               artifact: dict[str, Any], stream: dict[str, Any]) -> adapter.RunResult | proposers.Lacking:
    """Build and validate the exact derivation identity, without reading or writing an archive.

    Admission and readiness use this same calculation. Started/ended timestamps
    are deliberately outside equivalent-run identity (INV-5).
    """
    started = adapter.now()
    try:
        found = proposer.propose(context)
    except (proposers.ProposerError, bank.BankError) as exc:
        raise ProposeError(f"{proposer.id}: {exc}") from exc
    region = {} if context.region is None else {"region": dict(context.region)}
    if isinstance(found, proposers.Lacking):
        return found
    if context.region is not None:
        found.settings["region"] = {**context.region, "times": "region entries' times plus the region's start, "
                                                               "clamped to the region"}
    ended = adapter.now()
    known = {"artifact": artifact, "stream": stream}
    documents = {document.name: document.data for document in found.documents}
    outputs = []
    for planned in found.outputs:
        try:
            check_planned(planned, documents, artifact, stream)
        except ValueError as exc:
            raise ProposeError(f"{proposer.id}: World refuses its {planned.contract[0]} claim: {exc}") from exc
        outputs.append(adapter.Output(
            contract=planned.contract, name=planned.name, payload=planned.payload,
            refs=tuple(adapter.Pin(role, known[what]["object_id"], known[what]["revision_id"])
                       for role, what in planned.pins if what in known),
            content_roles=tuple((role, what) for role, what in planned.pins if what not in known)))
    software = (SOFTWARE, *found.software)
    if len(software) > 32:
        raise ProposeError(f"{proposer.id} read entries recording {len(software)} programs; a run lists at most 32")
    parameters = {"proposer": {"id": proposer.id, "version": proposer.version}, "settings": found.settings,
                  "features": found.features}
    used = (adapter.Pin("used", artifact["object_id"], artifact["revision_id"]),
            adapter.Pin("used", stream["object_id"], stream["revision_id"]))
    run = adapter.RunResult(agent=AGENT, method_id=proposer.id, method_version=proposer.version, software=software,
                            started_at=started, ended_at=ended, used=used, outputs=tuple(outputs),
                            parameters=parameters,
                            contents=tuple(adapter.Content(d.name, d.data, d.suffix) for d in found.documents))
    return run


def propose_one(proposer: proposers.Proposer, context: proposers.Context, reader: adapter.ArchiveReader,
                artifact: dict[str, Any], stream: dict[str, Any], args: argparse.Namespace,
                staging: adapter.Staging | None, env: dict[str, str]) -> dict[str, Any]:
    run = run_result(proposer, context, artifact, stream)
    region = {} if context.region is None else {"region": dict(context.region)}
    if isinstance(run, proposers.Lacking):
        return {"name": proposer.id, **region, "status": "nothing_proposed", **run.as_json()}
    for output in run.outputs:
        reader.citation(output.contract)
    previous = reader.equivalent_run(run)
    if previous is not None:
        return {"name": proposer.id, **region, "status": "unchanged", "run": pin(previous)}
    admission = adapter.propose(reader, run, door=args.door, staging=staging, dry_run=args.dry_run, env=env)
    if not args.dry_run:
        try:
            reader.refresh(args.archive_command, env)
        except adapter.AdapterError as exc:
            raise ArchiveUnread(str(exc)) from exc
    return {"name": proposer.id, **region, "status": admission.status,
            "run": {"id": admission.run["object_id"], "revision_id": admission.run["revision_id"]},
            "claims": len(admission.outputs)}


def propose_artifact(reader: adapter.ArchiveReader, artifact: dict[str, Any], stream: dict[str, Any],
                     names: list[str], store: bank.Bank, args: argparse.Namespace,
                     staging: adapter.Staging | None, env: dict[str, str]) -> dict[str, Any]:
    """Every named proposer on one Artifact, in order. A failed proposer
    fails the command once the ones before it have finished; what they made
    is kept and reported."""
    answer: dict[str, Any] = {"artifact": pin(artifact), "stream": pin(stream), "proposers": []}
    payload = stream["payload"]
    context = proposers.Context(store, artifact["payload"]["content"]["digest"], payload["sample_rate"],
                                payload["sample_count"])
    requested = getattr(args, "region", None)
    if requested is not None:
        try:
            region = extract.parse_region(requested)
        except (extract.RunError, bank.BankError) as exc:
            raise ProposeError(str(exc)) from exc
        if region["rate"] != context.sample_rate or region["end"] > context.sample_count:
            raise ProposeError("--region must lie within the selected stream at its sample rate")
        selected = bank.Bank(store.root, store.catalog.within(context.content, region), store.parameters,
                             exact=store.exact)
        context = proposers.Context(selected, context.content, context.sample_rate, context.sample_count, region)
    regions: list[dict[str, int]] | None = None
    for name in names:
        try:
            whole = propose_one(proposers.PROPOSERS[name], context, reader, artifact, stream, args, staging, env)
            answer["proposers"].append(whole)
            if requested is None and whole["status"] == "nothing_proposed" and whole.get("missing"):
                if regions is None:
                    regions = bank.regions(store, context.content)
                for region in regions:
                    over = proposers.Context(bank.RegionView(store, context.content, region), context.content,
                                             context.sample_rate, context.sample_count, region)
                    answer["proposers"].append(propose_one(proposers.PROPOSERS[name], over, reader, artifact, stream,
                                                           args, staging, env))
        except (ProposeError, adapter.AdapterError, bank.BankError, OSError, ValueError) as exc:
            answer["proposers"].append({"name": name, "status": "failed"})
            answer["status"] = "failed"
            kind = ArchiveUnread if isinstance(exc, ArchiveUnread) else ProposeError
            raise kind(str(exc), answer) from exc
    answer["status"] = strongest([item["status"] for item in answer["proposers"]])
    return answer


def run(args: argparse.Namespace, env: dict[str, str], reader: adapter.ArchiveReader,
        staging: adapter.Staging | None, stream_claims: Callable[[adapter.ArchiveReader, dict[str, Any]], list],
        choose_stream: Callable[[adapter.ArchiveReader, dict[str, Any], str | None], dict[str, Any]],
        stopping: Callable[[], bool] = lambda: False) -> tuple[int, dict[str, Any]]:
    names = proposer_names(args.proposers)
    if getattr(args, "region", None) is not None and args.all:
        raise ProposeError("--region requires one --artifact, not --all")
    store = bank_of(args)
    reader.citation(adapter.RUN_CONTRACT)
    if not args.all:
        artifact = reader.head(args.artifact)
        if artifact["shape"] != "artifact":
            raise ProposeError(f"{args.artifact} is a {artifact['shape']}, not an Artifact")
        stream = choose_stream(reader, artifact, args.stream)
        first_stream(stream_claims(reader, artifact), stream)
        answer = propose_artifact(reader, artifact, stream, names, store, args, staging, env)
        return (NOTHING_PROPOSED if answer["status"] == "nothing_proposed" else 0), answer
    answers: list[dict[str, Any]] = []
    artifacts = [record for record in reader.records
                 if record["shape"] == "artifact" and reader.heads.get(record["object_id"]) is record]
    unprobed: list[dict[str, Any]] = []
    unexamined = 0
    undecided: list[dict[str, Any]] = []
    failed: list[str] = []
    for artifact in artifacts:
        if stopping():
            raise ProposeError(f"stopped after {len(answers)} recordings; run again for the rest",
                               {"artifacts": answers})
        artifact = reader.head(artifact["object_id"])  # the reader may have been refreshed since
        claims = adapter.distinct(stream_claims(reader, artifact))
        if not claims:
            media_type = local_media_type(reader.root, artifact)
            if media_type is None:
                unexamined += 1
            elif media_type.startswith(("audio/", "video/")):
                unprobed.append({"artifact": pin(artifact), "media_type": media_type})
            continue
        if len(claims) > 1:
            undecided.append(pin(artifact))
            answers.append({"artifact": pin(artifact), "status": "nothing_proposed",
                            "detail": "several audio stream claims that differ are about it; propose it alone "
                                      "with --stream"})
            continue
        try:
            first_stream(claims, claims[0])
            answers.append(propose_artifact(reader, artifact, claims[0], names, store, args, staging, env))
        except ProposeError as exc:
            answers.append({**(exc.answer or {"artifact": pin(artifact), "status": "failed"}), "detail": str(exc)})
            if isinstance(exc, ArchiveUnread):
                raise ArchiveUnread(str(exc), {"artifacts": answers}) from exc
            failed.append(f"{artifact['object_id']}: {exc}")
    if failed:
        raise ProposeError(f"{len(failed)} of {len(answers)} recordings failed; the others were proposed. "
                           + "; ".join(failed[:FAILURES_NAMED])
                           + (f"; and {len(failed) - FAILURES_NAMED} more" if len(failed) > FAILURES_NAMED else ""),
                           {"artifacts": answers, **passed_over(unprobed, unexamined, undecided)})
    status = strongest([answer["status"] for answer in answers])
    answer = {"status": status, "artifacts": answers}
    answer.update(passed_over(unprobed, unexamined, undecided))
    return (NOTHING_PROPOSED if status == "nothing_proposed" else 0), answer


def local_media_type(root: Path, artifact: dict[str, Any]) -> str | None:
    """The media type the first bytes of the Artifact's local content declare
    ("" when they name none), or None when its content is not here or cannot
    be read, so it is counted as unexamined rather than as not audio."""
    hexdigest = artifact["payload"]["content"]["digest"].removeprefix("sha256:")
    path = Path(root) / "content" / "sha256" / hexdigest[0:2] / hexdigest[2:4] / hexdigest
    if not path.is_file():
        return None
    try:
        return extract.sniff_media_type(path) or ""
    except OSError:
        return None


def passed_over(unprobed: list[dict[str, Any]], unexamined: int,
                undecided: list[dict[str, Any]]) -> dict[str, Any]:
    """What `--all` passed over, because no audio_stream claim is about it or
    because several that differ are: proposers measure against one probed
    stream, so a recording never probed proposes nothing until `enrich probe`
    has run on it, and one with several until a person names one."""
    if not unprobed and not unexamined and not undecided:
        return {}
    parts = []
    if unprobed:
        parts.append(f"{len(unprobed)} audio or video Artifact{'s' if len(unprobed) != 1 else ''} "
                     f"{'have' if len(unprobed) != 1 else 'has'} no audio_stream claim, so nothing was proposed "
                     f"for {'them' if len(unprobed) != 1 else 'it'}: run `enrich probe --artifact <id>` on each "
                     f"listed in `unprobed`, then propose again")
    if unexamined:
        parts.append(f"{unexamined} other Artifact{'s' if unexamined != 1 else ''} with no audio_stream claim "
                     f"{'have' if unexamined != 1 else 'has'} no local content that could be read to examine")
    if undecided:
        parts.append(f"{len(undecided)} recording{'s' if len(undecided) != 1 else ''} with several audio_stream claims "
                     f"that differ, so nothing was proposed: run `enrich propose --artifact <id> --stream <claim id>` "
                     f"on {', '.join(item['id'] for item in undecided[:FAILURES_NAMED])}"
                     + (f" and {len(undecided) - FAILURES_NAMED} more" if len(undecided) > FAILURES_NAMED else ""))
    return {"unprobed": unprobed, "detail": "; ".join(parts)}


def add_arguments(command: argparse.ArgumentParser) -> None:
    target = command.add_mutually_exclusive_group(required=True)
    target.add_argument("--artifact", help="the mix Artifact's object identifier")
    target.add_argument("--all", action="store_true", help="every Artifact with an audio stream claim: the backfill")
    command.add_argument("--region", help="explicit <start>:<end>:<rate> in stream samples; read only exact "
                                          "region entries and their stems, without whole-entry fallback")
    command.add_argument("--stream", help="the audio_stream claim, when the Artifact has several")
    command.add_argument("--proposers", default=",".join(proposers.DEFAULT),
                         help=f"comma-separated, in order (default {','.join(proposers.DEFAULT)}; also "
                              f"{', '.join(n for n in proposers.PROPOSERS if n not in proposers.DEFAULT)})")
    command.add_argument("--bank", help="the feature bank root (default: ARCHIVE_FEATURE_BANK)")
    command.add_argument("--config", help="the extractor runner's configuration (extract.py --config), whose "
                                          "parameters and extractors decide the entries' keys")
