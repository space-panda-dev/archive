# ADR 0139: A person names a voice, and a name follows only someone who agreed

Status: accepted (operator, by merging, 2026-12-25); not built. It amends
[ADR 0104](0104-transcription-and-speakers.md): a person names a voice in one
recording by hand, the name is offered in others only for someone who agreed,
and confirmations teach it.

The operator wants to name a voice once in a rehearsal, see the name offered
in the others, and have the offers improve as they are corrected.
[ADR 0104](0104-transcription-and-speakers.md) lets only a machine say who is
speaking, and only for people who enrolled. It gives no way to name a voice by
hand, says nothing of what a correction teaches, and leaves open what becomes
of a name when a recording is measured again. None of its voice contracts is
built or in a specification, so this record changes them before their first
version.

Its rule on consent stays, confirmed by the operator on 2026-12-25: a voice is
followed from one recording to another only for a person who agreed through
their own login. The operator may not agree for anyone.

## What was measured

A trial on the operator's own machines, with every pass mark fixed before the
answers existed. No voiceprint was saved.

- **Within one recording,** the operator listened blind and agreed with the
  model on 15 of 16 pairs of clips, the same person or two. The voices came
  out less steadily when a recording was measured again: 82% to 93% of speech
  kept its voice, against a mark of 90% that one recording of four met. Most
  of the loss was speech only one of the two runs heard.
- **Across recordings,** only the operator's own voice was compared, on eight
  nights; on one of them the operator heard none of the voices as their own.

| Nights learned from | Operator found | Someone else called the operator |
|---|---|---|
| 1 | 34 of 42 (81%) | 2 of 133 |
| 2 | 95 of 105 (90%) | 3 of 336 |
| 3 | 132 of 140 (94%) | 0 of 455 |

The counts reuse seven nights and 22 other voices in many combinations, so the
sample is small.

## Decision

**A person may say who is speaking.** An `archive.claim/speaker_spans` claim
is asserted by a machine, with its `run`, or by a person, with none. A
person's claim names one `speaker`, holds that voice's spans, and pins under
`about` the machine claim it was looking at, if there was one. It carries no `consent` and no
`confidence`: it says whom the asserter heard in this recording, as a `note`
already could, and compares no voice with any other. Making one needs
`annotate`.

**Confirming and correcting are the same act.** To confirm an offered name, or
to put another in its place, a person asserts their own claim over that
voice's spans. To refuse an offer without naming anyone, they reject those
spans of the machine's claim (ADR 0081). A person changes their mind by
superseding or withdrawing their own claim.

**What the `speakers` view says of a voice.** Each voice of the recording is:

- `confirmed`, when the active operator's own claim names it, or the named
  person's own claim does;
- `suggested`, when only a machine or another person names it;
- `unnamed` otherwise. Two confirmed names that disagree are shown as a
  conflict, with neither chosen (INV-24).

A client shows a suggestion as a suggestion. "That is not me", from the named
person, sets a name aside, whoever gave it.

**A name stays with the samples, not the number.** Voice numbers mean nothing
outside one claim. When a recording is measured again, a voice takes a
person's name only where, of the speech that both the new measurement and the
named spans hold, at least 80% is that voice's, and no other name claims it.
Otherwise the voice is unnamed, and the view lists the name as unplaced so
that a person can place it. A name never moves silently.

**A person chooses whether confirmations teach.** `voice_consent` gains
`learn`:

- `samples`: learn only from the audio this claim pins;
- `confirmed`: learn also from spans that name this person, where the person
  or the operator asserted them and they are not set aside. No one else's
  naming teaches.

It is the person's own choice, made with their consent, because ADR 0104 has
the person say which audio their voice may be learned from. The proposer pools
these spans in memory with the samples, and its run uses every claim it
learned from. Correcting a name takes its spans out of the next run.

**Offers start at three recordings.** The `speakers` proposer names a person
only when their consent gives it clear speech from at least three recordings,
and only where the similarity passes a cutoff. Both are parameters of the
run. The cutoff starts at 0.65, for the embedding model that was measured;
another model needs its own.

**Withdrawing ends all of it.** After `withdraw`, nothing is learned or
offered. Every name that recognition gave shows as unnamed, as ADR 0104 says,
and so does one that a person only confirmed: their claim pins, under
`about`, a machine's claim naming the same person. A name given by hand with
no such offer rests on no recognition. It stays until the named person or the
operator sets it aside, and the withdrawal screen says so and offers to set
them all aside.

**The view says why there is no voice.** For each recording it answers one of
`ready`, `not_measured`, `no_speech`, `too_quiet`, or `not_separable`, so that
no client takes silence for an answer (INV-24). A span may say how sure the
measurement is of which voice it is, `sure` or `maybe`. The field is left out
until a line between them has been measured.

**What is never served stays unserved:** voiceprints, embeddings, and the
similarity behind an offer.

## What this does not change

- Unknown voices are never followed from one recording to another, even when a
  person has named one by hand. A hand-given name is not consent.
- A machine still never asserts that someone took part in a session.
- No name, voiceprint, or recorded voice belongs in this repository (INV-23).
  Tests use synthetic voices, as ADR 0104 says.

## Consequences

- The operator can name everyone in a rehearsal by hand from the start. Their
  own name can be offered elsewhere once three recordings teach it.
- A bandmate's name is offered elsewhere only after they sign in and agree.
  They need a login for that: today a tailnet one, since the internet way in
  of [ADR 0092](0092-internet-exposure.md) is not built.
- Naming the same bandmate by hand in every rehearsal is the cost of their not
  having agreed.
- Edges and totals are approximate, so nothing may report how long each person
  talked, or cut audio, from these spans alone.

## Alternatives considered

- **The operator records that a bandmate agreed.** Less work for the bandmate.
  The operator chose against it on
  2026-12-25: whether a voice is recognised is its owner's to say.
- **Offer names after one recording.** The trial found the operator 81% of the
  time after one, and its cutoff had to be set differently. Three is what met
  the mark.
- **Every confirmation teaches, whatever the person chose.** The operator
  would then decide which audio a bandmate's voice is learned from.
- **Tie a name to a voice number.** The next measurement could put one
  person's name on another's voice.
- **A new claim contract for names.** Speaker spans already say who speaks
  when; who asserted them is what differs.

## What is not known

- Whether it works for anyone but the operator. No one else's voice was
  compared across recordings.
- How it does on short remarks and on people talking over each other.
- Whether 80% is the right share for carrying a name to a new measurement. It
  is a starting value, to be tested before the carrying is built.
