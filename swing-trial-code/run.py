"""python3 run.py <data dir> <out.json>: measure every known take. Reads only
the exported bank; rules were fixed before any real result was seen."""
import json, sys, pathlib, numpy as np
import feel
data, out = pathlib.Path(sys.argv[1]), sys.argv[2]
entries = {}
for e in data.glob("bank/**/entry.json"):
    j = json.loads(e.read_text())
    entries[(e.parent.parent.parent.parent.name, e.parent.parent.name)] = (e.parent, j)

def load(digest, extractor):
    return entries[(digest.removeprefix("sha256:"), extractor)]
def times(entry, name):
    d, j = entry
    return np.array([x["time"] for x in json.loads((d / j["outputs"][name]["file"]).read_text())], float)
def series(entry, name):
    d, j = entry; o = j["outputs"][name]; g = j["grids"][o["grid"]]
    assert o["dtype"] == "f32"
    return np.memmap(d / o["file"], dtype="<f4", mode="r").reshape(o["shape"]), g["hop"] / g["sample_rate"], g["first_centre"] / g["sample_rate"]

def folded(beats):
    """The beat at the octave between 80 and 160 BPM."""
    bpm = 60 / np.median(np.diff(beats))
    return feel.divide(beats, .5) if bpm >= 160 else feel.divide(beats, 2) if bpm < 80 else beats
def small(s):
    return None if s is None else {k: round(float(v), 4) for k, v in s.items() if not hasattr(v, "__len__")}

def measure(digest, a, z):
    rh = load(digest, "rhythm")
    on, pulse = times(rh, "onsets"), times(rh, "pulse")
    on, pulse = on[(on >= a) & (on < z)], pulse[(pulse >= a) & (pulse < z)]
    r = {"pulses": len(pulse), "onsets": len(on)}
    if len(pulse) < 32:
        return r
    b = folded(pulse)
    r["swing"] = small(feel.swing(on, b))
    r["swing16"] = small(feel.swing(on, feel.divide(b, 2)))
    m = (a + z) / 2
    r["halves"] = [small(feel.swing(on[(on >= x) & (on < y)], b[(b >= x) & (b < y)])) for x, y in ((a, m), (m, z))]
    ph, _ = feel.phases(on, b)
    r["hist"] = np.histogram(ph, 40, (0, 1))[0].tolist()
    s = feel.steadiness(b)
    r["steady"] = small(s)
    if s: r["curve"] = [[round(float(t - a), 1), round(float(v), 1)] for t, v in zip(s["t"][::8], s["bpm_curve"][::8])]
    mel, step, first = series(load(digest, "frames"), "melbands")
    lo, hi = int(max(0, (a - first) / step - 4)), int((z - first) / step + 4)
    acc = feel.accents(np.array(mel[lo:hi]), step, b - first - lo * step)
    w = feel.backbeat(acc)
    if len(w):
        kind = ["4" if f > nf and f > t else "2" if t > nt and t >= f else "-" for _, t, f, nt, nf in w]
        r["backbeat"] = "".join(kind)
        r["backbeat_at"] = [round(float(b[int(x)] - a), 1) for x in w[:, 0]]
    return r

if __name__ == "__main__":
    rows = []
    for t in json.loads((data / "takes.json").read_text()):
        rows.append({**{k: t.get(k) for k in ("title", "digest", "start_s", "end_s", "date")}, **measure(t["digest"], t["start_s"], t["end_s"])})
    json.dump(rows, open(out, "w"))
    f = lambda d, k, n=3: "-" if not d else f"{d[k]:.{n}f}"
    print("title|rec|start|bpm|at|sharp|share|early|third|halfA|halfB|at16|sharp16|drift%|wobble%|kept|backbeat")
    for r in sorted(rows, key=lambda r: (r["title"], r["start_s"])):
        s, h, st = r.get("swing"), r.get("halves") or [None, None], r.get("steady")
        print("|".join([r["title"], r["digest"].removeprefix("sha256:")[:4], f"{r['start_s']:.0f}", f(st, "bpm", 0), f(s, "at"), f(s, "sharp", 1), f(s, "share", 2),
              f(s, "early", 2), f(s, "third", 2), f(h[0], "at"), f(h[1], "at"), f(r.get("swing16"), "at"), f(r.get("swing16"), "sharp", 1),
              f(st, "drift_pct", 1), f(st, "wobble_pct", 1), f(st, "kept", 2), r.get("backbeat", "-")]))
