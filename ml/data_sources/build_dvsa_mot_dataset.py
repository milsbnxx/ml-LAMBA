#!/usr/bin/env python3

"""Build leakage-safe maintenance examples from sequential DVSA MOT tests."""

import argparse
import csv
import gzip
import hashlib
import io
import json
import re
import zipfile
from collections import Counter
from datetime import date, datetime
from pathlib import Path


MILES_TO_KM = 1.609344
MAX_ODOMETER_KM = 1_000_000
MAX_INTERVAL_KM = 200_000
MAX_ENGINE_SIZE_CC = 10_000
MIN_RECORD_DATE = date(1900, 1, 1)
MAX_RECORD_DATE = date.today()
REQUIRED_RECORD_FIELDS = ("registration", "make", "model", "fuelType", "engineSize")
VALID_TEST_RESULTS = {"PASSED", "FAILED"}
FIELDS = [
    "vehicle_id",
    "observation_date",
    "make",
    "model",
    "fuel_type",
    "engine_size_cc",
    "vehicle_age_years",
    "mileage_km",
    "days_since_previous_mot",
    "km_since_previous_mot",
    "annual_mileage_km",
    "previous_mot_passed",
    "previous_advisory_count",
    "previous_minor_count",
    "previous_major_count",
    "previous_dangerous_count",
    "previous_defect_count",
    "repeated_defect_count",
    "risk_level",
    "remaining_km",
]
FEATURE_SCHEMA = {
    "schema_version": "dvsa-mot-training-features-v0.1",
    "entity": "vehicle_mot_observation",
    "target": {
        "name": "risk_level",
        "type": "categorical",
        "values": ["low", "medium", "high"],
        "source": "The next chronological MOT result and its defects.",
    },
    "features": [
        {"name": name}
        for name in FIELDS
        if name not in {"vehicle_id", "observation_date", "risk_level", "remaining_km"}
    ],
    "split": {
        "method": "deterministic vehicle-grouped hash split",
        "ratios": {"train": 0.70, "validation": 0.15, "test": 0.15},
    },
}


def parse_date(value):
    text = str(value or "").strip()[:10]
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None


class ValidationStats:
    def __init__(self):
        self.counts = Counter()

    def flag(self, reason):
        self.counts[reason] += 1

    def as_dict(self):
        return dict(sorted(self.counts.items()))


def is_missing(value):
    return value is None or str(value).strip() == ""


def valid_record_date(value):
    return value is not None and MIN_RECORD_DATE <= value <= MAX_RECORD_DATE


def mileage_km(test):
    try:
        value = float(test.get("odometerValue"))
    except (TypeError, ValueError):
        return None
    unit = str(test.get("odometerUnit", "")).upper()
    if unit in {"MI", "MILES"}:
        value *= MILES_TO_KM
    elif unit not in {"KM", "KILOMETRES", "KILOMETERS"}:
        return None
    value = round(value)
    if not 0 < value <= MAX_ODOMETER_KM:
        return None
    return value


def engine_size_cc(record):
    try:
        value = int(float(record.get("engineSize")))
    except (TypeError, ValueError):
        return None
    if not 0 < value <= MAX_ENGINE_SIZE_CC:
        return None
    return value


def validate_record(record, stats=None):
    missing = [field for field in REQUIRED_RECORD_FIELDS if is_missing(record.get(field))]
    if missing:
        if stats:
            stats.flag("missing_record_fields")
        return None

    first_used = parse_date(
        record.get("firstUsedDate")
        or record.get("registrationDate")
        or record.get("manufactureDate")
    )
    if not valid_record_date(first_used):
        if stats:
            stats.flag("invalid_first_used_date")
        return None

    if engine_size_cc(record) is None:
        if stats:
            stats.flag("invalid_engine_size")
        return None

    return first_used


