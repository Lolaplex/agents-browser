"""Artifact envelope helpers for CLI output and compact MCP metadata."""

from __future__ import annotations

import hashlib
import json
import mimetypes
import re
from pathlib import Path
from typing import Any, Optional

ARTIFACT_MARKER = "__AGENTS_ARTIFACT__"
MAX_SHA256_BYTES = 25 * 1024 * 1024

_MIME_BY_SUFFIX = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".pdf": "application/pdf",
}

_IMAGE_MIMES = {"image/png", "image/jpeg", "image/webp", "image/gif"}


def detect_mime(path: Path, default: str = "application/octet-stream") -> str:
    """Best-effort MIME detection with deterministic media extension mappings."""
    mime = _MIME_BY_SUFFIX.get(Path(path).suffix.lower())
    if mime:
        return mime
    guessed, _encoding = mimetypes.guess_type(str(path))
    return guessed or default


def artifact_kind(mime: str) -> str:
    """Map artifact MIME type to the Wave 25 artifact kind vocabulary."""
    mime = (mime or "").lower()
    if mime in _IMAGE_MIMES:
        return "image"
    if mime.startswith("video/"):
        return "video"
    if mime == "application/pdf":
        return "pdf"
    return "file"


def sha256_file(path: Path, max_bytes: int = MAX_SHA256_BYTES) -> str:
    """SHA-256 hex digest for files up to ``max_bytes``; empty string above it."""
    p = Path(path)
    try:
        if p.stat().st_size > max_bytes:
            return ""
    except OSError:
        return ""
    h = hashlib.sha256()
    try:
        with p.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                h.update(chunk)
    except OSError:
        return ""
    return h.hexdigest()


def artifact_metadata(path: Path, mime: Optional[str] = None) -> dict[str, Any]:
    """Build the exact metadata object used by the CLI artifact envelope."""
    p = Path(path).expanduser().resolve()
    mime_type = (mime or detect_mime(p)).strip() or "application/octet-stream"
    try:
        size = p.stat().st_size
    except OSError:
        size = 0
    return {
        "path": str(p),
        "name": p.name,
        "mime": mime_type,
        "kind": artifact_kind(mime_type),
        "size": size,
        "sha256": sha256_file(p),
    }


def artifact_envelope_json(path: Path, *, mime: Optional[str] = None) -> str:
    """Serialize artifact metadata as compact JSON."""
    return json.dumps(artifact_metadata(path, mime=mime), ensure_ascii=False, separators=(",", ":"))


def format_artifact_envelope(path: Path, *, mime: Optional[str] = None) -> str:
    """Return the single-line Wave 25 CLI artifact marker envelope."""
    return f"{ARTIFACT_MARKER} {artifact_envelope_json(path, mime=mime)}"


def artifact_path_from_text(text: str) -> Optional[Path]:
    """Extract a saved file path from existing CDP human-readable result formats."""
    patterns = (
        r"(?m)^- \*\*Path\*\*:\s*(.+?)\s*$",
        r"(?m)^- Path:\s*(.+?)\s*$",
        r"(?m)^Screen recording saved:\s*(.+?)\s+\(\d+ frames,\s*",
    )
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            raw = match.group(1).strip().strip("`").strip()
            if raw:
                return Path(raw)
    return None
