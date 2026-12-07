from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta
import hmac
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import threading
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from fastapi import APIRouter, Header, HTTPException, Query
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

TAMIL_NADU_BOUNDS = {
    "latitude_min": 8.0,
    "latitude_max": 13.6,
    "longitude_min": 76.2,
    "longitude_max": 80.4,
}
SEVERITIES = {"Low", "Medium", "High", "Critical"}
STATUSES = {
    "Reported",
    "Under Verification",
    "Confirmed Blocked",
    "Reopened",
    "Rejected",
}
ALLOWED_TRANSITIONS = {
    "Reported": {"Under Verification", "Rejected"},
    "Under Verification": {"Confirmed Blocked", "Rejected"},
    "Confirmed Blocked": {"Reopened"},
    "Reopened": {"Under Verification", "Rejected"},
    "Rejected": set(),
}
DEDUPLICATION_WINDOW_MINUTES = 60
PROVIDER_TIMEOUT_SECONDS = 8
RATE_LIMIT_REQUESTS = 60
RATE_LIMIT_WINDOW_SECONDS = 60

DB_PATH = Path(
    os.environ.get(
        "DISASTER_DATABASE_PATH",
        str(Path(__file__).with_name("disaster.db")),
    )
)
router = APIRouter(prefix="/api/road-blockages", tags=["road blockages"])
_rate_limit_lock = threading.Lock()
_rate_limit_events: dict[str, list[float]] = {}


