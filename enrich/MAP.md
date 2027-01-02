# Map of enrich

enrich (Python) runs machine tools and proposes their claims through Door
under derivation runs; it also makes the feature bank and derived media.
[README.md](README.md) documents the commands. File names here are in
`enrich/`; decisions are in [docs/decisions/](../docs/decisions/README.md).

Read next, by what you change:

- an extractor: [adding an extractor](../docs/adding-an-extractor.md)
- a proposer, or which methods run:
  [composing enrichment](../docs/enrichment-composition.md)
- bytes and keys: [the feature bank format](../docs/feature-bank.md)
- the proposed internal split:
  [enrichment separation plan](../docs/proposals/enrichment-separation-plan.md)
- what is left to build: [backlog](../docs/backlog.md)

The longest files are `bank.py`, `backfill.py`, `proposers.py`, `extract.py`,
`cover.py`, the extractors `quality.py`, `tonal.py`, `structure.py` and
`meter.py`, and the tests `test_backfill.py` and `test_bank.py`: search them.

## Commands and claims

- `enrich.py`: `main` and its commands `probe`, `detect`, `suggest`, `match`,
  `match-windows`, `propose`, `align`, `align-notes`, `align-lyrics`,
  `backfill`. The first ones run here as `run_probe`, `run_detect`,
  `run_match`, `run_match_windows`.
- `adapter.py`: `propose` turns a tool's result into a Door proposal
  (ADR 0064). `ArchiveReader` reads an export through a `RecordIndex`.
- `probe.py`: stream facts (ADR 0065). `detector.py`: span suggestions
  (ADR 0066), presets and the talk gate (ADR 0091).
- `match.py`, `cover.py`, `windows.py`: work matching (ADR 0067, 0071, 0072).
  `profile_cache.py` keeps the corpus profiles; `calibrate_windows.py` checks
  the thresholds.
- `propose.py`: `enrich propose`. Where the whole recording lacks a feature it
  proposes one run per region (`Context.region`, `shift_of`).
- `proposers.py`: `PROPOSERS`, bank features read as claims. Holds the bass
  line and its vocal bleed filter (`bass_line`, `read_bass_line`,
  `drop_bleed`), lines built from `f0-pesto` (`build_line`), and
  `propose_transcript` (ADR 0104), whose `Document` the adapter admits beside
  its claims (`Content`), checked by `check_planned`. Forced alignment is
  declared here and refused `not_yet`: it runs through `enrich align-lyrics`.
- `composition.py`: which extractors and proposers a flow selects (ADR 0120).
- `enrichment_requests.py`: configured, scoped requests through composition and
  the bank, and whether the exact admitted notes are ready.
- `note_builder.py`: `build`, one note per held pitch from a pitch track and
  its level, with settings `VOICE` and `BASS` (ADR 0086).
- `vocal_contour.py`: the gesture contour from audio alone, moving-pitch
  replacement, learned articulation and provisional notes; it runs in
  `extractors/vocal-contour/`.
- `hum.py`: finds a hummed line in the saved pitch lines (`pitch_of` (YIN),
  `line_of`, `scan`, `find`); the relay's `POST /hum` uses it (ADR 0137).

## Placing written music on a recording

- `align.py`, `align_command.py`: `enrich align`, a chart (ADR 0116,
  section 6). `chart_of` (World's played bars, `beats_of`), `machine_of`, `place` (dynamic
  programming over played bar and beat in twelve transpositions; `Refused` when
  unsure), `payloads` (timed meter, chord stacks, form spans).
- `note_placement.py`, `note_placement_command.py`: `enrich align-notes`, a
  MIDI or Guitar Pro file (ADR 0141, section 1). `track_of`, `place` (local
  alignment of the file's beats and the machine's by bass, harmony and
  strikes; `Refused` when unsure), `meter_payload`, `notes_payloads` (notes
  version 2 for each part of each stretch). It reads the document with
  `documents/transcriptions`, proposes one run, and is refused on an archive
  below specification 0.0.14.
- `lyrics_align.py`, `aligners/align-wav2vec2/`: `enrich align-lyrics`
  (ADR 0085, amendment of 2026-11-27). `load_aligner` (an
  `archive-extractor/1` manifest outside the catalog), `run_aligner` (the
  extractor request plus `document`; nothing is banked), `timed_payload`
  (locators and samples on the stream), `carry` (the carried-by rule, per
  voice). In the program, `tokens`, `syllables_of` and `assemble` are plain;
  torch is only in `Model`.

## Feature bank

