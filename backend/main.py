
from __future__ import annotations

from contextlib import asynccontextmanager, contextmanager
from datetime import datetime
import os
from pathlib import Path
import sqlite3
from typing import Any

from fastapi import FastAPI, Header, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator, model_validator

from flood_prediction import ForecastUnavailableError, create_forecast
from dispatch_api import initialize_dispatch_tables, router as dispatch_router
from road_blockage import initialize_blockage_tables, router as blockage_router
from risk_zones import initialize_risk_tables, router as risk_zones_router, find_zones_for_point
from auth_api import initialize_auth_tables, router as auth_router
from organization_api import (
    initialize_organization_tables,
    router as organization_router,
    cross_team_router,
    community_router,
    volunteer_router,
    get_current_user_optional_with_org,
    get_current_user_with_org,
)


# ---------- DATABASE ----------

DB_PATH = Path(
    os.environ.get(
        "DISASTER_DATABASE_PATH",
        str(Path(__file__).with_name("disaster.db")),
    )
)
TAMIL_NADU_BOUNDS = {
    "latitude_min": 8.0,
    "latitude_max": 13.6,
    "longitude_min": 76.2,
    "longitude_max": 80.4,
}


@contextmanager
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            yield conn
    finally:
        conn.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    with get_db() as conn:
        initialize_database(conn)

    yield


