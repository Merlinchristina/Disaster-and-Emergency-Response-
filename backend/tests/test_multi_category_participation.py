"""Direct function invocation tests for Multi-Category Participation and Role-Based Access."""

import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

from fastapi import HTTPException
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

import auth_api
import dispatch_api
import main
import organization_api


class MultiCategoryParticipationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temporary.name) / "test_participation.db"
        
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
        finally:
            conn.close()

    def tearDown(self):
        organization_api.DB_PATH = self.original_org_path
        dispatch_api.DB_PATH = self.original_dispatch_path
        auth_api.DB_PATH = self.original_auth_path
        main.DB_PATH = self.original_main_path
        self.temporary.cleanup()

    def _create_user(self, email: str, name: str, role: str, org_id: int | None = None) -> dict:
        pwd_hash, salt = auth_api.hash_password("Password123!")
        conn = sqlite3.connect(self.database_path)
        conn.row_factory = sqlite3.Row
        try:
            cursor = conn.execute(
                """
                INSERT INTO users (email, full_name, role, password_hash, salt, is_active, created_at, organization_id)
                VALUES (?, ?, ?, ?, ?, 1, '2026-01-01T00:00:00', ?)
                """,
                (email, name, role, pwd_hash, salt, org_id),
            )
            user_id = cursor.lastrowid
            conn.commit()
            return {
                "id": user_id,
                "email": email,
                "full_name": name,
                "role": role,
                "organization_id": org_id,
            }
        finally:
            conn.close()

    def test_01_public_signup_roles_validation(self):
        """Volunteers and Community Coordinators can self-register; Admin roles cannot."""
        # Valid Volunteer registration payload
        p1 = auth_api.UserRegister(
            full_name="Ravi Kumar",
            email="volunteer1@citizen.in",
            password="StrongPass123!",
            role="Volunteer",
            terms_accepted=True,
        )
        self.assertEqual(p1.role, "Volunteer")

        # Valid Community Coordinator registration payload
        p2 = auth_api.UserRegister(
            full_name="Anitha Devi",
            email="coordinator1@relief.in",
            password="StrongPass123!",
            role="Community Coordinator",
            terms_accepted=True,
        )
        self.assertEqual(p2.role, "Community Coordinator")

        # Administrator forbidden
        with self.assertRaises(ValidationError) as ctx:
            auth_api.UserRegister(
                full_name="Attacker",
                email="admin@resq.in",
                password="StrongPass123!",
                role="Administrator",
                terms_accepted=True,
            )
        self.assertIn("Administrator is not permitted", str(ctx.exception))

    def test_02_organization_registration_and_admin_verification(self):
        """Organizations register with 'Pending' status; Platform Admin verifies or suspends."""
        user_applicant = self._create_user("lead@redcross.org", "Sundar NGO", "Field Responder")
        user_admin = self._create_user("admin@state.gov.in", "State Admin", "Administrator", org_id=1)

        reg_payload = organization_api.OrganizationRegister(
            name="Red Cross Tamil Nadu",
            code="RCTN",
            org_type="Humanitarian NGO",
            description="Emergency medical and blood aid.",
        )

        org_record = organization_api.register_organization(reg_payload, current_user=user_applicant)
        self.assertEqual(org_record["status"], "Pending")
        org_id = org_record["id"]

        # Applicant cannot verify
        with self.assertRaises(HTTPException) as ctx:
            organization_api.verify_organization(
                org_id,
                organization_api.OrganizationVerificationAction(notes="Try to self-verify"),
                current_user=user_applicant,
            )
        self.assertEqual(ctx.exception.status_code, 403)

        # Platform Admin verifies
        verify_res = organization_api.verify_organization(
            org_id,
            organization_api.OrganizationVerificationAction(notes="FCRA verified"),
            current_user=user_admin,
        )
        self.assertEqual(verify_res["status"], "Verified")

        # Platform Admin suspends
        suspend_res = organization_api.suspend_organization(
            org_id,
            organization_api.OrganizationVerificationAction(notes="Pending compliance audit"),
            current_user=user_admin,
        )
        self.assertEqual(suspend_res["status"], "Suspended")

    def test_03_organization_admin_role_assignment(self):
        """Org Admin can assign Dispatcher/Field Responder to members of own org, not Platform Admin."""
        org_admin = self._create_user("lead@tndrf.gov.in", "TNDRF Lead", "Organization Administrator", org_id=1)
        member = self._create_user("officer@tndrf.gov.in", "Officer Kumar", "Field Responder", org_id=1)

        # Org Admin assigns Dispatcher role
        res = organization_api.assign_organization_member_role(
            1,
            member["id"],
            organization_api.AssignMemberRole(role="Dispatcher"),
            current_user=org_admin,
        )
        self.assertEqual(res["role"], "Dispatcher")

        # Org Admin cannot grant Administrator
        with self.assertRaises(HTTPException) as ctx:
            organization_api.assign_organization_member_role(
                1,
                member["id"],
                organization_api.AssignMemberRole(role="Administrator"),
                current_user=org_admin,
            )
        self.assertEqual(ctx.exception.status_code, 403)

    def test_04_community_group_formation_and_joining(self):
        """Citizens can form temporary helping communities without NGO registration; others join."""
        coord = self._create_user("coord@velachery.in", "Mano", "Volunteer")
        citizen = self._create_user("citizen@velachery.in", "Kavitha", "Volunteer")

        comm_payload = organization_api.CommunityCreate(
            name="Velachery Boat Rescue & Meals",
            disaster_purpose="Flood Evacuation & Meals",
            service_area="Velachery, Chennai",
            description="Neighborhood fleet of 3 inflatable boats.",
        )
        comm = organization_api.create_community(comm_payload, current_user=coord)
        self.assertEqual(comm["status"], "Active — Unverified")
        comm_id = comm["id"]

        # Citizen joins
        join_res = organization_api.join_community(comm_id, current_user=citizen)
        self.assertEqual(join_res["status"], "Approved")

        # List community details
        details = organization_api.get_community_details(comm_id)
        self.assertEqual(len(details["members"]), 2)

    def test_05_community_assistance_requests(self):
        """Communities can publish and track immediate relief assistance requests."""
        coord = self._create_user("coord@relief.in", "Saravanan", "Community Coordinator")
        comm = organization_api.create_community(
            organization_api.CommunityCreate(
                name="Tambaram Relief Camp",
                disaster_purpose="Temporary Shelter",
                service_area="Tambaram",
            ),
            current_user=coord,
        )

        req_payload = organization_api.AssistanceRequestCreate(
            title="Need 300 Blankets & Infant Formula",
            description="Relief camp housing displaced families.",
            items_needed="Blankets, baby milk powder, clean water",
            urgency="High",
        )
        req = organization_api.create_community_assistance_request(comm["id"], req_payload, current_user=coord)
        self.assertEqual(req["urgency"], "High")
        self.assertEqual(req["status"], "Open")

    def test_06_volunteer_offers_and_claiming(self):
        """Volunteers can register offers and responders can claim them."""
        vol = self._create_user("diver@chennai.in", "Ganesh", "Volunteer")
        resp = self._create_user("officer@tndrf.in", "David", "Field Responder", org_id=1)

        offer_payload = organization_api.VolunteerOfferCreate(
            offer_type="Transport",
            title="4x4 Mahindra Thar with Winch",
            description="Available for navigating waterlogged streets.",
            quantity=1,
            location="Adyar",
            contact_phone="+91 98400 12345",
        )
        offer = organization_api.create_volunteer_offer(offer_payload, current_user=vol)
        self.assertEqual(offer["offer_type"], "Transport")
        offer_id = offer["id"]

        # List offers
        offers = organization_api.list_volunteer_offers()
        self.assertTrue(any(o["id"] == offer_id for o in offers))

        # Claim offer
        claim_res = organization_api.claim_volunteer_offer(offer_id, current_user=resp)
        self.assertTrue(claim_res["is_claimed"])

        # Second claim fails with 409
        with self.assertRaises(HTTPException) as ctx:
            organization_api.claim_volunteer_offer(offer_id, current_user=resp)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_07_volunteer_incident_and_dispatch_role_protections(self):
        """Volunteers cannot update incident status, register official inventory, or confirm dispatches."""
        vol = self._create_user("citizen@resq.in", "Sita", "Volunteer")

        # Create incident
        inc = main.create_incident(
            main.IncidentCreate(
                title="Flooding on 100ft road",
                disaster_type="Flood",
                location="Velachery",
                severity="High",
            )
        )

        # Volunteer cannot update incident operational status
        with self.assertRaises(HTTPException) as ctx:
            main.update_incident_status(
                inc["id"],
                main.IncidentStatusUpdate(status="Responding"),
                current_user=vol,
            )
        self.assertEqual(ctx.exception.status_code, 403)

        # Volunteer cannot create official organization inventory
        with self.assertRaises(HTTPException) as ctx:
            main.create_resource(
                main.ResourceCreate(
                    name="Fake Ambulance",
                    resource_type="Ambulance",
                    location="Chennai",
                    quantity=1,
                ),
                current_user=vol,
            )
        self.assertEqual(ctx.exception.status_code, 403)

        # Volunteer cannot confirm dispatch
        with self.assertRaises(HTTPException) as ctx:
            dispatch_api.confirm_recommendations(
                dispatch_api.ConfirmRequest(recommendation_ids=[1]),
                current_user=vol,
            )
        self.assertEqual(ctx.exception.status_code, 403)

    def test_08_operational_role_registration_and_admin_elevation(self):
        """Field Responder and Dispatcher roles require explicit administrative approval and cannot self-escalate to admin."""
        # Public registration cannot self-claim Platform Administrator or Administrator
        for admin_role in ["Platform Administrator", "Administrator", "Organization Administrator"]:
            with self.assertRaises(ValidationError):
                auth_api.UserRegister(
                    full_name="Malicious User",
                    email=f"attacker_{admin_role.replace(' ', '')}@example.com",
                    password="SecurePass123!",
                    role=admin_role,
                    terms_accepted=True,
                )

        # Community Coordinator self-registration succeeds without NGO requirement
        coord_reg = auth_api.UserRegister(
            full_name="Neighborhood Lead",
            email="lead@community.in",
            password="SecurePass123!",
            role="Community Coordinator",
            terms_accepted=True,
        )
        coord_user = auth_api.register_user(coord_reg, auth_api.Response())
        self.assertEqual(coord_user["role"], "Community Coordinator")
        self.assertIsNone(coord_user["organization_id"])

        # Org Admin promotes member to Dispatcher via authorized approval
        org_admin = self._create_user("orgadmin@tn.gov.in", "Org Admin", "Organization Administrator", org_id=1)
        new_candidate = self._create_user("recruit@tn.gov.in", "Recruit Responder", "Volunteer", org_id=1)

        elevate_res = organization_api.assign_organization_member_role(
            1,
            new_candidate["id"],
            organization_api.AssignMemberRole(role="Dispatcher"),
            current_user=org_admin,
        )
        self.assertEqual(elevate_res["role"], "Dispatcher")

    def test_09_platform_admin_portal_workflows(self):
        """Platform Admin can reject, reactivate, view details and audit history; non-admins are forbidden."""
        platform_admin = self._create_user("director@tn.gov.in", "State Director", "Platform Administrator", org_id=1)
        dispatcher = self._create_user("dispatcher@gcems.gov.in", "GCEMS Dispatcher", "Dispatcher", org_id=2)
        applicant = self._create_user("lead@reliefngo.org", "Relief NGO Lead", "Field Responder")

        # Register organization
        reg_payload = organization_api.OrganizationRegister(
            name="Tamil Nadu Relief Coalition",
            code="TNRC",
            org_type="Community Relief NGO",
            description="Grassroots disaster response group.",
        )
        org = organization_api.register_organization(reg_payload, current_user=applicant)
        org_id = org["id"]

        # Non-admin cannot view details of other org
        with self.assertRaises(HTTPException) as ctx:
            organization_api.get_organization_detail(org_id, current_user=dispatcher)
        self.assertEqual(ctx.exception.status_code, 403)

        # Non-admin cannot reject or reactivate
        with self.assertRaises(HTTPException) as ctx:
            organization_api.reject_organization(
                org_id,
                organization_api.OrganizationVerificationAction(notes="Incomplete papers"),
                current_user=dispatcher,
            )
        self.assertEqual(ctx.exception.status_code, 403)

        # Platform Admin can view details
        detail = organization_api.get_organization_detail(org_id, current_user=platform_admin)
        self.assertEqual(detail["id"], org_id)
        self.assertEqual(detail["status"], "Pending")

        # Platform Admin rejects with reason
        reject_res = organization_api.reject_organization(
            org_id,
            organization_api.OrganizationVerificationAction(notes="Missing state registration cert"),
            current_user=platform_admin,
        )
        self.assertEqual(reject_res["status"], "Rejected")

        # Platform Admin reactivates
        reactivate_res = organization_api.reactivate_organization(
            org_id,
            organization_api.OrganizationVerificationAction(notes="Cert provided and verified"),
            current_user=platform_admin,
        )
        self.assertEqual(reactivate_res["status"], "Verified")

        # Verify audit log captures all actions
        audit_logs = organization_api.get_cross_team_audit_log(current_user=platform_admin)
        actions = [a["action"] for a in audit_logs]
        self.assertIn("REJECT_ORGANIZATION", actions)
        self.assertIn("REACTIVATE_ORGANIZATION", actions)

    def test_10_admin_cli_provisioning_script(self):
        """CLI script provisions admin securely with PBKDF2 hashing without exposing public routes."""
        import provision_admin
        test_email = "superadmin@state.resq.in"
        test_pass = "AdminSecurePass2026!"
        provision_admin.provision_admin(test_email, "Super Director", test_pass, db_path=self.database_path)

        # Verify user exists in database with Platform Administrator role
        conn = sqlite3.connect(self.database_path)
        conn.row_factory = sqlite3.Row
        try:
            admin_user = conn.execute("SELECT * FROM users WHERE email = ?", (test_email,)).fetchone()
            self.assertIsNotNone(admin_user)
            self.assertEqual(admin_user["role"], "Platform Administrator")
            self.assertTrue(auth_api.verify_password(test_pass, admin_user["password_hash"], admin_user["salt"]))
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
