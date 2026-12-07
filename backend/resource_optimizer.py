"""Feasibility-preserving genetic and priority-first resource allocation."""

from __future__ import annotations

import random
import time
from dataclasses import dataclass
from typing import Any


SEVERITY_ORDER = ("Critical", "High", "Medium", "Low")

DEFAULT_DEMANDS: dict[str, dict[str, int]] = {
    "Flood": {
        "Rescue Team": 2,
        "Ambulance": 1,
        "Medical Team": 1,
        "Relief Supplies": 2,
    },
    "Earthquake": {
        "Rescue Team": 2,
        "Ambulance": 1,
        "Medical Team": 1,
        "Relief Supplies": 2,
        "Fire Truck": 1,
    },
    "Fire": {
        "Fire Truck": 2,
        "Ambulance": 1,
        "Medical Team": 1,
        "Rescue Team": 1,
    },
    "Cyclone": {
        "Rescue Team": 2,
        "Ambulance": 1,
        "Medical Team": 1,
        "Relief Supplies": 2,
    },
    "Landslide": {
        "Rescue Team": 2,
        "Ambulance": 1,
        "Medical Team": 1,
        "Fire Truck": 1,
    },
    "Accident": {"Ambulance": 2, "Fire Truck": 1, "Medical Team": 1},
    "Other": {"Rescue Team": 1, "Ambulance": 1},
}

SEVERITY_MULTIPLIER = {"Low": 1, "Medium": 1, "High": 2, "Critical": 3}
DEFAULT_DEMAND_BASIS = (
    "Assumed planning demand by incident type, scaled by severity; "
    "not an operator-verified or real operational requirement."
)


@dataclass(frozen=True)
class Demand:
    incident_id: int
    incident_title: str
    severity: str
    resource_type: str
    quantity: int
    basis: str


@dataclass(frozen=True)
class Candidate:
    demand_index: int
    resource_index: int


@dataclass(frozen=True)
class GAConfig:
    population_size: int = 40
    generations: int = 50
    mutation_rate: float = 0.1
    random_seed: int = 42
    crossover_rate: float = 0.8
    elite_count: int = 1
    tournament_size: int = 3


def build_demands(
    incidents: list[dict[str, Any]],
    overrides: dict[int, dict[str, int]] | None = None,
) -> list[Demand]:
    overrides = overrides or {}
    demands: list[Demand] = []
    for incident in sorted(
        incidents,
        key=lambda row: (SEVERITY_ORDER.index(row["severity"]), row["id"]),
    ):
        incident_id = incident["id"]
        if incident_id in overrides:
            requested = overrides[incident_id]
            basis = "Operator-supplied demand for this optimization run."
        else:
            profile = DEFAULT_DEMANDS.get(incident["disaster_type"], DEFAULT_DEMANDS["Other"])
            multiplier = SEVERITY_MULTIPLIER[incident["severity"]]
            requested = {
                resource_type: quantity * multiplier
                for resource_type, quantity in profile.items()
            }
            basis = DEFAULT_DEMAND_BASIS
        for resource_type in sorted(requested):
            quantity = requested[resource_type]
            if quantity > 0:
                demands.append(
                    Demand(
                        incident_id=incident_id,
                        incident_title=incident["title"],
                        severity=incident["severity"],
                        resource_type=resource_type,
                        quantity=quantity,
                        basis=basis,
                    )
                )
    return demands


def _allocation_rows(
    demands: list[Demand],
    resources: list[dict[str, Any]],
    candidates: list[Candidate],
    genes: list[int],
) -> list[dict[str, Any]]:
    rows = []
    for candidate, quantity in zip(candidates, genes):
        if quantity <= 0:
            continue
        demand = demands[candidate.demand_index]
        resource = resources[candidate.resource_index]
        rows.append(
            {
                "incident_id": demand.incident_id,
                "incident_title": demand.incident_title,
                "severity": demand.severity,
                "resource_id": resource["id"],
                "resource_name": resource["name"],
                "resource_type": demand.resource_type,
                "quantity": quantity,
            }
        )
    return rows


