from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import sqlite3
import threading
import time
from typing import Any, Literal

from fastapi import APIRouter, Header, HTTPException, Query
from pydantic import BaseModel, Field, field_validator, model_validator

TAMIL_NADU_BOUNDS = {
    "latitude_min": 8.0,
    "latitude_max": 13.6,
    "longitude_min": 76.2,
    "longitude_max": 80.4,
}

VALID_RISK_LEVELS = {1, 2, 3}
RISK_LEVEL_LABELS = {
    1: "Low Risk",
    2: "Moderate Risk",
    3: "High Risk",
}
VALID_STATUSES = {"Active", "Inactive", "Under Review", "Deactivated"}
ALLOWED_TRANSITIONS = {
    "Active": {"Under Review", "Deactivated", "Inactive"},
    "Under Review": {"Active", "Deactivated", "Inactive"},
    "Inactive": {"Active", "Under Review", "Deactivated"},
    "Deactivated": {"Under Review", "Active"},
}

RATE_LIMIT_REQUESTS = 60
RATE_LIMIT_WINDOW_SECONDS = 60

DB_PATH = Path(
    os.environ.get(
        "DISASTER_DATABASE_PATH",
        str(Path(__file__).with_name("disaster.db")),
    )
)

router = APIRouter(prefix="/api/risk-zones", tags=["risk zones"])
_rate_limit_lock = threading.Lock()
_rate_limit_events: dict[str, list[float]] = {}


