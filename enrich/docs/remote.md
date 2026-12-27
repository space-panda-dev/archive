# `remote.py`: the same run on another machine, through Spool

```sh
enrich/remote.py put <extractor> --content <file> --bank <dir> --spool "<spool> --dir <spool dir>" [--config <file>] [--transport wavpack|flac]
enrich/remote.py work [--config <file>]          # the Spool capability program, on the worker
enrich/remote.py collect --bank <dir> --spool "<spool> --dir <spool dir>" [--config <file>]
```

For a machine that runs an extractor better than the bank's own, such as
`stems` on a Mac's GPU ([ADR 0090](../../docs/decisions/0090-extractor-runs-travel-through-spool.md);
the task format is in [the feature bank format](../../docs/feature-bank.md#through-spool)).
`put` puts one task per missing entry, keyed as a local run would be, with
the content attached; `collect` takes the files each result names, checks
them as the runner checks its own, files the entry, and collects the task.
Both use the spool locally (`--spool` is the command and its leading
arguments; prefix `sudo -u <account>` for a spool another account owns),
because Spool's remote `put` carries no attachments. They need Spool 0.0.4
(result attachments) on the spool's host and on the worker, and a grant made
with `--max-result-bytes` (a recording-hour's stems are about 1 GB). Only an
extractor that needs no other feature travels.

The link to the worker is the slowest step, so `--transport` (the
backfill's `transport` setting, `wavpack` for `stems`) sends the content's
first audio stream in a lossless encoding instead of its bits, when it
decodes on this machine to exactly the content's samples
(`remote.make_transport`): a rehearsal's 32-bit float WAV goes as WavPack at
about 73% of its size; FLAC holds integer samples only. The answer's
`transport` says what travelled and why the content did instead. The stems
coming back are 16-bit FLAC already (about 0.18 MB per audio-second).

On the worker, `work` runs under any Python 3 (it uses only the standard
library), with a configuration naming the programs as `extract.py`'s does;
the parameters come from the task. The bank's side names the device:

```json
{"parameters": {"stems": {"apply": {"shifts": 0, "split": true, "overlap": "0.25", "segment": null,
  "device": "mps", "normalise": "chunk mean and standard deviation, as demucs.api.Separator.separate_tensor"}}}}
```

and the worker's Spool configuration offers the capability:

```json
{"max_concurrent": 2, "renew_seconds": 30,
 "env": {"PATH": "<ffmpeg's directory>:/usr/bin:/bin", "HOME": "<home, for the model cache>", "HF_HUB_OFFLINE": "1"},
 "capabilities": {"archive-extractor.stems@1": {
   "exec": "<Demucs's python>", "args": ["<archive>/enrich/remote.py", "work", "--config", "<worker.json>"],
   "timeout_seconds": 7200, "max_payload_bytes": 65536, "max_output_bytes": 1048576,
   "max_result_attachment_bytes": 2000000000}}}
```

where `worker.json` is `{"programs": {"demucs-python": "<Demucs's python>"}}`.
Two at once lets one task's files travel while the other separates; each
task runs in its own directory, so they share nothing but the GPU.
`spool work --via "ssh <spool host>" --config <that file> --follow` then
separates whatever the bank puts. The worker's copy of the extractor must be
the bank's version; a task it would key otherwise is refused for good.