def summarize_allocation(
    demands: list[Demand],
    resources: list[dict[str, Any]],
    allocations: list[dict[str, Any]],
    execution_time_ms: float,
) -> dict[str, Any]:
    allocated: dict[tuple[int, str], int] = {}
    for allocation in allocations:
        key = (allocation["incident_id"], allocation["resource_type"])
        allocated[key] = allocated.get(key, 0) + allocation["quantity"]

    total_demand = sum(demand.quantity for demand in demands)
    total_allocated = sum(allocation["quantity"] for allocation in allocations)
    priority_demands = sum(
        demand.quantity for demand in demands if demand.severity in {"Critical", "High"}
    )
    priority_allocated = sum(
        min(
            demand.quantity,
            allocated.get((demand.incident_id, demand.resource_type), 0),
        )
        for demand in demands
        if demand.severity in {"Critical", "High"}
    )
    by_resource: dict[int, int] = {}
    for allocation in allocations:
        resource_id = allocation["resource_id"]
        by_resource[resource_id] = by_resource.get(resource_id, 0) + allocation["quantity"]
    available_capacity = sum(resource["quantity"] for resource in resources)
    unmet = [
        {
            "incident_id": demand.incident_id,
            "incident_title": demand.incident_title,
            "severity": demand.severity,
            "resource_type": demand.resource_type,
            "requested": demand.quantity,
            "allocated": min(
                demand.quantity,
                allocated.get((demand.incident_id, demand.resource_type), 0),
            ),
            "unmet": max(
                0,
                demand.quantity
                - allocated.get((demand.incident_id, demand.resource_type), 0),
            ),
            "basis": demand.basis,
        }
        for demand in demands
        if allocated.get((demand.incident_id, demand.resource_type), 0) < demand.quantity
    ]
    return {
        "demand_units": total_demand,
        "allocated_units": total_allocated,
        "demand_fulfillment_percent": (
            100.0 * total_allocated / total_demand if total_demand else 100.0
        ),
        "high_critical_demand_units": priority_demands,
        "high_critical_allocated_units": priority_allocated,
        "high_critical_fulfillment_percent": (
            100.0 * priority_allocated / priority_demands if priority_demands else 100.0
        ),
        "unmet_demand": unmet,
        "resource_utilization_percent": (
            100.0 * total_allocated / available_capacity if available_capacity else 0.0
        ),
        "available_capacity_units": available_capacity,
        "execution_time_ms": round(execution_time_ms, 3),
        "allocation_count": len(allocations),
    }


def _priority_key(demand: Demand) -> tuple[int, int, str]:
    return (
        SEVERITY_ORDER.index(demand.severity),
        demand.incident_id,
        demand.resource_type,
    )


