import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi import HTTPException
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

import main
import risk_zones


class RiskZoneTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temporary.name) / "risk-test.db"
        self.original_main_db = main.DB_PATH
        self.original_risk_db = risk_zones.DB_PATH
        main.DB_PATH = self.database_path
        risk_zones.DB_PATH = self.database_path

        conn = sqlite3.connect(self.database_path)
        try:
            conn.row_factory = sqlite3.Row
            main.initialize_database(conn)
            conn.commit()
        finally:
            conn.close()

        # Set operator token for tests
        self.operator_token = "test-risk-operator-token"
        risk_zones.os.environ["BLOCKAGE_OPERATOR_TOKEN"] = self.operator_token
        self.auth_header = f"Bearer {self.operator_token}"

    def tearDown(self):
        main.DB_PATH = self.original_main_db
        risk_zones.DB_PATH = self.original_risk_db
        self.temporary.cleanup()

    @property
    def valid_polygon(self):
        # Encloses Chennai area (~13.08, 80.27) within TN bounds
        return {
            "type": "Polygon",
            "coordinates": [
                [
                    [80.15, 13.00],
                    [80.30, 13.00],
                    [80.30, 13.15],
                    [80.15, 13.15],
                    [80.15, 13.00],
                ]
            ],
        }

    def test_valid_risk_zone_creation_and_audit(self):
        payload = risk_zones.RiskZoneCreate(
            name="Adyar River Flood Plain",
            hazard_type="Flood",
            risk_level=3,
            description="Zone prone to flash flooding during intense monsoon spells.",
            evidence_source="CWC Gauge Sensor #43 & Historic Inundation 2023",
            assessment_notes="Verified by District Disaster Response Team.",
            geometry=self.valid_polygon,
            actor="Lead Dispatcher",
        )
        created = risk_zones.create_risk_zone(payload, authorization=self.auth_header)
        self.assertIn("id", created)
        self.assertEqual(created["name"], "Adyar River Flood Plain")
        self.assertEqual(created["risk_level"], 3)
        self.assertEqual(created["status"], "Active")

        # Check retrieval and audit
        retrieved = risk_zones.get_risk_zone(created["id"])
        self.assertEqual(retrieved["id"], created["id"])
        self.assertEqual(len(retrieved["audit_history"]), 1)
        self.assertEqual(retrieved["audit_history"][0]["to_level"], 3)
        self.assertEqual(retrieved["audit_history"][0]["changed_by"], "Lead Dispatcher")

    def test_invalid_geojson_and_coordinates_rejected(self):
        # 1. Unclosed ring
        bad_ring = {
            "type": "Polygon",
            "coordinates": [
                [[80.15, 13.00], [80.30, 13.00], [80.30, 13.15], [80.15, 13.15]]
            ],
        }
        with self.assertRaises(ValidationError):
            risk_zones.RiskZoneCreate(
                name="Bad Ring",
                hazard_type="Flood",
                risk_level=2,
                evidence_source="Test",
                geometry=bad_ring,
            )

        # 2. Coordinates outside Tamil Nadu
        outside_tn = {
            "type": "Polygon",
            "coordinates": [
                [[70.00, 25.00], [71.00, 25.00], [71.00, 26.00], [70.00, 26.00], [70.00, 25.00]]
            ],
        }
        with self.assertRaises(ValidationError):
            risk_zones.RiskZoneCreate(
                name="Outside TN",
                hazard_type="Flood",
                risk_level=2,
                evidence_source="Test",
                geometry=outside_tn,
            )

        # 3. Invalid risk level (e.g., 4 or 0)
        with self.assertRaises(ValidationError):
            risk_zones.RiskZoneCreate(
                name="Bad Level",
                hazard_type="Flood",
                risk_level=4,
                evidence_source="Test",
                geometry=self.valid_polygon,
            )

    def test_update_and_deactivate_zone(self):
        payload = risk_zones.RiskZoneCreate(
            name="Madurai Basin",
            hazard_type="Landslide",
            risk_level=2,
            evidence_source="State Geological Survey",
            geometry=self.valid_polygon,
        )
        created = risk_zones.create_risk_zone(payload, authorization=self.auth_header)
        zone_id = created["id"]

        # Reassess level to 1
        update_payload = risk_zones.RiskZoneUpdate(
            risk_level=1,
            assessment_notes="Waters receded, hazard subsided.",
            actor="Field Inspector",
            note="Reduced after field confirmation.",
        )
        updated = risk_zones.update_risk_zone(zone_id, update_payload, authorization=self.auth_header)
        self.assertEqual(updated["risk_level"], 1)

        # Deactivate
        deact_payload = risk_zones.RiskZoneStatusChange(
            status="Deactivated",
            actor="Admin",
            note="Event concluded.",
        )
        deactivated = risk_zones.deactivate_risk_zone(zone_id, deact_payload, authorization=self.auth_header)
        self.assertEqual(deactivated["status"], "Deactivated")

        # Verify audit history
        full = risk_zones.get_risk_zone(zone_id)
        self.assertEqual(len(full["audit_history"]), 3)

    def test_detect_incident_in_risk_zone(self):
        # Create Level 3 zone in Chennai ([80.15, 13.00] to [80.30, 13.15])
        payload = risk_zones.RiskZoneCreate(
            name="Chennai Central Zone",
            hazard_type="Flood",
            risk_level=3,
            evidence_source="Sensor",
            geometry=self.valid_polygon,
        )
        risk_zones.create_risk_zone(payload, authorization=self.auth_header)

        # Point inside Chennai zone
        in_zones = risk_zones.find_zones_for_point(13.08, 80.20, active_only=True)
        self.assertEqual(len(in_zones), 1)
        self.assertEqual(in_zones[0]["risk_level"], 3)
        self.assertEqual(in_zones[0]["risk_label"], "High Risk")

        # Point outside Chennai zone (e.g. Coimbatore at 11.01, 76.96)
        out_zones = risk_zones.find_zones_for_point(11.01, 76.96, active_only=True)
        self.assertEqual(len(out_zones), 0)

        # Assess point endpoint
        assessment = risk_zones.assess_point_risk(latitude=13.08, longitude=80.20)
        self.assertEqual(assessment["highest_risk_level"], 3)
        self.assertEqual(assessment["highest_risk_label"], "High Risk")

    def test_incident_api_enriched_with_risk_zone(self):
        # Create active zone
        payload = risk_zones.RiskZoneCreate(
            name="Velachery Flooding Basin",
            hazard_type="Flood",
            risk_level=3,
            evidence_source="IMD Alert",
            geometry=self.valid_polygon,
        )
        risk_zones.create_risk_zone(payload, authorization=self.auth_header)

        # Create incident inside the polygon (13.08, 80.20)
        inc_data = main.IncidentCreate(
            title="Inundated Hospital Access",
            disaster_type="Flood",
            location="Velachery, Chennai",
            severity="Critical",
            latitude=13.08,
            longitude=80.20,
        )
        created_inc = main.create_incident(inc_data)

        # List incidents through API
        incidents = main.list_incidents()
        match = next((i for i in incidents if i["id"] == created_inc["id"]), None)
        self.assertIsNotNone(match)
        self.assertEqual(match["risk_level"], 3)
        self.assertEqual(match["risk_label"], "High Risk")
        self.assertEqual(match["risk_zone_name"], "Velachery Flooding Basin")

    def test_route_crosses_risk_zone_warning(self):
        # Create Level 3 zone in Chennai
        payload = risk_zones.RiskZoneCreate(
            name="Chennai Red Zone",
            hazard_type="Flood",
            risk_level=3,
            evidence_source="CWC",
            geometry=self.valid_polygon,
        )
        risk_zones.create_risk_zone(payload, authorization=self.auth_header)

        # Route passing through Chennai
        crossing_route = json.dumps([
            [80.10, 13.05],
            [80.35, 13.05],
        ])
        route_eval = risk_zones.assess_route_risk(geometry_json=crossing_route)
        self.assertTrue(route_eval["crosses_risk_zones"])
        self.assertTrue(route_eval["has_high_risk_zone"])
        self.assertIn("WARNING", route_eval["warning"])

        # Non-crossing route (far away, e.g. Madurai)
        safe_route = json.dumps([
            [78.10, 9.90],
            [78.15, 9.95],
        ])
        safe_eval = risk_zones.assess_route_risk(geometry_json=safe_route)
        self.assertFalse(safe_eval["crosses_risk_zones"])
        self.assertFalse(safe_eval["has_high_risk_zone"])

    def test_geojson_export_endpoint(self):
        payload = risk_zones.RiskZoneCreate(
            name="Zone 1",
            hazard_type="Fire",
            risk_level=1,
            evidence_source="Field",
            geometry=self.valid_polygon,
        )
        risk_zones.create_risk_zone(payload, authorization=self.auth_header)
        fc = risk_zones.get_risk_zones_geojson()
        self.assertEqual(fc["type"], "FeatureCollection")
        self.assertEqual(len(fc["features"]), 1)
        self.assertEqual(fc["features"][0]["properties"]["risk_level"], 1)


if __name__ == "__main__":
    unittest.main()
