# Phase 5: system integration and evaluation

## Summary

The existing React dashboard and FastAPI service were exercised together. API workflows used a separate SQLite database selected with `DISASTER_DATABASE_PATH`; the existing `backend/disaster.db` was not used for test writes. Registration, status changes, dashboard calculations, optimization, dispatch confirmation, assignment completion, and restart persistence were verified. The trained flood model also returned historical predictions through the existing API.

The project database remained intact: `PRAGMA integrity_check` returned `ok`, with 1 incident, 2 resources, and no allocation runs, recommendations, or assignments both before and after the isolated workflow.

## Implementation status by phase

| Phase | Status | Evidence and limits |
|---|---|---|
| 1 — Core application | Implemented and exercised | Incident/resource CRUD status paths and dashboard aggregates were tested through HTTP. The frontend rendered the dashboard and received no browser console or page errors. |
| 2 — Dataset preparation | Implemented; source limitation remains | Official Tamil Nadu rainfall and river-level source files, preparation scripts, and dataset documentation are present. Rainfall-to-river gauge pairing is not hydrologically validated, so rainfall is not used by the forecast. |
| 3 — Flood forecast | Implemented; experimental and historical only | The saved Random Forest loaded and returned forecasts from the cleaned dataset and from a valid request window. Dataset records end at 2026-10-11; these outputs are not live forecasts or warnings. |
| 4 — Resource allocation | Implemented; planning aid only | The priority-first baseline and Genetic Algorithm return comparable feasible recommendations. Operators must review and confirm assignments. Demand profiles are assumptions, and route/travel costs are unavailable. |
| 5 — Integration | Implemented and tested with stated limits | The UI uses the existing API; end-to-end API scenarios used an isolated SQLite database. A browser rendering/responsive smoke check passed, but browser form submissions were not exercised. |

## End-to-end workflow results

All records created in these workflows were written only to the isolated smoke-test database.

| Workflow | Status | Result |
|---|---|---|
| A — Incident management | **Passed** | Created two active incidents through `POST /api/incidents`; verified both through `GET /api/incidents`; changed a Critical incident to `Responding`; verified status and dashboard counts (2 active, 1 unresolved Critical). After completing its assignments, changed it to `Resolved`; dashboard counts became 1 active and 0 unresolved Critical. |
| B — Resource management | **Passed** | Created four resources with a total quantity of 10; verified inventory retrieval and dashboard totals. Changing a 5-unit resource to `Maintenance` reduced available quantity from 10 to 5; restoring it returned the total to 10. Setting it to `Dispatched` made `pending_dispatches` 1 and removed its quantity from availability; restoring it returned `pending_dispatches` to 0. Invalid resource type and status were rejected (HTTP 400); nonexistent resource status update returned HTTP 404. |
| C — Flood forecasting | **Passed** | `POST /api/flood-forecast` with `{}` returned a forecast from the cleaned dataset and the saved model. A request with 25 consecutive hourly readings returned the expected station, value, unit, target time, and model fields; those request readings were test inputs, not observed source data. Unknown station was rejected (HTTP 422). Automated tests verified gaps, short windows, non-finite values, and missing-artifact handling (HTTP 503). The dataset-backed response was explicitly marked historical. |
| D — Resource allocation | **Passed (isolated simulation)** | Optimized demand for two active incidents with operator-supplied requirements. Demand was 7 units; both the baseline and GA allocated 5 (71.4% fulfillment), leaving 2 units of High-severity ambulance demand unmet. Compatibility and available capacity were enforced. Five of 10 available units were reserved after confirmation; the resource records' quantities were unchanged. Duplicate confirmation was rejected (HTTP 409). Completing assignments released reservations and restored availability to 10. |
| E — Full integration and restart | **Passed with limits** | Incident/resource operations, forecast request, dashboard refreshes, optimization, confirmation, assignment completion, and backend restart were exercised. After restart, the isolated database retained 2 incidents, 4 resources, the allocation run, 3 recommendations, and 3 completed assignments. The forecast is available alongside dispatch in the dashboard but is not an input to the optimizer; dispatch remains usable without a forecast. |

The dashboard definitions observed in `backend/main.py` are: active incidents exclude `Resolved`; Critical incidents are unresolved Critical records; available resources sum quantities from `Available` records after subtracting active (`Confirmed`/`In Transit`) reservations; and pending dispatches count resource records whose status is `Dispatched`. Tests observed these calculations changing as records and statuses changed.

## Prediction and allocation evaluation

### Flood forecast

The Phase 3 held-out chronological test results in [`flood_forecast_evaluation.md`](./flood_forecast_evaluation.md) are:

| Method | MAE | RMSE | R² |
|---|---:|---:|---:|
| Persistence baseline | 0.130117 m | 1.474101 m | 0.993491 |
| Random Forest | 0.434632 m | 1.801925 m | 0.990273 |

The Random Forest did **not** improve on the persistence baseline. The evaluated data include four river gauges and 50,345 eligible examples; the selected history and target are one hour apart. The forecast endpoint's most recent dataset-backed result is historical, not an operational forecast.

