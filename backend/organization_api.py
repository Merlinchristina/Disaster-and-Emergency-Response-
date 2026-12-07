"""Organization-based access control, resource sharing, and cross-team assistance module."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator, model_validator

from auth_api import (
    get_current_user_from_db,
    get_session_token_from_request,
)

DB_PATH = Path(
    os.environ.get(
        "DISASTER_DATABASE_PATH",
        str(Path(__file__).with_name("disaster.db")),
    )
)

router = APIRouter(prefix="/api/organizations", tags=["organizations"])
cross_team_router = APIRouter(prefix="/api/cross-team", tags=["cross-team assistance"])

# Standard predefined organizations for disaster response operations
DEFAULT_ORGANIZATIONS = [
    {
        "id": 1,
        "name": "Tamil Nadu Disaster Response Force",
        "code": "TNDRF",
        "org_type": "State Disaster Agency",
        "description": "Primary state search, rescue, and multi-hazard response authority.",
    },
    {
        "id": 2,
        "name": "Greater Chennai Emergency Medical Services",
        "code": "GCEMS",
        "org_type": "Emergency Healthcare",
        "description": "Metropolitan paramedic fleets, mobile ICU, and trauma dispatch.",
    },
    {
        "id": 3,
        "name": "State Fire & Rescue Services",
        "code": "TNFRS",
        "org_type": "Fire & Tactical Rescue",
        "description": "Heavy rescue apparatus, structural fire fighting, and flood water pumps.",
    },
    {
        "id": 4,
        "name": "Tamil Nadu Civil Supplies & Relief Operations",
        "code": "TNCSR",
        "org_type": "Logistics & Civil Supplies",
        "description": "Food rations, drinking water purification, and temporary shelter logistics.",
    },
]

SHARING_REQUEST_STATUSES = {
    "Pending",
    "Approved",
    "Rejected",
    "Cancelled",
    "Fulfilled",
    "Completed",
}

SHARING_TRANSITIONS = {
    "Pending": {"Approved", "Rejected", "Cancelled"},
    "Approved": {"Fulfilled", "Cancelled"},
    "Fulfilled": {"Completed"},
    "Rejected": set(),
    "Cancelled": set(),
    "Completed": set(),
}


def connect_org_db() -> sqlite3.Connection:
    connection = sqlite3.connect(DB_PATH, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


@contextmanager
def org_connection():
    connection = connect_org_db()
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize_organization_tables(connection: sqlite3.Connection) -> None:
    """Initializes tables for organizations, sharing requests, and cross-team audit trail."""
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS organizations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            code TEXT NOT NULL UNIQUE COLLATE NOCASE,
            org_type TEXT NOT NULL,
            description TEXT DEFAULT '',
            status TEXT NOT NULL DEFAULT 'Verified' CHECK (status IN ('Pending', 'Under Review', 'Verified', 'Rejected', 'Suspended')),
            verification_notes TEXT DEFAULT '',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS organization_verifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            organization_id INTEGER NOT NULL REFERENCES organizations(id),
            reviewer_user_id INTEGER NOT NULL REFERENCES users(id),
            action TEXT NOT NULL CHECK (action IN ('SUBMIT', 'REVIEW', 'VERIFY', 'REJECT', 'SUSPEND', 'REINSTATE')),
            notes TEXT DEFAULT '',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS communities (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            disaster_purpose TEXT NOT NULL,
            service_area TEXT NOT NULL,
            description TEXT DEFAULT '',
            coordinator_user_id INTEGER NOT NULL REFERENCES users(id),
            status TEXT NOT NULL DEFAULT 'Active — Unverified' CHECK (status IN ('Active — Unverified', 'Pending', 'Under Review', 'Reviewed', 'Suspended', 'Archived')),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS community_members (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            community_id INTEGER NOT NULL REFERENCES communities(id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            role TEXT NOT NULL DEFAULT 'Member' CHECK (role IN ('Coordinator', 'Member')),
            status TEXT NOT NULL DEFAULT 'Approved' CHECK (status IN ('Pending', 'Approved', 'Rejected')),
            joined_at TEXT NOT NULL,
            UNIQUE(community_id, user_id)
        );

        CREATE TABLE IF NOT EXISTS volunteer_offers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            community_id INTEGER REFERENCES communities(id) ON DELETE SET NULL,
            offer_type TEXT NOT NULL CHECK (offer_type IN ('Skill', 'Supplies', 'Transport', 'Shelter', 'Other')),
            title TEXT NOT NULL,
            description TEXT DEFAULT '',
            quantity INTEGER NOT NULL DEFAULT 1 CHECK (quantity > 0),
            location TEXT DEFAULT '',
            contact_phone TEXT DEFAULT '',
            is_claimed INTEGER NOT NULL DEFAULT 0,
            claimed_by_incident_id INTEGER REFERENCES incidents(id),
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS community_assistance_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            community_id INTEGER NOT NULL REFERENCES communities(id) ON DELETE CASCADE,
            incident_id INTEGER REFERENCES incidents(id) ON DELETE SET NULL,
            requested_by INTEGER NOT NULL REFERENCES users(id),
            title TEXT NOT NULL,
            description TEXT NOT NULL,
            items_needed TEXT NOT NULL,
            urgency TEXT NOT NULL DEFAULT 'Medium' CHECK (urgency IN ('Critical', 'High', 'Medium', 'Low')),
            status TEXT NOT NULL DEFAULT 'Open' CHECK (status IN ('Open', 'In Progress', 'Fulfilled', 'Cancelled')),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS resource_sharing_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            request_number TEXT NOT NULL UNIQUE,
            requesting_org_id INTEGER NOT NULL REFERENCES organizations(id),
            owning_org_id INTEGER NOT NULL REFERENCES organizations(id),
            incident_id INTEGER NOT NULL REFERENCES incidents(id),
            resource_type TEXT NOT NULL,
            quantity INTEGER NOT NULL CHECK (quantity > 0),
            approved_quantity INTEGER NOT NULL DEFAULT 0 CHECK (approved_quantity >= 0),
            priority TEXT NOT NULL CHECK (priority IN ('Critical', 'High', 'Medium', 'Low')),
            reason TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('Pending', 'Approved', 'Rejected', 'Cancelled', 'Fulfilled', 'Completed')),
            requested_by INTEGER NOT NULL REFERENCES users(id),
            reviewed_by INTEGER REFERENCES users(id),
            resource_id INTEGER REFERENCES resources(id),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            reviewed_at TEXT,
            decision_notes TEXT DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS organization_audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            action TEXT NOT NULL,
            entity_type TEXT NOT NULL,
            entity_id INTEGER NOT NULL,
            actor_user_id INTEGER REFERENCES users(id),
            actor_name TEXT NOT NULL,
            actor_role TEXT NOT NULL,
            actor_org_id INTEGER REFERENCES organizations(id),
            target_org_id INTEGER REFERENCES organizations(id),
            outcome TEXT NOT NULL CHECK (outcome IN ('SUCCESS', 'DENIED', 'FAILED')),
            details_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_sharing_req_requesting ON resource_sharing_requests(requesting_org_id, status);
        CREATE INDEX IF NOT EXISTS idx_sharing_req_owning ON resource_sharing_requests(owning_org_id, status);
        CREATE INDEX IF NOT EXISTS idx_sharing_req_incident ON resource_sharing_requests(incident_id, status);
        CREATE INDEX IF NOT EXISTS idx_org_audit_created ON organization_audit_log(created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_communities_coordinator ON communities(coordinator_user_id);
        CREATE INDEX IF NOT EXISTS idx_volunteer_offers_user ON volunteer_offers(user_id);
        CREATE INDEX IF NOT EXISTS idx_volunteer_offers_community ON volunteer_offers(community_id);
        """
    )

    # Migrate organizations table if status or verification_notes column missing
    org_cols = {row["name"] for row in connection.execute("PRAGMA table_info(organizations)").fetchall()}
    if "status" not in org_cols:
        connection.execute("ALTER TABLE organizations ADD COLUMN status TEXT NOT NULL DEFAULT 'Verified'")
    if "verification_notes" not in org_cols:
        connection.execute("ALTER TABLE organizations ADD COLUMN verification_notes TEXT DEFAULT ''")

    # Seed default organizations if empty
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for org in DEFAULT_ORGANIZATIONS:
        connection.execute(
            """
            INSERT OR IGNORE INTO organizations (id, name, code, org_type, description, status, created_at)
            VALUES (?, ?, ?, ?, ?, 'Verified', ?)
            """,
            (org["id"], org["name"], org["code"], org["org_type"], org["description"], now_iso),
        )

    # Ensure users and resources have organization_id column with default migration
    user_cols = {row["name"] for row in connection.execute("PRAGMA table_info(users)").fetchall()}
    if "organization_id" not in user_cols:
        connection.execute(
            "ALTER TABLE users ADD COLUMN organization_id INTEGER REFERENCES organizations(id)"
        )
        # Migrate existing users to TNDRF (id: 1)
        connection.execute("UPDATE users SET organization_id = 1 WHERE organization_id IS NULL")

    resource_cols = {row["name"] for row in connection.execute("PRAGMA table_info(resources)").fetchall()}
    if "organization_id" not in resource_cols:
        connection.execute(
            "ALTER TABLE resources ADD COLUMN organization_id INTEGER REFERENCES organizations(id)"
        )
        # Migrate existing resources to TNDRF (id: 1)
        connection.execute("UPDATE resources SET organization_id = 1 WHERE organization_id IS NULL")

    # Add owning_org_id and requesting_org_id to dispatch_assignments if not present
    assignment_cols = {row["name"] for row in connection.execute("PRAGMA table_info(dispatch_assignments)").fetchall()}
    if "owning_org_id" not in assignment_cols:
        connection.execute(
            "ALTER TABLE dispatch_assignments ADD COLUMN owning_org_id INTEGER REFERENCES organizations(id)"
        )
        connection.execute("UPDATE dispatch_assignments SET owning_org_id = 1 WHERE owning_org_id IS NULL")
    if "requesting_org_id" not in assignment_cols:
        connection.execute(
            "ALTER TABLE dispatch_assignments ADD COLUMN requesting_org_id INTEGER REFERENCES organizations(id)"
        )
        connection.execute("UPDATE dispatch_assignments SET requesting_org_id = 1 WHERE requesting_org_id IS NULL")
    if "sharing_request_id" not in assignment_cols:
        connection.execute(
            "ALTER TABLE dispatch_assignments ADD COLUMN sharing_request_id INTEGER REFERENCES resource_sharing_requests(id)"
        )


