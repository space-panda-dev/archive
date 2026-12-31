# `enrich detect` and `enrich suggest`

Code:

- [`detector.py`](../detector.py): The span detector, a standalone tool
  ([ADR 0066](../../docs/decisions/0066-span-suggestions.md))
- [`finder.py`](../finder.py): a song finder kept in a folder of its own

## `enrich detect`

```sh
enrich/enrich.py detect --archive <dir> --artifact <object id> [--stream <claim id>] [--preset jam|show|studio]
                        [--finder detector|songs] [--make-newest] [--bank <root>] [--config <file>]
                        [--staging <annex>] [--dry-run]
```

Suggests spans of one audio stream of the Artifact's current revision and
proposes one `archive.claim/span_suggestions` claim, made by one
`archive.claim/derivation_run` claim, in one Door batch. It prints one JSON
object and exits 0 when the claim was committed (`committed`), predicted by a
dry run (`predicted`), or already recorded (`unchanged`); 1 on any failure,
with `{"status": "failed", "detail": ...}` on stderr; and 2 when the
arguments are not understood. There is no "nothing proposed": a stream that
decodes always gets at least one span, and one that cannot be analysed fails.

- **The stream comes from a claim.** The detector reads the
  `audio_stream` claim about exactly this Artifact revision (made by
  `enrich probe`), takes its `stream_index`, `sample_rate`, `channel_count`,
  and `sample_count`, and pins it in role `stream`; the Artifact is pinned in
  role `source`. With no such claim it refuses and says to probe first. With
  several that differ (a file with two audio streams) it refuses
  unless `--stream` names one; it never chooses silently. Claims that say
  exactly the same (two probe runs with different ffprobe versions) are read
  as the first of them.
- **The count must agree.** The stream is decoded once by `ffmpeg` to 32-bit
  float samples at its own rate and channel count. If the decoded frames are
  not whole frames of the claim's channel count, or their number differs from
  the claim's `sample_count`, the detection is refused: its spans would not
  be about that claim's samples.
- The run's `used` references pin the Artifact and the stream claim; its
  parameters are the preset as canonical JSON (`{"preset", "values",
  "decoder", "decode_arguments"}`), one Artifact per preset, admitted by the
  first run that uses it and reused afterwards. Its software is `ffmpeg`, the
  libav libraries it reports, and `numpy`. The method is
  `archive-enrich/detect-spans` version 2 (version 1 classed talk by rank
  alone), and the agent is `pkg:generic/archive-enrich-detect@0.2.0`.
- A rerun with the same preset, software, Artifact revision, and stream claim
  answers `unchanged` before decoding anything and writes nothing (INV-5).
  Another preset is another run; both runs' suggestions remain, and neither
  supersedes the other (ADR 0066).
- `--finder songs` suggests with the [`songs`](../extractors/songs/songs.py)
  extractor instead of the detector
  ([ADR 0133](../../docs/decisions/0133-one-song-finder-per-recording.md)): each
  song is one `music` span and the rest is unclassed. The method is
  `archive-enrich/songs`. It needs `frames` and `tonal`, read from and kept in
  the feature bank `--bank` names, or made in a temporary one; `--config` is
  the extractor runner's. It takes no preset but `jam`, and answers
  `nothing_proposed` (exit 3) when it finds no song.
- `--make-newest` goes back to a finder that ran on this recording before.
  Review shows the newest suggestions, and a plain rerun writes nothing; with
  this, the finder's suggestions are proposed again unless they already are
  the newest. Run `enrich match-windows` on the new claim to give it names.

`detector.py <file> [--preset jam|show|studio] [--stream-index n]` probes the file,
detects, and prints the plain result; no archive is involved.

## `enrich suggest`

```sh
enrich/enrich.py suggest --archive <scratch dir> --finder <folder> (--artifact <object id>... | --all) --bank <root>
                         [--config <file>] [--staging <annex>] [--dry-run]
```

