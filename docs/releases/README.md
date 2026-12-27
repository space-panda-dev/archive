# Specification releases

[spec/VERSION](../../spec/VERSION) names the current version. Each version
keeps its own directory in `spec/`, because an archive cites the version it was
written under and carries that version's text
([ADR 0025](../decisions/0025-versioned-json-ld-contexts.md),
[ADR 0057](../decisions/0057-specification-contract-catalogs.md)). A released
version never changes and is never deleted.

## When to cut a version

**Cut a version when an archive is about to adopt it, not once per contract
change.** The operator says when: adopting one is their step
([archive upgrade](../archive-upgrade.md)). Changes that are ready before then
wait together and leave in one version. A version costs a full copy of the
specification and an upgrade; 0.0.13, 0.0.14 and 0.0.15 were cut within seven
hours, and each paid it.

**A change waits in `docs/proposals/`, not in `spec/`.** Put its bundles in
`docs/proposals/<adr>-contracts/`, as
[ADR 0064](../decisions/0064-derivation-runs.md)'s waited in
[0064-contracts](../proposals/0064-contracts), and its specification text in
`docs/proposals/<adr>-<name>-spec.md`. Two reasons:

- Door installs `spec/archive-spec.md` into archives as
  `spec/<current version>/archive-spec.md`, both at `archive init` and at a
  specification upgrade. Text added there early would reach archives under a
  version number that was released without it, and `archive-upgrade` would then
  find the two copies different. Until a version is cut, the file stays a byte
  copy of the current version's.
- `make check` refuses a bundle in `spec/contracts/` that no version's catalog
  lists, and a released catalog is frozen.

## Cutting a version

`<v>` is the new version. Where a file means "the current version" it reads
`spec/VERSION`, or in Haskell `archiveVersion`; do not add its number anywhere
else. A version number written out means that version for good: a rule it
introduced, or an upgrade from it.

1. **Decisions.** Each waiting change has an accepted
   [decision record](../decisions/README.md).
2. **Bundles.** Move each draft to `spec/contracts/sha256-<digest>.json`, in
   RFC 8785 canonical bytes, named by their SHA-256.
3. **The version's directory**, `spec/<v>/`:
   - `VERSION`: the number and a newline;
   - `contracts.json`: the previous catalog, its `spec` changed, plus the new
     bundles. An upgrade only adds
     ([ADR 0068](../decisions/0068-specification-upgrade.md)), so keep every
     earlier entry;
   - `context.jsonld`: the previous context, plus any new terms;
   - `archive-spec.md`: the previous text with its `Version:` line changed and
     the waiting text merged in.
4. **The current copies.** Copy `spec/<v>/VERSION` to `spec/VERSION` and
   `spec/<v>/archive-spec.md` to `spec/archive-spec.md`.
5. **Door's version.** `archiveVersion` in `door/src/Archive/Door/Layout.hs`.
   If the version adds core context terms or an entity kind, or changes the
   layout, say from which version beside the earlier ones: `releasedSince` in
   `Contracts/Context.hs`, `Types.hs` and `Layout.hs`.
6. **The package.** In `archive.cabal`, list `spec/<v>/context.jsonld` and
   `spec/<v>/contracts.json` under `data-files`. An installed Door finds only
   what is listed.
7. **Each new contract.** Door's rules and tests, the member list in
   `AgentRules.hs` and `world/circle.py` if it applies, World's projection,
   recheck (`world/contract_graphs.py`) and projection revision, and a step
   that cites it in `fixture/plan.json` or `world/tests/fixtures/plan-0010.json`.
   Tests fail for a contract the fixture or World does not cover.
8. **The deployment descriptor**, `deployment/release.json`, which the fleet
   reads. It is data, so generate it from the repository root once steps 2 to 4
   are final:

   ```sh
   python3 - > /tmp/release.json <<'EOF'
   import json, sys
   sys.path.insert(0, '.')
   from migration import upgrade
   version = open('spec/VERSION').read().strip()
   pins, digest = upgrade.release(version)
   print(json.dumps({'targetSpecification': version, 'targetReleaseDigest': digest,
                     'targetContracts': pins}, indent=2))
   EOF
   mv /tmp/release.json deployment/release.json
   ```
9. **World's export fixtures**, `world/tests/fixtures/door-world-chain-*.json`.
   A World test requires them to be at the current version. Capture all three
   from one `door-test` run, as [world/README.md](../../world/README.md)
   ("Tests") says.
10. **Release notes.** Write `docs/releases/<v>.md`: what changed, any order
    in which World and Door must be deployed, and a link to
    `spec/<v>/archive-spec.md`. Add it to the list below.
11. **Checks.** `make check`, then the suites `haskell`, `world`, `migration`,
    `fixture` and `upgrade-package`.

Cutting a version upgrades no archive and deploys nothing.

## Releases

Notes begin with 0.0.10; an earlier version links its text. 0.0.1 and 0.0.2
kept no copy of theirs.

- [0.0.15](0.0.15.md): Door no longer judges music
- [0.0.14](0.0.14.md): notes by track, and a groove's bars
- [0.0.13](0.0.13.md): a key by its tonic and third
- [0.0.12](0.0.12.md): capture starts
- [0.0.11](0.0.11.md): editing lead sheets, and exports
- [0.0.10](0.0.10.md): harmony, form, lead sheets, notes, rights, and exports
- Text only: [0.0.9](../../spec/0.0.9/archive-spec.md),
  [0.0.8](../../spec/0.0.8/archive-spec.md),
  [0.0.7](../../spec/0.0.7/archive-spec.md),
  [0.0.6](../../spec/0.0.6/archive-spec.md),
  [0.0.5](../../spec/0.0.5/archive-spec.md),
  [0.0.4](../../spec/0.0.4/archive-spec.md),
  [0.0.3](../../spec/0.0.3/archive-spec.md)
