"""Stage 7 Integration Tests: Critical incident-to-dispatch workflow and DB persistence across restarts."""

from __future__ import annotations

import gc
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

import main
import dispatch_api
import road_blockage
import risk_zones


class Stage7CriticalWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_stage7.db"
        self.original_main_db = main.DB_PATH
        self.original_dispatch_db = dispatch_api.DB_PATH
        self.original_road_db = road_blockage.DB_PATH
        self.original_risk_db = risk_zones.DB_PATH

        self.env_patch = patch.dict(
            os.environ,
            {
                "DISASTER_DATABASE_PATH": str(self.db_path),
                "BLOCKAGE_OPERATOR_TOKEN": "stage7-secret-token",
            },
            clear=False,
        )
        self.env_patch.start()
        main.DB_PATH = self.db_path
        dispatch_api.DB_PATH = self.db_path
        road_blockage.DB_PATH = self.db_path
        risk_zones.DB_PATH = self.db_path

        # Initialize schema
        with main.get_db() as conn:
            main.initialize_database(conn)

    def tearDown(self):
        self.env_patch.stop()
        main.DB_PATH = self.original_main_db
        dispatch_api.DB_PATH = self.original_dispatch_db
        road_blockage.DB_PATH = self.original_road_db
        risk_zones.DB_PATH = self.original_risk_db

        # Force garbage collection to close any SQLite handles on Windows
        gc.collect()
        try:
            self.temp_dir.cleanup()
        except PermissionError:
            pass

    def test_critical_incident_to_dispatch_end_to_end_workflow(self):
        # 1. Register an incident in Chennai
        inc_data = main.IncidentCreate(
            title="Chennai Basin Bridge flash flooding",
            disaster_type="Flood",
            location="Basin Bridge, Chennai",
            severity="Critical",
            description="Rising floodwaters threatening residential communities.",
            latitude=13.0982,
            longitude=80.2745,
        )
        created_incident = main.create_incident(inc_data)
        self.assertGreater(created_incident["id"], 0)
        incident_id = created_incident["id"]

        # 2. Add an available resource
        res_data = main.ResourceCreate(
            name="Chennai SDRF Boat Unit 01",
            resource_type="Rescue Team",
            location="Chennai Central Depot",
            quantity=5,
            latitude=13.0827,
            longitude=80.2707,
        )
        created_resource = main.create_resource(res_data)
        self.assertGreater(created_resource["id"], 0)
        resource_id = created_resource["id"]

        # Check resource inventory shows 5 available
        list_res = main.list_resources()
        found = [r for r in list_res if r["id"] == resource_id][0]
        self.assertEqual(found["available_quantity"], 5)
        self.assertEqual(found["allocated_quantity"], 0)

        # 3. Create a Level 3 High-Risk zone covering the incident area
        poly_geojson = {
            "type": "Polygon",
            "coordinates": [
                [
                    [80.2600, 13.0800],
                    [80.2900, 13.0800],
                    [80.2900, 13.1100],
                    [80.2600, 13.1100],
                    [80.2600, 13.0800],
                ]
            ],
        }
        zone_data = risk_zones.RiskZoneCreate(
            name="North Chennai Flood Hazard Zone",
            hazard_type="Flood",
            risk_level=3,
            description="Severely low-lying flood evacuation zone",
            evidence_source="District Disaster Management Authority",
            geometry=poly_geojson,
        )
        created_zone = risk_zones.create_risk_zone(zone_data, "Bearer stage7-secret-token")
        self.assertGreater(created_zone["id"], 0)

        # 4. Run GA Optimization with operator override
        opt_req = dispatch_api.OptimizeRequest(
            random_seed=42,
            population_size=20,
            generations=10,
            demand_overrides=[
                dispatch_api.IncidentDemandOverride(
                    incident_id=incident_id,
                    requirements=[
                        dispatch_api.DemandLine(resource_type="Rescue Team", quantity=3)
                    ],
                )
            ],
        )
        opt_result = dispatch_api.optimize_resources(opt_req)
        recs = opt_result["recommendations"]
        self.assertTrue(len(recs) >= 1)
        rec = recs[0]
        rec_id = rec["id"]
        self.assertEqual(rec["quantity"], 3)
        self.assertEqual(rec["risk_level"], 3)  # Verified enriched with Level 3 High-Risk zone

        # 5. Confirm dispatch recommendations
        confirm_req = dispatch_api.ConfirmRequest(recommendation_ids=[rec_id])
        confirm_result = dispatch_api.confirm_recommendations(confirm_req)
        self.assertEqual(confirm_result["confirmed_count"], 1)
        assignment = confirm_result["assignments"][0]
        self.assertEqual(assignment["status"], "Confirmed")
        assignment_id = assignment["id"]

        # 6. Verify inventory is reserved: 3 allocated, 2 available
        list_res2 = main.list_resources()
        found2 = [r for r in list_res2 if r["id"] == resource_id][0]
        self.assertEqual(found2["allocated_quantity"], 3)
        self.assertEqual(found2["available_quantity"], 2)

        # 7. Prevent duplicate confirmation of the same recommendation
        with self.assertRaises(HTTPException) as duplicate_ctx:
            dispatch_api.confirm_recommendations(confirm_req)
        self.assertEqual(duplicate_ctx.exception.status_code, 409)

        # 8. Transition assignment to In Transit then Completed
        transit_result = dispatch_api.update_assignment_status(
            assignment_id,
            dispatch_api.AssignmentStatusRequest(status="In Transit"),
        )
        self.assertEqual(transit_result["status"], "In Transit")

        # Capacity is still reserved while In Transit
        list_res3 = main.list_resources()
        found3 = [r for r in list_res3 if r["id"] == resource_id][0]
        self.assertEqual(found3["allocated_quantity"], 3)
        self.assertEqual(found3["available_quantity"], 2)

        # Complete assignment -> releases reserved capacity
        complete_result = dispatch_api.update_assignment_status(
            assignment_id,
            dispatch_api.AssignmentStatusRequest(status="Completed"),
        )
        self.assertEqual(complete_result["status"], "Completed")

        # Verify dashboard statistics reflect available resources
        stats = main.dashboard()
        self.assertEqual(stats["total_incidents"], 1)
        self.assertEqual(stats["resources_available"], 5)

        list_res4 = main.list_resources()
        found4 = [r for r in list_res4 if r["id"] == resource_id][0]
        self.assertEqual(found4["allocated_quantity"], 0)
        self.assertEqual(found4["available_quantity"], 5)

    def test_database_persistence_across_backend_restarts(self):
        # Insert incident and verify it persists after re-pointing DB connection
        inc_data = main.IncidentCreate(
            title="Persistent Madurai Incident",
            disaster_type="Accident",
            location="Madurai Ring Road",
            severity="Medium",
            latitude=9.9252,
            longitude=78.1198,
        )
        created = main.create_incident(inc_data)
        inc_id = created["id"]

        # Simulate backend restart by creating a new database connection
        restart_conn = sqlite3.connect(self.db_path)
        try:
            restart_conn.row_factory = sqlite3.Row
            main.initialize_database(restart_conn)
            row = restart_conn.execute("SELECT * FROM incidents WHERE id = ?", (inc_id,)).fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(row["title"], "Persistent Madurai Incident")
            self.assertEqual(row["latitude"], 9.9252)
            self.assertEqual(row["longitude"], 78.1198)
        finally:
            restart_conn.close()


if __name__ == "__main__":
    unittest.main()
