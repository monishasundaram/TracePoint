import hashlib
import os
import stat
import time
import uuid

import pytest

from app.services.storage import LocalStorage, StorageError

INV = uuid.UUID(int=42)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def put(storage, data: bytes):
    temp = storage.new_temp_path()
    temp.write_bytes(data)
    key = storage.original_key(INV, digest(data))
    return temp, key


def test_commit_places_blob_at_content_addressed_key_and_makes_it_read_only(tmp_path):
    s = LocalStorage(tmp_path)
    temp, key = put(s, b"evidence bytes")
    assert s.commit_original(temp, key) is True
    assert not temp.exists()
    path = s.resolve(key)
    assert path.read_bytes() == b"evidence bytes"
    assert key == f"originals/{INV}/{digest(b'evidence bytes')[:2]}/{digest(b'evidence bytes')}"
    assert not (path.stat().st_mode & stat.S_IWUSR) or os.name == "nt"


def test_second_identical_commit_reuses_blob_and_discards_temp(tmp_path):
    s = LocalStorage(tmp_path)
    t1, key = put(s, b"same")
    t2, key2 = put(s, b"same")
    assert key == key2
    assert s.commit_original(t1, key) is True
    assert s.commit_original(t2, key2) is False
    assert not t2.exists() and s.exists(key)


def test_hash_file_matches_and_detects_modification_and_absence(tmp_path):
    s = LocalStorage(tmp_path)
    data = b"x" * (1024 * 1024 * 2 + 17)
    temp, key = put(s, data)
    s.commit_original(temp, key)
    assert s.hash_file(key) == (digest(data), len(data))

    path = s.resolve(key)
    os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    path.write_bytes(data + b"!")
    assert s.hash_file(key)[0] != digest(data)

    s.delete_original(key)
    with pytest.raises(FileNotFoundError):
        s.hash_file(key)


def test_resolve_blocks_traversal(tmp_path):
    s = LocalStorage(tmp_path)
    for bad in ("../outside", "originals/../../outside", "/etc/passwd"):
        with pytest.raises(StorageError):
            s.resolve(bad)


def test_original_key_rejects_non_hex_digest(tmp_path):
    for bad in ("../../x", "ABCDEF" * 11, "a" * 63, "g" * 64):
        with pytest.raises(StorageError):
            LocalStorage.original_key(INV, bad)


def test_discard_temp_is_idempotent(tmp_path):
    s = LocalStorage(tmp_path)
    t = s.new_temp_path()
    t.write_bytes(b"x")
    s.discard_temp(t)
    s.discard_temp(t)
    assert not t.exists()

    

def test_derived_files_are_written_atomically_and_names_are_validated(tmp_path):
    s = LocalStorage(tmp_path)
    key = s.derived_key(INV, uuid.UUID(int=1), uuid.UUID(int=2), "preview.jpg")
    s.write_derived(key, b"jpegbytes")
    assert s.resolve(key).read_bytes() == b"jpegbytes"
    assert not list(s.resolve(key).parent.glob("*.part"))
    s.delete_derived(key)
    assert not s.resolve(key).exists()
    for bad in ("../x.jpg", "a/b.jpg", "", ".hidden", "..", "x" * 101):
        with pytest.raises(StorageError):
            s.derived_key(INV, uuid.UUID(int=1), uuid.UUID(int=2), bad)


def test_sweep_temp_removes_only_old_part_files(tmp_path):
    s = LocalStorage(tmp_path)
    old, fresh = s.new_temp_path(), s.new_temp_path()
    old.write_bytes(b"x")
    fresh.write_bytes(b"y")
    long_ago = time.time() - 7200
    os.utime(old, (long_ago, long_ago))
    assert s.sweep_temp(3600) == 1
    assert not old.exists() and fresh.exists()