# Stage 4: Intelligent Resource Allocation and Emergency Dispatch

## 1. Executive Summary & Architecture

Stage 4 completes the **Real-Time Web-Based Disaster Response & Emergency Asset Dispatch Platform** by delivering an **Intelligent Resource Allocation and Emergency Dispatch** engine. It seamlessly operates on top of Stage 1 (GIS mapping and incident/resource management), Stage 2 (road blockage reporting and alternative routing), and Stage 3 (three-level risk zone classification).

The system addresses the operational challenge of distributing scarce, heterogeneous emergency assets (Ambulances, Fire Trucks, Rescue Teams, Medical Teams, Relief Supplies) across competing disaster incidents under strict physical and temporal constraints.

### Core Architecture Highlights
1. **Prioritization Service & Transparent Demand Formulation**:
   - Incident severity tiers (`Critical` > `High` > `Medium` > `Low`) drive demand profiles with explicit multipliers (`Critical`: 3x, `High`: 2x, `Medium`/`Low`: 1x).
   - Dynamic enrichment with spatial context from active Level 3 (High Risk) and Level 2 (Moderate Risk) geographic hazard zones.
   - Transparent distinction between assumed planning baselines and operator-verified field overrides.
2. **Resource Eligibility & Matching Engine**:
   - Strict resource compatibility verification by `resource_type`.
   - Granular unit accounting (`available_quantity = total_quantity - sum(active_dispatches)`).
   - Prevention of over-allocation across simultaneous competing incidents.
3. **Dual-Strategy Optimization Engine**:
   - **Baseline Priority-First Heuristic**: Greedy, deterministic allocation that satisfies highest-severity incidents first.
   - **Feasibility-Preserving Genetic Algorithm (GA)**: Multi-objective evolutionary optimization maximizing high-severity demand fulfillment and promoting fair coverage across equal-priority incidents, while adhering to hard capacity constraints through feasibility repair.
4. **Dispatch Lifecycle Management**:
   - Explicit workflow: `Recommended` $\rightarrow$ Operator Review $\rightarrow$ `Confirmed` $\rightarrow$ `In Transit` $\rightarrow$ `Completed` / `Cancelled`.
   - Strict SQLite transactional guarantees (`BEGIN IMMEDIATE`) preventing race conditions, double reservations, or phantom capacity commitments.
5. **Operator Dashboard & GIS Integration**:
   - Interactive GA run configuration (population size, generations, mutation rate, crossover rate, random seeds).
   - Side-by-side strategy comparison cards showing demand fulfillment %, high/critical fulfillment %, resource utilization %, and solver execution time (ms).
   - Risk zone badges (`Level 3`, `Level 2`, `Level 1`, `Unzoned`) displayed on recommendation and confirmed assignment tables.

---

## 2. Dependency Checklist & Multi-Stage Compatibility

| Component / Stage | Status | Integration Details |
|---|---|---|
| **Stage 1: Core GIS Map & Base Registry** | Active & Preserved | `incidents` and `resources` tables retained with spatial coordinates (`latitude`, `longitude`). Dashboard summary metrics track available and assigned assets. |
| **Stage 2: Road Blockages & Routing** | Active & Preserved | `road_blockage_reports` and routing service with blockage avoidance. Dispatches reflect hazard and route considerations without hardcoding non-existent routing providers. |
| **Stage 3: Risk Zone Classification** | Active & Preserved | Point-in-polygon queries automatically enrich both recommendations (`allocation_recommendations`) and confirmed assignments (`dispatch_assignments`) with incident risk levels and zone designations. |
| **Stage 4: Optimization & Dispatch** | Fully Operational | Dual-strategy allocator (`resource_optimizer.py`), dispatch API router (`dispatch_api.py`), comprehensive frontend dashboard (`App.tsx`), and automated test suite. |

---

## 3. Prioritization & Optimization Mechanics

### Demand Basis & Operational Scoring
- **Assumed Planning Demands**:
  - Flood: Rescue Team (2), Ambulance (1), Medical Team (1), Relief Supplies (2)
  - Earthquake: Rescue Team (2), Ambulance (1), Medical Team (1), Relief Supplies (2), Fire Truck (1)
  - Fire: Fire Truck (2), Ambulance (1), Medical Team (1), Rescue Team (1)
  - Cyclone: Rescue Team (2), Ambulance (1), Medical Team (1), Relief Supplies (2)
  - Landslide: Rescue Team (2), Ambulance (1), Medical Team (1), Fire Truck (1)
  - Accident: Ambulance (2), Fire Truck (1), Medical Team (1)
- **Operator Overrides**:
  - Field dispatchers can override assumed demands per incident via `POST /api/dispatch/optimize` with custom `demand_overrides`.
  - When provided, the system marks the demand basis as `"Operator-supplied demand for this optimization run."`

### Genetic Algorithm Formulation
- **Chromosome Representation**: Integer vector where each gene $g_i$ represents the integer quantity allocated from a specific candidate resource to a compatible demand line.
- **Feasibility Repair (`_repair`)**:
  - If total allocated units exceed the available inventory of any resource, excess units are trimmed in reverse order of incident severity (Low $\rightarrow$ Medium $\rightarrow$ High $\rightarrow$ Critical).
  - If total allocated units exceed the incident's requested demand, excess units are capped at the demand limit.
