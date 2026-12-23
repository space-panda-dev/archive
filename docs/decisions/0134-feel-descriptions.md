# ADR 0134: An untitled section says how it feels, in plain words

Status: proposed, 2026-12-22; built with this record. Merging it accepts it
and changes nothing until the operator's configuration names an extractor.

A rehearsal of jams is a page of "Untitled". The operator asked for plain
descriptions there, such as "upbeat Latin groove" or "soulful minor swing",
and for no invented names. They expect to give most sections a name of their
own later.

A trial with CLAP, a model that places audio and text in one space, was
judged by ear. Most descriptions of playing fitted or came close. Near-silent
sections got confident nonsense, which a level check catches. Neither CLAP
nor the words of a transcript told talk from playing dependably.

## Decision

**An extractor measures; a rule chooses the words.** `feel-clap`
(ADR 0074) takes a ten-second window every twenty seconds from the start of a
recording and writes its level and its likeness to each phrase of two fixed
lists, moods and grooves (`archive-feel/1`). `enrich/feel.py` turns the
windows inside any stretch into one mood and one groove, "soulful funk
groove", or "quiet" where most windows are near silence. So a section whose
edges a person has just moved, or split, is described at once and without the
model.

**The words are regenerable, and never a claim.** They live in the feature
bank or are worked out from it. Nobody asserts them, nothing cites them, and
they are never a title. A description that a person wants to keep, they type.

**The relay answers for a stretch.** `POST /media/{digest}/feel` takes spans
in seconds and answers a description for each, behind the listening copies'
gate. It says when the recording is not measured and when nothing is
configured, so a client keeps "Untitled" there.

**The operator's configuration chooses the model.** Its `feel` names the
extractor and gives each phrase's average score on their recordings:

```json
{"feel": {"extractor": "feel-clap",
          "averages": {"mood": {"upbeat": 0.05}, "groove": {"rock": 0.08}}}}
```

with every phrase the extractor scores; the relay refuses to start on any
other set. A phrase is ranked by how far it is above its own average, because
a raw score says mostly how the phrase scores on everything. The averages
come from private recordings, so they stay in the private configuration.
Another model is another extractor that writes `archive-feel/1`, with its
averages; nothing else changes.

## Reasons for the details

- **Whole windows, decoded from the start.** Seeking into a compressed file
  returned clips a few hundredths of a second short. The model pads those with
  silence, and that alone changed the words of some sections.
- **Scores, not embeddings, are kept.** Averaging scores gives the same words
  as averaging the unit embeddings, and a file of scores is small enough to
  read for each question. New phrases need a new version and a new run.
- **Its own interpreter,** as for the other models: Archive never imports
  PyTorch.

## What it does not say

- **It does not say talk,** or that a band is working something out. Such a
  section gets a description as if it were played, or "quiet".
- **It is often close rather than right,** and the first word leads the second
  narrowly. It is a placeholder.
- **It does not compare with the key.** "Minor swing" can stand on a section
  in a major key.
- **It does not mark where the feel changes inside a jam.** Tried on the same
  scores, changes followed loudness more than feel.
