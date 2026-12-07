#!/usr/bin/env python3
"""Normalize the official rainfall and river-level CSVs without imputing data."""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sqlite3
import tempfile
from collections import Counter, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

MISSING = {"", "-", "na", "n/a", "null", "none", "nan"}
TIME_FORMATS = (
    "%d-%m-%Y %H:%M",
    "%d-%m-%Y %H:%M:%S",
    "%d/%m/%Y %H:%M",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
)
OUTPUTS = (
    "data/interim/rainfall_clean.csv",
    "data/interim/river_water_level_clean.csv",
    "data/interim/station_alignment_candidates.csv",
    "data/interim/column_metadata.json",
    "data/interim/preprocessing_summary.json",
    "data/interim/aligned_hourly.csv",
    "data/processed/river_water_level_one_hour_ahead.csv",
)


class PreparationError(Exception):
    """Expected input or data-quality failure with an actionable message."""


def normalize_header(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", value.casefold())


def to_snake_case(value: str) -> str:
    result = re.sub(r"[^A-Za-z0-9]+", "_", value).strip("_").lower()
    return result or "unnamed_column"


def is_missing(value: str | None) -> bool:
    return value is None or value.strip().casefold() in MISSING


def parse_datetime(value: str | None) -> datetime | None:
    if is_missing(value):
        return None
    text = value.strip()
    for pattern in TIME_FORMATS:
        try:
            return datetime.strptime(text, pattern)
        except ValueError:
            continue
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        return parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def normalized_row_value(value: str | None) -> str:
    if is_missing(value):
        return ""
    return value.strip()


def find_column(
    headers: list[str],
    role: str,
    exact: str | None,
    candidates: Iterable[str],
    contains: Iterable[str] = (),
) -> str:
    if exact:
        if exact not in headers:
            raise PreparationError(
                f"Configured {role} column {exact!r} is not in CSV headers: {headers}"
            )
        return exact
    normalized = {header: normalize_header(header) for header in headers}
    matches = [
        header
        for header, key in normalized.items()
        if key in set(candidates) or any(term in key for term in contains)
    ]
    if len(matches) != 1:
        raise PreparationError(
            f"Could not select one {role} column automatically; found {matches or 'none'} "
            f"among headers {headers}. Re-run with the corresponding --{role}-column option."
        )
    return matches[0]


def station_identifier(row: dict[str, str], columns: dict[str, str | None]) -> str:
    components = []
    for role in ("agency", "state_code", "district_code", "station"):
        header = columns.get(role)
        value = normalized_row_value(row.get(header, "")) if header else ""
        if role == "station":
            value = " ".join(value.split()).casefold()
        components.append(value.casefold())
    if not components[-1]:
        raise PreparationError("A source row has no station name/identifier.")
    return "|".join(components)


def numeric_value(value: str | None) -> float | None:
    if is_missing(value):
        return None
    try:
        number = float(value.strip())
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius_km = 6371.0088
    lat1_rad, lat2_rad = math.radians(lat1), math.radians(lat2)
    delta_lat = math.radians(lat2 - lat1)
    delta_lon = math.radians(lon2 - lon1)
    value = (
        math.sin(delta_lat / 2) ** 2
        + math.cos(lat1_rad) * math.cos(lat2_rad) * math.sin(delta_lon / 2) ** 2
    )
    return 2 * radius_km * math.asin(math.sqrt(min(1.0, value)))


def read_source(
    connection: sqlite3.Connection,
    files: list[Path],
    kind: str,
    output_path: Path,
    explicit_timestamp: str | None,
    explicit_station: str | None,
    explicit_measurement: str | None,
) -> dict[str, Any]:
    if not files:
        raise PreparationError(f"No source CSV files found for {kind}.")
    table = "rainfall" if kind == "rainfall" else "river_level"
    station_table = f"{table}_stations"
    connection.execute(
        f"CREATE TABLE {table} ("
        "station_id TEXT NOT NULL, observed_at TEXT NOT NULL, value REAL, "
        "measurement_text TEXT NOT NULL, row_json TEXT NOT NULL, "
        "source_file TEXT NOT NULL, source_row INTEGER NOT NULL, "
        "PRIMARY KEY (station_id, observed_at))"
    )
    connection.execute(
        f"CREATE TABLE {station_table} ("
        "station_id TEXT PRIMARY KEY, station_name TEXT, agency TEXT, state TEXT, "
        "district TEXT, basin TEXT, river TEXT, tributary TEXT, latitude REAL, longitude REAL)"
    )
    counts: Counter[str] = Counter()
    stations: dict[str, dict[str, Any]] = {}
    metadata: dict[str, Any] = {
        "kind": kind,
        "files": [],
        "original_to_normalized_columns": {},
        "timestamp_column": None,
        "station_column": None,
        "measurement_column": None,
        "unit_from_header": None,
        "timezone": (
            "Unspecified in the official files; naive timestamps are retained as source time. "
            "If an explicit offset is present in another input file, it is normalized to UTC."
        ),
        "duplicate_rule": "Keep the first valid row for each standardized station and parsed timestamp, in sorted source-file then source-row order; record conflicting duplicates.",
        "missing_rule": "Blank, NA-like values, and '-' are missing; measurement missingness is preserved as an empty value and never converted to zero.",
        "suspicious_value_rule": "Negative and extreme values are counted and retained for review.",
    }

    for path in sorted(files):
        with path.open("r", encoding="utf-8-sig", newline="") as source:
            reader = csv.DictReader(source)
            original_headers = [name for name in (reader.fieldnames or []) if name]
            if not original_headers:
                raise PreparationError(f"{path.name} contains no CSV header.")
            normalized = [to_snake_case(header) for header in original_headers]
            if len(set(normalized)) != len(normalized):
                raise PreparationError(
                    f"{path.name} has headers that collide after normalization: "
                    f"{original_headers} -> {normalized}"
                )
            header_map = dict(zip(original_headers, normalized))

            timestamp_column = find_column(
                original_headers,
                "timestamp",
                explicit_timestamp,
                {"dataacquisitiontime", "timestamp", "datetime", "observedat"},
                ("timestamp", "datetime"),
            )
            station_column = find_column(
                original_headers,
                "station",
                explicit_station,
                {"station", "stationname", "stationid", "stationcode", "gaugeid"},
            )
            measurement_contains = (
                ("rainfall", "precipitation")
                if kind == "rainfall"
                else ("riverwaterlevel", "waterlevel")
            )
            measurement_column = find_column(
                original_headers,
                "measurement",
                explicit_measurement,
                set(),
                measurement_contains,
            )
            columns: dict[str, str | None] = {
                "station": station_column,
                "agency": next(
                    (header for header in original_headers if normalize_header(header) == "agency"),
                    None,
                ),
                "state_code": next(
                    (header for header in original_headers if normalize_header(header) == "statelgdcode"),
                    None,
                ),
                "district_code": next(
                    (header for header in original_headers if normalize_header(header) == "districtlgdcode"),
                    None,
                ),
            }
            location_columns = {
                key: next(
                    (header for header in original_headers if normalize_header(header) == aliases),
                    None,
                )
                for key, aliases in (
                    ("state", "state"),
                    ("district", "district"),
                    ("basin", "basin"),
                    ("river", "river"),
                    ("tributary", "tributary"),
                    ("latitude", "latitude"),
                    ("longitude", "longitude"),
                )
            }
            metadata["files"].append(
                {
                    "name": path.name,
                    "bytes": path.stat().st_size,
                    "headers": original_headers,
                    "rows_read": 0,
                }
            )
            metadata["original_to_normalized_columns"][path.name] = header_map
            metadata["timestamp_column"] = timestamp_column
            metadata["station_column"] = station_column
            metadata["measurement_column"] = measurement_column
            unit_match = re.search(r"\(([^)]+)\)", measurement_column)
            metadata["unit_from_header"] = unit_match.group(1) if unit_match else None

            for source_row, original_row in enumerate(reader, start=2):
                if not any(value for value in original_row.values() if value is not None):
                    continue
                counts["rows_read"] += 1
                metadata["files"][-1]["rows_read"] += 1
                row = {
                    header: normalized_row_value(original_row.get(header, ""))
                    for header in original_headers
                }
                observed = parse_datetime(row.get(timestamp_column))
                if observed is None:
                    counts["invalid_or_missing_timestamps_dropped"] += 1
                    continue
                try:
                    station_id = station_identifier(row, columns)
                except PreparationError:
                    counts["missing_station_identifiers_dropped"] += 1
                    continue

                raw_measurement = row.get(measurement_column, "")
                measurement = numeric_value(raw_measurement)
                if is_missing(raw_measurement):
                    counts["missing_measurements_retained"] += 1
                elif measurement is None:
                    counts["invalid_numeric_measurements_retained"] += 1
                else:
                    if measurement < 0:
                        counts["negative_measurements_retained_for_review"] += 1
                    if kind == "rainfall" and measurement > 500:
                        counts["rainfall_over_500_mm_retained_for_review"] += 1

                cleaned_row = {
                    header_map[header]: value for header, value in row.items()
                }
                cleaned_row["observed_at"] = observed.isoformat(sep=" ")
                cleaned_row["station_id"] = station_id
                cleaned_row["source_file"] = path.name
                cleaned_row["source_row"] = str(source_row)
                row_json = json.dumps(cleaned_row, ensure_ascii=False)
                cursor = connection.execute(
                    f"INSERT OR IGNORE INTO {table} VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        station_id,
                        observed.isoformat(sep=" "),
                        measurement,
                        raw_measurement,
                        row_json,
                        path.name,
                        source_row,
                    ),
                )
                if cursor.rowcount == 0:
                    counts["duplicate_station_timestamp_dropped"] += 1
                    existing = connection.execute(
                        f"SELECT measurement, measurement_text FROM {table} "
                        "WHERE station_id = ? AND observed_at = ?",
                        (station_id, observed.isoformat(sep=" ")),
                    ).fetchone()
                    if existing and (
                        (existing[0] is not None and measurement is not None and existing[0] != measurement)
                        or (
                            existing[0] is None
                            and measurement is None
                            and existing[1] != raw_measurement
                        )
                    ):
                        counts["conflicting_duplicate_measurements"] += 1
                    continue
                counts["rows_retained"] += 1

                if station_id not in stations:
                    location: dict[str, Any] = {
                        "station_id": station_id,
                        "station_name": row.get(station_column, ""),
                        "agency": row.get(columns["agency"], "") if columns["agency"] else "",
                    }
                    for key, header in location_columns.items():
                        value = row.get(header, "") if header else ""
                        location[key] = value
                    location["latitude"] = numeric_value(location["latitude"])
                    location["longitude"] = numeric_value(location["longitude"])
                    stations[station_id] = location
                    connection.execute(
                        f"INSERT OR IGNORE INTO {station_table} VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            station_id,
                            location["station_name"],
                            location["agency"],
                            location["state"],
                            location["district"],
                            location["basin"],
                            location["river"],
                            location["tributary"],
                            location["latitude"],
                            location["longitude"],
                        ),
                    )
                if counts["rows_read"] % 10000 == 0:
                    connection.commit()
        connection.commit()

    with output_path.open("w", encoding="utf-8", newline="") as output:
        writer: csv.DictWriter[str] | None = None
        for (row_json,) in connection.execute(
            f"SELECT row_json FROM {table} ORDER BY station_id, observed_at, source_file, source_row"
        ):
            row = json.loads(row_json)
            if writer is None:
                writer = csv.DictWriter(output, fieldnames=list(row))
                writer.writeheader()
            writer.writerow(row)
    if counts["rows_retained"] == 0:
        raise PreparationError(f"No valid records remained for {kind}.")

    coverage = connection.execute(
        f"SELECT MIN(observed_at), MAX(observed_at) FROM {table}"
    ).fetchone()
    station_count = connection.execute(
        f"SELECT COUNT(*) FROM {station_table}"
    ).fetchone()[0]
    counts["station_count"] = station_count
    counts["first_timestamp"] = coverage[0]
    counts["last_timestamp"] = coverage[1]
    counts["files_count"] = len(files)
    for key in (
        "invalid_or_missing_timestamps_dropped",
        "missing_station_identifiers_dropped",
        "duplicate_station_timestamp_dropped",
        "conflicting_duplicate_measurements",
        "missing_measurements_retained",
        "invalid_numeric_measurements_retained",
        "negative_measurements_retained_for_review",
        "rainfall_over_500_mm_retained_for_review",
    ):
        counts.setdefault(key, 0)
    metadata["summary"] = dict(counts)
    return {
        "kind": kind,
        "table": table,
        "station_table": station_table,
        "counts": dict(counts),
        "stations": stations,
        "metadata": metadata,
    }