Runs a song finder on trial, the folder `bench songs try` scores, and proposes
the songs it finds as one `archive.claim/span_suggestions` claim a recording,
so they can be judged in Review ([ADR 0132](../../docs/decisions/0132-song-bench.md)'s
amendment; [`finder.py`](../finder.py)). It refuses any archive but a scratch one
(ADR 0061), before it runs anything. `shadow/scratch.py try` runs it with the
copy's own paths, then matches names and refreshes World
([runbook](../../docs/shadow-runbook.md#scratch-archives)).

- Each song is a `music` span and nothing else is said. A song that ends where
  the next begins ends one sample early, or Review would join them.
- The run's method is `trial/<the finder's id>`, and its version a digest of
  the folder's files, so an edit is another run. An unchanged rerun answers
  `unchanged` and names the claim it made before.
- `--bank` is where the finder's answers and the measurements it needs are
  kept: never the live feature bank.
- A finder that fails on a recording stops the command (exit 1); the answer
  lists what was admitted before it. A recording on which it finds no song
  gets no claim, so Review goes on showing the suggestions it had.

## How spans are found

Everything is integer arithmetic on samples except the signal values
themselves. The decoded channels are averaged to one, and the stream is cut
into consecutive **hops** of `sample_rate * hop_ms // 1000` samples (800 at
8 kHz, 4,800 at 48 kHz for the presets' 100 ms); the last hop may be short.
Every preset duration is a whole number of hops, so every edge the detector
suggests is a hop boundary or the end of the stream. Per hop it measures the
mean square level (in dB relative to full scale; a hop with no energy reads
as -120 dB), a 12-class chroma (the power of a Hann-windowed FFT of the hop,
binned to the nearest pitch class between `chroma_min_hz` and
`chroma_max_hz`), and the spectral flatness (geometric over arithmetic mean
power).

The one signal set, all computed for every detection:

1. **Silence breaks.** Hops below `silence_threshold_db` form silent runs of
   at least `silence_min_ms`. Runs of at least `min_break_ms` are merged when
   separated by at most `merge_gap_ms`; each merged run breaks at its middle
   hop, if that leaves `min_segment_ms` after the previous break and before
   the end. At most `max_silence_breaks`, the longest first. Score: the run's
   length in seconds.
2. **Loudness transitions.** The level of consecutive `window_ms` windows; a
   point at the start of each window whose level differs from the previous
   window's by at least `min_transition_delta_db`, at least
   `min_transition_spacing_ms` after the previous point. At most
   `max_loudness_transitions`, the largest first. Score: the change in dB.
3. **Chroma novelty.** Chroma summed over `chroma_block_ms` blocks and
   normalised, then Foote novelty: a Gaussian-tapered checkerboard kernel of
   `chroma_kernel_blocks` blocks a side slid along the diagonal of the
   blocks' self-similarity, scaled to 0 to 1. A point at each block that
   reaches the `chroma_peak_percentile` of the curve and is its largest value
   within `chroma_min_spacing_ms` either side. A curve that is flat where the
   kernel fits has no peaks. Score: novelty times 60.

At most `max_review_points` points are kept, highest score first. Points are
clustered into **regions** while each is at most `review_cluster_gap_ms`
after the previous one. A region's edge is its strongest silence break, else
its strongest loudness transition, else its strongest novelty peak. Region
edges become boundaries in time order, each kept only when it leaves
`min_segment_ms` after the previous boundary and before the end.

**Quiet** is long low loudness relative to the recording's own floor, the
review application's notion of a long quiet stretch (60 s within 3 dB of
the session's 5th-percentile loudness). The floor is the
`quiet_floor_percentile` of the hop levels; a quiet hop is within
`quiet_margin_db` of the floor and below `silence_threshold_db`; a quiet run
is at least `quiet_min_ms` of quiet hops. Each quiet run is a span of its own
with exactly its edges. Its edges replace any boundary inside it or less than
`min_segment_ms` from it.

**Classes.** A quiet run's span is `quiet`. Every other span is classed by
the V2 detector's session-relative rule, gated by level
([ADR 0091](../../docs/decisions/0091-talk-needs-level.md)). For each span at
least `classify_min_ms` long, three features are computed from its hops:
**key confidence**, the best Pearson correlation of its mean chroma with the
24 rotated Krumhansl-Schmuckler major and minor profiles; the mean
**spectral flatness**; and the **median hop level**. Key confidence and
flatness are ranked among the recording's other unquiet spans, from 0 to 1
exactly (equal values rank in span order; a lone value has no rank), with
flatness inverted. The mean of a span's ranks is `music` at or above
`rank_threshold_percent + rank_band_percent` percent. At or below
`rank_threshold_percent - rank_band_percent` percent the rank only
*nominates* talk: the span is `talk` when `assign_talk` is 1 and its median
hop level is more than `talk_margin_db` below the recording's reference
level, the `talk_reference_percentile` of all its hop levels; otherwise it is
`unknown`. A span is also `unknown` between the two rank thresholds, without
a rank, or when it is too short.

The rank is relative: in every recording with two or more classifiable
spans the least tonal ranks lowest, so about a fifth of every recording's
spans are nominated, loud singing among them. Level is the absolute evidence
the rank lacks: talk between songs is quieter than the band. The `studio`
preset is `jam` with `assign_talk` 0, for masters and studio recordings,
which hold no talk; no rank threshold could say that, because the
lowest-ranked span always reaches it.

**Failing loudly.** A signal that cannot be computed refuses the whole
detection and nothing is proposed: loudness when the stream fills fewer than
two windows, chroma novelty when it fills no more blocks than the kernel
spans or when the stream's rate leaves a pitch class without an FFT bin
between `chroma_min_hz` and `chroma_max_hz` (a rate of a few hundred hertz), and any signal whose values are not finite (samples that decode to
NaN, for example). More than 10,000 spans, which a claim cannot hold, is
refused too.

## How it differs from the V2 detector

The V2 system's detector produced float seconds for a preview cache. This one
produces evidence, so:

- **Samples, not seconds.** Every edge is an integer sample at the stream's
  own rate, on a hop boundary, measured against a counted stream claim. V2
  decoded loudness at 1,000 Hz, chroma at 22,050 Hz, and silences through
  `silencedetect`, then rounded seconds to six places.
- **One signal set.** Silence, loudness, and chroma novelty are computed by
  this tool from one decode with numpy. V2 combined `ffmpeg silencedetect`,
  its own PCM loudness, librosa's constant-Q chroma, and an optional
  spectral-balance signal, and classified with librosa features. Here chroma
  comes from an FFT of each hop instead of a constant-Q transform.
- **No silent skip.** V2 skipped chroma novelty when librosa was missing or
  failed, returned no novelty for a short file, and skipped loudness windows
  of digital silence; its output looked the same either way. Here every
  signal is computed or the detection fails.
- **Region edges by signal, not by raw score.** V2 took the edge from the
  highest-scoring point in a region, comparing seconds, decibels, and scaled
  novelty as if they were one unit. Here a silence break wins, then a
  loudness transition, then a novelty peak, so a cut falls in the middle of a
  silence when there is one.
- **Quiet spans.** V2 had no quiet class; the review application cut long
  quiet inside a span. Here a long quiet run is its own span.
- **Exact classification.** Ranks and their mean are exact fractions, so a
  span exactly on a threshold is classed by the rule as written, not by
  rounding. V2 rounded them to three places. The features being ranked are
  still floating point, so their order, and with it a rank, can differ in the
  last bit between numpy and FFT builds; that is why numpy's version is in
  the run's software. V2's `likely_song`, `likely_talk`, and `uncertain`
  are `music`, `talk`, and `unknown`.
- **Presets are evidence.** The `jam` and `show` values are V2's, written as
  integer milliseconds and decibels, and recorded as the run's parameters
  Artifact. The level gate and the `studio` preset are new (ADR 0091). V2's `strict-silence` preset, its spectral-balance values, and its
  1,000 Hz loudness rate are not carried over.

**The presets are mostly not calibrated.** V2's values were tuned against
V2's signals; this detector's signals differ (FFT chroma, hop-level silence,
the quiet rule). Only the talk gate was fitted on real recordings: the
10 dB margin below the 80th percentile, leave-one-session-out on the
calibration workset's accepted occurrences (ADR 0091), which has no labelled
talk yet. The rest is tested only on synthetic audio of known structure. A
changed preset is a new parameters Artifact and a new run, so earlier
suggestions keep the values that made them.
