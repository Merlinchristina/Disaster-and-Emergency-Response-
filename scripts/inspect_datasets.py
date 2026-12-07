#!/usr/bin/env python3
"""Stream-profile CSV inputs and write a reproducible Markdown quality report."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import random
import re
import sqlite3
import statistics
import tempfile
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

RAINFALL_URL = (
    "https://www.nwdp.nwic.gov.in/en/dataset/"
    "rainfall-telemetry-hourly-tamil-nadu-sw-gw"
)
RIVER_URL = (
    "https://www.nwdp.nwic.gov.in/en/dataset/"
    "river-water-level-telemetry-hourly-tamil-nadu-sw-and-gw-department"
)
MISSING = {"", "-", "na", "n/a", "null", "none", "nan"}
LOCATION_TOKENS = (
    "station",
    "agency",
    "state",
    "district",
    "tehsil",
    "block",
    "village",
    "river",
    "basin",
    "tributary",
    "latitude",
    "longitude",
    "gauge",
    "location",
)
MEASUREMENT_TOKENS = ("rainfall", "precipitation", "waterlevel", "water_level")
TIMESTAMP_TOKENS = ("timestamp", "datetime", "acquisitiontime", "observedat")


def normalize_header(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", value.casefold())


def is_missing(value: str | None) -> bool:
    return value is None or value.strip().casefold() in MISSING


def parse_timestamp(value: str | None) -> datetime | None:
    if is_missing(value):
        return None
    text = value.strip()
    for pattern in (
        "%d-%m-%Y %H:%M",
        "%d-%m-%Y %H:%M:%S",
        "%d/%m/%Y %H:%M",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
    ):
        try:
            return datetime.strptime(text, pattern)
        except ValueError:
            pass
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def infer_type(values: list[str]) -> str:
    observed = [value.strip() for value in values if not is_missing(value)]
    if not observed:
        return "empty in sample"
    if all(value.casefold() in {"true", "false", "yes", "no"} for value in observed):
        return "boolean-like"
    if all(parse_timestamp(value) is not None for value in observed):
        return "datetime-like"
    try:
        for value in observed:
            int(value)
        return "integer"
    except ValueError:
        pass
    try:
        for value in observed:
            float(value)
        return "numeric"
    except ValueError:
        return "string"


def candidate_columns(headers: list[str], tokens: tuple[str, ...]) -> list[str]:
    return [
        header
        for header in headers
        if any(token in normalize_header(header) for token in tokens)
    ]


def select_profile_column(
    candidates: list[str], preferred_names: tuple[str, ...]
) -> str | None:
    normalized_candidates = {
        normalize_header(header): header for header in candidates
    }
    for preferred_name in preferred_names:
        if preferred_name in normalized_candidates:
            return normalized_candidates[preferred_name]
    return candidates[0] if len(candidates) == 1 else None


def profile_csv(path: Path, temp_root: Path) -> dict[str, Any]:
    report: dict[str, Any] = {
        "path": str(path),
        "name": path.name,
        "size_bytes": path.stat().st_size,
        "rows": 0,
        "columns": 0,
        "headers": [],
        "types": {},
        "examples": [],
        "missing": {},
        "duplicate_rows": 0,
        "duplicate_station_timestamp": 0,
        "timestamp_fields": [],
        "profile_timestamp_field": None,
        "timestamp_format_examples": {},
        "timestamp_coverage": None,
        "invalid_timestamps": 0,
        "station_fields": [],
        "profile_station_field": None,
        "unique_station_count": None,
        "station_examples": [],
        "location_fields": [],
        "location_examples": {},
        "numeric_summaries": {},
        "suspicious_measurements": {},
        "suspicious_measurement_examples": [],
        "sampling": {},
        "timeseries_screen": {},
        "read_error": None,
    }
    db_path = temp_root / f"{hashlib.sha1(str(path).encode()).hexdigest()}.sqlite"
    connection = sqlite3.connect(db_path)
    connection.executescript(
        """
        PRAGMA journal_mode=OFF;
        PRAGMA synchronous=OFF;
        CREATE TABLE row_hashes (value TEXT PRIMARY KEY);
        CREATE TABLE station_keys (value TEXT PRIMARY KEY);
        CREATE TABLE station_times (
            station_key TEXT NOT NULL,
            timestamp TEXT NOT NULL,
            PRIMARY KEY (station_key, timestamp)
        );
        CREATE TABLE location_values (
            field TEXT NOT NULL,
            value TEXT NOT NULL,
            PRIMARY KEY (field, value)
        );
        """
    )

    try:
        with path.open("r", encoding="utf-8-sig", newline="") as source:
            reader = csv.DictReader(source)
            headers = [header for header in (reader.fieldnames or []) if header]
            if not headers:
                raise ValueError("CSV has no header row or is empty.")
            report["headers"] = headers
            report["columns"] = len(headers)

            timestamp_fields = candidate_columns(headers, TIMESTAMP_TOKENS)
            if not timestamp_fields:
                timestamp_fields = [
                    header
                    for header in headers
                    if "date" in normalize_header(header)
                    and "update" not in normalize_header(header)
                ]
            station_fields = [
                header
                for header in headers
                if normalize_header(header)
                in {"station", "stationid", "stationcode", "stationname", "gaugeid"}
            ]
            location_fields = candidate_columns(headers, LOCATION_TOKENS)
            measurement_fields = candidate_columns(headers, MEASUREMENT_TOKENS)
            report["timestamp_fields"] = timestamp_fields
            report["station_fields"] = station_fields
            report["location_fields"] = location_fields
            timestamp_field = select_profile_column(
                timestamp_fields, ("observedat", "dataacquisitiontime")
            )
            station_field = select_profile_column(
                station_fields, ("stationid", "station")
            )
            report["profile_timestamp_field"] = timestamp_field
            report["profile_station_field"] = station_field

            missing_counts: Counter[str] = Counter()
            type_samples: dict[str, list[str]] = {header: [] for header in headers}
            numeric_count: Counter[str] = Counter()
            numeric_invalid: Counter[str] = Counter()
            numeric_sum: Counter[str] = Counter()
            numeric_negative: Counter[str] = Counter()
            numeric_zero: Counter[str] = Counter()
            rainfall_over_500: Counter[str] = Counter()
            suspicious_examples: list[dict[str, Any]] = []
            numeric_min: dict[str, float] = {}
            numeric_max: dict[str, float] = {}
            numeric_reservoir: dict[str, list[float]] = {}
            numeric_seen: Counter[str] = Counter()
            timestamp_formats: dict[str, Counter[str]] = {
                timestamp_field: Counter()
            } if timestamp_field else {}
            timestamp_min: datetime | None = None
            timestamp_max: datetime | None = None
            unique_station_count = 0
            rng = random.Random(0)

            for row in reader:
                if not any(value for value in row.values() if value is not None):
                    continue
                report["rows"] += 1
                values = {header: row.get(header, "") or "" for header in headers}
                for header, value in values.items():
                    if is_missing(value):
                        missing_counts[header] += 1
                    if len(type_samples[header]) < 1000 and not is_missing(value):
                        type_samples[header].append(value)

                    try:
                        number = float(value) if not is_missing(value) else None
                    except ValueError:
                        number = None
                        if not is_missing(value):
                            numeric_invalid[header] += 1
                    if number is not None and math.isfinite(number):
                        numeric_count[header] += 1
                        if number == 0:
                            numeric_zero[header] += 1
                        if number < 0:
                            numeric_negative[header] += 1
                        if (
                            number > 500
                            and "rainfall" in normalize_header(header)
                        ):
                            rainfall_over_500[header] += 1
                        if (
                            number < 0
                            or (
                                number > 500
                                and "rainfall" in normalize_header(header)
                            )
                        ):
                            suspicious_examples.append(
                                {
                                    "field": header,
                                    "value": number,
                                    "station": values.get(station_field, "")
                                    if station_field
                                    else "",
                                    "timestamp": values.get(timestamp_field, "")
                                    if timestamp_field
                                    else "",
                                }
                            )
                            suspicious_examples.sort(
                                key=lambda item: abs(item["value"]), reverse=True
                            )
                            del suspicious_examples[5:]
                        numeric_sum[header] += number
                        numeric_seen[header] += 1
                        numeric_min[header] = min(numeric_min.get(header, number), number)
                        numeric_max[header] = max(numeric_max.get(header, number), number)
                        reservoir = numeric_reservoir.setdefault(header, [])
                        if len(reservoir) < 20000:
                            reservoir.append(number)
                        else:
                            sample_index = rng.randrange(numeric_seen[header])
                            if sample_index < len(reservoir):
                                reservoir[sample_index] = number

                    if header in location_fields and not is_missing(value):
                        connection.execute(
                            "INSERT OR IGNORE INTO location_values VALUES (?, ?)",
                            (header, value.strip()),
                        )

                row_digest = hashlib.sha256(
                    json.dumps(values, ensure_ascii=False, sort_keys=True).encode("utf-8")
                ).hexdigest()
                inserted = connection.execute(
                    "INSERT OR IGNORE INTO row_hashes VALUES (?)", (row_digest,)
                ).rowcount
                if not inserted:
                    report["duplicate_rows"] += 1

                if station_field:
                    station_value = values[station_field].strip()
                    if not is_missing(station_value):
                        station_key = " ".join(station_value.split()).casefold()
                        inserted = connection.execute(
                            "INSERT OR IGNORE INTO station_keys VALUES (?)",
                            (station_key,),
                        ).rowcount
                        if inserted:
                            unique_station_count += 1
                        if timestamp_field:
                            parsed = parse_timestamp(values[timestamp_field])
                            if parsed:
                                timestamp_key = parsed.isoformat()
                                inserted = connection.execute(
                                    "INSERT OR IGNORE INTO station_times VALUES (?, ?)",
                                    (station_key, timestamp_key),
                                ).rowcount
                                if not inserted:
                                    report["duplicate_station_timestamp"] += 1

                if timestamp_field:
                    raw_timestamp = values[timestamp_field]
                    parsed = parse_timestamp(raw_timestamp)
                    if parsed is None:
                        if not is_missing(raw_timestamp):
                            report["invalid_timestamps"] += 1
                    else:
                        timestamp_formats[timestamp_field][raw_timestamp] += 1
                        timestamp_min = parsed if timestamp_min is None else min(timestamp_min, parsed)
                        timestamp_max = parsed if timestamp_max is None else max(timestamp_max, parsed)
                        if station_field and not is_missing(values[station_field]):
                            station_key = " ".join(values[station_field].split()).casefold()
                            connection.execute(
                                "INSERT OR IGNORE INTO station_times VALUES (?, ?)",
                                (station_key, parsed.isoformat()),
                            )

                if len(report["examples"]) < 5:
                    report["examples"].append(
                        {key: values[key] for key in headers}
                    )
                if report["rows"] % 20000 == 0:
                    connection.commit()

            connection.commit()
            report["missing"] = {
                header: {
                    "count": missing_counts[header],
                    "percent": round(
                        100 * missing_counts[header] / report["rows"], 3
                    )
                    if report["rows"]
                    else 0,
                }
                for header in headers
            }
            report["types"] = {
                header: infer_type(type_samples[header]) for header in headers
            }
            report["timestamp_format_examples"] = {
                key: [
                    {"value": value, "count_in_file": count}
                    for value, count in counts.most_common(5)
                ]
                for key, counts in timestamp_formats.items()
            }
            if timestamp_min and timestamp_max:
                report["timestamp_coverage"] = {
                    "start": timestamp_min.isoformat(),
                    "end": timestamp_max.isoformat(),
                    "span_days": (timestamp_max - timestamp_min).total_seconds() / 86400,
                }
            if station_field:
                report["unique_station_count"] = unique_station_count
                report["station_examples"] = [
                    row[0]
                    for row in connection.execute(
                        "SELECT value FROM station_keys ORDER BY value LIMIT 50"
                    )
                ]
            report["location_examples"] = {
                field: [
                    row[0]
                    for row in connection.execute(
                        "SELECT value FROM location_values WHERE field = ? "
                        "ORDER BY value LIMIT 20",
                        (field,),
                    )
                ]
                for field in location_fields
            }

            for header, count in numeric_count.items():
                if count == 0:
                    continue
                values = numeric_reservoir[header]
                ordered_values = sorted(values)

                def percentile(fraction: float) -> float:
                    index = round((len(ordered_values) - 1) * fraction)
                    return ordered_values[index]

                is_measurement = any(
                    token in normalize_header(header) for token in MEASUREMENT_TOKENS
                )
                report["numeric_summaries"][header] = {
                    "numeric_count": count,
                    "non_numeric_count": numeric_invalid[header],
                    "zero_count": numeric_zero[header],
                    "min": numeric_min[header],
                    "max": numeric_max[header],
                    "mean": numeric_sum[header] / count,
                    "median_approx": statistics.median(values),
                    "p95_approx": percentile(0.95),
                    "p99_approx": percentile(0.99),
                    "median_method": (
                        "exact" if count <= 20000 else "median of deterministic 20,000-row reservoir"
                    ),
                }
                if is_measurement:
                    report["suspicious_measurements"][header] = {
                        "negative_values": numeric_negative[header],
                        "rainfall_over_500_mm": (
                            rainfall_over_500[header]
                            if "rainfall" in normalize_header(header)
                            else "not applicable"
                        ),
                        "non_numeric_non_missing": numeric_invalid[header],
                        "note": (
                            "Negative values and rainfall over 500 mm are review flags, not "
                            "automatic deletion criteria; negative river levels can depend on datum. "
                            "The over-500 rainfall count is exact; numeric percentiles are "
                            "estimated from a deterministic reservoir for large files."
                        ),
                    }
            report["suspicious_measurement_examples"] = suspicious_examples

            interval_count = 0
            irregular_interval_count = 0
            missing_hour_slots = 0
            largest_gap_hours = 0.0
            station_observations = 0
            station_expected_hour_slots = 0
            per_station_gaps: list[dict[str, Any]] = []
            previous_station: str | None = None
            previous_time: datetime | None = None
            current_station_start: datetime | None = None
            current_station_count = 0
            current_hourly_run = 1
            current_max_hourly_run = 1
            longest_hourly_run = 1
            for station_key, timestamp_text in connection.execute(
                "SELECT station_key, timestamp FROM station_times "
                "ORDER BY station_key, timestamp"
            ):
                current_time = datetime.fromisoformat(timestamp_text)
                if station_key != previous_station:
                    if (
                        previous_station is not None
                        and current_station_start is not None
                        and previous_time is not None
                    ):
                        expected = (
                            int((previous_time - current_station_start).total_seconds() // 3600)
                            + 1
                        )
                        station_observations += current_station_count
                        station_expected_hour_slots += expected
                        per_station_gaps.append(
                            {
                                "station": previous_station,
                                "observations": current_station_count,
                                "expected_hour_slots_between_first_last": expected,
                                "coverage_percent": round(
                                    100 * current_station_count / expected, 3
                                )
                                if expected
                                else 0,
                                "longest_exact_hourly_run_hours": current_max_hourly_run,
                            }
                        )
                    current_station_start = current_time
                    current_station_count = 0
                    current_hourly_run = 1
                    current_max_hourly_run = 1
                current_station_count += 1
                if station_key == previous_station and previous_time is not None:
                    seconds = (current_time - previous_time).total_seconds()
                    if seconds > 0:
                        interval_count += 1
                        if seconds != 3600:
                            irregular_interval_count += 1
                            current_hourly_run = 1
                        else:
                            current_hourly_run += 1
                            current_max_hourly_run = max(
                                current_max_hourly_run, current_hourly_run
                            )
                            longest_hourly_run = max(
                                longest_hourly_run, current_hourly_run
                            )
                        largest_gap_hours = max(largest_gap_hours, seconds / 3600)
                        if seconds > 3600:
                            missing_hour_slots += max(
                                0, int(seconds // 3600) - 1
                            )
                previous_station = station_key
                previous_time = current_time
            if (
                previous_station is not None
                and current_station_start is not None
                and previous_time is not None
            ):
                expected = (
                    int((previous_time - current_station_start).total_seconds() // 3600)
                    + 1
                )
                station_observations += current_station_count
                station_expected_hour_slots += expected
                per_station_gaps.append(
                    {
                        "station": previous_station,
                        "observations": current_station_count,
                        "expected_hour_slots_between_first_last": expected,
                        "coverage_percent": round(
                            100 * current_station_count / expected, 3
                        )
                        if expected
                        else 0,
                        "longest_exact_hourly_run_hours": current_max_hourly_run,
                    }
                )
            report["sampling"] = {
                "station_timestamp_intervals": interval_count,
                "intervals_not_exactly_one_hour": irregular_interval_count,
                "missing_hour_slots_between_observations": missing_hour_slots,
                "largest_observed_gap_hours": largest_gap_hours,
                "estimated_hourly_slot_coverage_percent": round(
                    100 * station_observations / station_expected_hour_slots, 3
                )
                if station_expected_hour_slots
                else None,
                "longest_exact_hourly_run_hours": longest_hourly_run,
                "lowest_coverage_stations": sorted(
                    per_station_gaps, key=lambda item: item["coverage_percent"]
                )[:10],
                "note": (
                    "Intervals count consecutive, distinct timestamps within each station; "
                    "rows are sorted by station and timestamp."
                ),
            }
            report["timeseries_screen"] = {
                "meets_5000_rows_and_30_days_screen": bool(
                    report["rows"] >= 5000
                    and report["timestamp_coverage"]
                    and report["timestamp_coverage"]["span_days"] >= 30
                ),
                "note": (
                    "A coarse size/coverage screen only; it does not establish data quality, "
                    "station representativeness, or model suitability."
                ),
            }
            if measurement_fields:
                report["measurement_candidate_fields"] = measurement_fields

    except (OSError, csv.Error, UnicodeError, ValueError, sqlite3.Error) as error:
        report["read_error"] = str(error)
    finally:
        connection.close()
    return report


def render_report(profiles: list[dict[str, Any]]) -> str:
    lines = [
        "# Dataset quality profile",
        "",
        "> Generated by `scripts/inspect_datasets.py`. File-derived observations are distinguished "
        "from portal metadata and unresolved research questions.",
        "",
        "## Sources and dataset metadata",
        "",
        f"- Rainfall source: [{RAINFALL_URL}]({RAINFALL_URL})",
        f"- River water-level source: [{RIVER_URL}]({RIVER_URL})",
        "- Official portal metadata describes hourly rainfall telemetry with station and geographic "
        "hierarchy fields. The river resource describes river water levels in meters and says its "
        "records are from manual-observation stations (despite `Telemetry-Hourly` in the resource title).",
        "- Resource metadata checked on 2026-10-13:",
        "  - Rainfall 2021–2025: 21,912,881 bytes; rainfall 2026–2030: 2,462,759 bytes.",
        "  - River level 2021–2025: 15,512,131 bytes; river level 2026–2030: 4,449,288 bytes.",
        "  - The portal also lists a 4,143-byte rainfall 1991–2020 CSV. It was not downloaded "
        "because the selected river-level source has no matching pre-2021 period.",
        "- Source files are retained unchanged under `data/raw/`.",
        "",
        "## Local files",
        "",
    ]
    if not profiles:
        lines.append("No CSV files were found under `data/`.")
    for profile in profiles:
        lines.extend(
            [
                f"### `{profile['name']}`",
                "",
                f"- Size: {profile['size_bytes']:,} bytes",
                f"- Rows: {profile['rows']:,}; columns: {profile['columns']}",
                f"- Original columns: {', '.join(profile['headers']) or 'unavailable'}",
                f"- Inferred types (sampled): {json.dumps(profile['types'], ensure_ascii=False)}",
                f"- Timestamp fields: {', '.join(profile['timestamp_fields']) or 'not identified'}; "
                f"profiled field: {profile['profile_timestamp_field'] or 'not selected'}",
                f"- Timestamp examples: {json.dumps(profile['timestamp_format_examples'], ensure_ascii=False)}",
                f"- Time coverage: {json.dumps(profile['timestamp_coverage'], ensure_ascii=False)}",
                f"- Invalid timestamps: {profile['invalid_timestamps']:,}",
                f"- Station fields and unique station count: {', '.join(profile['station_fields']) or 'not identified'}; "
                f"profiled field: {profile['profile_station_field'] or 'not selected'}; "
                f"{profile['unique_station_count'] if profile['unique_station_count'] is not None else 'not calculated'}",
                f"- Station examples (up to 50): {', '.join(profile['station_examples']) or 'none'}",
                f"- Location fields: {', '.join(profile['location_fields']) or 'not identified'}",
                f"- Location field examples (up to 20 unique values per field): "
                f"`{json.dumps(profile['location_examples'], ensure_ascii=False)}`",
                f"- Measurement candidates from column names: "
                f"{', '.join(profile.get('measurement_candidate_fields', [])) or 'not identified'}",
                f"- Numeric summaries: `{json.dumps(profile['numeric_summaries'], ensure_ascii=False)}`",
                f"- Suspicious measurement checks: "
                f"`{json.dumps(profile['suspicious_measurements'], ensure_ascii=False)}`",
                f"- Largest suspicious measurement examples (not removed): "
                f"`{json.dumps(profile['suspicious_measurement_examples'], ensure_ascii=False)}`",
                f"- Missing values by column: `{json.dumps(profile['missing'], ensure_ascii=False)}`",
                f"- Exact duplicate rows: {profile['duplicate_rows']:,}; duplicate station/timestamp keys: "
                f"{profile['duplicate_station_timestamp']:,}",
                f"- Sampling/gap summary: `{json.dumps(profile['sampling'], ensure_ascii=False)}`",
                f"- Coarse time-series screen: `{json.dumps(profile['timeseries_screen'], ensure_ascii=False)}`",
                f"- Example rows: `{json.dumps(profile['examples'], ensure_ascii=False)}`",
                f"- Read error: {profile['read_error'] or 'none'}",
                "",
            ]
        )
    lines.extend(
        [
            "## Interpretation and current limits",
            "",
            "- Measurement units are recorded in the observed measurement headers where present; "
            "the rainfall header says `(mm)` and the river-level header says `(meter)`. Confirm these "
            "against the dataset owner before scientific interpretation.",
            "- Missing values remain distinct from measured zero. The profiler treats blank and `-` "
            "as missing for quality counts; it does not change raw data.",
            "- Timestamp text is parsed as provided. These files do not state a timezone, so no UTC "
            "conversion is assumed.",
            "- Dataset timestamps alone cannot establish hydrological representativeness of one "
            "rainfall gauge for a river gauge. Candidate distances and basin/location metadata must "
            "be reviewed; only an evidence-backed station map permits a merge.",
            "- A `true` coarse size/coverage screen is not a claim that the series is suitable for "
            "training. Missingness, hourly continuity, duplicate conflicts, station selection, and "
            "chronological coverage need review.",
            "- No prediction model is trained and no model accuracy is calculated in this phase.",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="Project root (defaults to the parent of scripts/).",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        help="Optional path for machine-readable profiling output.",
    )
    parser.add_argument(
        "--markdown-out",
        type=Path,
        help="Optional report path (defaults to reports/dataset_profile.md).",
    )
    args = parser.parse_args()

    data_root = args.root / "data"
    csv_paths = sorted(
        path for path in data_root.rglob("*.csv") if path.is_file()
    ) if data_root.exists() else []
    with tempfile.TemporaryDirectory(prefix="disaster-csv-profile-") as temp_dir:
        profiles = [
            profile_csv(path, Path(temp_dir))
            for path in csv_paths
        ]

    summary_path = args.root / "data" / "interim" / "preprocessing_summary.json"
    if summary_path.exists():
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        lines = [
            "## Cleaning and station-alignment results",
            "",
            f"- Rainfall cleaning: `{json.dumps(summary.get('rainfall', {}), ensure_ascii=False)}`",
            f"- River-water-level cleaning: "
            f"`{json.dumps(summary.get('river_water_level', {}), ensure_ascii=False)}`",
            f"- Cleaning transformations: `{json.dumps(summary.get('transformations', []), ensure_ascii=False)}`",
            f"- Alignment summary: `{json.dumps(summary.get('alignment', {}), ensure_ascii=False)}`",
            f"- Join status: {summary.get('join_status', 'not recorded')}",
            "",
        ]
        if "aligned" in summary:
            lines.extend(
                [
                    f"- Exact-time join and supervised preparation: "
                    f"`{json.dumps(summary['aligned'], ensure_ascii=False)}`",
                    "",
                ]
            )
        candidates_path = (
            args.root / "data" / "interim" / "station_alignment_candidates.csv"
        )
        if candidates_path.exists():
            grouped: dict[str, list[dict[str, str]]] = {}
            with candidates_path.open(
                "r", encoding="utf-8-sig", newline=""
            ) as source:
                for candidate in csv.DictReader(source):
                    grouped.setdefault(candidate["river_station"], []).append(candidate)
            lines.extend(
                [
                    "### Nearest station candidates (not approved mappings)",
                    "",
                    "Distance and shared labels are candidate evidence only, not proof of "
                    "catchment representativeness. `same_timestamp_count` is a technical "
                    "intersection count, not hydrological validation.",
                    "",
                ]
            )
            for river_station, items in sorted(grouped.items()):
                nearest = sorted(items, key=lambda item: float(item["distance_km"]))[:3]
                lines.append(f"- **{river_station}**:")
                for item in nearest:
                    lines.append(
                        "  - "
                        f"{item['rainfall_station']} — {item['distance_km']} km; "
                        f"same district/basin/river labels: "
                        f"{item['same_district_label']}/"
                        f"{item['same_basin_label']}/"
                        f"{item['same_river_label']}; "
                        f"exact common timestamps: {item['same_timestamp_count']}; "
                        f"longest consecutive hourly run: "
                        f"{item['longest_consecutive_hourly_run']}; "
                        f"potential strict 1-hour feature windows before map review: "
                        f"{item['potential_1h_rows_before_map_review']}."
                    )
            lines.append("")
        report = render_report(profiles) + "\n" + "\n".join(lines)
    else:
        report = render_report(profiles)

    markdown_path = args.markdown_out or args.root / "reports" / "dataset_profile.md"
    markdown_path.parent.mkdir(parents=True, exist_ok=True)
    markdown_path.write_text(report, encoding="utf-8")
    json_path = args.json_out
    if json_path:
        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(
            json.dumps(profiles, indent=2, ensure_ascii=False), encoding="utf-8"
        )
    print(json.dumps(profiles, indent=2, ensure_ascii=False))
    print(f"\nWrote report: {markdown_path}")
    if not csv_paths:
        print("No CSV inputs found; no dataset metrics were fabricated.")
    return 1 if any(profile["read_error"] for profile in profiles) else 0


if __name__ == "__main__":
    raise SystemExit(main())
