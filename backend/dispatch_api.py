"""API and persistence for allocation recommendations and confirmed dispatches."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Header, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator, model_validator

from resource_optimizer import (
    DEFAULT_DEMANDS,
    GAConfig,
    build_demands,
    evaluate_strategies,
)
from organization_api import (
    get_current_user_optional_with_org,
    get_current_user_with_org,
    log_audit_event,
)


DB_PATH = Path(
    os.environ.get(
        "DISASTER_DATABASE_PATH",
        str(Path(__file__).with_name("disaster.db")),
    )
)
VALID_RESOURCE_TYPES = {
    "Ambulance",
    "Fire Truck",
    "Rescue Team",
    "Medical Team",
    "Relief Supplies",
    "Other",
}
ACTIVE_ASSIGNMENT_STATUSES = ("Confirmed", "In Transit")
ASSIGNMENT_TRANSITIONS = {
    "Confirmed": {"In Transit", "Completed", "Cancelled"},
    "In Transit": {"Completed", "Cancelled"},
    "Completed": set(),
    "Cancelled": set(),
}

router = APIRouter(prefix="/api/dispatch", tags=["resource dispatch"])


def connect_dispatch_db() -> sqlite3.Connection:
    connection = sqlite3.connect(DB_PATH, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


@contextmanager
def dispatch_connection():
    connection = connect_dispatch_db()
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize_dispatch_tables(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS allocation_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            random_seed INTEGER NOT NULL,
            config_json TEXT NOT NULL,
            input_snapshot_json TEXT NOT NULL,
            baseline_result_json TEXT NOT NULL,
            genetic_result_json TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS allocation_recommendations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id INTEGER NOT NULL REFERENCES allocation_runs(id),
            incident_id INTEGER NOT NULL REFERENCES incidents(id),
            resource_id INTEGER NOT NULL REFERENCES resources(id),
            resource_type TEXT NOT NULL,
            quantity INTEGER NOT NULL CHECK (quantity > 0),
            status TEXT NOT NULL DEFAULT 'Recommended'
                CHECK (status IN ('Recommended', 'Confirmed')),
            UNIQUE (run_id, incident_id, resource_id, resource_type)
        );

        CREATE TABLE IF NOT EXISTS dispatch_assignments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            recommendation_id INTEGER NOT NULL UNIQUE
                REFERENCES allocation_recommendations(id),
            run_id INTEGER NOT NULL REFERENCES allocation_runs(id),
            incident_id INTEGER NOT NULL REFERENCES incidents(id),
            resource_id INTEGER NOT NULL REFERENCES resources(id),
            quantity INTEGER NOT NULL CHECK (quantity > 0),
            status TEXT NOT NULL DEFAULT 'Confirmed'
                CHECK (status IN ('Confirmed', 'In Transit', 'Completed', 'Cancelled')),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_dispatch_active_resource
            ON dispatch_assignments(resource_id, status);
        CREATE INDEX IF NOT EXISTS idx_dispatch_incident
            ON dispatch_assignments(incident_id, status);
        CREATE INDEX IF NOT EXISTS idx_allocation_runs_created
            ON allocation_runs(created_at DESC);
        """
    )


class DemandLine(BaseModel):
    resource_type: str
    quantity: int = Field(ge=1, le=10000)

    @field_validator("resource_type")
    @classmethod
    def validate_resource_type(cls, value: str) -> str:
        if value not in VALID_RESOURCE_TYPES:
            raise ValueError("Unsupported resource type.")
        return value


class IncidentDemandOverride(BaseModel):
    incident_id: int = Field(gt=0)
    requirements: list[DemandLine] = Field(min_length=1, max_length=6)

    @model_validator(mode="after")
    def require_unique_resource_types(self) -> IncidentDemandOverride:
        types = [requirement.resource_type for requirement in self.requirements]
        if len(types) != len(set(types)):
            raise ValueError("Each resource type can appear only once per incident.")
        if sum(requirement.quantity for requirement in self.requirements) > 10000:
            raise ValueError("Total demand per incident cannot exceed 10,000 units.")
        return self


