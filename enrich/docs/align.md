# Alignment: `enrich align`, `align-notes` and `align-lyrics`

Code:

- [`align.py`](../align.py), [`align_command.py`](../align_command.py):
  `enrich align`: a chart's untimed claims placed on a recording's machine
  beats and chords ([ADR 0116](../../docs/decisions/0116-ireal-charts.md) section 6)
- [`note_placement.py`](../note_placement.py),
  [`note_placement_command.py`](../note_placement_command.py):
  `enrich align-notes`: a MIDI or Guitar Pro document's notes placed on a
  recording ([ADR 0141](../../docs/decisions/0141-grooves.md) section 1)
- [`lyrics_align.py`](../lyrics_align.py), [`aligners/`](../aligners/align-wav2vec2/align_wav2vec2.py): `enrich align-lyrics`

## `enrich align`

```sh
enrich/enrich.py align --archive <dir> --artifact <object id> --meter <untimed meter claim>
                 [--stream <claim id>] [--beats <claim id>] [--chords <claim id>] [--staging <annex>] [--dry-run]
```

Places a chart on a recording ([ADR 0116](../../docs/decisions/0116-ireal-charts.md)
section 6; the alignment [ADR 0077](../../docs/decisions/0077-chord-stacks-and-meter.md)
designed). `--meter` names the chart's untimed `meter_layers` version 2
claim; its pinned `form` and `chord_sequence` are read with it. The
recording's machine claims are the timed `meter_layers` claim with a
beat-only layer and the `chord_stacks` claim about the mix and its stream
(those that place nothing themselves); with several, name one with
`--beats` or `--chords`. The command does not check that the chart and the
recording are of the same Work: the operator names both.