@contextmanager
def get_db():
    connection = sqlite3.connect(DB_PATH, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize_risk_tables(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS risk_zones (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            hazard_type TEXT NOT NULL,
            risk_level INTEGER NOT NULL CHECK (risk_level IN (1, 2, 3)),
            status TEXT NOT NULL DEFAULT 'Active'
                CHECK (status IN ('Active', 'Inactive', 'Under Review', 'Deactivated')),
            description TEXT NOT NULL DEFAULT '',
            evidence_source TEXT NOT NULL,
            assessment_notes TEXT NOT NULL DEFAULT '',
            geometry_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            verified_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_risk_zones_status
            ON risk_zones(status);
        CREATE INDEX IF NOT EXISTS idx_risk_zones_level
            ON risk_zones(risk_level);

        CREATE TABLE IF NOT EXISTS risk_zone_audit (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            zone_id INTEGER NOT NULL REFERENCES risk_zones(id),
            from_status TEXT,
            to_status TEXT NOT NULL,
            from_level INTEGER,
            to_level INTEGER NOT NULL,
            changed_by TEXT NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            changed_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_risk_zone_audit_zone
            ON risk_zone_audit(zone_id, id);
        """
    )


# ---------- GEOMETRY & POINT-IN-POLYGON ----------

def _is_valid_point_in_bounds(lat: float, lon: float) -> bool:
    return (
        math.isfinite(lat)
        and math.isfinite(lon)
        and TAMIL_NADU_BOUNDS["latitude_min"] <= lat <= TAMIL_NADU_BOUNDS["latitude_max"]
        and TAMIL_NADU_BOUNDS["longitude_min"] <= lon <= TAMIL_NADU_BOUNDS["longitude_max"]
    )


def point_in_linear_ring(point: tuple[float, float], ring: list[list[float]]) -> bool:
    """Ray casting point-in-polygon algorithm.
    point: (longitude, latitude)
    ring: list of [longitude, latitude]
    """
    x, y = point
    inside = False
    n = len(ring)
    for i in range(n - 1):
        x1, y1 = ring[i][0], ring[i][1]
        x2, y2 = ring[i + 1][0], ring[i + 1][1]
        if ((y1 > y) != (y2 > y)) and (x < (x2 - x1) * (y - y1) / (y2 - y1 + 1e-15) + x1):
            inside = not inside
    return inside


def point_in_polygon_geometry(point: tuple[float, float], geometry: dict[str, Any]) -> bool:
    """Check if point (lon, lat) is inside a Polygon or MultiPolygon GeoJSON geometry."""
    geom_type = geometry.get("type")
    coords = geometry.get("coordinates")
    if not isinstance(coords, list):
        return False

    if geom_type == "Polygon":
        # coords is list of rings: [exterior, hole1, hole2...]
        if not coords or not isinstance(coords[0], list):
            return False
        # Must be inside exterior ring
        if not point_in_linear_ring(point, coords[0]):
            return False
        # And outside any interior hole
        for hole in coords[1:]:
            if isinstance(hole, list) and point_in_linear_ring(point, hole):
                return False
        return True

    elif geom_type == "MultiPolygon":
        for poly_coords in coords:
            if not isinstance(poly_coords, list) or not poly_coords or not isinstance(poly_coords[0], list):
                continue
            if point_in_linear_ring(point, poly_coords[0]):
                in_hole = False
                for hole in poly_coords[1:]:
                    if isinstance(hole, list) and point_in_linear_ring(point, hole):
                        in_hole = True
                        break
                if not in_hole:
                    return True
        return False

    return False


def line_intersects_bounding_box(
    p1: tuple[float, float],
    p2: tuple[float, float],
    bbox: tuple[float, float, float, float],
) -> bool:
    """Quick 2D AABB segment overlap check.
    p1, p2: (lon, lat)
    bbox: (min_lon, min_lat, max_lon, max_lat)
    """
    min_x = min(p1[0], p2[0])
    max_x = max(p1[0], p2[0])
    min_y = min(p1[1], p2[1])
    max_y = max(p1[1], p2[1])
    b_min_x, b_min_y, b_max_x, b_max_y = bbox
    return not (max_x < b_min_x or min_x > b_max_x or max_y < b_min_y or min_y > b_max_y)


def get_geometry_bbox(geometry: dict[str, Any]) -> tuple[float, float, float, float]:
    """Compute (min_lon, min_lat, max_lon, max_lat) for polygon/multipolygon."""
    lons: list[float] = []
    lats: list[float] = []

    def extract(c: Any):
        if isinstance(c, list) and len(c) >= 2 and isinstance(c[0], (int, float)) and isinstance(c[1], (int, float)):
            lons.append(float(c[0]))
            lats.append(float(c[1]))
        elif isinstance(c, list):
            for sub in c:
                extract(sub)

    extract(geometry.get("coordinates", []))
    if not lons:
        return (0.0, 0.0, 0.0, 0.0)
    return (min(lons), min(lats), max(lons), max(lats))


def path_crosses_polygon(path_coords: list[tuple[float, float]], geometry: dict[str, Any]) -> bool:
    """Check if a polyline (list of [lon, lat]) enters or crosses a polygon."""
    # 1. Any path vertex inside polygon?
    for pt in path_coords:
        if point_in_polygon_geometry(pt, geometry):
            return True

    # 2. Check sample steps along line segments if vertices are spaced out
    bbox = get_geometry_bbox(geometry)
    for i in range(len(path_coords) - 1):
        p1 = path_coords[i]
        p2 = path_coords[i + 1]
        if not line_intersects_bounding_box(p1, p2, bbox):
            continue
        # Sample 5 equidistant intermediate points
        for step in (0.2, 0.4, 0.6, 0.8):
            inter_pt = (
                p1[0] + step * (p2[0] - p1[0]),
                p1[1] + step * (p2[1] - p1[1]),
            )
            if point_in_polygon_geometry(inter_pt, geometry):
                return True

    return False


# ---------- VALIDATION HELPERS ----------

def _validate_linear_ring(ring: Any) -> list[list[float]]:
    if not isinstance(ring, list) or len(ring) < 4:
        raise ValueError("Each polygon ring must have at least 4 coordinates and be closed.")
    normalized_ring: list[list[float]] = []
    for point in ring:
        if not isinstance(point, list) or len(point) < 2:
            raise ValueError("Each point must be a [longitude, latitude] pair.")
        lon, lat = point[0], point[1]
        if not isinstance(lon, (int, float)) or not isinstance(lat, (int, float)):
            raise ValueError("Coordinates must be numeric.")
        if not math.isfinite(lon) or not math.isfinite(lat):
            raise ValueError("Coordinates must be finite.")
        if not _is_valid_point_in_bounds(lat, lon):
            raise ValueError(
                f"Coordinates [{lon}, {lat}] fall outside the Tamil Nadu bounds "
                f"(lat {TAMIL_NADU_BOUNDS['latitude_min']}–{TAMIL_NADU_BOUNDS['latitude_max']}, "
                f"lon {TAMIL_NADU_BOUNDS['longitude_min']}–{TAMIL_NADU_BOUNDS['longitude_max']})."
            )
        normalized_ring.append([float(lon), float(lat)])

    first = normalized_ring[0]
    last = normalized_ring[-1]
    if first[0] != last[0] or first[1] != last[1]:
        raise ValueError("Polygon rings must be explicitly closed (first coordinate equals last coordinate).")
    return normalized_ring


def validate_geometry(geom: Any) -> dict[str, Any]:
    if not isinstance(geom, dict):
        raise ValueError("Geometry must be a GeoJSON object with type and coordinates.")
    geom_type = geom.get("type")
    if geom_type not in ("Polygon", "MultiPolygon"):
        raise ValueError("Risk zones must be of GeoJSON type Polygon or MultiPolygon.")
    coords = geom.get("coordinates")
    if not isinstance(coords, list) or not coords:
        raise ValueError("Coordinates must be a non-empty list.")

    if geom_type == "Polygon":
        normalized = [_validate_linear_ring(ring) for ring in coords]
        return {"type": "Polygon", "coordinates": normalized}
    else:  # MultiPolygon
        normalized = []
        for poly in coords:
            if not isinstance(poly, list) or not poly:
                raise ValueError("MultiPolygon coordinates must contain list of polygon rings.")
            normalized.append([_validate_linear_ring(ring) for ring in poly])
        return {"type": "MultiPolygon", "coordinates": normalized}


# ---------- PYDANTIC MODELS ----------

class RiskZoneCreate(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    hazard_type: str = Field(min_length=2, max_length=100)
    risk_level: int = Field(ge=1, le=3)
    description: str = Field(default="", max_length=2000)
    evidence_source: str = Field(min_length=2, max_length=500)
    assessment_notes: str = Field(default="", max_length=2000)
    geometry: dict[str, Any]
    status: Literal["Active", "Inactive", "Under Review", "Deactivated"] = "Active"
    actor: str = Field(default="Dispatcher", min_length=2, max_length=100)

    @field_validator("name", "hazard_type", "evidence_source", "actor", mode="before")
    @classmethod
    def strip_text(cls, v: Any) -> Any:
        return v.strip() if isinstance(v, str) else v

    @field_validator("geometry")
    @classmethod
    def check_geometry(cls, v: Any) -> dict[str, Any]:
        return validate_geometry(v)


class RiskZoneUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=150)
    hazard_type: str | None = Field(default=None, min_length=2, max_length=100)
    risk_level: int | None = Field(default=None, ge=1, le=3)
    status: Literal["Active", "Inactive", "Under Review", "Deactivated"] | None = None
    description: str | None = Field(default=None, max_length=2000)
    evidence_source: str | None = Field(default=None, min_length=2, max_length=500)
    assessment_notes: str | None = Field(default=None, max_length=2000)
    geometry: dict[str, Any] | None = None
    actor: str = Field(default="Dispatcher", min_length=2, max_length=100)
    note: str = Field(default="", max_length=500)

    @field_validator("geometry")
    @classmethod
    def check_geometry(cls, v: Any) -> dict[str, Any] | None:
        if v is None:
            return None
        return validate_geometry(v)


class RiskZoneStatusChange(BaseModel):
    status: Literal["Active", "Inactive", "Under Review", "Deactivated"]
    actor: str = Field(default="Dispatcher", min_length=2, max_length=100)
    note: str = Field(default="", max_length=500)


# ---------- RATE LIMITING & SECURITY ----------

def _rate_limit_token(token: str) -> None:
    now = time.time()
    with _rate_limit_lock:
        events = _rate_limit_events.setdefault(token, [])
        threshold = now - RATE_LIMIT_WINDOW_SECONDS
        _rate_limit_events[token] = [t for t in events if t > threshold]
        if len(_rate_limit_events[token]) >= RATE_LIMIT_REQUESTS:
            raise HTTPException(
                status_code=429,
                detail="Authenticated risk-zone write rate limit exceeded. Try again in one minute.",
            )
        _rate_limit_events[token].append(now)


def _authorize(authorization: str | None) -> None:
    required_token = os.environ.get("BLOCKAGE_OPERATOR_TOKEN", "").strip()
    if not required_token:
        # If no token is set in the environment, reporting operations are disabled
        raise HTTPException(
            status_code=503,
            detail=(
                "Risk-zone management write operations are currently disabled. "
                "Set BLOCKAGE_OPERATOR_TOKEN in the backend environment."
            ),
        )
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid Bearer token.")
    provided = authorization[7:].strip()
    if provided != required_token:
        raise HTTPException(status_code=403, detail="Invalid authorization token.")
    _rate_limit_token(provided)


# ---------- ENDPOINTS ----------

@router.get("")
def list_risk_zones(
    status: str | None = Query(default=None),
    risk_level: int | None = Query(default=None),
    hazard_type: str | None = Query(default=None),
):
    """List risk zones with optional filtering by status, risk_level, or hazard_type."""
    query = "SELECT * FROM risk_zones WHERE 1=1"
    params: list[Any] = []
    if status:
        query += " AND status = ?"
        params.append(status)
    if risk_level is not None:
        query += " AND risk_level = ?"
        params.append(risk_level)
    if hazard_type:
        query += " AND hazard_type = ?"
        params.append(hazard_type)
    query += " ORDER BY id DESC"

    with get_db() as conn:
        rows = conn.execute(query, params).fetchall()

    result = []
    for row in rows:
        item = dict(row)
        item["geometry"] = json.loads(item["geometry_json"])
        del item["geometry_json"]
        result.append(item)
    return result


@router.get("/geojson")
def get_risk_zones_geojson(active_only: bool = Query(default=False)):
    """Return all or active risk zones formatted as a standard GeoJSON FeatureCollection."""
    query = "SELECT * FROM risk_zones"
    params: list[Any] = []
    if active_only:
        query += " WHERE status = 'Active'"
    query += " ORDER BY id ASC"

    with get_db() as conn:
        rows = conn.execute(query, params).fetchall()

    features = []
    for row in rows:
        geom = json.loads(row["geometry_json"])
        properties = {
            "id": row["id"],
            "name": row["name"],
            "hazard_type": row["hazard_type"],
            "risk_level": row["risk_level"],
            "risk_label": RISK_LEVEL_LABELS.get(row["risk_level"], "Unknown"),
            "status": row["status"],
            "description": row["description"],
            "evidence_source": row["evidence_source"],
            "assessment_notes": row["assessment_notes"],
            "verified_at": row["verified_at"],
            "created_at": row["created_at"],
        }
        features.append({
            "type": "Feature",
            "id": row["id"],
            "geometry": geom,
            "properties": properties,
        })

    return {
        "type": "FeatureCollection",
        "features": features,
    }


@router.get("/{zone_id}")
def get_risk_zone(zone_id: int):
    """Get single zone details including audit history."""
    with get_db() as conn:
        row = conn.execute("SELECT * FROM risk_zones WHERE id = ?", (zone_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Risk zone not found.")
        audit_rows = conn.execute(
            "SELECT * FROM risk_zone_audit WHERE zone_id = ? ORDER BY id DESC",
            (zone_id,)
        ).fetchall()

    item = dict(row)
    item["geometry"] = json.loads(item["geometry_json"])
    del item["geometry_json"]
    item["audit_history"] = [dict(a) for a in audit_rows]
    return item


@router.post("", status_code=201)
def create_risk_zone(
    payload: RiskZoneCreate,
    authorization: str | None = Header(default=None),
):
    """Create a persistent risk zone and record initial audit event."""
    _authorize(authorization)
    now = datetime.now(timezone.utc).isoformat()

    with get_db() as conn:
        cursor = conn.execute(
            """
            INSERT INTO risk_zones (
                name, hazard_type, risk_level, status, description,
                evidence_source, assessment_notes, geometry_json,
                created_at, verified_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload.name,
                payload.hazard_type,
                payload.risk_level,
                payload.status,
                payload.description,
                payload.evidence_source,
                payload.assessment_notes,
                json.dumps(payload.geometry),
                now,
                now,
                now,
            ),
        )
        zone_id = cursor.lastrowid
        conn.execute(
            """
            INSERT INTO risk_zone_audit (
                zone_id, from_status, to_status, from_level, to_level,
                changed_by, note, changed_at
            )
            VALUES (?, NULL, ?, NULL, ?, ?, ?, ?)
            """,
            (zone_id, payload.status, payload.risk_level, payload.actor, "Initial risk zone classification.", now),
        )

        row = conn.execute("SELECT * FROM risk_zones WHERE id = ?", (zone_id,)).fetchone()

    item = dict(row)
    item["geometry"] = json.loads(item["geometry_json"])
    del item["geometry_json"]
    return item


@router.patch("/{zone_id}")
def update_risk_zone(
    zone_id: int,
    payload: RiskZoneUpdate,
    authorization: str | None = Header(default=None),
):
    """Edit properties, geometry, or risk level with audit tracking."""
    _authorize(authorization)
    now = datetime.now(timezone.utc).isoformat()

    with get_db() as conn:
        current = conn.execute("SELECT * FROM risk_zones WHERE id = ?", (zone_id,)).fetchone()
        if not current:
            raise HTTPException(status_code=404, detail="Risk zone not found.")

        current_dict = dict(current)
        new_name = payload.name if payload.name is not None else current_dict["name"]
        new_hazard = payload.hazard_type if payload.hazard_type is not None else current_dict["hazard_type"]
        new_level = payload.risk_level if payload.risk_level is not None else current_dict["risk_level"]
        new_status = payload.status if payload.status is not None else current_dict["status"]
        new_desc = payload.description if payload.description is not None else current_dict["description"]
        new_evidence = payload.evidence_source if payload.evidence_source is not None else current_dict["evidence_source"]
        new_notes = payload.assessment_notes if payload.assessment_notes is not None else current_dict["assessment_notes"]
        new_geom_json = json.dumps(payload.geometry) if payload.geometry is not None else current_dict["geometry_json"]

        # Validate transition if status is changing
        if payload.status is not None and payload.status != current_dict["status"]:
            allowed = ALLOWED_TRANSITIONS.get(current_dict["status"], set())
            if payload.status not in allowed:
                raise HTTPException(
                    status_code=409,
                    detail=f"Invalid transition from {current_dict['status']} to {payload.status}.",
                )

        conn.execute(
            """
            UPDATE risk_zones
            SET name = ?, hazard_type = ?, risk_level = ?, status = ?,
                description = ?, evidence_source = ?, assessment_notes = ?,
                geometry_json = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                new_name, new_hazard, new_level, new_status,
                new_desc, new_evidence, new_notes,
                new_geom_json, now, zone_id
            ),
        )

        # Audit if level or status changed or explicit note provided
        if (
            new_level != current_dict["risk_level"]
            or new_status != current_dict["status"]
            or payload.note
        ):
            note = payload.note or f"Updated zone (level: {current_dict['risk_level']}->{new_level}, status: {current_dict['status']}->{new_status})."
            conn.execute(
                """
                INSERT INTO risk_zone_audit (
                    zone_id, from_status, to_status, from_level, to_level,
                    changed_by, note, changed_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    zone_id,
                    current_dict["status"],
                    new_status,
                    current_dict["risk_level"],
                    new_level,
                    payload.actor,
                    note,
                    now,
                ),
            )

        updated = conn.execute("SELECT * FROM risk_zones WHERE id = ?", (zone_id,)).fetchone()

    item = dict(updated)
    item["geometry"] = json.loads(item["geometry_json"])
    del item["geometry_json"]
    return item


@router.post("/{zone_id}/deactivate")
def deactivate_risk_zone(
    zone_id: int,
    payload: RiskZoneStatusChange,
    authorization: str | None = Header(default=None),
):
    """Deactivate an active or under-review risk zone."""
    _authorize(authorization)
    now = datetime.now(timezone.utc).isoformat()

    with get_db() as conn:
        current = conn.execute("SELECT * FROM risk_zones WHERE id = ?", (zone_id,)).fetchone()
        if not current:
            raise HTTPException(status_code=404, detail="Risk zone not found.")
        current_dict = dict(current)

        conn.execute(
            "UPDATE risk_zones SET status = 'Deactivated', updated_at = ? WHERE id = ?",
            (now, zone_id),
        )
        note = payload.note or "Zone deactivated by dispatcher."
        conn.execute(
            """
            INSERT INTO risk_zone_audit (
                zone_id, from_status, to_status, from_level, to_level,
                changed_by, note, changed_at
            )
            VALUES (?, ?, 'Deactivated', ?, ?, ?, ?, ?)
            """,
            (
                zone_id,
                current_dict["status"],
                current_dict["risk_level"],
                current_dict["risk_level"],
                payload.actor,
                note,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM risk_zones WHERE id = ?", (zone_id,)).fetchone()

    item = dict(row)
    item["geometry"] = json.loads(item["geometry_json"])
    del item["geometry_json"]
    return item


# ---------- SPATIAL QUERY: INCIDENTS IN ZONES ----------

def find_zones_for_point(lat: float, lon: float, active_only: bool = True) -> list[dict[str, Any]]:
    """Determine all risk zones containing point (lat, lon)."""
    if not _is_valid_point_in_bounds(lat, lon):
        return []

    query = "SELECT * FROM risk_zones"
    if active_only:
        query += " WHERE status = 'Active'"

    with get_db() as conn:
        rows = conn.execute(query).fetchall()

    matching_zones: list[dict[str, Any]] = []
    point = (lon, lat)  # (x, y) = (lon, lat)

    for row in rows:
        geom = json.loads(row["geometry_json"])
        if point_in_polygon_geometry(point, geom):
            matching_zones.append({
                "zone_id": row["id"],
                "name": row["name"],
                "hazard_type": row["hazard_type"],
                "risk_level": row["risk_level"],
                "risk_label": RISK_LEVEL_LABELS.get(row["risk_level"], "Unknown"),
                "status": row["status"],
                "evidence_source": row["evidence_source"],
                "verified_at": row["verified_at"],
            })

    # Sort matching zones by highest risk level first (3 -> 2 -> 1)
    matching_zones.sort(key=lambda z: z["risk_level"], reverse=True)
    return matching_zones


@router.get("/assess/point")
def assess_point_risk(
    latitude: float = Query(ge=-90, le=90),
    longitude: float = Query(ge=-180, le=180),
):
    """Return risk assessment for a specific coordinate pair."""
    zones = find_zones_for_point(latitude, longitude, active_only=True)
    highest_level = zones[0]["risk_level"] if zones else None
    return {
        "latitude": latitude,
        "longitude": longitude,
        "highest_risk_level": highest_level,
        "highest_risk_label": RISK_LEVEL_LABELS.get(highest_level, "No Active Zone") if highest_level else "No Active Zone",
        "zones_count": len(zones),
        "zones": zones,
        "assessment_notice": (
            "Assessment is based on active verified zones. Unmapped or unknown regions remain uncertain."
        ),
    }


@router.get("/assess/route")
def assess_route_risk(
    geometry_json: str = Query(..., description="GeoJSON LineString or JSON array of [lon, lat] coordinates"),
):
    """Check if a route crosses any active Level 3 High Risk or Level 2 Moderate Risk zones."""
    try:
        parsed = json.loads(geometry_json)
        if isinstance(parsed, dict) and parsed.get("type") == "LineString":
            raw_coords = parsed.get("coordinates", [])
        elif isinstance(parsed, list):
            raw_coords = parsed
        else:
            raise ValueError()
        path = [(float(pt[0]), float(pt[1])) for pt in raw_coords]
        if len(path) < 2:
            raise ValueError()
    except Exception:
        raise HTTPException(
            status_code=422,
            detail="geometry_json must be a valid GeoJSON LineString or array of at least 2 [lon, lat] coordinate pairs.",
        )

    with get_db() as conn:
        rows = conn.execute("SELECT * FROM risk_zones WHERE status = 'Active'").fetchall()

    crossed_zones: list[dict[str, Any]] = []
    has_high_risk = False

    for row in rows:
        geom = json.loads(row["geometry_json"])
        if path_crosses_polygon(path, geom):
            level = row["risk_level"]
            if level == 3:
                has_high_risk = True
            crossed_zones.append({
                "zone_id": row["id"],
                "name": row["name"],
                "hazard_type": row["hazard_type"],
                "risk_level": level,
                "risk_label": RISK_LEVEL_LABELS.get(level, "Unknown"),
            })

    crossed_zones.sort(key=lambda z: z["risk_level"], reverse=True)
    return {
        "crosses_risk_zones": len(crossed_zones) > 0,
        "has_high_risk_zone": has_high_risk,
        "crossed_zones": crossed_zones,
        "warning": (
            "WARNING: Route intersects an active Level 3 High-Risk zone! Dispatcher review recommended."
            if has_high_risk
            else (
                "Route passes through moderate or low risk zones. Exercise caution."
                if crossed_zones
                else "Route does not intersect any active risk zones."
            )
        ),
    }
