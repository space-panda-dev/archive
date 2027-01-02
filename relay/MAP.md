# Map of relay and music

The relay (Python) is HTTP for the browser. It holds no archival state and
listens on loopback only. [README.md](README.md) describes its configuration
and routes. Decisions are in [docs/decisions/](../docs/decisions/README.md).

## Files of relay/

- `relay.py`: the HTTP. `ROUTES`, built from `DOOR_ROUTES`, `MEDIA_ROUTES`,
  `MUSIC_ROUTES` and `TEMPLATE_ROUTES`; `Config`; the `Relay` class;
  `make_handler`; `main`. Long: search it.
- `served.py`: `Served`, mixed into `Relay`: named views, documents, the
  bank's files, practice renders and exports, and to whom each goes.
- `access.py`: what each caller may read and send, for one World generation.
- `lag.py`: what Door committed that World has not read, and whether it could
  narrow what a member reads (`restricts`, `Lag`; ADR 0148).
- `refusals.py`: the relay's refusal codes and their statuses.
- `openapi.json`: every route, answer and refusal. Read one path with `json`,
  never the whole file.
- `staging.py`: documents staged for admission, and admitted ones' bytes
  (ADR 0085).
- `practice.py`: serves stems and runs renderers. `practice_rubberband.py` is
  the renderer `practice-rubberband`. `exporting.py` runs exporters. (ADR 0089)
- `metrics.py`: `GET /metrics`: `archive_counts` (from World's records),
  `BankCounter`, `media_counts`, `derived_bytes`, `Collector` (background
  counts, request durations), `exposition` (ADR 0118).

## Files of music/

What the saved measurements say about the music in a recording. It stores
nothing and runs no model; it imports `enrich/`, never the relay, Door or
World (ADR 0143).

- `music.py`: `ABOUT_A_RECORDING`, each question about one recording, which
  the relay serves at `/media/{digest}/{name}`.
- `asked.py`: the stretches a question names (`spans_of`, `Unreadable`).
- `facts.py`: the stems' levels, `structure` and `quality`, reshaped
  (ADR 0135; `FactsRouteChecks`).
- `swing.py`: whether a stretch swings, from the saved `rhythm` (ADR 0136;
  `SwingChecks`).
- `home_key.py`: a stretch's key, its changes and its degrees, from the saved
  chords (ADR 0138, 0140; `KeyChecks`).
- `humming.py`: `Humming` answers `POST /hum` from pitch lines held in memory;
  `samples_of` reads the request (ADR 0137; `HumRouteChecks`).

## Tests

Suite `relay` covers both folders. `relay/tests/test_relay.py` holds the
classes named above; `CoherentSaveChecks`, ADR 0113's end-to-end save on the
built fixture; and `SmallCopyChecks`, the small copies of ADR 0135. The other
modules are named after what they test. Every answer is validated against
`openapi.json`, and Door's refusals against `door/service.schema.json`.

## Rules

ADR 0054 (Door's service), 0056 and 0060 (interface and role), 0063 (read
speed), 0069 (media by digest). A local probe's `GET /health` and
`GET /metrics` need no login (ADR 0114, 0118).

## Common tasks

**Add a relay route.** Its entry in the route tables and its handler, in
`relay.py` or `served.py`; the path in `openapi.json`, reusing its
`components` ([README.md](README.md#add-a-route)); a test in
`tests/test_relay.py`; a row in the route table of
[README.md](README.md#routes). Governs: ADR 0060.

**Add a question about one recording.** An entry in `ABOUT_A_RECORDING` in
`music/music.py` and a module that answers it, then the path in
`openapi.json`, the test and the README row, as above. Governs: ADR 0143.
