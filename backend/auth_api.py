"""Authentication and session management module for ResQCommand Disaster Platform."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import hmac
import os
from pathlib import Path
import re
import secrets
import sqlite3
from typing import Any

from fastapi import APIRouter, Cookie, Header, HTTPException, Response, status
from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

DB_PATH = Path(
    os.environ.get(
        "DISASTER_DATABASE_PATH",
        str(Path(__file__).with_name("disaster.db")),
    )
)

SESSION_COOKIE_NAME = "resq_session_token"
SESSION_DURATION_SECONDS = int(os.environ.get("SESSION_DURATION_SECONDS", "86400"))  # 24 hours
PASSWORD_SALT_BYTES = 16
PBKDF2_ITERATIONS = 100_000

# Roles supported by the disaster response system
ALL_VALID_ROLES = {
    "Administrator",
    "Platform Administrator",
    "Organization Administrator",
    "Dispatcher",
    "Field Responder",
    "Community Coordinator",
    "Volunteer",
}
SUPPORTED_ROLES = ALL_VALID_ROLES
PUBLIC_REGISTRATION_ROLES = {
    "Dispatcher",
    "Field Responder",
    "Community Coordinator",
    "Volunteer",
}

router = APIRouter(prefix="/api/auth", tags=["authentication"])


@contextmanager
def auth_connection():
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize_auth_tables(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT NOT NULL UNIQUE COLLATE NOCASE,
            full_name TEXT NOT NULL,
            role TEXT NOT NULL,
            password_hash TEXT NOT NULL,
            salt TEXT NOT NULL,
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            last_login TEXT
        );

        CREATE TABLE IF NOT EXISTS sessions (
            token_hash TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            last_activity TEXT NOT NULL,
            ip_address TEXT,
            user_agent TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_sessions_user_id ON sessions(user_id);
        CREATE INDEX IF NOT EXISTS idx_sessions_expires_at ON sessions(expires_at);
        """
    )


def hash_password(password: str, salt_hex: str | None = None) -> tuple[str, str]:
    if salt_hex is None:
        salt_bytes = secrets.token_bytes(PASSWORD_SALT_BYTES)
        salt_hex = salt_bytes.hex()
    else:
        salt_bytes = bytes.fromhex(salt_hex)

    derived = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt_bytes,
        PBKDF2_ITERATIONS,
    )
    return derived.hex(), salt_hex


def verify_password(plain_password: str, password_hash: str, salt_hex: str) -> bool:
    try:
        derived_hex, _ = hash_password(plain_password, salt_hex)
        return hmac.compare_digest(derived_hex, password_hash)
    except Exception:
        return False


def hash_session_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


EMAIL_REGEX = re.compile(
    r"^(?!\.)(?!.*\.\.)[a-zA-Z0-9_.+-]+@(?!\.)(?!.*\.\.)[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+$"
)


# ---------- PYDANTIC SCHEMAS ----------

class UserRegister(BaseModel):
    full_name: str | None = Field(default=None, max_length=100)
    name: str | None = Field(default=None, max_length=100)
    email: str = Field(min_length=5, max_length=150)
    password: str = Field(min_length=8, max_length=128)
    role: str = Field(default="Field Responder")
    organization_id: int | None = Field(default=None)
    terms_accepted: bool = Field(default=False)

    @model_validator(mode="before")
    @classmethod
    def reconcile_name(cls, data: Any) -> Any:
        if isinstance(data, dict):
            resolved = data.get("full_name") or data.get("name")
            if resolved is None or not str(resolved).strip():
                raise ValueError("Full name must be at least 2 characters.")
            cleaned = str(resolved).strip()
            data["full_name"] = cleaned
            data["name"] = cleaned
        elif hasattr(data, "full_name") or hasattr(data, "name"):
            resolved = getattr(data, "full_name", None) or getattr(data, "name", None)
            if resolved is None or not str(resolved).strip():
                raise ValueError("Full name must be at least 2 characters.")
        return data

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not EMAIL_REGEX.match(cleaned):
            raise ValueError("Enter a valid email address.")
        return cleaned

    @field_validator("full_name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Full name must be at least 2 characters.")
        return cleaned

    @field_validator("password")
    @classmethod
    def validate_password_strength(cls, value: str) -> str:
        if len(value) < 8:
            raise ValueError("Password must be at least 8 characters long.")
        if not re.search(r"[A-Za-z]", value):
            raise ValueError("Password must include at least one letter.")
        if not re.search(r"\d", value):
            raise ValueError("Password must include at least one digit.")
        return value

    @field_validator("role")
    @classmethod
    def validate_role(cls, value: str) -> str:
        # Match case-insensitively against PUBLIC_REGISTRATION_ROLES
        raw = value.strip()
        matched = None
        for r in PUBLIC_REGISTRATION_ROLES:
            if r.lower() == raw.lower():
                matched = r
                break
        if matched is None:
            if "admin" in raw.lower():
                raise ValueError("Public registration for Administrator is not permitted. Contact a system admin.")
            raise ValueError(f"Role must be one of {sorted(PUBLIC_REGISTRATION_ROLES)}.")
        return matched

    @field_validator("terms_accepted")
    @classmethod
    def require_terms(cls, value: bool) -> bool:
        if not value:
            raise ValueError("You must acknowledge the operational emergency protocols to register.")
        return value


