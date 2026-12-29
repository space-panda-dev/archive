# Map of door, archive and the specification

Door (Haskell) is the one writer; `archive` creates and reads an archive.
Paths start at the repository root, except that a bare module such as
`Contracts.hs` is in `door/src/Archive/Door/`. Rules are in
[docs/invariants.md](../docs/invariants.md), decisions in
[docs/decisions/](../docs/decisions/README.md). [archive.cabal](../archive.cabal)
builds the library `door/src`, the executables `door` and `archive`, and the
suites `door-test` and `archive-test`.

Every module opens with a comment saying what it decides. The long ones
(`GitSnapshot.hs`, `ProcessPinned.c`, `Types.hs`, `Read/Core.hs`,
`RecordCommit.hs`, and the tests `AdmissionChecks`, `ContractAdmissionChecks`,
`UpgradeChecks`) are for `rg -n`, then reading around the hit.

## Commands

- `door/app/Main.hs`: `admit` and `transition` (each with `--dry-run`),
  `serve --socket`, `verify`.
- `archive/app/Main.hs`: `init`, `maintenance repack`, `maintenance
  prune-packed`, `status`, `doctor`, `ls`, `show`, `export [--since]`.
  `current` is unsupported.
- `door/src/Archive/Read/Core.hs` holds the reading commands,
  `door/src/Archive/Doctor/Checks.hs` holds `doctor`.
- `door/service.schema.json`: the published service and its refusal codes.
  They must equal `RefusalCode` in `Refusal.hs` (ADR 0058); a `door-test`
  check compares them.

## Admission and transition

- `AdmissionDryRun.hs` (`dryRunAdmission`) plans, `AdmissionCommit.hs`
  (`commitAdmission`, `refreshVerificationCheckpoint`) commits.
- `TransitionDryRun.hs` (`dryRunTransition`, `planTransition`) plans,
  `TransitionCommit.hs` (`commitTransition`) commits. `Transition/` holds
  `Dispatch` (`transitionDispatchTable`: contract id and version to kind),
  `Rules` (per kind), `Replay` (facts from history), `Upgrade` (the
  prospective snapshot), `Plan` and `Problem`.
- `Snapshot/`: `Load` (`loadSnapshot`, from the checkpoint or in full),
  `History` (immutable paths, upgrades, citation order), `Supersession`
  (heads, cycles), `Memo` (the remembered snapshot, ADR 0054), `Data` (records
  typed by `RevisionId` and `ObjectId`), `Read`, `Problem` (integrity
  refusals).
- `VerifiedCheckpoint.hs`: the incremental verification checkpoint (ADR 0052).
- Refusals: `PlanProblem.hs` (both planners), `ProposalProblem.hs` (reading a
  proposal), `ContractRuleProblem.hs` (contract rules). Both planners share
  `Distinct.hs` (repeated values) and `Json/Access.hs` (required fields).

## Contracts and their rules

A contract's payload rules are `x-archive-*` keywords in its bundle.
`rg -n 'x-archive-<name>' door/src` finds the code of one.

- `Contracts.hs` loads a bundle, checks its schema and keywords
  (`validateSchema`), and renders the typed errors.
- `Contracts/`: `Schema` (keyword checks), `Evaluate` (the evaluator and its
  mismatch explanation), `Pattern` (the regex subset), `Pointer`, `Context`
  (JSON-LD contexts), `Profile` (`ProfileRule`, parsed once per bundle, and
  `checkInstance`), with each rule family's syntax and evaluator in
  `Contracts/Profile/`. `SchemaError` and `Profile/Error` are the refusals.
- `ProposalContracts.hs` (`validateProposalContracts`) runs
  `ContractCitations.hs`, `ReferenceTargets.hs` (what a reference must pin)
  and `TargetMeasures.hs` (a payload bounded by the Claim it pins).
- `ReleaseAdmission.hs` is admission's entry to the rules since 0.0.10 that
  read other records.