class OptimizeRequest(BaseModel):
    random_seed: int = Field(default=42, ge=0, le=2**32 - 1)
    population_size: int = Field(default=40, ge=4, le=100)
    generations: int = Field(default=50, ge=1, le=250)
    mutation_rate: float = Field(default=0.1, ge=0, le=1)
    crossover_rate: float = Field(default=0.8, ge=0, le=1)
    elite_count: int = Field(default=1, ge=1, le=99)
    tournament_size: int = Field(default=3, ge=2, le=100)
    demand_overrides: list[IncidentDemandOverride] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def require_unique_incident_overrides(self) -> OptimizeRequest:
        if self.elite_count >= self.population_size:
            raise ValueError("Elite count must be smaller than population size.")
        if self.tournament_size > self.population_size:
            raise ValueError("Tournament size cannot exceed population size.")
        ids = [override.incident_id for override in self.demand_overrides]
        if len(ids) != len(set(ids)):
            raise ValueError("An incident can have only one demand override.")
        return self


class ConfirmRequest(BaseModel):
    recommendation_ids: list[int] = Field(min_length=1, max_length=500)

    @field_validator("recommendation_ids")
    @classmethod
    def require_distinct_recommendations(cls, value: list[int]) -> list[int]:
        if any(recommendation_id <= 0 for recommendation_id in value):
            raise ValueError("Recommendation IDs must be positive.")
        if len(value) != len(set(value)):
            raise ValueError("Duplicate recommendation IDs cannot be confirmed.")
        return value


class AssignmentStatusRequest(BaseModel):
    status: Literal["Confirmed", "In Transit", "Completed", "Cancelled"]


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _read_recommendations(connection: sqlite3.Connection, run_id: int) -> list[dict]:
    incident_cols = {
        row["name"]
        for row in connection.execute("PRAGMA table_info(incidents)").fetchall()
    }
    has_coords = "latitude" in incident_cols and "longitude" in incident_cols
    coord_cols = (
        ", i.latitude AS incident_latitude, i.longitude AS incident_longitude"
        if has_coords
        else ", NULL AS incident_latitude, NULL AS incident_longitude"
    )

    res_cols = {
        row["name"]
        for row in connection.execute("PRAGMA table_info(resources)").fetchall()
    }
    has_org = "organization_id" in res_cols
    org_cols = (
        ", r.organization_id AS owning_org_id, o.name AS owning_org_name, o.code AS owning_org_code"
        if has_org
        else ", NULL AS owning_org_id, NULL AS owning_org_name, NULL AS owning_org_code"
    )
    org_join = (
        "LEFT JOIN organizations o ON o.id = r.organization_id"
        if has_org
        else ""
    )

    rows = connection.execute(
        f"""
        SELECT ar.id, ar.run_id, ar.incident_id, i.title AS incident_title,
               i.severity, i.location AS incident_location{coord_cols},
               ar.resource_id, r.name AS resource_name, r.location AS resource_location{org_cols},
               ar.resource_type, ar.quantity, ar.status
        FROM allocation_recommendations ar
        JOIN incidents i ON i.id = ar.incident_id
        JOIN resources r ON r.id = ar.resource_id
        {org_join}
        WHERE ar.run_id = ?
        ORDER BY i.id, ar.resource_type, r.id
        """,
        (run_id,),
    ).fetchall()

    try:
        from risk_zones import find_zones_for_point
    except ImportError:
        find_zones_for_point = None

    results = []
    for row in rows:
        item = dict(row)
        item["organization_id"] = item.get("owning_org_id")
        item["is_shared"] = bool(item.get("owning_org_id") and item.get("owning_org_id") != 1)
        lat = item.get("incident_latitude")
        lon = item.get("incident_longitude")
        item["risk_level"] = None
        item["risk_label"] = None
        item["risk_zone_name"] = None
        if lat is not None and lon is not None and find_zones_for_point is not None:
            try:
                zones = find_zones_for_point(lat, lon, active_only=True)
                if zones:
                    item["risk_level"] = zones[0]["risk_level"]
                    item["risk_label"] = zones[0]["risk_label"]
                    item["risk_zone_name"] = zones[0]["name"]
            except Exception:
                pass
        results.append(item)
    return results