class UserLogin(BaseModel):
    email: str = Field(min_length=5, max_length=150)
    password: str = Field(min_length=1, max_length=128)
    remember_me: bool = Field(default=False)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not EMAIL_REGEX.match(cleaned):
            raise ValueError("Enter a valid email address.")
        return cleaned


class UserOut(BaseModel):
    id: int
    email: str
    full_name: str
    role: str
    created_at: str
    last_login: str | None = None
    token: str | None = None
    organization_id: int | None = None
    organization_name: str | None = None
    organization_code: str | None = None
    community_id: int | None = None
    community_name: str | None = None


# ---------- HELPER FOR CURRENT USER ----------

def get_session_token_from_request(
    cookie_token: Any = None,
    auth_header: Any = None,
) -> str | None:
    if isinstance(cookie_token, str) and cookie_token.strip():
        return cookie_token.strip()
    if isinstance(auth_header, str):
        scheme, _, token = auth_header.partition(" ")
        if scheme.lower() == "bearer" and token.strip():
            return token.strip()
    return None


def get_current_user_from_db(
    token: str | None,
) -> dict[str, Any] | None:
    if not token or len(token) < 16:
        return None
    token_hash = hash_session_token(token)
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")

    with auth_connection() as conn:
        has_org_table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='organizations'"
        ).fetchone() is not None

        if has_org_table:
            session = conn.execute(
                """
                SELECT s.*, u.email, u.full_name, u.role, u.is_active, u.created_at, u.last_login,
                       u.organization_id, o.name AS organization_name, o.code AS organization_code
                FROM sessions s
                JOIN users u ON u.id = s.user_id
                LEFT JOIN organizations o ON o.id = u.organization_id
                WHERE s.token_hash = ? AND s.expires_at > ?
                """,
                (token_hash, now_iso),
            ).fetchone()
        else:
            session = conn.execute(
                """
                SELECT s.*, u.email, u.full_name, u.role, u.is_active, u.created_at, u.last_login
                FROM sessions s
                JOIN users u ON u.id = s.user_id
                WHERE s.token_hash = ? AND s.expires_at > ?
                """,
                (token_hash, now_iso),
            ).fetchone()

        if session is None or not session["is_active"]:
            return None

        # Update last_activity timestamp
        conn.execute(
            "UPDATE sessions SET last_activity = ? WHERE token_hash = ?",
            (now_iso, token_hash),
        )

        session_keys = session.keys()
        user_role = session["role"]
        raw_org_id = session["organization_id"] if "organization_id" in session_keys else None
        
        # Volunteers and independent community coordinators without org keep None
        if raw_org_id is None and user_role in ("Volunteer", "Community Coordinator"):
            org_id = None
            org_name = None
            org_code = None
        else:
            org_id = raw_org_id if raw_org_id else 1
            org_name = session["organization_name"] if "organization_name" in session_keys and session["organization_name"] else "Tamil Nadu Disaster Response Force"
            org_code = session["organization_code"] if "organization_code" in session_keys and session["organization_code"] else "TNDRF"

        # Check community membership if community tables exist
        community_id = None
        community_name = None
        has_community_table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='communities'"
        ).fetchone() is not None
        if has_community_table:
            # Check if coordinator or member
            cm = conn.execute(
                """
                SELECT c.id, c.name FROM communities c
                WHERE c.coordinator_user_id = ?
                LIMIT 1
                """,
                (session["user_id"],),
            ).fetchone()
            if not cm:
                cm = conn.execute(
                    """
                    SELECT c.id, c.name FROM community_members m
                    JOIN communities c ON c.id = m.community_id
                    WHERE m.user_id = ? AND m.status = 'Approved'
                    LIMIT 1
                    """,
                    (session["user_id"],),
                ).fetchone()
            if cm:
                community_id = cm["id"]
                community_name = cm["name"]

        return {
            "id": session["user_id"],
            "email": session["email"],
            "full_name": session["full_name"],
            "role": session["role"],
            "created_at": session["created_at"],
            "last_login": session["last_login"],
            "organization_id": org_id,
            "organization_name": org_name,
            "organization_code": org_code,
            "community_id": community_id,
            "community_name": community_name,
        }


