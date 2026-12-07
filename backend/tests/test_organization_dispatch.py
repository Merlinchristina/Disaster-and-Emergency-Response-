import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from fastapi import HTTPException
from pydantic import ValidationError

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


class OrganizationDispatchTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temporary.name) / "org-dispatch-test.db"
        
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
            # Initialize core schema and organization tables
            main.initialize_database(conn)
            organization_api.initialize_organization_tables(conn)
            
            # Setup seed organizations: 1=TNDRF, 2=GCEMS, 3=TNFRS, 4=TNCSR
            # Create test users:
            # user 1: TNDRF Dispatcher (org 1)
            # user 2: GCEMS Dispatcher (org 2)
            # user 3: Platform Administrator (org 1, role Admin)
            # user 4: Regular Responder (org 1, role Responder)
            pwd_hash, salt = auth_api.hash_password("Password123!")

            conn.execute(
                """
                INSERT INTO users (id, email, password_hash, salt, full_name, role, organization_id, is_active, created_at)
                VALUES (1, 'tndrf@tn.gov.in', ?, ?, 'TNDRF Dispatcher', 'Dispatcher', 1, 1, '2026-10-15T10:00:00Z'),
                       (2, 'gcems@tn.gov.in', ?, ?, 'GCEMS Dispatcher', 'Dispatcher', 2, 1, '2026-10-15T10:00:00Z'),
                       (3, 'admin@tn.gov.in', ?, ?, 'State Administrator', 'Administrator', 1, 1, '2026-10-15T10:00:00Z'),
                       (4, 'responder@tn.gov.in', ?, ?, 'Field Responder', 'Field Responder', 1, 1, '2026-10-15T10:00:00Z')
                """,
                (pwd_hash, salt, pwd_hash, salt, pwd_hash, salt, pwd_hash, salt),
            )

            # Insert sample resources
            # Resource 1: TNDRF Rescue Teams (quantity 10, org 1)
            # Resource 2: GCEMS Ambulances (quantity 5, org 2)
            # Resource 3: TNFRS Fire Trucks (quantity 4, org 3)
            conn.execute(
                """
                INSERT INTO resources (id, name, resource_type, location, quantity, status, organization_id, latitude, longitude)
                VALUES (1, 'TNDRF Quick Rescue Teams', 'Rescue Team', 'Chennai Marina', 10, 'Available', 1, 13.0475, 80.2824),
                       (2, 'GCEMS Critical Care Ambulances', 'Ambulance', 'Chennai Central', 5, 'Available', 2, 13.0827, 80.2707),
                       (3, 'TNFRS Heavy Rescue Engines', 'Fire Truck', 'T Nagar', 4, 'Available', 3, 13.0418, 80.2341)
                """
            )

            # Insert sample incidents
            # Incident 1: Critical Flood in Tambaram
            # Incident 2: High Fire in Guindy
            conn.execute(
                """
                INSERT INTO incidents (id, title, disaster_type, location, severity, description, status, created_at, latitude, longitude)
                VALUES (1, 'Tambaram Severe Urban Flooding', 'Flood', 'Tambaram', 'Critical', 'Water level 4ft', 'Reported', '2026-10-15T10:00:00Z', 12.9249, 80.1000),
                       (2, 'Guindy Industrial Fire', 'Fire', 'Guindy', 'High', 'Factory blaze', 'Reported', '2026-10-15T10:00:00Z', 13.0067, 80.2025)
                """
            )
            conn.commit()
        finally:
            conn.close()

        self.tndrf_user = {"id": 1, "email": "tndrf@tn.gov.in", "full_name": "TNDRF Dispatcher", "role": "Dispatcher", "organization_id": 1}
        self.gcems_user = {"id": 2, "email": "gcems@tn.gov.in", "full_name": "GCEMS Dispatcher", "role": "Dispatcher", "organization_id": 2}
        self.admin_user = {"id": 3, "email": "admin@tn.gov.in", "full_name": "State Administrator", "role": "Administrator", "organization_id": 1}
        self.responder_user = {"id": 4, "email": "responder@tn.gov.in", "full_name": "Field Responder", "role": "Field Responder", "organization_id": 1}

    def tearDown(self):
        import gc
        organization_api.DB_PATH = self.original_org_path
        dispatch_api.DB_PATH = self.original_dispatch_path
        auth_api.DB_PATH = self.original_auth_path
        main.DB_PATH = self.original_main_path
        gc.collect()
        try:
            self.temporary.cleanup()
        except PermissionError:
            pass

    # Scenario 1: Resource creation with explicit organization_id and fallback to user's org
    def test_01_resource_creation_organization_assignment(self):
        # Dispatcher creating resource defaults to own org
        res_data = main.ResourceCreate(
            name="TNDRF Drones",
            resource_type="Rescue Team",
            location="Adyar",
            quantity=3,
            organization_id=None,
        )
        created = main.create_resource(res_data, current_user=self.tndrf_user)
        self.assertEqual(created["organization_id"], 1)

        # Dispatcher trying to create resource for another org without admin rights is forbidden
        forbidden_res = main.ResourceCreate(
            name="GCEMS Drone",
            resource_type="Rescue Team",
            location="Adyar",
            quantity=1,
            organization_id=2,
        )
        with self.assertRaises(HTTPException) as ctx:
            main.create_resource(forbidden_res, current_user=self.tndrf_user)
        self.assertEqual(ctx.exception.status_code, 403)

        # Admin can create for any org
        admin_res = main.create_resource(forbidden_res, current_user=self.admin_user)
        self.assertEqual(admin_res["organization_id"], 2)

    # Scenario 2: Resource listing filtered by organization
    def test_02_resource_listing_organization_filtering(self):
        # All resources
        all_res = main.list_resources()
        self.assertEqual(len(all_res), 3)

        # Filtered by org 1
        tndrf_res = main.list_resources(organization_id=1)
        self.assertEqual(len(tndrf_res), 1)
        self.assertEqual(tndrf_res[0]["id"], 1)

        # Filtered by org 2
        gcems_res = main.list_resources(organization_id=2)
        self.assertEqual(len(gcems_res), 1)
        self.assertEqual(gcems_res[0]["id"], 2)

    # Scenario 3: Optimizer candidate pool restricted to own organization by default
    def test_03_optimizer_scopes_to_own_organization(self):
        # Incident 1 (Flood) requires Rescue Team (TNDRF has Rescue Team) and Ambulance (only GCEMS has Ambulance)
        # TNDRF runs optimizer
        result = optimize_resources(
            OptimizeRequest(incident_ids=[1]),
            current_user=self.tndrf_user,
        )
        # Should only recommend TNDRF resources (id 1), not GCEMS ambulances
        rec_resource_ids = {r["resource_id"] for r in result["recommendations"]}
        self.assertIn(1, rec_resource_ids)
        self.assertNotIn(2, rec_resource_ids)
        self.assertNotIn(3, rec_resource_ids)

    # Scenario 4: Direct allocation of another organization's resource is rejected
    def test_04_direct_allocation_of_other_org_resource_rejected(self):
        # Manually create a forged recommendation targeting GCEMS resource (id 2)
        conn = sqlite3.connect(self.database_path)
        try:
            cursor = conn.execute(
                """
                INSERT INTO allocation_runs (created_at, random_seed, config_json, input_snapshot_json, baseline_result_json, genetic_result_json)
                VALUES ('2026-10-15T10:00:00Z', 42, '{}', '{}', '{}', '{}')
                """
            )
            run_id = cursor.lastrowid
            cursor = conn.execute(
                """
                INSERT INTO allocation_recommendations (run_id, incident_id, resource_id, resource_type, quantity, status)
                VALUES (?, 1, 2, 'Ambulance', 2, 'Recommended')
                """,
                (run_id,),
            )
            fake_rec_id = cursor.lastrowid
            conn.commit()
        finally:
            conn.close()

        # TNDRF tries to confirm this recommendation
        with self.assertRaises(HTTPException) as ctx:
            confirm_recommendations(
                ConfirmRequest(recommendation_ids=[fake_rec_id]),
                current_user=self.tndrf_user,
            )
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertIn("unauthorized", ctx.exception.detail.lower())

    # Scenario 5: Cross-team assistance request creation with validation
    def test_05_cross_team_request_creation_and_validation(self):
        # Invalid: requesting from own organization
        with self.assertRaises(HTTPException) as ctx:
            create_sharing_request(
                CreateSharingRequest(
                    owning_org_id=1,
                    incident_id=1,
                    resource_type="Ambulance",
                    quantity=2,
                    priority="High",
                    reason="Need more ambulances",
                ),
                current_user=self.tndrf_user,
            )
        self.assertEqual(ctx.exception.status_code, 400)

        # Valid request: TNDRF requests 3 Ambulances from GCEMS (resource 2 is Ambulance)
        req = create_sharing_request(
            CreateSharingRequest(
                owning_org_id=2,
                incident_id=1,
                resource_type="Ambulance",
                quantity=3,
                priority="Critical",
                reason="Casualties rising in Tambaram, urgently need 3 ambulances",
            ),
            current_user=self.tndrf_user,
        )
        self.assertEqual(req["status"], "Pending")
        self.assertEqual(req["quantity"], 3)
        self.assertEqual(req["requesting_org_id"], 1)
        self.assertEqual(req["owning_org_id"], 2)

    # Scenario 6: Requesting organization cannot approve its own request
    def test_06_requesting_org_cannot_approve_own_request(self):
        req = create_sharing_request(
            CreateSharingRequest(
                owning_org_id=2,
                incident_id=1,
                resource_type="Ambulance",
                quantity=2,
                priority="High",
                reason="Testing self-approval block",
            ),
            current_user=self.tndrf_user,
        )

        # TNDRF attempts to approve it
        with self.assertRaises(HTTPException) as ctx:
            approve_sharing_request(
                req["id"],
                ApproveSharingRequest(approved_quantity=2, resource_id=2, decision_notes="Approved by requester"),
                current_user=self.tndrf_user,
            )
        self.assertEqual(ctx.exception.status_code, 403)

    # Scenario 7: Responders cannot approve requests (only Dispatcher/Admin)
    def test_07_responder_cannot_approve_request(self):
        req = create_sharing_request(
            CreateSharingRequest(
                owning_org_id=2,
                incident_id=1,
                resource_type="Ambulance",
                quantity=2,
                priority="High",
                reason="Testing responder permission",
            ),
            current_user=self.tndrf_user,
        )

        with self.assertRaises(HTTPException) as ctx:
            approve_sharing_request(
                req["id"],
                ApproveSharingRequest(approved_quantity=2, resource_id=2),
                current_user=self.responder_user,
            )
        self.assertEqual(ctx.exception.status_code, 403)

    # Scenario 8: Owning organization approves request with full quantity
    def test_08_owning_org_approves_full_quantity(self):
        req = create_sharing_request(
            CreateSharingRequest(
                owning_org_id=2,
                incident_id=1,
                resource_type="Ambulance",
                quantity=2,
                priority="High",
                reason="Urgent ambulance support",
            ),
            current_user=self.tndrf_user,
        )

        # GCEMS Dispatcher approves 2
        approved = approve_sharing_request(
            req["id"],
            ApproveSharingRequest(approved_quantity=2, resource_id=2, decision_notes="Dispatching 2 units immediately"),
            current_user=self.gcems_user,
        )
        self.assertEqual(approved["status"], "Approved")
        self.assertEqual(approved["approved_quantity"], 2)

    # Scenario 9: Owning organization approves with partial quantity
    def test_09_owning_org_approves_partial_quantity(self):
        req = create_sharing_request(
            CreateSharingRequest(
                owning_org_id=2,
                incident_id=1,
                resource_type="Ambulance",
                quantity=4,
                priority="High",
                reason="Need 4 ambulances",
            ),
            current_user=self.tndrf_user,
        )

        # GCEMS Dispatcher approves only 2 due to local standby requirements
        approved = approve_sharing_request(
            req["id"],
            ApproveSharingRequest(approved_quantity=2, resource_id=2, decision_notes="Only 2 can be spared"),
            current_user=self.gcems_user,
        )
        self.assertEqual(approved["status"], "Approved")
        self.assertEqual(approved["approved_quantity"], 2)

    # Scenario 10: Approval fails when approved quantity exceeds available capacity
    def test_10_approval_fails_when_exceeding_capacity(self):
        # Resource 2 has quantity 5
        req = create_sharing_request(
            CreateSharingRequest(
                owning_org_id=2,
                incident_id=1,
                resource_type="Ambulance",
                quantity=6,
                priority="High",
                reason="Asking for more than available",
            ),
            current_user=self.tndrf_user,
        )

        with self.assertRaises(HTTPException) as ctx:
            approve_sharing_request(
                req["id"],
                ApproveSharingRequest(approved_quantity=6, resource_id=2),
                current_user=self.gcems_user,
            )
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertIn("insufficient available capacity", ctx.exception.detail.lower())

    # Scenario 11: Rejection workflow with mandatory explanation
    def test_11_rejection_workflow(self):
        req = create_sharing_request(
            CreateSharingRequest(
                owning_org_id=2,
                incident_id=1,
                resource_type="Ambulance",
                quantity=2,
                priority="Medium",
                reason="Testing rejection",
            ),
            current_user=self.tndrf_user,
        )

        rejected = reject_sharing_request(
            req["id"],
            DecisionSharingRequest(decision_notes="All units committed to city hospital transfers"),
            current_user=self.gcems_user,
        )
        self.assertEqual(rejected["status"], "Rejected")

    # Scenario 12: Cancellation workflow by requesting organization
    def test_12_cancellation_workflow(self):
        req = create_sharing_request(
            CreateSharingRequest(
                owning_org_id=2,
                incident_id=1,
                resource_type="Ambulance",
                quantity=2,
                priority="Medium",
                reason="Testing cancellation",
            ),
            current_user=self.tndrf_user,
        )

        cancelled = cancel_sharing_request(
            req["id"],
            DecisionSharingRequest(decision_notes="Situation resolved locally"),
            current_user=self.tndrf_user,
        )
        self.assertEqual(cancelled["status"], "Cancelled")

        # Other org cannot cancel TNDRF's request
        req2 = create_sharing_request(
            CreateSharingRequest(
                owning_org_id=2,
                incident_id=1,
                resource_type="Ambulance",
                quantity=2,
                priority="Medium",
                reason="Testing unauthorized cancellation",
            ),
            current_user=self.tndrf_user,
        )
        with self.assertRaises(HTTPException) as ctx:
            cancel_sharing_request(
                req2["id"],
                DecisionSharingRequest(decision_notes="Attempted unauthorized cancellation"),
                current_user=self.gcems_user,
            )
        self.assertEqual(ctx.exception.status_code, 403)

    # Scenario 13: Approved shared resources are included in GA optimization for requesting org
    def test_13_approved_shared_resource_included_in_optimizer(self):
        # TNDRF requests and receives approval for 2 GCEMS ambulances for Incident 1
        req = create_sharing_request(
            CreateSharingRequest(
                owning_org_id=2,
                incident_id=1,
                resource_type="Ambulance",
                quantity=2,
                priority="Critical",
                reason="Mass casualties in Tambaram",
            ),
            current_user=self.tndrf_user,
        )
        approve_sharing_request(
            req["id"],
            ApproveSharingRequest(approved_quantity=2, resource_id=2, decision_notes="Approved"),
            current_user=self.gcems_user,
        )

        # TNDRF runs optimizer for Incident 1
        result = optimize_resources(
            OptimizeRequest(incident_ids=[1]),
            current_user=self.tndrf_user,
        )

        rec_resources = {r["resource_id"]: r for r in result["recommendations"]}
        # GCEMS Ambulance (id 2) should now be present in recommendations!
        self.assertIn(2, rec_resources)
        self.assertEqual(rec_resources[2]["organization_id"], 2)
        self.assertTrue(rec_resources[2]["is_shared"])
        # Should not exceed approved quantity of 2
        self.assertLessEqual(rec_resources[2]["quantity"], 2)

    # Scenario 14: Confirmed dispatch creates assignment with cross-team metadata and locks capacity
    def test_14_confirm_dispatch_with_approved_shared_resource(self):
        # Setup approved request
        req = create_sharing_request(
            CreateSharingRequest(
                owning_org_id=2,
                incident_id=1,
                resource_type="Ambulance",
                quantity=2,
                priority="Critical",
                reason="Ambulance dispatch test",
            ),
            current_user=self.tndrf_user,
        )
        approve_sharing_request(
            req["id"],
            ApproveSharingRequest(approved_quantity=2, resource_id=2, decision_notes="Approved"),
            current_user=self.gcems_user,
        )

        # Run optimizer and confirm
        opt = optimize_resources(OptimizeRequest(incident_ids=[1]), current_user=self.tndrf_user)
        rec_ids = [r["id"] for r in opt["recommendations"]]
        
        confirmed = confirm_recommendations(ConfirmRequest(recommendation_ids=rec_ids), current_user=self.tndrf_user)
        assignments = confirmed["assignments"]

        # Find assignment for GCEMS resource
        shared_asg = next((a for a in assignments if a["resource_id"] == 2), None)
        self.assertIsNotNone(shared_asg)
        self.assertEqual(shared_asg["owning_org_id"], 2)
        self.assertEqual(shared_asg["requesting_org_id"], 1)
        self.assertEqual(shared_asg["sharing_request_id"], req["id"])

        # Check request status updated to Fulfilled
        req_list = list_sharing_requests(current_user=self.tndrf_user)
        updated_req = next(r for r in req_list if r["id"] == req["id"])
        self.assertEqual(updated_req["status"], "Fulfilled")

    # Scenario 15: Full lifecycle completion releases borrowed resources and immutable audit trail records events
    def test_15_full_lifecycle_and_audit_trail(self):
        # Request -> Approve -> Optimize -> Confirm -> In Transit -> Completed
        req = create_sharing_request(
            CreateSharingRequest(
                owning_org_id=2,
                incident_id=1,
                resource_type="Ambulance",
                quantity=2,
                priority="Critical",
                reason="End-to-end lifecycle verification",
            ),
            current_user=self.tndrf_user,
        )
        approve_sharing_request(
            req["id"],
            ApproveSharingRequest(approved_quantity=2, resource_id=2, decision_notes="Granted"),
            current_user=self.gcems_user,
        )
        opt = optimize_resources(OptimizeRequest(incident_ids=[1]), current_user=self.tndrf_user)
        confirmed = confirm_recommendations(
            ConfirmRequest(recommendation_ids=[r["id"] for r in opt["recommendations"]]),
            current_user=self.tndrf_user,
        )
        shared_asg = next(a for a in confirmed["assignments"] if a["resource_id"] == 2)
        
        # Transition to In Transit
        update_assignment_status(
            shared_asg["id"],
            AssignmentStatusRequest(status="In Transit"),
            current_user=self.tndrf_user,
        )

        # Transition to Completed
        update_assignment_status(
            shared_asg["id"],
            AssignmentStatusRequest(status="Completed"),
            current_user=self.tndrf_user,
        )

        # Check sharing request transitioned to Completed
        conn = sqlite3.connect(self.database_path)
        try:
            conn.row_factory = sqlite3.Row
            row = conn.execute("SELECT status FROM resource_sharing_requests WHERE id = ?", (req["id"],)).fetchone()
            self.assertEqual(row["status"], "Completed")
        finally:
            conn.close()

        # Verify audit trail contains all lifecycle events
        logs = get_cross_team_audit_log(current_user=self.admin_user)
        actions = [log["action"] for log in logs]
        self.assertIn("CREATE_SHARING_REQUEST", actions)
        self.assertIn("APPROVE_SHARING_REQUEST", actions)
        self.assertIn("CONFIRM_DISPATCH_ASSIGNMENT", actions)
        self.assertIn("UPDATE_ASSIGNMENT_STATUS", actions)


if __name__ == "__main__":
    unittest.main()