### Resource allocation

The established simulated comparisons in [`resource_allocation_evaluation.md`](./resource_allocation_evaluation.md) show:

| Simulated scenario | Strategy | Fulfilled | Critical/High fulfilled | Resource utilization | Runtime |
|---|---|---:|---:|---:|---:|
| Scarce mixed response | Baseline | 13/40 (32.5%) | 13/40 (32.5%) | 100.0% | 0.083 ms |
| Scarce mixed response | Genetic Algorithm | 13/40 (32.5%) | 13/40 (32.5%) | 100.0% | 254.562 ms |
| Adequate mixed response | Baseline | 31/31 (100.0%) | 26/26 (100.0%) | 31.0% | 0.112 ms |
| Adequate mixed response | Genetic Algorithm | 31/31 (100.0%) | 26/26 (100.0%) | 31.0% | 282.333 ms |

Neither comparison showed a fulfillment improvement from the GA. These are synthetic scenarios, not real incident outcomes.

In the separate two-incident HTTP smoke scenario, the baseline allocated 5/7 units in 0.152 ms and the GA allocated 5/7 in 9.642 ms. Both fulfilled 5/7 (71.4%) of the configured Critical/High demand; resource utilization was 5/10 (50.0%), with 2 ambulance units unmet. This isolated, operator-configured example is not a real-world effectiveness result.

## Checks executed

| Check | Result |
|---|---|
| `.\backend\venv\Scripts\python.exe -m unittest discover -s backend\tests -v` | **Passed:** 22 tests. Includes forecasting feature/timing checks, valid and invalid forecast requests, missing-model behavior, optimizer constraints, persistence, duplicate/over-allocation protection, and assignment lifecycle. |
| `.\backend\venv\Scripts\python.exe -m compileall -q backend scripts` | **Passed.** |
| `.\backend\venv\Scripts\python.exe -m pip check` | **Passed:** no broken requirements. |
| In `frontend/`, `npm run lint` | **Passed.** |
| In `frontend/`, `npm run build` | **Passed:** TypeScript project build and Vite production build. |
| FastAPI HTTP workflows on port 8002 with isolated `DISASTER_DATABASE_PATH` | **Passed:** registration, reads, status updates, dashboard totals, optimizer, confirmation, duplicate rejection, completion, invalid type, nonexistent IDs, and restart persistence. |
| Forecast API HTTP checks on port 8000 | **Passed:** dataset-backed historical forecast, valid 25-reading request, and unknown-station rejection. |
| Browser rendering at 390 px viewport | **Passed for smoke scope:** dashboard and Flood Forecast headings rendered, no horizontal overflow, and no page/console errors. |
| CORS check with origin `http://localhost:5173` | **Passed:** API returned the matching `Access-Control-Allow-Origin` header. |
| Existing project SQLite database | **Passed:** integrity check `ok`; pre-existing row counts preserved. |

No browser-driven form submission was performed. The HTTP tests exercise the corresponding backend operations, but interactive form behavior should still be demonstrated manually.

## Bugs fixed and files changed

- Added a regression test confirming a missing saved forecast artifact produces a service-unavailable response rather than a prediction: [`backend/tests/test_flood_forecast.py`](../backend/tests/test_flood_forecast.py).
- Added this integration record: [`reports/system_evaluation.md`](./system_evaluation.md).
- No application logic change was required by the checks.

## Known limitations and remaining manual checks

- Forecasts use historical river data and cannot replace a live sensor feed or official warning. Rainfall is excluded until a defensible rainfall-to-river gauge mapping exists.
- The Random Forest underperformed the persistence baseline on the reported held-out set.
- Dispatch demand profiles remain documented assumptions unless an operator supplies requirements. No validated routing or travel-cost model is present; allocation results are not validated real-world improvements.
- Forecast output is presented separately from optimization and is not consumed as an optimizer feature. Operators can consider it, but it does not automatically change demand or allocation.
- Browser checks covered rendering, responsive width, and console/page errors, not interactive end-to-end form use. Manually demonstrate incident/resource form validation and submission, status dropdowns, forecast unavailable messaging, and the recommendation-confirmation flow in a browser.

## Start the application

Run these commands in separate terminals from the project root.

Backend:

```powershell
cd .\backend
.\venv\Scripts\python.exe -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

Frontend:

```powershell
cd .\frontend
npm run dev
```

## Demonstration sequence

1. Start the backend and frontend; open the Vite URL printed by `npm run dev`.
2. Register an incident and resources, then verify the dashboard and tables refresh.
3. Change incident/resource statuses and observe the corresponding dashboard totals.
4. Review the Flood Forecast panel. The current dataset-based result is historical and must not be presented as live.
5. Run resource optimization, review demand assumptions or supply operator demand, inspect unmet demand, and compare the baseline with the GA.
6. Select recommendations to confirm dispatch; verify reserved availability, progress an assignment, and confirm that completion releases the reservation.
