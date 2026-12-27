# Map of world

World (Python) projects one `archive export` into a disposable RDF store for
SPARQL and named views. [README.md](README.md) says how to run it and what it
emits. File names here are in `world/`; decisions are in
[docs/decisions/](../docs/decisions/README.md).

## Files

Every module opens with what it decides; most hold one record's payload and
reference rules, checked again here as Door checked them. The longest are
`world.py`, `notes.py`, `form.py`, `documents.py`, `harmony.py` and `views.py`:
search them.

- `world.py`: `_main` (`build`, `rebuild`, `refresh`, `query`, `view`,
  `musicbrainz-work`); `_project` and its `_project_review_claim`,
  `_project_derivation_claim`, `_project_music_claim`; `refresh_store`, `query`.
- `contract_graphs.py`: the claim graphs since 0.0.10. `RECHECKS` maps a
  contract to its checker, `SET_ASIDE` lists what may be left unread.
- `caveats.py`: what does not add up in a claim World still shows.
- `envelope_rules.py`: Door's rules on a claim's agent and target, re-checked.
- Named views: `views.py` (chords, and the registry `VIEWS`), `record_views.py`
  (the others, its own `VIEWS`), `view_requests.py` (how a request is read),
  `view_records.py` (the records a view reads).
- Harmony: `harmony.py` (chord stacks, sequences, meter; ADR 0077),
  `tonality.py` (keys, tuning; ADR 0080, 0140), `form.py` (form, untimed
  meter; ADR 0083), `lead_sheets.py` (ADR 0084).
- `notes.py`: notes, melody, `tune_notes`, and `written_rhythm` with its rule
  versions in `RHYTHM_RULES` (2 is the default; 3, adaptive, is chosen by
  name) (ADR 0086); notes version 2 and the groove claim (ADR 0141).
- `grooves.py`: the view `archive.view/grooves`: each part's groove in each
  section, or that nobody has read it (ADR 0141).
- `documents.py`: documents, timed lyrics and syllables, sensitivity and
  rights, `Reacher` (ADR 0085).
- `circle.py`: the sharing gate, the readable set, `beyond_circle`,
  `may_publish` (ADR 0088, 0085).
- `contributions.py`: contributions and band membership (ADR 0078).
- `judgments.py` (ADR 0081), `catalogue.py` (tracklists, credits; ADR 0087),
  `exports.py` (practice audio, exports; ADR 0089), `capture_start.py`
  (ADR 0107).
- `legacy_translation.py`: re-checks the closed legacy translation payload,
  its operator and the exact types of its provenance targets before World
  projects its records (ADR 0124).
- `conformance.py`: checks a store against `projection/6/`, whose `.ttl` files
  and `projection.json` hold the named graphs, SHACL shapes and vocabulary.
- `examples/*.sparql`: example queries, checked by tests.

## Tests

Suite `world`: `tests/test_<module>.py`. Across modules: `test_world.py`,
`test_derivation.py`, `test_music.py`, `test_role_scheme.py`,
`test_conformance.py`, `test_upgrade.py`, and `test_door_agreement*.py`, which
hold World and Door to the same answers.

`tests/fixture_exports.py` gives JSON-only tests one immutable export made by
the real writer; a test that changes an archive makes its own. The one-line
exports in `tests/fixtures/` are written by `door-test`
([README](README.md#tests)); read them with `json`, never whole.

## Rules

- World owns no facts, and presents competing claims without choosing
  (INV-4, INV-10; ADR 0041, 0042).
- An addition keeps the projection version and raises `PROJECTION_REVISIONS`
  in `world.py`. A rename or removal makes a new version, served beside the
  old for 90 days (ADR 0059).
- Incomplete or unsupported input fails, never an empty answer (INV-24). Two
  exceptions: a reading of music World cannot read is set aside with
  `arch:unread` (ADR 0142), and one that only breaks a musical rule is shown
  with `arch:caveats` (ADR 0145).
- A refresh must equal a full rebuild (ADR 0055).

## Common tasks

**Add a World view of a claim.** Its rules in a module like `harmony.py`, its
projection in `contract_graphs.py` (or a `_project_*_claim` in `world.py`),
shapes and terms in `projection/6/*.ttl`, and a raised `PROJECTION_REVISIONS`.
Then an example in `examples/`, tests in `tests/`, and [README.md](README.md).
Governs: ADR 0059, INV-10, INV-11.
