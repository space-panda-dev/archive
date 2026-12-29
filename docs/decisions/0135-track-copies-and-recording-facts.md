# ADR 0135: Tracks have small copies, and a recording answers what was measured of it

Status: accepted (operator, by merging, 2026-12-25); built with this record.
Practice renders have small copies too. It changes nothing until the operator
configures the tracks a relay serves.
[ADR 0143](0143-music-is-a-layer-on-top.md) moved where the answers are worked
out.

A practice application wants to offer one instrument of a rehearsal, several,
or another key, and to say who plays when, where a take falls apart, and where
the sound is damaged. [ADR 0089](0089-practice-audio-and-exports.md) serves
the separated tracks and the renders. Two things are missing.

- **A track is large.** The four tracks of a 93-minute evening are 100 to
  250 MB each, 641 MB together, against 69 MB for the recording's small
  listening copy.
- **The measures are out of reach.** The feature bank holds each stem's
  levels, the `structure` spans and the `quality` spans. The relay serves
  only audio files from it, and none of these is a claim World could answer.

## Decision

**A separated track has a small copy**, made exactly as the small listening
copy is ([ADR 0130](0130-small-listening-copies.md)): AAC-LC at 96 kb/s in
fragmented MP4, starting where the recording does. It is derived media under
[ADR 0069](0069-derived-media.md)'s rules: regenerable, never admitted, in
the recording's own directory, filed by the bank entry's key, so a track
separated another way has another copy.

**`enrich/track_copies.py` makes them; the relay never does.**
[ADR 0129](0129-derived-media-for-every-recording.md) decided that the relay
does not derive on request. The command copies the current whole `stems` and
`stems-6s` entries, separates nothing, and writes nothing on a rerun.

**A practice render's copy is made with the render.** The relay already
renders on request (ADR 0089), and the copy is ready before the render is said
to be, so a client is told of both at once. When it cannot be made, the render
is served without it.

**The answers name a copy only where it exists.** A feature in the bank
listing, and a ready practice answer, carry `listen`, the copy's route on the
relay. Both routes stand behind the gate of what they copy.

**`GET /media/{digest}/facts` answers three measures**, behind the listening
copies' gate: `levels` (each instrument's mean power in every half second, in
whole dBFS, from `stems-6s` where it is made and otherwise `stems`),
`structure` (tuning up, count-ins, false starts, endings, loops) and `quality`
(clipping, dropouts, hum, over all channels). It reads whole entries under the
operator's enrichment policy, runs nothing, files no request, and asserts
nothing. Nobody may cite it; a client may point at a moment with it.

**Not measured is null, at every depth** (INV-24). A measure not made is
null, and so is a list inside one that was never looked for: `structure` looks
for tuning, count-ins and false starts only where a recording has a noise
floor, and `quality` for hum only in 20 seconds or more. An empty list always
means that it looked and found nothing.

**An extractor can be served and never asked for.** With a scheduler, the
listing asks for every served feature that is not made
([ADR 0112](0112-bulk-import-at-scale.md)). `practice_by_hand` names the
extractors it must not ask for, because a person chooses the recordings they
run on. Without it, serving `stems-6s` would queue a second separation of
every recording anyone opens.

## Consequences

- The copies of four tracks take about 170 MB an hour of audio. The operator
  runs the command after new recordings are separated; until then a client
  plays the FLAC.
- A render is ready later by the time its copy takes to encode.
- A key change is slow. On four idle cores the renderer took 35 s for five
  minutes of two tracks with a key change and 4 s without, and the copy 4 s,
  so a 93-minute evening would take about 12 minutes, or under 3 without one.
  It renders one at a time. The operator's machine is not measured.
  A relay that restarts forgets the renders it was making, and a client that
  asks again starts them again.

## Alternatives considered

- **Copies made by the relay when a listing is read.** ADR 0129 rejected this
  for listening copies, and the same reasons hold.
- **The copy as the only practice render.** ADR 0089 fixes a render as FLAC,
  and a client without AAC in fragmented MP4 needs something to play.
- **The measures as claims in World.** They are regenerable readings nobody
  asserts; claims would bury evidence under them (ADR 0073).
- **Serving any bank series by name.** It would make every extractor's layout
  an interface. This route answers one question in one shape.
