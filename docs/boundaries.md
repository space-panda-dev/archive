# Boundaries

How the parts depend on each other, what is left out on purpose, and where new
code goes. The terms are defined in [vocabulary.md](vocabulary.md).

## Who depends on whom

The boxes are concepts, not programs or machines. Nothing here decides how many
programs exist or where they run.

```
          Policy (declares; changes nothing itself)
             │ read
             ▼
          plan ── evaluates policy against evidence,
             │     lists actions with their reasons
             ▼
          apply ── acts through git-annex and enrichment tools,
             │     proposes archival changes
             ▼
 Annotation ─┐
 Review ─────┤
 Enrichment ─┼── proposes ──►  Door  ── commits ──►  archive (evidence)
 World ──────┘                                          │
     ▲                                                  │
     └───────────── read / project evidence ◄───────────┘

 Spool: outside; any of the above may use it, and it depends on none of them
```

What the picture means:

- **Door** understands the invariants; that is its job. It depends on none of
  the parts that propose changes. It checks policy revisions but never evaluates
  policy.
- **Enrichment**, **Annotation**, and **Review** change the archive only by
  proposing to Door.
- **Policy** declares; changing policy is itself a Door transition.
- **Plan** reads only the archive's evidence and policy. Facts from World are
  promoted into the archive first.
- **World** reads and projects evidence. Its only way to make something durable
  is a claim admitted through Door.
- **Spool** may be used by anything here and depends on none of it. Work done
  through Spool counts for nothing until its result is proposed to Door.
- **Tools outside this repository** (Spool, agent tooling) reach archive
  content only through an adapter from here, so disclosure is checked
  ([ADR 0016](decisions/0016-disclosure.md)).

These rules are documentation, not interfaces. Build an interface to enforce one
only when real code needs it. A dependency cycle created for convenience, such as
Door calling back into World, is a design error.

The decisions behind these boundaries: Archive stands alone
([ADR 0001](decisions/0001-archive-preserves-evidence.md)); one Door
([ADR 0002](decisions/0002-one-door.md)); Spool and languages
([ADR 0014](decisions/0014-boundaries-and-languages.md)).

## Commands (provisional)

```
door admit | transition          the only commands that change archival meaning
door transition (upgrade)        adopting a later, additive specification release
door serve --socket <path>       the same commands for applications, on a private socket
relay/relay.py --config <file>   Door's service, World's query and views, and derived media over HTTP, for the tailnet
enrich/media.py --root <dir> --digest <d> <file>
                                 waveform peaks and listening copies: regenerable derived media
enrich/media_backfill.py --archive <dir> --root <dir> [--dry-run]
                                 the same for every recording that lacks them (ADR 0129)
enrich/track_copies.py --archive <dir> --root <dir> [--bank <dir>] [--dry-run]
                                 small copies of the separated tracks that lack them (ADR 0135)
enrich/extract.py list | run <extractor|all> --content <file> --bank <dir>
                                 extract features into the regenerable feature bank (proposed)
enrich/remote.py put | work | collect
                                 the same, run by a Spool worker on another machine (proposed)
python -m enrich.bench validate | run | check <set>
                                 score note transcribers against a private evaluation set
python -m enrich.bench songs key | validate | run | check | try <set>
                                 score where songs start and end against the songs a person accepted
door verify                      full verification of HEAD and a fresh checkpoint; fails when history admits no further transition
archive init | status | doctor   setup, state, whole-archive check
archive-upgrade plan | apply       pinned operational specification plan and Door receipt (ADR 0126)
archive maintenance repack       coordinated packing of loose Git objects
archive maintenance prune-packed  coordinated Git loose-object cleanup
archive export [--since <commit>] the committed snapshot, or what was added after a commit
archive ls | show | current      reading
archive plan | apply             reconciling (may become top-level plan / apply)
archive views                    rebuilding browsable views (name unsettled)
enrich/enrich.py probe           count an Artifact's audio streams and propose the facts to Door
enrich/enrich.py detect          suggest an audio stream's spans and propose them to Door
enrich/enrich.py suggest         run a song finder on trial and propose its songs to a scratch archive only
enrich/enrich.py match           score a selection against each Work's linked occurrences and propose matches
enrich/enrich.py propose         read a recording's feature bank entries as claims and propose them to Door
python -m migration.legacy_sessions SNAPSHOT --archive ROOT --source-object ID --source-revision REV --operator ID --output DIR
                                 inventory legacy grouping and prepare a Door proposal, without admission
capture/capture.py import        admit a recorder card's new recordings as sessions, then enrich them
documents/documents.py ireal     import an iReal Pro playlist's charts, list link candidates, propose the operator's links
documents/documents.py transcription read    say what MIDI and Guitar Pro files hold, without an archive
documents/documents.py transcription import  admit MIDI and Guitar Pro files as documents
enrich/enrich.py align           place a chart's untimed claims on a recording's beats and chords
enrich/enrich.py align-notes     place a MIDI or Guitar Pro document's notes on a recording and propose them
enrich/enrich.py align-lyrics    force a lyric document onto a vocal stem and propose timed lyrics
```

