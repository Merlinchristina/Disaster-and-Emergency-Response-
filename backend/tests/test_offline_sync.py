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


class OfflineSyncAndIdempotencyTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temporary.name) / "offline-sync-test.db"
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
                    created_at TEXT NOT NULL,
                    latitude REAL,
                    longitude REAL,
                    client_idempotency_key TEXT
                );
                CREATE TABLE resources (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    resource_type TEXT NOT NULL,
                    location TEXT NOT NULL,
                    quantity INTEGER NOT NULL DEFAULT 1,
                    status TEXT NOT NULL DEFAULT 'Available',
                    latitude REAL,
                    longitude REAL
                );
                """
            )
            main.initialize_database(connection)
            connection.commit()
        finally:
            connection.close()

    def tearDown(self):
        main.DB_PATH = self.original_database_path
        self.temporary.cleanup()

    def test_sync_new_draft_creates_incident_with_idempotency_key(self):
        key = "client-draft-uuid-001"
        payload = main.IncidentCreate(
            title="Riverbank breached",
            disaster_type="Flood",
            location="Adyar River",
            severity="High",
            description="Water overflowing into settlement",
            client_idempotency_key=key,
        )
        created = main.create_incident(payload)
        self.assertGreater(created["id"], 0)
        self.assertEqual(created["client_idempotency_key"], key)
        self.assertEqual(created["status"], "Reported")

    def test_sync_duplicate_idempotency_key_does_not_duplicate_record(self):
        key = "client-draft-uuid-002"
        payload = main.IncidentCreate(
            title="Fire outbreak",
            disaster_type="Fire",
            location="Tambaram Market",
            severity="Critical",
            description="Shop fire spreading",
            client_idempotency_key=key,
        )
        first_sync = main.create_incident(payload)
        second_sync = main.create_incident(payload)
        self.assertEqual(first_sync["id"], second_sync["id"])

        with main.get_db() as conn:
            count = conn.execute(
                "SELECT COUNT(*) FROM incidents WHERE client_idempotency_key = ?",
                (key,)
            ).fetchone()[0]
            self.assertEqual(count, 1)

    def test_sync_validation_failure_leaves_database_unmodified(self):
        with self.assertRaises(ValidationError):
            main.IncidentCreate(
                title="A",  # Too short (min 3 chars)
                disaster_type="Flood",
                location="Chennai",
                severity="High",
                client_idempotency_key="key-bad-length",
            )
        with self.assertRaises(HTTPException) as invalid_disaster:
            main.create_incident(
                main.IncidentCreate(
                    title="Unknown Hazard",
                    disaster_type="AlienInvasion",
                    location="Chennai",
                    severity="High",
                    client_idempotency_key="key-bad-disaster",
                )
            )
        self.assertEqual(invalid_disaster.exception.status_code, 400)

        with main.get_db() as conn:
            total = conn.execute("SELECT COUNT(*) FROM incidents").fetchone()[0]
            self.assertEqual(total, 0)


if __name__ == "__main__":
    unittest.main()