def initialize_database(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS incidents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            disaster_type TEXT NOT NULL,
            location TEXT NOT NULL,
            severity TEXT NOT NULL,
            description TEXT DEFAULT '',
            status TEXT DEFAULT 'Reported',
            created_at TEXT NOT NULL,
            latitude REAL,
            longitude REAL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS resources (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            resource_type TEXT NOT NULL,
            location TEXT NOT NULL,
            quantity INTEGER NOT NULL DEFAULT 1,
            status TEXT NOT NULL DEFAULT 'Available',
            latitude REAL,
            longitude REAL
        )
    """)
    for table in ("incidents", "resources"):
        columns = {
            row["name"]
            for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
        }
        for coordinate in ("latitude", "longitude"):
            if coordinate not in columns:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {coordinate} REAL")
    incidents_cols = {
        row["name"]
        for row in conn.execute("PRAGMA table_info(incidents)").fetchall()
    }
    if "client_idempotency_key" not in incidents_cols:
        conn.execute("ALTER TABLE incidents ADD COLUMN client_idempotency_key TEXT")
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_incidents_idempotency "
        "ON incidents(client_idempotency_key) WHERE client_idempotency_key IS NOT NULL"
    )
    initialize_dispatch_tables(conn)
    initialize_blockage_tables(conn)
    initialize_risk_tables(conn)
    initialize_auth_tables(conn)
    initialize_organization_tables(conn)


# ---------- FASTAPI APP ----------

app = FastAPI(
    title="Disaster Response & Emergency Asset Dispatch Platform",
    version="1.0.0",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:5174",
        "http://127.0.0.1:5174",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ],
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(auth_router)
app.include_router(dispatch_router)
app.include_router(blockage_router)
app.include_router(risk_zones_router)
app.include_router(organization_router)
app.include_router(cross_team_router)
app.include_router(community_router)
app.include_router(volunteer_router)


# ---------- VALID VALUES ----------

DISASTER_TYPES = {
    "Flood", "Earthquake", "Fire", "Cyclone",
    "Landslide", "Accident", "Other"
}

SEVERITIES = {"Low", "Medium", "High", "Critical"}

INCIDENT_STATUSES = {
    "Reported", "Under Assessment", "Responding", "Resolved"
}

RESOURCE_TYPES = {
    "Ambulance", "Fire Truck", "Rescue Team",
    "Medical Team", "Relief Supplies", "Other"
}

RESOURCE_STATUSES = {"Available", "Dispatched", "Maintenance"}


# ---------- REQUEST MODELS ----------

class CoordinateFields(BaseModel):
    latitude: float | None = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    longitude: float | None = Field(default=None, ge=-180, le=180, allow_inf_nan=False)

    @model_validator(mode="after")
    def validate_coordinate_pair_and_operating_area(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Latitude and longitude must be supplied together.")
        if self.latitude is not None and self.longitude is not None:
            bounds = TAMIL_NADU_BOUNDS
            if not (
                bounds["latitude_min"] <= self.latitude <= bounds["latitude_max"]
                and bounds["longitude_min"] <= self.longitude <= bounds["longitude_max"]
            ):
                raise ValueError(
                    "Coordinates must be within the approximate Tamil Nadu "
                    "operating bounds (latitude 8.0–13.6, longitude 76.2–80.4)."
                )
        return self


class CoordinateUpdate(CoordinateFields):
    latitude: float = Field(ge=-90, le=90, allow_inf_nan=False)
    longitude: float = Field(ge=-180, le=180, allow_inf_nan=False)


class IncidentCreate(CoordinateFields):
    title: str = Field(min_length=3, max_length=150)
    disaster_type: str
    location: str = Field(min_length=2, max_length=200)
    severity: str
    description: str = Field(default="", max_length=2000)
    client_idempotency_key: str | None = Field(default=None, max_length=100)

    @field_validator("title", "location", mode="before")
    @classmethod
    def strip_required_text(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("client_idempotency_key", mode="before")
    @classmethod
    def strip_idempotency_key(cls, value):
        if isinstance(value, str):
            val = value.strip()
            return val if val else None
        return value


class IncidentStatusUpdate(BaseModel):
    status: str


class ResourceCreate(CoordinateFields):
    name: str = Field(min_length=2, max_length=100)
    resource_type: str
    location: str = Field(min_length=2, max_length=200)
    quantity: int = Field(ge=1, le=10000)
    organization_id: int | None = Field(default=None)

    @field_validator("name", "location", mode="before")
    @classmethod
    def strip_required_text(cls, value):
        return value.strip() if isinstance(value, str) else value


class ResourceStatusUpdate(BaseModel):
    status: str


class FloodObservation(BaseModel):
    observed_at: datetime
    water_level_m: float = Field(allow_inf_nan=False)

    @field_validator("observed_at")
    @classmethod
    def require_source_local_time(cls, value: datetime) -> datetime:
        if value.tzinfo is not None:
            raise ValueError(
                "Observation timestamps must use naive source-local time; timezone conversion is undefined."
            )
        return value


class FloodForecastRequest(BaseModel):
    station_id: str | None = Field(default=None, min_length=1, max_length=256)
    observations: list[FloodObservation] | None = Field(
        default=None, min_length=25, max_length=25
    )

    @field_validator("station_id")
    @classmethod
    def strip_station_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("station_id cannot be blank.")
        return normalized


# ---------- HOME & HEALTH ----------

@app.get("/")
def home():
    return {
        "message": "Disaster Response Backend is running!",
        "status": "success"
    }


@app.get("/health")
def health_check():
    return {"status": "healthy"}


# ---------- FLOOD FORECAST ----------

@app.post("/api/flood-forecast")
def flood_forecast(request: FloodForecastRequest):
    try:
        forecast = create_forecast(
            station_id=request.station_id,
            observations=request.observations,
        )
    except ForecastUnavailableError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error

    return forecast


@app.get("/api/forecast/river-level")
def get_river_level_forecast():
    try:
        forecast = create_forecast(station_id=None, observations=None)
    except ForecastUnavailableError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error

    return forecast


# ---------- INCIDENT MANAGEMENT ----------

@app.post("/api/incidents", status_code=201)
def create_incident(incident: IncidentCreate):
    if incident.disaster_type not in DISASTER_TYPES:
        raise HTTPException(status_code=400, detail="Invalid disaster type")

    if incident.severity not in SEVERITIES:
        raise HTTPException(status_code=400, detail="Invalid severity")

    with get_db() as conn:
        if incident.client_idempotency_key:
            existing = conn.execute(
                "SELECT * FROM incidents WHERE client_idempotency_key = ?",
                (incident.client_idempotency_key,)
            ).fetchone()
            if existing:
                return dict(existing)

        cursor = conn.execute("""
            INSERT INTO incidents (
                title, disaster_type, location, severity,
                description, status, created_at, latitude, longitude, client_idempotency_key
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            incident.title,
            incident.disaster_type,
            incident.location,
            incident.severity,
            incident.description,
            "Reported",
            datetime.now().isoformat(timespec="seconds"),
            incident.latitude,
            incident.longitude,
            incident.client_idempotency_key,
        ))

        row = conn.execute(
            "SELECT * FROM incidents WHERE id = ?",
            (cursor.lastrowid,)
        ).fetchone()

    return dict(row)


@app.get("/api/incidents")
def list_incidents():
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM incidents ORDER BY id DESC"
        ).fetchall()

    incidents = []
    for row in rows:
        item = dict(row)
        item["risk_level"] = None
        item["risk_label"] = None
        item["risk_zone_id"] = None
        item["risk_zone_name"] = None
        if item.get("latitude") is not None and item.get("longitude") is not None:
            zones = find_zones_for_point(item["latitude"], item["longitude"], active_only=True)
            if zones:
                top_zone = zones[0]
                item["risk_level"] = top_zone["risk_level"]
                item["risk_label"] = top_zone["risk_label"]
                item["risk_zone_id"] = top_zone["zone_id"]
                item["risk_zone_name"] = top_zone["name"]
        incidents.append(item)

    return incidents


