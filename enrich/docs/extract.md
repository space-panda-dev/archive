# `extract.py`: running extractors

Code:

- [`bank.py`](../bank.py), [`extract.py`](../extract.py), [`remote.py`](../remote.py),
  [`extractors/`](../extractors/frames/extractor.json): The feature bank's format
  and reader, the runner that fills it, the same run through Spool on another
  machine
  ([ADR 0090](../../docs/decisions/0090-extractor-runs-travel-through-spool.md)),
  and the extractors ([what each writes](extractors.md);
  [ADR 0073](../../docs/decisions/0073-feature-bank.md),
  [ADR 0074](../../docs/decisions/0074-extractor-contract.md),
  [ADR 0075](../../docs/decisions/0075-stems-as-content.md))
- [`equivalence.py`](../equivalence.py): whether two devices' entries agree

```sh
enrich/extract.py list
enrich/extract.py run <extractor|all> --content <file> --bank <dir> [--digest sha256:<hex>] [--jobs n]
                  [--media-type <type>] [--from <extractor>/<output>] [--config <file>] [--program name=path]...
                  [--extractors <dir>]... [--dry-run] [--no-prefer] [--exact] [--region <start>:<end>:<rate>]
enrich/extract.py equivalence <extractor> --against <value> --content <file>... --bank <dir>
                  [--config <file>] [--program name=path]... [--extractors <dir>]... [--jobs n]
```

Runs extractors on one file and files their features in the feature bank,
regenerable state laid out by content digest beside derived media ([ADR 0073](../../docs/decisions/0073-feature-bank.md) and
[ADR 0074](../../docs/decisions/0074-extractor-contract.md)). It never
touches an archive and proposes nothing. Each extractor is a directory under
[`extractors/`](../extractors/frames/extractor.json) with a manifest and a
program in any language; the runner orders an extractor after the features
it needs, runs only what is missing, checks every output against the
manifest, and renames a complete entry into place. It prints each extractor's
`hit`, `ran`, `failed`, `blocked`, or `skipped` and exits 0 only when none
failed or was blocked. The content's media type is `--media-type`, or else
its suffix, or else, for a file whose name tells nothing (an archive's
`.blob` content), its first bytes (WAV, FLAC, Ogg, AIFF, MP3, Matroska,
MP4/QuickTime, JPEG, PNG, HEIC); a file none of these name is refused. `bank.py` reads entries back
(`bank.Bank(root).entry(digest, "frames").series("hpcp")`), and
`cover.py --bank <dir>` reads whole files' pitch-class profiles from it.

What each extractor writes is in [the extractors](extractors.md).

The format is [docs/feature-bank.md](../../docs/feature-bank.md); adding an
extractor is [docs/adding-an-extractor.md](../../docs/adding-an-extractor.md).
Entries are readable by their owner only: a stem carries the recording.

