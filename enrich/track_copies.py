#!/usr/bin/env python3
"""Make the small copy of every separated track that lacks one (ADR 0135).

    enrich/track_copies.py --archive <dir> --root <derived-media root>
                           [--bank <bank root>] [--config <enrichment config>]
                           [--extractor stems]... [--export <file>]
                           [--jobs N] [--dry-run]

A track is an audio `file` feature of the feature bank, such as
`stems/bass`: 16-bit FLAC, several hundred megabytes for a long evening. Its
small copy is the small listening copy of ADR 0130 made of the track, so it
starts at the recording's start and opens quickly on a slow link. The relay
offers a copy where it exists and never makes one.

The recordings are the ones `media_backfill.py` finds. Only the current whole
entry of an extractor is copied, found by the key the installed extractors
and the configuration give it; nothing is separated and nothing is asked for.
It writes only into the derived-media root, which is regenerable. A rerun on
complete copies writes nothing.

It prints one JSON object: counts, and an item per track that lacks a copy.
A failed track does not stop the others; the command then exits 1.
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bank  # noqa: E402
import derived  # noqa: E402
import extract  # noqa: E402
import media  # noqa: E402
from media_backfill import BackfillError, export_of, recordings  # noqa: E402
from waveform import MediaError  # noqa: E402

EXTRACTORS = ("stems", "stems-6s")


def plan(reader: bank.Bank, root: Path, digests: list[str], extractors: tuple[str, ...]) -> dict[str, Any]:
    """The tracks that lack a whole copy, read only."""
    items, tracks = [], 0
    for digest in digests:
        for extractor in extractors:
            entry = reader.entry(digest, extractor)
            if entry is None:
                continue
            for name, output in sorted(entry.manifest["outputs"].items()):
                if output["kind"] != "file" or not output["media_type"].startswith("audio/"):
                    continue
                tracks += 1
                target = derived.track_copy(root, digest, extractor, entry.manifest["key"], name)
                if not media.fragmented_complete(target):
                    items.append({"digest": digest, "track": f"{extractor}/{name}", "source_bytes": output["bytes"],
                                  "_source": entry.file(name), "_target": target})
    return {"recordings": len(digests), "tracks": tracks, "missing": len(items), "items": items}


def run(planned: dict[str, Any], ffmpeg: str, ffprobe: str, jobs: int) -> bool:
    """Make every planned copy; each item's `status` says what happened."""
    def one(item: dict[str, Any]) -> None:
        try:
            made = media.small_copy(item["_source"], item["_target"], ffmpeg, ffprobe)
            item["status"] = "written" if made else "present"
        except (MediaError, OSError) as exc:
            item["status"] = f"failed: {type(exc).__name__}: {exc}"[:500]
        print(json.dumps({k: item[k] for k in ("digest", "track", "status")}, sort_keys=True),
              file=sys.stderr, flush=True)

    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        list(pool.map(one, planned["items"]))
    return not any(item["status"].startswith("failed") for item in planned["items"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="enrich-track-copies", description=__doc__.splitlines()[0])
    parser.add_argument("--archive", type=Path, required=True, help="the archive, read only")
    parser.add_argument("--root", type=Path, required=True, help="the derived-media root (ADR 0069)")
    parser.add_argument("--bank", type=Path, help="the feature bank's root; the derived-media root when omitted")
    parser.add_argument("--config", help="the enrichment configuration the bank was filled with")
    parser.add_argument("--extractor", action="append", choices=EXTRACTORS,
                        help="copy only this separator's tracks (repeatable); both when omitted")
    parser.add_argument("--export", type=Path, help="an `archive export` already held, instead of running one")
    parser.add_argument("--archive-command", default="archive")
    parser.add_argument("--jobs", type=int, default=1, help="tracks made at once (each is one ffmpeg)")
    parser.add_argument("--dry-run", action="store_true", help="say what would be made; write nothing")
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--ffprobe", default="ffprobe")
    args = parser.parse_args(argv)
    try:
        if not args.root.is_dir():
            raise BackfillError(f"the derived-media root is not a directory: {args.root}")
        config = extract.load_config(args.config)
        reader = bank.Bank(args.bank or args.root, extract.catalog_of(argparse.Namespace(extractors=None), config),
                           config.get("parameters", {}))
        export = (json.loads(args.export.read_text(encoding="utf-8")) if args.export is not None
                  else export_of(args.archive, args.archive_command))
        planned = plan(reader, args.root, [r.digest for r in recordings(export)],
                       tuple(args.extractor or EXTRACTORS))
        ok = True if args.dry_run else run(planned, args.ffmpeg, args.ffprobe, args.jobs)
    except (BackfillError, bank.BankError, extract.RunError, OSError, ValueError) as exc:
        print(json.dumps({"status": "failed", "detail": f"{type(exc).__name__}: {exc}"}), file=sys.stderr)
        return 1
    for item in planned["items"]:
        item.pop("_source"), item.pop("_target")
    planned["status"] = "dry-run" if args.dry_run else ("done" if ok else "failed")
    print(json.dumps(planned, sort_keys=True))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
