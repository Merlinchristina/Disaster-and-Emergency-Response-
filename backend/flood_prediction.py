"""Load the locally trained river-level model and create validated forecasts."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import pickle
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

import joblib

from flood_forecast_features import RAW_FEATURES, TIMESTAMP_FORMAT, features_for_window

ROOT = Path(__file__).resolve().parents[1]
MODEL_PATH = ROOT / "models" / "flood_water_level_rf.joblib"
METADATA_PATH = ROOT / "models" / "flood_water_level_rf.json"
DATA_PATH = ROOT / "data" / "interim" / "river_water_level_clean.csv"
LEVEL_COLUMN = "river_water_level_telemetry_hourly_meter"


class ForecastUnavailableError(RuntimeError):
    """The validated model or a complete feature window is unavailable."""


@lru_cache(maxsize=1)
def load_forecast_model() -> tuple[Any, dict[str, Any]]:
    if not MODEL_PATH.is_file() or not METADATA_PATH.is_file():
        raise ForecastUnavailableError(
            "The flood forecast model is not trained. Run scripts/train_flood_forecast.py."
        )
    try:
        metadata = json.loads(METADATA_PATH.read_text(encoding="utf-8"))
        actual_hash = hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest()
    except (OSError, json.JSONDecodeError) as error:
        raise ForecastUnavailableError(
            f"Could not read the saved flood forecast model: {error}"
        ) from error
    if actual_hash != metadata.get("artifact_sha256"):
        raise ForecastUnavailableError(
            "The saved model artifact does not match its metadata; retrain the model."
        )
    try:
        model = joblib.load(MODEL_PATH)
    except (
        OSError,
        EOFError,
        ValueError,
        TypeError,
        ModuleNotFoundError,
        AttributeError,
        ImportError,
        pickle.UnpicklingError,
    ) as error:
        raise ForecastUnavailableError(
            f"Could not load the saved flood forecast model: {error}"
        ) from error
    if metadata.get("raw_features") != RAW_FEATURES:
        raise ForecastUnavailableError(
            "The model feature contract does not match the prediction service."
        )
    return model, metadata


def _read_feature_windows(
    station_id: str | None,
) -> list[tuple[str, datetime, list[tuple[datetime, float]]]]:
    if not DATA_PATH.is_file():
        raise ForecastUnavailableError(
            "Cleaned river-level observations are not available on the server."
        )
    try:
        with DATA_PATH.open("r", encoding="utf-8-sig", newline="") as source:
            reader = csv.DictReader(source)
            required = {"station_id", "observed_at", LEVEL_COLUMN}
            if not required.issubset(reader.fieldnames or []):
                raise ForecastUnavailableError(
                    "The cleaned river data does not contain the expected hourly fields."
                )
            rows: dict[str, list[tuple[datetime, float]]] = {}
            seen: set[tuple[str, datetime]] = set()
            for row in reader:
                row_station = (row.get("station_id") or "").strip()
                if station_id and row_station != station_id:
                    continue
                timestamp_text = (row.get("observed_at") or "").strip()
                level_text = (row.get(LEVEL_COLUMN) or "").strip()
                if not row_station or not timestamp_text or not level_text:
                    continue
                try:
                    timestamp = datetime.strptime(timestamp_text, TIMESTAMP_FORMAT)
                    level = float(level_text)
                except ValueError as error:
                    raise ForecastUnavailableError(
                        "The cleaned river data contains an invalid timestamp or water level."
                    ) from error
                if not math.isfinite(level):
                    raise ForecastUnavailableError(
                        "The cleaned river data contains a non-finite water level."
                    )
                key = (row_station, timestamp)
                if key in seen:
                    raise ForecastUnavailableError(
                        "The cleaned river data contains duplicate station/timestamp records."
                    )
                seen.add(key)
                rows.setdefault(row_station, []).append((timestamp, level))
    except OSError as error:
        raise ForecastUnavailableError(
            f"Could not read cleaned river observations: {error}"
        ) from error

    windows = []
    for current_station, observations in rows.items():
        observations.sort(key=lambda item: item[0])
        for end_index in range(len(observations), 24, -1):
            history = observations[end_index - 25 : end_index]
            if all(
                current[0] - previous[0] == timedelta(hours=1)
                for previous, current in zip(history, history[1:])
            ):
                windows.append((current_station, history[-1][0], history))
                break
    return windows


def _observations_to_window(
    observations: list[Any],
) -> list[tuple[datetime, float]]:
    parsed: list[tuple[datetime, float]] = []
    for observation in observations:
        timestamp = observation.observed_at
        level = observation.water_level_m
        if timestamp.tzinfo is not None:
            raise ValueError(
                "Observation timestamps must be naive source-local times; timezone conversion is not defined."
            )
        if not math.isfinite(level):
            raise ValueError("Water-level values must be finite.")
        parsed.append((timestamp, float(level)))
    if len(parsed) != 25:
        raise ValueError("Exactly 25 consecutive hourly observations are required.")
    for previous, current in zip(parsed, parsed[1:]):
        if current[0] - previous[0] != timedelta(hours=1):
            raise ValueError(
                "The 25 feature observations must be exactly one hour apart, with no gaps."
            )
    return parsed


def create_forecast(
    station_id: str | None = None,
    observations: list[Any] | None = None,
) -> dict[str, Any]:
    model, metadata = load_forecast_model()
    known_stations = set(metadata.get("stations", []))

    if station_id and station_id not in known_stations:
        raise ValueError("The requested station is not included in the trained model.")

    if observations is not None:
        if not station_id:
            raise ValueError(
                "station_id is required when feature observations are provided."
            )
        if station_id not in known_stations:
            raise ValueError("The requested station is not included in the trained model.")
        history = _observations_to_window(observations)
        feature_row = features_for_window(station_id, history)
        source = "request"
    else:
        windows = [
            window
            for window in _read_feature_windows(station_id)
            if window[0] in known_stations
        ]
        if not windows:
            raise ForecastUnavailableError(
                "No station has 25 consecutive hourly water-level readings available."
            )
        selected_station, _, history = max(
            windows, key=lambda item: (item[1], item[0])
        )
        station_id = selected_station
        feature_row = features_for_window(station_id, history)
        source = "cleaned_dataset"

    prediction = float(model.predict([{key: feature_row[key] for key in RAW_FEATURES}])[0])
    if not math.isfinite(prediction):
        raise ForecastUnavailableError("The model returned a non-finite prediction.")

    feature_timestamp = history[-1][0]
    target_timestamp = feature_timestamp + timedelta(hours=1)
    now = datetime.now()
    return {
        "station_id": station_id,
        "predicted_water_level": prediction,
        "unit": metadata["target_unit"],
        "observed_through": feature_timestamp.strftime(TIMESTAMP_FORMAT),
        "target_timestamp": target_timestamp.strftime(TIMESTAMP_FORMAT),
        "is_historical": target_timestamp <= now,
        "input_source": source,
        "model": {
            "name": metadata["model_name"],
            "version": metadata["model_version"],
            "scikit_learn_version": metadata["scikit_learn_version"],
        },
        "notice": (
            "Historical next-hour model output; it is not a current operational forecast."
            if target_timestamp <= now
            else None
        ),
    }