`door serve --socket <path>` runs Door for one archive (the working
directory) on a Unix socket with owner-only permissions, in a directory closed
to other users ([ADR 0054](decisions/0054-door-service-for-applications.md)).
Each connection sends one line, `{"command": "admit" | "admit-dry-run" |
"transition" | "transition-dry-run", "proposal": <directory>}`, and receives
one line: `{"ok": true, "result": ...}` with exactly the JSON the command
prints, or `{"ok": false, "error": {"code": ..., "message": ...}}` with a
stable code ([ADR 0058](decisions/0058-door-refusal-codes.md)).
[`door/service.schema.json`](../door/service.schema.json) describes both lines. The service keeps the planning index
of the current HEAD in memory, takes the archive lock for every write like the
command line, and reloads when HEAD moved.

The [relay](../relay/README.md) carries Door's service and World's query to
the operator's browser over the tailnet
([ADR 0056](decisions/0056-tailnet-relay.md)). It turns a JSON proposal into a
proposal directory for the service, refuses content it did not stage and any
draft not naming the caller's agent, answers read-only SPARQL and World's
named views ([ADR 0082](decisions/0082-views-and-current.md)), and, on a relay
with a circle, serves bandmates what was disclosed to them
([ADR 0088](decisions/0088-bandmates.md)). It writes no archival state itself:
staged documents are operational until Door admits them
([ADR 0085](decisions/0085-documents-lyrics-rights.md)), and practice renders
and exports are regenerable files made by programs the operator installs on
its host ([ADR 0089](decisions/0089-practice-audio-and-exports.md)).
[`relay/openapi.json`](../relay/openapi.json) describes every route, answer,
and refusal code ([ADR 0060](decisions/0060-relay-interface-and-role.md)).

[`enrich/`](../enrich/README.md) holds enrichment
([ADR 0064](decisions/0064-derivation-runs.md)): tools that take files and
return plain results, and one adapter that reads the archive through
`archive export`, packages a result as a derivation run with its outputs, and
proposes them in one `door admit` batch. The first tool is the audio stream
probe ([ADR 0065](decisions/0065-audio-stream-facts.md)), which needs `ffmpeg`
and `ffprobe` and counts sample frames only by decoding them. The second is
the span detector ([ADR 0066](decisions/0066-span-suggestions.md)), which
needs `ffmpeg` and numpy, measures against a probed stream claim, and
suggests classed spans in integer samples from one fixed signal set. The
third is the work matcher
([ADR 0067](decisions/0067-matches-and-alignments-pin-runs.md)), which needs
`ffmpeg`, `ffprobe`, numpy, and scipy. The fourth is the window matcher
([ADR 0071](decisions/0071-essentia-cover-similarity.md),
[ADR 0072](decisions/0072-windowed-work-matches.md)), which needs Essentia
2.1b6.dev1438 and therefore CPython 3.14; `enrich/` and `capture/` run on that
interpreter, built from hash-pinned wheels. numpy, scipy, and Essentia are the
only libraries outside the standard library that `enrich/` uses, apart from
the bench below. The
detector's presets and the first matcher's score limit are the operator's to
calibrate; the window matcher's thresholds were fitted on the archive's own
accepted occurrences, and `enrich/calibrate_windows.py` checks them.

