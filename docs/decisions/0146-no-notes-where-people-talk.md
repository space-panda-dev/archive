# 0146. Vocal notes are not proposed where people are talking

Status: accepted (operator, by merging, 2026-12-29); the operator chose the
direction on 2026-12-27; built with this record. It amends
[ADR 0134](0134-talk-by-sound.md).

Speech has a pitch, and a pitch tracker follows it as it does singing. Once
the trackers could hear quiet recordings, a good part of the new vocal pitch
in rehearsals fell where people were talking, and the note proposers offered
it as a melody.

ADR 0134 let a client only suggest with the talk feature, and said nothing may
hide audio because of it without a person asking. The operator asked for this
use, knowing that some real notes go with it.

## Decision

**A vocal note with at least half its length inside `talk-vibe/talk` is not
proposed**, by `notes` or by `vocal-notes`. The run cites the talk feature it
read, and its settings say how many notes it dropped.

**Only the proposal changes.** The pitch line, the contour and its notes stay
in the feature bank as measured, so hum search ([ADR 0137](0137-hum-to-find.md))
still looks there, and another rule can be tried without the models. No audio
is hidden, no claim already admitted is withdrawn, and the talk stays
unclaimed.

**A recording not measured for talk loses nothing**, and the run says that
the talk was not read, so nobody takes its notes for checked. When the talk is
measured later, the next proposal reads it.

**The bass line is left as it is.** Whether speech reaches its notes has not
been measured.

## What is lost

The talk feature sometimes takes quiet playing for talk, so a softly sung
passage can lose its notes. A person's accepted song is not consulted: a
proposer reads the bank, not the archive's claims.
