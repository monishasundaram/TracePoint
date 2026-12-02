import hashlib
import os
import stat
from pathlib import Path

from app.core.config import get_settings
from tests.helpers import API  # noqa: F401  (re-exported for convenience)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def blob_path(inv_id: str, digest: str) -> Path:
    root = Path(get_settings().storage_root).resolve()
    return root / "originals" / inv_id / digest[:2] / digest


def make_case(actor, title="Analysis test case") -> str:
    r = actor.post(f"{API}/investigations", json={"title": title})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def upload(actor, inv_id, *files, data=None):
    payload = [("files", (name, content, mime)) for name, content, mime in files]
    return actor.post(f"{API}/investigations/{inv_id}/evidence", files=payload, data=data or {})


def upload_one(actor, inv_id, name, content, mime="text/plain", data=None) -> dict:
    r = upload(actor, inv_id, (name, content, mime), data=data)
    assert r.status_code == 201, r.text
    result = r.json()["results"][0]
    assert result["status"] == "created", r.text
    return result["evidence"]


def process_all(db_session) -> int:
    from app.services.processing_service import run_pending

    return run_pending(db_session, "test-worker")


def tamper(path: Path, new_content: bytes) -> None:
    os.chmod(path, stat.S_IWRITE | stat.S_IREAD)  # originals are read-only; simulate outside tampering
    path.write_bytes(new_content)


def remove(path: Path) -> None:
    os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    path.unlink()