@router.post("/optimize")
def optimize_resources(
    request: OptimizeRequest,
    authorization: str | None = Header(default=None),
    current_user: dict[str, Any] | None = None,
) -> dict:
    user = current_user or get_current_user_optional_with_org(authorization)
    user_org_id = user["organization_id"] if user else None
    is_admin = user["role"] == "Administrator" if user else False

    with dispatch_connection() as connection:
        incident_rows = connection.execute(
            """
            SELECT id, title, disaster_type, severity, status, location
            FROM incidents
            WHERE status != 'Resolved'
            ORDER BY id
            """
        ).fetchall()
        incidents = [dict(row) for row in incident_rows]
        invalid_incidents = [
            incident["id"]
            for incident in incidents
            if incident["severity"] not in {"Low", "Medium", "High", "Critical"}
        ]
        if invalid_incidents:
            raise HTTPException(
                status_code=409,
                detail=f"Incidents have unsupported severity values: {invalid_incidents}.",
            )

        overrides = {
            override.incident_id: {
                requirement.resource_type: requirement.quantity
                for requirement in override.requirements
            }
            for override in request.demand_overrides
        }
        unknown_override_ids = sorted(set(overrides) - {item["id"] for item in incidents})
        if unknown_override_ids:
            raise HTTPException(
                status_code=404,
                detail=f"Active incidents not found for demand overrides: {unknown_override_ids}.",
            )

        reserved_rows = connection.execute(
            """
            SELECT resource_id, COALESCE(SUM(quantity), 0) AS reserved
            FROM dispatch_assignments
            WHERE status IN ('Confirmed', 'In Transit')
            GROUP BY resource_id
            """
        ).fetchall()
        reserved = {row["resource_id"]: row["reserved"] for row in reserved_rows}

        # Query resources. If scoped to an organization (non-admin), ONLY include:
        # 1. Resources owned by user's organization
        # 2. Resources approved for this organization via resource_sharing_requests
        res_cols = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(resources)").fetchall()
        }
        has_res_org = "organization_id" in res_cols

        org_select = ", organization_id" if has_res_org else ""
        resource_query = f"""
            SELECT id, name, resource_type, location, quantity, status{org_select}
            FROM resources
            WHERE status = 'Available'
        """
        params: list[Any] = []
        if has_res_org and user_org_id and not is_admin:
            # Check for approved borrowed resources from other orgs if table exists
            has_sharing_table = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='resource_sharing_requests'"
            ).fetchone() is not None

            borrowed_resource_ids = []
            if has_sharing_table:
                borrowed_rows = connection.execute(
                    """
                    SELECT resource_id, approved_quantity, incident_id
                    FROM resource_sharing_requests
                    WHERE requesting_org_id = ? AND status = 'Approved' AND resource_id IS NOT NULL
                    """,
                    (user_org_id,),
                ).fetchall()
                borrowed_resource_ids = [r["resource_id"] for r in borrowed_rows]

            if borrowed_resource_ids:
                placeholders = ",".join("?" for _ in borrowed_resource_ids)
                resource_query += f" AND (organization_id = ? OR id IN ({placeholders}))"
                params = [user_org_id, *borrowed_resource_ids]
            else:
                resource_query += " AND organization_id = ?"
                params = [user_org_id]

        resource_query += " ORDER BY id"
        resource_rows = connection.execute(resource_query, params).fetchall()

        # Map approved borrowed quantities if present
        borrowed_caps = {}
        if has_res_org and user_org_id and not is_admin and has_sharing_table:
            for b in borrowed_rows:
                borrowed_caps[b["resource_id"]] = b["approved_quantity"]

        resources = []
        for row in resource_rows:
            resource = dict(row)
            avail = max(0, resource["quantity"] - reserved.get(resource["id"], 0))
            if resource["id"] in borrowed_caps:
                avail = min(avail, borrowed_caps[resource["id"]])
            resource["quantity"] = avail
            if resource["quantity"]:
                resources.append(resource)

        demands = build_demands(incidents, overrides)
        demand_units = sum(demand.quantity for demand in demands)
        if demand_units > 10000:
            raise HTTPException(
                status_code=422,
                detail="This run exceeds the 10,000-unit demand limit. Supply smaller operator demand overrides.",
            )
        compatible_pairs = sum(
            1
            for demand in demands
            for resource in resources
            if demand.resource_type == resource["resource_type"]
        )
        if compatible_pairs > 10000:
            raise HTTPException(
                status_code=422,
                detail="The allocation scenario has too many compatible demand/resource pairs.",
            )
        estimated_work = (
            compatible_pairs * request.population_size * request.generations
        )
        if estimated_work > 2_000_000:
            raise HTTPException(
                status_code=422,
                detail=(
                    "The requested GA configuration exceeds the 2,000,000 "
                    "candidate-work limit for this scenario."
                ),
            )

        config = GAConfig(
            population_size=request.population_size,
            generations=request.generations,
            mutation_rate=request.mutation_rate,
            random_seed=request.random_seed,
            crossover_rate=request.crossover_rate,
            elite_count=request.elite_count,
            tournament_size=request.tournament_size,
        )
        try:
            comparison = evaluate_strategies(demands, resources, config)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

        created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        input_snapshot = {
            "active_incidents": incidents,
            "available_resources": resources,
            "demand_assumptions": {
                "default_profiles": DEFAULT_DEMANDS,
                "severity_multipliers": {"Low": 1, "Medium": 1, "High": 2, "Critical": 3},
            },
            "demand": [
                {
                    "incident_id": demand.incident_id,
                    "incident_title": demand.incident_title,
                    "severity": demand.severity,
                    "resource_type": demand.resource_type,
                    "quantity": demand.quantity,
                    "basis": demand.basis,
                }
                for demand in demands
            ],
            "travel_costs_used": False,
        }
        cursor = connection.execute(
            """
            INSERT INTO allocation_runs (
                created_at, random_seed, config_json, input_snapshot_json,
                baseline_result_json, genetic_result_json
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                created_at,
                request.random_seed,
                _json(
                    {
                        "population_size": request.population_size,
                        "generations": request.generations,
                        "mutation_rate": request.mutation_rate,
                        "crossover_rate": request.crossover_rate,
                        "elite_count": request.elite_count,
                        "tournament_size": request.tournament_size,
                    }
                ),
                _json(input_snapshot),
                _json(comparison["baseline"]),
                _json(comparison["genetic_algorithm"]["summary"]),
            ),
        )
        run_id = cursor.lastrowid
        for allocation in comparison["genetic_algorithm"]["allocations"]:
            connection.execute(
                """
                INSERT INTO allocation_recommendations (
                    run_id, incident_id, resource_id, resource_type, quantity
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    allocation["incident_id"],
                    allocation["resource_id"],
                    allocation["resource_type"],
                    allocation["quantity"],
                ),
            )

        recommendations = _read_recommendations(connection, run_id)
        return {
            "run_id": run_id,
            "created_at": created_at,
            "configuration": {
                "population_size": request.population_size,
                "generations": request.generations,
                "mutation_rate": request.mutation_rate,
                "random_seed": request.random_seed,
                "crossover_rate": request.crossover_rate,
                "elite_count": request.elite_count,
                "tournament_size": request.tournament_size,
            },
            "demand_basis": "See each demand row; defaults are assumptions, not verified field requirements.",
            "travel_costs_used": False,
            "travel_cost_note": "No validated route or travel-cost data is configured; distances are not inferred from location names.",
            "demand": input_snapshot["demand"],
            "recommendations": recommendations,
            "comparison": {
                "baseline": {
                    **comparison["baseline"]["summary"],
                    "allocations": comparison["baseline"]["allocations"],
                },
                "genetic_algorithm": comparison["genetic_algorithm"]["summary"],
            },
        }


