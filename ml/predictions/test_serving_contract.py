import json
import unittest
from pathlib import Path
from types import SimpleNamespace

import joblib

from predictions.feature_builder import (
    ONLINE_FEATURE_NAMES,
    build_feature_row,
    load_serving_feature_names,
    validate_artifact_feature_contract,
)


ML_ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_REQUEST = ML_ROOT / "predictions" / "example_predict_request.json"
REQUEST_CONTRACT = ML_ROOT / "predictions" / "prediction_client_contract.json"
PRODUCTION_MANIFEST = ML_ROOT / "training" / "artifacts" / "model_manifest.json"
PRODUCTION_ARTIFACT = ML_ROOT / "training" / "artifacts" / "maintenance_risk_model.joblib"


def _namespace_vehicle(payload):
    return SimpleNamespace(**payload)


class ServingContractTest(unittest.TestCase):
    def test_feature_schema_matches_online_feature_builder_exactly(self):
        with EXAMPLE_REQUEST.open(encoding="utf-8") as request_file:
            payload = json.load(request_file)

        request = SimpleNamespace(
            vehicle=_namespace_vehicle(payload["vehicle"]),
            events=payload["events"],
            parts=payload["parts"],
        )
        feature_row = build_feature_row(request, reference_year=2026)
        schema_features = load_serving_feature_names()

        self.assertEqual(set(schema_features), ONLINE_FEATURE_NAMES)
        self.assertEqual(set(schema_features), set(feature_row) - {"vehicle_id"})

    def test_request_contract_matches_backend_payload_shape(self):
        with REQUEST_CONTRACT.open(encoding="utf-8") as contract_file:
            contract = json.load(contract_file)

        self.assertEqual(
            set(contract["request"]),
            {"request_id", "vehicle", "events", "parts"},
        )
        self.assertEqual(
            set(contract["request"]["vehicle"]),
            {
                "id",
                "brand",
                "model",
                "year",
                "vin",
                "mileage_km",
                "fuel_type",
                "transmission",
                "usage_type",
            },
        )
        self.assertEqual(
            set(contract["request"]["events"][0]),
            {
                "id",
                "type",
                "title",
                "description",
                "mileage_km",
                "cost",
                "event_date",
                "metadata",
            },
        )
        self.assertEqual(
            set(contract["request"]["parts"][0]),
            {
                "part_category",
                "part_name",
                "installed_at_mileage_km",
                "last_service_mileage_km",
                "last_service_date",
            },
        )

    def test_production_manifest_uses_serving_baseline_schema(self):
        with PRODUCTION_MANIFEST.open(encoding="utf-8") as manifest_file:
            manifest = json.load(manifest_file)

        self.assertEqual(
            manifest["artifact"],
            "ml/training/artifacts/maintenance_risk_model.joblib",
        )
        self.assertEqual(
            manifest["feature_schema"],
            "ml/training/baseline/feature_schema.json",
        )
        self.assertTrue(
            manifest["feature_schema_version"].startswith("baseline-serving-features")
        )

        artifact = joblib.load(PRODUCTION_ARTIFACT)
        validate_artifact_feature_contract(artifact)


if __name__ == "__main__":
    unittest.main()
