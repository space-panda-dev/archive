# 0148. A member is not answered from a World that lacks a restriction

Status: accepted (operator, by merging, 2027-01-02); built with this record;
amends [ADR 0060](0060-relay-interface-and-role.md), by which a query answered
from the earlier snapshot after a failed refresh, and
[ADR 0088](0088-bandmates.md), whose readable set is read from World

Door commits, and then World is refreshed. Between the two, and for as long as
a refresh fails, World answers from the commit before. The relay decided what
a circle member may have from World alone. So when the operator withdrew a
publication and the refresh failed, the member went on hearing the recording,
reading the document and making exports of it until some later refresh worked,
and `/health` said nothing was wrong. The same happened while an admission
made outside the relay waited for a refresh.

A late answer is only old. A late permission discloses what was just
withdrawn, and that cannot be taken back.

## Decision

**A member is answered only when nothing committed since World's snapshot
could narrow what they read.** The relay compares World's snapshot with the
archive's Git HEAD on each member request that depends on access. When they
differ, it reads the records added between the two (`relay/lag.py`). If one
could narrow the readable set, or the comparison cannot be made, the member is
refused with `world_unavailable` (503), as S-32 asks of a fact that cannot be
established. The operator is answered as before.

**These could narrow it:** any transition; a claim of sensitivity, sharing
consent, work origin or band membership; a song link, when the archive holds a
work origin; a new revision of an Entity, or of one of those claims; and a new
revision, or a document source claim, by which an object shown to the circle
comes to pin something withheld from it. Anything else, such as a machine's
reading of a recording, leaves members served.

**The relay catches World up by itself.** A `commit` relay tries again a
minute after a refresh failed, and at once when it refused a member for this
reason. A `dry-run` relay never writes World's store, so its members wait for
whoever refreshes it.

**Health says so.** `world.behind` in `/health` is `records`, `restriction` or
`unknown`, and absent when World is current. It does not change `healthy`:
World is behind for a moment after every commit, and the operator is still
answered.

## Rejected

- **Refusing members whenever World is behind.** A pass of machine proposals
  commits for minutes at a time, and none of it concerns who may read what.
- **Deciding access from the archive instead of World.** It would read every
  record again after each commit, and put a second reading of the circle's
  rules beside World's.
- **Refreshing World before Door answers a commit, and refusing the commit if
  it fails.** World is a view; it must not decide what Door may commit (INV-2).

## Consequences

- After a restriction, members are refused for as long as the refresh takes.
- A rule added to `world/circle.py` or `world/documents.py` that lets another
  kind of claim narrow the readable set must be added to `relay/lag.py` too.
- A relay with a circle needs to run Git on the archive, and refuses to start
  where it cannot.
- What a member has already fetched is not recalled.