@app.patch("/api/incidents/{incident_id}/coordinates")
def update_incident_coordinates(
    incident_id: int,
    coordinates: CoordinateUpdate,
):
    with get_db() as conn:
        cursor = conn.execute(
            "UPDATE incidents SET latitude = ?, longitude = ? WHERE id = ?",
            (coordinates.latitude, coordinates.longitude, incident_id),
        )
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Incident not found")
        row = conn.execute(
            "SELECT * FROM incidents WHERE id = ?", (incident_id,)
        ).fetchone()
    return dict(row)


@app.patch("/api/incidents/{incident_id}/status")
def update_incident_status(
    incident_id: int,
    update: IncidentStatusUpdate,
    authorization: str | None = Header(default=None),
    current_user: dict[str, Any] | None = None,
):
    if update.status not in INCIDENT_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid incident status")

    user = current_user or get_current_user_optional_with_org(authorization)
    if user and user.get("role") == "Volunteer":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Volunteers cannot modify incident operational status.",
        )

    with get_db() as conn:
        if update.status == "Resolved":
            active_assignments = conn.execute(
                """
                SELECT COUNT(*) FROM dispatch_assignments
                WHERE incident_id = ? AND status IN ('Confirmed', 'In Transit')
                """,
                (incident_id,),
            ).fetchone()[0]
            if active_assignments:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        "Complete or cancel this incident's active dispatch assignments "
                        "before resolving the incident."
                    ),
                )
        cursor = conn.execute(
            "UPDATE incidents SET status = ? WHERE id = ?",
            (update.status, incident_id)
        )

        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Incident not found")

        row = conn.execute(
            "SELECT * FROM incidents WHERE id = ?",
            (incident_id,)
        ).fetchone()

    return dict(row)


# ---------- RESOURCE MANAGEMENT ----------