The method (`align.py`, `chart-placement` version 1, its choices in
`align.PARAMETERS`, which the run's parameters Artifact holds): World's
played order of the chart's bars, every repeat unrolled and restarting after
the last bar (one pass per chorus); each bar a whole number of beats (a
grouping's length, the numerator over 4, twice it over 2, a third of it over
8 when divisible by 3; any other bar is refused); beat-synchronous dynamic
programming over (played bar, beat), a bar one beat shorter or longer at a
cost; free start and end, unplaced beats at a fixed cost; a beat's cost the
pitch-class distance of the chart chord and the machine chord at its middle,
a bar's a penalty when it does not start on a machine downbeat; all twelve
transpositions. The best is kept when its mean cost per placed beat is at
most 0.35, it places at least half a pass, and the second transposition
costs at least 0.05 a placed beat more; otherwise the command proposes
nothing and exits 3 with `status` `nothing_proposed`, `code`
`low_confidence`, the reason and the numbers.

One derivation run (`used`: the mix, its stream, the untimed meter, form
and sequence, the machine's meter and chords) proposes:

- a timed `meter_layers` version 2 pinning the untimed claim in `meter` and
  the machine's two claims in `derived_from`: a `written` layer, a bar per
  placed bar `placed` from its untimed bar, with the machine's beats when
  the bar kept its count;
- a `chord_stacks` version 2 pinning the `sequence` (and `derived_from` as
  above): a span per chart chord played, `entry` its sequence entry, every
  end `held` ("until the next chart chord"); under a transposition the
  readings are moved and lose their `text` and voicing, and a text-only
  reading is dropped;
- with a form, a `form_spans` version 1 pinning it: a span per played
  section.

Each states `alignment.method`; World's checks run before Door sees them.
The answer adds `transposition`, `placed_bars`, `placed_beats`, `passes`,
`mean_cost` and `margin`. A rerun on the same inputs is `unchanged`.

## `enrich align-notes`

```sh
enrich/enrich.py align-notes --archive <dir> --artifact <object id> --document <object id> [--stream <claim id>]
                 [--beats <claim id>] [--arrangement] [--report] [--staging <annex>] [--dry-run]
```

Places a MIDI or Guitar Pro document's notes on a recording
([ADR 0141](../../docs/decisions/0141-grooves.md) section 1). It reads what the
archive already holds about the mix's stream: one machine beat claim, every
machine chord claim and every machine notes claim. It runs no model and needs
no feature bank. The method and its limits are at the head of
`note_placement.py`; its choices are in `PARAMETERS`, which the run's
parameters Artifact holds.

It proposes one timed `meter_layers` claim, the bars it placed, and one
`notes` version 2 claim for each part of each placed stretch. An archive
below specification 0.0.14 has no `notes` version 2, and the command is
refused there. `--report` places the document and prints the answer without
proposing. In the answer, `parts` says for each part how many of its notes the
machine also heard, in place (`heard`) and at most when moved (`heard_moved`).
A part the recording does not have, or one the file has wrong, is placed with
the others: those two numbers are what tells them apart. A file cannot say it
is one instrument covering the whole band, so the operator does, with
`--arrangement`.

Exit 3 with `code` `low_confidence` means the file was not placed, and why.

Tried on 25 December 2026 on 23 private files with a recording: 19 placed and
4 refused, each of the 19 in the key a trial with audio measurements had also found.
Most bars fell within 0.35 seconds of the trial's place in 17; in one the two
readings of a repeating song differ by whole rounds, and in one a third of the
bars do. The limits were chosen on these same files.

## `enrich align-lyrics`

```sh
enrich/enrich.py align-lyrics --archive <dir> --artifact <mix> --document <lyric document> [--scheme text|lrc]
                 [--notes <vocal notes claim>] [--stem stems/vocals] [--bank <root>] [--config <file>]
                 --program align-python=<interpreter> --program align-weights=<directory>
                 [--timeout <seconds>] [--staging <annex>] [--dry-run]
```

Forces a lyric document onto a recording's vocal stem and proposes one
`timed_lyrics` claim under one run ([ADR 0085](../../docs/decisions/0085-documents-lyrics-rights.md),
amended 2026-10-19; how the aligner is run is its amendment of 2026-11-27).
The stem is the bank's `stems/vocals` of the mix (whole
recording only): separate it first. The aligner is
[`aligners/align-wav2vec2`](../aligners/align-wav2vec2/align_wav2vec2.py), an
`archive-extractor/1` manifest kept outside the catalog so `run all` never
runs it; it runs under the operator's `align-python` (torch 2.14.1+cpu,
torchaudio 2.11.0, pyphen, numpy) with `align-weights` naming the directory
that holds `wav2vec2_fairseq_base_ls960_asr_ls960.pth` (MIT; pinned by
digest, never shipped). Its request is an extractor request with
`document`: the document's words by line, as World counts them, in a
scratch file removed when it exits. Every setting is the manifest's,
including its threads (2): another count gives other floats.

The claim pins the document, the mix, its stream, and the notes claim when
a syllable is carried by it (`--notes`: a notes claim about the same mix
revision whose `part` is the stem's output, `vocals` for `stems/vocals`;
a bass line or the mix's notes is refused); `alignment.method` is `forced
alignment`, and every line, word, and syllable carries the aligner's mean
letter probability. A note carries the syllable sounding at its onset (from
0.1 s before its start to 0.1 s before the next syllable's in its voice, at
most 3 s): the next syllable in its line, or for a line's last, the first of
the next line that starts at or after its line ends, so a line that overlaps
it (another voice) never shortens its windows. A syllable that placing
empties is dropped alone. The run's parameters name the aligner's code
digest, so an edited aligner makes a new run rather than `unchanged`. Below
a mean letter probability of 0.10 the command answers `nothing_proposed`,
`code` `low_confidence`; a bank without the stem answers
`nothing_proposed`, `code` `missing`. `--dry-run` runs the aligner and
checks the claim with World's rules, then proposes nothing: it costs the
alignment. The answer gives the counts of lines, words, syllables, carried
syllables and melismas, and the aligner's seconds. Tests:
`enrich/test_lyrics_align.py` (suite `enrich`), with a stand-in aligner.