`enrich/bench/` is a tool for people changing the pipeline, not part of it:
it scores note transcribers, chords and song boundaries against evaluation sets kept outside the
repository, by digest, and records results beside them; it proposes nothing
and never reads or writes an archive (a song set is made from an export a
person saved). A song finder it scores can also be seen in Review, on a
scratch archive only (`enrich suggest`, [ADR 0132](decisions/0132-song-bench.md)'s
amendment). It runs under its own interpreter
(numpy, mir_eval, pretty_midi), and each variant under the one its
configuration names ([its README](../enrich/bench/README.md)).

`enrich/media.py` is different: it proposes nothing and never reads or writes
an archive. It makes waveform peaks and listening copies of a recording into a
derived-media root laid out by content digest
([ADR 0069](decisions/0069-derived-media.md)). That root is regenerable and
never admitted. The relay serves it read-only, by digest, to the operator's
login and to members the recording is disclosed to, for content World knows
as an Artifact's; it reads the layout from `enrich/derived.py` and the feature
bank through `enrich/bank.py`, and serves no original's bytes but an admitted
document's.

`enrich/extract.py` is like it: it proposes nothing and never reads or
writes an archive. It runs extractors, programs in any language that declare
what they read and write in a manifest
([ADR 0074](decisions/0074-extractor-contract.md)), and
files their features in the feature bank, regenerable state laid out beside
derived media by content digest
([ADR 0073](decisions/0073-feature-bank.md),
[format](feature-bank.md), [adding an extractor](adding-an-extractor.md)). `enrich/remote.py` hands one
extractor run to a Spool worker and files what comes back the same way
([ADR 0090](decisions/0090-extractor-runs-travel-through-spool.md)).
It needs only the standard library; each extractor brings its own
environment, named by configuration. Its graph is the few extractors one
content needs, run in order on one machine; handing a run to another machine
is Spool's job. Internal [composition](enrichment-composition.md) selects features and methods
through shared proposer input resolution (ADR 0120); callers and runners retain
execution. A claim made from features goes through the
adapter and Door like any enrichment result: `enrich propose`'s proposers
read the bank, never audio, and propose each one's claims with a derivation
run ([ADR 0079](decisions/0079-machine-harmony-claims.md)); they check each
claim with World's standard-library contract checks first, the one import
`enrich/` makes from `world/`.

[`documents/`](../documents/README.md) holds importers of outside documents,
one module per format ([ADR 0116](decisions/0116-ireal-charts.md)); the first
is iReal Pro. The second reads MIDI and Guitar Pro files and admits nothing yet
([ADR 0141](decisions/0141-grooves.md)). Like `capture/`, the first admits content (each chart verbatim) and reads
it into claims under a run, checking every draft with World's standard-library
checks first; standard library only.

[`capture/`](../capture/README.md) holds the native importer of new recordings
([ADR 0070](decisions/0070-capture-import.md)). `capture import` hashes a
directory of recorder files, skips content that is already an Artifact's,
groups the rest into sessions and sources with a recorder grammar (one named
module per recorder model; the first is the Zoom H4essential), and proposes
each session in one content-bearing `door admit` batch from a git-annex
staging repository. It then runs `enrich probe`, `enrich detect` on the
primary source, `enrich/media.py` on what it admitted, and last
`enrich match-windows` on each detection. `capture send`
runs where a card is read: it hashes and groups the card there, streams it
over ssh into an inbox on the archive machine, and runs `capture import` with
`--expect`, so the importer refuses anything that did not arrive as the
bytes hashed. It depends on
enrichment's adapter for reading the archive and staging content, and on
nothing else in the repository; it only reads its input.

World's answers are standard SPARQL results, and what each projection version
emits is declared in [`world/projection/`](../world/projection/6/projection.json)
as SHACL shapes; [`fixture/`](../fixture/README.md) holds synthetic records
and a builder that admits them through Door, so any client can build the same
archive ([ADR 0059](decisions/0059-world-read-contract.md)).

