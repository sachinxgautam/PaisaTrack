"""Safely initialize PaisaTrack's SQLAlchemy schema once from an admin terminal.

The DATABASE_URL can be supplied through the process environment. If it is not
set, this script prompts for it without echoing the value. It never prints the
URL, drops tables, or deletes records.
"""

from getpass import getpass
import argparse
import os
from pathlib import Path
import secrets
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from sqlalchemy.exc import SQLAlchemyError

from app import _initialize_schema, create_app, db
from app.models import User


def _verify_registration(app) -> None:
    """Exercise registration and remove only the temporary account it creates."""
    email = f"schema-check-{secrets.token_hex(8)}@example.invalid"
    client = app.test_client()
    try:
        csrf_response = client.get("/api/auth/csrf")
        if csrf_response.status_code != 200:
            raise RuntimeError("Could not obtain a CSRF token for the registration check.")
        response = client.post(
            "/api/auth/register",
            json={
                "name": "Schema Check",
                "email": email,
                "password": secrets.token_urlsafe(24),
            },
            headers={"X-CSRF-Token": csrf_response.get_json()["csrf_token"]},
        )
        if response.status_code != 201:
            raise RuntimeError("Registration endpoint did not accept the temporary schema check.")
    finally:
        # The registration check writes one uniquely named row. Remove only
        # that row; never touch any existing account or finance record.
        with app.app_context():
            try:
                temporary_user = User.query.filter_by(email=email).first()
                if temporary_user is not None:
                    db.session.delete(temporary_user)
                    db.session.commit()
            except SQLAlchemyError:
                db.session.rollback()
                raise


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--verify-registration",
        action="store_true",
        help="also exercise registration, then remove only its temporary test account",
    )
    args = parser.parse_args()

    database_url = os.environ.get("DATABASE_URL", "").strip()
    if not database_url:
        database_url = getpass("Enter DATABASE_URL (input hidden): ").strip()
    if not database_url:
        print("DATABASE_URL is required; no schema changes were made.", file=sys.stderr)
        return 2

    # Keep the value in this process only. It is never printed or written to disk.
    os.environ["DATABASE_URL"] = database_url
    app = None
    try:
        app = create_app()
        with app.app_context():
            _initialize_schema()
        if args.verify_registration:
            _verify_registration(app)
    except (SQLAlchemyError, RuntimeError, ValueError):
        print(
            "Database initialization failed. Check the URL format, network access, "
            "and database schema privileges; no existing tables or rows were dropped.",
            file=sys.stderr,
        )
        return 1
    finally:
        if app is not None:
            with app.app_context():
                db.session.remove()
                db.engine.dispose()

    print("Database schema initialized; existing tables and records were preserved.")
    if args.verify_registration:
        print("Registration endpoint verified; temporary test account removed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
