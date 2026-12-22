# 0131. The same written bar in another take is a named view

Status: proposed, 2026-12-22; built with this record, as one more named view
under [ADR 0082](0082-views-and-current.md). Merging it accepts it.

A person comparing two takes of a song wants to change from one to the other
and stay on the same bar. Which bar of take B is bar n of take A?

**The evidence already exists.** `enrich align`
([ADR 0116](0116-ireal-charts.md)) places a Work's chart on a recording and
asserts timed meter layers whose bars each name the written bar they were
`placed` from ([ADR 0083](0083-form-and-work-meter.md)). Two takes placed from
one chart share its bar numbers. **What is missing is the rule** that joins
them: a repeated bar is played several times, takes differ in how many
choruses they play, and a client that joined them itself would have its own
rule, which ADR 0082 decided against.

[ADR 0113](0113-editing-lead-sheets.md)'s passage alignment is accepted and
not yet installed. It is a claim, for copying a corrected passage from one
take to another. Following along by ear needs less, and needs no claim.

## Decision

**`archive.view/bar_counterparts` version 1** answers: where is each bar of
this take played in another take placed from the same chart? The bar found is
the first one's **counterpart**.

- **Subject:** `from` and `to`, each the exact pin of a timed meter layers
  claim. The caller names both, since no rule chooses a current meter (ADR
  0082). They may be about one recording, as two takes in one rehearsal are.
- **Parameters:** `from_layer` and `to_layer`, each 0 by default.
- **Both must pin one exact untimed meter revision, the chart.** Otherwise the
  bars share no numbering: `bars` is empty and `why` says so. Two revisions
  of one chart are two charts, because a correction may move bars.
- **The n-th playing of a written bar is paired with the n-th.** `basis` is
  `same_count` when both takes play that bar equally often. It is `counted`
  when they do not: one take added or left out a playing, nothing says which,
  and the pair may be another pass's.
- **A bar with no counterpart has `to` null and a `why`.** It is never given a
  neighbouring bar's.
- **`precision` is the less precise of the two placements**, in ADR 0113's
  words and read as it reads form spans: a person's placement is
  `approximate`, a machine's `rough`. Each side repeats its `alignment`, with
  its `max_error_samples` when the claim states one.

```json
{"from": {"source": {"id": "…", "revision_id": "…"}, "stream": {"…": "…"}, "sample_rate": 48000,
          "chart": {"…": "…"}, "alignment": {"method": "…"}, "precision": "rough"},
 "to": {"…": "…"},
 "chart": {"id": "…", "revision_id": "…"}, "precision": "rough",
 "bars": [
   {"from": {"bar": 8, "start_sample": 768000, "end_sample": 864000},
    "written": {"layer": 0, "bar": 0}, "playing": 2, "playings": {"from": 2, "to": 3},
    "to": {"bar": 9, "start_sample": 912000, "end_sample": 1003200}, "basis": "counted"},
   {"from": {"bar": 9, "start_sample": 864000, "end_sample": 960000},
    "written": {"layer": 0, "bar": 1}, "playing": 2, "playings": {"from": 2, "to": 1},
    "to": null, "why": "the other take plays this written bar fewer times"}]}
```

**Inside a bar, a client keeps the fraction of the bar.** The view says
nothing finer, and nothing about the samples no bar covers, such as an intro
the chart lacks.

**The answer is for listening.** It is computed when asked and never stored,
and no claim may be copied through it. Copying waits for the passage
alignment, which states what it knows about its own anchors.

## Consequences

- A take needs a placed chart: `enrich align`, or a person's meter layers
  naming their written bars. A song with no chart, or a take the aligner
  refused, has no counterparts, and the client says so.
- Correcting a chart's meter makes a new revision, so every take must be
  placed again before its bars compare with a newly placed one.
- When the passage alignment is installed, a later version of this view may
  prefer a person's or a machine's alignment to counting.

## Alternatives considered

- **The same second, or the same proportion of the take.** Neither is a bar.
- **The n-th bar of each take.** An intro or a dropped bar shifts every bar
  after it, and nothing in the answer would show it.
- **Counting bars inside form spans mapped to the same section and passes**
  (ADR 0113), for takes with no placed chart. Two machine meters may count a
  section differently, so the count itself needs evidence. Left until
  someone has such spans and no chart.
- **Aligning the two recordings' audio.** It would serve songs with no chart,
  but it is a machine's claim, needs the uninstalled passage alignment, and
  its method is unmeasured
  ([backlog, label transfer](../backlog.md#step-0-bulk-import-at-scale-adr-0112)).
- **Refusing when the counts differ.** Takes often differ by a chorus, and
  the first choruses usually do correspond. The answer says which pairs rest
  on counting instead.
- **Choosing each take's meter claim here.** That would be the first current
  rule for meter, which ADR 0082 leaves unsupported.