`--from stems/vocals` measures a stem as content: every extractor runs on it
unchanged, keyed by the stem's own digest and filed with the recording, after
the stems are made if they are missing. An extractor whose manifest `prefers`
a stem (`melody` prefers `stems/vocals`, then `stems-6s/vocals`) measures it without `--from` where
the bank already holds it, and the content otherwise, or where its measure of
the stem falls short of the preference's `at_least` (a vocal stem voicing
less than a fifth of its rows falls back to the mix), or, before it is
measured, where the preference's `probe` falls short (`f0-pesto` already
measured the stem, and fewer than 3% of its rows have a confidence of 0.5
or more: the stem is passed over unmeasured, under `probed_over`); `--no-prefer` measures
the content, and `bank.Bank.default_entry` reads back whichever was made. `stems` runs only where the operator
configures Demucs's interpreter (`--program demucs-python=<path>`, or
`programs` in `--config`); `run all` elsewhere skips it and says so. The other
model extractors are the same: `stems-6s` runs only with `stems-6s-python`
(Demucs's interpreter again will do; naming it apart keeps a second
separation out of `run all` until it is wanted), `notes-basic-pitch` with
`basic-pitch-python`, the two `f0` trackers with `f0-python`, and the learned
beat and chord extractors only where their interpreters and model files are
configured (`beatthis-python`, `beatthis-checkpoint`, `jiang-python`,
`jiang-repo`, `chordino-python`), `talk-vibe` only with `vibe-python` and
`vibe-model`, and `asr-whisper` only with `whisper-cli` and `whisper-model`. Each checks its model files against the
digests its parameters pin and refuses others. The Essentia `chords`
extractor is retired: its entries stay readable
([retired extractors](../../docs/feature-bank.md#retired-extractors)).

`--region <start>:<end>:<rate>` limits the run to `[start, end)` samples of
the content at its stream rate ([ADR 0112](../../docs/decisions/0112-bulk-import-at-scale.md)):
the runner cuts that region once to FLAC (ffmpeg from `--program ffmpeg=`,
else `PATH`), checks the cut holds exactly those samples, and files region
entries keyed by `archive-feature-bank-key/2`, needs made over the same
region ([regions and requests](../../docs/feature-bank.md#regions-and-requests)).
Which regions are a recording's song regions, and what each mode makes
eagerly, is [`regions.py`](../regions.py): song spans from head song
occurrences, else selections, else the detector's `music` suggestions, else
`structure/playing`, the first source with any winning whole; each widened by
10 s, snapped to whole seconds and merged under 30 s apart; in `songs` mode
the extractors whose recorded cost is above 0.05 s per audio-second run over
those regions and the rest whole (`regions.plan`). `bank.ask` files a bank
request for an entry nothing holds yet.

## A stem is a stem: `equivalence` and `--exact`

`stems` declares `apply.device` `cpu`, `mps` and `cpu-inductor` interchangeable
([ADR 0090's amendment](../../docs/decisions/0090-extractor-runs-travel-through-spool.md#amendment-2026-10-19-a-stem-is-a-stem);
[format](../../docs/feature-bank.md#interchangeable-entries)). Each device's
stems keep their own key; where the configured device's are missing, the
other's answer every reader (practice audio, preferred inputs, the
proposers) once the bank holds a passing **equivalence record** for the pair
whose software matches them. The runner and `remote.py put` then count them
as made (`hit`, `stands_in_for` the configured key), so a recording
separated on the Mac is not separated again on the laptop; `run --exact` and
`put --exact` ask for the configured key alone.

`equivalence stems --against mps --content <clip>...` makes the record: for
each test input it makes or finds both devices' stems (one this machine
cannot make must already be in the bank, made elsewhere and collected), runs
`notes-basic-pitch` over each side's `vocals` and `bass` and `f0-pesto` over
each side's `vocals`, and files the measured agreement (note F1, f0
difference in cents, voicing agreement) against the manifest's thresholds, with each stem's largest
sample difference and signal-to-difference ratio as evidence. It prints, for each measure, the value that decides it (note F1 pooled over
every input's notes, voicing over every voiced row, the pitch difference by
the worst input) and the worst single input's, and exits 0 when the record passes, 1 when it
fails (it is filed either way, and lets nothing stand in), and 2 when no
record could be made. A measure with nothing to compare on every input fails:
the inputs must hold notes on the bass. `f0-pesto` compares only the vocals:
on the bass stems of two whole rehearsals (2026-10-19) its confidence never
passed 0.13, so the note builder voices no bass row and there is nothing to
compare. An
upgrade of torch or demucs on either side is a reason to measure again:
lookup honours only a record naming the software the entry was made with.

`cpu-inductor` runs htdemucs's network (`stems.htdemucs_core`, everything
between the spectrogram and the mask) compiled by PyTorch's inductor on the
CPU; the spectrogram, mask and inverse stay in eager PyTorch. It needs a C++
compiler where it runs (`CXX`, else `g++`), whose version its entries record
as `c++`, and compiles once per process (seconds after the first, from
inductor's cache). It is the laptop's cheapest way to separate (round 2 of
[ADR 0112](../../docs/decisions/0112-bulk-import-at-scale.md)):
configure `{"stems": {"apply": {..., "device": "cpu-inductor"}}}` and run
`equivalence stems --against cpu` (and `--against mps`) so the entries
already made stand in. `enrich backfill` then gives each
stems copy one thread and one core (`backfill.DEVICE_SETTINGS`; a
configured `backfill.extractors.stems` setting still wins). Set
`TORCHINDUCTOR_CACHE_DIR` to a directory that persists, or every process
compiles again after the default cache in the temporary directory is emptied.

## The model extractors' interpreters

Each is a virtual environment of its own, never the archive's. The versions
are the ones the manifests pin; each program checks its model file's digest
before loading it, and refuses another version of its library.

- `demucs-python` and `stems-6s-python`: `demucs==4.1.0`, `torch`,
  `huggingface_hub`, `pyyaml`, `numpy`. The weights are fetched by revision
  from the Hugging Face hub once and cached (`HF_HOME`); with
  `HF_HUB_OFFLINE=1` only the cache is read.
- `basic-pitch-python`: `basic-pitch==0.4.0` installed with `--no-deps`, then
  `onnxruntime`, `librosa`, `resampy`, `scipy`, `numpy`, `mir_eval`,
  `pretty_midi`, and `setuptools<81` (resampy imports `pkg_resources`).
  Basic Pitch's own dependencies name TensorFlow, which is never used (the
  model is its `nmp.onnx`) and, at 2.14, fails to import beside numpy 2.
- `f0-python`: `torch` (the CPU build), `torchcrepe==0.0.24`, and
  `pesto-pitch==2.0.1`; both trackers' weights ship in their wheels. PESTO's
  checkpoint is a pickle, loaded only after its digest matches.
