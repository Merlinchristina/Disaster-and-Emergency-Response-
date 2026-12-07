#!/usr/bin/env python3
"""Run repeatable simulated baseline-versus-GA dispatch scenarios."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.resource_optimizer import (  # noqa: E402
    GAConfig,
    build_demands,
    evaluate_strategies,
)

REPORT_PATH = ROOT / "reports" / "resource_allocation_evaluation.md"


SCENARIOS: dict[str, dict[str, Any]] = {
    "Scarce mixed-response simulation": {
        "incidents": [
            {
                "id": 1,
                "title": "Critical flood",
                "disaster_type": "Flood",
                "severity": "Critical",
            },
            {
                "id": 2,
                "title": "High fire",
                "disaster_type": "Fire",
                "severity": "High",
            },
            {
                "id": 3,
                "title": "High flood",
                "disaster_type": "Flood",
                "severity": "High",
            },
        ],
        "resources": [
            {"id": 1, "name": "Ambulance", "resource_type": "Ambulance", "quantity": 3},
            {"id": 2, "name": "Rescue team", "resource_type": "Rescue Team", "quantity": 3},
            {"id": 3, "name": "Medical team", "resource_type": "Medical Team", "quantity": 2},
            {"id": 4, "name": "Relief supplies", "resource_type": "Relief Supplies", "quantity": 3},
            {"id": 5, "name": "Fire truck", "resource_type": "Fire Truck", "quantity": 2},
        ],
    },
    "Adequate mixed-response simulation": {
        "incidents": [
            {
                "id": 1,
                "title": "Critical cyclone",
                "disaster_type": "Cyclone",
                "severity": "Critical",
            },
            {
                "id": 2,
                "title": "High accident",
                "disaster_type": "Accident",
                "severity": "High",
            },
            {
                "id": 3,
                "title": "Medium fire",
                "disaster_type": "Fire",
                "severity": "Medium",
            },
        ],
        "resources": [
            {"id": 11, "name": "Ambulances", "resource_type": "Ambulance", "quantity": 20},
            {"id": 12, "name": "Rescue teams", "resource_type": "Rescue Team", "quantity": 20},
            {"id": 13, "name": "Medical teams", "resource_type": "Medical Team", "quantity": 20},
            {"id": 14, "name": "Relief supplies", "resource_type": "Relief Supplies", "quantity": 20},
            {"id": 15, "name": "Fire trucks", "resource_type": "Fire Truck", "quantity": 20},
        ],
    },
    "Tamil Nadu multi-district simulated scenario": {
        "incidents": [
            {
                "id": 101,
                "title": "Chennai North severe inundation and coastal storm surge",
                "disaster_type": "Flood",
                "severity": "Critical",
                "latitude": 13.1200,
                "longitude": 80.2900,
            },
            {
                "id": 102,
                "title": "Cuddalore coastal storm surge and river flooding",
                "disaster_type": "Flood",
                "severity": "Critical",
                "latitude": 11.7500,
                "longitude": 79.7600,
            },
            {
                "id": 103,
                "title": "Madurai Vaigai riverbank waterlogging",
                "disaster_type": "Flood",
                "severity": "High",
                "latitude": 9.9252,
                "longitude": 78.1198,
            },
            {
                "id": 104,
                "title": "Tiruchirappalli transit hub vehicle collision and fire",
                "disaster_type": "Accident",
                "severity": "High",
                "latitude": 10.7905,
                "longitude": 78.7047,
            },
            {
                "id": 105,
                "title": "Coimbatore peri-urban power transformer fire",
                "disaster_type": "Fire",
                "severity": "Medium",
                "latitude": 11.0168,
                "longitude": 76.9558,
            },
        ],
        "resources": [
            {"id": 201, "name": "Chennai SDRF Response Unit", "resource_type": "Rescue Team", "quantity": 6},
            {"id": 202, "name": "Chennai Regional Ambulance Fleet", "resource_type": "Ambulance", "quantity": 8},
            {"id": 203, "name": "Cuddalore District Rescue Team", "resource_type": "Rescue Team", "quantity": 4},
            {"id": 204, "name": "Madurai Medical Assistance Unit", "resource_type": "Medical Team", "quantity": 5},
            {"id": 205, "name": "Trichy Fire & Emergency Station", "resource_type": "Fire Truck", "quantity": 4},
            {"id": 206, "name": "TN State Emergency Relief Supplies Hub", "resource_type": "Relief Supplies", "quantity": 10},
        ],
    },
}


def render_report(results: dict[str, Any], config: GAConfig) -> str:
    lines = [
        "# Genetic Algorithm resource-allocation evaluation",
        "",
        "## Scope and assumptions",
        "",
        "This report evaluates deterministic **simulated scenarios only**; it does not describe real emergency-response outcomes.",
        "Only active incidents and resources marked Available are considered. A demand can receive compatible resource types only;",
        "partial quantities are allowed. The baseline processes severity priority (Critical, High, Medium, Low), then incident ID,",
        "and consumes matching resources in ID order. The GA uses the same scenario and resource capacities.",
        "",
        "When an incident has no operator-supplied requirement, demand comes from the transparent incident-type profiles in",
        "`backend/resource_optimizer.py`, scaled by severity (Low 1x, Medium 1x, High 2x, Critical 3x). These are project planning",
        "assumptions—not verified field requirements. API demand overrides replace the default profile for that incident.",
        "",
        "The chromosome is an integer allocation matrix indexed by incident/resource demand and compatible resource record.",
        "Priority-first allocation seeds the population. Tournament selection, one-point crossover, bounded add/remove mutation,",
        "constraint repair, and one-member elitism generate/evolve feasible candidates. The fitness is lexicographic: allocated",
        "units at Critical, High, Medium, then Low severity; then max-min incident fulfillment within each severity tier; then",
        "completed demand lines. This ordering avoids arbitrary scalar weights and prioritizes severity before lower-priority units.",
        "Repair caps every demand line and each resource capacity; incompatible pairs have no chromosome gene.",
        "",
        "No coordinates, validated route engine, or supplied travel-cost matrix exists in this project. Locations remain display",
        "text only; neither method computes or reports travel distance or cost.",
        "",
        "## GA configuration",
        "",
        f"- Population: {config.population_size}",
        f"- Generations: {config.generations}",
        f"- Mutation rate: {config.mutation_rate}",
        f"- Crossover rate: {config.crossover_rate}",
        f"- Elitism: {config.elite_count} candidate(s)",
        f"- Tournament selection size: {config.tournament_size}",
        f"- Random seed: {config.random_seed}",
        "",
        "## Simulated scenario results",
        "",
    ]
    for name, result in results.items():
        scenario = SCENARIOS[name]
        demands = build_demands(scenario["incidents"])
        lines.extend(
            [
                f"### {name}",
                "",
                f"- Active simulated incidents: {len(scenario['incidents'])}",
                f"- Demand lines: {len(demands)}; total assumed demand: {sum(item.quantity for item in demands)} units",
                f"- Simulated available capacity: {sum(item['quantity'] for item in scenario['resources'])} units",
                "",
                "| Strategy | Overall fulfilled | Critical/high fulfilled | Resource utilization | Runtime |",
                "|---|---:|---:|---:|---:|",
            ]
        )
        for strategy in ("baseline", "genetic_algorithm"):
            payload = result[strategy]
            summary = payload["summary"]
            lines.append(
                f"| {strategy.replace('_', ' ').title()} | "
                f"{summary['allocated_units']}/{summary['demand_units']} "
                f"({summary['demand_fulfillment_percent']:.1f}%) | "
                f"{summary['high_critical_allocated_units']}/"
                f"{summary['high_critical_demand_units']} "
                f"({summary['high_critical_fulfillment_percent']:.1f}%) | "
                f"{summary['resource_utilization_percent']:.1f}% | "
                f"{summary['execution_time_ms']:.3f} ms |"
            )
        lines.extend(["", "**Unmet demand by strategy:**"])
        for strategy in ("baseline", "genetic_algorithm"):
            unmet = result[strategy]["summary"]["unmet_demand"]
            if not unmet:
                lines.append(f"- {strategy.replace('_', ' ').title()}: none.")
            else:
                details = "; ".join(
                    f"{item['incident_title']} ({item['severity']}) {item['resource_type']}: "
                    f"{item['unmet']} of {item['requested']} unmet"
                    for item in unmet
                )
                lines.append(f"- {strategy.replace('_', ' ').title()}: {details}.")
        baseline_summary = result["baseline"]["summary"]
        ga_summary = result["genetic_algorithm"]["summary"]
        if (
            baseline_summary["allocated_units"] == ga_summary["allocated_units"]
            and baseline_summary["high_critical_allocated_units"]
            == ga_summary["high_critical_allocated_units"]
        ):
            lines.append(
                "The GA matched the baseline's overall and high/critical fulfillment "
                "for this scenario; it did not improve either measure."
            )
        elif ga_summary["allocated_units"] > baseline_summary["allocated_units"]:
            lines.append("The GA allocated more units than the baseline in this scenario.")
        else:
            lines.append("The baseline allocated more units than the GA in this scenario.")
        lines.append("")

    lines.extend(
        [
            "## Interpretation and limitations",
            "",
            "These results compare algorithm behavior on the listed synthetic scenarios only. The GA is not claimed to be",
            "superior unless its measured fulfillment results exceed the baseline for the same scenario. This is a small",
            "constraint problem without travel costs; measured runtime includes local Python execution and varies by machine.",
            "Defaults and location-free assignments are not suitable for real dispatch until operators verify demand, resource",
            "readiness, and travel/routing information.",
            "",
            "## API and operation",
            "",
            "- `POST /api/dispatch/optimize`: persist a GA run, recommendations, and a same-input priority-first comparison.",
            "- `GET /api/dispatch/recommendations`: retrieve the latest saved run and its unconfirmed/confirmed recommendations.",
            "- `POST /api/dispatch/confirm`: transactionally confirm selected recommendation IDs after rechecking capacity.",
            "- `GET /api/dispatch/assignments`: list persisted assignments.",
            "- `PATCH /api/dispatch/assignments/{assignment_id}/status`: progress an assignment through In Transit, Completed, or Cancelled.",
            "",
            "Start from the repository root:",
            "",
            "```powershell",
            "cd .\\backend",
            ".\\venv\\Scripts\\python.exe -m uvicorn main:app --reload --host 127.0.0.1 --port 8000",
            "# In a second terminal:",
            "cd .\\frontend",
            "npm run dev",
            "```",
            "",
            "Run the reproducible simulated evaluation and backend tests from the repository root:",
            "",
            "```powershell",
            ".\\backend\\venv\\Scripts\\python.exe .\\scripts\\evaluate_resource_allocation.py",
            ".\\backend\\venv\\Scripts\\python.exe -m unittest discover -s .\\backend\\tests -v",
            "```",
        ]
    )
    return "\n".join(lines)


def main() -> None:
    config = GAConfig()
    results = {}
    for name, scenario in SCENARIOS.items():
        results[name] = evaluate_strategies(
            build_demands(scenario["incidents"]),
            scenario["resources"],
            config,
        )
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    report = render_report(results, config)
    if REPORT_PATH.is_file():
        previous_report = REPORT_PATH.read_text(encoding="utf-8")
        validation_heading = "## Validation performed"
        if validation_heading in previous_report:
            report += "\n" + validation_heading + previous_report.split(
                validation_heading, 1
            )[1]
    REPORT_PATH.write_text(report, encoding="utf-8")
    print(
        json.dumps(
            {
                name: {
                    strategy: value["summary"]
                    for strategy, value in result.items()
                }
                for name, result in results.items()
            },
            indent=2,
        )
    )
    print(f"Report written to {REPORT_PATH.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
