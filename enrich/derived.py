"""Where derived media live, and what each kind is called (ADR 0069).

The layout is the contract between `enrich/media.py`, which writes derived
media, and the relay, which serves them. It needs only the standard library,
so the relay can read it without the enrichment tools' dependencies.

A derived-media root holds `sha256/<ab>/<cd>/<hex>/<name>`, where `<hex>` is
the source content's SHA-256 and `<name>` carries the method version. The
root is regenerable: losing it loses nothing (docs/state-model.md).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

DIGEST = re.compile(r"sha256:[0-9a-f]{64}")


@dataclass(frozen=True)
class Kind:
    """One kind of derived media made by one version of one method."""

    name: str
    version: int
    suffix: str
    media_type: str

    @property
    def file_name(self) -> str:
        return f"{self.name}-{self.version}{self.suffix}"


# Peaks: an audiowaveform binary file, version 2, 8-bit, about ten
# milliseconds a pixel. Overview: the same format, reduced from the peaks to
# about a second a pixel. Listening copy: AAC-LC at 192 kb/s in MP4, index
# first. Small listening copy: AAC-LC at 96 kb/s in fragmented MP4, segment
# index first (ADR 0130).
# A change to either method's output is a new version, so a new file name.
KINDS: dict[str, Kind] = {
    "peaks": Kind("peaks", 1, ".dat", "application/octet-stream"),
    "overview": Kind("overview", 1, ".dat", "application/octet-stream"),
    "listen": Kind("listen", 1, ".mp4", "audio/mp4"),
    "listen-small": Kind("listen-small", 1, ".mp4", "audio/mp4"),
}


def is_digest(value: object) -> bool:
    return isinstance(value, str) and DIGEST.fullmatch(value) is not None


def directory(root: Path, digest: str) -> Path:
    """The directory holding every derivative of one content digest."""
    if not is_digest(digest):
        raise ValueError(f"not a canonical content digest: {digest!r}")
    hexdigest = digest.removeprefix("sha256:")
    return root / "sha256" / hexdigest[0:2] / hexdigest[2:4] / hexdigest


def path(root: Path, digest: str, kind: str) -> Path:
    return directory(root, digest) / KINDS[kind].file_name


# Small copies of audio that is itself derived (ADR 0135): made as the small
# listening copy is, so they carry its version.
COPY = f"{KINDS['listen-small'].name}-{KINDS['listen-small'].version}"
COPY_MEDIA_TYPE = KINDS["listen-small"].media_type


def track_copy(root: Path, digest: str, extractor: str, key: str, output: str) -> Path:
    """The small copy of one audio feature of the bank, such as a stem: filed
    by the entry's key, so a stem made again another way has another copy."""
    if not is_digest(key):
        raise ValueError(f"not a canonical entry key: {key!r}")
    return (directory(root, digest) / "tracks" / extractor / key.removeprefix("sha256:")
            / f"{output}.{COPY}{KINDS['listen-small'].suffix}")


def render_copy(render: Path) -> Path:
    """The small copy of a practice render, beside it."""
    return render.with_name(f"{render.stem}.{COPY}{KINDS['listen-small'].suffix}")


def etag(digest: str, kind: str) -> str:
    """A strong entity tag naming the source digest and the method version."""
    return f'"{digest}/{KINDS[kind].name}-{KINDS[kind].version}"'
