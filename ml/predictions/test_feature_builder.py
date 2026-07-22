import unittest
from types import SimpleNamespace

from predictions.feature_builder import (
    build_feature_row,
    mileage_bucket,
    normalize_transmission,
    validate_artifact_feature_contract,
)


class FeatureBuilderTest(unittest.TestCase):
    def test_online_features_match_training_boundaries_and_external_lookup(self):
        request = SimpleNamespace(
            vehicle=SimpleNamespace(
                id=7,
                brand="Toyota",
                model="Camry",
                year=2020,
                mileage_km=75_000,
                transmission="automatic",
            ),
            events=[
                {
                    "type": "maintenance",
                    "mileage_km": 70_000,
                },
                {
                    "type": "repair",
                    "mileage_km": 65_000,
                },
            ],
            parts=[
                {
                    "installed_at_mileage_km": 45_000,
                    "last_service_mileage_km": 70_000,
                },
            ],
        )
        lookup = {
            ("TOYOTA", "CAMRY", 2020): {
                "nhtsa_complaint_count": 12,
                "nhtsa_severe_complaint_rate": 0.25,
                "nhtsa_unique_component_count": 4,
                "nhtsa_median_failure_mileage_km": 80_000,
            },
        }

        row = build_feature_row(request, reference_year=2026, nhtsa_lookup=lookup)

        self.assertEqual(row["mileage_bucket"], "medium")
        self.assertEqual(row["vehicle_age_years"], 6)
        self.assertEqual(row["km_since_last_maintenance"], 5_000)
        self.assertEqual(row["avg_part_age_km"], 30_000)
        self.assertEqual(row["nhtsa_complaint_count"], 12)

    def test_mileage_bucket_boundaries(self):
        self.assertEqual(mileage_bucket(59_999), "low")
        self.assertEqual(mileage_bucket(60_000), "medium")
        self.assertEqual(mileage_bucket(100_000), "high")
        self.assertEqual(mileage_bucket(150_000), "very_high")
        self.assertEqual(
            normalize_transmission("8-speed shiftable automatic"),
            "automatic",
        )
        self.assertEqual(normalize_transmission("6-speed manual"), "manual")

    def test_artifact_contract_rejects_offline_only_feature(self):
        with self.assertRaisesRegex(ValueError, "body_class"):
            validate_artifact_feature_contract({"feature_columns": ["body_class"]})


if __name__ == "__main__":
    unittest.main()
