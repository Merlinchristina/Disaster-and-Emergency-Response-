"""CLI script to securely provision or update a Platform Administrator account."""

import argparse
import os
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

# Set up paths
BACKEND_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BACKEND_DIR))

import auth_api

EMAIL_REGEX = re.compile(
    r"^(?!\.)(?!.*\.\.)[a-zA-Z0-9_.+-]+@(?!\.)(?!.*\.\.)[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+$"
)


def provision_admin(email: str, full_name: str, password: str, db_path: Path | None = None) -> None:
    target_db = db_path or auth_api.DB_PATH
    norm_email = email.strip().lower()

    if not EMAIL_REGEX.match(norm_email):
        raise ValueError(f"Invalid email address format: {email}")

    if len(full_name.strip()) < 2:
        raise ValueError("Full name must be at least 2 characters long.")

    if len(password) < 8 or not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        raise ValueError("Password must be at least 8 characters long and contain both letters and digits.")

    pwd_hash, salt = auth_api.hash_password(password)
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")

    conn = sqlite3.connect(target_db)
    conn.row_factory = sqlite3.Row
    try:
        auth_api.initialize_auth_tables(conn)

        user_cols = {row["name"] for row in conn.execute("PRAGMA table_info(users)").fetchall()}
        has_org_col = "organization_id" in user_cols

        existing = conn.execute("SELECT id, email, role FROM users WHERE email = ?", (norm_email,)).fetchone()
        if existing:
            if has_org_col:
                conn.execute(
                    """
                    UPDATE users
                    SET full_name = ?, role = 'Platform Administrator', password_hash = ?, salt = ?, is_active = 1, organization_id = 1
                    WHERE id = ?
                    """,
                    (full_name.strip(), pwd_hash, salt, existing["id"]),
                )
            else:
                conn.execute(
                    """
                    UPDATE users
                    SET full_name = ?, role = 'Platform Administrator', password_hash = ?, salt = ?, is_active = 1
                    WHERE id = ?
                    """,
                    (full_name.strip(), pwd_hash, salt, existing["id"]),
                )
            conn.commit()
            print(f"SUCCESS: Existing account '{norm_email}' has been updated to Platform Administrator.")
        else:
            if has_org_col:
                conn.execute(
                    """
                    INSERT INTO users (email, full_name, role, password_hash, salt, is_active, created_at, organization_id)
                    VALUES (?, ?, 'Platform Administrator', ?, ?, 1, ?, 1)
                    """,
                    (norm_email, full_name.strip(), pwd_hash, salt, now_iso),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO users (email, full_name, role, password_hash, salt, is_active, created_at)
                    VALUES (?, ?, 'Platform Administrator', ?, ?, 1, ?)
                    """,
                    (norm_email, full_name.strip(), pwd_hash, salt, now_iso),
                )
            conn.commit()
            print(f"SUCCESS: Platform Administrator account '{norm_email}' successfully created.")
    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser(description="Provision a Platform Administrator account for ResQCommand.")
    parser.add_argument("--email", required=True, help="Email address for the Platform Administrator")
    parser.add_argument("--name", default="Platform Administrator", help="Full name of administrator")
    parser.add_argument(
        "--password",
        default=os.environ.get("ADMIN_INITIAL_PASSWORD"),
        help="Password (or provide via ADMIN_INITIAL_PASSWORD env var / prompt)",
    )
    parser.add_argument("--db", default=None, help="Optional path to disaster.db")

    args = parser.parse_args()

    password = args.password
    if not password:
        import getpass
        password = getpass.getpass("Enter password for Platform Administrator: ")
        confirm = getpass.getpass("Confirm password: ")
        if password != confirm:
            print("ERROR: Passwords do not match.", file=sys.stderr)
            sys.exit(1)

    db_path = Path(args.db) if args.db else None
    try:
        provision_admin(args.email, args.name, password, db_path)
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
