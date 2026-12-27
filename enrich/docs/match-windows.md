# `enrich match-windows`

Code:

- [`windows.py`](../windows.py): The whole-recording window search: candidate
  pass, regions, snapping, claim rounds, and decisions, a standalone tool
  ([ADR 0072](../../docs/decisions/0072-windowed-work-matches.md))
- [`cover.py`](../cover.py): The measure: Essentia's profiles, measured per span
  or for a whole recording, the quarter-rate distance, and the bit-exact port
  of Essentia's distance
  ([ADR 0071](../../docs/decisions/0071-essentia-cover-similarity.md))
- [`profile_cache.py`](../profile_cache.py): The window matcher's regenerable
  cache of corpus occurrences' profiles
- [`calibrate_windows.py`](../calibrate_windows.py): Checks the window matcher's
  thresholds against an archive's accepted occurrences; proposes nothing

```sh
enrich/enrich.py match-windows --archive <dir> --suggestions <object id> [--jobs <n>]
                 [--profile-cache <dir>] [--staging <annex>] [--dry-run | --regenerate]
```

Searches the whole recording behind one `archive.claim/span_suggestions`
claim for the Works of the corpus. Each suggested window becomes an
`archive.claim/work_match` version 3 claim
([ADR 0071](../../docs/decisions/0071-essentia-cover-similarity.md) and
[ADR 0072](../../docs/decisions/0072-windowed-work-matches.md), as their
amendments of 2026-10-18, which the operator accepted that day). All claims are made by one derivation run in one Door batch.

It prints one JSON object. The object holds every kept window with its
closest occurrences, the path that decided it, and whether it was proposed,
and the number of hits and regions behind them. For each window it also keeps
what is not claimed:

- `within`: every Work whose closest occurrence is within the deciding path's
  limit (0.118, or 0.08 for a confirmed near tie), closest first, with that
  occurrence and its score. The claimed Work is first; the others are never
  claimed;
- `work_margin`: how far the second Work is behind the first on that path;
- for a near tie, `quarter_rate_within` and `quarter_rate_margin`, the
  quarter-rate comparison that sent it to the exact distance, and
  `compared_exactly`, the occurrences the exact distance compared.

This answer is regenerable output of the run, not evidence. `capture import`
keeps each window in its report. `--regenerate` searches again even when an
equivalent run is recorded and prints the same answer, with status
`regenerated` and that run's pin, proposing nothing.

The exit status is the same as for [`enrich match`](match.md):

- 0 when matches were committed, predicted, already recorded, or regenerated;
- 3 when no window was suggested, the corpus is empty, or no corpus occurrence
  is long enough (`nothing_proposed`, with the reason);
- 1 on any failure;
- 2 when the arguments are not understood.

The capture import runs it on each detection, after the listening copies.

- **The corpus** is the corpus `enrich match` uses, less every occurrence
  whose selections take audio from the suggestions' source, or from any part
  of any source in its session, as head `session_parts` claims record them.
  Another microphone on the same rehearsal is not evidence about it. Each
  occurrence is measured once, from its first selection's first track. An
  occurrence too short to compare is skipped, with its reason. Any other
  failure to read one refuses the run.
- **The profile cache.** With `--profile-cache <dir>`, each occurrence's
  profiles are kept there and read back by later runs, so a corpus is
  decoded once rather than on every import (`profile_cache.py`). An entry
  is keyed by the pieces' content digests and spans, the measure's
  settings, the software the run records, the decoder's path, and the
  machine, and returns the bits that were measured, so the answer is the
  same with or without it. It is not the feature bank: an occurrence is
  measured on its spans alone, which a slice of a whole file's `frames/hpcp`
  is not (ADR 0073). The cache is regenerable; a damaged entry refuses the
  run until it is deleted. A corpus file's bytes are hashed against their
  record only when they are about to be decoded, and once per run however
  many occurrences cut it.
- **The recording is measured once, whole.** The pinned stream is decoded from
  sample 0 to its `sample_count`, in blocks, and turned into HPCP profiles.
  These take about 1.9 MB per recording-hour, and memory does not grow with
  the recording's length. Every later step reads a window as a slice of these
  profiles. The one exception is an exact confirmation, which decodes its
  window afresh.