def log_audit_event(
    connection: sqlite3.Connection,
    action: str,
    entity_type: str,
    entity_id: int,
    actor: dict[str, Any] | None,
    outcome: str,
    details: dict[str, Any] | None = None,
    target_org_id: int | None = None,
) -> None:
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    actor_id = actor.get("id") if actor else None
    actor_name = actor.get("full_name", "Anonymous/System") if actor else "System"
    actor_role = actor.get("role", "Unknown") if actor else "System"
    actor_org_id = actor.get("organization_id") if actor else None
    # Check if organization_audit_log table exists (for backward compatibility in minimal test DBs)
    cursor = connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='organization_audit_log'")
    if not cursor.fetchone():
        return

    details_str = json.dumps(details or {}, ensure_ascii=False)

    connection.execute(
        """
        INSERT INTO organization_audit_log (
            action, entity_type, entity_id, actor_user_id, actor_name,
            actor_role, actor_org_id, target_org_id, outcome, details_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            action,
            entity_type,
            entity_id,
            actor_id,
            actor_name,
            actor_role,
            actor_org_id,
            target_org_id,
            outcome,
            details_str,
            now_iso,
        ),
    )


# ---------- AUTHENTICATION & ORG DEPENDENCY ----------

def get_current_user_with_org(
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    """Retrieves current user and their validated organization membership."""
    token = get_session_token_from_request(auth_header=authorization)
    user = get_current_user_from_db(token)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required to perform organization and dispatch actions.",
        )

    with org_connection() as conn:
        row = conn.execute(
            """
            SELECT u.id, u.email, u.full_name, u.role, u.organization_id,
                   o.name AS organization_name, o.code AS organization_code, o.org_type
            FROM users u
            LEFT JOIN organizations o ON o.id = u.organization_id
            WHERE u.id = ?
            """,
            (user["id"],),
        ).fetchone()

        if row is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User record not found.",
            )

        user_data = dict(row)
        if user_data.get("organization_id") is None:
            # Fallback default organization
            user_data["organization_id"] = 1
            user_data["organization_name"] = "Tamil Nadu Disaster Response Force"
            user_data["organization_code"] = "TNDRF"
            user_data["org_type"] = "State Disaster Agency"

        return user_data


def get_current_user_optional_with_org(
    authorization: str | None = Header(default=None),
) -> dict[str, Any] | None:
    token = get_session_token_from_request(auth_header=authorization)
    if not token:
        return None
    user = get_current_user_from_db(token)
    if user is None:
        return None

    with org_connection() as conn:
        row = conn.execute(
            """
            SELECT u.id, u.email, u.full_name, u.role, u.organization_id,
                   o.name AS organization_name, o.code AS organization_code, o.org_type
            FROM users u
            LEFT JOIN organizations o ON o.id = u.organization_id
            WHERE u.id = ?
            """,
            (user["id"],),
        ).fetchone()
        return dict(row) if row else None


# ---------- SCHEMAS ----------

class OrganizationOut(BaseModel):
    id: int
    name: str
    code: str
    org_type: str
    description: str
    status: str = "Verified"
    verification_notes: str | None = None
    created_at: str


class CreateSharingRequest(BaseModel):
    owning_org_id: int = Field(gt=0)
    incident_id: int = Field(gt=0)
    resource_type: str = Field(min_length=2, max_length=50)
    quantity: int = Field(ge=1, le=1000)
    priority: Literal["Critical", "High", "Medium", "Low"]
    reason: str = Field(min_length=5, max_length=1000)


class ApproveSharingRequest(BaseModel):
    approved_quantity: int = Field(ge=1, le=1000)
    resource_id: int = Field(gt=0)
    decision_notes: str = Field(default="", max_length=1000)


class DecisionSharingRequest(BaseModel):
    decision_notes: str = Field(default="", max_length=1000)


# ---------- ORGANIZATION ENDPOINTS ----------

@router.get("", response_model=list[OrganizationOut])
def list_organizations() -> list[dict[str, Any]]:
    with org_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM organizations ORDER BY id ASC"
        ).fetchall()
        return [dict(row) for row in rows]


@router.get("/my")
def get_my_organization(
    current_user: dict[str, Any] = Depends(get_current_user_with_org),
) -> dict[str, Any]:
    org_id = current_user["organization_id"]
    with org_connection() as conn:
        org = conn.execute(
            "SELECT * FROM organizations WHERE id = ?", (org_id,)
        ).fetchone()
        if not org:
            raise HTTPException(status_code=404, detail="Organization not found.")

        # Aggregate inventory counts for this organization
        inventory = conn.execute(
            """
            SELECT resource_type, COUNT(*) as count, SUM(quantity) as total_units
            FROM resources
            WHERE organization_id = ?
            GROUP BY resource_type
            """,
            (org_id,),
        ).fetchall()

        # Active cross-team assistance counts
        active_incoming = conn.execute(
            """
            SELECT COUNT(*) FROM resource_sharing_requests
            WHERE owning_org_id = ? AND status = 'Pending'
            """,
            (org_id,),
        ).fetchone()[0]

        active_outgoing = conn.execute(
            """
            SELECT COUNT(*) FROM resource_sharing_requests
            WHERE requesting_org_id = ? AND status IN ('Pending', 'Approved')
            """,
            (org_id,),
        ).fetchone()[0]

        return {
            "organization": dict(org),
            "user": {
                "id": current_user["id"],
                "full_name": current_user["full_name"],
                "role": current_user["role"],
                "email": current_user["email"],
            },
            "inventory_summary": [dict(r) for r in inventory],
            "pending_incoming_requests": active_incoming,
            "active_outgoing_requests": active_outgoing,
        }


# ---------- CROSS-TEAM ASSISTANCE ENDPOINTS ----------

@cross_team_router.post("/requests", status_code=201)
def create_sharing_request(
    payload: CreateSharingRequest,
    current_user: dict[str, Any] = Depends(get_current_user_with_org),
) -> dict[str, Any]:
    """Dispatcher submits a cross-team resource assistance request."""
    if current_user["role"] not in {"Dispatcher", "Administrator"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only authorized Dispatchers or Administrators can request cross-team assistance.",
        )

    requesting_org_id = current_user["organization_id"]
    if requesting_org_id == payload.owning_org_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cross-team assistance must request resources from a different organization.",
        )

    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    request_number = f"REQ-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"

    with org_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")

        # Validate owning organization exists
        owning_org = conn.execute(
            "SELECT id, name FROM organizations WHERE id = ?",
            (payload.owning_org_id,),
        ).fetchone()
        if not owning_org:
            raise HTTPException(status_code=404, detail="Target owning organization does not exist.")

        # Validate incident exists and is active
        incident = conn.execute(
            "SELECT id, title, status FROM incidents WHERE id = ?",
            (payload.incident_id,),
        ).fetchone()
        if not incident:
            raise HTTPException(status_code=404, detail="Incident not found.")
        if incident["status"] == "Resolved":
            raise HTTPException(status_code=409, detail="Cannot request assistance for a resolved incident.")

        cursor = conn.execute(
            """
            INSERT INTO resource_sharing_requests (
                request_number, requesting_org_id, owning_org_id, incident_id,
                resource_type, quantity, approved_quantity, priority, reason,
                status, requested_by, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, 'Pending', ?, ?, ?)
            """,
            (
                request_number,
                requesting_org_id,
                payload.owning_org_id,
                payload.incident_id,
                payload.resource_type,
                payload.quantity,
                payload.priority,
                payload.reason.strip(),
                current_user["id"],
                now_iso,
                now_iso,
            ),
        )
        request_id = cursor.lastrowid

        log_audit_event(
            conn,
            action="CREATE_SHARING_REQUEST",
            entity_type="resource_sharing_requests",
            entity_id=request_id,
            actor=current_user,
            outcome="SUCCESS",
            target_org_id=payload.owning_org_id,
            details={
                "request_number": request_number,
                "incident_id": payload.incident_id,
                "resource_type": payload.resource_type,
                "quantity": payload.quantity,
                "priority": payload.priority,
            },
        )

        row = conn.execute(
            """
            SELECT r.*,
                   ro.name AS requesting_org_name, ro.code AS requesting_org_code,
                   oo.name AS owning_org_name, oo.code AS owning_org_code,
                   i.title AS incident_title, i.location AS incident_location,
                   u.full_name AS requester_name
            FROM resource_sharing_requests r
            JOIN organizations ro ON ro.id = r.requesting_org_id
            JOIN organizations oo ON oo.id = r.owning_org_id
            JOIN incidents i ON i.id = r.incident_id
            JOIN users u ON u.id = r.requested_by
            WHERE r.id = ?
            """,
            (request_id,),
        ).fetchone()

        return dict(row)


@cross_team_router.get("/requests")
def list_sharing_requests(
    scope: Literal["all", "incoming", "outgoing"] = "all",
    status_filter: str | None = Query(default=None),
    current_user: dict[str, Any] = Depends(get_current_user_with_org),
) -> list[dict[str, Any]]:
    """Lists resource-sharing requests filtered by authorized organization visibility."""
    user_org_id = current_user["organization_id"]
    is_admin = current_user["role"] == "Administrator"

    # Handle direct Python calls where status_filter may default to FastAPI Query object
    real_status_filter = status_filter if isinstance(status_filter, str) else None

    query = """
        SELECT r.*,
               ro.name AS requesting_org_name, ro.code AS requesting_org_code,
               oo.name AS owning_org_name, oo.code AS owning_org_code,
               i.title AS incident_title, i.location AS incident_location,
               u.full_name AS requester_name,
               res.name AS resource_name
        FROM resource_sharing_requests r
        JOIN organizations ro ON ro.id = r.requesting_org_id
        JOIN organizations oo ON oo.id = r.owning_org_id
        JOIN incidents i ON i.id = r.incident_id
        JOIN users u ON u.id = r.requested_by
        LEFT JOIN resources res ON res.id = r.resource_id
        WHERE 1=1
    """
    params: list[Any] = []

    # Filter by user organization unless platform Administrator
    if not is_admin:
        if scope == "incoming":
            query += " AND r.owning_org_id = ?"
            params.append(user_org_id)
        elif scope == "outgoing":
            query += " AND r.requesting_org_id = ?"
            params.append(user_org_id)
        else:
            query += " AND (r.requesting_org_id = ? OR r.owning_org_id = ?)"
            params.extend([user_org_id, user_org_id])
    else:
        if scope == "incoming":
            query += " AND r.owning_org_id = ?"
            params.append(user_org_id)
        elif scope == "outgoing":
            query += " AND r.requesting_org_id = ?"
            params.append(user_org_id)

    if real_status_filter:
        query += " AND r.status = ?"
        params.append(real_status_filter)

    query += " ORDER BY r.id DESC"

    with org_connection() as conn:
        rows = conn.execute(query, params).fetchall()
        return [dict(row) for row in rows]


@cross_team_router.post("/requests/{request_id}/approve")
def approve_sharing_request(
    request_id: int,
    payload: ApproveSharingRequest,
    current_user: dict[str, Any] = Depends(get_current_user_with_org),
) -> dict[str, Any]:
    """Approves a cross-team assistance request and atomically locks the designated resource."""
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")

    with org_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")

        req = conn.execute(
            "SELECT * FROM resource_sharing_requests WHERE id = ?", (request_id,)
        ).fetchone()
        if not req:
            raise HTTPException(status_code=404, detail="Resource sharing request not found.")

        # Security check: User must belong to owning organization or be Administrator
        if current_user["role"] != "Administrator" and current_user["organization_id"] != req["owning_org_id"]:
            log_audit_event(
                conn,
                action="APPROVE_SHARING_REQUEST",
                entity_type="resource_sharing_requests",
                entity_id=request_id,
                actor=current_user,
                outcome="DENIED",
                target_org_id=req["owning_org_id"],
                details={"reason": "User is not a member of owning organization."},
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only authorized members of the resource-owning organization or platform administrators can approve sharing.",
            )

        # The requesting org cannot approve its own request
        if current_user["organization_id"] == req["requesting_org_id"] and current_user["role"] != "Administrator":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Requesting organization cannot approve its own cross-team request.",
            )

        if req["status"] != "Pending":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Request is already in status '{req['status']}' and cannot be approved.",
            )

        if payload.approved_quantity > req["quantity"]:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Approved quantity ({payload.approved_quantity}) cannot exceed requested quantity ({req['quantity']}).",
            )

        # Validate resource ownership and available capacity
        resource = conn.execute(
            """
            SELECT r.*,
                   COALESCE((
                       SELECT SUM(a.quantity)
                       FROM dispatch_assignments a
                       WHERE a.resource_id = r.id AND a.status IN ('Confirmed', 'In Transit')
                   ), 0) AS allocated_quantity
            FROM resources r
            WHERE r.id = ?
            """,
            (payload.resource_id,),
        ).fetchone()

        if not resource:
            raise HTTPException(status_code=404, detail="Designated resource does not exist.")

        if resource["organization_id"] != req["owning_org_id"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Selected resource does not belong to the approving organization.",
            )

        if resource["resource_type"] != req["resource_type"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Resource type '{resource['resource_type']}' does not match requested type '{req['resource_type']}'.",
            )

        if resource["status"] != "Available":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Resource '{resource['name']}' is currently in status '{resource['status']}'.",
            )

        # Sum already committed active dispatches
        # PLUS already Approved sharing requests awaiting dispatch fulfillment on this resource
        existing_approved_shared = conn.execute(
            """
            SELECT COALESCE(SUM(approved_quantity), 0)
            FROM resource_sharing_requests
            WHERE resource_id = ? AND status = 'Approved' AND id != ?
            """,
            (payload.resource_id, request_id),
        ).fetchone()[0]

        total_reserved = resource["allocated_quantity"] + existing_approved_shared
        available_quantity = resource["quantity"] - total_reserved
        if payload.approved_quantity > available_quantity:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Insufficient available capacity: Resource has {available_quantity} available "
                    f"({resource['allocated_quantity']} active dispatches, {existing_approved_shared} reserved for approved requests), "
                    f"but {payload.approved_quantity} was approved."
                ),
            )

        # Update request to Approved
        conn.execute(
            """
            UPDATE resource_sharing_requests
            SET status = 'Approved',
                approved_quantity = ?,
                resource_id = ?,
                reviewed_by = ?,
                reviewed_at = ?,
                updated_at = ?,
                decision_notes = ?
            WHERE id = ?
            """,
            (
                payload.approved_quantity,
                payload.resource_id,
                current_user["id"],
                now_iso,
                now_iso,
                payload.decision_notes.strip(),
                request_id,
            ),
        )

        log_audit_event(
            conn,
            action="APPROVE_SHARING_REQUEST",
            entity_type="resource_sharing_requests",
            entity_id=request_id,
            actor=current_user,
            outcome="SUCCESS",
            target_org_id=req["requesting_org_id"],
            details={
                "approved_quantity": payload.approved_quantity,
                "resource_id": payload.resource_id,
                "resource_name": resource["name"],
                "decision_notes": payload.decision_notes,
            },
        )

        updated = conn.execute(
            """
            SELECT r.*,
                   ro.name AS requesting_org_name, ro.code AS requesting_org_code,
                   oo.name AS owning_org_name, oo.code AS owning_org_code,
                   i.title AS incident_title,
                   u.full_name AS requester_name,
                   res.name AS resource_name
            FROM resource_sharing_requests r
            JOIN organizations ro ON ro.id = r.requesting_org_id
            JOIN organizations oo ON oo.id = r.owning_org_id
            JOIN incidents i ON i.id = r.incident_id
            JOIN users u ON u.id = r.requested_by
            LEFT JOIN resources res ON res.id = r.resource_id
            WHERE r.id = ?
            """,
            (request_id,),
        ).fetchone()

        return dict(updated)


@cross_team_router.post("/requests/{request_id}/reject")
def reject_sharing_request(
    request_id: int,
    payload: DecisionSharingRequest,
    current_user: dict[str, Any] = Depends(get_current_user_with_org),
) -> dict[str, Any]:
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")

    with org_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")

        req = conn.execute(
            "SELECT * FROM resource_sharing_requests WHERE id = ?", (request_id,)
        ).fetchone()
        if not req:
            raise HTTPException(status_code=404, detail="Resource sharing request not found.")

        if current_user["role"] != "Administrator" and current_user["organization_id"] != req["owning_org_id"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only members of the owning organization or administrators can reject requests.",
            )

        if req["status"] != "Pending":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Request is already in status '{req['status']}' and cannot be rejected.",
            )

        conn.execute(
            """
            UPDATE resource_sharing_requests
            SET status = 'Rejected',
                reviewed_by = ?,
                reviewed_at = ?,
                updated_at = ?,
                decision_notes = ?
            WHERE id = ?
            """,
            (
                current_user["id"],
                now_iso,
                now_iso,
                payload.decision_notes.strip(),
                request_id,
            ),
        )

        log_audit_event(
            conn,
            action="REJECT_SHARING_REQUEST",
            entity_type="resource_sharing_requests",
            entity_id=request_id,
            actor=current_user,
            outcome="SUCCESS",
            target_org_id=req["requesting_org_id"],
            details={"decision_notes": payload.decision_notes},
        )

        return {"message": "Sharing request rejected.", "status": "Rejected"}


@cross_team_router.post("/requests/{request_id}/cancel")
def cancel_sharing_request(
    request_id: int,
    payload: DecisionSharingRequest,
    current_user: dict[str, Any] = Depends(get_current_user_with_org),
) -> dict[str, Any]:
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")

    with org_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")

        req = conn.execute(
            "SELECT * FROM resource_sharing_requests WHERE id = ?", (request_id,)
        ).fetchone()
        if not req:
            raise HTTPException(status_code=404, detail="Resource sharing request not found.")

        if current_user["role"] != "Administrator" and current_user["organization_id"] != req["requesting_org_id"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only the requesting organization or an administrator can cancel a request.",
            )

        if req["status"] not in {"Pending", "Approved"}:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Request in status '{req['status']}' cannot be cancelled.",
            )

        # Check if active dispatches already claimed this approved request
        assigned = conn.execute(
            """
            SELECT COUNT(*) FROM dispatch_assignments
            WHERE sharing_request_id = ? AND status IN ('Confirmed', 'In Transit')
            """,
            (request_id,),
        ).fetchone()[0]

        if assigned:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot cancel request: active dispatch assignments are already in progress using these resources.",
            )

        conn.execute(
            """
            UPDATE resource_sharing_requests
            SET status = 'Cancelled',
                updated_at = ?,
                decision_notes = ?
            WHERE id = ?
            """,
            (now_iso, payload.decision_notes.strip(), request_id),
        )

        log_audit_event(
            conn,
            action="CANCEL_SHARING_REQUEST",
            entity_type="resource_sharing_requests",
            entity_id=request_id,
            actor=current_user,
            outcome="SUCCESS",
            target_org_id=req["owning_org_id"],
            details={"decision_notes": payload.decision_notes},
        )

        return {"message": "Sharing request cancelled.", "status": "Cancelled"}


@cross_team_router.get("/audit-log")
def get_cross_team_audit_log(
    limit: int = Query(default=50, ge=1, le=200),
    current_user: dict[str, Any] = Depends(get_current_user_with_org),
) -> list[dict[str, Any]]:
    """Retrieves immutable audit trail of cross-team assistance actions."""
    is_admin = current_user["role"] in ("Administrator", "Platform Administrator")
    org_id = current_user["organization_id"]
    real_limit = limit if isinstance(limit, int) else 50

    query = """
        SELECT a.*,
               ao.name AS actor_org_name, ao.code AS actor_org_code,
               to_org.name AS target_org_name, to_org.code AS target_org_code
        FROM organization_audit_log a
        LEFT JOIN organizations ao ON ao.id = a.actor_org_id
        LEFT JOIN organizations to_org ON to_org.id = a.target_org_id
        WHERE 1=1
    """
    params: list[Any] = []
    if not is_admin:
        query += " AND (a.actor_org_id = ? OR a.target_org_id = ?)"
        params.extend([org_id, org_id])

    query += " ORDER BY a.id DESC LIMIT ?"
    params.append(real_limit)

    with org_connection() as conn:
        rows = conn.execute(query, params).fetchall()
        return [dict(row) for row in rows]


# ---------- NEW SCHEMAS FOR MULTI-CATEGORY PARTICIPATION ----------

class OrganizationRegister(BaseModel):
    name: str = Field(min_length=3, max_length=150)
    code: str = Field(min_length=2, max_length=15)
    org_type: str = Field(min_length=2, max_length=100)
    description: str = Field(default="", max_length=1000)


class OrganizationVerificationAction(BaseModel):
    notes: str = Field(default="", max_length=1000)


class AssignMemberRole(BaseModel):
    role: str = Field(min_length=3, max_length=50)


class CommunityCreate(BaseModel):
    name: str = Field(min_length=3, max_length=150)
    disaster_purpose: str = Field(min_length=3, max_length=200)
    service_area: str = Field(min_length=2, max_length=200)
    description: str = Field(default="", max_length=1000)


class VolunteerOfferCreate(BaseModel):
    offer_type: Literal["Skill", "Supplies", "Transport", "Shelter", "Other"]
    title: str = Field(min_length=2, max_length=150)
    description: str = Field(default="", max_length=1000)
    quantity: int = Field(default=1, ge=1, le=10000)
    location: str = Field(default="", max_length=200)
    contact_phone: str = Field(default="", max_length=50)
    community_id: int | None = None


class AssistanceRequestCreate(BaseModel):
    title: str = Field(min_length=3, max_length=150)
    description: str = Field(min_length=5, max_length=2000)
    items_needed: str = Field(min_length=2, max_length=500)
    urgency: Literal["Critical", "High", "Medium", "Low"] = "Medium"
    incident_id: int | None = None


class MemberStatusAction(BaseModel):
    status: Literal["Approved", "Rejected"]


# ---------- ROUTERS FOR COMMUNITIES & VOLUNTEERS ----------

community_router = APIRouter(prefix="/api/communities", tags=["communities"])
volunteer_router = APIRouter(prefix="/api/volunteer", tags=["volunteers"])


# ---------- ORGANIZATION VERIFICATION & MEMBER MANAGEMENT ----------

@router.post("/register", status_code=201)
def register_organization(
    payload: OrganizationRegister,
    current_user: dict[str, Any] = Depends(get_current_user_with_org),
) -> dict[str, Any]:
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with org_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute(
            "SELECT id FROM organizations WHERE name = ? OR code = ?",
            (payload.name.strip(), payload.code.strip().upper()),
        ).fetchone()
        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An organization with this name or code already exists.",
            )

        cursor = conn.execute(
            """
            INSERT INTO organizations (name, code, org_type, description, status, verification_notes, created_at)
            VALUES (?, ?, ?, ?, 'Pending', '', ?)
            """,
            (payload.name.strip(), payload.code.strip().upper(), payload.org_type.strip(), payload.description.strip(), now_iso),
        )
        new_org_id = cursor.lastrowid

        # Update creator's org and elevate to Organization Administrator if currently generic
        conn.execute(
            "UPDATE users SET organization_id = ?, role = 'Organization Administrator' WHERE id = ?",
            (new_org_id, current_user["id"]),
        )

        log_audit_event(
            conn,
            action="REGISTER_ORGANIZATION",
            entity_type="organizations",
            entity_id=new_org_id,
            actor=current_user,
            outcome="SUCCESS",
            target_org_id=new_org_id,
            details={"name": payload.name, "code": payload.code},
        )

        org_row = conn.execute("SELECT * FROM organizations WHERE id = ?", (new_org_id,)).fetchone()
        return dict(org_row)


@router.post("/{org_id}/verify")
def verify_organization(
    org_id: int,
    payload: OrganizationVerificationAction,
    current_user: dict[str, Any] = Depends(get_current_user_with_org),
) -> dict[str, Any]:
    if current_user["role"] not in ("Administrator", "Platform Administrator"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Platform Administrators can verify organizations.",
        )
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with org_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        org = conn.execute("SELECT * FROM organizations WHERE id = ?", (org_id,)).fetchone()
        if not org:
            raise HTTPException(status_code=404, detail="Organization not found.")

        conn.execute(
            "UPDATE organizations SET status = 'Verified', verification_notes = ? WHERE id = ?",
            (payload.notes.strip(), org_id),
        )
        conn.execute(
            """
            INSERT INTO organization_verifications (organization_id, reviewer_user_id, action, notes, created_at)
            VALUES (?, ?, 'VERIFY', ?, ?)
            """,
            (org_id, current_user["id"], payload.notes.strip(), now_iso),
        )
        log_audit_event(
            conn,
            action="VERIFY_ORGANIZATION",
            entity_type="organizations",
            entity_id=org_id,
            actor=current_user,
            outcome="SUCCESS",
            target_org_id=org_id,
            details={"notes": payload.notes},
        )
        return {"message": "Organization verified successfully.", "status": "Verified"}


@router.post("/{org_id}/suspend")
def suspend_organization(
    org_id: int,
    payload: OrganizationVerificationAction,
    current_user: dict[str, Any] = Depends(get_current_user_with_org),
) -> dict[str, Any]:
    if current_user["role"] not in ("Administrator", "Platform Administrator"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Platform Administrators can suspend organizations.",
        )
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with org_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        org = conn.execute("SELECT * FROM organizations WHERE id = ?", (org_id,)).fetchone()
        if not org:
            raise HTTPException(status_code=404, detail="Organization not found.")

        conn.execute(
            "UPDATE organizations SET status = 'Suspended', verification_notes = ? WHERE id = ?",
            (payload.notes.strip(), org_id),
        )
        conn.execute(
            """
            INSERT INTO organization_verifications (organization_id, reviewer_user_id, action, notes, created_at)
            VALUES (?, ?, 'SUSPEND', ?, ?)
            """,
            (org_id, current_user["id"], payload.notes.strip(), now_iso),
        )
        log_audit_event(
            conn,
            action="SUSPEND_ORGANIZATION",
            entity_type="organizations",
            entity_id=org_id,
            actor=current_user,
            outcome="SUCCESS",
            target_org_id=org_id,
            details={"notes": payload.notes},
        )
        return {"message": "Organization suspended.", "status": "Suspended"}


@router.post("/{org_id}/reactivate")
def reactivate_organization(
    org_id: int,
    payload: OrganizationVerificationAction,
    current_user: dict[str, Any] = Depends(get_current_user_with_org),
) -> dict[str, Any]:
    if current_user["role"] not in ("Administrator", "Platform Administrator"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Platform Administrators can reactivate organizations.",
        )
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with org_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        org = conn.execute("SELECT * FROM organizations WHERE id = ?", (org_id,)).fetchone()
        if not org:
            raise HTTPException(status_code=404, detail="Organization not found.")

        conn.execute(
            "UPDATE organizations SET status = 'Verified', verification_notes = ? WHERE id = ?",
            (payload.notes.strip(), org_id),
        )
        conn.execute(
            """
            INSERT INTO organization_verifications (organization_id, reviewer_user_id, action, notes, created_at)
            VALUES (?, ?, 'REINSTATE', ?, ?)
            """,
            (org_id, current_user["id"], payload.notes.strip(), now_iso),
        )
        log_audit_event(
            conn,
            action="REACTIVATE_ORGANIZATION",
            entity_type="organizations",
            entity_id=org_id,
            actor=current_user,
            outcome="SUCCESS",
            target_org_id=org_id,
            details={"notes": payload.notes},
        )
        return {"message": "Organization reactivated successfully.", "status": "Verified"}


@router.post("/{org_id}/reject")
def reject_organization(
    org_id: int,
    payload: OrganizationVerificationAction,
    current_user: dict[str, Any] = Depends(get_current_user_with_org),
) -> dict[str, Any]:
    if current_user["role"] not in ("Administrator", "Platform Administrator"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Platform Administrators can reject organizations.",
        )
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with org_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        org = conn.execute("SELECT * FROM organizations WHERE id = ?", (org_id,)).fetchone()
        if not org:
            raise HTTPException(status_code=404, detail="Organization not found.")

        conn.execute(
            "UPDATE organizations SET status = 'Rejected', verification_notes = ? WHERE id = ?",
            (payload.notes.strip(), org_id),
        )
        conn.execute(
            """
            INSERT INTO organization_verifications (organization_id, reviewer_user_id, action, notes, created_at)
            VALUES (?, ?, 'REJECT', ?, ?)
            """,
            (org_id, current_user["id"], payload.notes.strip(), now_iso),
        )
        log_audit_event(
            conn,
            action="REJECT_ORGANIZATION",
            entity_type="organizations",
            entity_id=org_id,
            actor=current_user,
            outcome="SUCCESS",
            target_org_id=org_id,
            details={"notes": payload.notes},
        )
        return {"message": "Organization rejected.", "status": "Rejected"}


@router.get("/{org_id}")
def get_organization_detail(
    org_id: int,
    current_user: dict[str, Any] = Depends(get_current_user_with_org),
) -> dict[str, Any]:
    is_platform_admin = current_user["role"] in ("Administrator", "Platform Administrator")
    is_own_org = current_user["organization_id"] == org_id
    if not is_platform_admin and not is_own_org:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not authorized to view details of another organization.",
        )
    with org_connection() as conn:
        org = conn.execute("SELECT * FROM organizations WHERE id = ?", (org_id,)).fetchone()
        if not org:
            raise HTTPException(status_code=404, detail="Organization not found.")

        # Verification history
        verifications = conn.execute(
            """
            SELECT v.*, u.full_name as reviewer_name, u.email as reviewer_email
            FROM organization_verifications v
            LEFT JOIN users u ON u.id = v.reviewer_user_id
            WHERE v.organization_id = ?
            ORDER BY v.id DESC
            """,
            (org_id,),
        ).fetchall()

        # Members count
        members_count = conn.execute(
            "SELECT COUNT(*) FROM users WHERE organization_id = ?", (org_id,)
        ).fetchone()[0]

        # Resources count
        resources_count = conn.execute(
            "SELECT COUNT(*), COALESCE(SUM(quantity), 0) FROM resources WHERE organization_id = ?", (org_id,)
        ).fetchone()

        return {
            **dict(org),
            "members_count": members_count,
            "resources_count": resources_count[0] if resources_count else 0,
            "total_resource_units": resources_count[1] if resources_count else 0,
            "verification_history": [dict(v) for v in verifications],
        }


@router.get("/{org_id}/members")
def list_organization_members(
    org_id: int,
    current_user: dict[str, Any] = Depends(get_current_user_with_org),
) -> list[dict[str, Any]]:
    is_platform_admin = current_user["role"] in ("Administrator", "Platform Administrator")
    is_own_org = current_user["organization_id"] == org_id
    if not is_platform_admin and not is_own_org:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not authorized to view members of another organization.",
        )
    with org_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, email, full_name, role, created_at, last_login, is_active
            FROM users
            WHERE organization_id = ?
            ORDER BY id ASC
            """,
            (org_id,),
        ).fetchall()
        return [dict(r) for r in rows]


