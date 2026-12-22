"""python -m enrich.bench validate SET | run SET --variant NAME | check SET | equivalence | region | cost | chords ... | songs ...

Exit status: 0 passed, 1 a mean regressed beyond the tolerance, 2 the run
could not happen (a missing or changed file, a bad manifest or config, a
variant that failed).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import chords, cost, equivalence, region, songs, variants
from .run import (DEFAULT_TOLERANCE, baseline_path, compare, record_baseline, run_set, summary,
                  write_result)
from .sets import BenchError, bench_root, load_set, sha256_file, verify


def _gate(root, result, tolerance) -> int:
    path = baseline_path(root, result["set"], result["variant"]["name"], result["input"])
    if not path.is_file():
        print(f"no baseline at {path}; nothing to compare (record one with --record-baseline)")
        return 0
    baseline = json.loads(path.read_text())
    failures = compare(result, baseline, tolerance)
    for group, m in result["means"].items():
        b = baseline["means"][group]
        print(f"  vs baseline {group:<9} F1 {m['f1'] - b['f1']:+.3f}  F1+offsets {m['f1_offsets'] - b['f1_offsets']:+.3f}")
    print(f"  cost {result['cost']['seconds_per_minute']:.1f} s/min, baseline {baseline['cost']['seconds_per_minute']:.1f}")
    if failures:
        print("REGRESSION:\n  " + "\n  ".join(failures))
        return 1
    print(f"ok: within {tolerance} of the baseline")
    return 0


def _chords(args) -> int:
    if args.chords_command == "reference":
        taps = [float(line) for line in Path(args.taps).read_text().split() if line.strip()]
        reference = chords.reference_from_taps(
            json.loads(Path(args.claims).read_text()), taps, recording_sha256=sha256_file(Path(args.recording)),
            chart_sha256=sha256_file(Path(args.chart)), transposition=args.transposition,
            first_occurrence=args.first_occurrence)
        chords.parse_reference(reference)
        Path(args.out).write_text(json.dumps(reference, indent=1) + "\n")
        print(f"reference {args.out}: {len(reference['chords'])} chords over {len(reference['sections'])} sections")
        return 0
    root = bench_root(args.root)
    path = root / "sets" / f"{args.set}.json"
    if not path.is_file():
        raise BenchError(f"no set {args.set}: {path} does not exist")
    chord_set = chords.parse_set(args.set, json.loads(path.read_text(encoding="utf-8")), sha256_file(path))
    if args.chords_command == "validate":
        chords.verify(root, chord_set)
        for item in chord_set.items:
            chords.parse_reference(json.loads((root / item.reference.path).read_text(encoding="utf-8")), item)
        print(f"{chord_set.name}: {len(chord_set.items)} items, every file present and unchanged, every reference valid")
        return 0
    if args.chords_command == "run":
        names = [args.variant]
    else:
        found = sorted((root / "baselines" / chord_set.name).glob("*@recording.json"))
        if not found:
            raise BenchError(f"no baselines for {chord_set.name} under {root / 'baselines'}")
        names = [p.stem.split("@", 1)[0] for p in found]
    status = 0
    for name in names:
        result = chords.run_set(root, chord_set, chords.build(name, root))
        print(chords.summary(result))
        print(f"  result {write_result(root, result)}")
        if args.chords_command == "run" and args.record_baseline:
            print(f"  baseline {record_baseline(root, result)}")
            continue
        base = baseline_path(root, chord_set.name, name, "recording")
        if not base.is_file():
            print(f"no baseline at {base}; nothing to compare (record one with --record-baseline)")
            continue
        failures = chords.compare(result, json.loads(base.read_text()), args.tolerance)
        if failures:
            print("REGRESSION:\n  " + "\n  ".join(failures))
            status = 1
        else:
            print(f"ok: within {args.tolerance} of the baseline")
    return status


def _songs(args) -> int:
    root = bench_root(args.root)
    path = root / "sets" / f"{args.set}.json"
    if args.songs_command == "key":
        if path.exists() and not args.replace:
            raise BenchError(f"{path} exists; --replace writes it again, and its baselines must then be recorded again")
        made, left_out = songs.make_set(args.set, json.loads(Path(args.export).read_text(encoding="utf-8")),
                                        args.complete)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(made, indent=1) + "\n", encoding="utf-8")
        levels = [song["level"] for item in made["items"] for song in item["songs"]]
        print(f"{path}: {len(levels)} songs on {len(made['items'])} recordings, {levels.count('rough')} rough and "
              f"{levels.count('exact')} exact; left out {left_out['refused']} withdrawn or rejected and "
              f"{left_out['duplicates']} duplicates")
        missing = [item["recording"]["path"] for item in made["items"]
                   if not (root / item["recording"]["path"]).is_file()]
        if missing:
            print(f"put or link these {len(missing)} recordings under {root}, each named by its sha256:")
            print("\n".join(f"  {name}" for name in missing))
        return 0
    if not path.is_file():
        raise BenchError(f"no set {args.set}: {path} does not exist")
    song_set = songs.parse_set(args.set, json.loads(path.read_text(encoding="utf-8")), sha256_file(path))
    if args.songs_command == "validate":
        songs.verify(root, song_set)
        print(f"{song_set.name}: {len(song_set.items)} recordings, every one present and unchanged")
        return 0
    if args.songs_command == "try":
        base = baseline_path(root, song_set.name, args.against, "recording")
        if not base.is_file():
            raise BenchError(f"no baseline at {base}: run {args.against} with --record-baseline first")
        today = json.loads(base.read_text())
        songs.check_same_answers(song_set, today)   # before the finder's work, not after it
        if args.subset:
            song_set = songs.SongSet(song_set.name, song_set.digest,
                                     tuple(item for item in song_set.items if item.subset == args.subset))
            if not song_set.items:
                raise BenchError(f"{song_set.name} has no recording in {args.subset}")
        finder = songs.Finder(root, Path(args.finder))
        result = songs.run_set(root, song_set, finder)
        print(songs.summary(result))
        print(finder.effort(sum(item.recording.seconds for item in song_set.items)))
        lines, worse = songs.against(song_set, result, today)
        print("\n".join(lines))
        print(f"  result {write_result(root, result)}")
        print(f"{'worse' if worse else 'no worse'} than {args.against} on missed and joined songs")
        return 1 if worse else 0
    if args.songs_command == "run":
        names = [args.variant]
    else:
        found = sorted((root / "baselines" / song_set.name).glob("*@recording.json"))
        if not found:
            raise BenchError(f"no baselines for {song_set.name} under {root / 'baselines'}")
        names = [p.stem.split("@", 1)[0] for p in found]
    status = 0
    for name in names:
        result = songs.run_set(root, song_set, songs.build(name))
        print(songs.summary(result))
        print(f"  result {write_result(root, result)}")
        if args.songs_command == "run" and args.record_baseline:
            print(f"  baseline {record_baseline(root, result)}")
            continue
        base = baseline_path(root, song_set.name, name, "recording")
        if not base.is_file():
            print(f"no baseline at {base}; nothing to compare (record one with --record-baseline)")
            continue
        failures = songs.compare(result, json.loads(base.read_text()))
        if failures:
            print("REGRESSION:\n  " + "\n  ".join(failures))
            status = 1
        else:
            print("ok: no more songs missed or joined than the baseline")
    return status


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m enrich.bench", description=__doc__.split("\n")[0])
    parser.add_argument("--root", help="the bench root (default: $ARCHIVE_BENCH_ROOT)")
    commands = parser.add_subparsers(dest="command", required=True)
    v = commands.add_parser("validate", help="check a set's manifest and every file it names")
    v.add_argument("set")
    r = commands.add_parser("run", help="run one variant over a set, record the result, compare with its baseline")
    r.add_argument("set")
    r.add_argument("--variant", required=True, choices=sorted(variants.VARIANTS))
    r.add_argument("--input", help="the input to run on for every item (default: each item's primary)")
    r.add_argument("--tolerance", type=float, default=DEFAULT_TOLERANCE)
    r.add_argument("--record-baseline", action="store_true", help="store this result as the baseline")
    c = commands.add_parser("check", help="rerun every baseline of a set and fail on a regression")
    c.add_argument("set")
    c.add_argument("--tolerance", type=float, default=DEFAULT_TOLERANCE)
    commands.add_parser("equivalence", help="measure the stem equivalence record over the root's clips "
                                            "(see enrich/bench/equivalence.py)")
    commands.add_parser("region", help="compare a region's stems and their measures with the whole run's over "
                                       "the root's clips (see enrich/bench/region.py)")
    k = commands.add_parser("cost", help="measure the backfill's CPU seconds per audio-second over the root's clip "
                                         "and fail on a regression (see enrich/bench/cost.py)")
    k.add_argument("--record-baseline", action="store_true", help="store this result as the baseline")
    h = commands.add_parser("chords", help="the chord bench: chart chords placed on recordings against the "
                                           "machine's (see enrich/bench/chords.py)")
    hc = h.add_subparsers(dest="chords_command", required=True)
    hv = hc.add_parser("validate", help="check a chord set's manifest, every file it names, and every reference")
    hv.add_argument("set")
    hr = hc.add_parser("run", help="score one chord variant over a set, record it, compare with its baseline")
    hr.add_argument("set")
    hr.add_argument("--variant", required=True, choices=sorted(chords.VARIANTS))
    hr.add_argument("--tolerance", type=float, default=DEFAULT_TOLERANCE)
    hr.add_argument("--record-baseline", action="store_true", help="store this result as the baseline")
    hk = hc.add_parser("check", help="rerun every baseline of a chord set and fail on a regression")
    hk.add_argument("set")
    hk.add_argument("--tolerance", type=float, default=DEFAULT_TOLERANCE)
    hf = hc.add_parser("reference", help="a person's reference from the chart's claims and tapped section downbeats")
    hf.add_argument("--claims", required=True, help="JSON: the chart's untimed payloads {meter, form, sequence, key}")
    hf.add_argument("--taps", required=True, help="a text file of seconds, one per line: each played section's "
                                                  "downbeat, then the end of the last")
    hf.add_argument("--recording", required=True, help="the recording (its sha256 is recorded)")
    hf.add_argument("--chart", required=True, help="the chart document (its sha256 is recorded)")
    hf.add_argument("--transposition", type=int, default=0)
    hf.add_argument("--first-occurrence", type=int, default=0,
                    help="the played section the first tap starts (default the first)")
    hf.add_argument("--out", required=True)
    s = commands.add_parser("songs", help="the song bench: where a machine says songs start and end against the "
                                          "songs a person accepted (see enrich/bench/songs.py)")
    sc = s.add_subparsers(dest="songs_command", required=True)
    sk = sc.add_parser("key", help="write a song set from a saved `archive export`; opens no archive")
    sk.add_argument("set")
    sk.add_argument("--export", required=True, help="the file `archive export` was saved to")
    sk.add_argument("--complete", action="append", default=[], metavar="SHA256",
                    help="a recording a person reviewed from end to end, so extra offers count there (repeatable)")
    sk.add_argument("--replace", action="store_true", help="write a set that exists again")
    sv = sc.add_parser("validate", help="check a song set and every recording it names")
    sv.add_argument("set")
    sr = sc.add_parser("run", help="score one variant over a set, record it, compare with its baseline")
    sr.add_argument("set")
    sr.add_argument("--variant", required=True, choices=sorted(songs.VARIANTS))
    sr.add_argument("--record-baseline", action="store_true", help="store this result as the baseline")
    st = sc.add_parser("try", help="score a finder in any folder and compare it, song by song, with today's")
    st.add_argument("set")
    st.add_argument("finder", help="a folder holding an extractor.json with one spans output")
    st.add_argument("--subset", choices=songs.SUBSETS, help="only this half: tune while you work, test once at the end")
    st.add_argument("--against", default=songs.Detector.name, choices=sorted(songs.VARIANTS),
                    help="the baseline to compare with (default: today's finder)")
    sh = sc.add_parser("check", help="rerun every baseline of a song set and fail on a regression")
    sh.add_argument("set")
    args = parser.parse_args(argv)
    if args.command in ("chords", "songs"):
        try:
            return _chords(args) if args.command == "chords" else _songs(args)
        except (BenchError, ValueError, OSError) as exc:
            # A chart the placement rule cannot read (align.AlignError), a
            # malformed JSON or taps file, a missing file: the run could not
            # happen, which is 2, never 1 (a regression).
            print(f"bench: {exc}", file=sys.stderr)
            return 2
    try:
        root = bench_root(args.root)
        if args.command == "equivalence":
            return equivalence.check(root)
        if args.command == "region":
            return region.check(root)
        if args.command == "cost":
            return cost.check(root, record_baseline=args.record_baseline)
        bench_set = load_set(root, args.set)
        if args.command == "validate":
            verify(root, bench_set)
            print(f"{bench_set.name}: {len(bench_set.items)} items, every file present and unchanged")
            return 0
        if args.command == "run":
            jobs = [(args.variant, args.input)]
        else:
            found = sorted((root / "baselines" / bench_set.name).glob("*@*.json"))
            if not found:
                raise BenchError(f"no baselines for {bench_set.name} under {root / 'baselines'}")
            jobs = [tuple(p.stem.split("@", 1)) for p in found]
        status = 0
        for name, input_name in jobs:
            input_name = None if input_name in (None, "primary") else input_name
            variant = variants.build(name, root)
            print(f"{bench_set.name}: {name} on {input_name or 'each primary input'}")
            result = run_set(root, bench_set, variant, input_name)
            print(summary(result))
            print(f"  result {write_result(root, result)}")
            if args.command == "run" and args.record_baseline:
                print(f"  baseline {record_baseline(root, result)}")
            else:
                status = max(status, _gate(root, result, args.tolerance))
        return status
    except BenchError as exc:
        print(f"bench: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
