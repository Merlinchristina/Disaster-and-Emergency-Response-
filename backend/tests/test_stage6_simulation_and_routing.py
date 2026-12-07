"""Stage 6 tests: routing engine calculations, blocked-segment avoidance, OSRM/safe alternatives, and statewide simulations."""

from __future__ import annotations

import unittest
from pathlib import Path

from backend.routing_engine import (
    haversine_distance_m,
    point_distance_to_segment_m,
    path_intersects_blockage,
    select_safe_alternative_route,
)
from backend.resource_optimizer import GAConfig, build_demands, evaluate_strategies
from scripts.evaluate_resource_allocation import SCENARIOS


class Stage6RoutingAndSimulationTests(unittest.TestCase):
    def test_haversine_distance_accuracy(self):
        # Distance between Chennai (13.0827, 80.2707) and Tambaram (12.9249, 80.1000) is ~25-27 km
        dist = haversine_distance_m(13.0827, 80.2707, 12.9249, 80.1000)
        self.assertGreater(dist, 24000)
        self.assertLess(dist, 28000)

    def test_point_distance_to_segment_detects_proximity(self):
        # Line from (13.0, 80.0) to (13.0, 80.2)
        # Point at (13.0001, 80.1) is roughly 11 meters away
        dist = point_distance_to_segment_m(13.0001, 80.1, 13.0, 80.0, 13.0, 80.2)
        self.assertLess(dist, 20.0)

        # Point at (13.05, 80.1) is roughly 5.5 km away
        dist_far = point_distance_to_segment_m(13.05, 80.1, 13.0, 80.0, 13.0, 80.2)
        self.assertGreater(dist_far, 5000.0)

    def test_path_intersects_blockage_identifies_conflict(self):
        polyline = [
            (80.0000, 13.0000),
            (80.1000, 13.0000),
            (80.2000, 13.0000),
        ]
        # Direct blockage on the segment
        self.assertTrue(path_intersects_blockage(polyline, 13.0002, 80.0500, buffer_radius_m=75.0))
        # Distant blockage not intersecting the segment
        self.assertFalse(path_intersects_blockage(polyline, 13.0100, 80.0500, buffer_radius_m=75.0))

    def test_select_safe_alternative_route_filters_blocked_candidate(self):
        # Candidate 1 passes straight through blockage at (13.0001, 80.0500)
        candidate_blocked = {
            "distance": 22000.0,
            "duration": 1800.0,
            "geometry": {
                "type": "LineString",
                "coordinates": [
                    [80.0000, 13.0000],
                    [80.1000, 13.0000],
                ],
            },
        }
        # Candidate 2 bypasses north via 13.0200
        candidate_clear = {
            "distance": 25000.0,
            "duration": 2100.0,
            "geometry": {
                "type": "LineString",
                "coordinates": [
                    [80.0000, 13.0000],
                    [80.0500, 13.0200],
                    [80.1000, 13.0000],
                ],
            },
        }
        confirmed_blockages = [
            {
                "id": 42,
                "latitude": 13.0001,
                "longitude": 80.0500,
            }
        ]

        # Should skip candidate_blocked and select candidate_clear
        chosen = select_safe_alternative_route(
            [candidate_blocked, candidate_clear],
            confirmed_blockages,
            buffer_radius_m=75.0,
        )
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen["distance_m"], 25000.0)
        self.assertEqual(chosen["avoided_blockage_ids"], [42])

    def test_select_safe_alternative_route_returns_none_if_all_blocked(self):
        candidate_blocked = {
            "distance": 22000.0,
            "duration": 1800.0,
            "geometry": {
                "type": "LineString",
                "coordinates": [
                    [80.0000, 13.0000],
                    [80.1000, 13.0000],
                ],
            },
        }
        confirmed_blockages = [
            {
                "id": 10,
                "latitude": 13.0001,
                "longitude": 80.0500,
            }
        ]
        chosen = select_safe_alternative_route([candidate_blocked], confirmed_blockages)
        self.assertIsNone(chosen)

    def test_tamil_nadu_statewide_simulation_evaluation(self):
        scenario = SCENARIOS["Tamil Nadu multi-district simulated scenario"]
        config = GAConfig(population_size=30, generations=20, random_seed=42)
        results = evaluate_strategies(
            build_demands(scenario["incidents"]),
            scenario["resources"],
            config,
        )
        self.assertIn("baseline", results)
        self.assertIn("genetic_algorithm", results)
        baseline = results["baseline"]["summary"]
        ga = results["genetic_algorithm"]["summary"]

        self.assertEqual(baseline["available_capacity_units"], 37)
        self.assertEqual(ga["available_capacity_units"], 37)
        self.assertGreaterEqual(baseline["allocated_units"], 0)
        self.assertGreaterEqual(ga["allocated_units"], 0)
        self.assertLessEqual(baseline["allocated_units"], baseline["available_capacity_units"])
        self.assertLessEqual(ga["allocated_units"], ga["available_capacity_units"])


if __name__ == "__main__":
    unittest.main()