`door admit --proposal <directory> --dry-run` predicts the exact revisions an
admission would create without writing or transferring anything. The proposal
directory interface is accepted. Persistent admission commits each batch once
under the archive lock. A content-bearing batch obtains its declared content
from a configured staging remote and verifies it by hashing; the operator
accepted the real-content git-annex run as meeting the INV-5 gate for content
admission ([open questions](open-questions.md#door)), and the fixture builder,
enrichment, and the capture importer all propose such batches. Complete
retries return without transfer or mutation.
A specification upgrade is a `door transition` proposal of one
`archive.transition/specification_upgrade` record, written under the target
specification and authorized by the current revision of the active operator's
appointed person ([ADR 0068](decisions/0068-specification-upgrade.md)). Door
adopts only the release it carries, and only when that release is additive
for the archive's own; it takes the release's documents and bundles from its
own specification files, never from the proposal. One commit under the archive
lock adds the record, `spec/<version>/`, and the added bundles, and replaces
`archive.json` with the new version; a retry writes nothing, and no downgrade
exists. The command is the same everywhere, including `door serve`; running it
against the shadow or a real archive needs its own approval
([shadow runbook](shadow-runbook.md#specification-upgrade)).
`door transition --proposal <directory> --dry-run` likewise predicts accepted
retire/destroy transitions, validates durable version-2 batch order, and
reports the authorization and state fences that must be rechecked by the
persistent command. Without `--dry-run`, it rechecks those fences under the
archive lock and records the complete transition batch in one Git commit,
without invoking git-annex or staging unrelated files. It replays immutable
committed history to recover the
active operator, object heads, and retire/destroy state. Persistent mutation
pins the archive root and `.git` directories and spawns Git from the opened
`.git` directory through a small POSIX helper; pathname replacement cannot
redirect that child. It synchronizes installed records, the reachable local Git
object baseline, and the advancing ref, and reconciles journaled interrupted
record installations under the archive lock. A batch is built in a temporary
Git index; once its ref has advanced, reconciliation, in the committing process
or the next Door after a kill, refreshes the ordinary index to the commit only
while it still holds the journaled old commit's tree. Any other staged change
is left in place and refused. `archive init` also holds that
lock through its initial commit and synchronization barrier. Its durable
ownership journal can finish a fully installed, matching pre-ref initialization
after an interrupted commit; an incomplete layout or mismatched journal is
retained and refused for operator inspection. These mechanisms
do not yet establish a verified power-loss durability acknowledgement under
[ADR 0031](decisions/0031-power-loss-durability.md); filesystem power-loss
behavior needs validation. `archive maintenance prune-packed` is the first supported
operator maintenance command: it holds the archive lock, verifies each existing
pack, synchronizes the complete ref-reachable object baseline before pruning,
proves refs stayed unchanged, then verifies and synchronizes the resulting
baseline. It removes loose copies only; it does not create or replace packs.
The current Git seam refuses shallow or non-linear history
because it cannot yet prove a complete root-to-snapshot order; that is an
explicit incomplete-read boundary, not a claim that such repositories contain
no evidence.
Separate, well-named commands are preferred over one command that does
everything.

## Left out on purpose

These are not oversights. Each would be a large commitment made before any real
need, and each has a simpler path through the concepts above. Proposing one
requires a decision record that names the concrete need.

- a workflow engine, distributed scheduler, or Kubernetes-style controllers
  (Spool distributes work; plan and apply reconcile);
- a graph database, an RDF framework, or an ontology of everything (World uses
  existing engines and vocabularies);
- a home-made query engine for policy (clingo evaluates it);
- plugin or dependency-injection frameworks, a generic repository layer, an SDK,
  or a shared library across sibling projects;
- an event bus, a service mesh, speculative microservices, or daemons without a
  need;
- a universal media model;
- resistance to compelled disclosure, such as duress passwords or hidden
  volumes (a compelled disclosure is recorded; encryption at rest is
  git-annex's);
- a web application (the review app is a sibling project);
- compatibility layers for formats that do not exist yet;
- placeholder implementations that only make the repository look bigger.

A small repository is the goal. An obviously missing piece is better than a
misleading abstraction.

## Where new code goes

1. Name the concept it serves. If none fits, apply the
   [new-noun test](vocabulary.md#adding-a-noun) before creating anything.
2. Create a top-level directory for a concept only when it has real code with a
   contract. Concepts that are only documented stay in `docs/`.
3. Keep configuration and policy in separate files with separate names.
4. Keep regenerable state out of the source tree.
5. When porting from the V2 spike, translate its names into this vocabulary
   ([ADR 0015](decisions/0015-porting-from-v2.md)).
