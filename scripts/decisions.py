#!/usr/bin/env python3
"""List the decision records, from each record's own title and Status line.

    python3 scripts/decisions.py               every record: number, status, title
    python3 scripts/decisions.py stems tempo   those whose title or status has
                                               every word, with the whole status

There is no committed index: every branch appended to it, so most merges
conflicted. `scripts/check.py` calls `problems`, which also refuses what such a
conflict used to reveal: two branches that took one number.
"""

import re
import sys
from collections import namedtuple
from pathlib import Path

DIRECTORY = Path(__file__).resolve().parent.parent / "docs/decisions"
FILENAME = re.compile(r"(\d{4})-.+\.md")
HEADING = re.compile(r"# (?:ADR )?(\d{4})[.:] (.+)")
STATUS = re.compile(r"^Status:\s*(.*?)(?=\n\s*\n|\Z)", re.M | re.S)
KNOWN = re.compile(r"(accepted|proposed|superseded by (?:\[?(?:ADR )?\d{4}))\b")
MERGING_ACCEPTS = re.compile(r"\bmerg\w*\b[^.;]{0,40}\baccepts\b", re.I)

Record = namedtuple("Record", "name number heading title statuses")


def read(path):
    """One record. `statuses` holds its own status, then its amendments'."""
    text = path.read_text()
    first = HEADING.fullmatch(text.partition("\n")[0].rstrip())
    preamble = re.split(r"^## ", text, maxsplit=1, flags=re.M)[0]
    own = STATUS.search(preamble)
    later = STATUS.findall(text[len(preamble):])
    return Record(path.name, FILENAME.fullmatch(path.name)[1], first and first[1], first and first[2],
                  [" ".join(s.split()) for s in [own[1] if own else "", *later]])


def records(directory=DIRECTORY):
    return [read(p) for p in sorted(directory.iterdir()) if FILENAME.fullmatch(p.name)]


def problems(directory=DIRECTORY):
    """What is wrong with the records, one sentence each."""
    found, taken = [], {}
    for r in records(directory):
        if r.number in taken:
            found.append(f"{r.name}: number {r.number} is already {taken[r.number]}; give the newer record the next free number")
        taken.setdefault(r.number, r.name)
        if r.heading is None:
            found.append(f"{r.name}: the first line is not '# {r.number}. Title'")
        elif r.heading != r.number:
            found.append(f"{r.name}: the heading says {r.heading}")
        if not r.statuses[0]:
            found.append(f"{r.name}: no 'Status:' line before the first section")
        elif not KNOWN.match(r.statuses[0]):
            found.append(f"{r.name}: the status must start with accepted, proposed, or superseded by NNNN")
        if any("proposed" in s and MERGING_ACCEPTS.search(s) for s in r.statuses):
            found.append(f"{r.name}: a status says proposed and that merging accepts it; write the status it has "
                         "once merged: accepted (operator, by merging, DATE)")
    return found


def main(words):
    words = " ".join(words).lower().split()
    shown = 0
    for r in records():
        status = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", r.statuses[0])
        state = re.split(r"\W", status, maxsplit=1)[0]
        line = f"{r.number}  {state:<10}  {r.title or r.name}"
        if all(w in f"{line} {status}".lower() for w in words):
            print(f"{line}\n      {status}" if words else line)
            shown += 1
    if not shown:
        print("no title or status has that; search the text: rg -il '<topic>' docs/decisions", file=sys.stderr)
    return 0 if shown else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
