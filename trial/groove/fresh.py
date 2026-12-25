"""Read notes from separated tracks with instrument-specific models (Xavier Riley's, MIT).

nice -n 19 python fresh.py PLAN OUT WEIGHTS [minutes]
PLAN: [{"name", "start", "end", "stems": {"bass": path, "other": path}}]; seconds, from the item's own start.
WEIGHTS holds filobass_20000_iterations.pth, guitar-fl.pth and piano.pth from huggingface.co/xavriley/midi-transcription-models.
Needs torch, librosa, audioread, torchlibrosa, matplotlib, mido and github.com/xavriley/piano_transcription_inference (master), and ffmpeg.
Writes OUT/<name>.<reader>.json ([onset, offset, midi, velocity]) and .npz (onset and frame strength, 100 a second, 88 keys
from midi 21). An item already read is left as it is. Reads only."""
import json, os, subprocess, sys, time
from pathlib import Path
import numpy as np
import torch
_load = torch.load; torch.load = lambda *a, **k: _load(*a, **{**k, "weights_only": True})   # a downloaded model may hold numbers, not code
# These files also hold plain number arrays, which torch does not know by itself. Anything else is still refused.
_rebuild = np._core.multiarray._reconstruct
torch.serialization.add_safe_globals([(_rebuild, "numpy.core.multiarray._reconstruct"), _rebuild, np.ndarray, np.dtype,
                                      *{type(np.dtype(t)) for t in ("f2", "f4", "f8", "i4", "i8", "u1", "?")}])
from piano_transcription_inference import PianoTranscription

RATE = 16000
KIND = "Regress_onset_offset_frame_velocity_CRNN"
READERS = {"bass-filobass": ("bass", "filobass_20000_iterations.pth"), "other-guitar": ("other", "guitar-fl.pth"), "other-piano": ("other", "piano.pth")}


def decode(path, start, end):
    cut = (["-ss", str(start)] if start else []) + (["-to", str(end)] if end else [])
    run = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-threads", "1", "-i", path, *cut, "-ac", "1", "-ar", str(RATE), "-f", "f32le", "-"], capture_output=True, check=True)
    x = np.frombuffer(run.stdout, "<f4").copy(); loud = np.percentile(np.abs(x), 99.5) if len(x) else 0
    return x * (.5 / loud) if loud > 1e-4 else x      # quiet recordings are turned up before reading


def main():
    plan, out, weights = json.loads(Path(sys.argv[1]).read_text()), Path(sys.argv[2]), Path(sys.argv[3])
    limit = float(sys.argv[4]) * 60 if len(sys.argv) > 4 else 1e9; began = time.time(); out.mkdir(parents=True, exist_ok=True)
    torch.set_num_threads(int(os.environ.get("THREADS", "4")))
    for reader, (stem, file) in READERS.items():
        model = None
        for item in plan:
            to = out / f"{item['name']}.{reader}.json"
            if to.exists() or stem not in item["stems"]: continue
            if time.time() - began > limit: print("time is up"); return
            model = model or PianoTranscription(KIND, device="cpu", checkpoint_path=str(weights / file), segment_samples=10 * RATE, batch_size=4)
            t = time.time(); x = decode(item["stems"][stem], item.get("start") or 0, item.get("end")); made = model.transcribe(x, None); o = made["output_dict"]
            np.savez_compressed(to.with_suffix(".npz"), onset=o["reg_onset_output"].astype("f2"), frame=o["frame_output"].astype("f2"))
            notes = [[round(float(n["onset_time"]), 4), round(float(n["offset_time"]), 4), int(n["midi_note"]), int(n["velocity"])] for n in made["est_note_events"]]
            to.write_text(json.dumps(sorted(notes))); print(item["name"], reader, len(notes), "notes", f"{len(x) / RATE:.0f}s audio in {time.time() - t:.0f}s", flush=True)


if __name__ == "__main__": main()
