#!/usr/bin/env python3
"""Lossless original media packager for Gemini / Antigravity project resources.

Uses Python 3 standard library only (runs directly in ChatGPT Code Interpreter
or any local Python 3 environment).
"""

from __future__ import annotations

import hashlib
import io
import re
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Dict, Iterator, List, Tuple

PART = 8 * 1024 * 1024 - 512  # <= 8 MiB per ZIP archive
LIMIT = 100 * 1024 * 1024     # <= 100 MiB total per project
MAX_PARTS = 50
EXT = {
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".heic", ".heif",
    ".mp4", ".mov", ".m4v", ".webm", ".avi", ".mkv",
}

INSTRUCTIONS = (
    "Read contract.attachments in order. For each descriptor read project resources "
    "under /home/antigravity/upload named bridge-<sha256>-000.zip onwards, in numeric order. "
    "Each ZIP has one entry named payload. Concatenate those exact bytes in a private temporary "
    "file with descriptor.extension. Compute the byte length and SHA-256 independently; stop on "
    "a missing part or mismatch. Inspect the reconstructed original, including video audio where "
    "relevant. Do not commit originals or derived media. In result.json put the ordered measured "
    "SHA-256 values in attachment_receipts. Report any inability to inspect separately."
)


def describe(path: Path) -> Dict[str, Any]:
    """Compute lossless descriptor (sha256, bytes, extension) for an image or video."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix not in EXT or not path.is_file() or not 0 < path.stat().st_size <= LIMIT:
        raise ValueError("Expected a readable image or video within the project resource limit (<= 100 MiB).")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return {"sha256": digest.hexdigest(), "bytes": path.stat().st_size, "extension": suffix}


def validate(items: Any) -> List[Dict[str, Any]]:
    """Validate attachment descriptors against project resource limits."""
    if not isinstance(items, list) or not items:
        raise ValueError("Expected a nonempty attachment list.")
    for item in items:
        if not isinstance(item, dict) or set(item) != {"sha256", "bytes", "extension"}:
            raise ValueError("Invalid attachment descriptor; required keys: sha256, bytes, extension.")
        if (
            not isinstance(item["sha256"], str)
            or not re.fullmatch(r"[0-9a-f]{64}", item["sha256"])
            or type(item["bytes"]) is not int
            or not 0 < item["bytes"] <= LIMIT
            or not isinstance(item["extension"], str)
            or item["extension"] not in EXT
        ):
            raise ValueError("Invalid attachment hash, size, or extension.")
    count = sum((i["bytes"] + PART - 1) // PART for i in items)
    if count > MAX_PARTS or sum(i["bytes"] for i in items) + count * 128 > LIMIT:
        raise ValueError("Attachments exceed project resource limits (50 files / 100 MiB).")
    return items


def archives(path: Path, item: Dict[str, Any]) -> Iterator[Tuple[str, bytes]]:
    """Yield (archive_name, zip_bytes) chunks preserving every original byte."""
    path = Path(path)
    digest = hashlib.sha256()
    size = 0
    with tempfile.TemporaryFile() as snapshot:
        with path.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                size += len(chunk)
                if size > item["bytes"]:
                    raise ValueError("Attachment size changed before packaging.")
                digest.update(chunk)
                snapshot.write(chunk)
        if size != item["bytes"] or digest.hexdigest() != item["sha256"]:
            raise ValueError("Attachment changed before packaging.")
        snapshot.seek(0)
        for idx, chunk in enumerate(iter(lambda: snapshot.read(PART), b"")):
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED) as archive:
                archive.writestr(zipfile.ZipInfo("payload"), chunk)
            yield f"bridge-{item['sha256']}-{idx:03d}.zip", buffer.getvalue()


def pack_files(paths: List[Path], out_dir: Path) -> Dict[str, Any]:
    """Package one or more media files into out_dir and return descriptors + archive names."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    descriptors = [describe(Path(p)) for p in paths]
    validate(descriptors)
    written: List[str] = []
    for src, desc in zip(paths, descriptors):
        for name, data in archives(Path(src), desc):
            target = out_dir / name
            target.write_bytes(data)
            written.append(str(target))
    return {"attachments": descriptors, "archives": written}
