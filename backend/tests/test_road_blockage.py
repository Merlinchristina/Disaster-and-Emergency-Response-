import json
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

import road_blockage as blockage


def json_response(payload):
    return BytesIO(json.dumps(payload).encode("utf-8"))


class RoadBlockageTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temporary.name) / "blockages.db"
        self.original_database_path = blockage.DB_PATH
        blockage.DB_PATH = self.database_path
        blockage._rate_limit_events.clear()
        connection = sqlite3.connect(self.database_path)
        try:
            blockage.initialize_blockage_tables(connection)
        finally:
            connection.close()
        self.token_patch = patch.dict(
            "os.environ",
            {
                "BLOCKAGE_OPERATOR_TOKEN": "test-operator-token",
                "BLOCKAGE_FEED_URL": "",
                "ROUTING_PROVIDER_URL": "",
                "ROUTING_PROVIDER_TOKEN": "",
                "ROUTING_PROVIDER_SEGMENT_AVOIDANCE": "false",
            },
            clear=False,
        )
        self.token_patch.start()

    def tearDown(self):
        self.token_patch.stop()
        blockage.DB_PATH = self.original_database_path
        blockage._rate_limit_events.clear()
        self.temporary.cleanup()

    def _report(self, road_segment="NH 44 near Madurai"):
        return blockage.BlockageCreate(
            road_segment=road_segment,
            location="Madurai",
            latitude=9.9252,
            longitude=78.1198,
            cause="Flood water",
            description="Water across both lanes",
            severity="High",
            evidence_reference="field-radio-22",
            reporter="Dispatcher A",
            observed_at=datetime(2026, 10, 14, 10, 0),
        )

    def test_manual_report_is_persisted_and_has_initial_audit(self):
        created = blockage.create_report(
            self._report(), "Bearer test-operator-token"
        )
        self.assertEqual(created["status"], "Reported")
        self.assertEqual(created["source"], "Manual")
        self.assertEqual(created["road_segment"], "NH 44 near Madurai")
        self.assertEqual(len(created["audit_trail"]), 1)
        self.assertIsNone(created["audit_trail"][0]["from_status"])
        self.assertEqual(len(blockage.list_reports()), 1)
        self.assertEqual(blockage.get_report(created["id"])["reporter"], "Dispatcher A")

    def test_status_verification_and_reopen_are_audited(self):
        created = blockage.create_report(
            self._report(), "Bearer test-operator-token"
        )
        change = blockage.StatusChange(changed_by="Verifier B", note="Radio confirmed")
        verifying = blockage.update_report_status(
            created["id"],
            "Under Verification",
            change,
            "Bearer test-operator-token",
        )
        self.assertEqual(verifying["status"], "Under Verification")
        confirmed = blockage.verify_report(
            created["id"], change, "Bearer test-operator-token"
        )
        self.assertEqual(confirmed["status"], "Confirmed Blocked")
        self.assertIsNotNone(confirmed["verified_at"])
        reopened = blockage.reopen_report(
            created["id"], change, "Bearer test-operator-token"
        )
        self.assertEqual(reopened["status"], "Reopened")
        self.assertEqual(
            [entry["to_status"] for entry in reopened["audit_trail"]],
            ["Reported", "Under Verification", "Confirmed Blocked", "Reopened"],
        )

    def test_invalid_coordinates_and_invalid_transitions_are_rejected(self):
        with self.assertRaises(ValidationError):
            blockage.BlockageCreate(
                **(self._report().model_dump() | {"latitude": 15})
            )
        with self.assertRaises(ValidationError):
            blockage.BlockageCreate(
                road_segment="NH 44",
                location="Madurai",
                latitude=9.9,
                longitude=75.0,
                cause="Flood",
                severity="High",
                reporter="Dispatcher",
            )
        created = blockage.create_report(
            self._report(), "Bearer test-operator-token"
        )
        with self.assertRaises(HTTPException) as raised:
            blockage.verify_report(
                created["id"],
                blockage.StatusChange(changed_by="Verifier"),
                "Bearer test-operator-token",
            )
        self.assertEqual(raised.exception.status_code, 409)

    def test_automatic_feed_deduplicates_same_segment_and_time_period(self):
        candidate = {
            "road_segment": "NH 44   near Madurai",
            "location": "Madurai",
            "latitude": 9.9252,
            "longitude": 78.1198,
            "cause": "Flood water",
            "severity": "High",
            "source": "Official sample feed",
            "observed_at": "2026-10-14T10:30:00",
            "confidence": 0.8,
        }
        feed_payload = {"reports": [candidate, candidate]}
        with patch.dict(
            "os.environ",
            {"BLOCKAGE_FEED_URL": "https://feed.example.test/closures"},
        ), patch.object(
            blockage, "urlopen", return_value=json_response(feed_payload)
        ):
            result = blockage.ingest_configured_feed(
                "Bearer test-operator-token"
            )
        self.assertEqual(result, {"created_candidates": 1, "duplicates_skipped": 1})
        saved = blockage.list_reports()
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0]["status"], "Reported")
        self.assertTrue(saved[0]["is_automatic"])
        self.assertEqual(saved[0]["source"], "Official sample feed")

    def test_routing_provider_receives_confirmed_blocks_and_must_attest_exclusion(self):
        created = blockage.create_report(
            self._report(), "Bearer test-operator-token"
        )
        change = blockage.StatusChange(changed_by="Verifier")
        blockage.update_report_status(
            created["id"],
            "Under Verification",
            change,
            "Bearer test-operator-token",
        )
        blockage.verify_report(
            created["id"], change, "Bearer test-operator-token"
        )
        request_body = {}

        def route_response(request, timeout):
            request_body.update(json.loads(request.data))
            self.assertEqual(timeout, blockage.PROVIDER_TIMEOUT_SECONDS)
            return json_response(
                {
                    "route_found": True,
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [[78.0, 9.0], [78.2, 9.2]],
                    },
                    "distance_m": 28000,
                    "duration_s": 2400,
                    "avoided_blockage_ids": [created["id"]],
                }
            )

        route_request = blockage.RouteRequest(
            origin={"latitude": 9.0, "longitude": 78.0},
            destination={"latitude": 9.2, "longitude": 78.2},
            vehicle_type="ambulance",
        )
        with patch.dict(
            "os.environ",
            {
                "ROUTING_PROVIDER_URL": "https://routing.example.test/route",
                "ROUTING_PROVIDER_SEGMENT_AVOIDANCE": "true",
            },
        ), patch.object(blockage, "urlopen", side_effect=route_response):
            result = blockage.calculate_alternative_route(
                route_request, "Bearer test-operator-token"
            )
        self.assertEqual(
            [item["id"] for item in request_body["avoid_blockages"]],
            [created["id"]],
        )
        self.assertTrue(request_body["require_segment_avoidance"])
        self.assertEqual(result["distance_m"], 28000)
        self.assertEqual(result["avoided_blockage_ids"], [created["id"]])

    def test_no_route_is_reported_as_dispatcher_review(self):
        route_request = blockage.RouteRequest(
            origin={"latitude": 9.0, "longitude": 78.0},
            destination={"latitude": 9.2, "longitude": 78.2},
        )
        with patch.dict(
            "os.environ",
            {
                "ROUTING_PROVIDER_URL": "https://routing.example.test/route",
                "ROUTING_PROVIDER_SEGMENT_AVOIDANCE": "true",
            },
        ), patch.object(
            blockage,
            "urlopen",
            return_value=json_response({"route_found": False}),
        ):
            with self.assertRaises(HTTPException) as raised:
                blockage.calculate_alternative_route(
                    route_request, "Bearer test-operator-token"
                )
        self.assertEqual(raised.exception.status_code, 409)
        self.assertIn("Dispatcher review", raised.exception.detail)

    def test_reporting_requires_configured_operator_token(self):
        with patch.dict("os.environ", {"BLOCKAGE_OPERATOR_TOKEN": ""}):
            with self.assertRaises(HTTPException) as raised:
                blockage.create_report(self._report(), None)
        self.assertEqual(raised.exception.status_code, 503)

    def test_reporting_rejects_invalid_bearer_token(self):
        with self.assertRaises(HTTPException) as raised:
            blockage.create_report(self._report(), "Bearer wrong-token")
        self.assertEqual(raised.exception.status_code, 401)

    def test_routing_is_disabled_without_explicit_segment_avoidance_capability(self):
        request = blockage.RouteRequest(
            origin={"latitude": 9.0, "longitude": 78.0},
            destination={"latitude": 9.2, "longitude": 78.2},
        )
        with patch.dict(
            "os.environ",
            {"ROUTING_PROVIDER_URL": "https://routing.example.test/route"},
        ):
            with self.assertRaises(HTTPException) as raised:
                blockage.calculate_alternative_route(
                    request, "Bearer test-operator-token"
                )
        self.assertEqual(raised.exception.status_code, 503)
        self.assertIn("segment-avoidance-capable", raised.exception.detail)

    def test_configuration_does_not_expose_provider_or_operator_credentials(self):
        with patch.dict(
            "os.environ",
            {
                "BLOCKAGE_OPERATOR_TOKEN": "private-operator-value",
                "BLOCKAGE_FEED_TOKEN": "private-feed-value",
                "ROUTING_PROVIDER_TOKEN": "private-route-value",
            },
        ):
            config = blockage.blockage_configuration()
        self.assertNotIn("private-operator-value", str(config))
        self.assertNotIn("private-feed-value", str(config))
        self.assertNotIn("private-route-value", str(config))

    def test_authenticated_write_rate_limit_is_enforced(self):
        with patch.object(blockage, "RATE_LIMIT_REQUESTS", 2):
            blockage._authorize("Bearer test-operator-token")
            blockage._authorize("Bearer test-operator-token")
            with self.assertRaises(HTTPException) as raised:
                blockage._authorize("Bearer test-operator-token")
        self.assertEqual(raised.exception.status_code, 429)


if __name__ == "__main__":
    unittest.main()
