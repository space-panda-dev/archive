# Enrichment

Enrichment derives new evidence from existing evidence without changing its
inputs ([ADR 0006](../docs/decisions/0006-enrichment.md)). Its code lives here
([ADR 0064](../docs/decisions/0064-derivation-runs.md)): each tool takes files
and returns a plain result, and one small adapter turns a result into an
admission proposal for `door admit`, with the derivation run that made it.
Nothing here reads an archive except through `archive export`, and nothing
here writes a record: Door decides every revision.

This page holds what every part shares. Each part has a page of its own:

| Part | What it does |
|---|---|
| [`enrich probe`](docs/probe.md) | counts an Artifact's audio streams |
| [`enrich detect`, `enrich suggest`](docs/detect.md) | suggest spans of a recording; run a song finder on trial |
| [`enrich match`](docs/match.md) | compares one selection or occurrence with each Work's occurrences |
| [`enrich match-windows`](docs/match-windows.md) | searches a whole recording for the corpus's Works |
| [`enrich propose`](docs/propose.md) | turns the feature bank's entries into claims; one section a proposer |
| [Transcripts](docs/transcripts.md) | writes down what is said, by request |
| [Vocal contour](docs/vocal-contour.md) | reads a separated vocal line's pitch and provisional notes |
| [`enrich align`, `align-notes`, `align-lyrics`](docs/align.md) | place a chart, a score's notes, or lyrics on a recording |
| [`enrich backfill`](docs/backfill.md) | fills the feature bank for every recording and proposes what it holds |
| [Composition](../docs/enrichment-composition.md) | selects features, opportunistic methods or result production |
| [`extract.py`](docs/extract.md) | runs extractors into the feature bank; regions, equivalence, interpreters |
| [The extractors](docs/extractors.md) | what each extractor writes; one section an extractor |
| [`remote.py`](docs/remote.md) | runs an extractor on another machine, through Spool |
| [Derived media](docs/derived-media.md) | waveform peaks and listening copies |
| [The adapter](docs/adapter.md) | the interface a new tool proposes through |
| [The bench](bench/README.md) | regression sets for note transcription and for chords against placed charts, scored outside the repository on private data; proposes nothing |

The bank's format is [docs/feature-bank.md](../docs/feature-bank.md); adding
an extractor is [docs/adding-an-extractor.md](../docs/adding-an-extractor.md).

## What every command shares

[`enrich.py`](enrich.py) is the `enrich` command that runs a tool against an
archive's records.

- `--archive` names the archive. `--staging` names the git-annex repository
  that new parameters are staged in. `--dry-run` asks Door to predict and
  writes nothing. `--export <file>` reads an export already held, which must
  be of the archive's current commit. `--door`, `--archive-command`,
  `--ffmpeg` and `--ffprobe` name the programs.
- Every command but `backfill` prints one JSON object. It exits 0 when it
  committed, predicted, or found the work already recorded (`unchanged`); 3
  when there was nothing to propose (`nothing_proposed`, with the reason); 1
  on any failure, with `{"status": "failed", "detail": ...}` on stderr; and 2
  when the arguments are not understood. `backfill` prints one JSON line an
  event, and is a dry run unless `--commit`.
- A claim pins the run that made it, and the run pins everything it read, its
  parameters and its software. A rerun that would repeat a recorded run
  writes nothing (INV-5).

## Interpreters

The adapter and the probe use only Python's standard library; the detector
needs numpy and the numpy matcher numpy and scipy
([`requirements.txt`](requirements.txt)). The
window matcher needs Essentia 2.1b6.dev1438, which exists only for CPython 3.14
on x86_64 Linux and macOS: [`requirements-match.txt`](requirements-match.txt)
pins it, by hash, and everything
else `enrich/` needs for that interpreter, and the flake's `enrich-python` is
the same set. `enrich` and `capture` run on it. The probe and the matchers
need `ffmpeg` and `ffprobe`, the detector `ffmpeg`. The tests also need
World's test requirements, Door, and `archive` (`make test-python`, with
`ENRICH_PYTHON` naming the 3.14 interpreter). The model extractors have
[interpreters of their own](docs/extract.md#the-model-extractors-interpreters).

## Test

```sh
python -m pip install -r enrich/requirements.txt
python -m unittest discover -s enrich/tests
python -m unittest discover -s enrich -p 'test_*.py'
```

`support.py`, `test_*.py` and `tests/` hold synthetic audio, scratch archives
built through Door, and the tests.

The tests make their audio with numpy and ffmpeg's lavfi sources. Without
ffmpeg the derived-media tests are skipped, unless
`ARCHIVE_REQUIRE_INTEGRATION` is set. The model extractors are tested with
stand-ins for their models, running the rest of the real programs; the real
models run where `ARCHIVE_TEST_DEMUCS_PYTHON` (`stems` and `stems-6s`),
`ARCHIVE_TEST_BASIC_PITCH_PYTHON` (tones of known pitch must read within 10
cents), `ARCHIVE_TEST_F0_PYTHON` (both trackers), or
`ARCHIVE_TEST_BEATTHIS_PYTHON` with `ARCHIVE_TEST_BEATTHIS_CHECKPOINT`,
`ARCHIVE_TEST_JIANG_PYTHON` with `ARCHIVE_TEST_JIANG_REPO`, and
`ARCHIVE_TEST_CHORDINO_PYTHON` (the learned beat and chord extractors) names
the interpreter.

`test_remote.py` runs the worker program and the runner for real against a
stand-in spool; with `ARCHIVE_TEST_SPOOL` naming a Spool 0.0.4 binary it
also puts, works, and collects through Spool itself. No test needs a GPU.