- `SpanRules.hs`: the span rules' list and path forms.
- `BeyondCircle.hs`: the check beyond the circle (S-30), over `Reach.hs`
  (sensitivity, rights) and `SharingGate.hs` (co-writers' consent).
  `planTransition` runs it on today's UTC date, never on replay. Tests:
  `door/test/BeyondCircle010.hs`, and agreement with World in
  `world/tests/test_door_agreement_beyond_circle.py`.

## Writing to disk

- `RecordCommit.hs`: `commitRecordBatch` and its variants, the write lock,
  git-annex content. Its private parts are in `RecordCommit/`: `Lock`,
  `Journal` with `JournalFormat` (its pure encoding, exposed for the
  properties) and `Recovery`, `ObjectName` (journaled Git names), `Records`,
  `IndexReservation`, `Durability` (object store and ref sync), `Git`,
  `Descriptors`, `Paths`, `Worktree`, `Maintenance`, `Failure`.
- `Bootstrap.hs`: `initArchive` and its rollback. Its steps are in
  `Bootstrap/`: `Pinned` (writes under the root descriptor), `Journal`
  (ownership journal), `Git`, `Contents` (release files, bootstrap records),
  `Verify` (an existing archive), `Tracked` (`PathTracker`, rollback), `Abort`.
- `IOFailure.hs` catches an IO exception and spells it, for every part.
- `door/src/Archive/GitSnapshot.hs`, `Process.hs` and `ProcessPinned.c`: reads
  of a Git snapshot, and the pinned process launch (ADR 0033).

Rules: INV-1, INV-2, INV-5; record envelope ADR 0022; admission ADR 0023;
transitions ADR 0028, 0030; executables are configured, never taken from
`PATH` (ADR 0033). Power-loss durability is accepted but not met (ADR 0031;
[README](../README.md) states the status).

## Tests

Suite `haskell`: two tasty trees. `door/test/Main.hs` and
`archive/test/Main.hs` hold only the tree. The checks are one module per
concept, `door/test/*Checks.hs` and `archive/test/*Checks.hs`; the rules a
release adds are in `Rules0NN.hs` and `Specification0NN.hs`, and QuickCheck
properties of the pure parts in `door/test/*Properties.hs`, group
`properties`.

- Run some: `wf check haskell -- -p PATTERN`. A pattern that matches nothing
  passes. Find a check: `rg -n '"<words>' door/test archive/test`.
- Helpers: `Support.hs` in each suite (`assert`, `withEnv`, scratch roots),
  `door/test/Fixtures.hs` (proposals, commands).
- Independent asserts are separate cases. Checks that share inputs record
  their asserts through `Recorder` and `rowGroup`, so each still reports as
  its own case.
- Scratch directories are removed on failure unless `ARCHIVE_TEST_KEEP` is
  set, which prints the kept path.

## Spec

- `spec/VERSION` names the version in force. `spec/archive-spec.md` is
  that version's text. Navigate by heading: `rg -n '^##'
  spec/archive-spec.md`. Section 6, "Reading commands", is most of it, and
  its D- sections hold the contracts, in order of release.
- `spec/<version>/contracts.json` lists `{id, version, digest}`; each digest
  names `spec/contracts/sha256-<hex>.json` (ADR 0057).
  `spec/<version>/context.jsonld` is the JSON-LD context (ADR 0025).
- Release notes, and how a version is released:
  [docs/releases/README.md](../docs/releases/README.md).
- Never delete a version or a bundle an archive may cite; supersede it.
  Upgrades: ADR 0068.
- Suite `check` fails when a catalog entry has no bundle, a bundle's bytes
  differ from its digest, no version lists a bundle, or `data-files` in
  `archive.cabal` omits a version's files.

## Common tasks

**Add a contract or claim type.** Decision record first, with a draft bundle
in `docs/proposals/<adr>-contracts/`. Then the bundle and a specification
release ([docs/releases/README.md](../docs/releases/README.md)); any new rule
in Door, with its checks; a step in `fixture/plan.json`, which must cite every
contract but the specification upgrade; and World's projection
([world/MAP.md](../world/MAP.md#common-tasks)). Governs: ADR 0027, 0057, 0068.

**Change a Door rule.** A rule on the payload is an `x-archive-*` keyword under
`Contracts/Profile/`, cited by a bundle; a changed bundle is a new contract
version, never an edit. A rule reading a pinned record is in
`ReferenceTargets.hs`, `TargetMeasures.hs` or behind `ReleaseAdmission.hs`.
The admission flow is `AdmissionDryRun.hs`. A new refusal goes in `Refusal.hs`
and `door/service.schema.json`. Tests go in the concept's `*Checks.hs`.
Governs: docs/invariants.md, ADR 0023, 0058.

**Add a transition kind.** `transitionDispatchTable` in
`Transition/Dispatch.hs`, its rules in `Transition/Rules.hs`, and
`TransitionCommit.hs`; tests in `door/test/TransitionChecks.hs`. Governs:
ADR 0028, 0030.
