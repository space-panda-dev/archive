"""`documents transcription import`: MIDI and Guitar Pro files into an archive
(ADR 0141, section 1), each verbatim as a document Artifact with an
`archive.claim/document_source` claim saying its media type, kind and name.

A file no reader here can read is not proposed, with the reason: an import
that can never be placed on a recording is a mistake to see at once. Content
already an Artifact's is not admitted again, and one that already has a source
claim yields nothing. No notes are proposed: a notes claim is about a
recording, so they come with the placing (`enrich align-notes`).

Each file is a Door batch of its own, so one that is refused leaves the others.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import adapter
from batches import Batch, admit
from reading import describe

VERSION = "0.1.0"
AGENT = f"pkg:generic/archive-documents@{VERSION}"
ARTIFACT_NAMESPACE = "archive.core/artifact"
SOURCE = ("archive.claim/document_source", "1")


def media_type(data: bytes) -> tuple[str, str]:
    """The document type and kind of bytes a reader has already read."""
    return ("audio/midi", "score") if data[:4] == b"MThd" else ("application/x-guitar-pro", "tablature")


def has_source(reader: adapter.ArchiveReader, document: dict[str, Any]) -> bool:
    return any(reader.cites(record, SOURCE) and any(ref["role"] == "document" and ref["id"] == document["object_id"]
                                                    for ref in record.get("refs", []))
               for record in reader.heads.values() if record["shape"] == "claim")


def plan(data: bytes, filename: str, reader: adapter.ArchiveReader, staging: adapter.Staging, remote: str,
         retrieved_at: str | None) -> tuple[Batch | None, dict[str, str]]:
    """The file's batch, None when nothing in it is new, and its document."""
    batch = Batch(filename, reader)
    digest = adapter.digest_of(data)
    name = digest.removeprefix("sha256:")
    known = reader.artifact_with_digest(digest)
    if known is not None:
        document = {"id": known["object_id"], "revision_id": known["revision_id"]}
        if has_source(reader, known):
            return None, document
    else:
        document = batch.add(ARTIFACT_NAMESPACE, "transcription-" + name, "artifact",
                             {"content": {"digest": digest, "size": len(data)}}, [], agent=AGENT, by=AGENT)
        batch.add_content(data, name + (".mid" if data[:4] == b"MThd" else ".gp"), staging, remote)
    media, kind = media_type(data)
    payload: dict[str, Any] = {"media_type": media, "kinds": [kind], "filename": filename}
    if retrieved_at:
        payload["retrieved_at"] = retrieved_at
    batch.add(SOURCE[0], "transcription-source-" + name, "claim", payload, [{"role": "document", **document}],
              agent=AGENT, by=AGENT, contract=SOURCE)
    return batch, document


def run_import(paths: list[Path], *, archive: Path, staging_path: Path, door: str = "door",
               archive_command: str = "archive", dry_run: bool = False, retrieved_at: str | None = None,
               env: dict[str, str] | None = None) -> dict[str, Any]:
    """Import each file; the report has one entry each, with its `status`:
    `committed`, `predicted`, `unchanged`, `duplicate` of one before it, or
    `unread` with the reason."""
    reader = adapter.ArchiveReader(archive, archive_command, env)
    reader.citation(SOURCE)
    names = env or os.environ
    staging = adapter.Staging(staging_path, names.get("ARCHIVE_GIT_EXECUTABLE", "git"),
                              names.get("ARCHIVE_GIT_ANNEX_EXECUTABLE", "git-annex"), env, remote="documents-staging")
    files, seen = [], set()
    for path in paths:
        about = describe(path)
        if "reason" in about:
            files.append({"file": path.name, "status": "unread", "reason": about["reason"]})
            continue
        data = path.read_bytes()
        entry = {"file": path.name, "format": about["format"], "played_bars": about["played_bars"],
                 "tracks": len(about["tracks"]), "stopped_by": about["stopped_by"]}
        files.append(entry)
        if adapter.digest_of(data) in seen:
            entry["status"] = "duplicate"
            continue
        seen.add(adapter.digest_of(data))
        remote = staging.remote_name(reader.root, create=False)
        batch, document = plan(data, path.name, reader, staging, remote, retrieved_at)
        entry["document"] = document["id"]
        if batch is None:
            entry["status"] = "unchanged"
            continue
        admit(batch, door=door, dry_run=dry_run, staging=staging, env=env)
        entry["status"] = "predicted" if dry_run else "committed"
    return {"files": files, "unread": sum(entry["status"] == "unread" for entry in files)}
