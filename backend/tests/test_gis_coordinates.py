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


class GisCoordinateTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temporary.name) / "gis-test.db"
        self.original_database_path = main.DB_PATH
        main.DB_PATH = self.database_path
        connection = sqlite3.connect(self.database_path)
        try:
            connection.row_factory = sqlite3.Row
            connection.executescript(
                """
                CREATE TABLE incidents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    disaster_type TEXT NOT NULL,
                    location TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    description TEXT DEFAULT '',
                    status TEXT DEFAULT 'Reported',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE resources (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    resource_type TEXT NOT NULL,
                    location TEXT NOT NULL,
                    quantity INTEGER NOT NULL DEFAULT 1,
                    status TEXT NOT NULL DEFAULT 'Available'
                );
                INSERT INTO incidents
                    (title, disaster_type, location, severity, description, status, created_at)
                VALUES ('Existing flood', 'Flood', 'Chennai', 'High', '', 'Reported', '2026-01-01');
                INSERT INTO resources
                    (name, resource_type, location, quantity, status)
                VALUES ('Existing ambulance', 'Ambulance', 'Chennai', 2, 'Available');
                """
            )
            main.initialize_database(connection)
            connection.commit()
        finally:
            connection.close()

    def tearDown(self):
        main.DB_PATH = self.original_database_path
        self.temporary.cleanup()

    def test_startup_migration_adds_nullable_coordinates_and_preserves_rows(self):
        incidents = main.list_incidents()
        resources = main.list_resources()
        self.assertEqual(len(incidents), 1)
        self.assertEqual(incidents[0]["title"], "Existing flood")
        self.assertIsNone(incidents[0]["latitude"])
        self.assertIsNone(incidents[0]["longitude"])
        self.assertEqual(len(resources), 1)
        self.assertEqual(resources[0]["name"], "Existing ambulance")
        self.assertIsNone(resources[0]["latitude"])
        self.assertIsNone(resources[0]["longitude"])

    def test_coordinates_can_be_added_to_existing_incident_and_resource(self):
        incident = main.update_incident_coordinates(
            1, main.CoordinateUpdate(latitude=13.0827, longitude=80.2707)
        )
        resource = main.update_resource_coordinates(
            1, main.CoordinateUpdate(latitude=9.9252, longitude=78.1198)
        )
        self.assertEqual((incident["latitude"], incident["longitude"]), (13.0827, 80.2707))
        self.assertEqual((resource["latitude"], resource["longitude"]), (9.9252, 78.1198))

    def test_new_records_accept_optional_coordinates(self):
        incident = main.create_incident(
            main.IncidentCreate(
                title="Mapped fire",
                disaster_type="Fire",
                location="Madurai",
                severity="Medium",
                latitude=9.9252,
                longitude=78.1198,
            )
        )
        resource = main.create_resource(
            main.ResourceCreate(
                name="Mapped rescue team",
                resource_type="Rescue Team",
                location="Coimbatore",
                quantity=3,
                latitude=11.0168,
                longitude=76.9558,
            )
        )
        self.assertEqual(incident["latitude"], 9.9252)
        self.assertEqual(resource["longitude"], 76.9558)

    def test_invalid_partial_out_of_range_and_outside_tamil_nadu_coordinates_fail(self):
        valid_incident = {
            "title": "Flood report",
            "disaster_type": "Flood",
            "location": "Chennai",
            "severity": "High",
        }
        with self.assertRaises(ValidationError):
            main.IncidentCreate(**valid_incident, latitude=13.08)
        with self.assertRaises(ValidationError):
            main.CoordinateUpdate(latitude=91, longitude=80)
        with self.assertRaises(ValidationError):
            main.CoordinateUpdate(latitude=13.08, longitude=90)
        with self.assertRaises(ValidationError):
            main.CoordinateUpdate(latitude=13.08, longitude=75.0)

    def test_missing_records_return_not_found(self):
        with self.assertRaises(HTTPException) as incident_missing:
            main.update_incident_coordinates(
                999, main.CoordinateUpdate(latitude=13.08, longitude=80.27)
            )
        with self.assertRaises(HTTPException) as resource_missing:
            main.update_resource_coordinates(
                999, main.CoordinateUpdate(latitude=13.08, longitude=80.27)
            )
        self.assertEqual(incident_missing.exception.status_code, 404)
        self.assertEqual(resource_missing.exception.status_code, 404)

    def test_incident_creation_idempotency_prevents_duplicates(self):
        key = "offline-client-uuid-12345"
        payload = main.IncidentCreate(
            title="Idempotent flood report",
            disaster_type="Flood",
            location="Madurai Central",
            severity="High",
            description="Bridge overflowing",
            client_idempotency_key=key,
        )
        created1 = main.create_incident(payload)
        self.assertGreater(created1["id"], 0)
        self.assertEqual(created1["title"], "Idempotent flood report")

        # Second submission with identical key returns existing record without duplicate insertion
        created2 = main.create_incident(payload)
        self.assertEqual(created1["id"], created2["id"])

        with main.get_db() as conn:
            matching = conn.execute(
                "SELECT COUNT(*) FROM incidents WHERE client_idempotency_key = ?",
                (key,)
            ).fetchone()[0]
            self.assertEqual(matching, 1)