- `extract.py`: the runner. `main` (`list`, `run` with `--region` and
  `--exact`, `equivalence`, `region-equivalence`), `cut_region`, `run_default`,
  `run_from` (a region's stem measured with its `placed` region),
  `Run.stand_in`.
- `bank.py`: the format and its reader. `Catalog` (`within` for regions,
  `placed_by` for a stem made over one); `Bank` (`candidates`, `stands_in`,
  `measured_over`, `probe_falls_short`); region keys and readers (`key_of`,
  `check_region`, `RegionView`, `region_entries`, `covering`, `Entry.placed`,
  `Entry.timeline`); equivalence records (`check_equivalence`, `decisions`);
  bank requests (`ask`, `requests`) (ADR 0112).
- `equivalence.py`: `measure`, the record that interchangeable entries agree,
  by `MEASURES` (note F1, f0 cents, voicing); `region_measure`, a region's
  stems and measures against the whole run's (ADR 0112). A manifest's
  `interchangeable` declares stand-in stems (ADR 0090's amendment;
  [format](../docs/feature-bank.md#interchangeable-entries)).
- `regions.py`: song spans, people's marks and the newest guesses together
  (`song_spans`, `rejections`, `regions_of`, `regions_for`, `expensive`) and `plan` per mode (ADR 0112).
- `remote.py`: an extractor run through Spool: `put`, `work`, `collect`
  (ADR 0090). `put` sends a lossless `make_transport` of the content, kept
  under the bank's `tmp/transports/` so `put_again` does not encode it again.
- `finder.py`: a song finder kept in a folder of its own: `Finder` (for the
  bench's `songs try` and `enrich suggest`), `check_scratch`, `spans_of`
  (ADR 0132's amendment). `Shipped` and `detect_songs` run the shipped one,
  extractor `songs`, as `enrich detect --finder songs` (ADR 0133).

### Extractors

Each is `extractors/<id>/extractor.json` and a program. Worth knowing:

- `stems/stems.py`: `separate`. `cpu-inductor` compiles the network
  (`compile_network`, `htdemucs_core`). A region run separates a window on the
  whole run's grid (`aligned`, `context_of`, `trimmed`), so its stems are the
  whole's.
- `asr-whisper/asr.py`: `lines_of`, `words_of`: whisper.cpp's segments as a
  transcript and its timing (ADR 0104).
- `talk-vibe/talk_vibe.py`: `scores_of`, `talk_in`: where people talk, by the
  sound; the relay's `GET /media/{digest}/talk` (ADR 0134).
- `pesto_fast.py`, beside `bank.py`: PESTO's encoder in less arithmetic, for
  `f0-pesto` and `vocal-contour`.

## Backfill

`enrich backfill` fills the bank for every recording: the fast tier first,
until every recording is usable, then the background by priority; `--follow`
takes in new ones (ADR 0112 and its amendments).

- `backfill.py`: `Planning` and `plan` (modes from `regions.plan`, region
  jobs, requests first, `request_key`; `revise` when a recording's songs change), `Schedule.tier`, `prioritise`,
  `projection` (time to usable, with the proposal of each recording, and to
  done), `Planner.state` (reads the bank through `Bank`, over a region through
  `Catalog.within`), `unit_order` (probes first), `layout` and `copies`
  (`DEVICE_SETTINGS`), `check_remote` (stand-in routing), `unprobed_of` and
  `discover` (both leave out destroyed content, `destroyed_of`), `leave_running` and `adopt_left` (runs left across a restart,
  matched by `recipe`). It re-exports the two modules below.
- `backfill_queue.py`: the pool. `Job`; `Runner` (by `Job.priority`; the
  background is held until all is usable; the Spool window; `leaving` and
  `adopt` for runs that outlive a stop, each a `Left`); `choose` and `shadow`
  (filling in behind a job that waits for cores or memory, which is reserved
  outright after `reserve_after_seconds`); `take_here` (routed work run here
  when that ends sooner); `remote_parameters`.
- `backfill_proposals.py`: the archive's side. `Steps` (each `call` knows its
  outcome; `Steps.stop` ends a `propose --all` early), `Proposals` (one per
  usable recording, one `--all` when more than two wait), `Follow`,
  `Steps.current` and `Scan` (what a start or rescan skips when nothing
  changed).

Pitfall: the backfill's job events are `ran` and `failed`; `done` is only its
last line.

## Derived media

- `media.py`, `waveform.py`, `derived.py`: waveform peaks and listening copies;
  the layout is `derived.KINDS`, `COMPLETE`, `derive` (ADR 0069, 0130).
- `media_backfill.py`: the derived media every recording lacks, from an export
  (`recordings`, `plan`, `run`; ADR 0129).
- `track_copies.py`: the small copies of separated tracks (`plan`, `run`;
  ADR 0135).

## Bench

[bench/](bench/README.md) scores the machines against private sets outside
the repository; each runs as `python -m enrich.bench <command>`. `run` and
`check` score note transcribers, `chords.py` scores chords, key, meter,
downbeats and sections against placed charts (ADR 0116), `songs.py` scores
song boundaries against accepted songs (ADR 0132), `region.py` compares a
region's entries with the whole run's, and `cost.py` gates the backfill's CPU
seconds per second of audio.

## Tests

- Suite `enrich`, on the Essentia interpreter: `test_<topic>.py`, by command,
  module or extractor. `test_extractors.py` runs all extractors together.
  `finder.py` is covered by `test_finder.py`, `test_songs.py` and
  `test_detect_cli.py`. `test_asr.py` (`asr_programs`) and `test_talk.py` (`talk_programs`) stand in
  for the models; `test_f0.py` checks `pesto_fast.py` when
  `ARCHIVE_TEST_F0_PYTHON` is set.
- Suite `enrich-tests`, without Essentia and quick: `tests/` (align, note
  placement, hum, media, media backfill, track copies, vocal proposal).
- Suites `bench` and `bench-horn`: `bench/`, which `enrich` does not discover
  (it has no `__init__.py`).
- `support.py`: synthetic audio and scratch archives for tests.

## Rules

- Enrichment never changes its inputs (INV-9).
- Every claim carries its run and provenance (ADR 0064,
  [provenance](../docs/provenance.md)).
- An extractor's version changes whenever its outputs can (ADR 0074).
- Stems are content (ADR 0075); preferred inputs are ADR 0076.

## Common tasks

[Adding an extractor](../docs/adding-an-extractor.md) has the steps in full
(ADR 0074). What is easy to forget:

**Add an extractor.** `extractors/<id>/extractor.json` and its program; a test
through the runner (pattern in `test_bank.py`); its digest in `SHIPPED` in
`test_bank.py` (let the test print it); a row in the shipped table of
`docs/feature-bank.md`, and a section on what it writes in
[docs/extractors.md](docs/extractors.md).

**Bump an extractor version.** `version` in its `extractor.json`, its `SHIPPED`
digest, and its row in `docs/feature-bank.md` with a line on what changed.