@contextmanager
def get_db():
    connection = sqlite3.connect(DB_PATH, timeout=10)
    connection.row_factory = sqlite3.Row
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize_blockage_tables(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS road_blockage_reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            road_segment TEXT NOT NULL,
            location TEXT NOT NULL,
            latitude REAL NOT NULL,
            longitude REAL NOT NULL,
            cause TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            severity TEXT NOT NULL,
            evidence_reference TEXT NOT NULL DEFAULT '',
            reporter TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT 'Manual',
            observed_at TEXT NOT NULL,
            reported_at TEXT NOT NULL,
            verified_at TEXT,
            confidence REAL,
            status TEXT NOT NULL DEFAULT 'Reported',
            is_automatic INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_blockage_status
            ON road_blockage_reports(status);
        CREATE INDEX IF NOT EXISTS idx_blockage_observed
            ON road_blockage_reports(observed_at);
        CREATE TABLE IF NOT EXISTS road_blockage_audit (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            blockage_id INTEGER NOT NULL REFERENCES road_blockage_reports(id),
            from_status TEXT,
            to_status TEXT NOT NULL,
            changed_by TEXT NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            changed_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_blockage_audit_report
            ON road_blockage_audit(blockage_id, id);
        """
    )


class CoordinateInput(BaseModel):
    latitude: float = Field(ge=-90, le=90, allow_inf_nan=False)
    longitude: float = Field(ge=-180, le=180, allow_inf_nan=False)

    @model_validator(mode="after")
    def within_operating_bounds(self):
        if not (
            TAMIL_NADU_BOUNDS["latitude_min"]
            <= self.latitude
            <= TAMIL_NADU_BOUNDS["latitude_max"]
            and TAMIL_NADU_BOUNDS["longitude_min"]
            <= self.longitude
            <= TAMIL_NADU_BOUNDS["longitude_max"]
        ):
            raise ValueError(
                "Coordinates must be within the approximate Tamil Nadu "
                "operating bounds."
            )
        return self


class BlockageCreate(CoordinateInput):
    road_segment: str = Field(min_length=2, max_length=200)
    location: str = Field(min_length=2, max_length=200)
    cause: str = Field(min_length=2, max_length=100)
    description: str = Field(default="", max_length=2000)
    severity: str
    evidence_reference: str = Field(default="", max_length=500)
    reporter: str = Field(min_length=2, max_length=100)
    observed_at: datetime | None = None

    @field_validator(
        "road_segment", "location", "cause", "reporter", mode="before"
    )
    @classmethod
    def strip_required_text(cls, value: Any) -> Any:
        return value.strip() if isinstance(value, str) else value

    @field_validator("severity")
    @classmethod
    def validate_severity(cls, value: str) -> str:
        if value not in SEVERITIES:
            raise ValueError(f"Severity must be one of {sorted(SEVERITIES)}.")
        return value

    @field_validator("observed_at")
    @classmethod
    def require_naive_observation_time(
        cls, value: datetime | None
    ) -> datetime | None:
        if value is not None and value.tzinfo is not None:
            raise ValueError(
                "observed_at must use local time without a timezone; "
                "the source timezone is not configured."
            )
        return value


class AutomaticCandidate(CoordinateInput):
    road_segment: str = Field(min_length=2, max_length=200)
    location: str = Field(min_length=2, max_length=200)
    cause: str = Field(min_length=2, max_length=100)
    description: str = Field(default="", max_length=2000)
    severity: str
    evidence_reference: str = Field(default="", max_length=500)
    reporter: str = Field(default="Configured feed", max_length=100)
    source: str = Field(min_length=2, max_length=100)
    observed_at: datetime
    confidence: float | None = Field(default=None, ge=0, le=1)

    @field_validator(
        "road_segment", "location", "cause", "reporter", "source", mode="before"
    )
    @classmethod
    def strip_required_text(cls, value: Any) -> Any:
        return value.strip() if isinstance(value, str) else value

    @field_validator("observed_at")
    @classmethod
    def require_naive_observation_time(cls, value: datetime) -> datetime:
        if value.tzinfo is not None:
            raise ValueError(
                "observed_at must use local time without a timezone."
            )
        return value

    @field_validator("severity")
    @classmethod
    def validate_severity(cls, value: str) -> str:
        if value not in SEVERITIES:
            raise ValueError(f"Severity must be one of {sorted(SEVERITIES)}.")
        return value


class StatusChange(BaseModel):
    changed_by: str = Field(min_length=2, max_length=100)
    note: str = Field(default="", max_length=1000)


class RouteRequest(BaseModel):
    origin: CoordinateInput
    destination: CoordinateInput
    vehicle_type: str = Field(default="standard", min_length=2, max_length=40)


def _authorize(
    authorization: str | None,
    *,
    configured_secret: str | None = None,
) -> str:
    expected = configured_secret or os.environ.get("BLOCKAGE_OPERATOR_TOKEN")
    if not expected or not expected.strip():
        raise HTTPException(
            status_code=503,
            detail=(
                "Blockage reporting is disabled until BLOCKAGE_OPERATOR_TOKEN "
                "is configured on the backend."
            ),
        )
    scheme, _, supplied = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not supplied or not hmac.compare_digest(
        supplied, expected
    ):
        raise HTTPException(
            status_code=401,
            detail="A valid dispatcher/rescue-team bearer token is required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    now = time.monotonic()
    with _rate_limit_lock:
        events = [
            timestamp
            for timestamp in _rate_limit_events.get(supplied, [])
            if now - timestamp < RATE_LIMIT_WINDOW_SECONDS
        ]
        if len(events) >= RATE_LIMIT_REQUESTS:
            raise HTTPException(
                status_code=429,
                detail="Too many blockage operations; retry in one minute.",
            )
        events.append(now)
        _rate_limit_events[supplied] = events
    return supplied


def _normalise_segment(segment: str) -> str:
    return re.sub(r"\s+", " ", segment).strip().casefold()


def _serialize(row: sqlite3.Row) -> dict[str, Any]:
    report = dict(row)
    report["is_automatic"] = bool(report["is_automatic"])
    return report


def _read_provider_json(response) -> Any:
    payload = response.read(2_000_001)
    if len(payload) > 2_000_000:
        raise ValueError("Provider response exceeds the 2 MB limit.")
    return json.loads(payload.decode("utf-8"))


def _get_report(connection: sqlite3.Connection, report_id: int) -> dict[str, Any]:
    row = connection.execute(
        "SELECT * FROM road_blockage_reports WHERE id = ?", (report_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Road blockage report not found.")
    report = _serialize(row)
    report["audit_trail"] = [
        dict(audit)
        for audit in connection.execute(
            """
            SELECT from_status, to_status, changed_by, note, changed_at
            FROM road_blockage_audit WHERE blockage_id = ? ORDER BY id
            """,
            (report_id,),
        ).fetchall()
    ]
    return report


def _insert_report(
    connection: sqlite3.Connection,
    data: dict[str, Any],
    *,
    status: str = "Reported",
    automatic: bool = False,
) -> dict[str, Any]:
    now = datetime.now().isoformat(timespec="seconds")
    observed_at = data.get("observed_at") or datetime.now()
    observed = observed_at.isoformat(timespec="seconds")
    cursor = connection.execute(
        """
        INSERT INTO road_blockage_reports (
            road_segment, location, latitude, longitude, cause, description,
            severity, evidence_reference, reporter, source, observed_at,
            reported_at, confidence, status, is_automatic, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            data["road_segment"].strip(),
            data["location"].strip(),
            data["latitude"],
            data["longitude"],
            data["cause"].strip(),
            data.get("description", "").strip(),
            data["severity"],
            data.get("evidence_reference", "").strip(),
            data.get("reporter", "Configured feed").strip(),
            data.get("source", "Manual").strip(),
            observed,
            now,
            data.get("confidence"),
            status,
            int(automatic),
            now,
        ),
    )
    connection.execute(
        """
        INSERT INTO road_blockage_audit
            (blockage_id, from_status, to_status, changed_by, note, changed_at)
        VALUES (?, NULL, ?, ?, ?, ?)
        """,
        (
            cursor.lastrowid,
            status,
            data.get("reporter", "Configured feed"),
            "Automatically ingested candidate; not confirmed."
            if automatic
            else "Manually reported.",
            now,
        ),
    )
    return _get_report(connection, int(cursor.lastrowid))


def _find_duplicate(
    connection: sqlite3.Connection, candidate: AutomaticCandidate
) -> dict[str, Any] | None:
    window = timedelta(minutes=DEDUPLICATION_WINDOW_MINUTES)
    rows = connection.execute(
        """
        SELECT * FROM road_blockage_reports
        WHERE observed_at BETWEEN ? AND ?
        ORDER BY observed_at DESC
        """,
        (
            (candidate.observed_at - window).isoformat(timespec="seconds"),
            (candidate.observed_at + window).isoformat(timespec="seconds"),
        ),
    ).fetchall()
    normalized = _normalise_segment(candidate.road_segment)
    for row in rows:
        if _normalise_segment(row["road_segment"]) == normalized:
            return _get_report(connection, int(row["id"]))
    return None


@router.get("/config")
def blockage_configuration():
    feed_url = os.environ.get("BLOCKAGE_FEED_URL", "").strip()
    routing_url = os.environ.get("ROUTING_PROVIDER_URL", "").strip()
    has_operator_token = bool(
        os.environ.get("BLOCKAGE_OPERATOR_TOKEN", "").strip()
    )
    route_supports_avoidance = (
        os.environ.get("ROUTING_PROVIDER_SEGMENT_AVOIDANCE", "").strip().lower()
        == "true"
    )
    return {
        "manual_reporting_enabled": has_operator_token,
        "automatic_feed_enabled": (
            has_operator_token and feed_url.lower().startswith("https://")
        ),
        "routing_enabled": (
            has_operator_token
            and routing_url.lower().startswith("https://")
            and route_supports_avoidance
        ),
        "routing_supports_segment_avoidance": route_supports_avoidance,
        "notice": (
            "Unverified reports and unknown road conditions are not proof that "
            "a road is passable."
        ),
    }


@router.post("", status_code=201)
def create_report(
    report: BlockageCreate,
    authorization: str | None = Header(default=None),
):
    _authorize(authorization)
    data = report.model_dump()
    data["source"] = "Manual"
    with get_db() as connection:
        return _insert_report(connection, data)


@router.get("")
def list_reports(
    status: str | None = None,
    cause: str | None = None,
    severity: str | None = None,
    source: str | None = None,
):
    clauses: list[str] = []
    values: list[str] = []
    if status:
        if status not in STATUSES:
            raise HTTPException(status_code=422, detail="Invalid blockage status.")
        clauses.append("status = ?")
        values.append(status)
    if cause:
        clauses.append("cause = ?")
        values.append(cause)
    if severity:
        if severity not in SEVERITIES:
            raise HTTPException(status_code=422, detail="Invalid severity.")
        clauses.append("severity = ?")
        values.append(severity)
    if source:
        clauses.append("source = ?")
        values.append(source)
    query = "SELECT * FROM road_blockage_reports"
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY reported_at DESC, id DESC"
    with get_db() as connection:
        return [
            _serialize(row)
            for row in connection.execute(query, values).fetchall()
        ]


@router.get("/{report_id}")
def get_report(report_id: int):
    with get_db() as connection:
        return _get_report(connection, report_id)


def _transition(
    report_id: int,
    target_status: str,
    change: StatusChange,
    authorization: str | None,
) -> dict[str, Any]:
    _authorize(authorization)
    now = datetime.now().isoformat(timespec="seconds")
    with get_db() as connection:
        row = connection.execute(
            "SELECT status FROM road_blockage_reports WHERE id = ?",
            (report_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Road blockage report not found.")
        previous = row["status"]
        if target_status not in ALLOWED_TRANSITIONS.get(previous, set()):
            raise HTTPException(
                status_code=409,
                detail=f"Cannot transition a report from {previous} to {target_status}.",
            )
        verified_at = now if target_status == "Confirmed Blocked" else None
        connection.execute(
            """
            UPDATE road_blockage_reports
            SET status = ?, verified_at = COALESCE(?, verified_at), updated_at = ?
            WHERE id = ?
            """,
            (target_status, verified_at, now, report_id),
        )
        connection.execute(
            """
            INSERT INTO road_blockage_audit
                (blockage_id, from_status, to_status, changed_by, note, changed_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                report_id,
                previous,
                target_status,
                change.changed_by.strip(),
                change.note.strip(),
                now,
            ),
        )
        return _get_report(connection, report_id)


@router.patch("/{report_id}/status")
def update_report_status(
    report_id: int,
    status: str = Query(...),
    change: StatusChange = ...,
    authorization: str | None = Header(default=None),
):
    if status not in STATUSES:
        raise HTTPException(status_code=422, detail="Invalid blockage status.")
    return _transition(report_id, status, change, authorization)


@router.post("/{report_id}/verify")
def verify_report(
    report_id: int,
    change: StatusChange,
    authorization: str | None = Header(default=None),
):
    return _transition(report_id, "Confirmed Blocked", change, authorization)


@router.post("/{report_id}/reopen")
def reopen_report(
    report_id: int,
    change: StatusChange,
    authorization: str | None = Header(default=None),
):
    return _transition(report_id, "Reopened", change, authorization)


@router.post("/ingest")
def ingest_configured_feed(
    authorization: str | None = Header(default=None),
):
    _authorize(authorization)
    url = os.environ.get("BLOCKAGE_FEED_URL", "").strip()
    if not url:
        raise HTTPException(
            status_code=503,
            detail="Automatic blockage ingestion is disabled; configure BLOCKAGE_FEED_URL.",
        )
    if not url.lower().startswith("https://"):
        raise HTTPException(
            status_code=503,
            detail="Configured blockage feed must use HTTPS.",
        )
    headers = {"Accept": "application/json"}
    feed_token = os.environ.get("BLOCKAGE_FEED_TOKEN")
    if feed_token:
        headers["Authorization"] = f"Bearer {feed_token}"
    try:
        with urlopen(
            Request(url, headers=headers),
            timeout=PROVIDER_TIMEOUT_SECONDS,
        ) as response:
            payload = _read_provider_json(response)
    except (HTTPError, URLError, TimeoutError, OSError, ValueError):
        raise HTTPException(
            status_code=502,
            detail="Configured blockage feed failed or returned invalid JSON.",
        ) from None
    if (
        not isinstance(payload, dict)
        or not isinstance(payload.get("reports"), list)
        or len(payload["reports"]) > 500
    ):
        raise HTTPException(
            status_code=502,
            detail="Feed response must contain a reports array of at most 500 candidates.",
        )
    created = 0
    duplicates = 0
    with get_db() as connection:
        for item in payload["reports"]:
            try:
                candidate = AutomaticCandidate.model_validate(item)
            except ValidationError as error:
                raise HTTPException(
                    status_code=502,
                    detail=f"Configured feed returned an invalid candidate: {error}",
                ) from error
            duplicate = _find_duplicate(connection, candidate)
            if duplicate is not None:
                duplicates += 1
                continue
            _insert_report(
                connection,
                candidate.model_dump(),
                status="Reported",
                automatic=True,
            )
            created += 1
    return {"created_candidates": created, "duplicates_skipped": duplicates}


@router.post("/route")
def calculate_alternative_route(
    request: RouteRequest,
    authorization: str | None = Header(default=None),
):
    _authorize(authorization)
    provider_url = os.environ.get("ROUTING_PROVIDER_URL", "").strip()
    if (
        not provider_url
        or os.environ.get("ROUTING_PROVIDER_SEGMENT_AVOIDANCE", "").strip().lower()
        != "true"
    ):
        raise HTTPException(
            status_code=503,
            detail=(
                "No segment-avoidance-capable routing engine is configured. "
                "Configure ROUTING_PROVIDER_URL and explicitly set "
                "ROUTING_PROVIDER_SEGMENT_AVOIDANCE=true only when its adapter "
                "can avoid every supplied blockage."
            ),
        )
    if not provider_url.lower().startswith("https://"):
        raise HTTPException(
            status_code=503,
            detail="Configured routing provider must use HTTPS.",
        )
    with get_db() as connection:
        confirmed = connection.execute(
            """
            SELECT id, road_segment, location, latitude, longitude
            FROM road_blockage_reports
            WHERE status = 'Confirmed Blocked'
            ORDER BY id
            """
        ).fetchall()
        unlocated = [row["id"] for row in confirmed if row["latitude"] is None]
        if unlocated:
            raise HTTPException(
                status_code=409,
                detail=(
                    "Confirmed blockage reports without coordinates prevent "
                    "a safe segment-avoidance request; dispatcher review is required."
                ),
            )
        uncertain_count = connection.execute(
            """
            SELECT COUNT(*) FROM road_blockage_reports
            WHERE status IN ('Reported', 'Under Verification', 'Reopened')
            """
        ).fetchone()[0]
    avoid_blockages = [
        {
            "id": row["id"],
            "road_segment": row["road_segment"],
            "location": row["location"],
            "latitude": row["latitude"],
            "longitude": row["longitude"],
        }
        for row in confirmed
    ]
    body = {
        "origin": request.origin.model_dump(),
        "destination": request.destination.model_dump(),
        "vehicle_type": request.vehicle_type,
        "avoid_blockages": avoid_blockages,
        "require_segment_avoidance": True,
    }
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    provider_token = os.environ.get("ROUTING_PROVIDER_TOKEN")
    if provider_token:
        headers["Authorization"] = f"Bearer {provider_token}"
    try:
        with urlopen(
            Request(
                provider_url,
                data=json.dumps(body).encode("utf-8"),
                headers=headers,
                method="POST",
            ),
            timeout=PROVIDER_TIMEOUT_SECONDS,
        ) as response:
            route = _read_provider_json(response)
    except (HTTPError, URLError, TimeoutError, OSError, ValueError):
        raise HTTPException(
            status_code=502,
            detail="Configured routing provider failed or returned invalid JSON.",
        ) from None
    if not isinstance(route, dict) or route.get("route_found") is not True:
        raise HTTPException(
            status_code=409,
            detail=(
                "The routing engine did not return a verified blockage-avoiding "
                "route. Dispatcher review is required."
            ),
        )
    excluded_ids = route.get("avoided_blockage_ids")
    expected_ids = {item["id"] for item in avoid_blockages}
    if (
        not isinstance(excluded_ids, list)
        or not all(type(item) is int for item in excluded_ids)
        or not expected_ids.issubset(set(excluded_ids))
    ):
        raise HTTPException(
            status_code=502,
            detail=(
                "Routing provider did not attest exclusion of every confirmed "
                "blockage; its route was discarded."
            ),
        )
    geometry = route.get("geometry")
    if (
        not isinstance(geometry, dict)
        or geometry.get("type") != "LineString"
        or not isinstance(geometry.get("coordinates"), list)
        or len(geometry["coordinates"]) < 2
    ):
        raise HTTPException(
            status_code=502,
            detail="Routing provider returned invalid route geometry.",
        )
    for point in geometry["coordinates"]:
        try:
            CoordinateInput(latitude=point[1], longitude=point[0])
        except (IndexError, TypeError, ValueError):
            raise HTTPException(
                status_code=502,
                detail="Routing provider returned route coordinates outside the operating bounds.",
            ) from None
    if (
        not isinstance(route.get("distance_m"), (int, float))
        or not math.isfinite(route["distance_m"])
        or route["distance_m"] < 0
    ):
        raise HTTPException(
            status_code=502,
            detail="Routing provider returned an invalid distance.",
        )
    duration = route.get("duration_s")
    if duration is not None and (
        not isinstance(duration, (int, float))
        or not math.isfinite(duration)
        or duration < 0
    ):
        raise HTTPException(
            status_code=502,
            detail="Routing provider returned an invalid travel time.",
        )
    # Check if route geometry intersects active risk zones
    crossed_risk_zones = []
    has_high_risk_zone = False
    try:
        from risk_zones import path_crosses_polygon, RISK_LEVEL_LABELS
        with get_db() as connection:
            active_zones = connection.execute(
                "SELECT id, name, hazard_type, risk_level, geometry_json FROM risk_zones WHERE status = 'Active'"
            ).fetchall()
            coords = [(float(pt[0]), float(pt[1])) for pt in geometry["coordinates"]]
            for az in active_zones:
                az_geom = json.loads(az["geometry_json"])
                if path_crosses_polygon(coords, az_geom):
                    lvl = az["risk_level"]
                    if lvl == 3:
                        has_high_risk_zone = True
                    crossed_risk_zones.append({
                        "zone_id": az["id"],
                        "name": az["name"],
                        "hazard_type": az["hazard_type"],
                        "risk_level": lvl,
                        "risk_label": RISK_LEVEL_LABELS.get(lvl, "Unknown"),
                    })
    except Exception:
        pass

    warning_text = None
    if has_high_risk_zone:
        warning_text = "WARNING: Route crosses an active Level 3 High-Risk zone! Dispatcher review recommended."
    elif crossed_risk_zones:
        warning_text = "Route passes through an active risk zone. Exercise caution."

    return {
        "geometry": geometry,
        "distance_m": route["distance_m"],
        "duration_s": duration,
        "avoided_blockage_ids": sorted(expected_ids),
        "crossed_risk_zones": crossed_risk_zones,
        "has_high_risk_zone": has_high_risk_zone,
        "risk_warning": warning_text,
        "rerouting_reason": (
            f"Avoided {len(expected_ids)} confirmed blockage(s)."
            if expected_ids
            else "No confirmed blockages were present at calculation time."
        ),
        "uncertain_report_count": uncertain_count,
        "safety_notice": (
            "Route supplied by the configured provider; this system cannot "
            "guarantee current road safety. Unknown and unverified roads remain uncertain."
        ),
    }
