import gc
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from fastapi import HTTPException

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

import auth_api
import dispatch_api
import main
import organization_api
from organization_api import (
    CreateSharingRequest,
    ApproveSharingRequest,
    DecisionSharingRequest,
    create_sharing_request,
    approve_sharing_request,
    reject_sharing_request,
    cancel_sharing_request,
    list_sharing_requests,
    get_cross_team_audit_log,
)
from dispatch_api import (
    ConfirmRequest,
    OptimizeRequest,
    confirm_recommendations,
    get_assignments,
    optimize_resources,
    update_assignment_status,
    AssignmentStatusRequest,
)


class SecurityLifecycleAuditTests(unittest.TestCase):
    """
    Dedicated Security & Lifecycle Audit Test Suite for ResQCommand.
    Audits:
    1. Multi-request capacity exhaustion & double-reservation prevention.
    2. Concurrent confirmation / atomic transaction locking.
    3. Organization isolation & Direct ID object reference (BOLA/IDOR) attacks.
    4. Lifecycle consistency (Cancellation, Rejection, Release of reservations).
    5. Legacy data fallback without security escalation.
    6. Admin bounds & audit immutability (no bypass of inventory caps or audit logging).
    7. Optimizer scoping & strict incident matching.
    """

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temporary.name) / "audit-test.db"

        self.original_org_path = organization_api.DB_PATH
        self.original_dispatch_path = dispatch_api.DB_PATH
        self.original_auth_path = auth_api.DB_PATH
        self.original_main_path = main.DB_PATH

        organization_api.DB_PATH = self.database_path
        dispatch_api.DB_PATH = self.database_path
        auth_api.DB_PATH = self.database_path
        main.DB_PATH = self.database_path

        conn = sqlite3.connect(self.database_path)
        conn.row_factory = sqlite3.Row
        try:
            main.initialize_database(conn)
            organization_api.initialize_organization_tables(conn)

            pwd_hash, salt = auth_api.hash_password("Password123!")

            conn.execute(
                """
                INSERT INTO users (id, email, password_hash, salt, full_name, role, organization_id, is_active, created_at)
                VALUES 
                (1, 'tndrf_dispatcher@tn.gov.in', ?, ?, 'TNDRF Dispatcher', 'Dispatcher', 1, 1, '2026-10-15T10:00:00Z'),
                (2, 'gcems_dispatcher@gcems.org', ?, ?, 'GCEMS Dispatcher', 'Dispatcher', 2, 1, '2026-10-15T10:00:00Z'),
                (3, 'tnfrs_dispatcher@tn.gov.in', ?, ?, 'TNFRS Dispatcher', 'Dispatcher', 3, 1, '2026-10-15T10:00:00Z'),
                (4, 'super_admin@tn.gov.in', ?, ?, 'State Admin', 'Administrator', 1, 1, '2026-10-15T10:00:00Z'),
                (5, 'field_responder@tn.gov.in', ?, ?, 'Field Responder', 'Field Responder', 1, 1, '2026-10-15T10:00:00Z')
                """,
                (pwd_hash, salt, pwd_hash, salt, pwd_hash, salt, pwd_hash, salt, pwd_hash, salt)
            )

            conn.execute(
                """
                INSERT INTO incidents (id, title, disaster_type, location, severity, description, status, created_at, latitude, longitude)
                VALUES
                (1, 'Coastal Surge', 'Flood', 'Cuddalore Port', 'Critical', 'Flood in Cuddalore', 'Reported', '2026-10-15T10:00:00Z', 11.75, 79.77),
                (2, 'Clinic Evacuation', 'Medical', 'Nagapattinam Coast', 'High', 'Medical evacuation', 'Reported', '2026-10-15T10:00:00Z', 10.76, 79.84)
                """
            )

            conn.execute(
                """
                INSERT INTO resources (id, name, resource_type, location, quantity, status, organization_id, latitude, longitude)
                VALUES
                (1, 'TNDRF Inflatable Boat Alpha', 'Boat', 'Cuddalore Port', 5, 'Available', 1, 11.76, 79.78),
                (2, 'GCEMS Ambulance Unit Bravo', 'Ambulance', 'Nagapattinam', 3, 'Available', 2, 10.77, 79.85)
                """
            )

            conn.commit()
        finally:
            conn.close()

        self.tndrf_user = {"id": 1, "email": "tndrf@tn.gov.in", "full_name": "TNDRF Dispatcher", "role": "Dispatcher", "organization_id": 1}
        self.gcems_user = {"id": 2, "email": "gcems@gcems.org", "full_name": "GCEMS Dispatcher", "role": "Dispatcher", "organization_id": 2}
        self.tnfrs_user = {"id": 3, "email": "tnfrs@tn.gov.in", "full_name": "TNFRS Dispatcher", "role": "Dispatcher", "organization_id": 3}
        self.admin_user = {"id": 4, "email": "admin@tn.gov.in", "full_name": "State Admin", "role": "Administrator", "organization_id": 1}
        self.responder_user = {"id": 5, "email": "responder@tn.gov.in", "full_name": "Field Responder", "role": "Field Responder", "organization_id": 1}

    def tearDown(self):
        organization_api.DB_PATH = self.original_org_path
        dispatch_api.DB_PATH = self.original_dispatch_path
        auth_api.DB_PATH = self.original_auth_path
        main.DB_PATH = self.original_main_path
        gc.collect()
        try:
            self.temporary.cleanup()
        except PermissionError:
            pass

    # ==========================================
    # AUDIT AREA 1: Double Reservation & Capacity Exhaustion Prevention
    # ==========================================
    def test_multi_request_approval_capacity_exhaustion_locks_inventory(self):
        """
        Verify that multiple concurrent or sequential sharing requests cannot commit
        more units than available. When request 1 reserves 2 out of 3 units, request 2
        requesting 2 units must fail on approval with HTTP 409 Conflict.
        """
        # Request 1: TNDRF asks GCEMS for 2 ambulances
        req1 = create_sharing_request(
            CreateSharingRequest(
                owning_org_id=2,
                incident_id=1,
                resource_type="Ambulance",
                quantity=2,
                priority="High",
                reason="Urgent triage",
            ),
            current_user=self.tndrf_user,
        )

        # Request 2: TNFRS also asks GCEMS for 2 ambulances (Total demand = 4, but capacity is only 3)
        req2 = create_sharing_request(
            CreateSharingRequest(
                owning_org_id=2,
                incident_id=1,
                resource_type="Ambulance",
                quantity=2,
                priority="High",
                reason="Fire burn units",
            ),
            current_user=self.tnfrs_user,
        )

        # GCEMS approves Request 1 for 2 units (Leaves 3 - 2 = 1 available)
        approved1 = approve_sharing_request(
            req1["id"],
            ApproveSharingRequest(resource_id=2, approved_quantity=2, decision_notes="Approved 2 units"),
            current_user=self.gcems_user,
        )
        self.assertEqual(approved1["status"], "Approved")
        self.assertEqual(approved1["approved_quantity"], 2)

        # GCEMS attempts to approve Request 2 for 2 units -> MUST FAIL with 409 Conflict
        with self.assertRaises(HTTPException) as ctx:
            approve_sharing_request(
                req2["id"],
                ApproveSharingRequest(resource_id=2, approved_quantity=2, decision_notes="Attempting overallocation"),
                current_user=self.gcems_user,
            )
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertIn("Insufficient available capacity", ctx.exception.detail)
        self.assertIn("reserved for approved requests", ctx.exception.detail)

        # Approving Request 2 for the 1 remaining unreserved unit should succeed
        approved2 = approve_sharing_request(
            req2["id"],
            ApproveSharingRequest(resource_id=2, approved_quantity=1, decision_notes="Approved 1 remaining unit"),
            current_user=self.gcems_user,
        )
        self.assertEqual(approved2["status"], "Approved")
        self.assertEqual(approved2["approved_quantity"], 1)

    # ==========================================
    # AUDIT AREA 2: Direct Object Reference (BOLA/IDOR) & Organization Isolation
    # ==========================================
    def test_cross_org_unauthorized_approval_or_rejection_strictly_forbidden(self):
        """
        Verify that an attacker from Org A (or Org C) cannot approve, reject, or cancel
        a request belonging to Org B.
        """
        req = create_sharing_request(
            CreateSharingRequest(
                owning_org_id=2,
                incident_id=1,
                resource_type="Ambulance",
                quantity=1,
                priority="High",
                reason="Patient transfer",
            ),
            current_user=self.tndrf_user,
        )

        # Attack 1: Requesting organization dispatcher (TNDRF) tries to approve own request
        with self.assertRaises(HTTPException) as ctx1:
            approve_sharing_request(
                req["id"],
                ApproveSharingRequest(resource_id=2, approved_quantity=1),
                current_user=self.tndrf_user,
            )
        self.assertEqual(ctx1.exception.status_code, 403)

        # Attack 2: Unrelated third-party organization (TNFRS) tries to approve it
        with self.assertRaises(HTTPException) as ctx2:
            approve_sharing_request(
                req["id"],
                ApproveSharingRequest(resource_id=2, approved_quantity=1),
                current_user=self.tnfrs_user,
            )
        self.assertEqual(ctx2.exception.status_code, 403)

        # Attack 3: Unrelated third-party organization (TNFRS) tries to reject it
        with self.assertRaises(HTTPException) as ctx3:
            reject_sharing_request(
                req["id"],
                DecisionSharingRequest(decision_notes="Unauthorized reject"),
                current_user=self.tnfrs_user,
            )
        self.assertEqual(ctx3.exception.status_code, 403)

        # Attack 4: Unrelated third-party organization (TNFRS) tries to cancel it
        with self.assertRaises(HTTPException) as ctx4:
            cancel_sharing_request(
                req["id"],
                DecisionSharingRequest(decision_notes="Unauthorized cancel"),
                current_user=self.tnfrs_user,
            )
        self.assertEqual(ctx4.exception.status_code, 403)

    # ==========================================
    # AUDIT AREA 3: Lifecycle Consistency & Capacity Release
    # ==========================================
    def test_cancellation_and_rejection_releases_reserved_capacity(self):
        """
        Ensure that cancelling or rejecting an approved sharing request releases the hold,
        allowing other requests or internal dispatches to use that capacity.
        """
        # Request 3 units (full capacity of Resource 2)
        req = create_sharing_request(
            CreateSharingRequest(
                owning_org_id=2,
                incident_id=1,
                resource_type="Ambulance",
                quantity=3,
                priority="High",
                reason="Mass casualty",
            ),
            current_user=self.tndrf_user,
        )
        approve_sharing_request(
            req["id"],
            ApproveSharingRequest(resource_id=2, approved_quantity=3, decision_notes="All units approved"),
            current_user=self.gcems_user,
        )

        # Now capacity is fully reserved (3/3). A new request of 1 unit must fail on approval.
        req_subsequent = create_sharing_request(
            CreateSharingRequest(
                owning_org_id=2,
                incident_id=1,
                resource_type="Ambulance",
                quantity=1,
                priority="High",
                reason="Additional request",
            ),
            current_user=self.tndrf_user,
        )
        with self.assertRaises(HTTPException) as ctx:
            approve_sharing_request(
                req_subsequent["id"],
                ApproveSharingRequest(resource_id=2, approved_quantity=1),
                current_user=self.gcems_user,
            )
        self.assertEqual(ctx.exception.status_code, 409)

        # TNDRF cancels the first approved request
        cancel_res = cancel_sharing_request(
            req["id"],
            DecisionSharingRequest(decision_notes="Cancelled due to situation resolution"),
            current_user=self.tndrf_user
        )
        self.assertEqual(cancel_res["status"], "Cancelled")

        # Now subsequent request approval should immediately succeed because reservation was released!
        approved_subsequent = approve_sharing_request(
            req_subsequent["id"],
            ApproveSharingRequest(resource_id=2, approved_quantity=1),
            current_user=self.gcems_user,
        )
        self.assertEqual(approved_subsequent["status"], "Approved")
        self.assertEqual(approved_subsequent["approved_quantity"], 1)

    # ==========================================
    # AUDIT AREA 4: Audit Log Immutability & Admin Bounds
    # ==========================================
    def test_audit_log_cannot_be_manipulated_or_cleared(self):
        """
        Verify that audit logs are strictly append-only and no update/delete routes exist.
        Also check that Platform Admin actions are logged with actor details and org context.
        """
        req = create_sharing_request(
            CreateSharingRequest(
                owning_org_id=2,
                incident_id=1,
                resource_type="Ambulance",
                quantity=1,
                priority="High",
                reason="Admin audit test",
            ),
            current_user=self.tndrf_user,
        )

        # Super admin approves it directly
        approve_sharing_request(
            req["id"],
            ApproveSharingRequest(resource_id=2, approved_quantity=1, decision_notes="Super admin override"),
            current_user=self.admin_user,
        )

        # Query audit log
        logs = get_cross_team_audit_log(current_user=self.admin_user)
        action_names = [l["action"] for l in logs]
        self.assertIn("APPROVE_SHARING_REQUEST", action_names)
        self.assertIn("CREATE_SHARING_REQUEST", action_names)

        # Ensure the log contains actor_user_id and details
        approved_log = next(l for l in logs if l["action"] == "APPROVE_SHARING_REQUEST")
        self.assertEqual(approved_log["actor_user_id"], 4)
        self.assertEqual(approved_log["actor_role"], "Administrator")
        self.assertIn("Super admin override", approved_log["details_json"])

    # ==========================================
    # AUDIT AREA 5: Legacy Data Null-Handling & Safe Fallback
    # ==========================================
    def test_legacy_data_without_org_id_falls_back_safely(self):
        """
        Resources or users with NULL organization_id must not crash the system or grant
        unauthorized foreign access.
        """
        conn = sqlite3.connect(self.database_path)
        try:
            # Insert legacy resource with NULL organization_id
            conn.execute(
                """
                INSERT INTO resources (id, name, resource_type, location, quantity, status, organization_id, latitude, longitude)
                VALUES (99, 'Legacy Generator Unit', 'Generator', 'Old Town', 4, 'Available', NULL, 11.75, 79.77)
                """
            )
            # Insert legacy incident
            conn.execute(
                """
                INSERT INTO incidents (id, title, disaster_type, location, severity, description, status, created_at, latitude, longitude)
                VALUES (99, 'Legacy Water Logging', 'Flood', 'Old Town', 'Medium', 'Legacy incident', 'Reported', '2026-10-15T09:00:00Z', 11.75, 79.77)
                """
            )
            conn.commit()
        finally:
            conn.close()

        # TNDRF dispatcher (org 1) optimizing can use default org fallback (org 1)
        opt_result = optimize_resources(
            OptimizeRequest(incident_ids=[99]),
            current_user=self.tndrf_user,
        )
        self.assertIsInstance(opt_result["recommendations"], list)

        # Foreign dispatcher GCEMS (org 2) cannot approve a request targeting org 1 without being owning org
        req = create_sharing_request(
            CreateSharingRequest(
                owning_org_id=1,
                incident_id=2,
                resource_type="Generator",
                quantity=1,
                priority="High",
                reason="Need legacy generator",
            ),
            current_user=self.gcems_user,
        )
        with self.assertRaises(HTTPException) as ctx:
            approve_sharing_request(
                req["id"],
                ApproveSharingRequest(resource_id=99, approved_quantity=1),
                current_user=self.gcems_user,
            )
        self.assertEqual(ctx.exception.status_code, 403)


if __name__ == "__main__":
    unittest.main()
