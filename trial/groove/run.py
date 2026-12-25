"""Find each song's groove from saved notes or a fresh reader's, and score it where the groove is known.

python3 run.py KEYTRIAL PART SOURCE [KNOWN.json] [--held]
PART: bass, other or vocals. SOURCE: `lines` (KEYTRIAL/lines.json) or a folder with <key>.<reader>.json, as DIR:READER, notes
[[onset, offset, midi, ...]]; with a matching .npz the groove is also read from the averaged strength.
KNOWN.json: {"held": [recording key], "grooves": {recording key: {"title", "part", "bars", "m", "div", "notes": [[bar, place,
length, midi or null]], "plays": [seconds]}}}. "given" scores what was heard at those plays, "groove" what was found alone. Held songs are left out of the scores unless --held is given: they are for the end."""
import json, sys
from pathlib import Path
import numpy as np
from groove import at_places, bar_starts, find, from_strength, guess, on_grid, score, show

T = Path(sys.argv[1]); PART, SOURCE = sys.argv[2:4]; args = sys.argv[4:]; held = "--held" in args
true, HELD = {}, set()
for a in args:
    if a.endswith(".json"): x = json.loads(Path(a).read_text()); true.update(x["grooves"]); HELD |= set(x["held"])
index = {r["key"]: r for r in json.loads((T / "index.json").read_text())}; spans = json.loads((T / "spans.json").read_text())
times = lambda k, n: np.array([x["time"] for x in spans[k].get(n) or []])
lines = json.loads((T / "lines.json").read_text()) if SOURCE == "lines" else None


def root(k):
    """The song's home note as a bass would play it: the most sounded chord root."""
    n = np.zeros(12)
    for c in spans[k].get("chords-jiang/chords") or []:
        name = c["label"].split(":")[0].split("/")[0]; pc = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}.get(name[:1])
        if pc is not None: n[(pc + name.count("#") - name[1:].count("b")) % 12] += c["end"] - c["start"]
    return 36 + int(n.argmax())


rows = []
for k, r in index.items():
    b, d = times(k, "beats-beatthis/beats"), times(k, "beats-beatthis/downbeats")
    if len(d) < 20: continue
    strength = None
    if lines is not None: notes = lines.get(k, {}).get(PART) or []
    else:
        folder, reader = SOURCE.split(":"); f = Path(folder) / f"{k}.{reader}.json"
        if not f.exists(): continue
        notes = json.loads(f.read_text()); z = f.with_suffix(".npz"); strength = np.load(z)["onset"].astype("f4") if z.exists() else None
    if isinstance(notes, dict): notes = notes.get("notes") or []
    if not notes: continue
    starts, m = bar_starts(b, d); bars, lag, swing = on_grid([n[:3] for n in notes], b, starts, m); g = find(bars, m, single=PART == "bass")
    title = Path(str(r.get("path"))).stem.split(" - ")[-1][:30]; t = true.get(k)
    if t and k in HELD and not held: t = None
    row = {"key": k, "title": title, "groove": g, "lag": round(lag, 2), "swing": round(swing, 2)}
    fits = t and (t["part"] == PART or PART == "other" and t["part"] not in ("bass", "vocals"))
    given = at_places(bars, b, starts, m, t["bars"], t["plays"], single=PART == "bass") if fits and t.get("plays") else None
    for name, x in (("groove", g), ("given", given)):
        if not x: continue
        row[name] = x
        if strength is not None:
            for keep in (.1, .15, .2, .3): row[f"{name} mean{keep}"] = from_strength(x, strength, b, starts, lag, swing, keep=keep, single=PART == "bass")
    if fits:
        row["score"] = {n: score(x, t) for n, x in row.items() if isinstance(x, dict) and "notes" in x}; row["guess"] = score(guess(t, root(k)), t)
    rows.append(row)
out = Path(f"run-{PART}-{SOURCE.split(':')[-1]}.json"); out.write_text(json.dumps(rows))
for w in sorted(rows, key=lambda w: -(w["groove"] or {"cover": 0})["cover"]):
    g = w["groove"]; print(w["key"][:6], w["title"].ljust(31), f"{g['bars']} bars x{g['times']} cover {g['cover']:.0%} agree {g['agree']:.2f} swing {w['swing']} moves {len(set(g['moved'])) - 1}" if g else "nothing comes back")
    if "score" in w:
        for n, s in w["score"].items(): print("      ", n, s)
        print("       guess", w["guess"]); [print("     found", x) for x in show(g)]
        [print("     given", x) for x in show(w.get("given"))]
        [print("     true ", x) for x in show(true[w["key"]])]