@router.get("/recommendations")
def get_latest_recommendations() -> dict:
    with dispatch_connection() as connection:
        run = connection.execute(
            "SELECT * FROM allocation_runs ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if run is None:
            return {"run": None, "recommendations": []}
        return {
            "run": {
                "id": run["id"],
                "created_at": run["created_at"],
                "random_seed": run["random_seed"],
                "configuration": json.loads(run["config_json"]),
                "input_snapshot": json.loads(run["input_snapshot_json"]),
                "baseline": json.loads(run["baseline_result_json"]),
                "genetic_algorithm": json.loads(run["genetic_result_json"]),
            },
            "recommendations": _read_recommendations(connection, run["id"]),
        }


@router.get("/runs/latest")
def get_latest_run() -> dict:
    with dispatch_connection() as connection:
        run = connection.execute(
            "SELECT * FROM allocation_runs ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if run is None:
            raise HTTPException(
                status_code=404,
                detail="No allocation run has been executed yet.",
            )
        return {
            "id": run["id"],
            "created_at": run["created_at"],
            "random_seed": run["random_seed"],
            "configuration": json.loads(run["config_json"]),
            "input_snapshot": json.loads(run["input_snapshot_json"]),
            "baseline": json.loads(run["baseline_result_json"]),
            "genetic_algorithm": json.loads(run["genetic_result_json"]),
        }


@router.post("/confirm", status_code=201)
def confirm_recommendations(
    request: ConfirmRequest,
    authorization: str | None = Header(default=None),
    current_user: dict[str, Any] | None = None,
) -> dict:
    user = current_user or get_current_user_optional_with_org(authorization)
    if user and user.get("role") in ("Volunteer", "Community Coordinator"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Volunteers and Community Coordinators are not authorized to confirm official dispatches.",
        )
    user_org_id = user["organization_id"] if user else 1
    is_admin = user["role"] in ("Administrator", "Platform Administrator") if user else False

    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    confirmed = []
    with dispatch_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        for recommendation_id in request.recommendation_ids:
            recommendation = connection.execute(
                "SELECT * FROM allocation_recommendations WHERE id = ?",
                (recommendation_id,),
            ).fetchone()
            if recommendation is None:
                raise HTTPException(
                    status_code=404,
                    detail=f"Recommendation {recommendation_id} was not found.",
                )
            if recommendation["status"] != "Recommended":
                raise HTTPException(
                    status_code=409,
                    detail=f"Recommendation {recommendation_id} has already been confirmed.",
                )
            incident = connection.execute(
                "SELECT status FROM incidents WHERE id = ?",
                (recommendation["incident_id"],),
            ).fetchone()
            if incident is None:
                raise HTTPException(status_code=404, detail="The recommended incident no longer exists.")
            if incident["status"] == "Resolved":
                raise HTTPException(
                    status_code=409,
                    detail=f"Incident {recommendation['incident_id']} is resolved and cannot receive dispatches.",
                )
            res_cols = {row["name"] for row in connection.execute("PRAGMA table_info(resources)").fetchall()}
            has_res_org = "organization_id" in res_cols

            resource_select = "id, name, resource_type, quantity, status, organization_id" if has_res_org else "id, name, resource_type, quantity, status"
            resource = connection.execute(
                f"""
                SELECT {resource_select}
                FROM resources WHERE id = ?
                """,
                (recommendation["resource_id"],),
            ).fetchone()
            if resource is None:
                raise HTTPException(status_code=404, detail="The recommended resource no longer exists.")

            owning_org_id = resource["organization_id"] if has_res_org and resource["organization_id"] else 1
            requesting_org_id = user_org_id
            sharing_request_id = None

            # Check if owning organization is suspended
            has_orgs_table = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='organizations'"
            ).fetchone() is not None
            if has_orgs_table and owning_org_id:
                owning_org_status = connection.execute(
                    "SELECT status FROM organizations WHERE id = ?", (owning_org_id,)
                ).fetchone()
                if owning_org_status and owning_org_status["status"] == "Suspended":
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail=f"Resource '{resource['name']}' belongs to a suspended organization and cannot be dispatched.",
                    )

            # Organization authorization validation if tables support it
            has_sharing_table = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='resource_sharing_requests'"
            ).fetchone() is not None

            if has_res_org and has_sharing_table and not is_admin and owning_org_id != user_org_id:
                # Must have an Approved resource_sharing_request for this resource & incident
                sharing_req = connection.execute(
                    """
                    SELECT id, approved_quantity, status
                    FROM resource_sharing_requests
                    WHERE requesting_org_id = ? AND owning_org_id = ?
                      AND incident_id = ? AND resource_id = ? AND status = 'Approved'
                    """,
                    (user_org_id, owning_org_id, recommendation["incident_id"], resource["id"]),
                ).fetchone()

                if not sharing_req:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail=(
                            f"Unauthorized: Resource '{resource['name']}' belongs to organization {owning_org_id}. "
                            "You must submit and obtain approval for a cross-team assistance request before dispatching."
                        ),
                    )

                if recommendation["quantity"] > sharing_req["approved_quantity"]:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=(
                            f"Dispatch quantity ({recommendation['quantity']}) exceeds approved shared quantity "
                            f"({sharing_req['approved_quantity']})."
                        ),
                    )

                sharing_request_id = sharing_req["id"]

            if resource["status"] != "Available":
                raise HTTPException(
                    status_code=409,
                    detail=f"Resource {resource['id']} is no longer available.",
                )
            if resource["resource_type"] != recommendation["resource_type"]:
                raise HTTPException(
                    status_code=409,
                    detail=f"Resource {resource['id']} is no longer compatible with the recommendation.",
                )
            reserved = connection.execute(
                """
                SELECT COALESCE(SUM(quantity), 0)
                FROM dispatch_assignments
                WHERE resource_id = ? AND status IN ('Confirmed', 'In Transit')
                """,
                (resource["id"],),
            ).fetchone()[0]
            remaining = resource["quantity"] - reserved
            if recommendation["quantity"] > remaining:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        f"Insufficient remaining quantity for {resource['name']}: "
                        f"{max(remaining, 0)} available, {recommendation['quantity']} recommended. "
                        "Run optimization again."
                    ),
                )

            assign_cols = {row["name"] for row in connection.execute("PRAGMA table_info(dispatch_assignments)").fetchall()}
            if "owning_org_id" in assign_cols:
                cursor = connection.execute(
                    """
                    INSERT INTO dispatch_assignments (
                        recommendation_id, run_id, incident_id, resource_id, quantity,
                        status, created_at, updated_at, owning_org_id, requesting_org_id, sharing_request_id
                    ) VALUES (?, ?, ?, ?, ?, 'Confirmed', ?, ?, ?, ?, ?)
                    """,
                    (
                        recommendation["id"],
                        recommendation["run_id"],
                        recommendation["incident_id"],
                        recommendation["resource_id"],
                        recommendation["quantity"],
                        created_at,
                        created_at,
                        owning_org_id,
                        requesting_org_id,
                        sharing_request_id,
                    ),
                )
            else:
                cursor = connection.execute(
                    """
                    INSERT INTO dispatch_assignments (
                        recommendation_id, run_id, incident_id, resource_id, quantity,
                        status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, 'Confirmed', ?, ?)
                    """,
                    (
                        recommendation["id"],
                        recommendation["run_id"],
                        recommendation["incident_id"],
                        recommendation["resource_id"],
                        recommendation["quantity"],
                        created_at,
                        created_at,
                    ),
                )
            assignment_id = cursor.lastrowid
            connection.execute(
                "UPDATE allocation_recommendations SET status = 'Confirmed' WHERE id = ?",
                (recommendation["id"],),
            )

            # If this assignment fulfilled an approved sharing request, update request status
            if sharing_request_id:
                connection.execute(
                    "UPDATE resource_sharing_requests SET status = 'Fulfilled', updated_at = ? WHERE id = ?",
                    (created_at, sharing_request_id),
                )

            log_audit_event(
                connection,
                action="CONFIRM_DISPATCH_ASSIGNMENT",
                entity_type="dispatch_assignments",
                entity_id=assignment_id,
                actor=user,
                outcome="SUCCESS",
                target_org_id=owning_org_id,
                details={
                    "recommendation_id": recommendation["id"],
                    "incident_id": recommendation["incident_id"],
                    "resource_id": resource["id"],
                    "quantity": recommendation["quantity"],
                    "sharing_request_id": sharing_request_id,
                },
            )

            confirmed.append(
                {
                    "id": assignment_id,
                    "recommendation_id": recommendation["id"],
                    "incident_id": recommendation["incident_id"],
                    "resource_id": resource["id"],
                    "resource_name": resource["name"],
                    "quantity": recommendation["quantity"],
                    "status": "Confirmed",
                    "owning_org_id": owning_org_id,
                    "requesting_org_id": requesting_org_id,
                    "sharing_request_id": sharing_request_id,
                    "created_at": created_at,
                }
            )
        return {"confirmed_count": len(confirmed), "assignments": confirmed}


