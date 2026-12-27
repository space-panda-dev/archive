# Map

Archive keeps durable evidence in a Git/git-annex repository. **Door** is the
only writer: every change to archival state is a proposal that Door admits or
transitions (INV-2, [ADR 0002](docs/decisions/0002-one-door.md)). Everything else
reads an archive through `archive export`, or proposes to Door. **World**
projects an export into a disposable RDF store; the **relay** carries Door,
World and derived media to the operator's browser; **enrich** runs machine
tools and proposes their claims.

Open the map of the area you are changing, not all of them. Each says what
its files hold, which tests cover it, what governs it, and the steps of its
common tasks. Find a symbol a map names with `rg -n '<name>' <folder>`.

## Where each part lives

| Folder | What | Read |
|---|---|---|
| `door/`, `archive/` | Haskell: the writer, and the commands that create and read an archive | [door/MAP.md](door/MAP.md) |
| `spec/` | the contract copied into every archive, one directory per version | [door/MAP.md](door/MAP.md#spec) |
| `world/` | the RDF projection, SPARQL, named views | [world/MAP.md](world/MAP.md) |
| `relay/`, `music/` | HTTP for the browser; what saved measurements say about the music | [relay/MAP.md](relay/MAP.md) |
| `enrich/` | probe, detect, match, align, the feature bank, backfill, derived media, the bench | [enrich/MAP.md](enrich/MAP.md) |
| `capture/` | imports a recorder card as sessions, then runs enrich | [capture/README.md](capture/README.md#code-and-tests) |
| `documents/` | importers of iReal Pro charts, MIDI and Guitar Pro files | [documents/README.md](documents/README.md) |
| `migration/`, `shadow/` | V2 records and legacy sessions into proposals, the specification upgrade command, shadow runs, scratch archives | [migration/MAP.md](migration/MAP.md) |
| `fixture/` | a synthetic published archive for any client's tests | [fixture/README.md](fixture/README.md) |
| `deployment/`, `flake.nix`, `fleet.toml` | packages, the release image, what a host must supply | the comments in each |
| `scripts/` | `check.py` (`make check`), `ci_tests.py` (CI's test shards), `prove.py` (`wf prove`), `nix_cache.py` (publishes CI's Haskell package) | the docstring of each |
| `docs/` | [vocabulary](docs/vocabulary.md), [invariants](docs/invariants.md), [decisions](docs/decisions/README.md), [open questions](docs/open-questions.md), [backlog](docs/backlog.md); `docs/proposals/` holds proposed contract bundles and plans | search it (AGENTS.md) |

## Tests

`wf suites` lists the suites; [.workshop.toml](.workshop.toml) defines them,
with what each needs, measures and covers. A tier is a suite's measured time.

- One suite: `wf check world`. Arguments after `--` reach the test runner:
  `wf check enrich -- -p test_bank.py` (one module), `-k <substring>` (one
  Python test), `wf check haskell -- -p proposalChecks` (one Haskell check).
- `enrich`, `world` and `haskell` are the longest: run one module while
  working. An unchanged tree is answered from cache.
- The Python suites that need Door build it first, and there a skipped test
  fails. `enrich` and `capture` run on the Essentia interpreter. `bench` and
  `bench-horn` need private data that only the x86-64 laptop has.
- Without wf: `make check`, `make test`.

## Common tasks

- Add or bump an extractor: [enrich/MAP.md](enrich/MAP.md#common-tasks)
- Add a contract or claim type, change a Door rule, add a transition kind:
  [door/MAP.md](door/MAP.md#common-tasks)
- Add a World view of a claim: [world/MAP.md](world/MAP.md#common-tasks)
- Add a relay route: [relay/MAP.md](relay/MAP.md#common-tasks)

## Do not read whole

| Path | Instead |
|---|---|
| `spec/contracts/sha256-*.json` (one-line bundles) | `rg -l '"<contract id>"' spec/contracts`, or the catalog `spec/<version>/contracts.json` |
| `spec/archive-spec.md` | `rg -n '^##' spec/archive-spec.md`, then the section |
| `spec/<version>/archive-spec.md` | `git diff --no-index` between two versions for what changed |
| `relay/openapi.json` | `python3 -c` with `json` on `["paths"]["/route"]` |
| `world/tests/fixtures/*.json`, `fixture/content/*` | [world/README.md](world/README.md#tests) and [fixture/README.md](fixture/README.md) say how each was made |
| `docs/port-ledger.md`, `docs/feature-bank.md` | `rg -n '<unit or extractor>'` in it |
| `flake.lock`, `dist-newstyle/`, `cabal.project.local` | not source; never edit by hand |
