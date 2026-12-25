"""Score a reader's notes over whole songs against files laid on the recording's clock.

python3 note_score.py KEYTRIAL ALIGNED PART SOURCE [SOURCE ...]      PART: bass, vocals or other; SOURCE as in run.py, `lines` or DIR:READER.
ALIGNED/<key>.json: {"song", "files": [{"file", "tracks": [{"part", "trust", "track_name", "notes": [[start, end, midi or null]]}]}]}.
For `other`, each guitar, piano and other track is scored alone, so only `found` counts there: the reader also hears the rest.
Every number has its chance level beside it: the same reader moved by a few beats. Octaves are ignored.
found: share of the file's notes heard, right name and time. right: share of the heard notes that are in the file (only near
where the file plays). start: share of the file's struck places with any heard start. `song` songs are weighed equally."""
import json, sys
from pathlib import Path
import numpy as np

T, A, PART = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]; ROOM = .15 if PART == "vocals" else .1
index = {r["key"]: r for r in json.loads((T / "index.json").read_text())}; spans = json.loads((T / "spans.json").read_text())
LINES = json.loads((T / "lines.json").read_text())


def heard(key, source):
    if source == "lines": n = LINES.get(key, {}).get(PART)
    else:
        folder, reader = source.split(":"); f = Path(folder) / f"{key}.{reader}.json"; n = json.loads(f.read_text()) if f.exists() else None
    return np.array([x[:3] for x in n], float) if n else None


def pairs(a, b, name=True):
    """How many of a's notes have a note of b's own to go with, in time order. Both hold (time, name) sorted by time."""
    used = np.zeros(len(b), bool); hit = 0
    for t, p in a:
        i, j = np.searchsorted(b[:, 0], [t - ROOM, t + ROOM]); at = [x for x in range(i, j) if not used[x] and (not name or b[x, 1] == p)]
        if at: used[min(at, key=lambda x: abs(b[x, 0] - t))] = True; hit += 1
    return hit


def starts(a):
    """One per struck moment, so that a chord is one start."""
    t = np.sort(a[:, 0]); keep = np.r_[True, np.diff(t) > .05]; return np.c_[t[keep], np.zeros(keep.sum())]


def measure(ref, got):
    near = np.abs(got[:, 0][:, None] - ref[:, 0][None]).min(1) < 1 if len(got) else np.zeros(0, bool); g = got[near]
    if not len(g): return np.zeros(3)
    n = pairs(ref, g); return np.array([n / len(ref), n / len(g), pairs(starts(ref), starts(g), False) / len(starts(ref))])


for source in sys.argv[4:]:
    print(f"== {PART} by {source}"); table = {}
    for f in sorted(A.glob("*.json")):
        got = heard(f.stem, source)
        if got is None or f.stem not in spans: continue
        got = np.c_[got[:, 0], got[:, 2] % 12]; got = got[np.argsort(got[:, 0])]
        beat = float(np.median(np.diff([x["time"] for x in spans[f.stem].get("beats-beatthis/beats") or [{"time": 0}, {"time": .5}]]))); d = json.loads(f.read_text())
        for file in d["files"]:
            for t in file["tracks"]:
                if t["trust"] == "arrangement" or (t["part"] != PART if PART != "other" else t["part"] in ("bass", "vocals")): continue
                ref = np.array([[n[0], n[2] % 12] for n in t["notes"] if n[2] is not None]); 
                if len(ref) < 40: continue
                ref = ref[np.argsort(ref[:, 0])]; real = measure(ref, got)
                luck = np.mean([measure(ref, got + [s * beat, 0]) for s in (-7, -5, -3, 3, 5, 7)], 0)
                part = t["part"] if PART == "other" else PART
                table.setdefault((part, t["trust"]), {}).setdefault(d["song"], []).append((real, luck))
                print(f"{d['song'][:24]:25}{file['file'].split('.')[-1]:4}{part:8}{t['trust']:10}{len(ref):5} notes  " + "  ".join(f"{n} {r:.2f} ({l:.2f})" for n, r, l in zip(("found", "right", "start"), real, luck)))
    for (part, trust), songs in sorted(table.items()):
        best = np.array([max(x, key=lambda v: v[0][0]) for x in songs.values()])      # a song's best-fitting file stands for it
        print(f"MEAN {part:8}{trust:10}{len(songs)} songs  " + "  ".join(f"{n} {r:.2f} ({l:.2f})" for n, r, l in zip(("found", "right", "start"), best[:, 0].mean(0), best[:, 1].mean(0))))
