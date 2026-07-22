import importlib.util
import unittest
from pathlib import Path


MODULE_PATH = Path(__file__).with_name("train_maintenance_baselines.py")
SPEC = importlib.util.spec_from_file_location("train_maintenance_baselines", MODULE_PATH)
training = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(training)


class ArtifactDestinationTest(unittest.TestCase):
    def test_production_artifacts_accept_serving_baseline_schema(self):
        schema = {"schema_version": "baseline-serving-features-v0.3"}

        training.validate_artifact_destination(
            training.BASELINE_DIR / "feature_schema.json",
            schema,
            training.ARTIFACT_DIR,
        )

    def test_production_artifacts_reject_mot_schema(self):
        schema = {"schema_version": "dvsa-mot-training-features-v0.1"}

        with self.assertRaisesRegex(ValueError, "non-serving-baseline"):
            training.validate_artifact_destination(
                training.ML_ROOT / "training" / "mot" / "feature_schema.json",
                schema,
                training.ARTIFACT_DIR,
            )

    def test_research_artifacts_accept_mot_schema(self):
        schema = {"schema_version": "dvsa-mot-training-features-v0.1"}

        training.validate_artifact_destination(
            training.ML_ROOT / "training" / "mot" / "feature_schema.json",
            schema,
            training.RESEARCH_ARTIFACT_DIR,
        )


if __name__ == "__main__":
    unittest.main()
