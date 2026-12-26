"""What was measured of a recording, for a player to point at (ADR 0135).

Three measures of the feature bank, reshaped: how loud each separated
instrument is through the recording (`stems-6s` or `stems`), where the playing
starts, stops, and repeats (`structure`), and what is wrong with the sound
(`quality`). It reads whole entries only, runs nothing, and asks for nothing.

What was not measured is None and what was looked for and not found is an
empty list, at every depth (INV-24): `structure` looks for tuning, count-ins,
and false starts only in a recording with a noise floor, and `quality` for hum
only in one of 20 seconds or more.
"""

from __future__ import annotations

from typing import Any, Iterable

import bank

# Six instruments where they were separated, else four.
SEPARATORS = ("stems-6s", "stems")
STEP_SECONDS = 0.5
FLOOR_DB = -120
# Clipping comes in bursts a listener hears as one.
CLIPPING_JOIN_SECONDS = 0.5
MEASURES = ("levels", "structure", "quality")


def of(reader: bank.Bank, digest: str) -> dict[str, Any]:
    """Each measure of this content, or None for one that is not made."""
    separated = next((entry for name in SEPARATORS if name in reader.catalog.extractors
                      and (entry := reader.entry(digest, name)) is not None), None)
    structure, quality = (reader.entry(digest, name) if name in reader.catalog.extractors else None
                          for name in ("structure", "quality"))
    return {"levels": None if separated is None else levels(separated),
            "structure": None if structure is None else structure_of(structure),
            "quality": None if quality is None else quality_of(quality)}


def levels(entry: bank.Entry) -> dict[str, Any]:
    """Each instrument's level in whole dBFS for every step from the
    recording's start: the mean power of the rows centred in the step."""
    import numpy

    rows, grid = entry.series("levels"), entry.grid("levels")
    count = max(1, int(numpy.ceil(entry.scalar("seconds") / STEP_SECONDS)))
    centres = (grid["first_centre"] + numpy.arange(len(rows)) * grid["hop"]) / grid["sample_rate"]
    # The last row can stand past the end: it belongs to the last step.
    steps = numpy.minimum((centres / STEP_SECONDS).astype(int), count - 1)
    held = numpy.bincount(steps, minlength=count)
    instruments = {}
    # The separator's parameters name its stems in the order of its columns.
    for name, column in zip(entry.manifest["parameters"]["stems"], rows.T, strict=True):
        power = numpy.bincount(steps, weights=10 ** (column.astype(float) / 10), minlength=count) / held
        instruments[name] = [int(x) for x in numpy.maximum(numpy.rint(10 * numpy.log10(power)), FLOOR_DB)]
    return {"extractor": entry.manifest["extractor"]["id"], "step": STEP_SECONDS, "instruments": instruments}


def structure_of(entry: bank.Entry) -> dict[str, Any]:
    """Where the playing starts, stops, and repeats."""
    def spans(name: str) -> list[dict[str, Any]]:
        return [{"start": x["start"], "end": x["end"], "confidence": x["value"]} for x in entry.items(name)]

    rehearsal = entry.scalar("floor")
    found: dict[str, Any] = {name: spans(name) if rehearsal else None for name in ("tuning", "count_ins", "false_starts")}
    found["endings"] = [{**span, "how": x["label"]} for span, x in zip(spans("endings"), entry.items("endings"))]
    found["loops"] = []
    for span, x in zip(spans("loops"), entry.items("loops")):
        label = dict(part.split("=", 1) for part in x["label"].split())
        found["loops"].append({**span, "period": float(label["period"]), "repeats": int(label["repeats"])})
    return found


def quality_of(entry: bank.Entry) -> dict[str, Any]:
    """What is wrong with the sound, whichever channel it is in."""
    return {"clipping": joined(entry.items("clipping"), CLIPPING_JOIN_SECONDS),
            "dropouts": joined(entry.items("gaps")),
            "hum": joined(entry.items("hum")) if entry.scalar("hum_examined") else None}


def joined(spans: Iterable[dict[str, Any]], within: float = 0.0) -> list[dict[str, float]]:
    """The spans in order, those that touch or stand less than `within`
    seconds apart made one."""
    found: list[dict[str, float]] = []
    for span in sorted(spans, key=lambda s: (s["start"], s["end"])):
        if found and (span["start"] <= found[-1]["end"] or span["start"] - found[-1]["end"] < within):
            found[-1]["end"] = max(found[-1]["end"], span["end"])
        else:
            found.append({"start": span["start"], "end": span["end"]})
    return found