# ---------- ENDPOINTS ----------

@router.post("/register", status_code=status.HTTP_201_CREATED, response_model=UserOut)
def register_user(payload: UserRegister, response: Response) -> dict[str, Any]:
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    norm_email = payload.email.lower().strip()

    with auth_connection() as conn:
        existing = conn.execute(
            "SELECT id FROM users WHERE email = ?", (norm_email,)
        ).fetchone()
        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with this email address already exists.",
            )

        password_hash, salt = hash_password(payload.password)

        # For independent roles (Volunteer) or Community Coordinator without org, allow None
        if payload.role in ("Volunteer", "Community Coordinator") and payload.organization_id is None:
            org_id = None
            org_name = None
            org_code = None
        else:
            org_id = payload.organization_id or 1
            org_name = "Tamil Nadu Disaster Response Force"
            org_code = "TNDRF"
            has_org_table = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='organizations'"
            ).fetchone() is not None
            if has_org_table and org_id:
                org = conn.execute("SELECT id, name, code FROM organizations WHERE id = ?", (org_id,)).fetchone()
                if org is None:
                    org_id = 1
                    org = conn.execute("SELECT id, name, code FROM organizations WHERE id = 1").fetchone()
                if org:
                    org_name = org["name"]
                    org_code = org["code"]

        has_user_org_col = "organization_id" in {
            row["name"] for row in conn.execute("PRAGMA table_info(users)").fetchall()
        }
        if has_user_org_col:
            cursor = conn.execute(
                """
                INSERT INTO users (email, full_name, role, password_hash, salt, is_active, created_at, last_login, organization_id)
                VALUES (?, ?, ?, ?, ?, 1, ?, NULL, ?)
                """,
                (norm_email, payload.full_name, payload.role, password_hash, salt, now_iso, org_id),
            )
        else:
            cursor = conn.execute(
                """
                INSERT INTO users (email, full_name, role, password_hash, salt, is_active, created_at, last_login)
                VALUES (?, ?, ?, ?, ?, 1, ?, NULL)
                """,
                (norm_email, payload.full_name, payload.role, password_hash, salt, now_iso),
            )
        user_id = cursor.lastrowid

        # Automatically issue a session for seamless sign-up experience
        token = secrets.token_urlsafe(32)
        token_hash = hash_session_token(token)
        expires_at = datetime.fromtimestamp(
            datetime.now(timezone.utc).timestamp() + SESSION_DURATION_SECONDS,
            timezone.utc,
        ).isoformat(timespec="seconds")

        conn.execute(
            """
            INSERT INTO sessions (token_hash, user_id, created_at, expires_at, last_activity)
            VALUES (?, ?, ?, ?, ?)
            """,
            (token_hash, user_id, now_iso, expires_at, now_iso),
        )

    # Set httpOnly session cookie
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=SESSION_DURATION_SECONDS,
        httponly=True,
        samesite="lax",
        secure=False,  # Local dev over HTTP; in production, orchestrator sets secure=True
        path="/",
    )

    return {
        "id": user_id,
        "email": norm_email,
        "full_name": payload.full_name,
        "role": payload.role,
        "created_at": now_iso,
        "last_login": None,
        "token": token,
        "organization_id": org_id,
        "organization_name": org_name,
        "organization_code": org_code,
    }