@router.get("/assignments")
def get_assignments(
    authorization: str | None = Header(default=None),
) -> list[dict]:
    with dispatch_connection() as connection:
        incident_cols = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(incidents)").fetchall()
        }
        has_coords = "latitude" in incident_cols and "longitude" in incident_cols
        coord_cols = (
            ", i.latitude AS incident_latitude, i.longitude AS incident_longitude"
            if has_coords
            else ", NULL AS incident_latitude, NULL AS incident_longitude"
        )

        org_tables = {
            row["name"]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        has_orgs = "organizations" in org_tables
        assignment_cols = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(dispatch_assignments)").fetchall()
        }
        has_org_cols = "owning_org_id" in assignment_cols and has_orgs

        if has_org_cols:
            rows = connection.execute(
                f"""
                SELECT a.id, a.recommendation_id, a.run_id, a.incident_id,
                       i.title AS incident_title, i.location AS incident_location{coord_cols},
                       a.resource_id, r.name AS resource_name, r.resource_type,
                       r.location AS resource_location, a.quantity, a.status,
                       a.created_at, a.updated_at,
                       a.owning_org_id, a.requesting_org_id, a.sharing_request_id,
                       oo.name AS owning_org_name, oo.code AS owning_org_code,
                       ro.name AS requesting_org_name, ro.code AS requesting_org_code
                FROM dispatch_assignments a
                JOIN incidents i ON i.id = a.incident_id
                JOIN resources r ON r.id = a.resource_id
                LEFT JOIN organizations oo ON oo.id = a.owning_org_id
                LEFT JOIN organizations ro ON ro.id = a.requesting_org_id
                ORDER BY a.id DESC
                """
            ).fetchall()
        else:
            rows = connection.execute(
                f"""
                SELECT a.id, a.recommendation_id, a.run_id, a.incident_id,
                       i.title AS incident_title, i.location AS incident_location{coord_cols},
                       a.resource_id, r.name AS resource_name, r.resource_type,
                       r.location AS resource_location, a.quantity, a.status,
                       a.created_at, a.updated_at
                FROM dispatch_assignments a
                JOIN incidents i ON i.id = a.incident_id
                JOIN resources r ON r.id = a.resource_id
                ORDER BY a.id DESC
                """
            ).fetchall()

        try:
            from risk_zones import find_zones_for_point
        except ImportError:
            find_zones_for_point = None

        results = []
        for row in rows:
            item = dict(row)
            lat = item.get("incident_latitude")
            lon = item.get("incident_longitude")
            item["risk_level"] = None
            item["risk_label"] = None
            item["risk_zone_name"] = None
            if lat is not None and lon is not None and find_zones_for_point is not None:
                try:
                    zones = find_zones_for_point(lat, lon, active_only=True)
                    if zones:
                        item["risk_level"] = zones[0]["risk_level"]
                        item["risk_label"] = zones[0]["risk_label"]
                        item["risk_zone_name"] = zones[0]["name"]
                except Exception:
                    pass
            results.append(item)
        return results


