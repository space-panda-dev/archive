"""Find the bars a part keeps coming back to in a list of notes, and score a groove against a known one. Needs numpy.

Notes are [onset, offset, midi] in seconds; beats and downbeats are seconds. A groove is
{"bars": L, "div": sixteenths in a beat (3 for triplets), "m": beats in a bar, "notes": [[bar, place, length, midi, sureness]],
 "at": [first bar of each repeat], "times": repeats, "cover": share of the song's sounding bars it explains, "agree": 0..1}.
"""
import json, sys
from collections import Counter
from math import gcd
import numpy as np

DIV = 4


def bar_starts(beats, downs):
    """Beat index of every full bar, and the beats in a bar."""
    i = [int(np.argmin(np.abs(beats - t))) for t in downs]
    gaps = np.diff(i); gaps = gaps[gaps > 0]
    if not len(gaps): return [], 4
    m = int(np.bincount(gaps).argmax())
    return [a for a, z in zip(i, i[1:]) if z - a == m], m


def on_grid(notes, beats, starts, m, div=DIV):
    """Each bar's notes as (place, length, midi) in sixteenths. The part's usual lateness is removed first; an off
    sixteenth may be swung as far as a triplet, so it is rounded from its own usual place."""
    if not len(notes): return [[] for _ in starts], 0.0, .5
    n = np.asarray(notes, float); x = np.interp(n[:, 0], beats, np.arange(len(beats))) * div
    z = np.interp(n[:, 1], beats, np.arange(len(beats))) * div
    even = np.abs((x + 1) % 2 - 1) < .4                      # near an eighth: these say how late the part sits
    lag = float(np.median(((x + 1) % 2 - 1)[even])) if even.sum() > 8 else 0.
    x -= lag; z -= lag
    frac = x % 2; off = frac[(frac > .7) & (frac < 1.6)]
    swing = float(np.median(off)) if len(off) > 8 else 1.
    where = {}
    for j, s in enumerate(starts):
        for q in range(m): where[s + q] = (j, q)
    bars = [[] for _ in starts]
    for a, b, p in zip(x, z, n[:, 2]):
        pair, f = divmod(a, 2)
        q = int(pair) * 2 + (0 if f < swing / 2 else 1 if f < (swing + 2) / 2 else 2)
        at = where.get(q // div)
        if at: bars[at[0]].append((at[1] * div + q % div, max(1, int(round(b - q))), int(round(p))))
    return bars, lag, swing / 2


def alike(a, b):
    """Two blocks' likeness: a shared place counts .5, the same note name there .35 more, the same octave the rest."""
    if not a and not b: return 0.
    pa, pb = {}, {}
    for q, p in a: pa.setdefault(q, set()).add(p)
    for q, p in b: pb.setdefault(q, set()).add(p)
    same = sum(.5 + .35 * bool({p % 12 for p in pa[q]} & {p % 12 for p in pb[q]}) + .15 * bool(pa[q] & pb[q]) for q in pa if q in pb)
    return 2 * same / (len(pa) + len(pb))


def closest(a, b, moves):
    """The best likeness of block b to a, and how many half steps b was moved to get it. With `moves`, a riff that follows
    the chords counts as the same riff; a moved match counts a little less."""
    best, by = alike(a, b), 0
    if moves and a and b:
        pa = {}; [pa.setdefault(q, []).append(p) for q, p in a]
        gaps = Counter(x - p for q, p in b for x in pa.get(q, ()))
        for d, n in gaps.most_common(4):
            if d % 12 and n >= 3:
                v = alike(a, [(q, p + d) for q, p in b]) - .05
                if v > best: best, by = v, d
    return best, by


def vote(bars, m, L, group, div=DIV, keep=.5, single=False, settle=True):
    """The notes most of the repeats share. `group` holds [first bar, half steps to move it]."""
    votes = Counter(); longs = {}; places = Counter()
    usual = Counter(d % 12 for _, d in group).most_common(1)[0][0]       # write it where it is played most often
    home = Counter(d for _, d in group if d % 12 == usual).most_common(1)[0][0]
    if not settle: home = 0
    group = sorted((i, d - home) for i, d in group); at = [i for i, _ in group]
    for i, d in group:
        seen = set()
        for k in range(L):
            for q, long, p in bars[i + k]:
                key = (k, q, p + d)
                if key not in seen: votes[key] += 1; longs.setdefault(key, []).append(long)
                if (k, q) not in seen: places[k, q] += 1
                seen |= {key, (k, q)}
    out = []
    for (k, q), v in sorted(places.items()):
        if v / len(at) < keep: continue
        here = {key[2]: c for key, c in votes.items() if key[:2] == (k, q)}; name = Counter()
        for p, c in here.items(): name[p % 12] += c
        first = max((c, p) for p, c in here.items() if p % 12 == name.most_common(1)[0][0])[1]     # the usual name, then its usual octave
        for p, c in here.items():
            if p == first or not single and c / len(at) >= keep: out.append([k, q, int(np.median(longs[k, q, p])), p, round(c / len(at), 2)])
    return sorted(out), group


def find(bars, m, div=DIV, near=.65, lengths=(1, 2, 4), least=4, keep=.5, prefer=.05, moves=True, single=False):
    """The block of 1, 2 or 4 bars with the most and closest repeats, voted note by note. None if nothing comes back.
    `single` allows one note at a place, as a bass plays."""
    size = m * div; best = None; sounding = sum(bool(b) for b in bars)
    for L in lengths:
        flat = [[(k * size + q, p) for k in range(L) for q, _, p in bars[i + k]] for i in range(len(bars) - L + 1)]
        for phase in range(L):
            at = [i for i in range(phase, len(flat), L) if len(flat[i]) >= 2 * L and all(bars[i + k] for k in range(L))]
            if len(at) < least: continue
            n = len(at); S = np.zeros((n, n)); D = np.zeros((n, n), int)
            for x in range(n):
                for y in range(x): S[x, y], D[x, y] = closest(flat[at[x]], flat[at[y]], moves); S[y, x], D[y, x] = S[x, y], -D[x, y]
            near_by = S >= near; value = (S * near_by).sum(1) + .01 * ((D == 0) & near_by).sum(1)
            s = int(value.argmax()); group = [s] + list(np.flatnonzero(near_by[s]))
            # A riff may sit on a few chords, as in a blues. A shape on any chord at all ("root, root, root") says too little.
            usual = [d for d, _ in Counter(int(D[s, g]) % 12 for g in group).most_common(3)]
            group = [g for g in group if D[s, g] % 12 in usual]
            if len(group) < max(least, 2): continue
            agree = float(np.mean([S[s, g] for g in group if g != s])); cover = len(group) * L / max(sounding, 1)
            value = agree * cover ** .5 + prefer * (L > 1) + prefer * (L > 2) - .001 * phase
            if best is None or value > best[0]: best = (value, L, [(at[g], int(D[s, g])) for g in group], agree, cover)
    if best is None: return None
    _, L, group, agree, cover = best; out, group = vote(bars, m, L, group, div, keep, single)
    while L > 1:                 # four bars that say the same two bars twice are two bars
        half = [[(k % (L // 2) * size + q, p) for k, q, _, p, _ in out if k // (L // 2) == h] for h in (0, 1)]
        if alike(*half) < .95: break
        L //= 2; out = [x for x in out if x[0] < L]; group = [(i + e, d) for i, d in group for e in (0, L)]
    return {"bars": L, "div": div, "m": m, "notes": sorted(out), "at": [i for i, _ in group], "moved": [-d for _, d in group],
            "times": len(group), "cover": round(cover, 2), "agree": round(agree, 2)}


def halves(bars, m, g, div=DIV, single=False):
    """Do the odd and the even repeats, read apart, give the same groove? 1 is always. Needs no known groove, but a reader
    that makes the same mistake every time also scores well here."""
    group = list(zip(g["at"], g.get("moved") or [0] * len(g["at"])))
    if len(group) < 6: return None
    a, b = ({"bars": g["bars"], "m": m, "div": div, "notes": vote(bars, m, g["bars"], [(i, -d) for i, d in x], div, single=single, settle=False)[0]} for x in (group[::2], group[1::2]))
    return score(a, b)["note"] if a["notes"] and b["notes"] else 0.


def at_places(bars, beats, starts, m, L, plays, div=DIV, single=False):
    """What the reader heard where the groove is known to be played: this tests the reader without the finder."""
    at = [int(np.argmin(np.abs(beats[starts] - t))) for t in plays]
    at = sorted({i for i, t in zip(at, plays) if abs(beats[starts[i]] - t) < .3 and i + L <= len(bars)})
    if not at: return None
    out, group = vote(bars, m, L, [(i, 0) for i in at], div, single=single)
    return {"bars": L, "div": div, "m": m, "notes": out, "at": at, "moved": [0] * len(at), "times": len(at), "cover": round(len(at) * L / len(bars), 2), "agree": None}


def from_strength(g, onset, beats, starts, lag, swing, low=21, fps=100, keep=.25, single=True):
    """The groove's notes read again from a reader's onset strength (frames x keys), averaged over every repeat first,
    so that a note too faint in any one bar can still show. `lag` and `swing` are what on_grid gave."""
    div, m, L = g["div"], g["m"], g["bars"]; idx = np.arange(len(beats)); V = np.zeros((L, m * div, onset.shape[1])); n = 0
    for i, moved in zip(g["at"], g.get("moved") or [0] * len(g["at"])):
        if i + L > len(starts): continue
        n += 1
        for k in range(L):
            q = np.arange(m * div); x = starts[i + k] * div + q + lag + np.where(q % 2, swing * 2 - 1, 0)
            c = np.round(np.interp(x / div, idx, beats) * fps).astype(int); w = max(2, int(fps * np.median(np.diff(beats)) / div / 3))
            for d in range(-w, w + 1): W = onset[np.clip(c + d, 0, len(onset) - 1)]; best = W if d == -w else np.maximum(best, W)
            V[k] += np.roll(best, -moved, 1)
    V /= max(n, 1); out = []
    for k in range(L):
        for q in range(m * div):
            v = V[k, q]; top = int(v.argmax())
            for p in ([top] if single else np.flatnonzero((v >= .6 * v.max()) & (v >= np.r_[0, v[:-1]]) & (v >= np.r_[v[1:], 0]))):
                if v[p] >= keep: out.append([k, q, 1, int(p) + low, round(float(v[p]), 2)])
    places = sorted({(k, q) for k, q, *_ in out}); flat = [k * m * div + q for k, q in places] + [L * m * div]
    until = {pq: flat[i + 1] - flat[i] for i, pq in enumerate(places)}
    return {**g, "notes": [[k, q, until[k, q], p, v] for k, q, _, p, v in out]}


def score(found, true, near=0):
    """Right place, right note, nothing extra: F-measures of `found` against `true`, at the best bar rotation.
    `true` notes are [bar, place, length, midi or None]. Muted hits count for place only."""
    if not found or not found["notes"]: return {"place": 0., "note": 0., "octave": 0., "turn": 0}
    size = true["m"] * true["div"]; A, B = found["bars"], true["bars"]; L = A * B // gcd(A, B); best = None
    want = [(k * size + q + t * B * size, p) for t in range(L // B) for k, q, _, p, *_ in true["notes"]]
    for turn in range(A):
        have = [(((k + turn) % A) * size + q + t * A * size, p) for t in range(L // A) for k, q, _, p, *_ in found["notes"]]
        def f(ok, w, h):
            used, hit = set(), 0
            for x in w:
                j = next((j for j, y in enumerate(h) if j not in used and abs(x[0] - y[0]) <= near and ok(x[1], y[1])), None)
                if j is not None: used.add(j); hit += 1
            return round(2 * hit / max(len(w) + len(h), 1), 3)
        places = lambda s: sorted({(q, 0) for q, _ in s})
        r = {"place": f(lambda a, b: True, places(want), places(have)), "note": f(lambda a, b: a is not None and a % 12 == b % 12, want, have),
             "octave": f(lambda a, b: a == b, want, have), "turn": turn}
        if best is None or (r["note"], r["place"]) > (best["note"], best["place"]): best = r
    return best


NAMES = "C Db D Eb E F Gb G Ab A Bb B".split()


def show(g):
    if not g: return ["nothing comes back"]
    rows = []
    for k in range(g["bars"]):
        cells = {}
        for b, q, _, p, *_ in g["notes"]:
            if b == k: cells.setdefault(q, []).append("x" if p is None else f"{NAMES[p % 12]}{p // 12 - 1}")
        rows.append(" | ".join(" ".join("+".join(cells.get(q, ["."])).ljust(3) for q in range(s, s + g["div"])) for s in range(0, g["m"] * g["div"], g["div"])))
    return rows


def guess(true, key_root):
    """The simple guess to beat: the key's home note on every eighth."""
    return {"bars": 1, "m": true["m"], "div": true["div"], "notes": [[0, q, 2, key_root] for q in range(0, true["m"] * true["div"], 2)]}


if __name__ == "__main__":     # groove.py SEED KNOWN.json: a made-up player; does the finder give back what was played?
    rng = np.random.default_rng(int(sys.argv[1]) if len(sys.argv) > 1 else 0)
    for true in json.loads(open(sys.argv[2]).read())["grooves"].values():
        name = true["title"]; low = min(n[3] for n in true["notes"] if n[3])
        for miss, extra, wrong in ((0, 0, 0), (.15, .1, .1), (.3, .2, .2)):
            beats = np.cumsum(np.r_[1, 60 / 100 * (1 + rng.normal(0, .01, 260))]); downs = beats[::4]; notes = []
            for i in range(0, 60):
                for k, q, long, p in true["notes"]:
                    if k != i % true["bars"] or p is None or rng.random() < miss: continue
                    if 24 <= i < 48: p += 5                                   # the riff moves with the chord
                    if rng.random() < wrong: p += int(rng.integers(1, 12))
                    t = i * 4 + q / 4 + (.06 if q % 2 else 0) + .03
                    a, z = np.interp([t, t + long / 4 * .9], np.arange(len(beats)), beats); notes.append([a + rng.normal(0, .012), z, p])
                for _ in range(rng.poisson(extra * 8)):
                    a = np.interp(i * 4 + rng.random() * 4, np.arange(len(beats)), beats); notes.append([a, a + .1, int(rng.integers(28, 52))])
            starts, m = bar_starts(beats, downs); bars, lag, swing = on_grid(sorted(notes), beats, starts, m)
            g = find(bars, m, single=true["part"] == "bass"); print(name, (miss, extra, wrong), score(g, true), "guess", score(guess(true, low), true), g and (g["bars"], Counter(g["moved"]), g["times"], g["cover"], g["agree"]), round(lag, 2), round(swing, 2))
            if miss == .15: print("\n".join(show(g)))
