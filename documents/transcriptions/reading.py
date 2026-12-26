"""Any transcription file by its first bytes, and what it holds in short."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from gp5 import read_old_guitar_pro
from gpif import read_guitar_pro
from midi import read_midi
from transcription import Transcription, TranscriptionError, played_notes, played_order

MAX_FILE = 32 * 1024 * 1024


def read(data: bytes) -> Transcription:
    if data[:4] == b"MThd":
        return read_midi(data)
    return read_old_guitar_pro(data) if data[1:19] == b"FICHIER GUITAR PRO" else read_guitar_pro(data)


def describe(path: Path) -> dict[str, Any]:
    """What a person checks before the file is used: its bars, whether its
    repeats could be played out to the end, and its tracks. A file that is
    refused gives the `reason` instead."""
    answer: dict[str, Any] = {"file": path.name}
    try:
        if path.stat().st_size > MAX_FILE:
            raise TranscriptionError(f"it is larger than {MAX_FILE} bytes")
        found = read(path.read_bytes())
        played = played_order(found.bars)
    except (TranscriptionError, OSError) as error:
        return {**answer, "reason": str(error)}
    tracks = []
    for index, track in enumerate(found.tracks):
        notes = played_notes(track, played)
        pitches = [n.pitch for n in notes if n.pitch is not None]
        tracks.append({"track": index, "name": track.name, "program": track.program, "percussion": track.percussion,
                       "notes": len(notes), "muted": len(notes) - len(pitches),
                       "lowest": min(pitches, default=None), "highest": max(pitches, default=None)})
    return {**answer, "format": found.format, "tempo": found.tempo, "written_bars": len(found.bars),
            "played_bars": len(played.order), "stopped_by": played.stopped_by, "left_out": found.left_out,
            "tracks": tracks}
