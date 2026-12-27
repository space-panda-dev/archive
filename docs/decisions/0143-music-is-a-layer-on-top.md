# 0143. Music is a layer on top, and the relay only carries it

Status: accepted (operator, by merging, 2026-12-26); the operator chose the
direction the same day; built with this record, in `music/`. It moves what
ADRs [0135](0135-track-copies-and-recording-facts.md),
[0136](0136-swing-from-saved-beats.md), [0137](0137-hum-to-find.md),
[0138](0138-key-from-saved-chords.md) and
[0140](0140-a-persons-key-for-a-song.md) built, and changes no answer.

The relay had come to work out keys, swing, and which song a hum is from. Each
piece arrived for a good reason: these answers are quick, are never saved, and
are asked for over HTTP. Together they made the program that decides who may
hear a recording also the one that knows what a minor 7th is. The operator
does not want Door or the relay to know about music: it belongs on top.

## Decision

**`music/` holds what the saved measurements say about the music.** It reads
the feature bank that `enrich/` fills, works out an answer when asked, and
stores nothing. It holds the key reader, the swing reader, the hum search, and
the reshaping of measures for a player. It also reads the questions: that a
given key is one of twelve notes is a rule about music, so it is there.

**The relay carries the questions.** It decides who may ask and which
recordings they may hear, limits a body's size, and turns a failure into one of
its codes. `music.ABOUT_A_RECORDING` lists the questions about one recording,
and the relay serves each at `/media/{digest}/{name}`. A new one is a row there
and a description in `relay/openapi.json`.

**Dependence runs one way.** The relay imports `music/`, and `music/` imports
`enrich/`. Nothing in `music/` imports the relay, Door, or World.

## Consequences

- Every address, request, answer and refusal is what it was.
- The relay still names things that are about music: the address `/hum`, the
  parts and stems it serves as files, and two counts in its metrics. None of
  them judges music.
- World's rules about music stay in `world/`, because only World uses them.

## Alternatives considered

- **Put it in World.** World presents what was claimed. These are readings
  nobody claims, made from the feature bank, which World does not read.
- **Put it in `enrich/`.** That makes the measurements, slowly and ahead of
  time. This answers a question about them, for the stretches a person names.
- **Put it in Songbook.** The operator decided on 2026-12-25 that what is true
  of the music lives in Archive once, and not in each application.
- **A program of its own.** It would need the relay's rules on who may hear
  what, a second time.