@router.post("/{org_id}/members/{user_id}/assign-role")
def assign_organization_member_role(
    org_id: int,
    user_id: int,
    payload: AssignMemberRole,
    current_user: dict[str, Any] = Depends(get_current_user_with_org),
) -> dict[str, Any]:
    is_platform_admin = current_user["role"] in ("Administrator", "Platform Administrator")
    is_org_admin = current_user["role"] == "Organization Administrator" and current_user["organization_id"] == org_id

    if not is_platform_admin and not is_org_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only an Organization Administrator or Platform Administrator can assign roles.",
        )

    # Organization Administrator cannot grant Platform Administrator or Administrator
    if not is_platform_admin and payload.role in ("Administrator", "Platform Administrator"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization Administrators cannot grant Platform Administrator privileges.",
        )

    allowed_org_roles = {
        "Organization Administrator",
        "Dispatcher",
        "Field Responder",
        "Volunteer",
    }
    if is_platform_admin:
        allowed_org_roles.update({"Administrator", "Platform Administrator"})

    if payload.role not in allowed_org_roles:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Role '{payload.role}' is not a valid organization role.",
        )

    with org_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if not user:
            raise HTTPException(status_code=404, detail="User not found.")
        if user["organization_id"] != org_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="User does not belong to this organization.",
            )

        conn.execute("UPDATE users SET role = ? WHERE id = ?", (payload.role, user_id))

        log_audit_event(
            conn,
            action="ASSIGN_MEMBER_ROLE",
            entity_type="users",
            entity_id=user_id,
            actor=current_user,
            outcome="SUCCESS",
            target_org_id=org_id,
            details={"assigned_role": payload.role},
        )
        return {"message": "Role assigned successfully.", "user_id": user_id, "role": payload.role}


