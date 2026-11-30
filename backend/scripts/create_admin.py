"""Create (or promote) an administrator.

    python -m scripts.create_admin --email you@example.com --name "Your Name"
    python -m scripts.create_admin --email existing@example.com --name x --promote
"""
from __future__ import annotations

import argparse
import getpass
import sys

from app.core.db import SessionLocal
from app.models import ROLE_ADMINISTRATOR, User
from app.repositories import user_repo
from app.security.passwords import hash_password, validate_password_policy
from app.services.audit_service import SYSTEM_SCOPE, append_audit


def main() -> None:
    p = argparse.ArgumentParser(description="Create or promote a TRACEPOINT administrator")
    p.add_argument("--email", required=True)
    p.add_argument("--name", required=True, help="display name")
    p.add_argument("--promote", action="store_true", help="promote an existing user")
    args = p.parse_args()
    email = args.email.strip().lower()

    with SessionLocal() as db:
        role = user_repo.get_role(db, ROLE_ADMINISTRATOR)
        existing = user_repo.get_by_email(db, email)

        if args.promote:
            if existing is None:
                sys.exit(f"No user with email {email}")
            existing.roles = [role]
            db.flush()
            append_audit(db, scope=SYSTEM_SCOPE, action="USER_PROMOTED_BY_SCRIPT",
                         target_type="user", target_id=existing.id,
                         details={"role": ROLE_ADMINISTRATOR})
            db.commit()
            print(f"Promoted {email} to administrator.")
            return

        if existing is not None:
            sys.exit("A user with that email exists. Use --promote to make them an administrator.")

        password = getpass.getpass("Password: ")
        if password != getpass.getpass("Repeat password: "):
            sys.exit("Passwords do not match.")
        problems = validate_password_policy(password, email)
        if problems:
            sys.exit("Password rejected: " + "; ".join(problems))

        user = User(email=email, display_name=args.name.strip(), password_hash=hash_password(password))
        user.roles = [role]
        db.add(user)
        db.flush()
        append_audit(db, scope=SYSTEM_SCOPE, action="USER_CREATED_BY_SCRIPT",
                     target_type="user", target_id=user.id, details={"role": ROLE_ADMINISTRATOR})
        db.commit()
        print(f"Administrator {email} created.")


if __name__ == "__main__":
    main()