- **The candidate pass** compares every corpus occurrence along the recording
  at a quarter of the frame rate:
  - it uses chunks 2 occurrence-lengths long, one starting every
    occurrence-length;
  - it traces up to 2 alignments per chunk;
  - an alignment within 0.20 is a hit.

  `--jobs` processes share the occurrences. The answer does not depend on how
  many there are.
- **Regions and windows.** Overlapping hits gather into regions, and each
  region keeps its 5 closest Works. A region snaps to the group of `music` and
  `unknown` spans it overlaps most. A `talk` or `quiet` span between them does
  not split the group. The window runs from the first to the last span of the
  group that the region covers at least half of, or is the one span it
  overlaps most when it covers half of none. A span the region only runs into
  is left out, because it may be the next song. The window is dropped when the
  quarter-rate distance cannot compare it: when its profiles make 10 or fewer quarter-rate frames, under 44 frames or about
  3.9 seconds. Each window's edges are span edges, which Door checks.
- **A song finder's stretches are named one by one.** Suggestions whose run is
  the `songs` extractor's or a trial's (`trial/...`) hold a whole song in each
  span, so each span a region touches is a window by itself, and none are
  joined. The run's parameters say so (`search.spans_are_songs`), and there
  are no claim rounds.
- **Claim rounds.** Windows are compared with the occurrences of their
  candidate Works, which are the region's Works and up to 8 Works hit inside
  the window. The closest window is kept and claims its spans, and the other
  regions snap again without those spans. Kept windows never overlap in spans.
- **The decision.** Each kept window is compared with every corpus occurrence
  by the quarter-rate distance. It is suggested when its closest occurrence's
  score, rounded to four places, is at or below 0.118.
  - **A near tie** is a suggested window whose closest Work beats the next by
    less than 0.02, compared on the unrounded distances. It is decided again by Essentia's exact distance, on
    its audio decoded afresh. It is compared with its candidate Works'
    occurrences and with the half of the corpus closest by mean chroma, and is
    suggested only at or below 0.08.
  - No other window is ever compared exactly.
- **What is proposed.** A suggested window gets one claim, for its closest
  Work:
  - `suggestions` pins the suggestions;
  - `work` pins the Work's head;
  - `corpus` pins that Work's occurrences that aligned on the path that decided
    it;
  - `parameters` and `run` are as for every match.

  The payload adds `sample_rate` and `window`. Its score and scale are those of
  the deciding path: the quarter-rate scale, or Essentia's for a confirmed
  near tie. Other Works within the distance are not claimed; the answer keeps
  them, as above.
- **The run** reads the suggestions, their source and stream, and everything
  `enrich match` reads for the corpus. Its software is ffprobe, ffmpeg, the
  libav libraries, Essentia, numpy, the BLAS library numpy uses, and how that
  library runs (`blas-runtime`): the kernel it chose for this CPU (OpenBLAS)
  or the CPU model (Accelerate), and one thread. `cover.py` pins BLAS to one
  thread in every process before numpy loads it, and refuses to name a run
  whose numpy loaded first. A rerun
  with the same inputs, software, and parameters answers `unchanged` before
  decoding anything.
- **Cost.** On the calibration workset, the search took 0.59 to 0.64
  CPU-hours for 19.8 recording-hours against about 92 occurrences, in three
  runs of 10 to 11 minutes on 4 processes with one BLAS thread each, at the
  first margin of 0.01475 with 10 near ties. The margin of 0.02 confirms 11,
  so about 0.61 to 0.66 CPU-hours. That is roughly 111 to 120 CPU-seconds per
  recording-hour: 73 for the quarter-rate passes, the rest for the exact
  comparisons of the near ties, about 71 to 77 CPU-seconds each. Measuring
  the recordings whole adds about 0.06 CPU-hours, so the whole command costs
  about 0.67 to 0.72 CPU-hours there. It
  grows with the size of the corpus. `--jobs` shares the candidate pass, the
  largest part, and a near tie's exact comparisons; claim rounds and
  decisions run in one process.
- **Memory.** Measuring a recording whole holds its profiles and one block of
  audio: a 1.6-hour, 48 kHz stereo file peaked at about 250 MB. The search
  itself stays under about 0.8 GB resident for a 1.55-hour recording, but a
  near tie's exact comparisons raised that recording's peak to about 2.3 GB.

## The method

The method is `archive-enrich/whole-recording-serra09` version 2, made by
`pkg:generic/archive-enrich-cover@0.2.0`. Every value below is in the run's
parameters (`cover.parameters()`).

