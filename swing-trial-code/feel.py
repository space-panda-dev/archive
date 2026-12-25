"""Swing, half-time and steadiness from beats, onsets and mel bands the bank
already holds. Trial code: pure functions of numpy arrays."""
import numpy as np


def steadiness(beats, span=8):
    """Tempo at the start and end, drift, and wobble around that drift.
    Local tempo is over `span` beats, so a single misplaced beat barely moves
    it. Beats are cut where an interval is over 1.5 or under 0.67 medians."""
    beats = np.asarray(beats, float)
    if len(beats) < 4 * span:
        return None
    gaps = np.diff(beats)
    med = np.median(gaps)
    ok = (gaps > med / 1.5) & (gaps < med * 1.5)
    t, bpm = [], []
    for i in range(len(beats) - span):
        if ok[i:i + span].all():
            t.append((beats[i] + beats[i + span]) / 2)
            bpm.append(60 * span / (beats[i + span] - beats[i]))
    if len(t) < 2 * span:
        return None
    t, bpm = np.array(t), np.array(bpm)
    slope, icept = np.polyfit(t - t[0], bpm, 1)
    fit = slope * (t - t[0]) + icept
    n = max(span, len(t) // 5)
    first, last = np.median(bpm[:n]), np.median(bpm[-n:])
    return {"bpm": float(np.median(bpm)), "start_bpm": float(first), "end_bpm": float(last),
            "drift_pct": float(100 * (last / first - 1)),
            "wobble_pct": float(100 * np.sqrt(np.mean((bpm - fit) ** 2)) / np.median(bpm)),
            "kept": float(ok.mean()), "t": t, "bpm_curve": bpm}


def phases(onsets, beats):
    """Each onset's place in its beat, 0 to 1, for beats of ordinary length."""
    beats, onsets = np.asarray(beats, float), np.asarray(onsets, float)
    i = np.searchsorted(beats, onsets, side="right") - 1
    good = (i >= 0) & (i < len(beats) - 1)
    i, o = i[good], onsets[good]
    gap = beats[i + 1] - beats[i]
    ok = gap < 1.5 * np.median(np.diff(beats))
    return ((o - beats[i]) / gap)[ok], o[ok]


def divide(beats, by):
    """The grid with `by` pulses a beat (2), or every other beat (0.5)."""
    beats = np.asarray(beats, float)
    if by == 0.5:
        return beats[::2]
    return np.interp(np.arange(0, len(beats) - 1 + 1e-9, 1 / by), np.arange(len(beats)), beats)


def swing(onsets, beats, width=0.025):
    """Where the offbeat falls. `at` is its place in the beat (0.5 straight,
    0.667 a triplet shuffle), `ratio` long to short, `sharp` how far that
    peak stands over the mean density of the beat's middle, `early` the share
    of notes near the first sixteenth (high means sixteenth syncopation, not
    swing). A constant lag of onsets against beats is removed first."""
    p, _ = phases(onsets, beats)
    if len(p) < 60:
        return None
    near = np.where(p > 0.5, p - 1, p)
    near = near[np.abs(near) < 0.12]
    lag = float(np.median(near)) if len(near) > 15 else 0.0
    p = (p - lag) % 1
    grid = np.linspace(0, 1, 201)[:-1]
    d = np.abs(p[:, None] - grid[None])
    d = np.minimum(d, 1 - d)
    dens = np.exp(-0.5 * (d / width) ** 2).sum(0) / (width * np.sqrt(2 * np.pi)) / len(p)
    mid = (grid >= 0.42) & (grid <= 0.76)
    k = np.flatnonzero(mid)[np.argmax(dens[mid])]
    at = float(grid[k])
    inside = (p > 0.15) & (p < 0.85)
    return {"n": len(p), "at": at, "ratio": at / (1 - at), "lag": lag,
            "sharp": float(dens[k] / max(dens[(grid > .15) & (grid < .85)].mean(), 1e-9)),
            "share": float((np.abs(p - at) < 0.05).mean()),
            "early": float(((np.abs(p - 0.25) < 0.05).sum()) / max(inside.sum(), 1)),
            "third": float(((np.abs(p - 1 / 3) < 0.04).sum()) / max(inside.sum(), 1)),
            "density": dens}


def accents(mel, frame_s, beats, lo=22, hi=40, reach=0.07):
    """The rise of the high mel bands at each beat: snare and cymbal hits."""
    x = np.log(np.maximum(mel[:, lo:hi], 1e-7)).mean(1)
    rise = np.maximum(np.diff(x, prepend=x[0]), 0)
    tm = np.arange(len(x)) * frame_s
    out = np.zeros(len(beats))
    for j, b in enumerate(beats):
        a, z = np.searchsorted(tm, [b - reach, b + reach + frame_s])
        out[j] = rise[a:z].max() if z > a else 0
    return out


def backbeat(acc, window=32, step=8):
    """How often the backbeat lands, per window of beats: strengths of the
    patterns repeating every 2 beats and every 4, each over what shuffling
    the same accents gives. every-4 without every-2-only is half-time (or a
    tempo counted twice too fast: the two are one thing to a machine)."""
    rng = np.random.default_rng(0)
    rows = []
    for s in range(0, len(acc) - window + 1, step):
        a = acc[s:s + window]
        a = (a - a.mean()) / (a.std() + 1e-9)
        def power(v):
            f = np.abs(np.fft.rfft(v)) / len(v)
            return f[window // 2] , f[window // 4] * np.sqrt(2)
        two, four = power(a)
        null = np.array([power(rng.permutation(a)) for _ in range(100)])
        rows.append((s, two, four, *np.quantile(null, .95, axis=0)))
    return np.array(rows)