@router.patch("/assignments/{assignment_id}/status")
def update_assignment_status(
    assignment_id: int,
    request: AssignmentStatusRequest,
    authorization: str | None = Header(default=None),
    current_user: dict[str, Any] | None = None,
) -> dict:
    user = current_user or get_current_user_optional_with_org(authorization)
    updated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with dispatch_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        assignment = connection.execute(
            "SELECT * FROM dispatch_assignments WHERE id = ?",
            (assignment_id,),
        ).fetchone()
        if assignment is None:
            raise HTTPException(status_code=404, detail="Dispatch assignment not found.")
        current = assignment["status"]
        if request.status != current and request.status not in ASSIGNMENT_TRANSITIONS[current]:
            raise HTTPException(
                status_code=409,
                detail=f"Assignment cannot transition from {current} to {request.status}.",
            )

        # Authorization check: only owning or requesting organization or Administrator can update
        if user and user["role"] != "Administrator":
            user_org = user["organization_id"]
            if assignment["requesting_org_id"] and assignment["requesting_org_id"] != user_org:
                if assignment["owning_org_id"] != user_org:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="You are not authorized to update dispatches for this organization.",
                    )

        connection.execute(
            "UPDATE dispatch_assignments SET status = ?, updated_at = ? WHERE id = ?",
            (request.status, updated_at, assignment_id),
        )

        # Lifecycle tracking for cross-team assistance:
        # If assignment is Completed or Cancelled and belongs to a sharing request, check if all assignments completed
        assignment_keys = assignment.keys() if hasattr(assignment, "keys") else []
        sharing_req_id = assignment["sharing_request_id"] if "sharing_request_id" in assignment_keys else None
        if sharing_req_id and request.status in {"Completed", "Cancelled"}:
            active_left = connection.execute(
                """
                SELECT COUNT(*) FROM dispatch_assignments
                WHERE sharing_request_id = ? AND status IN ('Confirmed', 'In Transit')
                """,
                (sharing_req_id,),
            ).fetchone()[0]
            if active_left == 0:
                final_req_status = "Completed" if request.status == "Completed" else "Cancelled"
                connection.execute(
                    "UPDATE resource_sharing_requests SET status = ?, updated_at = ? WHERE id = ?",
                    (final_req_status, updated_at, sharing_req_id),
                )

        target_org = assignment["owning_org_id"] if "owning_org_id" in assignment_keys else None
        log_audit_event(
            connection,
            action="UPDATE_ASSIGNMENT_STATUS",
            entity_type="dispatch_assignments",
            entity_id=assignment_id,
            actor=user,
            outcome="SUCCESS",
            target_org_id=target_org,
            details={
                "previous_status": current,
                "new_status": request.status,
                "sharing_request_id": sharing_req_id,
            },
        )

        org_tables = {
            row["name"]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        has_orgs = "organizations" in org_tables
        has_org_cols = "owning_org_id" in assignment_keys and has_orgs

        if has_org_cols:
            result = connection.execute(
                """
                SELECT a.id, a.recommendation_id, a.run_id, a.incident_id,
                       i.title AS incident_title, a.resource_id,
                       r.name AS resource_name, r.resource_type, a.quantity,
                       a.status, a.created_at, a.updated_at,
                       a.owning_org_id, a.requesting_org_id, a.sharing_request_id,
                       oo.name AS owning_org_name, ro.name AS requesting_org_name
                FROM dispatch_assignments a
                JOIN incidents i ON i.id = a.incident_id
                JOIN resources r ON r.id = a.resource_id
                LEFT JOIN organizations oo ON oo.id = a.owning_org_id
                LEFT JOIN organizations ro ON ro.id = a.requesting_org_id
                WHERE a.id = ?
                """,
                (assignment_id,),
            ).fetchone()
        else:
            result = connection.execute(
                """
                SELECT a.id, a.recommendation_id, a.run_id, a.incident_id,
                       i.title AS incident_title, a.resource_id,
                       r.name AS resource_name, r.resource_type, a.quantity,
                       a.status, a.created_at, a.updated_at
                FROM dispatch_assignments a
                JOIN incidents i ON i.id = a.incident_id
                JOIN resources r ON r.id = a.resource_id
                WHERE a.id = ?
                """,
                (assignment_id,),
            ).fetchone()
        return dict(result)