def station_text(value: Any) -> str:
    return " ".join(str(value or "").split()).casefold()


def build_alignment_candidates(
    connection: sqlite3.Connection,
    rainfall_stations: dict[str, dict[str, Any]],
    river_stations: dict[str, dict[str, Any]],
    output_path: Path,
) -> dict[str, Any]:
    candidates: list[dict[str, Any]] = []
    without_coordinates = 0
    for river_id, river in river_stations.items():
        if river["latitude"] is None or river["longitude"] is None:
            without_coordinates += 1
            continue
        for rainfall_id, rainfall in rainfall_stations.items():
            if rainfall["latitude"] is None or rainfall["longitude"] is None:
                continue
            shared_rows = connection.execute(
                "SELECT r.observed_at, r.value, w.value "
                "FROM rainfall r JOIN river_level w ON w.observed_at = r.observed_at "
                "WHERE r.station_id = ? AND w.station_id = ? "
                "ORDER BY r.observed_at",
                (rainfall_id, river_id),
            )
            shared_count = 0
            shared_start = ""
            shared_end = ""
            window_buffer: deque[
                tuple[datetime, float | None, float | None]
            ] = deque(maxlen=26)
            consecutive_length = 0
            longest_consecutive_length = 0
            potential_model_rows = 0
            previous_time: datetime | None = None
            for timestamp, rainfall_value, river_value in shared_rows:
                observed = datetime.fromisoformat(timestamp)
                shared_count += 1
                if not shared_start:
                    shared_start = timestamp
                shared_end = timestamp
                if (
                    previous_time is not None
                    and observed - previous_time == timedelta(hours=1)
                ):
                    consecutive_length += 1
                else:
                    consecutive_length = 1
                longest_consecutive_length = max(
                    longest_consecutive_length, consecutive_length
                )
                previous_time = observed
                window_buffer.append((observed, rainfall_value, river_value))
                if len(window_buffer) == 26:
                    window = list(window_buffer)
                    contiguous = all(
                        window[index][0] - window[index - 1][0]
                        == timedelta(hours=1)
                        for index in range(1, len(window))
                    )
                    rain_complete = all(
                        window[index][1] is not None for index in range(1, 25)
                    ) and all(
                        window[index][1] is not None for index in (0, 12, 18, 21, 23)
                    )
                    level_complete = all(
                        window[index][2] is not None
                        for index in (0, 12, 18, 21, 23, 24, 25)
                    )
                    if contiguous and rain_complete and level_complete:
                        potential_model_rows += 1
            candidates.append(
                {
                    "river_station_id": river_id,
                    "river_station": river["station_name"],
                    "river_district": river["district"],
                    "river_basin": river["basin"],
                    "river_name": river["river"],
                    "rainfall_station_id": rainfall_id,
                    "rainfall_station": rainfall["station_name"],
                    "rainfall_district": rainfall["district"],
                    "rainfall_basin": rainfall["basin"],
                    "rainfall_river": rainfall["river"],
                    "distance_km": round(
                        haversine_km(
                            river["latitude"],
                            river["longitude"],
                            rainfall["latitude"],
                            rainfall["longitude"],
                        ),
                        3,
                    ),
                    "same_district_label": bool(
                        station_text(river["district"])
                        and station_text(river["district"]) == station_text(rainfall["district"])
                    ),
                    "same_basin_label": bool(
                        station_text(river["basin"])
                        and station_text(river["basin"]) == station_text(rainfall["basin"])
                    ),
                    "same_river_label": bool(
                        station_text(river["river"])
                        and station_text(river["river"]) == station_text(rainfall["river"])
                    ),
                    "same_timestamp_count": shared_count,
                    "shared_timestamp_start": shared_start,
                    "shared_timestamp_end": shared_end,
                    "longest_consecutive_hourly_run": longest_consecutive_length,
                    "potential_1h_rows_before_map_review": potential_model_rows,
                    "verified_hydrological_relation": False,
                }
            )
    candidates.sort(
        key=lambda item: (
            item["river_station_id"],
            item["distance_km"],
            not item["same_basin_label"],
            not item["same_river_label"],
        )
    )
    if candidates:
        with output_path.open("w", encoding="utf-8", newline="") as output:
            writer = csv.DictWriter(output, fieldnames=list(candidates[0]))
            writer.writeheader()
            writer.writerows(candidates)
    return {
        "river_station_count": len(river_stations),
        "rainfall_station_count": len(rainfall_stations),
        "candidate_pair_count": len(candidates),
        "candidate_pairs_with_common_timestamps": sum(
            item["same_timestamp_count"] > 0 for item in candidates
        ),
        "candidate_pairs_with_potential_1h_windows": sum(
            item["potential_1h_rows_before_map_review"] > 0 for item in candidates
        ),
        "river_stations_without_coordinates": without_coordinates,
        "candidate_method": (
            "Haversine distance between source coordinates, with district/basin/river label "
            "comparisons where provided. Candidates are exploratory only and are never accepted "
            "as hydrological mappings automatically."
        ),
        "map_required_for_merge": True,
    }


