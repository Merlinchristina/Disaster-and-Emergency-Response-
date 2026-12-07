# Flood-data workspace

Raw source files are kept unchanged in `raw/`. The scripts in `scripts/` use only
the Python standard library; no package installation is required.

## Sources used

The official National Water Data Portal pages are:

- [Rainfall (Telemetry - Hourly), Tamil Nadu SW GW](https://www.nwdp.nwic.gov.in/en/dataset/rainfall-telemetry-hourly-tamil-nadu-sw-gw)
- [River Water Level (Telemetry-Hourly), Tamil Nadu SW and GW department](https://www.nwdp.nwic.gov.in/en/dataset/river-water-level-telemetry-hourly-tamil-nadu-sw-and-gw-department)

The downloaded source CSVs are:

| Destination | Official resource |
|---|---|
| `raw/rainfall/rainfall_tel_hr_tamil_nadu_sw_gw_tn_2021_2025.csv` | [Download CSV](https://nwdp.nwic.gov.in/dataset/ef55862e-f828-4d22-bdf2-e034e3cfe24e/resource/51b0e617-02dc-4dd8-a6ce-fdce6c1731b9/download/rainfall_tel_hr_tamil_nadu_sw_gw_tn_2021_2025.csv) |
| `raw/rainfall/rainfall_tel_hr_tamil_nadu_sw_gw_tn_2026_2030.csv` | [Download CSV](https://nwdp.nwic.gov.in/dataset/ef55862e-f828-4d22-bdf2-e034e3cfe24e/resource/21b02519-f3d3-409d-a091-94332d848a8e/download/rainfall_tel_hr_tamil_nadu_sw_gw_tn_2026_2030.csv) |
| `raw/river_water_level/rwl_tel_hr_tamil_nadu_sw_gw_27_2021_2025.csv` | [Download CSV](https://nwdp.nwic.gov.in/dataset/f2f8f449-6e76-413a-a941-9f504fec2c5f/resource/77459b05-fcbd-4b8c-97e1-e2a33d359ce3/download/rwl_tel_hr_tamil_nadu_sw_gw_27_2021_2025.csv) |
| `raw/river_water_level/rwl_tel_hr_tamil_nadu_sw_gw_27_2026_2030.csv` | [Download CSV](https://nwdp.nwic.gov.in/dataset/f2f8f449-6e76-413a-a941-9f504fec2c5f/resource/8485986c-9765-46b2-80c0-334c46cf80f9/download/rwl_tel_hr_tamil_nadu_sw_gw_27_2026_2030.csv) |

To refresh a source manually, open the relevant official dataset page, download
the matching CSV resource, and save it under the same `raw/` destination name.
Inspect an existing file before replacing it; do not edit a raw source in place.
The portal also lists a 1991–2020 rainfall CSV, but the river-water-level
resource inspected here starts in 2021, so that rainfall-only period was not
downloaded for this paired experiment.

## Commands

Run from the project root:

```powershell
.\backend\venv\Scripts\python.exe .\scripts\inspect_datasets.py --json-out .\reports\dataset_profile.json
.\backend\venv\Scripts\python.exe .\scripts\prepare_flood_dataset.py
```

The inspection script streams CSV rows and writes
`reports/dataset_profile.md`. Preparation writes normalized, time-sorted
cleaned CSVs, the original-to-normalized header map, preprocessing counts, and
spatial station candidates under `data/interim/`.

The candidate list is not a verified station map. Before a merge, create a CSV
with exactly these columns:

```csv
river_station_id,rainfall_station_id,evidence
```

Use station IDs copied from `data/interim/station_alignment_candidates.csv`.
Only include pairs supported by documented hydrological/geographic evidence;
describe that evidence in the third column. Then run:

```powershell
.\backend\venv\Scripts\python.exe .\scripts\prepare_flood_dataset.py --station-map .\data\interim\station_alignment_map.csv
```

The script refuses to overwrite generated files by default. Inspect outputs
before intentionally regenerating them with `--force`. It never fills missing
rainfall with zero, interpolates gaps, or creates a model-ready file without an
evidence-bearing station map and sufficient contiguous hourly data.

No model is trained in Phase 2.

## Phase 3: next-hour river-level forecast

The Phase 3 experiment uses river-level history only. Rainfall is not joined to
river gauges because the candidate list is not a validated hydrological station
map. The model is an experimental Random Forest, not an official flood warning.

From the project root, install the backend requirements and train/evaluate the
model:

```powershell
.\backend\venv\Scripts\python.exe -m pip install -r .\backend\requirements.txt
.\backend\venv\Scripts\python.exe .\scripts\train_flood_forecast.py
```

Training writes the one-hour examples to `data/processed/`, the locally
generated model and metadata to `models/`, and the chronological evaluation to
`reports/flood_forecast_evaluation.md`. It refuses to overwrite these outputs
unless `--force` is supplied. Retrain after updating and validating the cleaned
river-level data.

Start the API from `backend/`:

```powershell
.\venv\Scripts\python.exe -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

`POST /api/flood-forecast` uses the latest complete hourly sequence from the
cleaned river data when called with `{}`. A caller can instead provide
`station_id` and exactly 25 consecutive readings, each with `observed_at` and
`water_level_m`. The endpoint returns a model estimate and target timestamp;
historical estimates are explicitly marked and must not be treated as live
operational guidance. Source timestamps have no declared timezone.

## Phase 4: resource allocation and dispatch

The resource optimizer does not depend on the flood forecast. Run it from the
dashboard's **Resource Allocation & Dispatch** section after starting FastAPI.
The optimizer compares a deterministic, priority-first baseline with a
seeded Genetic Algorithm; recommendations are stored but are not dispatches
until an operator selects and confirms them.

Default demand profiles by incident type and severity are documented project
assumptions, not validated response protocols. Operators can supply per-run
requirements in `POST /api/dispatch/optimize`; the dashboard displays each
demand basis and unmet quantity. Only confirmed/in-transit quantities are
reserved. Travel costs are omitted because validated coordinates and route
costs are not currently available. Run the simulated comparison and tests
using the commands in `reports/resource_allocation_evaluation.md`.

For an isolated backend smoke test, set `DISASTER_DATABASE_PATH` to a separate
SQLite filename before starting Uvicorn. The normal default remains
`backend/disaster.db`; no database reset is needed for the schema additions.
