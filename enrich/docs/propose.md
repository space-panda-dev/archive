# `enrich propose`

Code:

- [`propose.py`](../propose.py), [`proposers.py`](../proposers.py),
  [`chord_labels.py`](../chord_labels.py): `enrich propose`: the proposers, which
  read the feature bank's entries of one recording as claims, and the chord
  labels they read
  ([ADR 0079](../../docs/decisions/0079-machine-harmony-claims.md))

```sh
enrich/enrich.py propose --archive <dir> (--artifact <object id> [--stream <claim id>] | --all)
                 [--proposers chords-jiang,chords-chordino,beats,bass] [--bank <root>] [--config <file>]
                 [--staging <annex>] [--export <file>] [--dry-run]
```

Reads the feature bank's entries of a recording and proposes claims from
them ([ADR 0079](../../docs/decisions/0079-machine-harmony-claims.md), D1.4).
Features become claims only here: a *proposer* never runs an extractor and
never measures audio; what it reads is in the bank, found by the keys the
installed extractors give (with the parameters and extractor directories of
`--config`, the runner's own configuration, so the keys agree), or it
proposes nothing and says which features it lacked.

- `--artifact` names the mix; `--stream` chooses its audio stream claim when
  it has several, as `enrich detect` does, and must describe the first audio
  stream, the one every extractor decodes. `--all` proposes for every
  Artifact with one audio stream claim, or several that say exactly the same,
  one at a time (an Artifact with several that differ is named in `detail` and
  left for `--artifact`): the backfill. A
  recording never probed has no audio stream claim, so `--all` cannot propose
  for it: the answer lists each Artifact with no such claim whose local
  content's first bytes are audio or video under `unprobed`, says in
  `detail` to run `enrich probe` on them first, and counts the Artifacts
  with no claim and no local content it can read. It never probes for you: a probe is
  its own proposal to Door.
- `--bank` defaults to `ARCHIVE_FEATURE_BANK`; with neither, the command
  fails.
- Each proposer is one derivation run and its claims, in one Door batch. The
  run's method is the proposer's id and version, which is how the first
  current rule of ADR 0082 ranks machines (`chords-jiang` before
  `chords-chordino`); its `used` pins the mix Artifact revision and the
  stream claim; its parameters Artifact holds the proposer's settings and,
  for each feature read, the feature's name, its extractor, its entry's key,
  the content it measured and the content it is filed under, and a file's
  digest; its software is `archive-enrich-propose` and every read entry's
  recorded software. Each claim pins the mix as `source`, the stream claim,
  and the run, and its agent is `pkg:generic/archive-enrich-propose@0.1.0`.
  World's own check of the contract (`world/harmony.py`, `form.py`,
  `tonality.py`, `notes.py`) runs on every claim before Door sees it.
- **History stays quiet.** A run equivalent to a recorded one (same method,
  parameters, inputs, and software) proposes nothing and answers
  `unchanged`. A new extractor version or a stem made again with other bits
  is a new key or digest, so a new run, whose claims sit beside the old ones.
- **Times.** Bank times are seconds from the start of the decoded first
  audio stream. A time `t` is sample `round(t × sample_rate)` of the pinned
  stream, half to even, computed exactly from the decimal text the bank
  wrote (not from a floating-point product), clamped to 0 and `sample_count`.
  An empty span is dropped; events on one sample are one.

`--proposers` defaults to `chords-jiang`, `chords-chordino`, `beats` and
`bass`, which `capture import` runs; the
others run only when named. No proposer makes a `melody` or `melody_spans`
claim, so no machine names a bass notes claim as a melody. A chord claim holds at most 100,000 spans: a
longer output is split into consecutive claims of one run.

It prints one JSON object per command: for one Artifact, `status`,
`artifact` and `stream` (`{id, revision_id}`), and each proposer's `name`,
`status` (`committed`, `predicted`, `unchanged`, or `nothing_proposed` with
`missing` features or a `detail`), `run`, and `claims`; for `--all`,
`status` and that object for each Artifact under `artifacts`. The status is
the strongest of its parts'. It exits 0, or 3 when nothing was proposed, 1
on any failure, and 2 when the arguments are not understood. A failed
proposer fails its recording once the proposers before it have finished: what
they made is kept, and stderr's `{"status": "failed", "detail", ...}` lists
them. Under `--all` the other recordings are still proposed, and the command
then exits 1: `detail` says how many failed and names the first three, and
each failed one's object under `artifacts` has its own `detail`. Only an
archive that cannot be read again after a commit stops `--all` at once.

## The proposers

### `chords-jiang`

Reads: `chords-jiang/chords` and `readings` of the mix.

Proposes: one `chord_stacks` version 2 claim: per span (end asserted), the
extractor's three weighted candidates in its order, each read from its Harte
label (root, the bass from `/degree` or the root, the quality's other classes
as `tones`, the label as `text`; `N` no chord; a label it cannot read is text
only), weights as the extractor's own decimal text under the scale its
parameters name.

### `chords-chordino`

Reads: `chords-chordino/chords` of the mix.

Proposes: one `chord_stacks` version 2 claim, one unweighted reading a span
read from Chordino's label (`Am7`, `F/A`).

### `beats`

Reads: `rhythm/pulse` and `rhythm/downbeats` of the mix.

