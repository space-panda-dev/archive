# 0146. CI publishes the Haskell package it built, signed

Status: accepted (operator, by merging, 2026-12-27); built with this record;
amends [ADR 0117](0117-ci-builds-haskell-once-and-runs-suites-side-by-side.md),
which kept the built package inside GitHub's CI cache

A host that deploys Archive builds the Haskell package again and runs
`cabal test all` again, although CI has just done both for the same
derivation. On 2026-12-27 the build step of a deployment that changed this
package took 7 minutes 10 seconds on the laptop that serves the real archive.

## Decision

**A push to `main` publishes the package.** After the `archive` job, `ci.yml`'s
`publish` job signs the package and adds it to one GitHub release, tagged
`nix-cache`, which `nix` reads as a binary cache
(`scripts/nix_cache.py`). The release is a prerelease and never the latest one;
it is not a version of Archive, and `release.yml` does not react to its tag.

**Only the package**, in its parts (programs, data, documentation), and anything
it needs that cache.nixos.org lacks. The Python tools are assembled from sources and published wheels in seconds.

**The signing key is a secret of the `nix-cache` environment**, which only
`main` may use, so no pull request can sign. Only the last step of the job sees
it. Without the key the job publishes nothing and says so.

**A host decides for itself.** Publishing changes no host. One that trusts the
key may reuse the package; any other builds it as before.

## Consequences

- Whoever holds the key can sign any Nix package, not only Archive's, for a
  host that trusts it. The key must not be used for anything else, and a leak
  means removing its public half from those hosts.
- The package is public, as its source is.
- A deployment that starts before the job has finished builds the package
  itself.
- Nothing is pruned. A release holds 1,000 files, six for each version of the
  package, so more than 150 versions.

## Alternatives considered

- **Cachix, or a Cloudflare R2 bucket.** Each needs another account or a
  storage credential; a release needs neither.
- **Serving it from a host.** Only what that host built is there, and here it is
  the host that builds.
- **Skipping the tests in the deployed build.** It would be another derivation,
  so CI would build it as well, and the compile would remain.
