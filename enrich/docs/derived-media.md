# Derived media

Code:

- [`media.py`](../media.py), [`waveform.py`](../waveform.py),
  [`derived.py`](../derived.py): Derived media, a standalone tool that never
  touches an archive; the waveform peaks' format and decode; and the layout
  ([ADR 0069](../../docs/decisions/0069-derived-media.md))

[`media.py`](../media.py) makes the waveform peaks and the listening copies of one
audio file ([ADR 0069](../../docs/decisions/0069-derived-media.md),
[ADR 0130](../../docs/decisions/0130-small-listening-copies.md)):

```sh
enrich/media.py --root /path/to/derived-media --digest sha256:<hex> /path/to/recording.wav
```

`--kind <kind>`, repeatable, makes only that kind: `peaks`, `overview`,
`listen` or `listen-small`. Peaks take a decode, the overview only the peaks
(asked for without them, it makes them too), and each listening copy an encode
that takes most of the time, so an importer makes every recording's peaks
first.

All are regenerable, never admitted. They go under the derived-media root at
`sha256/<ab>/<cd>/<hex>/<name>`, where `<hex>` is the content's SHA-256 and
`<name>` carries the method version ([`derived.py`](../derived.py) is the layout,
which the [relay](../../relay/README.md) serves from):

| Name | What |
| --- | --- |
| `peaks-1.dat` | an audiowaveform binary file, version 2, 8-bit: per pixel, a signed minimum and maximum for every channel, from the full-resolution decode, with `samples_per_pixel` the sample rate over 100 rounded half to even |
| `overview-1.dat` | the peaks at 100 of their pixels each, about a second, in the same format |
| `listen-1.mp4` | AAC-LC at 192 kb/s in MP4 with its index first, downmixed to stereo when the source has more than two channels |
| `listen-small-1.mp4` | AAC-LC at 96 kb/s, at most 48 kHz and stereo, in MP4 fragments of four seconds with one segment index first |

- The file's SHA-256 must be the digest given; the digest names the output.
- The file must hold exactly one audio stream. More than one is refused,
  because which one is the recording is not the tool's to guess.
- Each output is written to a temporary file beside it and renamed into
  place, so a reader sees all of it or none. A rerun on complete outputs
  decodes and writes nothing; an incomplete output is made again.
- The root must already exist. Files are made readable by their owner only:
  a derivative carries the recording, so run the relay as the same user.
- 8-bit values follow audiowaveform's rule for 16-bit samples: a full-scale
  sample `x` becomes `floor(x * 128)`, clipped to -128..127.

It prints `{"digest", "outputs": {kind: {"path", "status"}}}`, where `status`
is `written` or `present`; a failure prints `{"status": "failed", "detail"}`
to stderr and exits 1. It needs `ffmpeg` and `ffprobe` (`--ffmpeg` and
`--ffprobe` name others) and numpy ([`requirements.txt`](../requirements.txt)).

## Backfilling derived media

[`media_backfill.py`](../media_backfill.py) makes the derived media every
recording lacks: each current Artifact an `audio_stream` claim is about,
whatever admitted it ([ADR 0129](../../docs/decisions/0129-derived-media-for-every-recording.md)):

```sh
enrich/media_backfill.py --archive <archive> --root <derived-media> --dry-run
enrich/media_backfill.py --archive <archive> --root <derived-media> --kind listen --jobs 1
```

It reads `archive export` (or `--export <file>`) and writes only into the
root. Destroyed content and content not present here are left out, and
Artifacts sharing content share one set. `--dry-run` writes nothing and
reports the counts, each missing recording by digest, and an estimate of the
seconds to encode and bytes to write. Each recording made prints one line to
stderr; a failure does not stop the others, and the command then exits 1. A
rerun on complete outputs writes nothing.

[`track_copies.py`](../track_copies.py) makes the small copy of every separated
track that lacks one, from the bank's current whole `stems` and `stems-6s`
entries ([ADR 0135](../../docs/decisions/0135-track-copies-and-recording-facts.md)):

```sh
enrich/track_copies.py --archive <archive> --root <derived-media> --bank <bank> --config <config> --dry-run
```

It finds recordings and reports as `media_backfill.py` does, and it never
separates anything.
