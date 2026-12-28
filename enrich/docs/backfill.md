# `enrich backfill`

Code:

- [`backfill.py`](../backfill.py): the command and its plan
- [`backfill_queue.py`](../backfill_queue.py): its jobs, and the pool that runs them
- [`backfill_proposals.py`](../backfill_proposals.py): probing, proposing and World, and `--follow`
- [`regions.py`](../regions.py): song regions, and what each mode makes over them

```sh
enrich/enrich.py backfill --archive <dir> --bank <root> [--config <file>]
    [--mode songs|eager|on-demand | --songs | --eager | --on-demand] [--cores <n>] [--memory-gb <n>] [--spool "<spool> --dir <dir>"] [--commit [--follow [--follow-seconds <s>] [--leave-running]]] [--retry-failed]
    [--proposers <name,...>] [--world-store <dir> [--world-python <python>] [--conformance-python <python>] [--conformance-workers <n>]]
    [--log <file>] [--staging <annex>] [--door door] [--archive-command archive]
```

Fills the feature bank for every recording and proposes what it holds
([ADR 0112](../../docs/decisions/0112-bulk-import-at-scale.md); the code is
`backfill.py`). It is a dry run unless `--commit`. With `--commit` it
probes the audio and video Artifacts `propose --all` lists as unprobed,
plans, runs the plan, proposes `--all` (dry run, commit, and a rerun that
must answer `unchanged`), and, with `--world-store`, refreshes World and
checks its conformance after the extractor pool drains. Revision SHACL checks
use up to four processes, bounded by `--cores`; `--conformance-workers` explicitly
overrides this final-stage budget. At most twice that many revision graphs are
queued, while context, domain and records graphs remain serial. A dry run probes and proposes with `--dry-run` and
runs no extractor. A part of a session's later source (a twin kept beside its
take, [ADR 0070's amendment](../../docs/decisions/0070-capture-import.md))
is left out and counted in the log: each take is analysed once, from the
session's first source.

**Usable first** ([ADR 0112's amendment](../../docs/decisions/0112-bulk-import-at-scale.md#amendment-2026-10-20-usable-first-the-rest-in-the-background)).
Each unit is in the **fast tier** (it measures the content itself, prefers
no feature, needs only fast units, and costs at most `fast_above`, 0.2:
`rhythm`, `tonal`, `chords-jiang`, `chords-chordino`, `structure`) or the
**background** (stems and what measures them). The fast tier runs over every
recording first, then `propose --all` (`usable` event: every recording has
its chords, beats, key, tuning and sections admitted; with `--world-store`,
World is refreshed then too); no background job starts before. The
background goes by recording: song recordings, then the most recently
admitted, then the rest; a bank request goes ahead of both tiers, with what
it waits for, and is removed once its entry is made. Background proposals
run in batches, at most every `propose_every_seconds` (900). `done` carries
`time_to_usable_s` and `time_to_done_s`; the dry run's projection carries
`time_to_usable_hours` and `time_to_done_hours`.

**Nothing new, nothing run** (ADR 0112, amendment of 2026-12-22). A
`propose --all` that finds nothing new records what it read (the archive's
commit, the bank's entries, the configuration, the proposers and the code) in
`<bank>/proposed.json`, operational and deletable. A start that finds the same
says `proposals current` and proposes nothing. A `--follow` rescan exports the
archive only when its commit has moved, content that was missing has arrived,
or a probe failed.

**`--follow`** keeps the pool running: new requests every `poll_seconds`,
new admissions every `rescan_seconds` (600), until SIGTERM or SIGINT or
`--follow-seconds`. In `songs` mode a rescan also takes up songs marked,
rejected or guessed since on the recordings it has (`Planning.revise`,
logged as `songs changed`): what is new is planned, what has not started and
is no longer a song's is `dropped`, and what runs goes on. A request is planned only when the key this
configuration gives it is the request's own (as `bank.ask` computes it);
otherwise the asker reads with other parameters, and the request is
reported and kept: the relay's `bank_parameters` must be the configuration's
`parameters`.

**Stopped** by a signal, `--follow` starts nothing more and waits for the
running jobs. With `--leave-running` it leaves them running, noted in
`<bank>/left-running.json`, and ends; the next start takes them on, or stops
those whose extractor or parameters have changed. The unit must then not kill
its children (`KillMode=process`). A `propose --all` under way ends after the
recording it is on (ADR 0112, amendment of 2026-12-26).

**The plan.** For every Artifact with an audio stream claim whose content
is here, each unit of the configuration (an extractor on the content, or
`--from` a file feature of it; by default the 0.0.10 set: `stems`,
`rhythm`, `tonal`, `chords-jiang`, `chords-chordino`, `structure`,
`f0-pesto` on `stems/vocals`, `melody`, then `tonal` on `stems/bass`,
`f0-pesto` on `stems/bass` and `notes-basic-pitch` on `stems/bass`) that
the bank lacks, read through `bank.Bank` as every reader reads it, so an
entry made on another device counts once a passing equivalence record lets
it stand in ([a stem is a stem](extract.md#a-stem-is-a-stem-equivalence-and---exact)).
The bank is the ledger: a rerun over an unchanged archive and bank plans
nothing. Bank requests (`requests/`, [regions and requests](../../docs/feature-bank.md#regions-and-requests))
are planned first, in every mode; a request for a measure of a stem plans
the stem over the same region too, and one for content that is not a
recording here, or for an extractor version not installed, is reported and
left. A unit that failed before (its
failure record is beside the entry) is held until `--retry-failed`; one
whose program is not configured here is held and said to be. What
measures a feature, or prefers one (`melody`), waits for the job that makes
it over the same region; a unit whose preference has a probe (`melody`)
also waits for the probe's measure (`f0-pesto` on the vocal stem), which
`unit_order` places first.

**Modes** (`regions.plan`). `eager` makes every unit of every recording,
whole. `songs` makes the cheap units whole and an expensive unit (recorded
cost above `expensive_above`, 0.05 CPU-seconds per audio-second) over each of
the recording's song regions (`regions.regions_for`: song occurrences,
selections and the newest suggestions' `music` spans together, less what a
person rejected; `structure/playing` read from the bank only where there are
none of these), one `extract.py run --region` job per region, filing
region entries; one region that is the whole recording (a recording
selected end to end) is made whole instead, so readers of whole entries
find it and a routed unit may go to its worker; a recording with no song
regions leaves it for on demand. `enrich propose` tries whole entries first
and uses `RegionView` for region fallback where a whole read lacks features.
The relay serves region file features through `Practice.regional` and keyed
lookup; other reads retain their own whole-entry behavior.
A unit on a file feature goes where that feature is made: whole once the
stems are made whole, else over the regions they are made over. A region,
or any span inside one already made, counts as made (`bank.covering`).
`on-demand` makes only what is requested. A unit routed to Spool runs here
when it is over a region: a Spool task carries no region yet.

**The pool.** Each extractor runs in copies of `threads` each (its own
fixed `threads` parameter where it has one, as `chords-jiang` does), as
many as the cores hold at the cores each copy is reserved (`cores`, what it
really uses: `chords-chordino` 1 though its `threads` parameter is 3,
`chords-jiang` 2, `notes-basic-pitch` 3 though held to one thread) and
bounded by `memory_gb` per copy (`layout`; a job also reserves
`memory_gb_per_hour` per hour of its audio: `chords-jiang` 0.8 since its
version 2, which version 1's 11.4 GB on a 93-minute recording made 6); every copy is an `extract.py
run` of its own with `OMP_NUM_THREADS` and its kin set to its threads. Ready
jobs go in `Job.priority` order (requests, fast, background; then the
recording's place; then what others wait for, such as `stems`). The
earliest ready job holds the queue when it does not fit, so narrow jobs
never starve a wide one.

**Spool.** With `--spool`, a unit whose extractor is routed there
(`"route": "spool"`) and needs no other feature is put with `remote.py put`
at most `spool_in_flight` (2) at a time in the queue's order, and collected
every `poll_seconds`; its dependents start once it is filed. With
`overflow` (on by default), free cores here take routed work the worker is
not holding. A task the spool fails for good, or that could not be put,
runs here; so does every task with the spool once nothing has been filed
for `local_when_away_seconds` (songs 1800, eager 900, on-demand 600; no
mode waits for ever) plus the oldest task's expected time (`remote_cost`
times its audio), and nothing more is put for that long. An extractor's
`remote_parameters` are what it is put with (for `stems` on the Mac, its
`apply` with `device` `mps`): the worker's entries then have another key
and count here only as stand-ins, so the backfill refuses to start unless
they differ only in the interchangeable parameter and the bank holds a
passing equivalence record for the pair; a worker entry that still does not
stand in (made with other software than the record names) is made here.

**The configuration** is `extract.py`'s file; its optional `backfill`
object holds `units` (a list of `[extractor]` or `[extractor, feature]`),
`extractors` (per extractor `threads`, `cores`, `memory_gb`, `memory_gb_per_hour`, `cost`,
`remote_cost`, `route`, `remote_parameters`, `tier`, `transport`), `expensive_above`,
`fast_above`, `load_factor`, `poll_seconds`, `memory_reserve_gb`,
`local_when_away_seconds`, `spool_in_flight`, `overflow`,
`propose_every_seconds` and `rescan_seconds`. The recorded costs default to
the cost gate's baseline of 2026-10-20 on the x86-64 laptop (CPU-seconds
per audio-second of one pass; `remote_cost` is the Mac's measured end to
end 0.223, WavPack, two tasks at once). The
runner ignores the object.

**Output.** One JSON line per event on standard output (cut at 400
characters) and, whole, appended to `--log`: the plan (jobs by unit, what
is already made, held, deferred, over regions and requested, and the
projection: audio hours,
compute hours here and on workers, time to usable and to done, and seconds
per audio-second), each job as it is `ran` or `failed` (with its tier),
`usable` each time the fast tier's proposal has run, requests planned,
made and removed, and `made` (audio seconds made per wall second, when the
first background job started, CPU seconds per audio second by extractor).
The last line is `done`. It exits 0 when nothing failed and 1 otherwise.
Run it as a low-priority unit ([the shadow runbook](../../docs/shadow-runbook.md#filling-the-feature-bank)).
