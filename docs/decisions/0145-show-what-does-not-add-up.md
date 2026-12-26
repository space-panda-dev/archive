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
claim of a contract whose rules have not been given this treatment. Those are
notes version 2 and grooves, whose musical rules D-24 lists, and judgments and
lead sheets.

This needs no specification release. D-24 and D-25 say a reader must not serve
a claim that breaks a reader rule *as what it says*. World serves it as what
was written, with the rule it breaks.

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