# ---------- COMMUNITIES ENDPOINTS ----------

@community_router.post("", status_code=201)
def create_community(
    payload: CommunityCreate,
    current_user: dict[str, Any] = Depends(get_current_user_with_org),
) -> dict[str, Any]:
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with org_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute(
            "SELECT id FROM communities WHERE name = ?", (payload.name.strip(),)
        ).fetchone()
        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A community with this name already exists.",
            )

        cursor = conn.execute(
            """
            INSERT INTO communities (name, disaster_purpose, service_area, description, coordinator_user_id, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 'Active — Unverified', ?, ?)
            """,
            (
                payload.name.strip(),
                payload.disaster_purpose.strip(),
                payload.service_area.strip(),
                payload.description.strip(),
                current_user["id"],
                now_iso,
                now_iso,
            ),
        )
        community_id = cursor.lastrowid

        # Make coordinator a member as well
        conn.execute(
            """
            INSERT INTO community_members (community_id, user_id, role, status, joined_at)
            VALUES (?, ?, 'Coordinator', 'Approved', ?)
            """,
            (community_id, current_user["id"], now_iso),
        )

        # Upgrade user role to Community Coordinator if currently Volunteer
        if current_user["role"] == "Volunteer":
            conn.execute(
                "UPDATE users SET role = 'Community Coordinator' WHERE id = ?",
                (current_user["id"],),
            )

        log_audit_event(
            conn,
            action="CREATE_COMMUNITY",
            entity_type="communities",
            entity_id=community_id,
            actor=current_user,
            outcome="SUCCESS",
            details={"name": payload.name, "purpose": payload.disaster_purpose},
        )

        row = conn.execute("SELECT * FROM communities WHERE id = ?", (community_id,)).fetchone()
        return dict(row)


