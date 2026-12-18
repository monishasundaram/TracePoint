"""Verify a TRACEPOINT custody or audit chain.

Run from the backend directory, for example:
    python -m scripts.verify_chain --chain custody --investigation-id <UUID>
    python -m scripts.verify_chain --chain audit --scope system
    python -m scripts.verify_chain --chain audit --scope inv:<UUID> --expected-head <SHA256>

An expected head must be stored independently of this database (for example in a
signed/exported report). The chain alone cannot detect removal of its final rows.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import uuid
from dataclasses import asdict

from app.core.db import SessionLocal
from app.security.hashchain import ChainVerification
from app.services.audit_service import verify_scope
from app.services.custody_service import verify_custody_chain

_HASH_RE = re.compile(r"^[0-9a-fA-F]{64}$")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Verify a TRACEPOINT custody or audit hash chain")
    parser.add_argument("--chain", required=True, choices=("custody", "audit"))
    parser.add_argument("--investigation-id", help="investigation UUID (required for custody)")
    parser.add_argument("--scope", help="audit scope: 'system' or 'inv:<UUID>' (required for audit)")
    parser.add_argument(
        "--expected-head",
        help="optional independently stored SHA-256 chain head; mismatch causes exit status 2",
    )
    return parser


def _resolve_args(parser: argparse.ArgumentParser, args: argparse.Namespace) -> tuple[uuid.UUID | None, str | None]:
    if args.expected_head is not None and not _HASH_RE.fullmatch(args.expected_head):
        parser.error("--expected-head must be exactly 64 hexadecimal characters")

    if args.chain == "custody":
        if not args.investigation_id:
            parser.error("--investigation-id is required for --chain custody")
        if args.scope is not None:
            parser.error("--scope is only used with --chain audit")
        try:
            return uuid.UUID(args.investigation_id), None
        except ValueError:
            parser.error("--investigation-id must be a valid UUID")

    if args.investigation_id is not None:
        parser.error("--investigation-id is only used with --chain custody")
    scope = args.scope
    if scope == "system":
        return None, scope
    if scope and scope.startswith("inv:"):
        try:
            return None, f"inv:{uuid.UUID(scope[4:])}"
        except ValueError:
            pass
    parser.error("--scope must be 'system' or 'inv:<valid UUID>' for --chain audit")


def verification_report(
    chain: str,
    scope: str,
    result: ChainVerification,
    expected_head: str | None = None,
) -> dict[str, object]:
    """Build JSON output without conflating chain validity with anchor comparison."""
    report: dict[str, object] = {"chain": chain, "scope": scope, **asdict(result)}
    if expected_head is not None:
        matches = result.head_hash == expected_head.lower()
        report["chain_valid"] = result.valid
        report["expected_head"] = expected_head.lower()
        report["expected_head_matches"] = matches
        report["valid"] = result.valid and matches
        if not matches:
            reason = "live chain head differs from the independently recorded expected head"
            report["anchor_reason"] = reason
            report["reason"] = report["reason"] or reason
    return report


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    investigation_id, audit_scope = _resolve_args(parser, args)

    with SessionLocal() as db:
        if args.chain == "custody":
            assert investigation_id is not None
            scope = f"investigation:{investigation_id}"
            result = verify_custody_chain(db, investigation_id)
        else:
            assert audit_scope is not None
            scope = audit_scope
            result = verify_scope(db, audit_scope)

    report = verification_report(args.chain, scope, result, args.expected_head)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["valid"] else 2


if __name__ == "__main__":
    sys.exit(main())
