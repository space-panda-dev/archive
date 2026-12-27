# 0144. Door checks a claim's form and does not judge its music

Status: accepted (operator, by merging, 2026-12-26); the operator chose the
direction the same day; built with this record (specification 0.0.15); amended
by [0145](0145-show-what-does-not-add-up.md) (World shows a claim that does
not add up instead of setting it aside). Eight rules leave Door, and five
contracts take the asserter's own words. It amends the bundles' rules in ADRs
[0077](0077-chord-stacks-and-meter.md), [0080](0080-key-and-tuning.md),
[0083](0083-form-and-work-meter.md) and [0113](0113-editing-lead-sheets.md),
and follows [0143](0143-music-is-a-layer-on-top.md).

Door had come to know that a minor key has one of three sets of notes, that a
bar's groups add up to its numerator, and which sixteen words may name a part
of a song. When a claim broke one of these, Door refused it, and what the
person or the tool had said was not kept anywhere. The operator's rule is that
nothing is left out because of a musical problem, and that music sits on top.

Door's part is to keep what was said, by whom, and from what. An admitted claim
is permanent, so what it takes in must stay readable, which is a question of
form. Whether it is right about the music is a judgment, and judgments improve.

## Decision

**Eight profile rules become a reader's.** `x-archive-pitch-stacks`,
`-bar-beats`, `-metric-modulations`, `-spellings`, `-written-bars`,
`-form-structure`, `-placed-items`, and `-pass-lists`. Bundles that declare
them never change, so Door keeps their names in one list
(`readerRuleNames`) and does nothing with their values. The code that
evaluated them is gone. An unknown rule is still refused.

**Five contracts get a version without musical limits in its schema**, since a
schema's bytes cannot change: key sequence 3, key regions 2, form 3, form
spans 3, meter layers 4. D-25 lists what each allows.

**These checks stay at Door, because the record would be unreadable without
them:** field names, types and sizes; which contract a reference pins; an
index inside the claim it pins, where a rule says so; ranges that nest; times
that rise and stay inside the stream. A jump or a modulation that names a
section or bar the same claim does not have was only checked by a rule that
leaves, so it is World's to set aside. A pitch class stays 0 to 11 and a MIDI pitch 0 to 127: that
is what the numbers mean, as a sample index is.

**World checks what Door no longer does.** For the new versions it reads any
word or number the bundle allows and shows it. It sets a claim aside only where
nothing can be drawn from it as written: groups that do not add up, endings
that leave a pass without one. A jump in words World does not know is shown,
and World gives no played order rather than a guess.

## Consequences

- A mistake Door used to stop is now saved for good, beside World's reason for
  not reading it. The remedy is a later claim that corrects it. Tools keep
  their own checks before they propose (`enrich/`, `documents/ireal/`), so
  their mistakes are still caught early.
- World must run with [ADR 0142](0142-one-unreadable-claim.md) first.
- Between deploying this Door and upgrading an archive, the archive's own copy
  of the specification states rules this Door does not enforce. World reads
  such a claim the same way before and after.
- A new musical contract names its musical rules in the specification as a
  reader's, and World checks them. The old plan to move World's own checks into
  Door is right for references and times, and wrong for music.

## Left as it is

- **Contributions.** A credit's role is a MusicBrainz name, which World turns
  into an address, so the list is an identifier's form. What the list lacks,
  such as humming, goes in the credit's `text`.
- **Chord, melody, underlay, tuning, lyric, and note contracts.** Without the
  eight rules, what their schemas still limit is mostly form. A limit that
  turns out to refuse something real is a new version.
- **Consent.** Sharing reads who wrote a song. That is about a right, not music.

## Alternatives considered

- **Warn, and admit.** Door would still have to know the music to warn.
- **Move the rules to a second program beside Door.** Something would then
  refuse for musical reasons again, only elsewhere.
- **Enforce them for archives not yet upgraded.** It keeps all of the code to
  refuse what the operator has said should be kept.
