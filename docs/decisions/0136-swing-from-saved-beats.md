# ADR 0136: Whether a take swings is read from its saved beats, for the stretches a client names

Status: accepted (operator, by merging, 2026-12-25); built with this record.
It needs no new measurement: it reads what `rhythm` already saved, and is
never claimed. [ADR 0143](0143-music-is-a-layer-on-top.md) moved it to
`music/`.

A practice application wants to say whether a take swings. A text-and-audio
model guessed grooves poorly, and swing needs no guess. It is where the note
between two beats falls: half way for straight eighths, later the more they
swing, two thirds in a shuffle. The `rhythm` extractor
([ADR 0074](0074-extractor-contract.md)) already holds the beats and the onsets.

A trial read 47 takes of 24 songs. The offbeats of 35 peaked at 0.49 to 0.545
of the beat and those of 12 at 0.62 to 0.675, with nothing between. Both
halves of every take fell on the same side. On the ten takes with a drum kit,
the separated drums' own hits peaked in the matching place. The operator
listened to one swung take and agreed. The thresholds were set on these takes,
so they are not an independent test.

## Decision

**`POST /media/{digest}/swing` reads each stretch it is given**, up to 200,
in seconds from the recording's start, and answers in the order asked:
`offbeat`, where the note between beats falls, and `reading`, `swung`,
`straight`, or null. It stands behind the listening copies' gate, reads the
whole `rhythm` entry under the operator's enrichment policy, runs no
extractor, files no request, and asserts nothing. Nobody may cite it.

**The client names the stretches.** A recording of a rehearsal holds many
songs, and the relay has no rule for which takes are current. So this is a
route of its own and not a fourth measure of `/facts`
([ADR 0135](0135-track-copies-and-recording-facts.md)), which answers for a
whole recording.

**Only a clear answer is given.** `reading` is null where there are too few
beats or onsets, where the offbeats gather in no one place, where the halves
disagree, and where the eighths are straight but the sixteenths look swung.
Of the 47 takes, seven are null: five for their sixteenths, which the trial
could not settle, and two because no place is clear. Null is not `straight`
(INV-24).

## Consequences

- Reading 47 takes took a quarter of a second, so nothing is cached.
- A tracker that counts twice or half as fast reads the same: the beat is read
  at the octave from 80 to 160 BPM. One that counts at another relation, such
  as 3:2, can be wrong.
- Triplets on every third of the beat read as `swung`.
- The thresholds are fixed in `music/swing.py`; changing them changes an
  answer nobody keeps.

## Alternatives considered

- **An extractor.** It would know nothing of takes, and one reading of an
  evening of many songs says nothing about any of them.
- **A claim in World.** It is a regenerable reading nobody asserts (ADR 0073).
- **The swing of the written rhythm** ([ADR 0086](0086-notes-and-melody.md)).
  It measures one melody's notes to choose how to write them; this measures
  everyone's onsets.
- **Half-time and steadiness**, which the trial also measured. A listener did
  not call the half-time example half-time: the drums were only sparser. And
  the saved beats move between related tempos, so without a drum kit a take
  can seem to speed up when it does not.
