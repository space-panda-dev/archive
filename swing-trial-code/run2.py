"""python3 run2.py <data dir> <rows dir> <out.json>: round two. Changes from
round one, each made after seeing its table: swung sixteenths count as swing;
triplets are told from swing; tempo is read only where the tracker holds one
level (it was hopping by 4:3); the drum stem gives a second opinion on all
three, and the backbeat."""
import json, pathlib, sys, numpy as np
import feel
from run import load, times, folded, small, data
rowsdir, out = pathlib.Path(sys.argv[2]), sys.argv[3]

def peaks(x, step, gap=.05):
    """Hits: local tops well over the running level, `gap` seconds apart."""
    k = int(1 / step); base = np.convolve(x, np.ones(k) / k, "same")
    top = np.flatnonzero((x[1:-1] >= x[:-2]) & (x[1:-1] > x[2:]) & (x[1:-1] > base[1:-1] + 1.0 * x.std())) + 1
    keep = []
    for i in top:
        if keep and (i - keep[-1]) * step < gap:
            if x[i] > x[keep[-1]]: keep[-1] = i
        else: keep.append(i)
    return np.array(keep, int) * step

def call(s, s16):
    if s is None: return "?"
    if s["at"] >= .58 and s["sharp"] >= 2: return "triplets" if s["third"] >= .1 else "swung"
    if s16 and .60 <= s16["at"] < .74 and s16["sharp"] >= 2: return "swung16"
    return "straight" if .45 <= s["at"] <= .55 and s["sharp"] >= 2 else "?"

def level(beats, span=8, tol=.1):
    """Local tempo, only where within `tol` of the commonest level."""
    t = (beats[:-span] + beats[span:]) / 2; v = 60 * span / (beats[span:] - beats[:-span])
    l = np.log(v); c = np.array([(np.abs(l - q) < .04).sum() for q in l]); ref = np.median(l[np.abs(l - l[np.argmax(c)]) < .04])
    ok = np.abs(l - ref) < tol
    return t[ok], v[ok], float(np.exp(ref)), float(ok.mean())

def ends(t, v):
    n = max(4, len(t) // 5)
    A = np.polyfit(t - t[0], v, 1); res = v - np.polyval(A, t - t[0])
    return {"start": float(np.median(v[:n])), "end": float(np.median(v[-n:])), "drift": float(100 * (np.median(v[-n:]) / np.median(v[:n]) - 1)),
            "wobble": float(148.26 * np.median(np.abs(res - np.median(res))) / np.median(v))}

def by_lag(x, step, bpm, win=16, every=4, tol=.1):
    """Tempo without a beat tracker: the lag of four beats at which the hits
    best repeat, in windows, searched within `tol` of `bpm`."""
    k = np.hanning(9); x = np.convolve(x - x.mean(), k / k.sum(), "same"); w = int(win / step); t, v = [], []
    for s in range(0, len(x) - w, int(every / step)):
        a = x[s:s + w] - x[s:s + w].mean(); f = np.abs(np.fft.rfft(a, 2 * w)) ** 2; ac = np.fft.irfft(f)[:w]; ac = ac / (ac[0] + 1e-9) * w / (w - np.arange(w))
        lo, hi = int(240 / bpm / (1 + tol) / step), int(240 / bpm / (1 - tol) / step)
        i = lo + int(np.argmax(ac[lo:hi]))
        if i in (lo, hi - 1) or ac[i] < .15: continue
        y0, y1, y2 = ac[i - 1:i + 2]; i = i + .5 * (y0 - y2) / (y0 - 2 * y1 + y2 - 1e-12)
        t.append((s + w / 2) * step); v.append(240 / (i * step))
    return np.array(t), np.array(v)

def beat_accent(x, step, b, reach=.05):
    return np.array([x[max(0, int((q - reach) / step)):int((q + reach) / step) + 1].max(initial=0) for q in b])

res = []
print("title|rec|start|round2 swing|drum swing|drum at|bpm|held|drift|wobble|lag n|lag drift|lag wobble|median gap %|backbeat every 2/4/none|spans of every-4 (s)")
for t in sorted(json.loads((data / "takes.json").read_text()), key=lambda r: (r["title"], r["start_s"])):
    a, z = t["start_s"], t["end_s"]; rh = load(t["digest"], "rhythm")
    on, pu = (v[(v >= a) & (v < z)] - a for v in (times(rh, "onsets"), times(rh, "pulse")))
    f = np.load(rowsdir / f"{t['digest'].removeprefix('sha256:')[:8]}-{int(a)}.npz"); x, step = f["rows"], float(f["step"])
    b = folded(pu); hits = np.union1d(peaks(x[:, 0], step), peaks(x[:, 1], step))
    s, s16 = feel.swing(on, b), feel.swing(on, feel.divide(b, 2)); d, d16 = feel.swing(hits, b), feel.swing(hits, feel.divide(b, 2))
    T, V, ref, held = level(b); st = ends(T, V)
    lt, lv = by_lag(x.sum(1), step, ref); li = ends(lt, lv) if len(lt) >= 8 else None
    gap = float(np.median(np.abs(np.interp(lt, T, V) / lv - 1)) * 100) if li else None
    w = feel.backbeat(beat_accent(x[:, 1], step, b))
    kind = "".join("4" if q > nq and q > p else "2" if p > np_ and p >= q else "-" for _, p, q, np_, nq in w)
    spans, i = [], 0
    while i < len(kind):
        j = i
        while j < len(kind) and kind[j] == "4": j += 1
        if j - i >= 2: spans.append([round(float(b[int(w[i, 0])])), round(float(b[min(int(w[j - 1, 0]) + 32, len(b) - 1)]))])
        i = max(j, i + 1)
    r = {"title": t["title"], "digest": t["digest"], "start_s": a, "swing": call(s, s16), "drum": call(d, d16), "steady": st, "lag": li, "bpm": ref, "held": held,
         "gap": gap, "backbeat": kind, "every4": spans, "stem_rms": float(f["rms"]),
         "curve": [[round(float(p), 1), round(float(q), 1)] for p, q in zip(T[::4], V[::4])], "lagcurve": [[round(float(p), 1), round(float(q), 1)] for p, q in zip(lt, lv)]}
    res.append(r); g = lambda v, n=1: "-" if v is None else f"{v:.{n}f}"
    print("|".join([t["title"], t["digest"].removeprefix("sha256:")[:4], f"{a:.0f}", r["swing"], r["drum"], g(d and d["at"], 3), g(ref, 0), g(held, 2), g(st["drift"]), g(st["wobble"]),
                    str(len(lt)), g(li and li["drift"]), g(li and li["wobble"]), g(gap), "/".join(str(kind.count(c)) for c in "24-"), str(spans[:8])]))
json.dump(res, open(out, "w"))
