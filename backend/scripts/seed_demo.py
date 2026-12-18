"""Seed one clearly labelled synthetic investigation from the repository fixture.

Run from backend/: python -m scripts.seed_demo --email investigator@example.test
The password is requested interactively and is never accepted as a CLI argument.
"""
from __future__ import annotations

import argparse
import getpass
import sys
import time
import uuid
from pathlib import Path

import httpx
from sqlalchemy import update

from app.core.db import SessionLocal
from app.models import Investigation
from app.services.processing_service import run_pending

API = "/api/v1"
TAG = "synthetic-demo"
TITLE = "TRACEPOINT Synthetic Access Log Demonstration"


def require(response: httpx.Response, expected: int | tuple[int, ...], action: str) -> dict:
    accepted = (expected,) if isinstance(expected, int) else expected
    if response.status_code not in accepted:
        raise RuntimeError(f"{action} failed ({response.status_code}): {response.text[:600]}")
    if not response.content:
        return {}
    return response.json()


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed a local synthetic TRACEPOINT case")
    parser.add_argument("--email", required=True, help="email of an existing active investigator")
    parser.add_argument("--api", default="http://127.0.0.1:8000", help="backend origin")
    args = parser.parse_args()
    password = getpass.getpass("Account password (not stored): ")
    fixture = Path(__file__).resolve().parents[2] / "sample_data" / "synthetic_access_log.csv"
    if not fixture.is_file():
        raise SystemExit(f"Synthetic fixture not found: {fixture}")

    with httpx.Client(base_url=args.api.rstrip("/"), timeout=45.0, follow_redirects=True) as client:
        login = require(client.post(f"{API}/auth/login", json={"email": args.email, "password": password}), 200, "Login")
        client.headers["Authorization"] = f"Bearer {login['access_token']}"

        existing = require(client.get(f"{API}/investigations", params={"tag": TAG, "page_size": 100}), 200, "Find existing demo")
        for case in existing.get("items", []):
            if case.get("title") == TITLE:
                print(f"Synthetic demo already exists: {case['id']}. No duplicate was created.")
                print("If an earlier seed stopped partway through, inspect reset_demo --help and reset it before reseeding.")
                return

        case = require(client.post(f"{API}/investigations", json={
            "title": TITLE,
            "description": "Fictional training data only; see sample_data/README.md.",
            "tags": [TAG, "training"],
        }), 201, "Create synthetic investigation")
        case_id = case["id"]
        # Flag the case immediately so the guarded reset tool can identify it if
        # any later import step fails. This flag is never set on other records.
        with SessionLocal.begin() as db:
            changed = db.execute(
                update(Investigation).where(Investigation.id == uuid.UUID(case_id)).values(is_synthetic=True)
            ).rowcount
            if changed != 1:
                raise RuntimeError("Could not mark the newly created demo case synthetic")

        upload = require(client.post(
            f"{API}/investigations/{case_id}/evidence",
            data={"description": "Fictional access log for workflow demonstration", "tags": "synthetic, training"},
            files={"files": (fixture.name, fixture.read_bytes(), "text/csv")},
        ), 201, "Upload sample CSV")
        evidence = upload["results"][0].get("evidence")
        if not evidence:
            raise RuntimeError(f"Upload did not create evidence: {upload}")

        # Process inline for deterministic local setup; if the server worker
        # already claimed the job this is harmless and the API is polled below.
        with SessionLocal() as db:
            run_pending(db, "tracepoint-demo-seed", limit=100)
        job_url = f"{API}/investigations/{case_id}/evidence/{evidence['id']}/jobs"
        deadline = time.monotonic() + 45
        while True:
            jobs = require(client.get(job_url, params={"page_size": 20}), 200, "Check analysis job")
            states = [job["status"] for job in jobs.get("items", [])]
            if "failed" in states:
                raise RuntimeError(f"Sample analysis failed: {jobs}")
            if any(state == "succeeded" for state in states):
                break
            if time.monotonic() >= deadline:
                raise RuntimeError("Timed out waiting for sample analysis; inspect backend worker logs")
            time.sleep(0.5)

        mapping = require(client.put(
            f"{API}/investigations/{case_id}/evidence/{evidence['id']}/mapping",
            json={"timestamp_field": "timestamp", "timezone": "UTC", "title_field": "actor",
                  "description_fields": ["action", "device"]},
        ), 200, "Save event mapping")
        require(client.post(f"{API}/investigations/{case_id}/evidence/{evidence['id']}/events/extract"), 200, "Extract timeline")
        entity = require(client.post(f"{API}/investigations/{case_id}/entities", json={
            "entity_type": "account", "label": "analyst-a",
        }), 201, "Create demonstration entity")
        finding = require(client.post(f"{API}/investigations/{case_id}/findings", json={
            "title": "Repeated documentation-range source address",
            "category": "access",
            "summary": "Several synthetic events share a reserved documentation-range IP address.",
            "confidence": "medium",
            "limitations": "The entire sample is generated training data; it is not a real incident.",
        }), 201, "Create demonstration finding")
        require(client.put(f"{API}/investigations/{case_id}/findings/{finding['id']}/links", json={"links": [
            {"link_type": "evidence", "target_id": evidence["id"], "observation": "See the synthetic CSV source."},
            {"link_type": "entity", "target_id": entity["id"], "observation": "Account label is present in the fixture."},
        ]}), 200, "Link finding provenance")
        report = require(client.post(f"{API}/investigations/{case_id}/reports", json={
            "title": "Synthetic training report",
        }), 201, "Generate sample report")

    print(f"Synthetic demo seeded: investigation {case_id}")
    print(f"Evidence SHA-256: {evidence['sha256']}")
    print(f"Report: {report['id']} ({report['size_bytes']} bytes)")
    print("All sample records are fictional. Use python -m scripts.reset_demo --apply to soft-delete synthetic cases.")


if __name__ == "__main__":
    try:
        main()
    except (httpx.HTTPError, RuntimeError, KeyError) as exc:
        sys.exit(str(exc))
