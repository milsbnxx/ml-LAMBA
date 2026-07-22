import unittest

from predictions.explanations import (
    PART_RECOMMENDATIONS,
    build_prediction_explanation,
    recommendation_for,
)


class RecommendationTest(unittest.TestCase):
    def test_all_mvp_parts_have_recommendations_for_every_risk_level(self):
        expected_parts = {
            "general",
            "engine_oil",
            "brake_pads",
            "battery",
            "tires",
            "air_filter",
            "timing_belt",
        }

        self.assertEqual(set(PART_RECOMMENDATIONS), expected_parts)
        for part_category in expected_parts:
            self.assertEqual(
                set(PART_RECOMMENDATIONS[part_category]),
                {"low", "medium", "high"},
            )

    def test_part_aliases_use_part_specific_recommendations(self):
        self.assertIn("oil filter change", recommendation_for("medium", "Oil"))
        self.assertIn("brake inspection", recommendation_for("high", "Brakes"))
        self.assertIn("timing belt", recommendation_for("high", "Timing Belt"))

    def test_unknown_part_uses_risk_specific_default(self):
        action = recommendation_for("medium", "Fuel pump", "fuel_pump")

        self.assertEqual(action, "Schedule inspection for Fuel pump soon.")

    def test_general_vehicle_recommendation_is_human_readable(self):
        action = recommendation_for("medium", "Vehicle overall", "general")

        self.assertIn("Schedule a maintenance inspection soon", action)
        self.assertNotIn("Vehicle overall soon", action)

    def test_explanation_omits_model_identifier_from_user_text(self):
        details = build_prediction_explanation(
            model_version="maintenance-risk-baseline-v0.3",
            model_name="logistic_regression",
            part_name="Vehicle overall",
            part_category="general",
            risk_level="medium",
            risk_score=55,
            remaining_km=1562,
            probability=0.7543,
            recommendation="Schedule inspection soon.",
            feature_row={
                "km_since_last_maintenance": 4500,
                "mileage_km": 124500,
                "mileage_bucket": "high",
                "nhtsa_complaint_count": 188,
                "nhtsa_severe_complaint_rate": 0.064,
            },
        )

        self.assertIn("medium maintenance risk", details["explanation_text"])
        self.assertNotIn("maintenance-risk-baseline", details["explanation_text"])
        self.assertNotIn("logistic_regression", details["explanation_text"])
        self.assertIn("maintenance inspection", details["recommended_action"])


if __name__ == "__main__":
    unittest.main()
