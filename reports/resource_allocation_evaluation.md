# Genetic Algorithm resource-allocation evaluation

## Scope and assumptions

This report evaluates deterministic **simulated scenarios only**; it does not describe real emergency-response outcomes.
Only active incidents and resources marked Available are considered. A demand can receive compatible resource types only;
partial quantities are allowed. The baseline processes severity priority (Critical, High, Medium, Low), then incident ID,
and consumes matching resources in ID order. The GA uses the same scenario and resource capacities.

When an incident has no operator-supplied requirement, demand comes from the transparent incident-type profiles in
`backend/resource_optimizer.py`, scaled by severity (Low 1x, Medium 1x, High 2x, Critical 3x). These are project planning
assumptions—not verified field requirements. API demand overrides replace the default profile for that incident.

The chromosome is an integer allocation matrix indexed by incident/resource demand and compatible resource record.
Priority-first allocation seeds the population. Tournament selection, one-point crossover, bounded add/remove mutation,
constraint repair, and one-member elitism generate/evolve feasible candidates. The fitness is lexicographic: allocated
units at Critical, High, Medium, then Low severity; then max-min incident fulfillment within each severity tier; then
completed demand lines. This ordering avoids arbitrary scalar weights and prioritizes severity before lower-priority units.
Repair caps every demand line and each resource capacity; incompatible pairs have no chromosome gene.

No coordinates, validated route engine, or supplied travel-cost matrix exists in this project. Locations remain display
text only; neither method computes or reports travel distance or cost.

## GA configuration

- Population: 40
- Generations: 50
- Mutation rate: 0.1
- Crossover rate: 0.8
- Elitism: 1 candidate(s)
- Tournament selection size: 3
- Random seed: 42

## Simulated scenario results

### Scarce mixed-response simulation

- Active simulated incidents: 3
- Demand lines: 12; total assumed demand: 40 units
- Simulated available capacity: 13 units

| Strategy | Overall fulfilled | Critical/high fulfilled | Resource utilization | Runtime |
|---|---:|---:|---:|---:|
| Baseline | 13/40 (32.5%) | 13/40 (32.5%) | 100.0% | 0.904 ms |
| Genetic Algorithm | 13/40 (32.5%) | 13/40 (32.5%) | 100.0% | 917.224 ms |

**Unmet demand by strategy:**
- Baseline: Critical flood (Critical) Medical Team: 1 of 3 unmet; Critical flood (Critical) Relief Supplies: 3 of 6 unmet; Critical flood (Critical) Rescue Team: 3 of 6 unmet; High fire (High) Ambulance: 2 of 2 unmet; High fire (High) Fire Truck: 2 of 4 unmet; High fire (High) Medical Team: 2 of 2 unmet; High fire (High) Rescue Team: 2 of 2 unmet; High flood (High) Ambulance: 2 of 2 unmet; High flood (High) Medical Team: 2 of 2 unmet; High flood (High) Relief Supplies: 4 of 4 unmet; High flood (High) Rescue Team: 4 of 4 unmet.
- Genetic Algorithm: Critical flood (Critical) Medical Team: 1 of 3 unmet; Critical flood (Critical) Relief Supplies: 3 of 6 unmet; Critical flood (Critical) Rescue Team: 3 of 6 unmet; High fire (High) Ambulance: 2 of 2 unmet; High fire (High) Fire Truck: 2 of 4 unmet; High fire (High) Medical Team: 2 of 2 unmet; High fire (High) Rescue Team: 2 of 2 unmet; High flood (High) Ambulance: 2 of 2 unmet; High flood (High) Medical Team: 2 of 2 unmet; High flood (High) Relief Supplies: 4 of 4 unmet; High flood (High) Rescue Team: 4 of 4 unmet.
The GA matched the baseline's overall and high/critical fulfillment for this scenario; it did not improve either measure.

### Adequate mixed-response simulation

- Active simulated incidents: 3
- Demand lines: 11; total assumed demand: 31 units
- Simulated available capacity: 100 units

| Strategy | Overall fulfilled | Critical/high fulfilled | Resource utilization | Runtime |
|---|---:|---:|---:|---:|
| Baseline | 31/31 (100.0%) | 26/26 (100.0%) | 31.0% | 0.167 ms |
| Genetic Algorithm | 31/31 (100.0%) | 26/26 (100.0%) | 31.0% | 641.368 ms |

**Unmet demand by strategy:**
- Baseline: none.
- Genetic Algorithm: none.
The GA matched the baseline's overall and high/critical fulfillment for this scenario; it did not improve either measure.

### Tamil Nadu multi-district simulated scenario

- Active simulated incidents: 5
- Demand lines: 19; total assumed demand: 61 units
- Simulated available capacity: 37 units

| Strategy | Overall fulfilled | Critical/high fulfilled | Resource utilization | Runtime |
|---|---:|---:|---:|---:|
| Baseline | 37/61 (60.7%) | 35/56 (62.5%) | 100.0% | 0.163 ms |
| Genetic Algorithm | 37/61 (60.7%) | 35/56 (62.5%) | 100.0% | 754.779 ms |