@community_router.get("")
def list_communities(
    status_filter: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    with org_connection() as conn:
        query = """
            SELECT c.*, u.full_name AS coordinator_name, u.email AS coordinator_email,
                   (SELECT COUNT(*) FROM community_members WHERE community_id = c.id AND status = 'Approved') AS member_count,
                   (SELECT COUNT(*) FROM community_assistance_requests WHERE community_id = c.id AND status = 'Open') AS active_requests_count
            FROM communities c
            JOIN users u ON u.id = c.coordinator_user_id
        """
        params: list[Any] = []
        if status_filter:
            query += " WHERE c.status = ?"
            params.append(status_filter)
        query += " ORDER BY c.id DESC"
        rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]


@community_router.get("/{community_id}")
def get_community_details(community_id: int) -> dict[str, Any]:
    with org_connection() as conn:
        comm = conn.execute(
            """
            SELECT c.*, u.full_name AS coordinator_name, u.email AS coordinator_email
            FROM communities c
            JOIN users u ON u.id = c.coordinator_user_id
            WHERE c.id = ?
            """,
            (community_id,),
        ).fetchone()
        if not comm:
            raise HTTPException(status_code=404, detail="Community not found.")

        members = conn.execute(
            """
            SELECT m.id, m.user_id, m.role, m.status, m.joined_at,
                   u.full_name, u.email
            FROM community_members m
            JOIN users u ON u.id = m.user_id
            WHERE m.community_id = ?
            ORDER BY m.joined_at ASC
            """,
            (community_id,),
        ).fetchall()

        requests = conn.execute(
            """
            SELECT r.*, u.full_name AS requester_name
            FROM community_assistance_requests r
            JOIN users u ON u.id = r.requested_by
            WHERE r.community_id = ?
            ORDER BY r.created_at DESC
            """,
            (community_id,),
        ).fetchall()

        offers = conn.execute(
            """
            SELECT o.*, u.full_name AS volunteer_name
            FROM volunteer_offers o
            JOIN users u ON u.id = o.user_id
            WHERE o.community_id = ?
            ORDER BY o.created_at DESC
            """,
            (community_id,),
        ).fetchall()

        return {
            "community": dict(comm),
            "members": [dict(m) for m in members],
            "assistance_requests": [dict(r) for r in requests],
            "volunteer_offers": [dict(o) for o in offers],
        }


