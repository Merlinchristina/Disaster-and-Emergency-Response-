"""Shared feature contract for next-hour river-level forecasts."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

TIMESTAMP_FORMAT = "%Y-%m-%d %H:%M:%S"
RAW_FEATURES = [
    "water_level_at_prediction_m",
    "water_level_lag_1h_m",
    "water_level_lag_3h_m",
    "water_level_lag_6h_m",
    "water_level_lag_12h_m",
    "water_level_lag_24h_m",
    "water_level_mean_previous_3h_m",
    "water_level_mean_previous_6h_m",
    "water_level_mean_previous_24h_m",
    "hour_of_day",
    "month",
    "station_id",
]
TARGET = "target_water_level_1h_ahead_m"


def features_for_window(
    station_id: str, history: list[tuple[datetime, float]]
) -> dict[str, Any]:
    if len(history) != 25:
        raise ValueError("A forecast feature window must contain exactly 25 readings.")
    if not station_id.strip():
        raise ValueError("A non-empty station identifier is required.")
    for previous, current in zip(history, history[1:]):
        if current[0] - previous[0] != timedelta(hours=1):
            raise ValueError("Feature readings must be exactly one hour apart.")
    if any(not isinstance(level, (int, float)) for _, level in history):
        raise ValueError("Feature readings must all contain numeric water levels.")

    timestamp = history[-1][0]
    levels = [float(item[1]) for item in history]
    return {
        "station_id": station_id,
        "feature_timestamp": timestamp.strftime(TIMESTAMP_FORMAT),
        "water_level_at_prediction_m": levels[-1],
        "water_level_lag_1h_m": levels[-2],
        "water_level_lag_3h_m": levels[-4],
        "water_level_lag_6h_m": levels[-7],
        "water_level_lag_12h_m": levels[-13],
        "water_level_lag_24h_m": levels[-25],
        "water_level_mean_previous_3h_m": sum(levels[-3:]) / 3,
        "water_level_mean_previous_6h_m": sum(levels[-6:]) / 6,
        "water_level_mean_previous_24h_m": sum(levels[-24:]) / 24,
        "hour_of_day": timestamp.hour,
        "month": timestamp.month,
    }
