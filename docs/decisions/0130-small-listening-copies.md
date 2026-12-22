# 0130. A small listening copy and a waveform overview, for a slow link

Status: proposed, 2026-12-22; built with this record, because it is mechanism
under [ADR 0069](0069-derived-media.md) and adds to it without changing what
it serves. Merging it accepts it.

The operator asked for the review clients to load quickly over the tailnet,
from another country too, and for smaller audio files. Three costs of ADR
0069's files show on such a link, for a two-hour stereo recording:

- **The listening copy's index is 1.35 MB**, and a browser reads all of it
  before the first sound. MP4 keeps a size for each AAC frame, 47 a second at
  48 kHz, so a lower bit rate alone does not shrink it.
- **The copy is about 170 MB**, whether it is streamed or kept on a phone.
- **The peaks are about 3 MB**, to draw a line a few hundred pixels wide.

## Decision

**Two more kinds of derived media**, under ADR 0069's rules in full:
regenerable, never admitted, made by `enrich/media.py`, served by digest to
the same callers. [ADR 0129](0129-derived-media-for-every-recording.md) covers
them, so its media backfill makes them for recordings that lack them.

**`listen-small` is AAC-LC at 96 kb/s in fragmented MP4**, at most two
channels and 48 kHz. Its fragments are four seconds, and one segment index
(`sidx`) at the start names them all, so a player fetches one fragment to
start or to jump. Its time is the source's, as the listening copy's is.

**`overview` is the peaks at 100 of their pixels each**, about a second, in
the peaks' own format. It is reduced from the peaks file, not decoded again.
For two hours of stereo it is 29 KB.

**`peaks` and `listen` stay as they are**, at the same routes and the same
versions. A client chooses: the small copy to stream or keep on a device, the
listening copy when quality matters more, the overview for a whole recording
and a range of the peaks to place an edge. A client that gets
`media_not_derived`, or whose browser refuses the small copy, uses `listen`.

**A preflight's answer may be remembered for a day** instead of ten minutes.
It grants nothing: the relay checks the caller on every request. Browsers cap
the time lower.

## Measured

Synthetic audio of two hours at 48 kHz, played by Chromium 159 from a local
server that waits 250 ms before each answer and sends 8 Mb/s in all, two runs
each:

| Copy | Size | Read before audio data | First sound | A jump |
|---|---|---|---|---|
| `listen` (192 kb/s) | 171 MB | 1.35 MB | 1.75 to 1.78 s | 0.32 to 0.38 s |
| 96 kb/s, index as `listen`'s | 87 MB | 1.35 MB | 1.73 to 1.75 s | 0.32 to 0.38 s |
| `listen-small` | 87 MB | 23 KB | 0.36 to 0.39 s | 0.36 to 0.40 s |

Fragments of ten seconds made the index 9 KB and jumps up to 0.49 s, with no
earlier first sound.

**Not measured:** Safari, on a phone or elsewhere, and how 96 kb/s sounds on
the operator's own recordings. A client should not make the small copy its
only source until both have been tried.

## Consequences

- A small copy is about 44 MB an hour of audio, so the derived-media root
  grows by about half. A second encode takes about as long as the first.
- After deployment, one run of the media backfill makes both kinds for the
  recordings already admitted. Until then the new routes refuse with
  `media_not_derived`.
- `capture import` makes the overview with the peaks, and the small copies
  after the listening copies; `--defer-listening-copies` leaves both copies.
- The `colour` extractor's `peaks-1` grid is untouched, so no bank entry
  changes.

## Alternatives considered

- **A second version of `listen`.** It would replace the file under clients
  that play it today, before Safari has been tried.
- **HTTP Live Streaming.** Safari's preferred form, but a playlist and
  hundreds of segments a recording, more routes, and a library in browsers
  without it. If Safari refuses the small copy, a playlist of byte ranges into
  the same file is the next step; the file need not change.
- **Opus.** Better at this bit rate, but older Safari does not play it in MP4,
  and its smaller index still grows with every packet.
- **Compressing the peaks in transit.** Clients read them by byte range, which
  a compressed answer cannot serve, and the overview removes the reason to
  fetch them whole.
