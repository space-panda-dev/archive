# The extractors

What each extractor writes, in alphabetical order. [`extract.md`](extract.md) runs them.

Versions, needs, and outputs by kind are listed together in
[the shipped extractors](../../docs/feature-bank.md#the-shipped-extractors).

Code:

- [`hue_range.py`](../hue_range.py): The `colour` extractor's centroid hue limits
  taken from a set of recordings' `frames` entries, printed as a `--config`
  ([its README](../extractors/colour/README.md#the-hue-range))

## `asr-whisper`

Runs on: Python, `${whisper-cli}` (whisper.cpp) with the base.en weights
`${whisper-model}`, ffmpeg.

Writes: from its own 16 kHz mono decode: files `transcript` (UTF-8 text, a line
a segment) and `timing` (JSON: each line's and word's span in samples at 16
kHz, with the mean token probability as decimal text); scalars `line_count`,
`dropped` (segments that said nothing or looped), `seconds`. See
[transcripts](transcripts.md).

## `beats-beatthis`

Runs on: Python under `${beatthis-python}` (beat_this 1.1.0, PyTorch), with the
checkpoint `${beatthis-checkpoint}`.

Writes: from its own decode at the file's rate (soundfile; the model resamples
to 22,050 Hz mono): events `beats` and `downbeats` from Beat This's pinned
`final0` checkpoint with its minimal postprocessor, at the model's own metrical
level (nothing asserts a meter, and the downbeats' spacing is not one); scalars
`beat_count`, `downbeat_count`, `median_bpm` (60 over the median beat
interval). On a 69-minute album, 0.20 CPU-seconds a second of audio and 0.76 GB
at most.

## `chords-chordino`

Runs on: Python under `${chordino-python}` (the vamp host, chord-extractor
0.1.3's Chordino build, librosa).

Writes: from its own 44,100 Hz mono decode: spans `chords` (Chordino's simple
chord labels in its own spelling, such as `Am7` or `F/A`, `N` for none, tiling
the decoded length); scalars `chord_count`, `seconds`. Not learned: a second
opinion beside `chords-jiang`. On the same album, 0.042 CPU-seconds a second
and 0.56 GB at most.

## `chords-jiang`

Runs on: Python under `${jiang-python}` (PyTorch, librosa), from the
recogniser's checkout `${jiang-repo}`.

Writes: from its own decode: spans `chords` (the HMM-decoded labels of Jiang et
al.'s large-vocabulary recogniser in Harte spelling, `N` for none, each valued
by its label's weight), file `readings` (JSON: per span, the decoded label and
the three most probable templates with weights, each a share of the whole
template set, so a span's three sum to at most 1), scalars `chord_count` and
`decoded_in_top3`. On the same album, 0.17 CPU-seconds a second and 1.6 GB at
most. Version 2 bounds its memory on long recordings (a ten-minute sample
normalises its convolutional layers; same outputs up to ten minutes).

## `colour`

Runs on: Python, numpy, ffmpeg.

Writes: for each waveform pixel of [`media.py`](../media.py)'s derived-media peaks
(about 10 ms; the peaks stay derived media and are not copied into the bank):
series `colour` (`u8` red, green, blue, on grid `peaks`) coloured from
`frames/centroid` (hue between limits that [`hue_range.py`](../hue_range.py) can
take from a set of recordings) or `frames/hpcp` (hue) and `frames/rms_db`
(lightness), interpolated to each pixel's centre; file `palette` (the mapping
and legend stops, JSON, fields in [its README](../extractors/colour/README.md));
file `preview` (a PNG of the whole recording). The mapping is its parameters.

## `f0-pesto`

Runs on: Python under `${f0-python}` (PESTO 2.0.1, PyTorch), ffmpeg.

Writes: series `f0` on grid `f0` (16 kHz, a row every 160 samples, 10 ms): the
pitch in Hz (0 where none) and PESTO's confidence; scalar `rows_from_tracker`;
since version 2 series `level_db` on the same grid (the RMS of the 20 ms
centred on each row) and scalar `loud_db` (its 99th percentile), which the note
builder reads; since version 3 a quiet minute is turned up (to a loud level of
-15 dBFS, by at most 24 dB) before it is tracked. One line:
`--from stems/vocals` or `--from stems/bass`.

## `f0-torchcrepe`

Runs on: Python under `${f0-python}` (torchcrepe 0.0.24 tiny model, PyTorch),
ffmpeg.

Writes: as `f0-pesto`, with the model's periodicity as the confidence: a second
opinion. The pitch is decoded here (Viterbi path, then CREPE's local average)
because torchcrepe's own decoders add random noise of up to 20 cents.

## `frames`

Runs on: Python, Essentia 2.1b6.dev1438.

Writes: on one grid of 4,096-sample frames every 2,048 at 22,050 Hz: `hpcp`
(the bits `cover.py` measures), `rms_db`, `centroid`, `rolloff`, `flatness`,
`flux`, `onset_hfc`, `mfcc`, `melbands`; scalars `samples`, `seconds`.

## `loudness-r128`

Runs on: POSIX shell, ffmpeg.

Writes: `integrated`: EBU R 128 integrated loudness in LUFS.

## `melody`

Runs on: Python, Essentia 2.1b6.dev1438.

Writes: on a grid of 2,048-sample frames every 128 (the `hop_size` stride) at
44,100 Hz: `pitch` (MELODIA, in `bin_cents` bins: 5, or 2 on the vocal stem),
`confidence`, `voiced`, `midi`, `cents`, `level_db`; `notes` spans; scalars
`voiced_fraction`, `melodia_voiced_fraction`, `measured_fraction`, `loud_db`,
`gate_db`, `reference_hz`, `samples`. The predominant melody of the vocal stem
where the bank holds one voicing at least a fifth of its rows (it prefers
`stems/vocals`, then `stems-6s/vocals`), else of the content; `voiced` is
MELODIA's decision kept where a contour is mostly above a gate relative to the
recording's loud level, and MELODIA runs only within a second of a row that
reaches the gate.

## `notes-basic-pitch`

Runs on: Python under `${basic-pitch-python}` (Basic Pitch 0.4.0 by ONNX
Runtime, librosa; no TensorFlow), ffmpeg.

Writes: file `notes` (JSON): every note's `onset_s`, `offset_s`, `midi`,
`amplitude`, `cents` (its median distance from the equal-tempered note, read
from the model's pitch contour one bin above Basic Pitch's own mapping, where
the pinned model puts a note; within 10 cents of the truth on synthetic tones,
where Basic Pitch's own mapping read 31 cents sharp), and `bends` (per model
frame, in thirds of a semitone); scalars `note_count`, `seconds`. Of the mix
or, better, a stem: `--from stems/bass` gives the bass line.

## `quality`

Runs on: Python, Essentia 2.1b6.dev1438, ffmpeg.

Writes: how well a recording was captured, from one more decode at the stream's
own rate with every channel: EBU R 128 `integrated`, `loudness_range`, and
`true_peak`; `sample_peak`, `full_scale_samples`, `clipped_seconds`,
`dc_offset`, `whole_correlation`, `anti_phase`, `false_stereo`, `noise_floor`,
`snr`, `bandwidth`, `band_limited`; per channel, `clipping` (flat tops at full
scale, or long ones at the recording's own peak), `overs` (0 dBTP reached
between samples, 4x oversampled), `gaps`, `noise_bursts` (spans) and `clicks`,
`discontinuities` (events), each of the last three kept only where it stands
out from the transients around it or (clicks and discontinuities) stands alone
among the steps of the 150 ms around it, so that drums and limiters on a
finished master are not defects while crackle still is; `hum` (spans: narrow,
steady peaks at 50 or 60 Hz and their harmonics that persist through the quiet
or sound in it); on the `frames` grid, `correlation` and `peak_db`.

## `rhythm`

Runs on: Python, Essentia 2.1b6.dev1438.

Writes: from its own 44,100 Hz decode (both algorithms need that rate and hops
finer than `frames`), in 300 s chunks overlapping by 30 s: events `beats`
(RhythmExtractor2013 multifeature, moved onto the onsets' time base, kept only
on an onset or between onsets) and `onsets` (OnsetRate, a few ms before each
attack); on a 1 s grid of 10 s windows `tempo`, `onset_count`,
`onset_deviation` (ms from the beat grid divided into 4), `offgrid`; per chunk
`chunk_bpm`, `chunk_confidence`; scalars `bpm` (the tracker's median, which can
be a level never played), `confidence`, `onset_rate`, `seconds`. From the beats
and its own spectral flux and chroma
([`meter.py`](../extractors/rhythm/meter.py)): on the 1 s grid `primary_tempo`
(the level among 1:2, 2:3, 3:4, 1:1, 4:3, 3:2, 2:1 of the tracker's with the
most onset support, octaves settled by a preference near `prior_bpm` and one
for the tracker's own octave; each take on its own), `tempo_support` (7
columns: the support of those relations of the primary) and `downbeat_margin`
(how clearly the bar lines are placed); events `pulse` (the primary level's
beats, valued by place in the bar, 0 where that is a guess) and `downbeats`
(valued by the bar's beats, labelled by its meter, only where `downbeat_margin`
reaches its setting; bar lines from the low accent less the backbeat's and the
beat-synchronous chroma's moves); spans `tempo_spans` (one level and one meter:
`4/4`, `3/4`, `5/4`, `7/4`, `12/8`, `9/8`, ...); events `tempo_changes`
(`meter` where the beat or a subdivision persists, `tempo` otherwise); scalars
`primary_bpm`, `meter`.

## `songs`

Runs on: Python, numpy; decodes nothing.

Writes: from `frames/rms_db` and `tonal/chroma`: spans `songs`, each a stretch
of at least `shortest_seconds` between dips or steps in level against the
playing nearby; file `reasons`, a line for each decision
([ADR 0133](../../docs/decisions/0133-one-song-finder-per-recording.md)).

## `stems-6s`

Runs on: Python under `${stems-6s-python}` (Demucs 4.1.0, PyTorch), ffmpeg.

Writes: the `stems` program with pinned htdemucs_6s weights: `vocals`, `drums`,
`bass`, `guitar`, `piano`, `other` as 44.1 kHz stereo 16-bit FLAC, `levels`
(six columns), each stem's `_rms_db`, `_peak_db`, `_clamped`; `mix_rms_db`,
`samples`, `seconds`. A second separator: its stems are other content than
`stems`', so their measures sit beside each other. The names are the model's
sources, not instruments: on dense neo-soul a Rhodes came out in `guitar` and
`piano` was near silent.

## `stems`

Runs on: Python under `${demucs-python}` (Demucs 4.1.0, PyTorch), ffmpeg.

Writes: `vocals`, `drums`, `bass`, `other`: 44.1 kHz stereo 16-bit FLAC from
pinned htdemucs weights; `levels` (each stem's RMS every 4,096 samples); each
stem's `_rms_db`, `_peak_db`, `_clamped`; `mix_rms_db`, `samples`, `seconds`
([ADR 0075](../../docs/decisions/0075-stems-as-content.md)). On the CPU, or on
Apple's GPU with `apply.device` `mps` (another key; either stands in for the
other under a passing equivalence record).

## `structure`

Runs on: Python, numpy; decodes nothing.

Writes: from `frames` and `rhythm`: spans `playing`, `tuning` (held single
pitches between the playing, labelled by pitch class), `count_ins` (three or
more regular onsets before playing), `false_starts` (playing of at most 30 s
and a restart, with the openings' similarity), `endings` (`stop`, `fade`, or
`abrupt`), `sections` (self-similarity novelty peaks, labelled `A`, `B`, ...),
`loops` (a pitch-class period repeated three or more times); series `novelty` a
block of about 1 s; scalars `floor_db`, `reference_db`, `threshold_db`, and
`floor` (whether the recording has a noise floor, as a rehearsal's room noise
is: steady, onset-free quiet at least 26 dB under the playing, or unpitched
quiet, a flat pitch-class profile at least 12 dB under it, struck or not; a
master, whose quiet is pitched music, has none, so all of it is playing and it
has no tuning, count-ins, or false starts); every span but `playing` with a
confidence. Not claims: span suggestions are the span detector's.

## `talk-vibe`

Runs on: Python under `${vibe-python}` (onnxruntime, numpy) with the model file
`${vibe-model}`, ffmpeg.

Writes: from its own 32,000 Hz mono decode: series `playing` on grid `windows`
(a row every ten seconds): how much more it sounds like a band playing than
like people talking; spans `talk`: stretches of 30 s or more that sound like
talk. A suggestion: some quiet playing is taken for talk
([ADR 0134](../../docs/decisions/0134-talk-by-sound.md)).

## `tonal`

Runs on: Python, Essentia 2.1b6.dev1438, numpy, ffmpeg.

Writes: from `frames/rms_db`, plus two decodes that repeat `frames`' framing
for its spectral peaks (the first for the tuning, the second for profiles
referenced to it): scalars `tuning_frequency`, `tuning_cents`,
`tuning_confidence` (the confidence-weighted median of 20 s windows' tunings,
each the densest stretch of a histogram of the loud peaks' distance from the
tempered grid, mains hum left out; not reported from fewer than four confident
windows or fewer than half the pitched ones), `tuning_window_count`,
`drift_spread_cents`, `detuned`, `collection` (the note collection, such as
`Eb major scale`), `collection_margin`, `key`, `mode` (ionian to locrian,
harmonic or melodic minor), `scale` (major or minor, as before), `scale_notes`,
`key_strength`, `tonic_margin`, `tonic_confidence` (the tonic chosen among the
collection's notes by its share of the bass, the major or minor tonic favoured;
the chance it is right, calibrated in the mean on one album), `tonic_named`
(false everywhere since version 6: read `collection` and `scale_notes`' notes,
not the tonic); series `tuning_windows` (grid `tuning`); spans `tuning_drift`,
`detuned_spans`, `keys`, `key_regions` (a timeline of note collections,
labelled and valued by the collection); on the `frames` grid, `pitched`,
`dissonance`, and `chroma` and `bass_chroma` (twelve-bin profiles of 100-5,000
Hz and 40-250 Hz, referenced to the local tuning). Version 3 moved chords to
`chords` (since retired); version 4 leaves mains hum out and names a tonic only
where it leads; version 5 guards the tuning and chooses the tonic by the bass;
version 6 names no tonic.

## `vocal-contour`

Runs on: Python under `${f0-python}` with pinned PESTO, RVC-RMVPE and RWBD
models.

Writes: 10 ms fractional `pitch`, `confidence`, `voiced`, `held`; `attacks`
events, provisional `notes` spans, `provenance` JSON and `voiced_fraction`. No
charts, lyrics, key or rhythmic grid; see
[provisional vocal contour](vocal-contour.md).