@community_router.post("/{community_id}/join")
def join_community(
    community_id: int,
    current_user: dict[str, Any] = Depends(get_current_user_with_org),
) -> dict[str, Any]:
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with org_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        comm = conn.execute("SELECT * FROM communities WHERE id = ?", (community_id,)).fetchone()
        if not comm:
            raise HTTPException(status_code=404, detail="Community not found.")

        if comm["status"] in ("Suspended", "Archived"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot join a suspended or archived community.",
            )

        existing = conn.execute(
            "SELECT * FROM community_members WHERE community_id = ? AND user_id = ?",
            (community_id, current_user["id"]),
        ).fetchone()
        if existing:
            return {"message": "Already a member or pending approval.", "status": existing["status"]}

        conn.execute(
            """
            INSERT INTO community_members (community_id, user_id, role, status, joined_at)
            VALUES (?, ?, 'Member', 'Approved', ?)
            """,
            (community_id, current_user["id"], now_iso),
        )

        log_audit_event(
            conn,
            action="JOIN_COMMUNITY",
            entity_type="communities",
            entity_id=community_id,
            actor=current_user,
            outcome="SUCCESS",
        )
        return {"message": "Joined community successfully.", "status": "Approved"}


@community_router.post("/{community_id}/assistance-requests", status_code=201)
def create_community_assistance_request(
    community_id: int,
    payload: AssistanceRequestCreate,
    current_user: dict[str, Any] = Depends(get_current_user_with_org),
) -> dict[str, Any]:
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with org_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        comm = conn.execute("SELECT * FROM communities WHERE id = ?", (community_id,)).fetchone()
        if not comm:
            raise HTTPException(status_code=404, detail="Community not found.")

        cursor = conn.execute(
            """
            INSERT INTO community_assistance_requests (
                community_id, incident_id, requested_by, title, description,
                items_needed, urgency, status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'Open', ?, ?)
            """,
            (
                community_id,
                payload.incident_id,
                current_user["id"],
                payload.title.strip(),
                payload.description.strip(),
                payload.items_needed.strip(),
                payload.urgency,
                now_iso,
                now_iso,
            ),
        )
        req_id = cursor.lastrowid
        log_audit_event(
            conn,
            action="CREATE_ASSISTANCE_REQUEST",
            entity_type="community_assistance_requests",
            entity_id=req_id,
            actor=current_user,
            outcome="SUCCESS",
            details={"community_id": community_id, "title": payload.title},
        )
        row = conn.execute("SELECT * FROM community_assistance_requests WHERE id = ?", (req_id,)).fetchone()
        return dict(row)