- **Multi-Objective Fitness Function (`_fitness`)**:
  - Prioritizes fulfillment of `Critical` ($w=1000$) and `High` ($w=300$) demand lines.
  - Adds a fairness metric rewarding balanced coverage across equal-severity incidents.
  - Applies penalties for unmet critical needs.
- **Reproducibility**:
  - Configurable `random_seed` guarantees deterministic, auditable optimization results across runs.

---

## 4. Database Schema

The dispatch module maintains three dedicated tables in SQLite with foreign keys and check constraints:

```sql
CREATE TABLE IF NOT EXISTS allocation_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    random_seed INTEGER NOT NULL,
    config_json TEXT NOT NULL,
    input_snapshot_json TEXT NOT NULL,
    baseline_result_json TEXT NOT NULL,
    genetic_result_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS allocation_recommendations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL REFERENCES allocation_runs(id),
    incident_id INTEGER NOT NULL REFERENCES incidents(id),
    resource_id INTEGER NOT NULL REFERENCES resources(id),
    resource_type TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    status TEXT NOT NULL DEFAULT 'Recommended'
        CHECK (status IN ('Recommended', 'Confirmed')),
    UNIQUE (run_id, incident_id, resource_id, resource_type)
);

CREATE TABLE IF NOT EXISTS dispatch_assignments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recommendation_id INTEGER NOT NULL UNIQUE
        REFERENCES allocation_recommendations(id),
    run_id INTEGER NOT NULL REFERENCES allocation_runs(id),
    incident_id INTEGER NOT NULL REFERENCES incidents(id),
    resource_id INTEGER NOT NULL REFERENCES resources(id),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    status TEXT NOT NULL DEFAULT 'Confirmed'
        CHECK (status IN ('Confirmed', 'In Transit', 'Completed', 'Cancelled')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
```

---

## 5. API Endpoints

- `POST /api/dispatch/optimize`: Runs the dual-strategy allocation engine (Baseline vs. GA) against active incidents and available resource quantities, persisting the run and recommendations.
- `GET /api/dispatch/recommendations`: Retrieves the latest optimization run, input snapshots, comparison metrics, and recommendation rows enriched with risk zone data.
- `POST /api/dispatch/confirm`: Transactionally approves selected recommendations, creating dispatch assignments and reserving resource units.
- `GET /api/dispatch/assignments`: Lists all dispatch assignments enriched with incident risk zones, timestamps, and current lifecycle statuses.
- `PATCH /api/dispatch/assignments/{id}/status`: Advances an assignment through its authorized lifecycle transitions (`Confirmed` $\rightarrow$ `In Transit` $\rightarrow$ `Completed` / `Cancelled`).

---

## 6. Verification & Test Execution Results

All 46 unit and integration tests execute cleanly with zero failures. Frontend production builds and linting pass without errors.

### Backend Automated Test Suite
- Command: `.\backend\venv\Scripts\python.exe -m unittest discover -s backend\tests -v`
- Results:
  ```
  Ran 46 tests in 12.990s
  OK
  ```
- Key test suites verified:
  - `DispatchApiTests`: Optimization run persistence, transactional multi-unit confirmation, rollback on constraint violation, partial quantity reservation, operator overrides, assignment lifecycle transitions, and risk zone enrichment.
  - `GeneticAlgorithmTests`: Feasibility repair, multi-incident competition, fairness preference, reproducibility under fixed random seed, and comparison with baseline heuristic.
  - `RiskZoneTests`: GeoJSON import/export, point-in-polygon ray casting, route intersection alerts.
  - `RoadBlockageTests`: Automatic deduplication, manual reporting, routing provider segment exclusion.
  - `FloodForecastTests`: 24h lag feature engineering, chronological train/test split, Ridge regression inference.
  - `GisCoordinateTests`: Coordinate migrations, bounding box validations, incident/resource persistence.

### Frontend Production Build & Lint
- Command: `npm run build`
  - Output: `✓ 63 modules transformed. dist/index.html (0.45 kB), dist/assets/index-B8ZpksFT.css (44.97 kB), dist/assets/index-DeSyup1B.js (450.06 kB) built in 292ms.`
- Command: `npm run lint`
  - Output: Clean exit (code 0), zero ESLint warnings or errors.

---

## 7. Operational Guidelines & Real-World Limitations

1. **Travel Distance & Real-Time Traffic**:
   - In accordance with safety principles, Euclidean or straight-line distance is **not** used as a surrogate for travel time in disaster zones where roads may be submerged or blocked. When live routing providers or road network graphs are not configured, the allocator optimizes based on urgency, capacity, and risk tiers, rather than fabricating unverified travel durations.
2. **Resource Partial Allocations**:
   - A resource inventory with `quantity > 1` (e.g., 10 ambulances stationed at a depot) can be partially allocated across multiple incidents simultaneously. The depot record remains `Available` until all units are assigned.
3. **Safety & Human Oversight**:
   - Recommendations produced by the Genetic Algorithm are never auto-dispatched. Human dispatchers retain full discretion to review recommendations, verify risk zone conditions, and selectively confirm assignments.
