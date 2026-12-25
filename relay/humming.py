"""Where a hum was sung or played, for `POST /hum` (ADR 0137).

The lines are read from the feature bank into memory and looked for again
every REFRESH_SECONDS, off the request. A hum is searched in memory and
forgotten: it is never written, logged, admitted, or claimed."""

from __future__ import annotations

import base64
import binascii
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterable

import derived
import hum
from refusals import Refused

REFRESH_SECONDS = 600
SECONDS = (1.5, 45)        # the shortest and longest hum
MAX_BODY = 2 * 1024 * 1024
LIMIT = 20
MOST = 50


def samples_of(body: Any) -> tuple[Any, list[str] | None, int]:
    """The request's hum as samples, the recordings it is to be looked for in
    (None for all), and how many places to answer."""
    import numpy
    if (not isinstance(body, dict) or not {"audio", "sample_rate"} <= set(body)
            or not set(body) <= {"audio", "sample_rate", "contents", "limit"}):
        raise Refused("request_malformed", "a hum is {audio, sample_rate, contents?, limit?}")
    if type(body["sample_rate"]) is not int or body["sample_rate"] != hum.HUM_RATE:
        raise Refused("request_malformed", f"sample_rate must be {hum.HUM_RATE}")
    limit = body.get("limit", LIMIT)
    if type(limit) is not int or not 1 <= limit <= MOST:
        raise Refused("request_malformed", f"limit must be a whole number from 1 to {MOST}")
    contents = body.get("contents")
    if contents is not None and (not isinstance(contents, list) or not contents
                                 or not all(derived.is_digest(x) for x in contents)):
        raise Refused("request_malformed", "contents must be a list of content digests, and not an empty one")
    try:
        data = base64.b64decode(body["audio"], validate=True) if isinstance(body["audio"], str) else b""
    except (binascii.Error, ValueError):
        data = b""
    if not data or len(data) % 2:
        raise Refused("request_malformed", "audio must be 16-bit little-endian mono samples as base64")
    seconds = len(data) / 2 / hum.HUM_RATE
    if not SECONDS[0] <= seconds <= SECONDS[1]:
        raise Refused("request_malformed", f"a hum is {SECONDS[0]} to {SECONDS[1]} seconds long, not {seconds:.1f}")
    return numpy.frombuffer(data, dtype="<i2").astype(numpy.float32) / 32768, contents, limit


class Humming:
    def __init__(self, store: Any, contents: Callable[[], Iterable[str]]):
        self.store, self.contents = store, contents
        self.lines: dict[tuple[str, str], tuple[Path, Any]] | None = None
        self.read_at = 0.0
        self.reading = threading.Lock()
        self.searching = threading.Lock()     # one at a time: a search takes the machine's processors for seconds

    def refresh(self) -> None:
        """Read the lines made since, and drop those gone."""
        kept = self.lines or {}
        lines = {}
        for content in self.contents():
            for part in hum.PARTS:
                try:
                    entry = hum.entry_of(self.store, content, part)
                    if entry is None:
                        continue
                    old = kept.get((content, part))
                    lines[content, part] = old if old and old[0] == entry.path else (entry.path, hum.line_of(entry))
                except Exception as exc:  # noqa: BLE001 - one damaged entry must not end the search of the rest
                    sys.stderr.write(f"relay: a line to search for hums could not be read: {type(exc).__name__}: {exc}\n")
        self.lines, self.read_at = lines, time.monotonic()

    def refresh_soon(self) -> None:
        """Refresh on a thread of its own, unless one runs or none is due."""
        if self.lines is not None and time.monotonic() - self.read_at < REFRESH_SECONDS:
            return
        if not self.reading.acquire(blocking=False):
            return

        def run() -> None:
            try:
                self.refresh()
            except Exception as exc:  # noqa: BLE001 - the next request tries again
                sys.stderr.write(f"relay: the lines to search for hums could not be read: {type(exc).__name__}: {exc}\n")
            finally:
                self.reading.release()
        threading.Thread(target=run, name="relay-humming", daemon=True).start()

    def answer(self, body: Any) -> dict[str, Any]:
        import numpy
        samples, wanted, limit = samples_of(body)
        self.refresh_soon()
        frames = hum.frames_of(pitch := hum.pitch_of(samples), numpy.isfinite(pitch))
        heard = {"seconds": round(len(samples) / hum.HUM_RATE, 1),
                 "pitched_seconds": round(int(numpy.isfinite(frames).sum()) / hum.RATE, 1)}
        lines = self.lines
        # Asked of World for each hum, so content destroyed since the lines were read is not found.
        served = set(self.contents())
        searched = served if wanted is None else served & set(wanted)
        answer = {"hum": heard, "recordings": {"asked": len(searched), "searched": 0}, "places": []}
        if lines is None:
            return {"status": "preparing", **answer}
        chosen = [(content, part, line) for (content, part), (_, line) in sorted(lines.items())
                  if content in searched and (line != hum.SILENT).any()]
        answer["recordings"]["searched"] = len({content for content, _, _ in chosen})
        query = hum.query_of(frames)
        if query is None:
            return {"status": "no_pitch", **answer}
        with self.searching:
            found = hum.find(query, hum.Lines([line for _, _, line in chosen]), [c for c, _, _ in chosen], limit)
        answer["places"] = [{"content": chosen[place.line][0], "part": chosen[place.line][1], "start": place.start,
                             "end": place.end, "distance": place.distance} for place in found]
        return {"status": "ready", **answer}
