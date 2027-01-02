# Relay

The relay carries Door's service and World's query and named views to the
operator's browser over the tailnet
([ADR 0056](../docs/decisions/0056-tailnet-relay.md),
[ADR 0082](../docs/decisions/0082-views-and-current.md)), serves derived media,
stems, and practice renders by content digest
([ADR 0069](../docs/decisions/0069-derived-media.md),
[ADR 0089](../docs/decisions/0089-practice-audio-and-exports.md)), stages
documents for admission and serves admitted ones
([ADR 0085](../docs/decisions/0085-documents-lyrics-rights.md)), renders
exports, and, when it is configured with a circle, serves the operator's
bandmates what was disclosed to them
([ADR 0088](../docs/decisions/0088-bandmates.md)). It listens on the
loopback interface only; `tailscale serve` publishes it with HTTPS and adds
the caller's tailnet login. It owns no archival state: what it keeps (staged
documents, renders, exports) is operational or regenerable.

## Run

The relay needs Python with World's dependency installed
([World](../world/README.md#install)), a running `door serve` for the archive,
and a World store for it. It reads the derived-media layout from
`enrich/derived.py`, so run it from a source tree that holds `enrich/` beside
`relay/` and `world/` (the flake's `tools` package does):

```sh
door serve --socket /path/to/private-dir/door.sock      # in the archive
relay/relay.py --config /path/to/relay.json
tailscale serve --bg --https=8450 8450
```

`relay.json` is a closed object:

```json
{
  "listen": {"host": "127.0.0.1", "port": 8450},
  "archive_root": "/path/to/archive",
  "door_socket": "/path/to/private-dir/door.sock",
  "world_store": "/path/to/world-store",
  "archive_command": "/path/to/archive",
  "staging": "/path/to/private-staging",
  "writes": "dry-run",
  "role": "shadow",
  "origins": ["https://host.tailnet.ts.net:8449"],
  "callers": {"login@example.com": "urn:uuid:..."},
  "query_timeout_seconds": 10,
  "max_rows": 10000,
  "media_root": "/path/to/derived-media",
  "circle": {"destination": "band relay", "members": ["urn:uuid:..."], "band": "urn:uuid:..."},
  "bank_root": "/path/to/derived-media",
  "practice_features": ["stems/bass", "stems/drums", "stems/other", "stems/vocals"],
  "renderers": {"practice-rubberband": {"version": "1", "command": ["/path/to/archive/bin/practice-rubberband"]}},
  "exporters": {"lead-sheet-lilypond": {"version": "1", "command": ["/path/to/exporter"]},
                "lead-sheet-ireal": {"version": "1", "command": ["/path/to/python3", "/path/to/archive/documents/ireal/export.py"]}},
  "render_timeout_seconds": 3600,
  "export_timeout_seconds": 120
}
```

`role` is `shadow`, `scratch`, or `live`, and every answer reports it;
clients commit only where it is `scratch`. A `shadow` relay must be `dry-run`
([ADR 0060](../docs/decisions/0060-relay-interface-and-role.md)).
`callers` maps each allowed tailnet login to the object identifier of the
person it acts as. Without `circle`, every login acts as one person, the
operator. With it, every caller but one is a `members` person, and that one
is the operator; the relay refuses to start unless World names that person
as the active operator and each member as a person Entity. `destination` is
the circle's name exactly as a publication approval names it, and `band`,
optional, is shown to clients and has no other effect. `staging` must be a directory owned by the relay's user and
closed to others. A `commit` relay refreshes World after each commit with
`archive_command`, which needs `ARCHIVE_GIT_EXECUTABLE` and
`ARCHIVE_GIT_ANNEX_EXECUTABLE` in the relay's environment, as Door does. If a
refresh fails it is tried again a minute later. A relay with a circle runs
`ARCHIVE_GIT_EXECUTABLE` (or `git`) on the archive to see whether World is
current: while the archive holds something World has not read that could narrow
what members may read, members are refused with `world_unavailable` and the
operator is answered as usual
([ADR 0148](../docs/decisions/0148-members-wait-for-world.md)).
`media_root` is optional: it names the derived-media root that
[`enrich/media.py`](../enrich/docs/derived-media.md) writes. Without it the relay works as
before, and the media routes refuse with `media_not_derived`. The relay must
run as the user that made the derived media, whose files only that user can
read. `bank_root` is the feature bank's root (often the same directory), and
`practice_features` the `<extractor>/<output>` features it serves, each of
which an installed extractor must declare as an audio file; none by default.
`bank_scheduler` (default false) says a scheduler makes the bank's requests
([ADR 0112](../docs/decisions/0112-bulk-import-at-scale.md)): a served
feature not made is then asked for with a bank request and answered as
queued (`feature_queued`, 202, for its file; `queued` in the listing and in
a practice answer), never as an empty result; without it the answers are
`feature_not_made` and `stems_not_made`. The request is all the relay
writes in the bank.

`enrichment_config` is an absolute path to the same extractor/composition
configuration the normal backfill uses. The relay reads one policy snapshot at
startup; when `bank_parameters` is also given it must match that policy.
Configured notes production through `vocal-notes` is requested with the
operator-only `POST /enrich/request`: exact current source and stream pins,
and a display region or null. This files ordinary idempotent priority bank
requests; it does not run a model or call Door. An existing whole vocal stem
keeps inference whole while the requested display scope remains explicit.
The backfill admits notes and refreshes World. Only then can the response name
an exact ready notes pin. `queued` is an outstanding request, not proof that a
worker is running. Missing policy or scheduler stays explicit.

`GET /media/{digest}/talk` reads the `talk-vibe` feature from the same bank
([ADR 0134](../docs/decisions/0134-talk-by-sound.md)). The backfill makes it only
where its own `features` or `units` list that extractor.

`POST /hum` compares a hum with the vocal and bass pitch lines in the same bank
([`music/humming.py`](../music/humming.py), [ADR 0137](../docs/decisions/0137-hum-to-find.md)).
The relay reads the lines into memory at the first hum (`preparing` until
then) and looks for new ones every ten minutes. The hum itself is not kept.

The questions below about the music in a recording, and the hum, are read and
answered in `music/`; the relay decides who may ask
([ADR 0143](../docs/decisions/0143-music-is-a-layer-on-top.md)).

`GET /media/{digest}/facts` reads the stems' `levels`, `structure`, and
`quality` from the same bank ([`music/facts.py`](../music/facts.py),
[ADR 0135](../docs/decisions/0135-track-copies-and-recording-facts.md)). A
measure not made is null; an empty list means nothing was found.

`POST /media/{digest}/swing` says whether each stretch it is given swings,
from the saved `rhythm` ([`music/swing.py`](../music/swing.py),
[ADR 0136](../docs/decisions/0136-swing-from-saved-beats.md)). A `reading` of
null means the beats do not say clearly, not that they are straight.

`POST /media/{digest}/key` says what key each stretch it is given is in, where
the key changes, and which 3rd, 7th, and other degrees each section uses, from
the saved chords ([`music/home_key.py`](../music/home_key.py),
[ADR 0138](../docs/decisions/0138-key-from-saved-chords.md)). A `reading` of
`close` is too close to call and gives two keys: show both or neither. In
`degrees`, 1 is always the higher version (a major 3rd, a raised 7th), 0 always
the lower, and null not heard enough to say. `sides` says the same in a word,
`low`, `high`, or `both`, and a section's `differs` names the degrees that are
not what most of its region plays. Its `comes_in` says for
each of those which version comes in, where the first chord with it starts, and
whether it is only the raised 7th of a minor key's dominant, which is usual. A stretch may carry `given`, a key a person
says it is in: the answer then also measures that key, and what was heard
stays as it is ([ADR 0140](../docs/decisions/0140-a-persons-key-for-a-song.md)).

`practice_by_hand` lists extractors whose features are served where they are
made and never asked for, such as `["stems-6s"]`.

A viewer may ask automatically when one concrete recording opens and poll
that scope while it remains open. It must retain the existing chart and
manual reading choices until the exact prepared revision is indexed.
`renderers` and `exporters` name programs installed on the relay's own host
by an absolute path, each with the version that stands for its code. One
exporter is built: `lead-sheet-ireal` version 1 (`documents/ireal/export.py`,
ADR 0116), which writes one untimed lead sheet as an iReal Pro link, format
`ireal`. One renderer is built: `practice-rubberband` version 1
([`practice_rubberband.py`](practice_rubberband.py), ADR 0089), the package's
`practice-rubberband`; run from a checkout, it needs `ffmpeg` and Rubber
Band's `rubberband` program (3 or later) on `PATH`. Nothing is installed
until the configuration names it: practice renders and exports are then
refused (`renderer_unknown`, `exporter_unknown`). A renderer is never run on the
seedbox, and never separates stems: it mixes stems the bank already holds.

## Routes

[`openapi.json`](openapi.json) is the description: every route, body, answer,
status, and refusal code, as OpenAPI 3.1 with JSON Schema 2020-12. The tests
validate every answer against it. The table below only says what each route is
for; [Add a route](#add-a-route) says how to extend it.

Every request must carry an allowed `Tailscale-User-Login`, except a local
probe's `GET /health` (no identity, not forwarded), which is answered
`{ok, healthy, writes, commit, build}` and nothing else
([ADR 0114](../docs/decisions/0114-relay-local-health.md)), and its
`GET /metrics`, the aggregate metrics below; a request with an
`Origin` must come from a listed origin; bodies are `application/json`, at
most 1 MiB. Answers are `{"ok": true, "archive": ..., "result": ...}` or
`{"ok": false, "error": {"code", "message"}, "archive": ...}`. `archive` names
the archive, its specification, the relay's role, and the World projection
versions served.

| Route | What it is for |
| --- | --- |
| `POST /enrich/request` | ask for the configured melody of a recording, or read its status; operator only |
| `POST /hum` | where a hummed line was sung or played, closest first; operator only (ADR 0137) |
| `GET /health` | whether Door and World answer, 503 unless both do; `world.unread` counts claims World could not read, when any (ADR 0142), and `world.behind` says World lacks commits (ADR 0148) |
| `GET /metrics` | the Prometheus text format, operator or local probe only ([ADR 0118](../docs/decisions/0118-relay-metrics.md)) |
| `POST /world/query` | one SPARQL query, answered as SPARQL Results JSON or as RDF |
| `POST /door/admit-dry-run`, `/door/transition-dry-run` | Door's prediction for a proposal; writes nothing |
| `POST /door/admit`, `/door/transition` | the same proposal committed, then World refreshed or `stale`; refused unless `writes` is `commit` |
| `GET /world/views` | every named view and version World serves |
| `POST /world/view` | one named view of one subject; `caveats`, when any, says what does not add up in a claim it names (ADR 0145) |
| `GET /media/{digest}/peaks` | the waveform peaks |
| `GET /media/{digest}/overview` | the peaks at about a second a pixel (ADR 0130) |
| `GET /media/{digest}/listen` | the listening copy |
| `GET /media/{digest}/listen-small` | the small listening copy (ADR 0130) |
| `GET /media/{digest}/bank` | which configured features exist for this content, which are missing, and which are queued |
| `GET /media/{digest}/bank/{extractor}/{output}` | one configured feature's file, such as a stem |
| `GET /media/{digest}/bank/{extractor}/{output}/{key}` | the same from the entry with this key, which may cover one region (ADR 0112) |
| `GET /media/{digest}/bank/{extractor}/{output}/listen` | the small copy of that feature, where [`enrich/track_copies.py`](../enrich/track_copies.py) made one (ADR 0135) |
| `GET /media/{digest}/talk` | the stretches that sound like people talking (ADR 0134) |
| `GET /media/{digest}/facts` | what was measured of the recording: levels, structure, quality (ADR 0135) |
| `POST /media/{digest}/swing` | whether each stretch swings (ADR 0136) |
| `POST /media/{digest}/key` | the key of each stretch, and where it changes (ADRs 0138, 0140) |
| `POST /media/{digest}/practice` | ask for a practice render of a mix of stems, or read its status |
| `GET /media/{digest}/practice/{key}` | a ready practice render |
| `GET /media/{digest}/practice/{key}/listen` | the render's small copy, made with it (ADR 0135) |
| `POST /documents/stage` | stage a document's bytes for admission |
| `GET /documents/{digest}` | an admitted document's bytes, with its document source's media type |
| `POST /exports` | make an export, or name the one already made, with what it lost |
| `GET /exports/{key}` | a made export's bytes |

The `archive` block also names `writes` and the `caller`: their `agent` and
`capacity`, `operator` or `member`, and, on a relay with a circle, the
`circle`'s `destination` and `band`. A client commits only where `role` is
`scratch`, or `live` with `writes` `commit` (ADR 0088's amendment of
ADR 0060).

A proposal's `manifest` is Door's manifest
([ADR 0023](../docs/decisions/0023-admission-and-staging.md),
[ADR 0028](../docs/decisions/0028-transition-proposals-and-dispatch.md)), and
`records` maps each path it lists, `records/<name>.json`, to that draft.
An admission may list `contents` only when every row is bytes this relay
staged for the same caller through `/documents/stage`, and each Artifact
carrying them is described in the same batch by a document source claim of
the staged type; anything else is `content_not_relayed` or
`content_not_described`. Every draft's `agent` must be the caller's.
An admission manifest may include `expected_reference_heads` (ADR 0125):
non-null exact head pins for existing explicitly referenced objects. Door checks
them under its write lock; a moved reference refuses a new batch with
`expected_head_stale`. Complete identical retries still write nothing even if
the referenced head later changes. The relay forwards these guards unchanged;
clients must not remove them to work around an older Door's refusal.


### Add a route

Four edits: the route and its handler in [`relay.py`](relay.py), its path in
`openapi.json`, a test in [`tests/`](tests/), and a row in the table above.
A new refusal code also goes in [`refusals.py`](refusals.py) and in the
description's `RefusalCode`.

`openapi.json` is written by hand; there is no generator. What routes share
is under `components`, and a new path names it with `$ref`:

- **A refusal** is one line. Where a shared response already says exactly the
  codes the route answers (`MethodNotAllowed`, `BodyTooLarge`,
  `WorldUnavailable`, `MediaForbidden`, and the others in
  `components/responses`), name it. Otherwise name `Refused` and put the
  route's own codes in a `description` beside the `$ref`, which OpenAPI 3.1
  lets win over the shared one:

  ```json
  "404": {"$ref": "#/components/responses/Refused", "description": "not_found, or export_input_unknown."}
  ```

- **A parameter:** `ContentDigest` or `RecordingDigest` for `{digest}`,
  `Extractor` and `Output`, and `Range` and `IfRange` on a file route.
- **A file's headers:** `MediaEntityTag` for derived media, `EntityTag` for
  any other file, then `CacheForever` and `AcceptRanges`, and `ContentRange`
  on its 206.
- **Its own body and answer** are the new part: a request schema, a result
  schema, and an `...Answer` that wraps the result, in `components/schemas`.

The quickest start is the nearest route of the same kind: copy
`/media/{digest}/listen` for a file, `/media/{digest}/talk` for a reading, or
`/exports` for a request with a body. An object or list that fits in 140
columns stays on one line, and one holding a `$ref` always does; do not
reformat the rest of the file, so a diff shows only what changed.

### Members

A member reads through named views and the content routes, never raw
SPARQL: `/world/query` and the transition routes are `operator_only`. What a
member may read, the readable set, is computed by World from the circle's
publication approvals, what they pin, and the members' own records, less
whatever a sensitivity label keeps from the circle (`world/circle.py`,
`relay/access.py`); it is read once a World generation. A view is given only
the member's readable set, says how many records it `withheld`, and may name
nothing outside it (`not_disclosed`, whether or not it exists); the
`readable_set`, `reach`, and `may_publish` views are the operator's. A member's admission
drafts must cite member contracts, name the member (or the band, for a lead
sheet they adopted), and pin and supersede only what they may read.
Staging documents is the operator's.

### Practice audio and exports

A practice request names the recording, the stems entry by its key, a gain
per stem, and optionally semitones and speed (`check_practice_request` in
`world/exports.py`). The relay renders at most one file at a time, in the
background, by running the renderer as `command... <input.json>
<output.flac>`; the input holds the request, its key, each stem's path, and
the stems it pitch-shifts (never drums). The render is filed under the
recording's derived media by its key, with the request beside it. A render
that fails is reported once as `render_failed`; the next request tries again.
One that runs past `render_timeout_seconds` is stopped, with the programs it
runs. A render of a region's stems starts where the region does, at the
`offset_seconds` the listing gives.

`practice-rubberband` sums the stems it shifts and the others apart, so drums
are stretched and never shifted, and keeps the start and the length to a
sample. A mix that would clip is turned down whole by one constant gain. Its
working files are 32-bit float beside the output: for an hour of 44.1 kHz
stereo at speed 50, about 8 GB until it ends. Four stems of four minutes,
shifted and slowed to 75, took 54 s on a shared four-core machine; raise
`render_timeout_seconds` for hours-long recordings on a slower one.

An export request names exact revisions to render and Artifacts to join
(`check_request` in `world/exports.py`). The relay runs the exporter as
`command... <input.json> <output> <losses.json>`, where the input holds the
request, its key, the records it renders and what they pin (as World reads
them, limited to what the caller may read), and each joined Artifact's
bytes by path; the exporter writes the file and a JSON list of what it
dropped. Exports are filed under `exports/` in the derived-media root and
served only to callers who may read every rendered and joined revision. Resending an identical proposal is Door's retry: it returns the
committed revisions and writes nothing. That is also what to do after
`outcome_uncertain`.

### Media

A media route answers with the derivative's bytes, not JSON; its refusals
are JSON as above. `{digest}` is `sha256:<64 lowercase hex>`, the content
digest World projects in an Artifact's payload. One byte range is honoured
(206, with `Content-Range`); a range starting past the end is
`range_not_satisfiable` (416, with `Content-Range: bytes */<size>`); several
ranges or an unreadable `Range` send the whole file. `ETag` names the digest
and the method version, `If-Range` is honoured with it, and `Cache-Control`
is `private, max-age=31536000, immutable`.

The relay answers only:

- for a digest that is an Artifact's content in World's selected generation
  and that no destroy transition names, else `media_unknown_digest`;
- to the caller bound to the active operator's person, or to a member the
  recording is disclosed to (every Artifact carrying the content in their
  readable set), else `media_forbidden`, because a derivative carries the
  recording and serving anyone else would be an unrecorded disclosure
  (ADR 0016). The same gate serves stems and practice renders (ADR 0089);
- from a regular file at the layout path, else `media_not_derived` when it
  is absent and `internal_error` when it cannot be read or is not a regular
  file (a link is never followed).

How the relay knows the operator: `callers` binds each login to a person's
object identifier, and World projects the operator initialization, whose
`appoints` reference names the person it made operator. Succession is
unsupported (D-7), so that person is the active operator. If World names no
such person, or more than one, the relay serves media to no one. It asks
World once for each generation, through the same query pool and cache as
`/world/query`, for every Artifact's digest, every destroyed digest, and the
appointed person.

## Test

```sh
python -m pip install -r world/requirements-test.txt
ARCHIVE_TEST_DOOR=$(cabal list-bin door) ARCHIVE_TEST_ARCHIVE=$(cabal list-bin archive) \
  python -m unittest discover -s relay/tests
```

Without the two variables, or without `ffmpeg` for the media tests, the
tests that need them are skipped.

## Metrics

`GET /metrics` ([`metrics.py`](metrics.py), [ADR 0118](../docs/decisions/0118-relay-metrics.md))
answers in the Prometheus text format, version 0.0.4, for a collector on
the archive machine (`curl -s http://127.0.0.1:PORT/metrics`) or the
operator. The first request starts a thread that counts every five minutes:
record revisions by shape and contract from World's selected generation,
claims World could not read,
derivation runs by method, feature-bank entries by extractor (made, failed,
made by another version) and waiting requests, derived media and coverage
(stems, practice renders, lead sheets, work matches), and store sizes by
state-model class. Each answer gives the latest counts, when they were
collected, the relay's role, commit and build, the specification the
manifest names, and request durations by described route and outcome. Every
label comes from a fixed or code-defined set; no series names an archive,
object, digest, person, or path. What is not configured has no series, and
a part that cannot be read is logged (`relay: metrics: ...`) and left out.
