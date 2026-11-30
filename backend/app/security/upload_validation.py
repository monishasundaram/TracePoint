"""Upload validation. Standard library only, so it is unit-testable without the web stack.

The content signature is authoritative. The file extension must agree with it, and a
client-declared MIME type is only ever used to produce a *warning* (browsers on Windows
routinely label CSV files "application/vnd.ms-excel"). Uploaded bytes are never executed
and never interpreted beyond the parsing needed to prove the file is what it claims to be.
"""
from __future__ import annotations

import codecs
import csv
import io
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# extension -> evidence type value (matches the `evidence_type` enum)
EXTENSION_TYPES: dict[str, str] = {
    ".pdf": "pdf",
    ".txt": "txt",
    ".csv": "csv",
    ".json": "json",
    ".jsonl": "json",
    ".jpg": "jpeg",
    ".jpeg": "jpeg",
    ".png": "png",
}
BINARY_TYPES = {"pdf", "jpeg", "png"}
TEXT_TYPES = {"txt", "csv", "json"}

_MIME_OK: dict[str, set[str]] = {
    "pdf": {"application/pdf"},
    "png": {"image/png"},
    "jpeg": {"image/jpeg", "image/jpg", "image/pjpeg"},
    "txt": {"text/plain"},
    "csv": {"text/csv", "application/csv", "application/vnd.ms-excel", "text/plain"},
    "json": {
        "application/json", "text/json", "text/plain", "application/x-ndjson",
        "application/jsonl", "application/jsonlines",
    },
}
_MIME_GENERIC = {"", "application/octet-stream", "binary/octet-stream"}

_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
_MAX_FILENAME = 255
_READ_CHUNK = 1024 * 1024
_CSV_PROBE_BYTES = 64 * 1024
_CSV_PROBE_ROWS = 100


class UploadRejected(Exception):
    def __init__(
        self, code: str, message: str, status_code: int = 422, extra: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.extra = extra or {}


@dataclass
class ValidatedUpload:
    detected_type: str
    extension: str
    warnings: list[str] = field(default_factory=list)


def safe_display_filename(name: str | None) -> str:
    """Display-only name. Disk paths never contain user-supplied names, so this is not
    what prevents path traversal; it just keeps the UI, reports and logs clean."""
    name = (name or "").replace("\\", "/").split("/")[-1]
    name = _CONTROL_CHARS.sub("", name).strip().strip(".").strip()
    if not name:
        return "unnamed"
    if len(name) > _MAX_FILENAME:
        suffix = Path(name).suffix[:20]
        name = name[: _MAX_FILENAME - len(suffix)] + suffix
    return name


def extension_of(display_name: str) -> str:
    return Path(display_name).suffix.lower()


def sniff_binary(head: bytes) -> str | None:
    """Detect the supported binary formats from their magic bytes (offset 0 only)."""
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if head.startswith(b"%PDF-"):
        return "pdf"
    return None


def mime_warning(detected_type: str, declared: str | None) -> str | None:
    mime = (declared or "").split(";", 1)[0].strip().lower()
    if mime in _MIME_GENERIC or mime in _MIME_OK[detected_type]:
        return None
    return f"Declared MIME type '{mime}' does not match the detected type '{detected_type}'"


def _check_utf8_stream(path: Path) -> None:
    """Whole-file strict UTF-8 check (BOM tolerated) and NUL-byte rejection."""
    decoder = codecs.getincrementaldecoder("utf-8-sig")(errors="strict")
    try:
        with path.open("rb") as f:
            while True:
                chunk = f.read(_READ_CHUNK)
                if not chunk:
                    break
                if "\x00" in decoder.decode(chunk):
                    raise UploadRejected(
                        "INVALID_TEXT_ENCODING", "File contains NUL bytes and is not a text file"
                    )
            if "\x00" in decoder.decode(b"", final=True):
                raise UploadRejected(
                    "INVALID_TEXT_ENCODING", "File contains NUL bytes and is not a text file"
                )
    except UnicodeDecodeError:
        raise UploadRejected(
            "INVALID_TEXT_ENCODING",
            "Text files must be UTF-8. Convert the file (for example from UTF-16) and upload again.",
        )


def _validate_json(path: Path, extension: str) -> None:
    text = path.read_bytes().decode("utf-8-sig")  # encoding was verified by _check_utf8_stream
    try:
        if extension == ".jsonl":
            parsed = 0
            for lineno, line in enumerate(text.splitlines(), start=1):
                if not line.strip():
                    continue
                try:
                    json.loads(line)
                except json.JSONDecodeError as exc:
                    raise UploadRejected(
                        "INVALID_JSON", f"Invalid JSON on line {lineno}: {exc.msg}"
                    )
                parsed += 1
            if parsed == 0:
                raise UploadRejected("INVALID_JSON", "The JSONL file contains no records")
        else:
            json.loads(text)
    except json.JSONDecodeError as exc:
        raise UploadRejected(
            "INVALID_JSON", f"Invalid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}"
        )
    except RecursionError:
        raise UploadRejected("INVALID_JSON", "JSON is nested too deeply to process safely")


def _validate_csv(path: Path) -> None:
    with path.open("rb") as f:
        head = f.read(_CSV_PROBE_BYTES)
    probe = head.decode("utf-8-sig", errors="ignore")
    rows = 0
    try:
        for row in csv.reader(io.StringIO(probe, newline="")):
            if any(cell.strip() for cell in row):
                rows += 1
            if rows >= _CSV_PROBE_ROWS:
                break
    except csv.Error as exc:
        raise UploadRejected("INVALID_CSV", f"File could not be parsed as CSV: {exc}")
    if rows == 0:
        raise UploadRejected("INVALID_CSV", "The CSV file contains no data rows")


def validate_upload(
    filename: str, declared_mime: str | None, path: Path, size: int
) -> ValidatedUpload:
    """`filename` must already be sanitised. Raises UploadRejected on any problem."""
    if size <= 0:
        raise UploadRejected("EMPTY_FILE", "The file is empty")

    ext = extension_of(filename)
    ftype = EXTENSION_TYPES.get(ext)
    if ftype is None:
        allowed = ", ".join(sorted(EXTENSION_TYPES))
        shown = ext if ext else "(none)"
        raise UploadRejected(
            "UNSUPPORTED_FILE_TYPE",
            f"File type {shown} is not supported. Supported types: {allowed}",
            status_code=415,
        )

    with path.open("rb") as f:
        head = f.read(16)
    sniffed = sniff_binary(head)

    if ftype in BINARY_TYPES:
        if sniffed != ftype:
            found = sniffed or "no recognised signature"
            raise UploadRejected(
                "FILE_SIGNATURE_MISMATCH",
                f"The file extension says {ftype}, but the file content has {found}",
            )
    else:
        if sniffed is not None:
            raise UploadRejected(
                "FILE_SIGNATURE_MISMATCH",
                f"The file extension says {ftype}, but the file content is {sniffed}",
            )
        _check_utf8_stream(path)
        if ftype == "json":
            _validate_json(path, ext)
        elif ftype == "csv":
            _validate_csv(path)

    warnings: list[str] = []
    warning = mime_warning(ftype, declared_mime)
    if warning:
        warnings.append(warning)
    return ValidatedUpload(detected_type=ftype, extension=ext, warnings=warnings)