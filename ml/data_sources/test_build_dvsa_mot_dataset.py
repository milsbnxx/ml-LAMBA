import unittest

from build_dvsa_mot_dataset import ValidationStats, assert_no_vehicle_overlap, build_rows


class BuildDvsaMotDatasetTest(unittest.TestCase):
    def base_record(self, mot_tests):
        return {
            "registration": "TEST123",
            "firstUsedDate": "2018-01-01",
            "make": "TEST",
            "model": "CAR",
            "fuelType": "Petrol",
            "engineSize": "1600",
            "motTests": mot_tests,
        }

    def test_uses_future_annual_mot_instead_of_immediate_retest(self):
        record = self.base_record(
            [
                {
                    "completedDate": "2022-01-01",
                    "motTestNumber": "1",
                    "testResult": "FAILED",
                    "odometerValue": "10000",
                    "odometerUnit": "MI",
                    "defects": [{"type": "MAJOR", "text": "Brake fault"}],
                },
                {
                    "completedDate": "2022-01-03",
                    "motTestNumber": "2",
                    "testResult": "PASSED",
                    "odometerValue": "10010",
                    "odometerUnit": "MI",
                    "defects": [],
                },
                {
                    "completedDate": "2023-01-05",
                    "motTestNumber": "3",
                    "testResult": "PASSED",
                    "odometerValue": "20000",
                    "odometerUnit": "MI",
                    "defects": [{"type": "ADVISORY", "text": "Tyre worn"}],
                },
            ]
        )

        rows = build_rows(record, min_outcome_days=30)

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["observation_date"], "2022-01-03")
        self.assertEqual(rows[0]["risk_level"], "medium")
        self.assertGreater(rows[0]["remaining_km"], 15_000)

    def test_vehicle_with_single_mot_record_produces_no_training_row(self):
        record = self.base_record(
            [
                {
                    "completedDate": "2022-01-01",
                    "motTestNumber": "1",
                    "testResult": "PASSED",
                    "odometerValue": "10000",
                    "odometerUnit": "MI",
                    "defects": [],
                }
            ]
        )
        stats = ValidationStats()

        rows = build_rows(record, stats=stats)

        self.assertEqual(rows, [])
        self.assertEqual(stats.as_dict()["insufficient_valid_tests"], 1)

    def test_missing_previous_test_fields_default_to_zeroes(self):
        record = self.base_record(
            [
                {
                    "completedDate": "2022-01-01",
                    "motTestNumber": "1",
                    "testResult": "PASSED",
                    "odometerValue": "10000",
                    "odometerUnit": "MI",
                },
                {
                    "completedDate": "2023-01-01",
                    "motTestNumber": "2",
                    "testResult": "PASSED",
                    "odometerValue": "18000",
                    "odometerUnit": "MI",
                    "defects": [],
                },
            ]
        )

        rows = build_rows(record)

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["days_since_previous_mot"], 0)
        self.assertEqual(rows[0]["km_since_previous_mot"], 0)
        self.assertEqual(rows[0]["previous_defect_count"], 0)

    def test_duplicate_test_dates_are_flagged_and_excluded(self):
        record = self.base_record(
            [
                {
                    "completedDate": "2022-01-01",
                    "motTestNumber": "1",
                    "testResult": "PASSED",
                    "odometerValue": "10000",
                    "odometerUnit": "MI",
                    "defects": [],
                },
                {
                    "completedDate": "2022-01-01",
                    "motTestNumber": "2",
                    "testResult": "FAILED",
                    "odometerValue": "10005",
                    "odometerUnit": "MI",
                    "defects": [{"type": "MAJOR", "text": "Duplicate date fault"}],
                },
                {
                    "completedDate": "2023-01-01",
                    "motTestNumber": "3",
                    "testResult": "PASSED",
                    "odometerValue": "18000",
                    "odometerUnit": "MI",
                    "defects": [],
                },
            ]
        )
        stats = ValidationStats()

        rows = build_rows(record, stats=stats)

        self.assertEqual(rows, [])
        self.assertEqual(stats.as_dict()["duplicate_test_date"], 1)

    def test_malformed_input_rows_are_flagged(self):
        record = self.base_record(
            [
                {
                    "completedDate": "2022-01-01",
                    "motTestNumber": "1",
                    "testResult": "PASSED",
                    "odometerValue": "-1",
                    "odometerUnit": "MI",
                    "defects": [],
                },
                {
                    "completedDate": "2023-01-01",
                    "motTestNumber": "2",
                    "testResult": "UNKNOWN",
                    "odometerValue": "18000",
                    "odometerUnit": "MI",
                    "defects": [],
                },
            ]
        )
        stats = ValidationStats()

        rows = build_rows(record, stats=stats)

        self.assertEqual(rows, [])
        self.assertEqual(stats.as_dict()["invalid_odometer"], 1)
        self.assertEqual(stats.as_dict()["invalid_test_result"], 1)

    def test_vehicle_grouped_split_overlap_check_fails_on_leakage(self):
        with self.assertRaisesRegex(RuntimeError, "Vehicle split leakage"):
            assert_no_vehicle_overlap({
                "train": [{"vehicle_id": "same"}],
                "validation": [{"vehicle_id": "same"}],
                "test": [{"vehicle_id": "other"}],
            })


if __name__ == "__main__":
    unittest.main()
