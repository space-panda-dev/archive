# MIDI and Guitar Pro files

Readers of transcription files
([ADR 0141](../../docs/decisions/0141-grooves.md), section 1), standard
library only. `reading.py` picks the reader by a file's first bytes; `midi.py`,
`gpif.py` and `gp5.py` give a `Transcription`; `transcription.py` holds that shape and
plays out the repeats. Tests make their files themselves (suite `documents`).

    documents/documents.py transcription read FILE...

prints what each file holds: written and played bars, tracks, and what was
left out. It needs no archive and changes nothing.

    documents/documents.py transcription import FILE... --archive DIR --staging DIR [--dry-run]

admits each file as a document with its source claim (`admission.py`), and
nothing of its notes. A file that cannot be read is left out, with the reason.

| Read | Not read |
|---|---|
| MIDI formats 0 and 1 | MIDI format 2; times in film frames |
| Guitar Pro 3 to 5 (`.gp3` to `.gp5`), 6 (`.gpx`), 7 and 8 (`.gp`) | clipboard files |
| repeats and endings | jumps (D.S., D.C.): the reading ends there and says so |
| muted hits in Guitar Pro | grace notes, and drum notes with no MIDI key: counted |

A file whose bars are on more or fewer staves than its tracks have is refused,
because its notes could go to the wrong instrument.

Placing the notes on a recording is
[`enrich align-notes`](../../enrich/docs/align.md#enrich-align-notes). Until a
specification release installs notes version 2, it can report and not propose.
