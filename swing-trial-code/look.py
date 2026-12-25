"""python3 look.py <data dir> <rows dir> : what the drum stem does inside the
beat and across four beats, for the drummed takes; and every take's date."""
import json, sys, pathlib, numpy as np
import feel
from run import load, times, folded, data
sys.argv = [sys.argv[0], sys.argv[1], sys.argv[2], "/dev/null"]
rowsdir = pathlib.Path(sys.argv[2])
def acc(x, step, b, reach=.05):
    return np.array([x[max(0, int((q - reach) / step)):int((q + reach) / step) + 1].max(initial=0) for q in b])
for t in sorted(json.loads((data / "takes.json").read_text()), key=lambda r: (r["title"], r["start_s"])):
    a, z = t["start_s"], t["end_s"]; d8 = t["digest"].removeprefix("sha256:")
    f = np.load(rowsdir / f"{d8[:8]}-{int(a)}.npz"); x, step = f["rows"], float(f["step"])
    pu = times(load(t["digest"], "rhythm"), "pulse"); b = folded(pu[(pu >= a) & (pu < z)] - a)
    print(t["title"], d8[:4], int(a), int(z), t.get("date"))
    if d8[:4] not in ("c4f6", "76b1", "d188", "1859"): continue
    # snare and high-hat energy by place in the beat, 24 bins, a share of 100
    tm = np.arange(len(x)) * step; ph, _ = feel.phases(tm, b); i = (tm > b[0]) & (tm < b[-1]); y = x[:, 1]
    k = np.searchsorted(b, tm, side="right") - 1; ok = (k >= 0) & (k < len(b) - 1); g = np.diff(b)[np.clip(k, 0, len(b) - 2)]; ok &= g < 1.5 * np.median(np.diff(b))
    p = ((tm - b[np.clip(k, 0, len(b) - 1)]) / g)[ok]; h = np.histogram(p, 24, (0, 1), weights=y[ok])[0]
    print("  in beat", (100 * h / h.sum()).round(1).tolist())
    s, lo = acc(x[:, 1], step, b), acc(x[:, 0], step, b); s, lo = s / s.mean(), lo / lo.mean()
    for at in range(0, len(b) - 63, 64):
        print("  beat", at, f"{b[at]:.0f}s snare", [round(float(s[at:at + 64][m::4].mean()), 2) for m in range(4)], "kick", [round(float(lo[at:at + 64][m::4].mean()), 2) for m in range(4)])
