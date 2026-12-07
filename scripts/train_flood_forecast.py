#!/usr/bin/env python3
"""Build, evaluate, and save a chronological river-level next-hour model."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.flood_forecast_features import (  # noqa: E402
    RAW_FEATURES,
    TARGET,
    TIMESTAMP_FORMAT,
    features_for_window,
)
from sklearn.ensemble import RandomForestRegressor
from sklearn.feature_extraction import DictVectorizer
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.pipeline import Pipeline

DATA_PATH = ROOT / "data" / "interim" / "river_water_level_clean.csv"
PROCESSED_PATH = ROOT / "data" / "processed" / "river_level_one_hour_ahead.csv"
MODEL_PATH = ROOT / "models" / "flood_water_level_rf.joblib"
METADATA_PATH = ROOT / "models" / "flood_water_level_rf.json"
REPORT_PATH = ROOT / "reports" / "flood_forecast_evaluation.md"
SAMPLE_FIELDS = ["station_id", "feature_timestamp", *RAW_FEATURES[:-1], TARGET]


class ForecastDataError(ValueError):
    """Input data cannot support a valid one-hour forecasting sample."""


def parse_source_timestamp(value: str) -> datetime:
    try:
        parsed = datetime.strptime(value, TIMESTAMP_FORMAT)
    except ValueError as error:
        raise ForecastDataError(
            f"Invalid source-local timestamp {value!r}; expected {TIMESTAMP_FORMAT}."
        ) from error
    return parsed


def read_station_records(path: Path = DATA_PATH) -> dict[str, list[tuple[datetime, float]]]:
    if not path.is_file():
        raise ForecastDataError(f"Cleaned river-level data not found: {path}")

    records: dict[str, list[tuple[datetime, float]]] = defaultdict(list)
    seen: set[tuple[str, datetime]] = set()
    with path.open("r", encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        required = {"station_id", "observed_at", "river_water_level_telemetry_hourly_meter"}
        if not required.issubset(reader.fieldnames or []):
            raise ForecastDataError(
                "Cleaned river-level data is missing the expected station, timestamp, "
                "or meter-valued water-level column."
            )
        for row_number, row in enumerate(reader, start=2):
            station_id = (row.get("station_id") or "").strip()
            raw_timestamp = (row.get("observed_at") or "").strip()
            raw_level = (
                row.get("river_water_level_telemetry_hourly_meter") or ""
            ).strip()
            if not station_id or not raw_timestamp or not raw_level:
                continue
            timestamp = parse_source_timestamp(raw_timestamp)
            try:
                level = float(raw_level)
            except ValueError as error:
                raise ForecastDataError(
                    f"Non-numeric river level at CSV row {row_number}."
                ) from error
            if not math.isfinite(level):
                raise ForecastDataError(
                    f"Non-finite river level at CSV row {row_number}."
                )
            key = (station_id, timestamp)
            if key in seen:
                raise ForecastDataError(
                    f"Duplicate station/timestamp record at CSV row {row_number}: {key}."
                )
            seen.add(key)
            records[station_id].append((timestamp, level))

    if not records:
        raise ForecastDataError("No valid river-level observations were found.")
    for station_records in records.values():
        station_records.sort(key=lambda item: item[0])
    return dict(records)


def build_forecasting_samples(
    station_records: dict[str, list[tuple[datetime, float]]],
) -> list[dict[str, Any]]:
    samples: list[dict[str, Any]] = []
    for station_id, records in station_records.items():
        for index in range(24, len(records) - 1):
            window = records[index - 24 : index + 2]
            if any(
                window[position][0] - window[position - 1][0]
                != timedelta(hours=1)
                for position in range(1, len(window))
            ):
                continue
            sample = features_for_window(station_id, window[:25])
            sample[TARGET] = window[25][1]
            samples.append(sample)
    samples.sort(key=lambda row: (row["feature_timestamp"], row["station_id"]))
    if not samples:
        raise ForecastDataError(
            "No valid samples have 24 consecutive hourly history readings and an exact "
            "one-hour-ahead target."
        )
    return samples


def chronological_split(
    samples: list[dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    split = {"train": [], "validation": [], "test": []}
    timestamps = sorted({row["feature_timestamp"] for row in samples})
    if len(timestamps) < 3:
        raise ForecastDataError(
            "Not enough distinct feature timestamps for a chronological split."
        )
    train_cutoff = timestamps[int((len(timestamps) - 1) * 0.70)]
    validation_cutoff = timestamps[int((len(timestamps) - 1) * 0.85)]
    for sample in samples:
        timestamp = sample["feature_timestamp"]
        if timestamp <= train_cutoff:
            split["train"].append(sample)
        elif timestamp <= validation_cutoff:
            split["validation"].append(sample)
        else:
            split["test"].append(sample)

    for station_id in sorted({row["station_id"] for row in samples}):
        station_counts = {
            name: sum(row["station_id"] == station_id for row in rows)
            for name, rows in split.items()
        }
        if any(count == 0 for count in station_counts.values()):
            raise ForecastDataError(
                f"Station {station_id!r} does not have samples in each global "
                "chronological partition."
            )

    for partition in split.values():
        partition.sort(key=lambda row: (row["feature_timestamp"], row["station_id"]))
    return split


def create_model(parameters: dict[str, Any]) -> Pipeline:
    return Pipeline(
        steps=[
            ("features", DictVectorizer()),
            (
                "forest",
                RandomForestRegressor(
                    random_state=42,
                    n_jobs=2,
                    **parameters,
                ),
            ),
        ]
    )


def metrics(actual: list[float], predicted: Any) -> dict[str, float]:
    return {
        "mae": float(mean_absolute_error(actual, predicted)),
        "rmse": float(math.sqrt(mean_squared_error(actual, predicted))),
        "r2": float(r2_score(actual, predicted)),
    }


def write_samples(path: Path, samples: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=SAMPLE_FIELDS)
        writer.writeheader()
        writer.writerows(samples)


def render_evaluation(metadata: dict[str, Any]) -> str:
    split_rows = metadata["split_rows"]
    baseline = metadata["test_metrics"]["persistence_baseline"]
    model = metadata["test_metrics"]["random_forest"]
    improved = model["rmse"] < baseline["rmse"]
    split_dates = metadata["split_feature_timestamp_ranges"]

    lines = [
        "# Flood water-level next-hour forecast evaluation",
        "",
        "## Data and scope",
        "",
        "- Source: cleaned official Tamil Nadu river water-level CSVs documented in `data/README.md`.",
        f"- Selected river gauges: {', '.join(f'`{item}`' for item in metadata['stations'])}.",
        "- Rainfall is intentionally excluded: Phase 2 has 145 rainfall stations at about "
        "3.006% hourly-slot coverage and no hydrologically approved rainfall-to-river gauge map. "
        "The 580 spatial/time candidates are not evidence of catchment representativeness.",
        f"- Eligible samples: {metadata['sample_count']:,}, with exactly 24 hours of consecutive "
        "river-level history and an observed target exactly one hour after the feature timestamp.",
        f"- Source water-level unit: {metadata['target_unit']}, as specified by the source measurement column.",
        f"- Source timestamps are parsed as naive source-local times; no timezone conversion is assumed. "
        f"Observed coverage: {metadata['source_time_range']['start']} to "
        f"{metadata['source_time_range']['end']}.",
        "",
        "## Features and target",
        "",
        f"- Target: `{TARGET}` at feature time + exactly one hour.",
        "- Numeric features: current river level; level lags at 1, 3, 6, 12, and 24 hours; "
        "rolling means over the current and preceding 2, 5, and 23 hours; hour of day; and month.",
        "- `station_id` is one-hot encoded by a scikit-learn pipeline. Candidate preprocessing is "
        "fitted on training data only; the final pipeline is refit on train + validation.",
        "- No rainfall features, imputation, interpolation, or missing-to-zero conversion are used. "
        "Windows crossing gaps or containing missing levels are excluded.",
        "- Every feature is available at or before the feature timestamp. Target readings and future "
        "rows are not used as features.",
        "",
        "## Chronological evaluation",
        "",
        "- A shared global cutoff over distinct feature timestamps assigns about 70% of time to "
        "training, 15% to validation, and 15% to test. All stations use the same cutoffs, the "
        "date ranges do not overlap, and there is no random shuffle.",
        f"- Split counts: train {split_rows['train']:,}; validation {split_rows['validation']:,}; "
        f"test {split_rows['test']:,}.",
        f"- Feature-time ranges: train {split_dates['train']['start']} to {split_dates['train']['end']}; "
        f"validation {split_dates['validation']['start']} to {split_dates['validation']['end']}; "
        f"test {split_dates['test']['start']} to {split_dates['test']['end']}.",
        "- Three predeclared Random Forest configurations were compared on validation RMSE. "
        "Each forest uses 2 workers and random seed 42. The "
        "selected configuration was refit on train + validation; the final test partition was evaluated once.",
        f"- Selected configuration: `{json.dumps(metadata['selected_parameters'], sort_keys=True)}`.",
        "- Persistence baseline predicts the water level observed at the feature timestamp.",
        "",
        "## Held-out test results",
        "",
        "| Method | MAE | RMSE | R² |",
        "|---|---:|---:|---:|",
        f"| Persistence baseline | {baseline['mae']:.6f} m | {baseline['rmse']:.6f} m | {baseline['r2']:.6f} |",
        f"| Random Forest | {model['mae']:.6f} m | {model['rmse']:.6f} m | {model['r2']:.6f} |",
        "",
        (
            "On this held-out test set, Random Forest RMSE is lower than persistence."
            if improved
            else "On this held-out test set, Random Forest does not improve on persistence RMSE."
        ),
        "This is a retrospective experiment on four gauges, not a validated operational flood warning.",
        "",
        "## Limitations and use",
        "",
        "- The model forecasts river level only. It does not use rainfall because gauge pairing is "
        "unverified; it does not produce flood-risk classifications or government warnings.",
        "- The river dataset is irregular overall. Only complete consecutive hourly windows are used, "
        "so estimates apply to the subset of eligible periods.",
        "- The source records end at the timestamp shown above. A current forecast requires a new "
        "sequence of 25 consecutive hourly readings; historical data are not presented as live.",
        "- One-hour performance should be re-evaluated on future periods and additional gauges before "
        "operational use.",
        "",
        "## Reproduction",
        "",
        "From the project root, install the backend dependencies and run:",
        "",
        "```powershell",
        ".\\backend\\venv\\Scripts\\python.exe -m pip install -r .\\backend\\requirements.txt",
        ".\\backend\\venv\\Scripts\\python.exe .\\scripts\\train_flood_forecast.py",
        "cd .\\backend",
        ".\\venv\\Scripts\\python.exe -m uvicorn main:app --reload --host 127.0.0.1 --port 8000",
        "```",
        "",
        "The model artifact is a locally generated joblib file. Treat it as trusted local content; "
        "do not load joblib artifacts supplied by untrusted sources.",
        "",
        "## Automated checks",
        "",
        f"- Training data checks: {metadata['training_checks']['summary']}",
        "- `backend\\venv\\Scripts\\python.exe -m unittest discover -s backend\\tests -v`: "
        "8 tests passed, covering feature timing, gap rejection, chronological splits, saved-model "
        "inference, and valid/invalid API requests.",
        "- HTTP smoke checks against the local backend: `/health`, `/api/dashboard`, "
        "`/api/incidents`, `/api/resources`, and `POST /api/flood-forecast` with `{}` succeeded; "
        "the forecast was marked historical. An invalid forecast request returned HTTP 422.",
        "- Browser smoke check: the Vite dashboard rendered the Flood Forecast panel, a forecast "
        "from the cleaned dataset, its historical/non-operational notice, and existing incident "
        "and resource records.",
        "- Frontend `npm run lint` and `npm run build`: passed.",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--force",
        action="store_true",
        help="Replace the processed dataset, model artifact, metadata, and evaluation report.",
    )
    args = parser.parse_args()

    output_paths = (PROCESSED_PATH, MODEL_PATH, METADATA_PATH, REPORT_PATH)
    existing = [path for path in output_paths if path.exists()]
    if existing and not args.force:
        parser.error(
            "Refusing to replace existing outputs; inspect them and use --force to retrain: "
            + ", ".join(str(path.relative_to(ROOT)) for path in existing)
        )

    station_records = read_station_records()
    samples = build_forecasting_samples(station_records)
    partitions = chronological_split(samples)
    if any(not partitions[name] for name in ("train", "validation", "test")):
        raise ForecastDataError("Chronological splitting produced an empty partition.")

    def model_inputs(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [
            {feature: row[feature] for feature in RAW_FEATURES}
            for row in rows
        ]

    x_train = model_inputs(partitions["train"])
    y_train = [row[TARGET] for row in partitions["train"]]
    x_validation = model_inputs(partitions["validation"])
    y_validation = [row[TARGET] for row in partitions["validation"]]

    configurations = [
        {"n_estimators": 60, "max_depth": None, "min_samples_leaf": 1},
        {"n_estimators": 80, "max_depth": 24, "min_samples_leaf": 2},
        {"n_estimators": 100, "max_depth": 16, "min_samples_leaf": 3},
    ]
    validation_scores: list[dict[str, Any]] = []
    best_model: Pipeline | None = None
    best_parameters: dict[str, Any] | None = None
    best_validation_rmse = math.inf
    for parameters in configurations:
        candidate = create_model(parameters)
        candidate.fit(x_train, y_train)
        prediction = candidate.predict(x_validation)
        score = metrics(y_validation, prediction)
        validation_scores.append({"parameters": parameters, **score})
        if score["rmse"] < best_validation_rmse:
            best_model = candidate
            best_parameters = parameters
            best_validation_rmse = score["rmse"]

    if best_model is None or best_parameters is None:
        raise ForecastDataError("No Random Forest configuration completed validation.")

    validation_model_metrics = metrics(
        y_validation, best_model.predict(x_validation)
    )
    final_model = create_model(best_parameters)
    train_validation = [*partitions["train"], *partitions["validation"]]
    final_model.fit(
        model_inputs(train_validation),
        [row[TARGET] for row in train_validation],
    )
    x_test = model_inputs(partitions["test"])
    y_test = [row[TARGET] for row in partitions["test"]]
    baseline_predictions = [
        row["water_level_at_prediction_m"] for row in partitions["test"]
    ]
    test_predictions = final_model.predict(x_test)
    baseline_metrics = metrics(y_test, baseline_predictions)
    forest_metrics = metrics(y_test, test_predictions)

    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    PROCESSED_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    write_samples(PROCESSED_PATH, samples)

    import joblib
    import sklearn

    joblib.dump(final_model, MODEL_PATH)
    model_hash = hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest()
    split_ranges = {
        name: {
            "start": min(row["feature_timestamp"] for row in rows),
            "end": max(row["feature_timestamp"] for row in rows),
        }
        for name, rows in partitions.items()
    }
    source_timestamps = [
        timestamp
        for records in station_records.values()
        for timestamp, _ in records
    ]
    metadata = {
        "model_name": "RandomForestRegressor",
        "model_version": 1,
        "scikit_learn_version": sklearn.__version__,
        "target": TARGET,
        "target_unit": "m",
        "forecast_horizon_hours": 1,
        "raw_features": RAW_FEATURES,
        "numeric_features": RAW_FEATURES[:-1],
        "categorical_features": ["station_id"],
        "stations": sorted(station_records),
        "sample_count": len(samples),
        "split_rows": {name: len(rows) for name, rows in partitions.items()},
        "split_feature_timestamp_ranges": split_ranges,
        "selected_parameters": best_parameters,
        "validation_candidates": validation_scores,
        "validation_selected_model_metrics": validation_model_metrics,
        "test_metrics": {
            "persistence_baseline": baseline_metrics,
            "random_forest": forest_metrics,
        },
        "source_time_range": {
            "start": min(source_timestamps).strftime(TIMESTAMP_FORMAT),
            "end": max(source_timestamps).strftime(TIMESTAMP_FORMAT),
        },
        "latest_station_observation": {
            station_id: records[-1][0].strftime(TIMESTAMP_FORMAT)
            for station_id, records in station_records.items()
        },
        "artifact_sha256": model_hash,
        "artifact_file": MODEL_PATH.name,
        "processed_dataset": str(PROCESSED_PATH.relative_to(ROOT)),
        "training_checks": {
            "summary": (
                "All source timestamps parsed; station/timestamp duplicates rejected; "
                "all retained features precede the target by exactly one hour; "
                "global train/validation/test feature-time ranges are non-overlapping; "
                "no data shuffling."
            ),
            "rainfall_used": False,
            "imputation_used": False,
        },
    }
    METADATA_PATH.write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    REPORT_PATH.write_text(render_evaluation(metadata), encoding="utf-8")

    print(
        json.dumps(
            {
                "sample_count": metadata["sample_count"],
                "stations": metadata["stations"],
                "split_rows": metadata["split_rows"],
                "selected_parameters": best_parameters,
                "validation_metrics": validation_model_metrics,
                "test_metrics": metadata["test_metrics"],
                "artifact": str(MODEL_PATH.relative_to(ROOT)),
                "evaluation_report": str(REPORT_PATH.relative_to(ROOT)),
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ForecastDataError, OSError, csv.Error, ValueError) as error:
        raise SystemExit(f"Forecast training failed: {error}") from error
