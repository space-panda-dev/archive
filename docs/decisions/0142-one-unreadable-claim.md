# 0142. One claim World cannot read does not stop World

Status: accepted (operator, by merging, 2026-12-26); the operator chose the
direction the same day; built with this record; amended by
[0145](0145-show-what-does-not-add-up.md) (a claim that only breaks a musical
rule is shown, not set aside). World says what it set aside. It amends ADRs
[0055](0055-incremental-world-refresh.md) and
[0059](0059-world-read-contract.md).

World re-checks every claim before it projects it, and until now a claim that
failed failed the whole projection. Door does not make all of the same
checks: D-19 leaves some to World, such as whether a sung syllable is on a
note or on a rest. So Door can admit a claim that World refuses.

That was tried on the fixture archive. Door admitted an underlay with a
syllable on a rest. Every refresh after it failed, and so did a rebuild from
nothing, while World kept serving the snapshot from before it. Nothing saved
later could be seen. Records are permanent (INV-1), so no later save repairs
it; only new code does.

The operator has also decided that Door is not to judge music. The more Door
admits, the more often World meets a claim it cannot make sense of.

## Decision

**World sets such a claim aside and goes on.** When a claim's own module
cannot read it, World:

- keeps its record, with its payload and references, in the records graph;
- writes no graph for it, not even a part of one;
- states why on the record, with `arch:unread` (projection 6, revision 11).

**Only readings of music may be set aside**, with contributions, and what a
person says about a reading: a judgment or a mark. `SET_ASIDE` in
`world/contract_graphs.py` names their contracts. Leaving one of these out
hides a reading. It never changes who may read or publish anything.

**Everything else still fails the projection.** That covers sensitivity,
rights, work origin, sharing consent, publication, sessions, and catalogue
claims. World leaving out a limit could widen exposure (INV-21). A pin World
does not hold, and an agent or target its contract forbids, also still fail:
Door checks both, so either means the export is not what Door admitted. A new
contract fails until someone adds it to the list.

**Every answer that could mislead says so** (INV-24). Each of these states
`unread`, a count, and leaves it out when there are none:

- a named view, counting only claims its caller may read;
- `GET /health`, whose `healthy` stays true;
- the relay's answer to a save, and `world refresh`.

`GET /metrics` always has `archive_unread_claims`. A view of music does not
see an unread claim. `standing`, `reach`, `readable_set` and `may_publish` do
see it, because a record missing from those could widen exposure.

## Consequences

- The first refresh after this is deployed is a full rebuild, once.
- An archive that already holds such a claim recovers on that refresh.
- When a later World can read the claim, it raises the projection's revision,
  and the rebuild projects it. Nothing has to be saved again.
- An unread claim that supersedes another still supersedes it. World shows
  neither, and says one is unread. It does not present the older one as what
  the person last said.
- A SPARQL answer cannot carry the count. A client that must know asks for
  records with `arch:unread`.
- A refresh still equals a rebuild (ADR 0055): whether a claim is set aside
  depends only on it and the records it pins.

## Alternatives considered

- **Make Door refuse what World refuses.** It puts more music into Door, and
  does nothing for a claim already admitted.
- **Set aside any claim World cannot read.** A skipped limit or consent could
  let someone read what they may not.
- **Project the parts that can be read.** Half a reading looks like a whole
  one.
- **Leave out the record as well.** Its history and its pins would then not
  resolve, and nothing would say it exists.
