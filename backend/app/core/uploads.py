"""Validation and storage of uploaded documents (receipt evidences, request attachments).

Same rules for every upload: extension in the allow list, declared MIME type matching the
extension, size limit, non-empty content and a file signature ("magic bytes") matching the type.
Files are written atomically under ``UPLOAD_DIR/<area>`` with a random name; the client-provided
name is only kept (sanitized) as metadata.
"""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from flask import current_app

from app.core.errors import AppError, NotFoundError, ValidationError, field_error

# extension -> content type
DOCUMENT_TYPES: dict[str, str] = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".pdf": "application/pdf",
}
DEFAULT_MAX_BYTES = 10 * 1024 * 1024
_UNSAFE_NAME = re.compile(r"[\x00-\x1f\x7f/\\:*?\"<>|]+")


def signature_ok(content_type: str, head: bytes) -> bool:
    if content_type == "image/jpeg":
        return head.startswith(b"\xff\xd8\xff")
    if content_type == "image/png":
        return head.startswith(b"\x89PNG\r\n\x1a\n")
    if content_type == "image/webp":
        return len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    if content_type == "application/pdf":
        return head.startswith(b"%PDF-")
    return False


def sanitize_file_name(raw: str | None, extension: str, default_stem: str = "evidencia") -> str:
    """Base name only, no control / path characters, at most 255 characters (extension kept)."""
    name = (raw or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = _UNSAFE_NAME.sub("_", name).strip(" .")
    if not name or not name.lower().endswith(extension):
        name = f"{name or default_stem}{extension}" if name else f"{default_stem}{extension}"
    if len(name) > 255:
        stem = name[: -len(extension)]
        name = stem[: 255 - len(extension)] + extension
    return name


def unsupported_file(message: str) -> AppError:
    return AppError(
        message,
        code="unsupported_file_type",
        status_code=415,
        details={**field_error("file", message), "allowed": sorted(set(DOCUMENT_TYPES.values()))},
    )


@dataclass(frozen=True)
class ValidatedUpload:
    content: bytes
    content_type: str
    extension: str
    sha256: str
    file_name: str

    @property
    def size(self) -> int:
        return len(self.content)


def validate_upload(
    upload: Any, *, max_bytes: int | None = None, default_stem: str = "evidencia"
) -> ValidatedUpload:
    """Read and validate an uploaded file (werkzeug ``FileStorage``). Raises 422 (missing /
    empty), 415 ``unsupported_file_type`` (extension, declared type or signature) or 413
    ``file_too_large``."""
    if upload is None or not getattr(upload, "filename", None):
        message = "Adjunte un archivo."
        raise ValidationError(message, details=field_error("file", message))

    extension = Path(upload.filename.replace("\\", "/")).suffix.lower()
    content_type = DOCUMENT_TYPES.get(extension)
    if content_type is None:
        raise unsupported_file("Tipo de archivo no admitido: JPEG, PNG, WEBP o PDF.")
    declared = (upload.mimetype or "").lower()
    if declared != content_type:
        raise unsupported_file("El tipo declarado del archivo no coincide con su extensión.")

    if max_bytes is None:
        max_bytes = int(current_app.config.get("EVIDENCE_MAX_BYTES", DEFAULT_MAX_BYTES))
    content = upload.stream.read(max_bytes + 1)
    if len(content) > max_bytes:
        raise AppError(
            f"El archivo supera el máximo de {max_bytes // (1024 * 1024)} MB.",
            code="file_too_large",
            status_code=413,
            details={"max_bytes": max_bytes},
        )
    if not content:
        message = "El archivo está vacío."
        raise ValidationError(message, details=field_error("file", message))
    if not signature_ok(content_type, content[:16]):
        raise unsupported_file("El contenido del archivo no corresponde a su tipo.")
    return ValidatedUpload(
        content=content,
        content_type=content_type,
        extension=extension,
        sha256=hashlib.sha256(content).hexdigest(),
        file_name=sanitize_file_name(upload.filename, extension, default_stem),
    )


def upload_root(area: str) -> Path:
    return Path(current_app.config["UPLOAD_DIR"]) / area


def store_upload(area: str, upload: ValidatedUpload) -> tuple[str, Path]:
    """Write the file atomically with a random name. Returns ``(stored_name, path)``; the caller
    deletes ``path`` if its database transaction fails."""
    stored_name = f"{uuid.uuid4().hex}{upload.extension}"
    root = upload_root(area)
    root.mkdir(parents=True, exist_ok=True)
    final_path = root / stored_name
    fd, tmp_name = tempfile.mkstemp(dir=root, prefix=".upload-")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(upload.content)
        os.replace(tmp_name, final_path)
    except OSError:
        Path(tmp_name).unlink(missing_ok=True)
        raise
    return stored_name, final_path


def stored_file_path(area: str, stored_name: str, missing_message: str) -> Path:
    """Resolved path of a stored file; never outside the area directory (404 otherwise)."""
    root = upload_root(area).resolve()
    path = (root / stored_name).resolve()
    if path.parent != root or not path.is_file():
        raise NotFoundError(missing_message)
    return path