def load_mapping_file(
    path: Path,
    rainfall_stations: dict[str, dict[str, Any]],
    river_stations: dict[str, dict[str, Any]],
) -> list[dict[str, str]]:
    mappings: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    required = {"river_station_id", "rainfall_station_id", "evidence"}
    with path.open("r", encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        if not required.issubset(set(reader.fieldnames or [])):
            raise PreparationError(
                "Station map CSV must have columns: river_station_id,rainfall_station_id,evidence"
            )
        for row_number, row in enumerate(reader, start=2):
            river_id = (row.get("river_station_id") or "").strip()
            rainfall_id = (row.get("rainfall_station_id") or "").strip()
            evidence = (row.get("evidence") or "").strip()
            if not river_id and not rainfall_id and not evidence:
                continue
            if not river_id or not rainfall_id or not evidence:
                raise PreparationError(
                    f"{path}:{row_number}: every mapping row needs station IDs and evidence."
                )
            if river_id not in river_stations:
                raise PreparationError(
                    f"{path}:{row_number}: unknown river_station_id {river_id!r}."
                )
            if rainfall_id not in rainfall_stations:
                raise PreparationError(
                    f"{path}:{row_number}: unknown rainfall_station_id {rainfall_id!r}."
                )
            pair = (river_id, rainfall_id)
            if pair in seen:
                raise PreparationError(f"{path}:{row_number}: duplicate mapping pair {pair}.")
            seen.add(pair)
            mappings.append(
                {
                    "river_station_id": river_id,
                    "rainfall_station_id": rainfall_id,
                    "evidence": evidence,
                }
            )
    if not mappings:
        raise PreparationError(f"No station mappings were provided in {path}.")
    return mappings


def write_join_and_supervised(
    connection: sqlite3.Connection,
    mappings: list[dict[str, str]],
    rainfall_stations: dict[str, dict[str, Any]],
    river_stations: dict[str, dict[str, Any]],
    aligned_path: Path,
    supervised_path: Path,
) -> dict[str, Any]:
    connection.execute(
        "CREATE TABLE aligned (river_station_id TEXT, rainfall_station_id TEXT, "
        "observed_at TEXT, rainfall_value REAL, river_value REAL, evidence TEXT, "
        "PRIMARY KEY (river_station_id, rainfall_station_id, observed_at))"
    )
    for mapping in mappings:
        connection.execute(
            "INSERT OR IGNORE INTO aligned "
            "SELECT ?, ?, r.observed_at, r.value, w.value, ? "
            "FROM rainfall r JOIN river_level w ON w.observed_at = r.observed_at "
            "WHERE r.station_id = ? AND w.station_id = ?",
            (
                mapping["river_station_id"],
                mapping["rainfall_station_id"],
                mapping["evidence"],
                mapping["rainfall_station_id"],
                mapping["river_station_id"],
            ),
        )
    connection.commit()
    aligned_count = connection.execute("SELECT COUNT(*) FROM aligned").fetchone()[0]
    first, last = connection.execute(
        "SELECT MIN(observed_at), MAX(observed_at) FROM aligned"
    ).fetchone()
    if aligned_count:
        with aligned_path.open("w", encoding="utf-8", newline="") as output:
            fieldnames = [
                "river_station_id",
                "rainfall_station_id",
                "observed_at",
                "rainfall_mm",
                "river_water_level_m",
                "mapping_evidence",
                "river_station",
                "rainfall_station",
                "river_district",
                "rainfall_district",
                "river_basin",
                "rainfall_basin",
                "river_name",
            ]
            writer = csv.DictWriter(output, fieldnames=fieldnames)
            writer.writeheader()
            for row in connection.execute(
                "SELECT river_station_id, rainfall_station_id, observed_at, "
                "rainfall_value, river_value, evidence FROM aligned "
                "ORDER BY river_station_id, rainfall_station_id, observed_at"
            ):
                river = river_stations[row[0]]
                rainfall = rainfall_stations[row[1]]
                writer.writerow(
                    {
                        "river_station_id": row[0],
                        "rainfall_station_id": row[1],
                        "observed_at": row[2],
                        "rainfall_mm": "" if row[3] is None else row[3],
                        "river_water_level_m": "" if row[4] is None else row[4],
                        "mapping_evidence": row[5],
                        "river_station": river["station_name"],
                        "rainfall_station": rainfall["station_name"],
                        "river_district": river["district"],
                        "rainfall_district": rainfall["district"],
                        "river_basin": river["basin"],
                        "rainfall_basin": rainfall["basin"],
                        "river_name": river["river"],
                    }
                )
    else:
        aligned_path.unlink(missing_ok=True)

    eligible_count = 0
    skipped_gap = 0
    skipped_missing_feature = 0
    skipped_missing_target = 0
    feature_names = [
        "water_level_lag_1h_m",
        "water_level_lag_3h_m",
        "water_level_lag_6h_m",
        "water_level_lag_12h_m",
        "water_level_lag_24h_m",
        "rainfall_lag_1h_mm",
        "rainfall_lag_3h_mm",
        "rainfall_lag_6h_mm",
        "rainfall_lag_12h_mm",
        "rainfall_lag_24h_mm",
        "rainfall_sum_previous_3h_mm",
        "rainfall_sum_previous_6h_mm",
        "rainfall_sum_previous_24h_mm",
        "hour_of_day",
        "month",
        "target_water_level_1h_ahead_m",
    ]
    with supervised_path.open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(
            output,
            fieldnames=[
                "river_station_id",
                "rainfall_station_id",
                "feature_timestamp",
                *feature_names,
            ],
        )
        writer.writeheader()
        for mapping in mappings:
            cursor = connection.execute(
                "SELECT observed_at, rainfall_value, river_value FROM aligned "
                "WHERE river_station_id = ? AND rainfall_station_id = ? "
                "ORDER BY observed_at",
                (
                    mapping["river_station_id"],
                    mapping["rainfall_station_id"],
                ),
            )
            iterator = iter(cursor)
            previous: deque[tuple[datetime, float | None, float | None]] = deque(
                maxlen=24
            )
            current_row = next(iterator, None)
            while current_row is not None:
                next_row = next(iterator, None)
                current = (
                    datetime.fromisoformat(current_row[0]),
                    current_row[1],
                    current_row[2],
                )
                history = list(previous)
                if len(history) == 24:
                    combined = [*history, current]
                    contiguous = all(
                        combined[index][0] - combined[index - 1][0]
                        == timedelta(hours=1)
                        for index in range(1, len(combined))
                    )
                    if not contiguous:
                        skipped_gap += 1
                    elif any(item[1] is None for item in combined[-24:]):
                        skipped_missing_feature += 1
                    else:
                        target_value = next_row[2] if next_row is not None else None
                        next_time = (
                            datetime.fromisoformat(next_row[0])
                            if next_row is not None
                            else None
                        )
                        if (
                            target_value is None
                            or next_time != current[0] + timedelta(hours=1)
                        ):
                            skipped_missing_target += 1
                        else:
                            lags = {1, 3, 6, 12, 24}
                            level_lags: dict[int, float | None] = {}
                            rain_lags: dict[int, float | None] = {}
                            all_lag_values_present = True
                            for lag in lags:
                                timestamp = current[0] - timedelta(hours=lag)
                                matched = next(
                                    (item for item in history if item[0] == timestamp),
                                    None,
                                )
                                if matched is None:
                                    all_lag_values_present = False
                                    break
                                level_lags[lag] = matched[2]
                                rain_lags[lag] = matched[1]
                                if matched[2] is None or matched[1] is None:
                                    all_lag_values_present = False
                                    break
                            if not all_lag_values_present or current[2] is None:
                                skipped_missing_feature += 1
                            else:
                                prior_rain = combined[-24:]
                                row: dict[str, Any] = {
                                    "river_station_id": mapping["river_station_id"],
                                    "rainfall_station_id": mapping["rainfall_station_id"],
                                    "feature_timestamp": current[0].isoformat(sep=" "),
                                    "water_level_lag_1h_m": level_lags[1],
                                    "water_level_lag_3h_m": level_lags[3],
                                    "water_level_lag_6h_m": level_lags[6],
                                    "water_level_lag_12h_m": level_lags[12],
                                    "water_level_lag_24h_m": level_lags[24],
                                    "rainfall_lag_1h_mm": rain_lags[1],
                                    "rainfall_lag_3h_mm": rain_lags[3],
                                    "rainfall_lag_6h_mm": rain_lags[6],
                                    "rainfall_lag_12h_mm": rain_lags[12],
                                    "rainfall_lag_24h_mm": rain_lags[24],
                                    "rainfall_sum_previous_3h_mm": sum(
                                        item[1] for item in combined[-3:] if item[1] is not None
                                    ),
                                    "rainfall_sum_previous_6h_mm": sum(
                                        item[1] for item in combined[-6:] if item[1] is not None
                                    ),
                                    "rainfall_sum_previous_24h_mm": sum(
                                        item[1] for item in prior_rain if item[1] is not None
                                    ),
                                    "hour_of_day": current[0].hour,
                                    "month": current[0].month,
                                    "target_water_level_1h_ahead_m": target_value,
                                }
                                writer.writerow(row)
                                eligible_count += 1
                previous.append(current)
                current_row = next_row

    if eligible_count == 0:
        supervised_path.unlink(missing_ok=True)
    return {
        "approved_mapping_count": len(mappings),
        "mapping_evidence": mappings,
        "exact_timestamp_join_rows": aligned_count,
        "aligned_time_coverage": {"start": first, "end": last},
        "aligned_hourly_path": str(aligned_path),
        "model_ready_rows": eligible_count,
        "model_ready_path": str(supervised_path) if eligible_count else None,
        "model_ready_rows_skipped_for_hourly_gaps": skipped_gap,
        "model_ready_rows_skipped_for_missing_features": skipped_missing_feature,
        "model_ready_rows_skipped_for_missing_or_nonhourly_target": skipped_missing_target,
        "feature_policy": (
            "Input features use only rainfall and river-level observations at or before the feature timestamp. "
            "The target is the river level exactly one hour later. Requires 24 contiguous preceding matched "
            "hourly points for rain windows and the 24-hour level lag; no interpolation or missing-to-zero."
        ),
        "timezone_note": (
            "Timestamps are treated as source-local naive clock times because no timezone is declared."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--rainfall", type=Path, action="append", help="Rainfall CSV; repeat to combine files.")
    parser.add_argument("--river", type=Path, action="append", help="River level CSV; repeat to combine files.")
    parser.add_argument(
        "--station-map",
        type=Path,
        help=(
            "Evidence-backed CSV with river_station_id,rainfall_station_id,evidence. "
            "Without this file the script only writes cleaned sources and spatial candidates."
        ),
    )
    parser.add_argument("--timestamp-column", help="Explicit timestamp column used for both inputs.")
    parser.add_argument("--station-column", help="Explicit station column used for both inputs.")
    parser.add_argument("--rainfall-column", help="Explicit rainfall measurement column.")
    parser.add_argument("--river-level-column", help="Explicit river-level measurement column.")
    parser.add_argument(
        "--force",
        action="store_true",
        help="Replace generated interim/processed outputs after inspecting them.",
    )
    args = parser.parse_args()
    root = args.root.resolve()
    rainfall_files = [path.resolve() for path in args.rainfall] if args.rainfall else sorted(
        (root / "data" / "raw" / "rainfall").glob("*.csv")
    )
    river_files = [path.resolve() for path in args.river] if args.river else sorted(
        (root / "data" / "raw" / "river_water_level").glob("*.csv")
    )
    rainfall_files = [path for path in rainfall_files if path.is_file()]
    river_files = [path for path in river_files if path.is_file()]
    if not rainfall_files or not river_files:
        raise PreparationError(
            "Both rainfall and river-level CSVs are required. Place official files in "
            "data/raw/rainfall/ and data/raw/river_water_level/ or pass --rainfall/--river."
        )

    path_by_output = {
        relative: root / relative for relative in OUTPUTS
    }
    required_output_names = OUTPUTS
    existing = [
        path_by_output[name]
        for name in required_output_names
        if path_by_output[name].exists()
    ]
    if existing and not args.force:
        raise PreparationError(
            "Refusing to overwrite existing generated outputs. Inspect them, then re-run with "
            "--force if replacement is intended: "
            + ", ".join(str(path.relative_to(root)) for path in existing)
        )
    if args.force and not args.station_map:
        for relative in OUTPUTS[5:]:
            path_by_output[relative].unlink(missing_ok=True)
    for name in required_output_names:
        path_by_output[name].parent.mkdir(parents=True, exist_ok=True)

    summary: dict[str, Any] = {
        "sources": {
            "rainfall": [path.name for path in rainfall_files],
            "river_water_level": [path.name for path in river_files],
        },
        "transformations": [
            "Normalize source column names to snake_case and retain an original-to-normalized mapping sidecar.",
            "Parse source timestamps and add observed_at in ISO-like naive source-local format.",
            "Create station_id as agency|state-LGD-code|district-LGD-code|normalized-station-name.",
            "Sort clean output by station_id then observed_at.",
            "Drop rows with invalid/missing timestamps or station identifiers.",
            "Keep the first source-ordered row for duplicate station/timestamp; count duplicates and conflicting values.",
            "Treat blank/NA/- as missing, not zero; retain missing measurements in cleaned output.",
            "Flag negative and >500 mm rainfall values for review without deleting them.",
            "Preserve raw CSVs unchanged; no interpolation or imputation.",
        ],
        "join_status": "not attempted without an evidence-backed station map",
    }

    with tempfile.TemporaryDirectory(prefix="disaster-prep-") as temp_dir:
        connection = sqlite3.connect(Path(temp_dir) / "stage.sqlite")
        connection.execute("PRAGMA journal_mode=OFF")
        connection.execute("PRAGMA synchronous=OFF")
        rainfall = read_source(
            connection,
            rainfall_files,
            "rainfall",
            path_by_output["data/interim/rainfall_clean.csv"],
            args.timestamp_column,
            args.station_column,
            args.rainfall_column,
        )
        river = read_source(
            connection,
            river_files,
            "river_level",
            path_by_output["data/interim/river_water_level_clean.csv"],
            args.timestamp_column,
            args.station_column,
            args.river_level_column,
        )
        path_by_output["data/interim/column_metadata.json"].write_text(
            json.dumps(
                {"rainfall": rainfall["metadata"], "river_water_level": river["metadata"]},
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        alignment = build_alignment_candidates(
            connection,
            rainfall["stations"],
            river["stations"],
            path_by_output["data/interim/station_alignment_candidates.csv"],
        )
        overlap_start = max(
            datetime.fromisoformat(rainfall["counts"]["first_timestamp"]),
            datetime.fromisoformat(river["counts"]["first_timestamp"]),
        )
        overlap_end = min(
            datetime.fromisoformat(rainfall["counts"]["last_timestamp"]),
            datetime.fromisoformat(river["counts"]["last_timestamp"]),
        )
        alignment["overall_timestamp_overlap"] = {
            "start": overlap_start.isoformat(sep=" "),
            "end": overlap_end.isoformat(sep=" "),
            "exists": overlap_start <= overlap_end,
        }
        alignment["shared_district_label_pairs"] = sum(
            1
            for river_station in river["stations"].values()
            for rainfall_station in rainfall["stations"].values()
            if station_text(river_station["district"])
            and station_text(river_station["district"])
            == station_text(rainfall_station["district"])
        )
        summary["rainfall"] = rainfall["counts"]
        summary["river_water_level"] = river["counts"]
        summary["alignment"] = alignment

        if args.station_map:
            mappings = load_mapping_file(
                args.station_map.resolve(), rainfall["stations"], river["stations"]
            )
            summary["aligned"] = write_join_and_supervised(
                connection,
                mappings,
                rainfall["stations"],
                river["stations"],
                path_by_output["data/interim/aligned_hourly.csv"],
                path_by_output["data/processed/river_water_level_one_hour_ahead.csv"],
            )
            summary["join_status"] = (
                "Exact timestamp join performed only for user-supplied mappings with non-empty evidence."
            )
        else:
            summary["join_status"] = (
                "No merge or model-ready dataset created: station representativeness requires "
                "operator/researcher-reviewed evidence in --station-map."
            )
        connection.close()

    path_by_output["data/interim/preprocessing_summary.json"].write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    if not args.station_map:
        print(
            "\nNo rainfall-to-river join or model-ready output was fabricated. "
            "Review station_alignment_candidates.csv and provide an evidence-backed station map."
        )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (PreparationError, OSError, csv.Error, sqlite3.Error, ValueError) as error:
        raise SystemExit(f"Preparation failed: {error}") from error
