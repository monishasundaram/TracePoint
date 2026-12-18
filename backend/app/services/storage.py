"""Local, content-addressed evidence storage.

Layout under STORAGE_ROOT:
    tmp/                                   in-flight uploads (*.part)
    originals/<investigation_uuid>/<aa>/<sha256>    write-once originals
    derived/<investigation>/<evidence>/<job>/<name> regenerable artifacts (previews)

Disk paths are built only from UUIDs and hex digests, never from user-supplied names, so
path traversal is structurally impossible; resolve() adds a defence-in-depth check anyway.
Originals are made read-only after writing (best effort: POSIX mode 0400 / Windows read-only
attribute). That is a safety net against accidents, not a security boundary.
"""
from __future__ import annotations

import hashlib
import os
import re
import stat
import time
import uuid
from functools import lru_cache
from pathlib import Path

_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_SAFE_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}$")
_CHUNK = 1024 * 1024


class StorageError(Exception):
    pass


class LocalStorage:
    def __init__(self, root: str | os.PathLike[str]) -> None:
        self.root = Path(root).resolve()
        self.tmp_dir = self.root / "tmp"
        self.originals_dir = self.root / "originals"
        self.tmp_dir.mkdir(parents=True, exist_ok=True)
        self.originals_dir.mkdir(parents=True, exist_ok=True)

    # ---- paths ---------------------------------------------------------
    @staticmethod
    def original_key(investigation_id: uuid.UUID, sha256: str) -> str:
        if not _HEX64.match(sha256):
            raise StorageError("invalid sha256 digest")
        return f"originals/{investigation_id}/{sha256[:2]}/{sha256}"

    @staticmethod
    def derived_key(
        investigation_id: uuid.UUID, evidence_id: uuid.UUID, job_id: uuid.UUID, name: str
    ) -> str:
        if not _SAFE_NAME.match(name):
            raise StorageError("invalid derived file name")
        return f"derived/{investigation_id}/{evidence_id}/{job_id}/{name}"

    @staticmethod
    def report_key(investigation_id: uuid.UUID, report_id: uuid.UUID) -> str:
        """Stable report path from trusted UUIDs; never includes a user-supplied title."""
        return f"reports/{investigation_id}/{report_id}.pdf"

    def resolve(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if not path.is_relative_to(self.root):
            raise StorageError("storage key escapes the storage root")
        return path

    def new_temp_path(self) -> Path:
        return self.tmp_dir / f"{uuid.uuid4().hex}.part"

    # ---- operations ----------------------------------------------------
    def exists(self, key: str) -> bool:
        return self.resolve(key).is_file()

    def commit_original(self, temp_path: Path, key: str) -> bool:
        """Move a finished upload into place. Returns True if a new blob was created,
        False if an identical blob already existed (the temp file is then discarded)."""
        dest = self.resolve(key)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            self.discard_temp(temp_path)
            return False
        try:
            os.replace(temp_path, dest)
        except OSError:
            if dest.exists():  # lost a race with an identical upload
                self.discard_temp(temp_path)
                return False
            raise
        try:
            os.chmod(dest, stat.S_IREAD)
        except OSError:
            pass
        return True

    def discard_temp(self, temp_path: Path) -> None:
        try:
            temp_path.unlink(missing_ok=True)
        except OSError:
            pass

    def delete_original(self, key: str) -> None:
        path = self.resolve(key)
        try:
            os.chmod(path, stat.S_IWRITE)  # Windows cannot delete read-only files
            path.unlink(missing_ok=True)
        except OSError:
            pass

    def write_derived(self, key: str, data: bytes) -> None:
        """Derived artifacts (previews etc.) are regenerable and live apart from originals."""
        path = self.resolve(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(path.name + ".part")
        partial.write_bytes(data)
        os.replace(partial, path)

    def delete_derived(self, key: str) -> None:
        try:
            self.resolve(key).unlink(missing_ok=True)
        except OSError:
            pass

    def sweep_temp(self, max_age_seconds: int) -> int:
        """Remove abandoned in-flight uploads (for example after a crash). Returns the count."""
        removed = 0
        cutoff = time.time() - max_age_seconds
        for path in self.tmp_dir.glob("*.part"):
            try:
                if path.stat().st_mtime < cutoff:
                    path.unlink()
                    removed += 1
            except OSError:
                pass
        return removed

    def hash_file(self, key: str) -> tuple[str, int]:
        """Streaming SHA-256 of a stored blob. Raises FileNotFoundError if absent."""
        path = self.resolve(key)
        digest = hashlib.sha256()
        size = 0
        with path.open("rb") as f:
            while True:
                chunk = f.read(_CHUNK)
                if not chunk:
                    break
                size += len(chunk)
                digest.update(chunk)
        return digest.hexdigest(), size


@lru_cache
def get_storage() -> LocalStorage:
    from app.core.config import get_settings  # imported lazily to keep this module framework-free

    return LocalStorage(get_settings().storage_root)
