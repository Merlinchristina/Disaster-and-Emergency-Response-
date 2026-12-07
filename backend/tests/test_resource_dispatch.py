import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi import HTTPException
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

import dispatch_api
import main
from dispatch_api import (
    AssignmentStatusRequest,
    ConfirmRequest,
    IncidentDemandOverride,
    OptimizeRequest,
    confirm_recommendations,
    get_assignments,
    get_latest_recommendations,
    optimize_resources,
    update_assignment_status,
)
from resource_optimizer import (
    Candidate,
    Demand,
    GAConfig,
    _fitness,
    _repair,
    baseline_allocate,
    build_demands,
    evaluate_strategies,
    genetic_allocate,
)


class GeneticAlgorithmTests(unittest.TestCase):
    def test_priority_first_baseline_and_partial_allocation(self):
        demands = [
            Demand(1, "Low flood", "Low", "Ambulance", 2, "test"),
            Demand(2, "Critical flood", "Critical", "Ambulance", 3, "test"),
        ]
        resources = [
            {
                "id": 10,
                "name": "Two ambulances",
                "resource_type": "Ambulance",
                "quantity": 3,
            }
        ]
        allocations = baseline_allocate(demands, resources)
        self.assertEqual(allocations, [
            {
                "incident_id": 2,
                "incident_title": "Critical flood",
                "severity": "Critical",
                "resource_id": 10,
                "resource_name": "Two ambulances",
                "resource_type": "Ambulance",
                "quantity": 3,
            }
        ])

    def test_ga_compatibility_capacity_and_partial_demand_constraints(self):
        demands = [
            Demand(1, "Fire", "High", "Fire Truck", 4, "test"),
            Demand(2, "Flood", "Critical", "Ambulance", 5, "test"),
        ]
        resources = [
            {"id": 1, "name": "Unit A", "resource_type": "Fire Truck", "quantity": 2},
            {"id": 2, "name": "Unit B", "resource_type": "Ambulance", "quantity": 3},
            {"id": 3, "name": "Maintenance unit", "resource_type": "Ambulance", "quantity": 0},
        ]
        allocations = genetic_allocate(
            demands,
            resources,
            GAConfig(population_size=8, generations=5, random_seed=11),
        )
        self.assertTrue(allocations)
        self.assertTrue(all(item["quantity"] > 0 for item in allocations))
        for demand in demands:
            self.assertLessEqual(
                sum(
                    item["quantity"]
                    for item in allocations
                    if item["incident_id"] == demand.incident_id
                ),
                demand.quantity,
            )
        for resource in resources:
            self.assertLessEqual(
                sum(
                    item["quantity"]
                    for item in allocations
                    if item["resource_id"] == resource["id"]
                ),
                resource["quantity"],
            )
        for item in allocations:
            resource = next(row for row in resources if row["id"] == item["resource_id"])
            self.assertEqual(resource["resource_type"], item["resource_type"])

    def test_repair_preserves_higher_severity_when_capacity_is_exceeded(self):
        demands = [
            Demand(1, "Low", "Low", "Ambulance", 4, "test"),
            Demand(2, "Critical", "Critical", "Ambulance", 4, "test"),
        ]
        resources = [
            {"id": 1, "name": "Only unit", "resource_type": "Ambulance", "quantity": 3}
        ]
        genes = _repair(
            [2, 2],
            demands,
            resources,
            [Candidate(0, 0), Candidate(1, 0)],
            __import__("random").Random(4),
        )
        self.assertEqual(genes, [1, 2])

    def test_fitness_prefers_fairer_coverage_between_equal_priority_incidents(self):
        demands = [
            Demand(1, "High A", "High", "Ambulance", 4, "test"),
            Demand(2, "High B", "High", "Ambulance", 4, "test"),
        ]
        candidates = [Candidate(0, 0), Candidate(1, 0)]
        concentrated = _fitness([4, 0], demands, candidates)
        fair = _fitness([2, 2], demands, candidates)
        self.assertGreater(fair, concentrated)

    def test_fixed_seed_is_reproducible_and_strategies_share_scenario(self):
        demands = [
            Demand(1, "Flood", "Critical", "Rescue Team", 4, "test"),
            Demand(2, "Fire", "High", "Rescue Team", 2, "test"),
        ]
        resources = [
            {"id": 7, "name": "Rescue A", "resource_type": "Rescue Team", "quantity": 3},
            {"id": 8, "name": "Rescue B", "resource_type": "Rescue Team", "quantity": 2},
        ]
        config = GAConfig(population_size=8, generations=6, random_seed=19)
        first = genetic_allocate(demands, resources, config)
        second = genetic_allocate(demands, resources, config)
        self.assertEqual(first, second)
        comparison = evaluate_strategies(demands, resources, config)
        baseline = comparison["baseline"]
        ga = comparison["genetic_algorithm"]
        self.assertEqual(
            baseline["summary"]["demand_units"],
            ga["summary"]["demand_units"],
        )
        self.assertEqual(
            baseline["summary"]["available_capacity_units"],
            ga["summary"]["available_capacity_units"],
        )

    def test_defaults_and_operator_override_are_explicit(self):
        incident = {
            "id": 1,
            "title": "Flood",
            "disaster_type": "Flood",
            "severity": "Critical",
        }
        assumed = build_demands([incident])
        self.assertTrue(all("assumed" in item.basis.lower() for item in assumed))
        overridden = build_demands([incident], {1: {"Ambulance": 7}})
        self.assertEqual([(item.resource_type, item.quantity) for item in overridden], [
            ("Ambulance", 7)
        ])
        with self.assertRaises(ValidationError):
            IncidentDemandOverride(
                incident_id=1,
                requirements=[
                    {"resource_type": "Ambulance", "quantity": 1},
                    {"resource_type": "Ambulance", "quantity": 2},
                ],
            )


class DispatchApiTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temporary.name) / "dispatch-test.db"
        self.original_dispatch_path = dispatch_api.DB_PATH
        self.original_main_path = main.DB_PATH
        dispatch_api.DB_PATH = self.database_path
        main.DB_PATH = self.database_path
        connection = sqlite3.connect(self.database_path)
        try:
            connection.executescript(
                """
                CREATE TABLE incidents (
                    id INTEGER PRIMARY KEY, title TEXT NOT NULL,
                    disaster_type TEXT NOT NULL, location TEXT NOT NULL,
                    severity TEXT NOT NULL, description TEXT DEFAULT '',
                    status TEXT DEFAULT 'Reported', created_at TEXT NOT NULL
                );
                CREATE TABLE resources (
                    id INTEGER PRIMARY KEY, name TEXT NOT NULL,
                    resource_type TEXT NOT NULL, location TEXT NOT NULL,
                    quantity INTEGER NOT NULL, status TEXT NOT NULL
                );
                INSERT INTO incidents VALUES
                    (1, 'Critical flood', 'Flood', 'Chennai', 'Critical', '', 'Reported', '2026-01-01'),
                    (2, 'High fire', 'Fire', 'Madurai', 'High', '', 'Responding', '2026-01-01'),
                    (3, 'Resolved flood', 'Flood', 'Coimbatore', 'Critical', '', 'Resolved', '2026-01-01');
                INSERT INTO resources VALUES
                    (1, 'Ambulance pair', 'Ambulance', 'Chennai', 2, 'Available'),
                    (2, 'Rescue pair', 'Rescue Team', 'Chennai', 2, 'Available'),
                    (3, 'Medical unit', 'Medical Team', 'Madurai', 2, 'Available'),
                    (4, 'Relief supplies', 'Relief Supplies', 'Chennai', 4, 'Available'),
                    (5, 'Fire truck', 'Fire Truck', 'Madurai', 2, 'Available'),
                    (6, 'Maintenance ambulance', 'Ambulance', 'Chennai', 20, 'Maintenance');
                """
            )
            dispatch_api.initialize_dispatch_tables(connection)
        finally:
            connection.close()

    def tearDown(self):
        dispatch_api.DB_PATH = self.original_dispatch_path
        main.DB_PATH = self.original_main_path
        self.temporary.cleanup()

    def _optimize(self):
        return optimize_resources(
            OptimizeRequest(population_size=8, generations=5, random_seed=31)
        )

    def test_optimize_persists_recommendations_and_latest_run(self):
        result = self._optimize()
        self.assertGreater(result["run_id"], 0)
        self.assertFalse(result["travel_costs_used"])
        self.assertTrue(result["recommendations"])
        self.assertEqual(
            result["comparison"]["baseline"]["demand_units"],
            result["comparison"]["genetic_algorithm"]["demand_units"],
        )
        latest = get_latest_recommendations()
        self.assertEqual(latest["run"]["id"], result["run_id"])
        self.assertEqual(
            [item["id"] for item in latest["recommendations"]],
            [item["id"] for item in result["recommendations"]],
        )
        self.assertNotIn(3, [item["incident_id"] for item in result["demand"]])

        latest_run = dispatch_api.get_latest_run()
        self.assertEqual(latest_run["id"], result["run_id"])
        self.assertIn("configuration", latest_run)

    def test_confirm_is_transactional_and_prevents_duplicate_or_overallocation(self):
        first_run = self._optimize()
        second_run = self._optimize()
        first = next(
            item for item in first_run["recommendations"] if item["resource_id"] == 1
        )
        stale = next(
            item for item in second_run["recommendations"] if item["resource_id"] == 1
        )
        confirmed = confirm_recommendations(
            ConfirmRequest(recommendation_ids=[first["id"]])
        )
        self.assertEqual(confirmed["confirmed_count"], 1)
        with self.assertRaises(HTTPException) as repeated:
            confirm_recommendations(ConfirmRequest(recommendation_ids=[first["id"]]))
        self.assertEqual(repeated.exception.status_code, 409)
        with self.assertRaises(HTTPException) as stale_error:
            confirm_recommendations(ConfirmRequest(recommendation_ids=[stale["id"]]))
        self.assertEqual(stale_error.exception.status_code, 409)
        self.assertEqual(len(get_assignments()), 1)
        inventory = {item["id"]: item for item in main.list_resources()}
        self.assertEqual(
            inventory[1]["quantity"],
            inventory[1]["available_quantity"] + inventory[1]["allocated_quantity"],
        )
        self.assertEqual(inventory[1]["status"], "Available")

    def test_confirmation_rolls_back_all_selected_recommendations_on_failure(self):
        result = self._optimize()
        recommendation_id = result["recommendations"][0]["id"]
        with self.assertRaises(HTTPException) as missing:
            confirm_recommendations(
                ConfirmRequest(recommendation_ids=[recommendation_id, 999999])
            )
        self.assertEqual(missing.exception.status_code, 404)
        self.assertEqual(get_assignments(), [])
        latest = get_latest_recommendations()
        self.assertEqual(
            next(
                item["status"]
                for item in latest["recommendations"]
                if item["id"] == recommendation_id
            ),
            "Recommended",
        )

    def test_assignment_lifecycle_releases_reserved_capacity_and_rejects_bad_ids(self):
        recommendation = self._optimize()["recommendations"][0]
        assignment = confirm_recommendations(
            ConfirmRequest(recommendation_ids=[recommendation["id"]])
        )["assignments"][0]
        reserved = main.dashboard()["resources_available"]
        self.assertEqual(reserved, 12 - assignment["quantity"])
        in_transit = update_assignment_status(
            assignment["id"], AssignmentStatusRequest(status="In Transit")
        )
        self.assertEqual(in_transit["status"], "In Transit")
        completed = update_assignment_status(
            assignment["id"], AssignmentStatusRequest(status="Completed")
        )
        self.assertEqual(completed["status"], "Completed")
        self.assertEqual(main.dashboard()["resources_available"], 12)
        with self.assertRaises(HTTPException) as terminal:
            update_assignment_status(
                assignment["id"], AssignmentStatusRequest(status="In Transit")
            )
        self.assertEqual(terminal.exception.status_code, 409)
        with self.assertRaises(HTTPException) as missing:
            update_assignment_status(
                999999, AssignmentStatusRequest(status="Completed")
            )
        self.assertEqual(missing.exception.status_code, 404)

    def test_request_validation_rejects_duplicate_ids_and_out_of_range_ga_config(self):
        with self.assertRaises(ValidationError):
            ConfirmRequest(recommendation_ids=[1, 1])
        with self.assertRaises(ValidationError):
            OptimizeRequest(population_size=2)
        with self.assertRaises(ValidationError):
            OptimizeRequest(mutation_rate=1.2)
        with self.assertRaises(ValidationError):
            OptimizeRequest(population_size=4, elite_count=4)
        with self.assertRaises(ValidationError):
            OptimizeRequest(population_size=4, tournament_size=5)

    def test_operator_overrides_replace_assumed_demand_and_unknown_ids_fail(self):
        request = OptimizeRequest(
            population_size=8,
            generations=5,
            demand_overrides=[
                {
                    "incident_id": 1,
                    "requirements": [{"resource_type": "Ambulance", "quantity": 1}],
                }
            ],
        )
        result = optimize_resources(request)
        override = next(item for item in result["demand"] if item["incident_id"] == 1)
        self.assertEqual(override["quantity"], 1)
        self.assertIn("Operator-supplied", override["basis"])
        with self.assertRaises(HTTPException) as unknown:
            optimize_resources(
                OptimizeRequest(
                    demand_overrides=[
                        {
                            "incident_id": 999,
                            "requirements": [
                                {"resource_type": "Ambulance", "quantity": 1}
                            ],
                        }
                    ]
                )
            )
        self.assertEqual(unknown.exception.status_code, 404)

    def test_active_resource_status_cannot_hide_confirmed_partial_assignments(self):
        result = self._optimize()
        recommendation = next(
            item for item in result["recommendations"] if item["resource_id"] == 1
        )
        confirm_recommendations(ConfirmRequest(recommendation_ids=[recommendation["id"]]))
        with self.assertRaises(HTTPException) as conflict:
            main.update_resource_status(
                1, main.ResourceStatusUpdate(status="Dispatched")
            )
        self.assertEqual(conflict.exception.status_code, 409)
        with self.assertRaises(HTTPException) as active_incident:
            main.update_incident_status(1, main.IncidentStatusUpdate(status="Resolved"))
    def test_recommendations_and_assignments_enriched_with_risk_zones(self):
        result = self._optimize()
        recommendations = result["recommendations"]
        self.assertTrue(len(recommendations) > 0)
        # Verify that risk keys exist in recommendations
        for rec in recommendations:
            self.assertIn("risk_level", rec)
            self.assertIn("risk_label", rec)
            self.assertIn("risk_zone_name", rec)

        # Confirm a recommendation and check assignments enrichment
        first_rec = recommendations[0]
        confirm_res = confirm_recommendations(ConfirmRequest(recommendation_ids=[first_rec["id"]]))
        self.assertEqual(confirm_res["confirmed_count"], 1)

        assignments = get_assignments()
        self.assertTrue(len(assignments) > 0)
        first_assign = assignments[0]
        self.assertIn("risk_level", first_assign)
        self.assertIn("risk_label", first_assign)
        self.assertIn("risk_zone_name", first_assign)


if __name__ == "__main__":
    unittest.main()