@app.post("/api/resources", status_code=201)
def create_resource(
    resource: ResourceCreate,
    authorization: str | None = Header(default=None),
    current_user: dict[str, Any] | None = None,
):
    if resource.resource_type not in RESOURCE_TYPES:
        raise HTTPException(status_code=400, detail="Invalid resource type")

    user = current_user or get_current_user_optional_with_org(authorization)
    if user and user.get("role") in ("Volunteer", "Community Coordinator"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Volunteers and Community Coordinators cannot register official organization inventory. Use Volunteer Offers.",
        )

    # Organization determination: if logged in as Admin, can specify org or default to own; otherwise own org
    target_org_id = 1
    if user:
        is_user_admin = user["role"] in ("Administrator", "Platform Administrator")
        if resource.organization_id and resource.organization_id != user["organization_id"] and not is_user_admin:
            raise HTTPException(
                status_code=403,
                detail="You cannot create resources for another organization without administrator privileges.",
            )
        if is_user_admin and resource.organization_id:
            target_org_id = resource.organization_id
        else:
            target_org_id = user["organization_id"] or 1
    elif resource.organization_id:
        target_org_id = resource.organization_id

    with get_db() as conn:
        cursor = conn.execute("""
            INSERT INTO resources (
                name, resource_type, location, quantity, status, latitude, longitude, organization_id
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            resource.name,
            resource.resource_type,
            resource.location,
            resource.quantity,
            "Available",
            resource.latitude,
            resource.longitude,
            target_org_id,
        ))

        row = conn.execute("""
            SELECT r.*, o.name AS organization_name, o.code AS organization_code
            FROM resources r
            LEFT JOIN organizations o ON o.id = r.organization_id
            WHERE r.id = ?
        """, (cursor.lastrowid,)).fetchone()

    return dict(row)


@app.get("/api/resources")
def list_resources(
    organization_id: int | None = None,
    authorization: str | None = Header(default=None),
):
    with get_db() as conn:
        tables = {
            row["name"]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        has_orgs = "organizations" in tables

        if has_orgs:
            query = """
                SELECT r.*,
                       o.name AS organization_name, o.code AS organization_code,
                       COALESCE((
                           SELECT SUM(a.quantity)
                           FROM dispatch_assignments a
                           WHERE a.resource_id = r.id
                             AND a.status IN ('Confirmed', 'In Transit')
                       ), 0) AS allocated_quantity
                FROM resources r
                LEFT JOIN organizations o ON o.id = r.organization_id
                WHERE 1=1
            """
            params: list[Any] = []
            if organization_id:
                query += " AND r.organization_id = ?"
                params.append(organization_id)
            query += " ORDER BY r.id DESC"
            rows = conn.execute(query, params).fetchall()
        else:
            query = """
                SELECT r.*,
                       COALESCE((
                           SELECT SUM(a.quantity)
                           FROM dispatch_assignments a
                           WHERE a.resource_id = r.id
                             AND a.status IN ('Confirmed', 'In Transit')
                       ), 0) AS allocated_quantity
                FROM resources r
                WHERE 1=1
                ORDER BY r.id DESC
            """
            rows = conn.execute(query).fetchall()

    result = []
    for row in rows:
        resource = dict(row)
        resource["available_quantity"] = (
            max(0, resource["quantity"] - resource["allocated_quantity"])
            if resource["status"] == "Available"
            else 0
        )
        result.append(resource)
    return result


@app.patch("/api/resources/{resource_id}/coordinates")
def update_resource_coordinates(
    resource_id: int,
    coordinates: CoordinateUpdate,
    authorization: str | None = Header(default=None),
):
    user = get_current_user_optional_with_org(authorization)
    with get_db() as conn:
        # Check ownership if user is logged in
        if user and user["role"] != "Administrator":
            res = conn.execute("SELECT organization_id FROM resources WHERE id = ?", (resource_id,)).fetchone()
            if res and res["organization_id"] != user["organization_id"]:
                raise HTTPException(
                    status_code=403,
                    detail="Cannot modify resources belonging to another organization.",
                )

        cursor = conn.execute(
            "UPDATE resources SET latitude = ?, longitude = ? WHERE id = ?",
            (coordinates.latitude, coordinates.longitude, resource_id),
        )
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Resource not found")
        row = conn.execute(
            """
            SELECT r.*, o.name AS organization_name, o.code AS organization_code
            FROM resources r
            LEFT JOIN organizations o ON o.id = r.organization_id
            WHERE r.id = ?
            """,
            (resource_id,),
        ).fetchone()
    return dict(row)


@app.patch("/api/resources/{resource_id}/status")
def update_resource_status(
    resource_id: int,
    update: ResourceStatusUpdate,
    authorization: str | None = Header(default=None),
):
    if update.status not in RESOURCE_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid resource status")

    user = get_current_user_optional_with_org(authorization)
    with get_db() as conn:
        # Check ownership if user is logged in
        if user and user["role"] != "Administrator":
            res = conn.execute("SELECT organization_id FROM resources WHERE id = ?", (resource_id,)).fetchone()
            if res and res["organization_id"] != user["organization_id"]:
                raise HTTPException(
                    status_code=403,
                    detail="Cannot modify resources belonging to another organization.",
                )

        if update.status != "Available":
            allocated = conn.execute(
                """
                SELECT COALESCE(SUM(quantity), 0)
                FROM dispatch_assignments
                WHERE resource_id = ? AND status IN ('Confirmed', 'In Transit')
                """,
                (resource_id,),
            ).fetchone()[0]
            if allocated:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        "This resource has active partial dispatch assignments. "
                        "Complete or cancel them before changing its availability status."
                    ),
                )
        cursor = conn.execute(
            "UPDATE resources SET status = ? WHERE id = ?",
            (update.status, resource_id)
        )

        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Resource not found")

        row = conn.execute(
            """
            SELECT r.*, o.name AS organization_name, o.code AS organization_code
            FROM resources r
            LEFT JOIN organizations o ON o.id = r.organization_id
            WHERE r.id = ?
            """,
            (resource_id,),
        ).fetchone()

    return dict(row)


# ---------- DASHBOARD STATISTICS ----------

@app.get("/api/dashboard")
@app.get("/api/dashboard/stats")
def dashboard():
    with get_db() as conn:
        total_incidents = conn.execute(
            "SELECT COUNT(*) FROM incidents"
        ).fetchone()[0]

        active_incidents = conn.execute("""
            SELECT COUNT(*) FROM incidents
            WHERE status != 'Resolved'
        """).fetchone()[0]

        critical_incidents = conn.execute("""
            SELECT COUNT(*) FROM incidents
            WHERE severity = 'Critical' AND status != 'Resolved'
        """).fetchone()[0]

        available_resources = conn.execute("""
            SELECT COALESCE(SUM(MAX(
                quantity - COALESCE((
                    SELECT SUM(a.quantity)
                    FROM dispatch_assignments a
                    WHERE a.resource_id = resources.id
                      AND a.status IN ('Confirmed', 'In Transit')
                ), 0),
                0
            )), 0)
            FROM resources
            WHERE status = 'Available'
        """).fetchone()[0]

        pending_dispatches = conn.execute("""
            SELECT COUNT(*) FROM resources
            WHERE status = 'Dispatched'
        """).fetchone()[0]

    return {
        "total_incidents": total_incidents,
        "active_incidents": active_incidents,
        "critical_incidents": critical_incidents,
        "resources_available": available_resources,
        "pending_dispatches": pending_dispatches
    }