@community_router.get("/{community_id}/assistance-requests")
def list_community_assistance_requests(community_id: int) -> list[dict[str, Any]]:
    with org_connection() as conn:
        rows = conn.execute(
            """
            SELECT r.*, u.full_name AS requester_name, u.email AS requester_email
            FROM community_assistance_requests r
            JOIN users u ON u.id = r.requested_by
            WHERE r.community_id = ?
            ORDER BY r.created_at DESC
            """,
            (community_id,),
        ).fetchall()
        return [dict(r) for r in rows]


# ---------- VOLUNTEER OFFERS ENDPOINTS ----------

@volunteer_router.post("/offers", status_code=201)
def create_volunteer_offer(
    payload: VolunteerOfferCreate,
    current_user: dict[str, Any] = Depends(get_current_user_with_org),
) -> dict[str, Any]:
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with org_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.execute(
            """
            INSERT INTO volunteer_offers (
                user_id, community_id, offer_type, title, description,
                quantity, location, contact_phone, is_claimed, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
            """,
            (
                current_user["id"],
                payload.community_id,
                payload.offer_type,
                payload.title.strip(),
                payload.description.strip(),
                payload.quantity,
                payload.location.strip(),
                payload.contact_phone.strip(),
                now_iso,
            ),
        )
        offer_id = cursor.lastrowid
        log_audit_event(
            conn,
            action="CREATE_VOLUNTEER_OFFER",
            entity_type="volunteer_offers",
            entity_id=offer_id,
            actor=current_user,
            outcome="SUCCESS",
            details={"offer_type": payload.offer_type, "title": payload.title},
        )
        row = conn.execute("SELECT * FROM volunteer_offers WHERE id = ?", (offer_id,)).fetchone()
        return dict(row)


