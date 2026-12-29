# ADR 0140: A person's key for a song is a claim, and the key reader measures against it

Status: accepted (operator, 2026-12-25). Parts 2 and 3 were built with this
record; part 1 is specification 0.0.13. It amends ADRs
[0080](0080-key-and-tuning.md) and [0138](0138-key-from-saved-chords.md). The
claim may name only the key's tonic and 3rd.

The key reader (ADR 0138) says where a take is at home, and is sometimes
wrong. All six covers it missed on the trial are takes of one song, which the
operator has since confirmed is minor. No general rule fixed it without
breaking other songs, so a person has to be able to say so.

Review and Songbook have built that for themselves
([songbook PR 45](https://github.com/space-panda-dev/songbook/pull/45)). There
a key set by hand stays on one device, in one application. Where the person's
key is not one the reader offered, the application has no measurements for it,
so it loses the mode and which notes come and go. And the application, not
Archive, decides from the numbers which sections play another 7th. The
operator wants what is true of the music to live here, once.

Archive has most of what this needs. ADR 0080's `key_sequence` states a
Work's key with no recording. But its key form requires the notes the music
draws on, and a mode named `minor` must come with one of the three minor
collections. A person who says "home is B, and it is minor" has said neither.
Filling in natural minor would be false for a song in B dorian; giving the
three notes of the chord would say the song uses only those.

## Decision

### 1. A key may be named by its tonic and 3rd alone

**`archive.claim/key_sequence` version 2 adds one form of key reading**:
`tonic`, a pitch class, and `third`, `major` or `minor`, both required. With
them it may carry only what every form may: `text`, and a `weight` under the
claim's `weight_scale`. It has no `collection`, `mode`, or `spelling`, and
says nothing about them. A person who does know the mode uses the key form,
which names the notes. All else is version 1's; its `corrects` may pin either
version. Version 1 stays valid and is never rewritten.

**A key for the whole song** is such a claim: it pins the `work`, has one
region and no anchor, and pins no `document` and no `run`. It is asserted by
the person who said it, through Door, like any other claim. Changing it
supersedes their own revision. "Use what was heard" is their `withdrawn`
judgment of it ([ADR 0048](0048-review-app-write-contracts.md)); it erases
nothing.

**It holds for every take linked to that Work, and is shown ahead of what was
heard.** That order is a reader's choice for display, not a rank of belief
(INV-8), and both stay readable. An application shows a person their own key
for a song; what it shows of someone else's is not decided here.

**A stretch that is no song's yet has nowhere to put a key.** It gets one when
it is linked to a Work.

### 2. The key route measures against a key the client names

A span of `POST /media/{digest}/key` may carry `given`:
`{"tonic": 0 to 11, "minor": true or false}`. Its answer then has, beside the
same `key`, `regions`, and `sections` as without it, a `given` of:

- `key`, that key with the `mode` and `degrees` measured against its tonic;
- `sections`, the same for each saved section of the span.

What was heard does not change because someone disagreed with it. The client
reads the person's claim from World and names it; the relay does not look it
up, for the reason [ADR 0136](0136-swing-from-saved-beats.md) gives: it has no
rule for which takes are current, or which song a stretch is.

### 3. The reader says which version of a degree is used, and where that differs

Every key in the answer gains `sides`: for each degree `low`, `high`, `both`,
or null where too little is heard. `both` is the range in which ADR
0138 names no mode, so one pair of limits decides both. The shares stay.

Each section's key gains `differs`: the degrees whose side there is not the
one most of its region plays, by time. It is empty where the region has no
one side to differ from. A section is compared within its own region, so a
change of key is not also reported as a change of 7th. With `given`, the whole
span is the region.

The answer covers all five measured degrees. Which to show, and in what words,
is the client's; today both show the 7th.

A key's change is already paid for (ADR 0138), so a client draws `regions` as
they are and needs no rule of its own for joining or dropping them.

## What leaves the applications

Songbook PR 45 waits for this. The applications then ask, name, and draw:

| Leaves | Replaced by |
|---|---|
| keys set by hand and kept on the device | the claim, read from World |
| measuring a person's key against what was heard | `given` in the answer |
| the 0.3 and 0.7 limits, which sections differ, and joining or dropping short regions | `sides`, `differs`, and `regions` |

Names, note spelling, words such as "C comes in", colours, layout, asking in
batches, and keeping answers for use offline stay there.

## Order of work

1. Parts 2 and 3, with this record: they need no new contract, change no
   record, and only add fields to an answer.
2. Part 1: a specification release with the contract, Door's checks, and
   World's; the vocabulary's entry for a key reading; and version 2 beside
   version 1 in Door's and World's lists. A lead sheet still pins version 1
   only, because that is part of its own contract.
3. Review saves the claim through Door, as it does a title. Songbook reads it.
   Songbook has no way to write to an archive yet, and this does not add one.

Until an archive is upgraded to 0.0.13, its Door refuses version 2, and no client may put a key
in `text` instead to get past it.

## Consequences

- A key set right once is right in both applications and on every device.
- `differs` agrees with the rule PR 45 has for the 7th on all 102 trial takes
  that keep one clear key. Given B minor, the reader measures five full takes
  of the missed cover as B dorian; what it hears unasked is unchanged.
- The limits live in one place. Changing them changes every client.
- A song played in another key on another night is not covered: a Work's key
  is the song's. `key_regions` states one recording's key, and gets the new
  form when a person needs it.
- The reader still learns nothing from corrections. They would make a good
  test set, which is not decided here.

## Alternatives considered

- **Leave it in the applications.** Each device would hold its own truth, and
  the next client would write the same rules again.
- **Version 1 with the notes filled in.** It asserts notes nobody named.
- **Version 1's `text`.** ADR 0080 keeps it for words nobody interpreted, so
  no program may read a key out of it.
- **Let the person pick a full mode instead.** Version 1 could hold that
  today. But it asks a harder question than the one they can answer, and the
  reader measures the mode anyway once it knows the home.
- **The relay applies the correction itself.** The answer would stop saying
  what was heard, and the relay would have to decide which song a stretch is.
- **A preference in the applications' settings, synced.** Two people can
  disagree about a key, and a claim keeps both with who said it (INV-7).
