# 0141. A song's groove is a pointer to one part's bars, and a view reads its notes

Status: proposed, 2026-12-25. Nothing here is built. Merging this record
accepts the design; the contract in it still needs a specification release.

A player reading a chart wants to see the groove once: the short figure one
instrument plays round and round, with every note's place, length and pitch,
over its chords. The operator has MIDI and Guitar Pro files of many songs
that hold it. Archive keeps those files as documents and can say nothing of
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
  bass in one song and the clavinet in the next, so it was chosen by hand.

## Decision

### 1. The notes are `archive.claim/notes`, unchanged

[ADR 0086](0086-notes-and-melody.md) already holds a document's track placed
on a recording: the pinned `document`, its `alignment`, and each note's bar,
offset and written length. An importer in `documents/` reads MIDI and Guitar
Pro files, plays out repeats, and proposes the track's notes. A jump (D.S.,
coda) it cannot follow ends the import there and is reported.

Placing it extends `enrich align`
([ADR 0116](0116-ireal-charts.md), section 6), which today reads only chords.
The run records the transposition and the method. A file that does not fit
clearly better in one key than in the others is not placed, and proposes
nothing.

### 2. Which part and which bars: a new claim, `archive.claim/groove` version 1

It is a selection, as `melody_spans` is, and copies no note. It pins one
`source`, one `stream`, one `notes` claim and one timed `meter` claim, all of
the same recording. Its payload has:

- `start_bar` and `bars`: one place where the figure is played, 1 to 8 bars
  of the pinned meter;
- `label`, optional, for a song with more than one, such as "chorus".

A person's claim says what the groove is. A tool may propose one, with its
run. Both stay (INV-7), and a client shows the person's.

### 3. The figure is a view, `archive.view/groove` version 1

**Subject:** a groove claim's exact revision. World finds the returns of the
pinned bars in the part and answers:

- `notes`: those in more than half of the returns, each with its bar, its
  place and length as written lengths, its pitch, and `share`, how many
  returns hold it;
- `returns`: where each starts and ends, in samples, so an application can
  play it and count it;
- `chords`: the chord spans the caller names, folded over the same bars.

Two bars are a return when their notes are alike by a stated amount. That
amount, and the grid (sixteenths or eighth triplets), belong to the view's
version. Places are exact fractions, so triplets need no rounding.

**The view reads any notes claim.** Notes a machine hears in a separated
track serve the same way when they are good enough, and nothing downstream
changes.

### 4. Songbook reads the view

Its `Sheet` gains an optional `groove`: the notes, chords, instrument, number
of bars and returns. A song with none looks as it does today.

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
- A muted hit has no pitch, and `notes` version 1 requires one. Until a later
  version allows it, the import reports each muted hit as left out.
  The operator wants them shown, so this has to be settled before Songbook
  shows a groove that has one.
- Correcting a wrong note is a correction of the notes claim. The groove
  claim pins an exact revision, so it is made again to follow it.

## Alternatives considered

- **Store the finished figure in the groove claim.** Simpler to serve, and it
  could hold a muted hit. It would copy notes that another claim holds, and a
  correction to one would leave the other wrong.
- **A route in the relay that reads the files, like swing and key**
  ([ADR 0136](0136-swing-from-saved-beats.md),
  [ADR 0138](0138-key-from-saved-chords.md)). Those choose nothing. Here a
  person picks the part and the bars, and that must outlive the relay.
- **A file beside Songbook with the grooves in it.** The quickest to show. It
  would be the only copy of a person's choices, outside the archive.
- **A part of the lead sheet** ([ADR 0084](0084-lead-sheets.md)). A lead sheet
  pins what it shows, so it may pin a groove later. Requiring one first would
  hide the groove of every song that has no lead sheet.
- **Choose the part by rule**, such as the bass or the part that repeats most.
  In one of the trial's files a hi-hat pedal repeats most.
