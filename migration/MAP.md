# Map of migration and shadow

`migration/` (Python) turns records of other systems into Door proposals, and
holds the specification upgrade command. `shadow/` compares and reviews
shadow runs, and makes scratch archives. Decisions are in
[docs/decisions/](../docs/decisions/README.md).

## V2 census and audio route

- `v2_translate.py`: `main` (`plan`, `verify`, `probe`): Door proposals for
  the V2 audio route (ADR 0047, 0048, 0049). Long: search it.
- `audio_route.py`: the read-only inventory of that route (ADR 0040).
- `v2_bundle.py`: the frozen bundle (ADR 0036). `v2_lookup.py` reads exact
  records from it.
- `census.py`: a read-only census of V2 records, with `catalog.py` (schema
  names) and `contracts.py` (contract stamps). `source_manifest.py` is the
  manifest of a frozen source tree.

Rules: translate V2 into this vocabulary; V2 never answers an open question
(ADR 0015). Evidence and claims are preserved (ADR 0035). Each unit's status
is a row of [docs/port-ledger.md](../docs/port-ledger.md).

## Legacy session backfill

The operator's procedure is
[docs/legacy-session-backfill.md](../docs/legacy-session-backfill.md)
(ADR 0124).

- `legacy_inventory.py` extracts explicit V2 session rows, or membership saved
  by the UI, without grouping anything again. It keeps the raw source bytes
  and reports missing or conflicting coverage.
- `legacy_sessions.py` inventories an admitted grouping snapshot and writes a
  reviewed Door proposal. It changes no archive.
- `legacy_backfill.py` is the retained command, a dry run by default. It
  checks the published 0.0.12 pins, reuses or drafts source evidence, and plans
  one atomic admission of source and grouping. A dry run writes only its
  output package; an explicit apply validates that same package before
  staging.
- World re-checks the result in `world/legacy_translation.py`.

Their tests prove the command through the real Door on synthetic evidence:
no write in a dry run, partial results when records are missing, stale guards,
exact revisions, ordering, ambiguity, and quiet retries.

## Specification upgrade command

`upgrade.py` is `archive-upgrade plan` and `archive-upgrade apply` (ADR 0126;
[interface](../docs/archive-upgrade.md)), packaged by `flake.nix` as
`.#upgrade` and linked from `.#tools`. It binds the exact release bytes, the
source HEAD and the operator, validates through Door, and returns operational
receipts. A plan at the target version exports nothing (`current_reader`).
Fleet owns services; this command never deploys or controls them.

## shadow/

The procedure is [docs/shadow-runbook.md](../docs/shadow-runbook.md).

- `compare.py`: compares source manifests and census reports.
- `review.py`: validates a person's checkpoint reviews.
- `scratch.py`: scratch archives (ADR 0061), and `try`, a song finder shown on
  one (ADR 0132).

## Tests

Suites `migration` and `shadow`: `test_<module>.py` beside each module. Suite
`upgrade-package` runs the packaged upgrade command from `test_upgrade.py`.
