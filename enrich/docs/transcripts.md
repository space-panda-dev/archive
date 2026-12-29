# Transcripts

`asr-whisper` writes down what is said in a recording, and the `transcript`
proposer admits it ([ADR 0104](../../docs/decisions/0104-transcription-and-speakers.md)).
It runs whisper.cpp's `whisper-cli` with OpenAI's base.en weights on this
machine and sends nothing anywhere. V2 compared five model sizes on real
rehearsal talk: base.en was the most complete and never looped, where the
larger ones dropped talk or repeated a line.

It runs only by request. This configuration, given to `enrich backfill
--commit --mode eager --config <file>`, transcribes every recording that has
no transcript yet, proposes them, and makes nothing else:

```json
{
  "programs": {
    "whisper-cli": "/usr/bin/whisper-cli",
    "whisper-model": "/path/to/ggml-base.en.bin"
  },
  "composition": {"backfill": {
    "produce": [{"contract": ["archive.claim/timed_lyrics", "1"], "methods": ["transcript"]}],
    "attempt": [],
    "features": []
  }}
}
```

- The whole recording is transcribed, singing too; a reader that wants the
  talk between songs keeps the lines where nobody plays.
- Whisper answers for music as well: a segment that is only a tag, such as
  `(guitar music)`, is left out, and so is a line that repeats the two before
  it. `dropped` counts both. The first word after a long stretch of music can
  come back stretched over the music; it is cut to its last 2 seconds.
- The claims hold line and word numbers with their samples and confidences.
  The words themselves are only in the document.