The profiles are the V2 system's measure, setting for setting:

1. ffmpeg decodes to mono 16-bit PCM at 22,050 Hz, scaled by 1/32,768.
2. Each 4,096-sample frame, with a hop of 2,048, passes through a
   Blackman-Harris 62 dB window, the spectrum, spectral peaks (40 to
   5,000 Hz), and HPCP.

The **quarter-rate distance** decides most windows. Its scale is
`archive-enrich/whole-recording-serra09/quarter-rate-distance`. It works as
follows:

1. Average every 4 frames, and divide each averaged frame by its largest bin.
2. Rotate the occurrence by the key shift that best matches the two mean
   frames.
3. Build stacks of 9 frames, and compare them by float32 squared distances
   from one matrix product.
4. Set a cell when its distance is within both its row's and its column's
   order statistic at int(0.095 m) − 1.
5. Score with serra09.
6. The distance is √(smaller dimension) / best score. That is the smaller of
   the two directions' distances.
7. Round half to even to four places; lower is closer.

Its low bits depend on the BLAS library, which the run records.

The **exact distance** decides near ties. Its scale is
`archive-enrich/essentia-serra09/smaller-asymmetric-distance`. It is
Essentia's `ChromaCrossSimilarity` and `CoverSongSimilarity`, run in both
directions with the smaller distance kept, as the bit-exact port in `cover.py`
reproduces them.

Only Essentia 2.1b6.dev1438 is accepted, because it measures the profiles that
every threshold was fitted on.

The thresholds of 0.20, 0.118, and 0.02 were chosen on the calibration
workset: 17 recordings and 98 accepted occurrences. The exact distance's 0.08
is the V2 system's: one false positive in 2,779 controlled pairs of the
operator's own recordings. None of these thresholds has been checked out of
sample, and the V2 system's release threshold of about 0.11 is not used
([open questions](../../docs/open-questions.md)).

`cover.py <query> <reference>...` still prints the exact distances of whole
files, under `archive-enrich/essentia-serra09`, with no archive involved.

## Checking the thresholds

`calibrate_windows.py` checks the thresholds against an archive's accepted
occurrences before its suggestions are trusted. It proposes nothing.

- **The searched recordings.** Every recording that holds an accepted
  occurrence is searched exactly as `match-windows` would search it, with
  every other accepted occurrence outside its session as the corpus.
- **The judgments.** Each kept window is judged against what was accepted on
  that recording. A window is correct when its closest Work is the Work of an
  accepted occurrence it overlaps, wrong when it overlaps only accepted
  occurrences of other Works, and unaccepted when it overlaps none. Each count
  is given under two rules. The lenient rule counts any overlap. The strict
  rule counts only accepted occurrences that cover more than half of the
  window, and an accepted occurrence counts as suggested only through a
  correct suggested window that it covers more than half of, so one window
  never finds two occurrences.
- **What is reported.** The report gives reach, how many accepted occurrences
  were suggested, and how many were never touched.

`all` runs everything in one process. The other subcommands split the work
across machines:

- `measure` runs where the audio is. It writes a workset holding the corpus's
  profiles and each recording's whole-recording profiles, but no audio, and
  prints the workset's digest and the source indices to hand out.
- `search --source-index i` searches one recording from the workset alone.
  This is the unit of work handed out, one per recording.
- A near tie needs its window decoded afresh, which a workset cannot do. In
  that case `search` reports the window as needing measurement. `measure-windows`,
  run where the audio is, measures every window the results ask for. A second
  `search` with `--windows` then decides them. That second round repeats the
  search of each recording with a near tie: on the calibration workset, about
  1,020 CPU-seconds on an Apple M2 for 9 recordings.
  The windows file names the workset it was measured for, and `search`
  refuses one measured for another.
- `judge` refuses a recording without a result or with two, any result that
  still needs a window, and any workset in the earlier, per-window format.

A result names the software it ran with. Quarter-rate distances can differ in
their low bits between BLAS libraries and kernels, and a run with other
software is another run, so `judge` refuses results whose software differs.
`search` checks only the Essentia and numpy versions against the workset's, so
split a workset only across machines whose software agrees.

The workset and the windows file are regenerable: they are measured again
from the audio. They are derived from the operator's recordings, so they stay
outside this repository.