def validate_test(record, test, first_used, stats=None):
    completed_date = parse_date(test.get("completedDate"))
    if not valid_record_date(completed_date) or completed_date < first_used:
        if stats:
            stats.flag("invalid_test_date")
        return None

    mileage = mileage_km(test)
    if mileage is None:
        if stats:
            stats.flag("invalid_odometer")
        return None

    result = str(test.get("testResult", "")).upper()
    if result not in VALID_TEST_RESULTS:
        if stats:
            stats.flag("invalid_test_result")
        return None

    return completed_date, mileage, test


def defect_counts(test):
    counts = {"ADVISORY": 0, "MINOR": 0, "MAJOR": 0, "DANGEROUS": 0}
    texts = set()
    for defect in test.get("defects") or []:
        defect_type = str(defect.get("type", "")).upper()
        if defect_type in counts:
            counts[defect_type] += 1
        text = re.sub(r"\s+", " ", str(defect.get("text", "")).lower()).strip()
        if text:
            texts.add(text)
    return counts, texts


def risk_target(test):
    counts, _ = defect_counts(test)
    if (
        str(test.get("testResult", "")).upper() == "FAILED"
        or counts["MAJOR"]
        or counts["DANGEROUS"]
    ):
        return "high"
    if counts["MINOR"] or counts["ADVISORY"]:
        return "medium"
    return "low"


def pseudonymous_vehicle_id(record):
    registration = str(record.get("registration", "")).upper().strip()
    if not registration:
        return None
    return hashlib.sha256(registration.encode("utf-8")).hexdigest()[:20]


def collapse_retests(tests, retest_window_days):
    episodes = []
    for date, mileage, test in tests:
        if not episodes or (date - episodes[-1][0]).days >= retest_window_days:
            merged_test = dict(test)
            merged_test["defects"] = list(test.get("defects") or [])
            episodes.append([date, mileage, merged_test])
            continue

        _, _, previous_test = episodes[-1]
        merged_test = dict(test)
        merged_test["defects"] = (
            list(previous_test.get("defects") or [])
            + list(test.get("defects") or [])
        )
        episodes[-1] = [date, mileage, merged_test]
    return [tuple(episode) for episode in episodes]


def build_rows(record, min_outcome_days=30, stats=None):
    vehicle_id = pseudonymous_vehicle_id(record)
    if not vehicle_id:
        if stats:
            stats.flag("missing_registration")
        return []

    first_used = validate_record(record, stats=stats)
    if first_used is None:
        return []

    tests_by_date = {}
    for test in record.get("motTests") or []:
        validated = validate_test(record, test, first_used, stats=stats)
        if validated:
            tests_by_date.setdefault(validated[0], []).append(validated)

    tests = []
    for test_date, same_day_tests in tests_by_date.items():
        if len(same_day_tests) > 1:
            if stats:
                stats.flag("duplicate_test_date")
            continue
        tests.extend(same_day_tests)

    tests.sort(key=lambda item: (item[0], str(item[2].get("motTestNumber", ""))))
    tests = collapse_retests(tests, min_outcome_days)
    if len(tests) < 2:
        if stats:
            stats.flag("insufficient_valid_tests")
        return []

    rows = []
    historical_defects = set()
    for index in range(len(tests) - 1):
        date, mileage, current = tests[index]
        next_date, next_mileage, next_test = tests[index + 1]
        previous = tests[index - 1] if index else None
        counts, current_defects = defect_counts(current)
        days_since = (date - previous[0]).days if previous else 0
        km_since = max(0, mileage - previous[1]) if previous else 0
        annual_mileage = round(km_since * 365.25 / days_since) if days_since > 0 else 0
        remaining_km = next_mileage - mileage
        if (
            remaining_km < 0
            or remaining_km > MAX_INTERVAL_KM
            or km_since > MAX_INTERVAL_KM
            or annual_mileage > MAX_INTERVAL_KM
        ):
            if stats:
                stats.flag("invalid_mileage_progression")
            continue
        age = max(0, date.year - first_used.year) if first_used else None

        rows.append({
            "vehicle_id": vehicle_id,
            "observation_date": date.isoformat(),
            "make": record.get("make"),
            "model": record.get("model"),
            "fuel_type": record.get("fuelType"),
            "engine_size_cc": engine_size_cc(record),
            "vehicle_age_years": age,
            "mileage_km": mileage,
            "days_since_previous_mot": days_since,
            "km_since_previous_mot": km_since,
            "annual_mileage_km": annual_mileage,
            "previous_mot_passed": int(
                str(current.get("testResult", "")).upper() == "PASSED"
            ),
            "previous_advisory_count": counts["ADVISORY"],
            "previous_minor_count": counts["MINOR"],
            "previous_major_count": counts["MAJOR"],
            "previous_dangerous_count": counts["DANGEROUS"],
            "previous_defect_count": sum(counts.values()),
            "repeated_defect_count": len(current_defects & historical_defects),
            "risk_level": risk_target(next_test),
            "remaining_km": remaining_km,
        })
        historical_defects.update(current_defects)
    return rows


