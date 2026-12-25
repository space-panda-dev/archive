"""python3 stem_rows.py <takes.json> <inventory.json or map.json> <out dir>
Runs beside the bank. For each take, two rows every 5 ms from the saved drum
stem: the rise of the low band (kick) and of 1.5-7 kHz (snare). `map.json` is
{digest: path of drums.flac}. ffmpeg and numpy only; no model."""
import json, pathlib, subprocess, sys, numpy as np
RATE, HOP, N = 22050, 110, 1024
takes, where, out = json.load(open(sys.argv[1])), json.load(open(sys.argv[2])), pathlib.Path(sys.argv[3])
out.mkdir(parents=True, exist_ok=True)
fr = np.fft.rfftfreq(N, 1 / RATE); win = np.hanning(N).astype("f4")
bands = [(fr > 30) & (fr < 130), (fr > 1500) & (fr < 7000)]
for t in takes:
    a, z = t["start_s"], t["end_s"]
    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-threads", "1", "-ss", str(a), "-t", str(z - a), "-i", where[t["digest"]],
                          "-ac", "1", "-ar", str(RATE), "-f", "f32le", "-"], stdout=subprocess.PIPE, check=True).stdout
    x = np.frombuffer(raw, "<f4"); x = np.concatenate([np.zeros(N // 2, "f4"), x, np.zeros(N, "f4")])
    count = (len(x) - N) // HOP; rows = np.zeros((count, 2), "f4"); last = None
    for s in range(0, count, 4096):
        i = np.arange(s, min(count, s + 4096))
        m = np.log1p(100 * np.abs(np.fft.rfft(x[i[:, None] * HOP + np.arange(N)] * win, axis=1))).astype("f4")
        prev = np.vstack([m[:1] if last is None else last, m[:-1]]); last = m[-1:]
        for b, band in enumerate(bands):
            rows[i, b] = np.maximum(m[:, band] - prev[:, band], 0).mean(1)
    name = f"{t['digest'].removeprefix('sha256:')[:8]}-{int(a)}.npz"
    np.savez_compressed(out / name, rows=rows, step=HOP / RATE, rms=float(np.sqrt(np.mean(x ** 2))))
    print(name, count, flush=True)
