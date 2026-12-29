# ADR 0138: The key of a take is read from its saved chords, and may be too close to call

Status: accepted (operator, by merging, 2026-12-25); built with this record;
amended by [ADR 0140](0140-a-persons-key-for-a-song.md) (the reader measures
against a key it is given). It needs no new measurement: it reads what
`chords-jiang` and `structure` already saved, for the stretches a client
names, and is never claimed. [ADR 0143](0143-music-is-a-layer-on-top.md) moved
it to `music/`.

The operator found the chords good and the key wrong: minor songs carried the
name of their relative major. `tonal` ([ADR 0074](0074-extractor-contract.md))
names a note collection, such as "F major scale", and since version 6 no
tonic, because a collection's notes do not say which of them is home. Its key
regions say only that ([ADR 0080](0080-key-and-tuning.md)), and an application
that prints the label without "scale" names a key nobody found. A song in C
that uses B flat was shown as F major.

Chords do say which note is home: the chord the music rests on, starts a
section on, and arrives at. A trial scored rules a musician would use on songs
whose key was known from charts, from Hooktheory, or from the operator. No
label was checked by ear. Each song was scored with settings chosen without it:

| | collection's name, as shown today | these rules |
|---|---|---|
| 24 studio songs, tonic and major or minor | 6 | 14 |
| 7 takes of two of the operator's songs, the same | 0 | 6 |
| 54 takes of 19 covers, major or minor only | 36 | 48 |

With the settings below, chosen on all of them, 16, 7, and 48. The rule for a
dominant seventh that is home was added after one of the operator's songs
failed, so that row is the least independent. All six covers missed are one
song. The operator confirms it is minor, so they are errors: its chords sit
as easily in the relative major, and no general rule tried put it right
without spoiling others.

## Decision

**`POST /media/{digest}/key` reads each stretch it is given**, up to 200, in
seconds from the recording's start, and answers in the order asked. For each:

- `key`, the key the stretch is in for the longest, read and measured only
  where it is (until 2026-12-26 the one that fit the whole stretch best, which
  could be a key between two others that no part was in);
- `regions`, the parts of it that keep one key: more than one says the key
  changes, and where;
- `sections`, the degrees heard in each saved section against its region's
  key, such as a 7th that turns flat in the chorus.

It stands behind the listening copies' gate, reads whole entries under the
operator's enrichment policy, runs no extractor, files no request, and asserts
nothing. Nobody may cite it. The client names the stretches, for the reason
[ADR 0136](0136-swing-from-saved-beats.md) gives.

**Too close to call is an answer.** Where the best key leads the next by too
little, `reading` is `close` and `keys` holds both, the likelier first. It is
not null, which says there were too few chords to read (INV-24), and a client
shows both keys or neither. At this limit the trial's `clear` answers were
right for 59 of 66 songs and takes, and `close` ones held the right key among
their two for 14 of 18.

**The key is a tonic and a major or minor 3rd; the mode is measured after.**
`degrees` gives, for the 2nd, 3rd, 4th, 6th, and 7th above the tonic, how much
of the time the higher version sounds out of both. `mode` is named only where
every degree that would decide it is heard one way.

**A change of key has to pay for itself**, so that a borrowed chord or a
short turn elsewhere is not one. None of the 54 cover takes was read as
changing key. The price misses quick climbs: a chorus that rises a half step
every twenty seconds is read only in part.

## Consequences

- The `key_regions` claims stay as they are. They say which notes, and this
  says which is home; a client should stop showing the claim's label as a key.
- It is as good as its chords. A chord read wrongly for most of a song gives a
  wrong key, and `clear` does not promise a right one.
- Pitch classes are answered, C = 0; spelling them is the client's
  ([ADR 0080](0080-key-and-tuning.md)).
- 85 takes were read in about a second, so nothing is cached.
- The rules are fixed in `music/home_key.py`; changing them changes an answer
  nobody keeps.

## Alternatives considered

- **A tonic from `tonal` again.** It was removed because the bass and the
  profile did not rank tonics reliably.
- **A model trained for keys.** One key a song is what most give, and none
  says why. Not tried.
- **The melody.** Asked for, and tried on the vocal notes the bank holds: it
  changed the key of one take of 85. About a quarter of the recordings have
  almost no vocal notes. Left out until it helps.
- **A claim in World.** It is a regenerable reading nobody asserts
  ([ADR 0073](0073-feature-bank.md)). Correcting a key by hand is a claim a
  person makes, and ADR 0080 already holds it.