**Unmet demand by strategy:**
- Baseline: Cuddalore coastal storm surge and river flooding (Critical) Medical Team: 1 of 3 unmet; Cuddalore coastal storm surge and river flooding (Critical) Relief Supplies: 2 of 6 unmet; Cuddalore coastal storm surge and river flooding (Critical) Rescue Team: 2 of 6 unmet; Madurai Vaigai riverbank waterlogging (High) Medical Team: 2 of 2 unmet; Madurai Vaigai riverbank waterlogging (High) Relief Supplies: 4 of 4 unmet; Madurai Vaigai riverbank waterlogging (High) Rescue Team: 4 of 4 unmet; Tiruchirappalli transit hub vehicle collision and fire (High) Ambulance: 4 of 4 unmet; Tiruchirappalli transit hub vehicle collision and fire (High) Medical Team: 2 of 2 unmet; Coimbatore peri-urban power transformer fire (Medium) Ambulance: 1 of 1 unmet; Coimbatore peri-urban power transformer fire (Medium) Medical Team: 1 of 1 unmet; Coimbatore peri-urban power transformer fire (Medium) Rescue Team: 1 of 1 unmet.
- Genetic Algorithm: Chennai North severe inundation and coastal storm surge (Critical) Medical Team: 1 of 3 unmet; Chennai North severe inundation and coastal storm surge (Critical) Rescue Team: 1 of 6 unmet; Cuddalore coastal storm surge and river flooding (Critical) Relief Supplies: 2 of 6 unmet; Cuddalore coastal storm surge and river flooding (Critical) Rescue Team: 1 of 6 unmet; Madurai Vaigai riverbank waterlogging (High) Medical Team: 2 of 2 unmet; Madurai Vaigai riverbank waterlogging (High) Relief Supplies: 4 of 4 unmet; Madurai Vaigai riverbank waterlogging (High) Rescue Team: 4 of 4 unmet; Tiruchirappalli transit hub vehicle collision and fire (High) Ambulance: 4 of 4 unmet; Tiruchirappalli transit hub vehicle collision and fire (High) Medical Team: 2 of 2 unmet; Coimbatore peri-urban power transformer fire (Medium) Ambulance: 1 of 1 unmet; Coimbatore peri-urban power transformer fire (Medium) Medical Team: 1 of 1 unmet; Coimbatore peri-urban power transformer fire (Medium) Rescue Team: 1 of 1 unmet.
The GA matched the baseline's overall and high/critical fulfillment for this scenario; it did not improve either measure.

## Interpretation and limitations

These results compare algorithm behavior on the listed synthetic scenarios only. The GA is not claimed to be
superior unless its measured fulfillment results exceed the baseline for the same scenario. This is a small
constraint problem without travel costs; measured runtime includes local Python execution and varies by machine.
Defaults and location-free assignments are not suitable for real dispatch until operators verify demand, resource
readiness, and travel/routing information.

## API and operation

- `POST /api/dispatch/optimize`: persist a GA run, recommendations, and a same-input priority-first comparison.
- `GET /api/dispatch/recommendations`: retrieve the latest saved run and its unconfirmed/confirmed recommendations.
- `POST /api/dispatch/confirm`: transactionally confirm selected recommendation IDs after rechecking capacity.
- `GET /api/dispatch/assignments`: list persisted assignments.
- `PATCH /api/dispatch/assignments/{assignment_id}/status`: progress an assignment through In Transit, Completed, or Cancelled.

Start from the repository root:

```powershell
cd .\backend
.\venv\Scripts\python.exe -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
# In a second terminal:
cd .\frontend
npm run dev
```

Run the reproducible simulated evaluation and backend tests from the repository root:

```powershell
.\backend\venv\Scripts\python.exe .\scripts\evaluate_resource_allocation.py
.\backend\venv\Scripts\python.exe -m unittest discover -s .\backend\tests -v
```
## Validation performed

- `.\backend\venv\Scripts\python.exe -m unittest discover -s .\backend\tests -v`: **21 tests passed**, including feasibility, priority, fairness, fixed-seed reproducibility, override validation, transactional confirmation/rollback, over-allocation prevention, status transitions, and existing forecast behavior.
- `.\backend\venv\Scripts\python.exe -m compileall -q .\backend .\scripts`: passed.
- `.\backend\venv\Scripts\python.exe -m pip check`: passed; no broken requirements.
- In the frontend directory, `npm run lint` and `npm run build`: passed.
- The evaluation script above was run; the two simulated comparisons and measured runtimes are shown in this report. API tests exercise optimizer/recommendation/confirmation/status handlers with isolated temporary SQLite databases; no simulated dispatch was written to the project's existing database during the test suite.
- HTTP smoke test on an isolated temporary SQLite database: incident and four resource records were registered; optimization persisted a run and four recommendations; four selections were confirmed; duplicate confirmation returned HTTP 409; resource quantities remained intact while available counts reflected reservations; completion restored availability; the forecast endpoint returned a historical result; invalid GA configuration returned HTTP 422; OpenAPI exposed all five dispatch routes.
- Database initialization against the existing database preserved its pre-existing incident and resource records. The isolated HTTP test did not write to that database.
- No interactive browser test was run; the dispatch UI passed frontend lint and the production TypeScript/Vite build.
