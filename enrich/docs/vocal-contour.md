# Provisional vocal contour and note candidates

`vocal-contour` version 2 is an audio-only alternative for a separated vocal
line. It retains PESTO's stable landing targets and voicing, reads RMVPE on
moving regions, and uses automatic RWBD boundary proposals for repeated-pitch
articulations. It takes no chart, MIDI, supplied lyric text, key, or beat grid.
The same mechanism therefore works on an original or improvised recording
without a reference document. A vocal stem can still contain harmony and
instrument bleed; neither its label nor a boundary proposal proves lead-voice
identity or a correct note.

The extractor runs fixed 20-second targets, pitch context from each target's
start for up to 30 seconds for PESTO, and a separate 30-second context beginning
five seconds earlier (clamped at the recording start) for RMVPE and RWBD, which
share one run of RMVPE. Tail model contexts are zero-padded to 30 seconds; their decoded and padded
lengths and PCM digests are both recorded. A quiet context is turned up before
the models hear it, as [`f0-pesto` does](../../docs/feature-bank.md), and its gain
is recorded. PESTO alone decides what is voiced and held, so RWBD runs only on
a target with a voiced run of at least seven rows, and RMVPE only on one of those
or one with a voiced row that is not held; elsewhere neither could change the reading, and the
window's `rmvpe` and `rwbd` say it was not run. Only actual target audio contributes
notes. Region windows start relative to the supplied region, so a
region is not declared equivalent to a whole-recording run. Window edges and
short runs remain limitations, recorded in `provenance`. The continuous
fractional pitch, held mask, voicing and articulation proposals remain in the
bank beside the lossy note reading. Unresolved moving regions receive an
explicitly uncertain note interpretation rather than disappearing as silence.

For this method, notes proposer version 6 rounds measured A440 pitch to the
nearest MIDI step, half to even, and records a zero-adjustment tuning policy.
It does not select or subtract a `tonal` estimate. No cents are emitted without
a selected tuning claim (ADR 0086); the stored contour and its practice audio
remain unchanged. Selecting another tuning grid is a separate, explicit reading.

The operator provisions the existing `${f0-python}` runtime and model sources;
this program installs and downloads nothing. Set the `vocal-contour`
parameters in the usual extractor configuration: `rmvpe_source`,
`rosvot_source`, `rmvpe_weights`, `rwbd_weights`, and the two source-tree
`*_code_sha256` digests (the extractor's `code_digest` defines them). Weight
pins are declared in its manifest; changed sources or weights are refused.
Missing configuration fails explicitly. Code and weight provenance are
separate; this repository distributes neither external model source nor
weights and makes no claim that a code licence licenses its checkpoint.

With that configuration and an existing vocal stem:

```sh
python3 enrich/extract.py run vocal-contour --content /path/to/recording \
  --bank /path/to/bank --from stems/vocals --config /path/to/models.json
python3 enrich/enrich.py propose --archive /path/to/archive \
  --artifact urn:uuid:RECORDING --bank /path/to/bank \
  --config /path/to/models.json --proposers notes
```

The registered `notes` proposer version 6 selects this reading when its entry
has explicitly been measured on `stems/vocals`; otherwise its existing
PESTO/MELODIA path remains available. It records the stem, feature entry,
provenance file, software and tuning inputs. It preserves repeated pitches
and performed onset/offset samples, without running the legacy octave-fold,
bleed-deletion or same-pitch-bridge rules afterward; only notes where
`talk-vibe` hears talk are left out
([ADR 0146](../../docs/decisions/0146-no-notes-where-people-talk.md)). This is a choice of
analysis mechanism, not a ranking or adoption of archived claims.

For a configured preferred vocal method, declare `vocal-notes` production
in the normal capture/backfill composition. It uses this same notes builder
and refuses the legacy melody fallback; cached stems are reused. The complete
policy example is in [enrichment composition](../../docs/enrichment-composition.md#configured-vocal-note-production).
The existing `notes` method remains available to unconfigured installations.

For unattended capture or backfill, include
`["vocal-contour", "stems/vocals"]` in that flow's
`composition.features` and `notes` in its `attempt` list, with the same
model parameters and configured interpreter. External models are not added
to an unconfigured installation's default job set.

Door admits timed note candidates. World's existing `written_rhythm` view
then derives written durations against an explicitly selected audio-derived
meter reading; it does not move the sounded note times. A viewer may select
that exact reading for a provisional lead sheet while retaining alternatives.
No Work-level composition, lyric underlay, adopted lead sheet or transcription
accuracy is implied by successful extraction or engraving.
