"""What Door has committed that World has not projected yet, and whether it
could take something away from a circle member (ADR 0148).

World is refreshed after a commit, so it can lag the archive: while a
refresh runs, after one that failed, and after an admission made outside the
relay. An answer from the earlier snapshot is late for the operator. For a
member it can disclose what the operator has just withdrawn, so a member is
answered only once it is established that nothing Door has committed since
World's snapshot could narrow what they may read.

Refusing members at every lag would shut them out through each long pass of
machine proposals, so the added records are read and only those the circle's
rules (`world/circle.py`, `world/documents.py`) could narrow an answer by
count. The reading errs toward refusing: a record wrongly counted costs the
member a wait for the next refresh. Nothing here is stored.
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
from pathlib import Path
from typing import Any, Callable, Iterable

from world import circle as circles
from world import documents

TRANSITIONS = "archive.transition/"
# Contracts whose claims can narrow the readable set by themselves, whatever
# their version. Rights are not among them: they never fall short of the
# circle (`documents.reach`).
LIMITS = frozenset(contract for contract, _ in (documents.SENSITIVITY, circles.SHARING_CONSENT, circles.WORK_ORIGIN,
                                                circles.BAND_MEMBERSHIP))
# These tie a recording to a Work, which matters only to a co-written one.
LINKS = frozenset(contract for contract, _ in circles.WORK_LINKS)
SHOWN = frozenset(circles.CLASSES[circles.CLASSES.index("circle"):])


class Unknown(Exception):
    """The archive could not be read, so nothing is established."""


def _git(root: Path, *arguments: str, given: bytes | None = None) -> bytes:
    try:
        done = subprocess.run([os.environ.get("ARCHIVE_GIT_EXECUTABLE", "git"), "-C", str(root), *arguments],
                              input=given, capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Unknown(f"git could not be run: {exc}") from None
    if done.returncode != 0:
        raise Unknown(f"git {arguments[0]} failed: {done.stderr.decode(errors='replace').strip()}")
    return done.stdout


def head(root: Path) -> str:
    """The archive's commit, which an export of it now would name `snapshot`."""
    return _git(root, "rev-parse", "HEAD").decode().strip()


def added(root: Path, since: str, until: str) -> list[dict[str, Any]] | None:
    """The records committed after `since`; None when one was changed or
    removed, which Door never does: the archive was put back to another
    commit."""
    names = _git(root, "diff", "--name-status", "--no-renames", "-z", since, until, "--", "records").split(b"\0")[:-1]
    if any(status != b"A" for status in names[::2]):
        return None
    paths = names[1::2]
    data = _git(root, "cat-file", "--batch", given=b"".join(until.encode() + b":" + path + b"\n" for path in paths))
    records, at = [], 0
    try:
        for _ in paths:
            start = data.index(b"\n", at) + 1
            size = int(data[at:start].split()[2])
            records.append(json.loads(data[start:start + size]))
            at = start + size + 1
    except (ValueError, IndexError) as exc:
        raise Unknown(f"the added records could not be read: {exc}") from None
    return records


def _contracts(record: dict[str, Any]) -> set[str]:
    if record.get("contract"):
        return {record["contract"][0]}
    return {cited["id"] for cited in record.get("contracts") or []}


def restricts(records: Iterable[dict[str, Any]], pins: dict[str, set[str]], held: dict[str, dict[str, Any]],
              reach: Callable[[str], str], origins: bool) -> bool:
    """Whether any of these added records could narrow what a member reads.

    `held` is World's records by revision, `reach` the furthest class World
    gives an object, and `origins` whether World holds a work origin claim.
    `pins` carries what each added record pins from one call to the next, so
    that a chain through several commits is followed.

    What an object pins limits it (`documents.closure`), and World's objects
    gain pins two ways: by a new revision, and by a document source claim
    naming what a document was made from. A first revision narrows nothing:
    no member reads it yet."""
    gained: list[str] = []
    for record in records:
        contracts = _contracts(record)
        if any(contract.startswith(TRANSITIONS) for contract in contracts) or contracts & LIMITS \
                or (origins and contracts & LINKS):
            return True
        refs = record.get("refs", [])
        pins.setdefault(record["object_id"], set()).update(ref["id"] for ref in refs)
        if documents.DOCUMENT_SOURCE[0] in contracts:
            made_from = {ref["id"] for ref in refs if ref["role"] == "derived_from"}
            for document in (ref["id"] for ref in refs if ref["role"] == "document"):
                pins.setdefault(document, set()).update(made_from)
                gained.append(document)
        if record.get("supersedes"):
            # An Entity's kind decides who is a person and what is a Work.
            if record.get("shape") == "entity":
                return True
            for superseded in record["supersedes"]:
                old = held.get(superseded["revision_id"])
                if old is not None and _contracts(old) & (LIMITS | LINKS):
                    return True
            gained.append(record["object_id"])
    for start in gained:
        if reach(start) not in SHOWN:
            continue    # withheld already
        seen, stack = {start}, [start]
        while stack:
            for pinned in pins.get(stack.pop(), set()) - seen:
                if reach(pinned) not in SHOWN:
                    return True
                seen.add(pinned)
                stack.append(pinned)
    return False


class Lag:
    """Whether one archive's HEAD holds a restriction World has not read.
    Each commit's records are read once per World snapshot."""

    def __init__(self, root: Path):
        self.root = root
        self.lock = threading.Lock()
        self.snapshot = self.seen = ""
        self.pins: dict[str, set[str]] = {}
        self.restricted = False

    def restriction(self, access: Any) -> bool:
        """Whether a member may be shown less than `access`, one World
        generation's answers, allows. Raises Unknown when that cannot be
        established."""
        now = head(self.root)
        if now == access.snapshot:
            return False
        with self.lock:
            if self.snapshot != access.snapshot:
                self.snapshot = self.seen = access.snapshot
                self.pins, self.restricted = {}, False
            if not self.restricted and self.seen != now:
                try:
                    records = added(self.root, self.seen, now)
                    self.restricted = records is None or restricts(records, self.pins, access.by_revision,
                                                                   access.reach, access.origins)
                except (KeyError, TypeError, AttributeError) as exc:
                    raise Unknown(f"an added record could not be read: {exc}") from None
                self.seen = now
            return self.restricted