@volunteer_router.get("/offers")
def list_volunteer_offers(
    offer_type: str | None = Query(default=None),
    claimed: bool | None = Query(default=None),
    community_id: int | None = Query(default=None),
) -> list[dict[str, Any]]:
    # When called directly in unit tests without FastAPI dependency resolution, unwrap Query defaults
    real_offer_type = offer_type if isinstance(offer_type, str) else None
    real_claimed = claimed if isinstance(claimed, bool) else None
    real_community_id = community_id if isinstance(community_id, int) else None

    with org_connection() as conn:
        query = """
            SELECT o.*, u.full_name AS volunteer_name, c.name AS community_name
            FROM volunteer_offers o
            JOIN users u ON u.id = o.user_id
            LEFT JOIN communities c ON c.id = o.community_id
            WHERE 1=1
        """
        params: list[Any] = []
        if real_offer_type:
            query += " AND o.offer_type = ?"
            params.append(real_offer_type)
        if real_claimed is not None:
            query += " AND o.is_claimed = ?"
            params.append(1 if real_claimed else 0)
        if real_community_id is not None:
            query += " AND o.community_id = ?"
            params.append(real_community_id)
        query += " ORDER BY o.created_at DESC"
        rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]


@volunteer_router.post("/offers/{offer_id}/claim")
def claim_volunteer_offer(
    offer_id: int,
    incident_id: int | None = None,
    current_user: dict[str, Any] = Depends(get_current_user_with_org),
) -> dict[str, Any]:
    with org_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        offer = conn.execute("SELECT * FROM volunteer_offers WHERE id = ?", (offer_id,)).fetchone()
        if not offer:
            raise HTTPException(status_code=404, detail="Volunteer offer not found.")
        if offer["is_claimed"]:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Volunteer offer has already been claimed.",
            )

        conn.execute(
            "UPDATE volunteer_offers SET is_claimed = 1, claimed_by_incident_id = ? WHERE id = ?",
            (incident_id, offer_id),
        )
        log_audit_event(
            conn,
            action="CLAIM_VOLUNTEER_OFFER",
            entity_type="volunteer_offers",
            entity_id=offer_id,
            actor=current_user,
            outcome="SUCCESS",
            details={"claimed_by_incident_id": incident_id},
        )
        return {"message": "Offer claimed successfully.", "offer_id": offer_id, "is_claimed": True}
