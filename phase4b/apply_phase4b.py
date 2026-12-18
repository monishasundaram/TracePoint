#!/usr/bin/env python
"""Applies TRACEPOINT Phase 4 / Part B to the repository.

Run from the repository root (the folder that contains `backend\\`):

    python phase4b\\apply_phase4b.py --check     # verify only; changes nothing
    python phase4b\\apply_phase4b.py             # apply

What it does
  1. copies the new files under phase4b\\files\\ into the repository (it never overwrites a file
     that already exists with different content),
  2. makes a small number of anchored edits to existing files (each anchor must match exactly once),
  3. backs up every existing file it edits to backend\\.phase4b_backup\\,
  4. compiles every edited Python file and restores the backups if anything fails.
Running it twice is safe: edits that are already present are reported and skipped.
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
FILES = HERE / "files"

# (file, label, old text, new text, text that proves the edit is already applied)
EDITS: list[tuple[str, str, str, str, str]] = [
    (
        "backend/app/models/evidence.py", "JobKind: add extract_events",
        '    verify_hash = "verify_hash"\n',
        '    verify_hash = "verify_hash"\n    extract_events = "extract_events"\n',
        'extract_events = "extract_events"',
    ),
    (
        "backend/app/schemas/analysis.py", "EventMapping: add assume_year",
        '    record_path: str | None = Field(None, max_length=200)  # JSON only: "/<top-level key>"\n',
        '    record_path: str | None = Field(None, max_length=200)  # JSON only: "/<top-level key>"\n'
        '    assume_year: int | None = Field(None, ge=1900, le=2200)  # supplies the year for syslog-style timestamps\n',
        "assume_year: int | None",
    ),
    (
        "backend/app/api/v1/router.py", "router: import timeline",
        "from app.api.v1 import admin, analysis, auth, evidence, health, investigations, users\n",
        "from app.api.v1 import admin, analysis, auth, evidence, health, investigations, timeline, users\n",
        "investigations, timeline, users",
    ),
    (
        "backend/app/api/v1/router.py", "router: include timeline",
        "api_router.include_router(analysis.router)\n",
        "api_router.include_router(analysis.router)\napi_router.include_router(timeline.router)\n",
        "api_router.include_router(timeline.router)",
    ),
    (
        "backend/app/services/analysis_service.py", "mapping: allow text evidence",
        '    if kind not in ("csv", "json"):\n'
        '        raise AppError(\n'
        '            "MAPPING_NOT_SUPPORTED",\n'
        '            "Timestamp mapping is available for CSV and JSON evidence. Text files are configured "\n'
        '            "when events are extracted.", 422,\n'
        '        )\n',
        '    if kind not in ("csv", "json", "txt"):\n'
        '        raise AppError(\n'
        '            "MAPPING_NOT_SUPPORTED",\n'
        '            "Timestamp mapping is available for CSV, JSON and text evidence.", 422,\n'
        '        )\n',
        'if kind not in ("csv", "json", "txt"):',
    ),
    (
        "backend/app/services/analysis_service.py", "mapping: text branch (detected patterns)",
        '    else:\n'
        '        candidates = meta.get(("json", "timestamp_candidates"), [])\n'
        '        known = {k["key"] for k in meta.get(("json", "record_keys"), [])} | {c["field"] for c in candidates}\n',
        '    elif kind == "txt":\n'
        '        # For text evidence the "field" is the detected timestamp pattern (iso8601, syslog_no_year, ...).\n'
        '        patterns = meta.get(("text", "timestamp_patterns"), [])\n'
        '        candidates = [\n'
        '            {"kind": p["kind"], "ambiguous": p["kind"] in ("syslog_no_year", "slash_date_time"),\n'
        '             "timezone_info": "explicit" if p["kind"] == "epoch_seconds_prefix" else "none"}\n'
        '            for p in patterns\n'
        '        ]\n'
        '        known = {p["kind"] for p in patterns}\n'
        '        candidate_key, dotted = "kind", False\n'
        '        for label, given in (("title_field", mapping.title_field),\n'
        '                             ("description_fields", mapping.description_fields),\n'
        '                             ("record_path", mapping.record_path)):\n'
        '            if given:\n'
        '                raise _bad_field(label, f"{label} does not apply to text evidence")\n'
        '    else:\n'
        '        candidates = meta.get(("json", "timestamp_candidates"), [])\n'
        '        known = {k["key"] for k in meta.get(("json", "record_keys"), [])} | {c["field"] for c in candidates}\n',
        'elif kind == "txt":\n        # For text evidence',
    ),
    (
        "backend/app/services/analysis_service.py", "mapping: a year is required for year-less timestamps",
        '            notes.append("These timestamps carry no year; a year will have to be supplied when events are extracted.")\n',
        '            if mapping.assume_year is None:\n'
        '                raise _bad_field(\n'
        '                    "assume_year",\n'
        '                    "assume_year is required: these timestamps record no year (for example syslog lines).",\n'
        '                )\n',
        'assume_year is required: these timestamps record no year',
    ),
    (
        "backend/app/services/analysis_service.py", "mapping: time-zone note wording",
        '        notes.append("The timestamps carry no time zone. UTC will be assumed and flagged on every extracted event.")\n',
        '        notes.append("Timestamps without a time zone in the data will be treated as UTC and flagged on every extracted event.")\n',
        "Timestamps without a time zone in the data will be treated as UTC",
    ),
    (
        "backend/app/services/analysis_service.py", "columns: text notes",
        '        notes.append("Timestamps in text files are configured when events are extracted (timeline phase).")\n',
        '        notes.append("For text evidence, choose one of the detected timestamp patterns as the timestamp field.")\n',
        "choose one of the detected timestamp patterns",
    ),
    (
        "backend/app/services/analysis_service.py", "columns: text mapping is supported",
        '"mapping_supported": kind in ("csv", "json"), "columns": columns,',
        '"mapping_supported": kind in ("csv", "json", "txt"), "columns": columns,',
        '"mapping_supported": kind in ("csv", "json", "txt")',
    ),
    (
        "backend/tests/integration/test_analysis.py", "test: text mapping now needs a detected pattern (name)",
        "def test_json_record_path_mapping_and_txt_mapping_not_supported(",
        "def test_json_record_path_mapping_and_txt_mapping_needs_a_detected_pattern(",
        "txt_mapping_needs_a_detected_pattern(",
    ),
    (
        "backend/tests/integration/test_analysis.py", "test: text mapping now needs a detected pattern (assertion)",
        '    assert r.status_code == 422 and r.json()["error"]["code"] == "MAPPING_NOT_SUPPORTED"\n',
        '    assert r.status_code == 422 and r.json()["error"]["code"] == "VALIDATION_ERROR"  # no timestamp pattern was detected in this text\n',
        '"VALIDATION_ERROR"  # no timestamp pattern was detected in this text',
    ),
]


def read(path: Path) -> tuple[str, bool]:
    raw = path.read_bytes()
    return raw.decode("utf-8").replace("\r\n", "\n"), b"\r\n" in raw


def write(path: Path, text: str, crlf: bool) -> None:
    path.write_bytes((text.replace("\n", "\r\n") if crlf else text).encode("utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Apply TRACEPOINT Phase 4 / Part B")
    parser.add_argument("--check", action="store_true", help="verify only; change nothing")
    parser.add_argument("--repo", default=".", help="repository root (default: current folder)")
    args = parser.parse_args()
    repo = Path(args.repo).resolve()

    problems: list[str] = []
    if not (repo / "backend" / "app" / "main.py").exists():
        print(f"ERROR: {repo} does not look like the repository root (backend\\app\\main.py not found).\n"
              "       Run this from the folder that contains 'backend', or pass --repo.")
        return 1
    if not (repo / "backend" / "migrations" / "versions" / "0003_job_queue_clock.py").exists():
        problems.append("migration 0003_job_queue_clock.py is missing: apply the job-ordering fix from the previous step first")
    if not (repo / "backend" / "app" / "timeline_engine" / "extract.py").exists():
        problems.append("backend\\app\\timeline_engine\\extract.py is missing: finish Phase 4 Part A first")

    # ---- plan new files
    new_files: list[tuple[Path, Path]] = []
    identical = 0
    for src in sorted(p for p in FILES.rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"):
        rel = src.relative_to(FILES)
        dest = repo / rel
        if dest.exists():
            if dest.read_bytes().replace(b"\r\n", b"\n") == src.read_bytes().replace(b"\r\n", b"\n"):
                identical += 1
            else:
                problems.append(f"{rel} already exists and differs from the Phase 4B version; not overwriting it")
        else:
            new_files.append((src, dest))

    # ---- plan edits
    plan: list[tuple[Path, str, str, str]] = []
    skipped = 0
    for rel, label, old, new, marker in EDITS:
        path = repo / rel
        if not path.exists():
            problems.append(f"{rel}: file not found ({label})")
            continue
        text, _ = read(path)
        if marker in text:
            skipped += 1
            continue
        count = text.count(old)
        if count != 1:
            problems.append(f"{rel}: cannot apply '{label}': expected to find its anchor once, found {count} time(s)")
            continue
        plan.append((path, label, old, new))

    if problems:
        print("Cannot apply Phase 4B. Nothing was changed.\n")
        for p in problems:
            print(f"  - {p}")
        print("\nSend me this output and the file named above, and I will adjust the edit.")
        return 1

    print(f"Checks passed: {len(new_files)} file(s) to add ({identical} already present), "
          f"{len(plan)} edit(s) to make ({skipped} already applied).")
    if args.check:
        print("--check given: nothing was changed.")
        return 0

    # ---- apply
    backup_root = repo / "backend" / ".phase4b_backup"
    edited: dict[Path, tuple[str, bool]] = {}
    originals: dict[Path, bytes] = {}
    for path, _, _, _ in plan:
        if path not in originals:
            originals[path] = path.read_bytes()
            backup = backup_root / path.relative_to(repo)
            backup.parent.mkdir(parents=True, exist_ok=True)
            backup.write_bytes(originals[path])
    for path, label, old, new in plan:
        text, crlf = edited.get(path) or read(path)
        edited[path] = (text.replace(old, new, 1), crlf)
        print(f"  edit  {path.relative_to(repo)}  [{label}]")

    try:
        for path, (text, crlf) in edited.items():
            compile(text, str(path), "exec")  # syntax check before anything is written
        for src, dest in new_files:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
            print(f"  add   {dest.relative_to(repo)}")
        for path, (text, crlf) in edited.items():
            write(path, text, crlf)
    except Exception as exc:  # restore everything we touched
        for path, data in originals.items():
            path.write_bytes(data)
        for _, dest in new_files:
            if dest.exists():
                dest.unlink()
        print(f"\nERROR: {exc}\nAll changes were rolled back.")
        return 1

    print("\nDone. Backups of edited files are in backend\\.phase4b_backup\\ (add that folder to .gitignore).")
    print("Next:  cd backend; alembic upgrade head   (ends at 0004_events), then  pytest -q")
    return 0


if __name__ == "__main__":
    sys.exit(main())