def assert_no_vehicle_overlap(by_split):
    split_vehicles = {
        name: {row["vehicle_id"] for row in rows}
        for name, rows in by_split.items()
    }
    names = sorted(split_vehicles)
    overlaps = {}
    for index, left in enumerate(names):
        for right in names[index + 1:]:
            overlap = split_vehicles[left] & split_vehicles[right]
            if overlap:
                overlaps[f"{left}/{right}"] = sorted(overlap)[:10]
    if overlaps:
        raise RuntimeError(f"Vehicle split leakage detected: {overlaps}")
    return {name: len(vehicle_ids) for name, vehicle_ids in split_vehicles.items()}


def json_lines_from_archive(path):
    with zipfile.ZipFile(path) as archive:
        for member in archive.infolist():
            if member.is_dir():
                continue
            source = archive.open(member)
            if member.filename.endswith(".gz"):
                stream = gzip.GzipFile(fileobj=source)
            elif member.filename.endswith((".json", ".jsonl", ".ndjson")):
                stream = source
            else:
                source.close()
                continue
            with source, stream:
                for line in io.TextIOWrapper(stream, encoding="utf-8-sig"):
                    if line.strip():
                        yield json.loads(line)


def split_name(vehicle_id):
    bucket = int(hashlib.sha256(vehicle_id.encode("ascii")).hexdigest()[:8], 16) % 100
    if bucket < 70:
        return "train"
    if bucket < 85:
        return "validation"
    return "test"


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as target:
        writer = csv.DictWriter(target, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "training" / "mot",
    )
    parser.add_argument("--max-vehicles", type=int, default=50_000)
    parser.add_argument(
        "--min-outcome-days",
        type=int,
        default=30,
        help="Minimum gap between observation MOT and labelled future MOT.",
    )
    args = parser.parse_args()

    by_split = {"train": [], "validation": [], "test": []}
    vehicles = set()
    stats = ValidationStats()
    for record in json_lines_from_archive(args.archive):
        rows = build_rows(record, min_outcome_days=args.min_outcome_days, stats=stats)
        if not rows:
            continue
        vehicle_id = rows[0]["vehicle_id"]
        if vehicle_id in vehicles:
            continue
        vehicles.add(vehicle_id)
        by_split[split_name(vehicle_id)].extend(rows)
        if len(vehicles) >= args.max_vehicles:
            break

    vehicle_counts = assert_no_vehicle_overlap(by_split)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for name, rows in by_split.items():
        rows.sort(key=lambda row: (row["vehicle_id"], row["observation_date"]))
        write_csv(args.output_dir / f"{name}.csv", rows)
        distribution = {}
        for row in rows:
            risk = row["risk_level"]
            distribution[risk] = distribution.get(risk, 0) + 1
        print(
            f"{name}_rows={len(rows)} vehicles={vehicle_counts[name]} "
            f"risk_distribution={distribution}"
        )
    with (args.output_dir / "feature_schema.json").open("w", encoding="utf-8") as target:
        json.dump(FEATURE_SCHEMA, target, indent=2)
        target.write("\n")
    print(f"unique_vehicles={len(vehicles)}")
    print(f"validation_rejections={stats.as_dict()}")


if __name__ == "__main__":
    main()