Proposes: one `meter_layers` version 2 claim: a beat-only layer of the pulse
(no downbeats, no role) and, where any downbeat is published, a bars layer: a
bar from each downbeat to the pulse its value of beats later, in the meter its
label states, the pulses inside as its beats when their count is the numerator
or divides it evenly (as equal groups).

### `bass`

Reads: `stems/bass`, `tonal/bass_chroma` and `tonal/pitched` of that stem
(`extract.py run tonal --from stems/bass`), and `rhythm/pulse` of the mix.

Proposes: one `chord_stacks` version 2 claim citing the bass stem by bank key
in `stem`: for each interval between two pulses whose frames are at least half
pitched, the strongest class of the mean bass chroma (bin 0 is A) when it leads
the next by at least 0.2 of itself, as one bass-only reading weighted by that
lead; neighbouring intervals with the same bass are one span, at their least
lead.

### `key`

Reads: `tonal/key_regions` of the mix.

Proposes: one `key_regions` claim: a region a span, its reading the label's
note collection (`Eb major scale`; a tonic and mode, `F dorian`, only from
`tonal` 5 or earlier, which named one), weighted by the span's value: from
`tonal` 6 the collection's margin, before it the tonic's confidence.

### `tuning`

Reads: `tonal/tuning_cents`, `tuning_confidence`, `tuning_drift`,
`tuning_windows` of the mix.

Proposes: one `tuning` claim: the reference in cents to two places, brought
into [-50, 50), with its confidence; drift spans where windows depart from it
by more than 10 cents, overlapping ones merged at their mean tuning and
concentration. Nothing when the extractor reports no tuning.

### `notes` (version 6)

Reads: on melody's default input when it is a vocal stem, `f0-pesto/f0` and
`f0-pesto/level_db` of it (`extract.py run f0-pesto --from stems/vocals`), with
`tonal/tuning_cents` and `rhythm/pulse` of the recording when the bank holds
them; else `melody/notes` of that input (the vocal stem where its measure is
voiced enough, else the mix; never the bass); on the vocal stem also `level_db`
and `loud_db` of the entry the notes came from, and the bass line's inputs
below.

Proposes: one `notes` claim, `part` the stem's output (citing the stem) or
`mix`. From PESTO's track the note builder
([`note_builder.py`](../note_builder.py), `VOICE`) makes one note per held pitch:
slides, scoops and vibrato stay inside the note, a gap under 100 ms on one
pitch is bridged, a plateau shorter than 70 ms or 0.4 of an eighth note is no
note, and a note's pitch is the mean of its central rows less the tuning,
rounded to a MIDI note; otherwise each `melody/notes` span is a note at its
value rounded to a MIDI note. A vocal line drops separation bleed (ADR 0086): a
note more than 7 semitones below the duration-weighted 10th percentile of the
run's pitches, and a note sounding for at least half its length with bass line
notes of its class within an octave of its pitch (12 semitones; never G4 over a
G2) while the vocal stem's median level over it is more than 20 dB below its
loud level. Without the bass line in the bank only the first rule applies; the
run's settings say which source and rules applied and how many notes each rule
dropped.

Where the bank holds `vocal-contour` of the vocal stem, `notes` reads that
first ([vocal contour](vocal-contour.md)).
`vocal-notes`, version 2, reads nothing else but the talk below.

A vocal line from any of these leaves out a note with at least half its length
where `talk-vibe/talk` of the recording hears talk
([ADR 0146](../../docs/decisions/0146-no-notes-where-people-talk.md)). The run's
settings say how many it dropped; a recording not measured for talk drops none,
and the settings say so.

### `bass-line` (version 2)

Reads: `stems/bass`; `f0-pesto/f0` and `f0-pesto/level_db` of that stem
(`--from stems/bass`), or `notes-basic-pitch/notes` of it, or both;
`tonal/bass_chroma` and `tonal/pitched` of that stem; `tonal/tuning_cents` of
the recording when present.

Proposes: one `notes` claim, `part` `bass`, `bass: true`, citing the bass stem.
From PESTO's track the note builder (`BASS`, measured on real separated single
lines: no gap bridged, a 3 dB level dip splits a held pitch, notes and plateaus
from 30 ms) makes the notes, onsets unshifted; without PESTO's track, Basic
Pitch's notes. A note is kept when the frames within it are at least half
pitched and, where the strongest bass class leads by 0.2, it is the note's
class (the `bass` proposer's thresholds); then one note at a time, the lowest
on an onset, a lower note cutting the one it starts under. Never a melody.

### `sections`

Reads: `structure/sections` of the mix.

Proposes: one `form_spans` claim with the extractor's labels.

### `transcript`

Reads: `asr-whisper/transcript` and `timing` of the mix.

Proposes: the transcript as a document Artifact, a `document_source` claim
(`kinds` `["transcript"]`, `derived_from` the recording), and a `timed_lyrics`
claim placing its lines and words (`scheme` `text`, `alignment.method` `asr`),
in one batch ([ADR 0104](../../docs/decisions/0104-transcription-and-speakers.md);
[transcripts](transcripts.md)). Nothing when no word was heard.

### `timed-lyrics`

Reads: nothing.

Proposes: refuses: `nothing_proposed` with `code` `not_yet`: forced alignment
is not a bank feature; it runs by request through
[`enrich align-lyrics`](align.md#enrich-align-lyrics). `proposers.ALIGNMENT_REQUEST`
declares its inputs (ADR 0085).
