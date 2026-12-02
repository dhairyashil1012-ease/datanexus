"""Command Line Interface for administrative operations."""

import argparse
import sys
from app.db.session import SessionLocal
import app.annotation.models  # Ensure all annotation models are registered for relationships
import app.curation.db.models.job  # Ensure job models are registered
import app.project.models  # Ensure project models are registered
from app.auth.models import User
from app.core.security import hash_password


def create_admin(username: str, password: str, role: str = "SUPER_ADMIN"):
    """Create or update super admin user."""
    with SessionLocal() as db:
        user = db.query(User).filter(User.username == username).first()
        if user:
            print(f"Updating existing user '{username}' to role '{role}' and resetting password...")
            user.password_hash = hash_password(password)
            user.role = role
            user.is_active = True
        else:
            print(f"Creating new admin user '{username}' with role '{role}'...")
            user = User(
                username=username,
                password_hash=hash_password(password),
                role=role,
                is_active=True,
            )
            db.add(user)
        db.commit()
        db.refresh(user)
        print(f"Admin user '{username}' (id={user.id}, role={user.role}) successfully saved.")


def main():
    parser = argparse.ArgumentParser(description="Unified Platform CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    admin_parser = subparsers.add_parser("create-admin", help="Create or update an admin user")
    admin_parser.add_argument("--username", "-u", required=True, help="Username")
    admin_parser.add_argument("--password", "-p", required=True, help="Password")
    admin_parser.add_argument(
        "--role",
        "-r",
        default="SUPER_ADMIN",
        choices=["SUPER_ADMIN", "DATA_ENGINEER", "ANNOTATION_MANAGER", "ANNOTATOR"],
        help="Role",
    )

    args = parser.parse_args()
    if args.command == "create-admin":
        create_admin(args.username, args.password, args.role)


if __name__ == "__main__":
    main()
