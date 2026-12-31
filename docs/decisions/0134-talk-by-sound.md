# ADR 0134: Where people talk is suggested by the sound, and never claimed

Status: accepted (operator, by merging, 2026-12-23); built with this record,
as a regenerable feature. It changes nothing until the operator configures the
model and lists the extractor. Amended by
[0146](0146-no-notes-where-people-talk.md) (vocal notes are not proposed where
it hears talk).

A reviewer wants to know which parts of a rehearsal are talk. Two things say
so today. The span detector calls quiet, unpitched spans talk
([ADR 0091](0091-talk-needs-level.md)). A review client can also look for many
words where nobody plays, from the transcript
([ADR 0104](0104-transcription-and-speakers.md)). Neither hears talk that is
too quiet or far away for the transcriber to write down.

vibe-embed, a small model that places audio and text in one space, was
compared with both on 15 rehearsal recordings (14 hours) that chose none of
its settings. Playing is accepted takes. Talk is either what the operator had
marked, on one recording, or clear speech in the transcripts, which favours
the words. Each recording counts equally.

| Suggests talk by | Playing wrongly called talk | Marked talk found | Transcribed talk found |
|---|---|---|---|
| The span detector | 3% | 1% | 21% |
| Words and loudness | 7% | 0% | 73% |
| vibe-embed, in runs of half a minute | 7% | 98% | 79% |
| Either of the last two | 9% | 98% | 89% |

## Decision

**The `talk-vibe` extractor** ([ADR 0074](0074-extractor-contract.md)) scores
every ten seconds by how much more it sounds like a band playing than like
people talking. It averages each score with its neighbours', and says talk
where three or more in a row are at or under a fixed cutoff. It writes the
scores as well, so another rule can be tried without the model. It runs in an
interpreter of its own, with the model pinned by digest, on the operator's
machine.

**It is regenerable, and never a claim.** It stays in the feature bank. Nobody
asserts it, nothing cites it, and no span suggestion or match window changes
because of it.

**The relay answers for a recording.** `GET /media/{digest}/talk` gives the
stretches, behind the listening copies' gate. It says when the recording is
not measured, or when nothing is configured, so that a client never takes
silence for "no talk" (INV-24).

**A client may suggest with it, and only suggest.** It wrongly called 15% of
quiet playing talk, so nothing may hide, skip, or cut audio because of it
without a person asking.

## Reasons for the details

- **Its settings are what was measured.** The gain for each two windows and
  the eight windows given to the model at once change its scores a little, so
  they are in the parameters.
- **The sentences are kept as one direction,** 512 numbers in
  `direction.json`, so the 800 MB text half of the model is not needed.
- **In no default.** Which recordings are measured is the operator's to say,
  as for transcripts.

## What is not known

- The marked talk is one recording, and a very quiet one.
- How well it finds talk over loud playing. It found 74% of the louder
  transcribed talk, against 94% of the quieter.
- Edges are whole tens of seconds, so a stretch can hold a few seconds of
  playing at either end.
