"""Local, content-addressed evidence storage.

Layout under STORAGE_ROOT:
    tmp/                                   in-flight uploads (*.part)
    originals/<investigation_uuid>/<aa>/<sha256>    write-once originals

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
import uuid
from functools import lru_cache
from pathlib import Path

_HEX64 = re.compile(r"^[0-9a-f]{64}$")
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