def baseline_allocate(
    demands: list[Demand], resources: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    remaining = [resource["quantity"] for resource in resources]
    allocations = []
    for demand_index in sorted(range(len(demands)), key=lambda i: _priority_key(demands[i])):
        demand = demands[demand_index]
        for resource_index, resource in sorted(
            enumerate(resources), key=lambda item: (item[1]["id"], item[1]["name"])
        ):
            if resource["resource_type"] != demand.resource_type:
                continue
            quantity = min(demand.quantity, remaining[resource_index])
            if quantity:
                allocations.append(
                    _allocation_rows(
                        demands,
                        resources,
                        [Candidate(demand_index, resource_index)],
                        [quantity],
                    )[0]
                )
                remaining[resource_index] -= quantity
            if remaining and sum(
                item["quantity"]
                for item in allocations
                if item["incident_id"] == demand.incident_id
                and item["resource_type"] == demand.resource_type
            ) >= demand.quantity:
                break
    return allocations


def _repair(
    genes: list[int],
    demands: list[Demand],
    resources: list[dict[str, Any]],
    candidates: list[Candidate],
    rng: random.Random,
) -> list[int]:
    repaired = [max(0, int(value)) for value in genes]
    by_demand: dict[int, list[int]] = {}
    by_resource: dict[int, list[int]] = {}
    for index, candidate in enumerate(candidates):
        by_demand.setdefault(candidate.demand_index, []).append(index)
        by_resource.setdefault(candidate.resource_index, []).append(index)

    for demand_index, indices in by_demand.items():
        excess = sum(repaired[index] for index in indices) - demands[demand_index].quantity
        rng.shuffle(indices)
        for index in indices:
            reduction = min(repaired[index], max(0, excess))
            repaired[index] -= reduction
            excess -= reduction

    demand_order = sorted(
        range(len(demands)),
        key=lambda index: (
            SEVERITY_ORDER.index(demands[index].severity),
            demands[index].incident_id,
        ),
    )
    demand_rank = {demand_index: rank for rank, demand_index in enumerate(demand_order)}
    for resource_index, indices in by_resource.items():
        excess = sum(repaired[index] for index in indices) - resources[resource_index]["quantity"]
        indices.sort(
            key=lambda index: (
                demand_rank[candidates[index].demand_index],
                candidates[index].demand_index,
            ),
            reverse=True,
        )
        for index in indices:
            reduction = min(repaired[index], max(0, excess))
            repaired[index] -= reduction
            excess -= reduction
    return repaired


def _fitness(
    genes: list[int], demands: list[Demand], candidates: list[Candidate]
) -> tuple[int | float, ...]:
    totals = [0] * len(demands)
    for candidate, quantity in zip(candidates, genes):
        totals[candidate.demand_index] += quantity
    score: list[int | float] = []
    allocated_by_severity: dict[str, int] = {}
    fairness_by_severity: dict[str, list[float]] = {}
    for severity in SEVERITY_ORDER:
        incident_requested: dict[int, int] = {}
        incident_allocated: dict[int, int] = {}
        severity_allocated = 0
        for index, demand in enumerate(demands):
            if demand.severity != severity:
                continue
            units = min(demand.quantity, totals[index])
            severity_allocated += units
            incident_requested[demand.incident_id] = (
                incident_requested.get(demand.incident_id, 0) + demand.quantity
            )
            incident_allocated[demand.incident_id] = (
                incident_allocated.get(demand.incident_id, 0) + units
            )
        allocated_by_severity[severity] = severity_allocated
        fairness_by_severity[severity] = sorted(
            incident_allocated[incident_id] / incident_requested[incident_id]
            for incident_id in incident_requested
        )
    score.extend(allocated_by_severity[severity] for severity in SEVERITY_ORDER)
    for severity in SEVERITY_ORDER:
        score.extend(fairness_by_severity[severity])
    complete_demands = sum(
        totals[index] >= demand.quantity for index, demand in enumerate(demands)
    )
    score.append(complete_demands)
    return tuple(score)


def genetic_allocate(
    demands: list[Demand],
    resources: list[dict[str, Any]],
    config: GAConfig = GAConfig(),
) -> list[dict[str, Any]]:
    if config.population_size < 4 or config.generations < 1:
        raise ValueError("Population size must be at least 4 and generations at least 1.")
    if not 0 <= config.mutation_rate <= 1:
        raise ValueError("Mutation rate must be between 0 and 1.")
    if not 0 <= config.crossover_rate <= 1:
        raise ValueError("Crossover rate must be between 0 and 1.")
    if not 1 <= config.elite_count < config.population_size:
        raise ValueError("Elite count must be at least 1 and smaller than population size.")
    if not 2 <= config.tournament_size <= config.population_size:
        raise ValueError("Tournament size must be between 2 and population size.")

    rng = random.Random(config.random_seed)
    candidates = [
        Candidate(demand_index, resource_index)
        for demand_index, demand in enumerate(demands)
        for resource_index, resource in enumerate(resources)
        if demand.resource_type == resource["resource_type"]
        and resource["quantity"] > 0
    ]
    if not candidates:
        return []

    baseline = baseline_allocate(demands, resources)
    resource_index_by_id = {
        resource["id"]: index for index, resource in enumerate(resources)
    }
    demand_index_by_key = {
        (demand.incident_id, demand.resource_type): index
        for index, demand in enumerate(demands)
    }
    seed = [0] * len(candidates)
    candidate_position = {
        (candidate.demand_index, candidate.resource_index): index
        for index, candidate in enumerate(candidates)
    }
    for allocation in baseline:
        demand_index = demand_index_by_key[
            (allocation["incident_id"], allocation["resource_type"])
        ]
        resource_index = resource_index_by_id[allocation["resource_id"]]
        seed[candidate_position[(demand_index, resource_index)]] += allocation["quantity"]

    population = [seed]
    while len(population) < config.population_size:
        genes = [0] * len(candidates)
        demand_order = list(range(len(demands)))
        rng.shuffle(demand_order)
        remaining = [resource["quantity"] for resource in resources]
        for demand_index in demand_order:
            demand = demands[demand_index]
            resource_order = [
                resource_index
                for resource_index, resource in enumerate(resources)
                if resource["resource_type"] == demand.resource_type
            ]
            rng.shuffle(resource_order)
            left = demand.quantity
            for resource_index in resource_order:
                amount = min(left, remaining[resource_index])
                if amount:
                    position = candidate_position[(demand_index, resource_index)]
                    genes[position] = amount
                    remaining[resource_index] -= amount
                    left -= amount
                if not left:
                    break
        population.append(_repair(genes, demands, resources, candidates, rng))

    def select() -> list[int]:
        contenders = rng.sample(population, k=config.tournament_size)
        return max(contenders, key=lambda genes: _fitness(genes, demands, candidates))

    for _ in range(config.generations):
        population.sort(key=lambda genes: _fitness(genes, demands, candidates), reverse=True)
        next_population = [
            genes[:] for genes in population[: config.elite_count]
        ]
        while len(next_population) < config.population_size:
            first, second = select(), select()
            if len(candidates) > 1 and rng.random() < config.crossover_rate:
                cut = rng.randrange(1, len(candidates))
                child = first[:cut] + second[cut:]
            else:
                child = first[:]
            for index in range(len(child)):
                if rng.random() < config.mutation_rate:
                    direction = 1 if rng.random() < 0.5 else -1
                    child[index] += direction * rng.randint(
                        1, max(1, demands[candidates[index].demand_index].quantity)
                    )
            next_population.append(_repair(child, demands, resources, candidates, rng))
        population = next_population

    best = max(population, key=lambda genes: _fitness(genes, demands, candidates))
    return _allocation_rows(demands, resources, candidates, best)


def evaluate_strategies(
    demands: list[Demand],
    resources: list[dict[str, Any]],
    config: GAConfig,
) -> dict[str, Any]:
    start = time.perf_counter()
    baseline = baseline_allocate(demands, resources)
    baseline_time = (time.perf_counter() - start) * 1000
    start = time.perf_counter()
    ga = genetic_allocate(demands, resources, config)
    ga_time = (time.perf_counter() - start) * 1000
    return {
        "baseline": {
            "allocations": baseline,
            "summary": summarize_allocation(demands, resources, baseline, baseline_time),
        },
        "genetic_algorithm": {
            "allocations": ga,
            "summary": summarize_allocation(demands, resources, ga, ga_time),
        },
    }
