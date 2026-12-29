# ADR 0133: One setting chooses which finder suggests a new recording's songs

Status: accepted (operator, by merging, 2026-12-22); built with this record.
The finders are the detector and `songs`. The detector stays the default, so
no import changes until the setting is set. It amends ADRs
[0066](0066-span-suggestions.md) and [0132](0132-song-bench.md).

The detector ([ADR 0066](0066-span-suggestions.md)) judges level and pitch
against the whole recording. On the song bench
([ADR 0132](0132-song-bench.md)) it often gives two songs as one span, and a
song sung quietly can come out as talk. A second finder, judged only against
the playing nearby, joins far fewer and misses some of its own. The operator
heard it on a scratch archive and wants it for new rehearsals now, with a way
back.

ADR 0132 lets a new finder replace the detector only on exact answers, which
need rehearsals cut in Review. ADR 0066's amendment lets no second finder
propose to a real archive before that. Both guard against two finders' claims
mixing on one recording. A choice made once per import, by the operator,
mixes nothing.

## Decision

**The finder ships as the extractor `songs`** (ADR 0074), version 1. It cuts
at dips and steps in level against the two minutes before and after, helped by
a change of notes, and offers every stretch of 60 seconds or more.

**One finder suggests for each new recording: `detector` or `songs`.**
`capture import --song-finder` names it, then the environment variable
`ARCHIVE_SONG_FINDER`, then the default, `detector`. `capture send` reads the
variable where the person runs it and passes the choice on. Any other value is
refused before anything is staged. The detector is not replaced: it stays the
default and the way back, and ADR 0132's rule for replacing it stands.

**The claim is ADR 0066's, and says only what the finder says.** Each song is
a `music` span; the rest is unclassed. The run's method is
`archive-enrich/songs`, so every suggestion says which finder made it. Names
are matched to its suggestions as to the detector's (ADR 0072).

**The setting is about imports to come.** Changing it touches no recording
already imported, in either direction, and nothing is backfilled.

**A person can put one recording back.** `enrich detect --finder detector`
proposes the detector's suggestions, and Review shows them because they are
the newest. When that finder ran there before, its rerun writes nothing
(INV-5) and the other's would stay newest; `--make-newest` proposes it again,
unless its suggestions already are the newest. `enrich match-windows` on the
new claim then gives it names. The older claims stay (INV-1), and songs a
person accepted are not touched.

## What it does not say

- **It never says talk or quiet.** Long talk or noodling is offered as a song,
  and a short stretch it leaves out is shown as not checked. The operator
  ranks a missed song worse than an extra offer.
- **A song under a minute is left out**, unless it is all there is.
- **A cut beside a much louder or quieter song can be more than a minute
  early,** and what is left of the song may then be offered by itself. A step is placed where the louder side first outweighs the window,
  not where the level changes. Moving it is a new version, to be scored first.
- **The bench's songs have been used to shape it**, so its score there is no
  longer a fair check. New rehearsals cut in Review are.
- **Name matching's thresholds were fitted on the detector's windows**, and
  have not been measured again on these.
- **The detector's presets** are the detector's: `songs` refuses `show` and
  `studio`.
