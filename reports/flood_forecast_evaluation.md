# Flood water-level next-hour forecast evaluation

## Data and scope

- Source: cleaned official Tamil Nadu river water-level CSVs documented in `data/README.md`.
- Selected river gauges: `tamil nadu sw gw|33|568|nandambakkam checkdam`, `tamil nadu sw gw|33|570|virudhachalam anicut`, `tamil nadu sw gw|33|583|kamuthi bridge`, `tamil nadu sw gw|33|585|parthibanur regulator`.
- Rainfall is intentionally excluded: Phase 2 has 145 rainfall stations at about 3.006% hourly-slot coverage and no hydrologically approved rainfall-to-river gauge map. The 580 spatial/time candidates are not evidence of catchment representativeness.
- Eligible samples: 50,345, with exactly 24 hours of consecutive river-level history and an observed target exactly one hour after the feature timestamp.
- Source water-level unit: m, as specified by the source measurement column.
- Source timestamps are parsed as naive source-local times; no timezone conversion is assumed. Observed coverage: 2021-12-15 17:00:00 to 2026-10-11 23:00:00.

## Features and target

- Target: `target_water_level_1h_ahead_m` at feature time + exactly one hour.
- Numeric features: current river level; level lags at 1, 3, 6, 12, and 24 hours; rolling means over the current and preceding 2, 5, and 23 hours; hour of day; and month.
- `station_id` is one-hot encoded by a scikit-learn pipeline. Candidate preprocessing is fitted on training data only; the final pipeline is refit on train + validation.
- No rainfall features, imputation, interpolation, or missing-to-zero conversion are used. Windows crossing gaps or containing missing levels are excluded.
- Every feature is available at or before the feature timestamp. Target readings and future rows are not used as features.

## Chronological evaluation

- A shared global cutoff over distinct feature timestamps assigns about 70% of time to training, 15% to validation, and 15% to test. All stations use the same cutoffs, the date ranges do not overlap, and there is no random shuffle.
- Split counts: train 31,561; validation 10,220; test 8,564.
- Feature-time ranges: train 2022-01-02 04:00:00 to 2025-09-14 03:00:00; validation 2025-09-14 04:00:00 to 2026-03-25 09:00:00; test 2026-03-25 10:00:00 to 2026-10-11 22:00:00.
- Three predeclared Random Forest configurations were compared on validation RMSE. Each forest uses 2 workers and random seed 42. The selected configuration was refit on train + validation; the final test partition was evaluated once.
- Selected configuration: `{"max_depth": 16, "min_samples_leaf": 3, "n_estimators": 100}`.
- Persistence baseline predicts the water level observed at the feature timestamp.

## Held-out test results

| Method | MAE | RMSE | R² |
|---|---:|---:|---:|
| Persistence baseline | 0.130117 m | 1.474101 m | 0.993491 |
| Random Forest | 0.434632 m | 1.801925 m | 0.990273 |

On this held-out test set, Random Forest does not improve on persistence RMSE.
This is a retrospective experiment on four gauges, not a validated operational flood warning.

## Limitations and use

- The model forecasts river level only. It does not use rainfall because gauge pairing is unverified; it does not produce flood-risk classifications or government warnings.
- The river dataset is irregular overall. Only complete consecutive hourly windows are used, so estimates apply to the subset of eligible periods.
- The source records end at the timestamp shown above. A current forecast requires a new sequence of 25 consecutive hourly readings; historical data are not presented as live.
- One-hour performance should be re-evaluated on future periods and additional gauges before operational use.

## Reproduction

From the project root, install the backend dependencies and run:

```powershell
.\backend\venv\Scripts\python.exe -m pip install -r .\backend\requirements.txt
.\backend\venv\Scripts\python.exe .\scripts\train_flood_forecast.py
cd .\backend
.\venv\Scripts\python.exe -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

The model artifact is a locally generated joblib file. Treat it as trusted local content; do not load joblib artifacts supplied by untrusted sources.

## Automated checks

- Training data checks: All source timestamps parsed; station/timestamp duplicates rejected; all retained features precede the target by exactly one hour; global train/validation/test feature-time ranges are non-overlapping; no data shuffling.
- `.\backend\venv\Scripts\python.exe -m unittest discover -s .\backend\tests -v`: all 8 tests passed. Coverage includes feature timing/leakage, hourly-gap rejection, non-overlapping chronological partitions, saved-model loading, valid forecasts, and invalid API inputs.
- HTTP smoke checks against the local backend succeeded for `/health`, `/api/dashboard`, `/api/incidents`, `/api/resources`, and `POST /api/flood-forecast` with `{}`. The forecast was explicitly marked historical; an invalid forecast request returned HTTP 422. The smoke checks used the backend already listening on port 8000; a second Uvicorn process could not bind that occupied port.
- Browser smoke check: Vite rendered the dashboard with the Flood Forecast panel, a cleaned-dataset forecast, the historical/non-operational notice, and existing incident and resource records.
- Frontend `npm run lint` and `npm run build` passed. Python compilation and `pip check` also passed.
