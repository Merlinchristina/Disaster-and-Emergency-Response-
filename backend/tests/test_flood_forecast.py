import sys
import unittest
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

import flood_prediction
from backend.flood_forecast_features import RAW_FEATURES, TARGET, features_for_window
from backend.flood_prediction import create_forecast, load_forecast_model
from scripts.train_flood_forecast import (
    build_forecasting_samples,
    chronological_split,
    read_station_records,
)
from main import FloodForecastRequest, flood_forecast


class FloodForecastTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records = read_station_records()
        cls.samples = build_forecasting_samples(cls.records)
        cls.model, cls.metadata = load_forecast_model()

    def test_training_rows_have_exact_one_hour_targets_and_no_target_feature(self):
        for sample in self.samples[:100]:
            feature_time = datetime.strptime(
                sample["feature_timestamp"], "%Y-%m-%d %H:%M:%S"
            )
            self.assertNotIn(TARGET, RAW_FEATURES)
            records_by_time = dict(self.records[sample["station_id"]])
            self.assertEqual(
                sample["water_level_at_prediction_m"], records_by_time[feature_time]
            )
            self.assertEqual(
                sample[TARGET], records_by_time[feature_time + timedelta(hours=1)]
            )
            self.assertEqual(feature_time.minute, 0)

    def test_feature_window_uses_observations_at_or_before_prediction_time(self):
        start = datetime(2030, 1, 1)
        history = [(start + timedelta(hours=index), float(index)) for index in range(25)]
        features = features_for_window("station-a", history)
        self.assertEqual(features["water_level_at_prediction_m"], 24.0)
        self.assertEqual(features["water_level_lag_1h_m"], 23.0)
        self.assertEqual(features["water_level_lag_24h_m"], 0.0)
        self.assertNotIn(TARGET, features)

    def test_feature_builder_rejects_a_gap_in_hourly_inputs(self):
        start = datetime(2030, 1, 1)
        history = [(start + timedelta(hours=index), float(index)) for index in range(25)]
        history[12] = (history[12][0] + timedelta(minutes=30), history[12][1])
        with self.assertRaisesRegex(ValueError, "exactly one hour apart"):
            features_for_window("station-a", history)

    def test_split_has_non_overlapping_global_chronological_ranges(self):
        partitions = chronological_split(self.samples)
        ranges = {
            name: [row["feature_timestamp"] for row in rows]
            for name, rows in partitions.items()
        }
        self.assertLess(max(ranges["train"]), min(ranges["validation"]))
        self.assertLess(max(ranges["validation"]), min(ranges["test"]))
        for station_id in self.metadata["stations"]:
            station_ranges = {
                name: [
                    row["feature_timestamp"]
                    for row in rows
                    if row["station_id"] == station_id
                ]
                for name, rows in partitions.items()
            }
            self.assertTrue(all(station_ranges.values()))

    def test_saved_model_loads_and_predicts_from_latest_dataset_window(self):
        self.assertEqual(self.metadata["model_name"], "RandomForestRegressor")
        self.assertIn("predict", dir(self.model))
        result = create_forecast()
        self.assertEqual(result["input_source"], "cleaned_dataset")
        self.assertEqual(
            datetime.strptime(result["target_timestamp"], "%Y-%m-%d %H:%M:%S")
            - datetime.strptime(result["observed_through"], "%Y-%m-%d %H:%M:%S"),
            timedelta(hours=1),
        )
        self.assertTrue(math.isfinite(result["predicted_water_level"]))

    def test_api_rejects_short_or_timezone_aware_observation_windows(self):
        with self.assertRaises(ValueError):
            FloodForecastRequest(
                station_id=self.metadata["stations"][0],
                observations=[
                    {
                        "observed_at": (datetime(2030, 1, 1) + timedelta(hours=index)).isoformat(),
                        "water_level_m": float(index),
                    }
                    for index in range(24)
                ],
            )
        with self.assertRaises(ValueError):
            FloodForecastRequest(
                station_id=self.metadata["stations"][0],
                observations=[
                    {
                        "observed_at": (
                            datetime(2030, 1, 1, tzinfo=timezone.utc)
                            + timedelta(hours=index)
                        ).isoformat(),
                        "water_level_m": float(index),
                    }
                    for index in range(25)
                ],
            )

    def test_api_returns_forecast_for_valid_observation_window(self):
        start = datetime(2030, 1, 1)
        request = FloodForecastRequest(
            station_id=self.metadata["stations"][0],
            observations=[
                {
                    "observed_at": (start + timedelta(hours=index)).isoformat(),
                    "water_level_m": 1.0 + index / 100,
                }
                for index in range(25)
            ],
        )
        result = flood_forecast(request)
        self.assertEqual(result["station_id"], request.station_id)
        self.assertEqual(result["unit"], "m")
        self.assertEqual(result["target_timestamp"], "2030-01-02 01:00:00")

    def test_api_rejects_non_finite_values_gaps_and_unknown_stations(self):
        start = datetime(2030, 1, 1)
        readings = [
            {
                "observed_at": (start + timedelta(hours=index)).isoformat(),
                "water_level_m": 1.0 + index / 100,
            }
            for index in range(25)
        ]
        with self.assertRaises(ValueError):
            FloodForecastRequest(
                station_id=self.metadata["stations"][0],
                observations=[{**readings[0], "water_level_m": float("nan")}, *readings[1:]],
            )

        gapped_readings = [*readings]
        gapped_readings[12] = {
            **gapped_readings[12],
            "observed_at": (start + timedelta(hours=12, minutes=30)).isoformat(),
        }
        gapped_request = FloodForecastRequest(
            station_id=self.metadata["stations"][0],
            observations=gapped_readings,
        )
        with self.assertRaises(HTTPException) as gap_error:
            flood_forecast(gapped_request)
        self.assertEqual(gap_error.exception.status_code, 422)

        unknown_request = FloodForecastRequest(
            station_id="untrained-gauge",
            observations=readings,
        )
        with self.assertRaises(HTTPException) as station_error:
            flood_forecast(unknown_request)
        self.assertEqual(station_error.exception.status_code, 422)

    def test_missing_saved_model_returns_service_unavailable(self):
        with (
            patch.object(flood_prediction, "MODEL_PATH", ROOT / "models" / "missing-smoke-model.joblib"),
            patch.object(
                flood_prediction,
                "METADATA_PATH",
                ROOT / "models" / "missing-smoke-model.json",
            ),
        ):
            flood_prediction.load_forecast_model.cache_clear()
            try:
                with self.assertRaises(HTTPException) as unavailable:
                    flood_forecast(FloodForecastRequest())
                self.assertEqual(unavailable.exception.status_code, 503)
            finally:
                flood_prediction.load_forecast_model.cache_clear()


if __name__ == "__main__":
    unittest.main()
