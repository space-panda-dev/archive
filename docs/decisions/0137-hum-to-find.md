# ADR 0137: A hum finds where a line was sung or played, and is not kept

Status: accepted (operator, by merging, 2026-12-25); built with this record,
from the saved pitch lines. [ADR 0143](0143-music-is-a-layer-on-top.md) moved
it to `music/`.

A musician remembers a riff or a chorus by its sound, not by the night it was
played. The feature bank already holds a pitch line for the voice and the bass
of each recording, made for the notes a chart is drawn from. The same lines
can be searched by humming.

## Decision

**`POST /hum` takes a few seconds of humming and answers the closest places**,
each a recording by its content digest, the part that matched, its start and
end, and a distance. The hum's pitch is read in the relay, and compared with
the saved lines by subsequence dynamic time warping, in every key and octave
and at half to twice the tempo ([`enrich/hum.py`](../../enrich/hum.py)).

**A hum is a question, not evidence.** It is searched in memory and forgotten:
never written, logged, admitted, or claimed. The answer is regenerable and
asserts nothing about the recording.

**The answer says where it did not look.** A recording with no saved line
counts as asked and not as searched, so nobody takes silence for "never
played" (INV-24).

**It runs no model and asks for none.** It reads what the backfill made. A
recording becomes findable when its lines are measured.

**Operator only.** A search over everything would tell a member of the circle
about recordings not disclosed to them ([ADR 0088](0088-bandmates.md)).

## Reasons for the details

- **Raw samples, not a file.** A browser records in its own format and can
  decode and resample it itself. The relay then runs no decoder on bytes a
  caller sent.
- **The distance is no probability.** It orders the places of one hum. A
  longer hum lies further from its own song than a short one does from
  anything, so no fixed value means a match.
- **One search at a time, over lines held in memory.** On the laptop,
  with two threads, a search over about fourteen hours of singing and bass
  takes two to eight seconds: longer for a longer hum, and as more is saved.

## What is not known

- How often it is right. It was tried with a few hums by one person: whole
  hums of ten seconds or more found their songs once those recordings had
  pitch lines, and pieces of two to five seconds often did not.
- Guitars and keys have no saved line in most recordings, so a riff played
  only there is not found.
- The scan reads every line, so its time grows with the collection. Thousands
  of hours need an index first.
