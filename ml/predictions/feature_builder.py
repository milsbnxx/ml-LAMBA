"""Shared online feature construction for maintenance-risk inference."""

import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ML_ROOT = Path(__file__).resolve().parents[1]
NHTSA_FEATURES_PATH = ML_ROOT / "demo_data" / "nhtsa_model_risk_features.csv"
SERVING_FEATURE_SCHEMA_PATH = ML_ROOT / "training" / "baseline" / "feature_schema.json"

MILEAGE_BUCKET_LOW_MAX = 60_000
MILEAGE_BUCKET_MEDIUM_MAX = 100_000
MILEAGE_BUCKET_HIGH_MAX = 150_000

ONLINE_FEATURE_NAMES = {
    "vehicle_age_years",
    "mileage_km",
    "mileage_bucket",
    "brand",
    "model",
    "transmission",
    "service_count_source",
    "km_since_last_maintenance",
    "km_since_last_repair",
    "km_since_last_refuel",
    "avg_part_age_km",
    "avg_km_since_part_service",
    "nhtsa_complaint_count",
    "nhtsa_severe_complaint_rate",
    "nhtsa_unique_component_count",
    "nhtsa_median_failure_mileage_km",
}


def load_serving_feature_names(path=SERVING_FEATURE_SCHEMA_PATH):
    with Path(path).open(encoding="utf-8") as schema_file:
        schema = json.load(schema_file)
    return [feature["name"] for feature in schema["features"]]


def _dump(value: Any) -> dict:
    if isinstance(value, dict):
        return value
    if hasattr(value, "model_dump"):
        return value.model_dump()
    if hasattr(value, "dict"):
        return value.dict()
    raise TypeError(f"Cannot convert {type(value).__name__} to a feature dictionary")


def _value(value: Any, name: str, default=None):
    if isinstance(value, dict):
        return value.get(name, default)
    return getattr(value, name, default)


def _normalized_key(brand, model, year):
    return (
        " ".join(str(brand or "").upper().split()),
        " ".join(str(model or "").upper().split()),
        int(year),
    )


def load_nhtsa_feature_lookup(path=NHTSA_FEATURES_PATH):
    path = Path(path)
    if not path.exists():
        return {}

    lookup = {}
    with path.open(newline="", encoding="utf-8") as source:
        for row in csv.DictReader(source):
            key = _normalized_key(row["brand"], row["model"], row["year"])
            lookup[key] = {
                "nhtsa_complaint_count": int(row["nhtsa_complaint_count"]),
                "nhtsa_severe_complaint_rate": float(row["nhtsa_severe_complaint_rate"]),
                "nhtsa_unique_component_count": int(
                    row["nhtsa_unique_component_count"]
                ),
                "nhtsa_median_failure_mileage_km": int(
                    row["nhtsa_median_failure_mileage_km"]
                ),
            }
    return lookup


NHTSA_FEATURE_LOOKUP = load_nhtsa_feature_lookup()


def mileage_bucket(mileage_km):
    if mileage_km < MILEAGE_BUCKET_LOW_MAX:
        return "low"
    if mileage_km < MILEAGE_BUCKET_MEDIUM_MAX:
        return "medium"
    if mileage_km < MILEAGE_BUCKET_HIGH_MAX:
        return "high"
    return "very_high"


def normalize_transmission(value):
    text = str(value or "").lower()
    if "continuously" in text or "cvt" in text:
        return "cvt"
    if "manual" in text:
        return "manual"
    if "automatic" in text or "auto" in text:
        return "automatic"
    return "unknown"


def build_feature_row(request, reference_year=None, nhtsa_lookup=None):
    vehicle = _value(request, "vehicle")
    events = [_dump(event) for event in _value(request, "events", [])]
    parts = [_dump(part) for part in _value(request, "parts", [])]
    mileage_km = int(_value(vehicle, "mileage_km", 0))

    maintenance_events = [
        event for event in events if event.get("type") in {"maintenance", "service"}
    ]
    repair_events = [event for event in events if event.get("type") == "repair"]
    refuel_events = [event for event in events if event.get("type") == "refuel"]

    def distance_since(event_rows):
        mileages = [
            event.get("mileage_km")
            for event in event_rows
            if event.get("mileage_km") is not None
        ]
        return max(0, mileage_km - max(mileages)) if mileages else 0

    part_ages = [
        mileage_km - part["installed_at_mileage_km"]
        for part in parts
        if part.get("installed_at_mileage_km") is not None
    ]
    part_service_distances = [
        mileage_km - part["last_service_mileage_km"]
        for part in parts
        if part.get("last_service_mileage_km") is not None
    ]

    year = int(_value(vehicle, "year"))
    brand = _value(vehicle, "brand")
    model = _value(vehicle, "model")
    lookup = NHTSA_FEATURE_LOOKUP if nhtsa_lookup is None else nhtsa_lookup
    nhtsa = lookup.get(_normalized_key(brand, model, year), {})
    current_year = reference_year or datetime.now(timezone.utc).year

    return {
        "vehicle_id": _value(vehicle, "id"),
        "vehicle_age_years": max(0, current_year - year),
        "mileage_km": mileage_km,
        "mileage_bucket": mileage_bucket(mileage_km),
        "brand": brand,
        "model": model,
        "transmission": normalize_transmission(_value(vehicle, "transmission")),
        "service_count_source": len(maintenance_events),
        "km_since_last_maintenance": distance_since(maintenance_events),
        "km_since_last_repair": distance_since(repair_events),
        "km_since_last_refuel": distance_since(refuel_events),
        "avg_part_age_km": (
            round(sum(part_ages) / len(part_ages), 2) if part_ages else 0.0
        ),
        "avg_km_since_part_service": (
            round(sum(part_service_distances) / len(part_service_distances), 2)
            if part_service_distances
            else 0.0
        ),
        "nhtsa_complaint_count": int(nhtsa.get("nhtsa_complaint_count", 0)),
        "nhtsa_severe_complaint_rate": float(
            nhtsa.get("nhtsa_severe_complaint_rate", 0.0)
        ),
        "nhtsa_unique_component_count": int(
            nhtsa.get("nhtsa_unique_component_count", 0)
        ),
        "nhtsa_median_failure_mileage_km": int(
            nhtsa.get("nhtsa_median_failure_mileage_km", 0)
        ),
    }


def validate_artifact_feature_contract(artifact):
    artifact_features = list(artifact.get("feature_columns", []))
    schema_features = load_serving_feature_names()
    unavailable = sorted(set(artifact_features) - ONLINE_FEATURE_NAMES)
    if unavailable:
        raise ValueError(
            "Model artifact requires features unavailable at inference: "
            + ", ".join(unavailable)
        )

    if artifact_features != schema_features:
        missing = sorted(set(schema_features) - set(artifact_features))
        extra = sorted(set(artifact_features) - set(schema_features))
        raise ValueError(
            "Model artifact feature columns differ from feature_schema.json "
            f"(missing={missing}, extra={extra})"
        )