@router.post("/login", response_model=UserOut)
def login_user(payload: UserLogin, response: Response) -> dict[str, Any]:
    norm_email = payload.email.lower().strip()
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")

    with auth_connection() as conn:
        has_org_table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='organizations'"
        ).fetchone() is not None

        if has_org_table:
            user = conn.execute(
                """
                SELECT u.*, o.name AS organization_name, o.code AS organization_code
                FROM users u
                LEFT JOIN organizations o ON o.id = u.organization_id
                WHERE u.email = ?
                """,
                (norm_email,),
            ).fetchone()
        else:
            user = conn.execute(
                "SELECT * FROM users WHERE email = ?",
                (norm_email,),
            ).fetchone()

        if user is None or not user["is_active"]:
            # Protect against timing attacks with dummy verification
            hash_password("dummy_password", "0" * 32)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password.",
            )

        if not verify_password(payload.password, user["password_hash"], user["salt"]):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password.",
            )

        # Update last login
        conn.execute(
            "UPDATE users SET last_login = ? WHERE id = ?",
            (now_iso, user["id"]),
        )

        duration = SESSION_DURATION_SECONDS * 7 if payload.remember_me else SESSION_DURATION_SECONDS
        token = secrets.token_urlsafe(32)
        token_hash = hash_session_token(token)
        expires_at = datetime.fromtimestamp(
            datetime.now(timezone.utc).timestamp() + duration,
            timezone.utc,
        ).isoformat(timespec="seconds")

        conn.execute(
            """
            INSERT INTO sessions (token_hash, user_id, created_at, expires_at, last_activity)
            VALUES (?, ?, ?, ?, ?)
            """,
            (token_hash, user["id"], now_iso, expires_at, now_iso),
        )

    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=duration,
        httponly=True,
        samesite="lax",
        secure=False,
        path="/",
    )

    keys = user.keys() if hasattr(user, "keys") else []
    user_role = user["role"]
    raw_org_id = user["organization_id"] if "organization_id" in keys else None
    if raw_org_id is None and user_role in ("Volunteer", "Community Coordinator"):
        org_id = None
        org_name = None
        org_code = None
    else:
        org_id = raw_org_id if raw_org_id else 1
        org_name = user["organization_name"] if "organization_name" in keys and user["organization_name"] else "Tamil Nadu Disaster Response Force"
        org_code = user["organization_code"] if "organization_code" in keys and user["organization_code"] else "TNDRF"

    community_id = None
    community_name = None
    with auth_connection() as conn_comm:
        has_comm = conn_comm.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='communities'").fetchone() is not None
        if has_comm:
            cm = conn_comm.execute("SELECT id, name FROM communities WHERE coordinator_user_id = ? LIMIT 1", (user["id"],)).fetchone()
            if not cm:
                cm = conn_comm.execute(
                    "SELECT c.id, c.name FROM community_members m JOIN communities c ON c.id = m.community_id WHERE m.user_id = ? AND m.status = 'Approved' LIMIT 1",
                    (user["id"],),
                ).fetchone()
            if cm:
                community_id = cm["id"]
                community_name = cm["name"]

    return {
        "id": user["id"],
        "email": user["email"],
        "full_name": user["full_name"],
        "role": user["role"],
        "created_at": user["created_at"],
        "last_login": now_iso,
        "token": token,
        "organization_id": org_id,
        "organization_name": org_name,
        "organization_code": org_code,
        "community_id": community_id,
        "community_name": community_name,
    }


@router.get("/me", response_model=UserOut)
def get_authenticated_user(
    resq_session_token: str | None = Cookie(default=None),
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    token = get_session_token_from_request(resq_session_token, authorization)
    user = get_current_user_from_db(token)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired or not authenticated.",
        )
    return user


@router.post("/logout")
def logout_user(
    response: Response,
    resq_session_token: str | None = Cookie(default=None),
    authorization: str | None = Header(default=None),
) -> dict[str, str]:
    token = get_session_token_from_request(resq_session_token, authorization)
    if token:
        token_hash = hash_session_token(token)
        with auth_connection() as conn:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))

    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
    )
    return {"message": "Logged out successfully."}
