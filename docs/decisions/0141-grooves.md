# 0141. A groove for each part of a section is a view of its notes, and a person may choose the bars

Status: accepted (operator, 2026-12-25, by merging the proposal). The rules of
both contracts and the view are in `world/notes.py` and `world/grooves.py`. Both
contracts are specification 0.0.14: Door checks their form, references and
times, and World alone the musical rules (D-24). Both are member contracts. The importer's
readers and the admission of files are in `documents/transcriptions/`, and
placing their notes is `enrich align-notes`, in `enrich/note_placement.py`.
Songbook's part is not in this repository.

A player reading a chart wants to see the groove once: the short figure an
instrument plays round and round, with every note's place, length and pitch,
over its chords. Which instrument is the player's to choose: the bass today,
the keys or the voice tomorrow. So a section has a groove for each part that
somebody has read. The operator has MIDI and Guitar Pro files of many songs
that hold them. Archive keeps those files as documents and can say nothing of
what is in them.

A trial on 25 December 2026 read 28 files of 20 songs and found:

- **The figure can be read.** The loop of one, two or four bars that a track
  returns to most gave a groove for 13 songs. Three had been
  copied out by hand before; they came out the same, but for one mistake in
  the copying.
- **A file can be placed on its recording.** Matching bass notes, harmony and
  strikes beat by beat, in all twelve transpositions, placed 16 songs,
  one only in part. The recording's downbeats were not used. In 12 of the 16, at least 95% of the
  file's bars started on one.
- **Files are often wrong.** One was written a half step high. Two files of
  one song gave different lines, and the recording bore one of them out twice
  as well as the other.
- **No rule for which instrument carries the groove was found.** It is the
  bass in one song and the clavinet in the next. This record asks for none.
- **A tab is not always the part it names.** Four files are one guitar
  covering the whole band, and say nothing of what a guitar plays on the
  recording.

## Decision

### 1. The notes are `archive.claim/notes`, version 2

[ADR 0086](0086-notes-and-melody.md) already holds a document's track placed
on a recording: the pinned `document`, its `alignment`, and each note's bar,
offset and written length. Version 2 adds what a groove needs and changes
nothing else:

- `track`, optional: which separated track the part is heard in, one of
  `vocals`, `drums`, `bass`, `guitar`, `piano`, `other`. These are the names
  the instrument tracks already have. `part` stays the document's own name.
- `played_by`, optional, 1 to 100 characters: the instrument when it is known
  more exactly, such as "clavinet".
- `arrangement: true`, only with a `document`: the document rewrites the song
  for this instrument. Such a part is never served as what the recording's
  instrument plays.
- A note may leave out `pitch` when it says why: `muted: true` for a muted
  hit, or `pitch_unread: true` where only the rhythm was read.

An importer in `documents/` reads MIDI and Guitar Pro files, plays out
repeats, and proposes each track's notes. A jump (D.S., coda) it cannot
follow ends the import there and is reported. It proposes `track` from the
file's instrument and name, and a person corrects it.

Placing the notes extends `enrich align`
([ADR 0116](0116-ireal-charts.md), section 6), which today reads only chords.
The run records the transposition and the method. A file that does not fit
clearly better in one key than in the others is not placed, and proposes
nothing. Bars that could not be placed stay outside every claim's `range`.

### 2. The grooves are a view, `archive.view/grooves` version 1

**Subject:** one recording's `source` and `stream`, a timed `meter` claim, and
the stretches asked for: a `form_spans` claim's sections, spans the caller
gives, or with neither the whole meter. For each stretch and each `track` it answers one of:

- `read`: a groove for each notes claim of that track, since two hands or two
  guitars are two parts;
- `silent`: a notes claim covers the stretch and has no note in it;
- `not_read`: no notes claim covers it. This says nothing of whether the
  instrument plays.

ADR 0086 already draws that line: inside a claim's `range` a time with no
note is silence, and outside it the claim says nothing. A stretch covered
only in part answers `not_read` for the rest, with its bars.

A groove has:

- `bars`: how long it is. The view takes the loop of one, two or four bars
  with the most in common over its returns. It counts when it returns at least
  once and fills half of the bars the part plays in. Otherwise `loop` is
  false and the groove is the whole stretch, as for most sung lines;
- `notes`: those in more than half of the returns, each with its bar, its
  place and length as written lengths, pitch, spelled name
  ([ADR 0080](0080-key-and-tuning.md)), `muted`, `line`, and `share`, how many
  returns hold it. `name` and `pitch` are absent where the note has none;
- `line`: the one note to follow where several start together, by default the
  highest;
- `feel`: `straight`, `swung eighths`, `swung sixteenths` or `triplets`, from
  where the part's own notes fall, or null;
- `returns`: where each starts and ends, in samples;
- `played_by`, and the notes claim it was read from, with who made it.

- `bar_lengths`: how long each of its bars is, as written lengths. A place
  counts as a return only when its bars are as long, one for one, and no gap
  in the meter parts them. So a figure over a 6/4 and a 3/8 bar can repeat,
  and never lands on bars it does not fit.

The names, for whoever draws it:

```json
{"view": "archive.view/grooves", "version": "1",
 "subject": {"source": PIN, "stream": PIN, "meter": PIN,
             "spans": [{"start_sample": 0, "end_sample": 384000}]},
 "parameters": {"key": {"collection": [0, 2, 3, 5, 7, 8, 10], "tonic": 0}}}

{"sample_rate": 48000, "arrangements_left_out": 0, "rule": "...",
 "stretches": [{"start_sample": 0, "end_sample": 384000, "bars": 4, "tracks": [
   {"track": "bass", "status": "read", "unread": [], "grooves": [
     {"bars": 2, "loop": true, "feel": "straight", "part": "Bass",
      "bar_lengths": [{"count": 1, "unit": 1}, {"count": 1, "unit": 1}],
      "from": "document", "agent": "...", "notes_claim": PIN,
      "returns": [{"bar": 0, "start_sample": 0, "end_sample": 192000}],
      "notes": [{"bar": 0, "at": {"count": 3, "unit": 16}, "duration": {"count": 1, "unit": 8},
                 "share": {"count": 2, "of": 2}, "pitch": 43, "name": "G", "line": true}]}]},
   {"track": "vocals", "status": "silent", "unread": [], "grooves": []}]}]}
```

The first is the request and the second its `answer`, shortened. There is one
stretch for each span, in the order asked, and all six tracks in each. `spans`
gives way to `form_spans`, a pin. `bar` counts from 0, in a note from the
groove's first bar and in a return from the stretch's. The key spells the
names; without one they take the default spelling. `played_by`, `label` and
`groove_claim` are there only when there is something to say.

The chords are not repeated here. The chord views answer them for the samples
of any return.

Two bars are a return when their notes are alike by a stated amount. That
amount, and the grid (sixteenths or eighth triplets), belong to the view's
version. Places are exact fractions, so triplets need no rounding.

**The view reads any notes claim.** Notes a machine hears in a separated
track serve the same way when they are good enough. Where two claims cover
one part, both are answered, a person's first, and neither is merged.

### 3. A person may choose the bars: `archive.claim/groove` version 1

It is needed only where the view chose badly. It is a selection, as
`melody_spans` is, and copies no note. It pins one `source`, one `stream`, one
`notes` claim and one timed `meter` claim, all of the same recording. Its
payload has:

- `start_bar` and `bars`: one place where the figure is played, 1 to 32 bars
  of the pinned meter;
- `select`, optional: `highest` or `lowest`, the note to follow;
- `layer`, optional: which layer of the pinned meter, the first by default;
- `label`, optional.

`start_bar` counts from 0, as an index into that layer.

The view uses it for the stretches where that figure returns. Each part may
have its own, so choosing for the keys changes nothing for the bass. A tool
may propose one, with its run. Both stay (INV-7), and the view prefers the
person's.

### 4. Songbook reads the view

Its `Sheet` gains optional grooves for each section, by track. Which track is
pinned to a chart is the player's choice. It says nothing about the music, so
it is not a claim. A song with no groove looks as it does today.

The notes to solo with are not part of this. They follow from the key and the
mode ([ADR 0138](0138-key-from-saved-chords.md)).

## Consequences

- A groove needs a recording. A song known only from a file has none yet,
  and the operator's first example is one. A Work-level groove would
  need an untimed part, which ADR 0086 has only for the tune.
- The saved meter claims cover too few bars in most studio songs. Placing a
  file must propose the bars it was placed on, as `enrich align` does for a
  chart.
- `documents/` uses only the standard library. MIDI and Guitar Pro 6 to 8 can
  be read that way. Guitar Pro 3 to 5 needs its own reader or a library,
  which [boundaries](../boundaries.md) must then allow.
- Two new contracts need a specification release: `notes` version 2 and
  `groove` version 1. Every reader of notes must then accept a note without a
  pitch. Version 1 claims stay as they are and have no `track`: the view takes
  it from their `stem`, or leaves them under `other`.
- Tried on twelve parts from the trial that have a recording, one section at
  a time, the view found the figure a person had picked, note for note, in
  seven. It is weak where a line keeps varying: a walking or a decorated bass
  comes back as one long line, not as a groove.
- A part has one grid over a stretch. One that mixes straight eighths and
  triplets is written on the grid that fits most of it.
- A silent stretch is only as good as its claim. A machine that missed a quiet
  part says `silent`, so the answer names who read it.
- ADR 0080's spelling follows the key. A chord from outside the key can come
  out oddly spelled, and the notes under it too.
- Correcting a wrong note is a correction of the notes claim. A groove claim
  pins an exact revision, so it is made again to follow it.
- How Songbook remembers the pinned track, and whether that follows a player
  to another device, is left to Songbook.

## Alternatives considered

- **Store the finished figure in the groove claim.** Simpler to serve, and it
  could hold anything. It would copy notes that another claim holds, and a
  correction to one would leave the other wrong.
- **A route in the relay that reads the files, like swing and key**
  ([ADR 0136](0136-swing-from-saved-beats.md),
  [ADR 0138](0138-key-from-saved-chords.md)). Those choose nothing. Here a
  person corrects notes and bars, and that must outlive the relay.
- **One groove for a song, chosen once.** The first draft of this record. A
  player may want the voice or the keys in place of the bass, and a chorus has
  another figure than a verse.
- **A groove claim for every part of every section.** It would ask a person
  for dozens of choices a song before anything shows.
- **A file beside Songbook with the grooves in it.** The quickest to show. It
  would be the only copy of a person's choices, outside the archive.
- **A part of the lead sheet** ([ADR 0084](0084-lead-sheets.md)). A lead sheet
  pins what it shows, so it may pin a groove later. Requiring one first would
  hide the groove of every song that has no lead sheet.
- **Choose the pinned part by rule**, such as the bass or the part that repeats most.
  In one of the trial's files a hi-hat pedal repeats most.
