# 0145. A claim that does not add up is shown, with what is wrong

Status: proposed (the operator chose this on 2026-12-26; merging this accepts
it). It amends ADRs [0142](0142-one-unreadable-claim.md) and
[0144](0144-door-does-not-judge-music.md).

Since ADR 0144 Door keeps a claim whatever its music. World still set aside,
whole, a claim that broke a musical rule. One bar grouped 3+2 in a bar of four
hid every bar of the song. The operator's rule is that nothing is left out for
a musical reason, so that was refusing it again, only later.

## Decision

**World shows such a claim as written.** It keeps its graph, every view reads
it, and it counts as read. Its record says what does not add up, in
`arch:caveats` (projection 6, revision 14): a list of `{rule, at, says,
withholds?}`. A *caveat* is one musical rule a claim breaks. It is World's own
finding, computed again at each projection, and never a claim or a judgment.

**World leaves blank only what it cannot work out,** and `withholds` names it:

| the claim | what is shown | what is left blank |
|---|---|---|
| chord tones or a voicing that disagree, a spelling that sounds other notes | the chord or key; World names it from its tones | nothing |
| a grouping or beats that do not fill the bar, things listed out of written order, a regrouping whose pulse stays, a placed bar unlike its written one | as written | nothing; a view that needs beats divides that bar evenly |
| endings or jumps that cannot be followed, or a jump in words World does not know | the sections, repeats, and jumps | `played_order` |
| a modulation that joins no two adjacent bars | the bars and the link | `tempo_change` |
| a chord at or past the end of its bar, or not after the one before | the chord, in its bar | `chord_position` |
| a tune longer than its bars | the notes | `bar_placement` |
| passes the form's repeats do not have | the words, or the span | `passes` |
| words that share or cross notes, or are on no note | the words | `word_placement` |

The last three include checks D-19 already left to World. World never supplies
a guess for what it leaves blank. A view asked for a played order it cannot
give refuses and says why, as it did for a jump in unknown words.

**A named view gives `caveats` beside its answer,** by claim revision, for
each claim the request or answer names and each claim those pin. A fault in a
pinned claim is that claim's caveat only.

**One check, run two ways** (`world/caveats.py`). By default a broken musical
rule raises, so a tool's own check before it proposes is as strict as before.
World's projection keeps it as a caveat and goes on.

**What is still set aside** (ADR 0142): a claim whose form is wrong, and a
claim that points at something a claim it pins does not hold: a form section, a
sequence entry, or, for timed lyrics and melody spans, a note.
(Notes version 2, grooves, and lead sheets were here until the amendment below.)

This needs no specification release. D-24 and D-25 say a reader must not serve
a claim that breaks a reader rule *as what it says*. World serves it as what
was written, with the rule it breaks.

## Amendment of 2026-12-26: parts, grooves, and lead sheets

Projection revision 15 gives the same treatment to `notes` version 2, `groove`,
and `lead_sheet` version 2:

| the claim | what is shown | what is left blank |
|---|---|---|
| a track World does not know, or a bass stem's part that does not say bass | the part, under the track its other fields say, else `other` | nothing |
| an arrangement of no document, a part read from two sources, a loudness outside 1 to 127, marks World does not know | as written; an arrangement is still not what the instrument plays | nothing |
| a pitch out of range, or a note that does not say whether it has one | the note's rhythm | `pitch` |
| cents with nothing to count from, a confidence with no scale, strings or a capo no document states | the notes | `cents`, `confidence`, `strings` |
| a place in a document that is not pinned | the notes, as long as they sound | `written_place` |
| a groove whose bars the meter does not have or time | the claim | `figure` |
| a groove its notes claim did not read | the claim | `figure` |
| a groove that follows a note by an unknown rule | the figure | `line` |
| a groove longer than 32 bars, or stating another sample rate | the figure | nothing |
| a lead sheet whose tune is a sketch | the sheet and the sketch | nothing |
| a lead sheet whose timed words are carried by notes it does not show | the sheet and the words | `word_placement` |

The `grooves` view reads such a part with what is withheld taken out. A chosen
groove with no `figure` is named in `groove_claims_left_out`, and the view's own
rule answers in its place.

**What cannot be shown in part.** The other rules of a lead sheet, and every
rule of a judgment, are form: who asserts it, what it pins, what part of a claim
it judges. Door checks them all, so an archive Door wrote breaks none. Version 1
of notes is the same, and stays strict. Text that is no decimal, given as
`cents` or a confidence, stays in the claim's payload and gets no number in its
graph.

## Consequences

- The next refresh is one full rebuild. A claim set aside for one of these
  rules is shown after it, and nothing has to be saved again.
- A reader that ignores `arch:caveats` shows such a claim with no warning. It
  must read them before it relies on a played order, a tempo change, or a
  placement.
- The rule names are part of what World serves: a name keeps its meaning, and
  a new rule is an addition.
- A link to a layer, bar or section the claim does not have gets no edge.

## Alternatives considered

- **Write the caveat as a judgment.** It would be a permanent record of what
  this version of World happened to think.
- **Repair the claim for display.** World would be correcting what a person
  said, and hiding that it did.
- **Drop only the broken bar or repeat.** The gap would look like the claim's.
