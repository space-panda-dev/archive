# ADR 0132: The song bench scores where songs start and end

Status: accepted, 2026-12-22, by merging it; built with this record. The
answers are accepted songs, rough or exact. Amended 2026-12-22 (a trial can be
judged in Review, on a scratch archive).

Finding the songs in a rehearsal is what the operator most wants the machine
to do better, and nothing measures it. [ADR 0066](0066-span-suggestions.md)'s
finder is uncalibrated but for its talk gate, so a new idea can only be judged
by eye.

The songs already accepted are the obvious answers, but they are not equally
good. V2 could cut only on fixed parcels, so its edges are where
a parcel ended, not where the song did. A cut made in Review lands where the
person puts it.

## Decision

**A third bench set, of songs**, beside the note and chord sets and under
their rules: private, outside this repository, every file pinned by digest.
It is made from an `archive export` a person saved, so the bench still opens
no archive.

**An answer is `rough` or `exact`.** A selection whose current revision came
from the V2 migration (a `selection_translation` pins it) is rough; any other
is exact. A rough song says that a song is there, and its edges are never
scored. An exact song's edges are, except where a recorder's rollover made
the edge, or where it is the recording's own start or end: a song that fills
its file was never cut, and a finder that offers the whole file is not precise.

**What counts, worst first,** as the operator ranked it:

1. a song **missed**, or two **joined**, because a person must then cut by
   hand;
2. an **extra** offer, which confuses. It counts only on a recording the
   person says is reviewed from end to end; anywhere else it may be a song
   nobody has marked;
3. a song **split**, how far exact edges are off, and compute, all shown.

Only the first is gated: a rise in missed and joined songs together fails.

**Rehearsals are halved into `tune` and `test`** by a digest of the session,
so all its recordings stay on one side and adding one moves no other.

**An idea is tried from a folder of its own**, as an extractor (ADR 0074)
named on the command line and never registered. Its measurements are kept in
the bench's bank, because a new entry in the live one makes the worker propose
again. It is scored beside today's finder on the same answers.

**A new finder replaces today's only on exact answers**, from several
rehearsals cut in Review. The rough songs are for finding out early that an
idea is bad. An operator may choose one for new recordings before that, with
today's kept as the default ([ADR 0133](0133-one-song-finder-per-recording.md)).

## What it does not say

- **Chords, melodies and notes** have no answers a person checked on these
  recordings, and are not scored here.
- **An edge kept where a suggestion had put it** may be right, or may not have
  been worth moving, and it favours the finder that suggested it. Such edges
  are counted beside the result.
- **The `detector` variant is today's finder with Review's joining rule**,
  without the windows work matching adds, which need the other recordings.
- **Songs nobody accepted** are unknown, not absent.

## Amendment, 2026-12-22: a trial can be judged in Review

Accepted by merging it; built with it.

A score says how many songs a finder misses. It does not say what its offers
are like to work with, and an offer on a stretch nobody has reviewed is only
`unjudged`. For both, a person has to look and listen.

**A trial's songs may be proposed as span suggestions to a scratch archive
(ADR 0061), and to no other.** `enrich suggest` runs the same folder the bench
scores and proposes what it finds through Door; it refuses an archive without
the file `shadow/scratch.py` keeps beside each copy. In a real archive the
claims would stay for good, and as the newest suggestions they would hide
today's finder's (ADR 0066's amendment). `shadow/scratch.py try` does the whole
of it on one copy: suggest, match with the songs already named, refresh World.
Review then shows the trial with no change of its own, beside the real archive.

**The claim says only what the finder says.** Each song is a `music` span and
the rest is left unclassed, not called talk or quiet, so Review draws it as
not checked. Review joins `music` spans that touch, so a song that ends where
the next begins ends one sample early.

Deleting the copy deletes the claims, the staged content and, unless `--bank`
named another, the measurements.
