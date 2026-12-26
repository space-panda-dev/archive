"""Reading what a question about music asks."""

from __future__ import annotations

from typing import Any

# How many stretches of a recording one question may name (ADRs 0136, 0138).
MAX_SPANS = 200


class Unreadable(ValueError):
    """A question that is not well formed; the message says what to send."""


def spans_of(body: Any) -> list[tuple[float, float]]:
    """The stretches a question names, in seconds from the recording's start."""
    def seconds(value: Any) -> bool:
        return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 1e9

    spans = body.get("spans") if isinstance(body, dict) and set(body) == {"spans"} else None
    if not isinstance(spans, list) or not 1 <= len(spans) <= MAX_SPANS:
        raise Unreadable(f"send {{\"spans\": [...]}} with 1 to {MAX_SPANS} stretches")
    for span in spans:
        if not (isinstance(span, dict) and set(span) == {"start", "end"} and all(map(seconds, span.values()))
                and span["start"] < span["end"]):
            raise Unreadable("a stretch is {start, end} in seconds, and ends after it starts")
    return [(span["start"], span["end"]) for span in spans]
