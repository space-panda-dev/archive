# Documents

Importers of outside documents: files a person brings that hold music
written down, read into claims about the document
([ADR 0116](../docs/decisions/0116-ireal-charts.md)). One directory
per document format; standard library only.

| Directory | What it is |
|---|---|
| [`ireal/`](ireal/README.md) | iReal Pro links: the codec, the chart reader, the chord grammar, the importer and Work links |
| [`transcriptions/`](transcriptions/README.md) | MIDI and Guitar Pro files: the readers, and repeats played out ([ADR 0141](../docs/decisions/0141-grooves.md)) |

`documents.py` is the command line: `ireal import FILE --archive A --staging S
[--dry-run]` proposes a playlist's documents and claims to Door;
`ireal candidates FILES --archive A --out DIR` writes a private candidates
file and a decisions template (never inside the repository or the archive);
`ireal link DECISIONS --archive A` asserts what the operator confirmed;
`transcription read FILE...` says what MIDI and Guitar Pro files hold, with no
archive; `transcription import FILE... --archive A --staging S` admits them as
documents.

## Tests

- Suite `documents`, quick and without Door: `test_*.py` in both directories.
  Readings are checked with World's `check_reading_v2` and
  `check_key_reading`; `test_export.py` reads, exports and reads again, equal
  in claims.
- Suite `documents-door`: `tests/`, import, rerun, link and candidates through
  the real Door in a scratch archive.

Invented charts only: no real titles or charts.
[Boundaries](../docs/boundaries.md) lists this directory and its command.
