# DVSA MOT Dataset Validation

Date: 2026-07-12

## Current State

The DVSA dataset builder has been run locally against:

- `ml/data_sources/raw/dvsa/delta-light-vehicle_06-07-2026.zip`
- archive size: 2.1 MB
- archive records read: 3,330 vehicle JSON records

This confirms the local dataset is built from a real DVSA archive, not only from unexecuted scripts. It is not a full bulk snapshot: the available archive is named `delta-light-vehicle_06-07-2026.zip`, and `download_dvsa_bulk.py` defaults to `--kind delta`. No full `bulk` archive is present in `ml/data_sources/raw/dvsa/`.

Generated split outputs:

| Split | Rows | Vehicles | Low | Medium | High |
| --- | ---: | ---: | ---: | ---: | ---: |
| train | 14,160 | 2,154 | 9,159 | 3,662 | 1,339 |
| validation | 2,948 | 451 | 1,919 | 714 | 315 |
| test | 2,925 | 440 | 1,831 | 812 | 282 |
| total | 20,033 | 3,045 | 12,909 | 5,188 | 1,936 |

Overall `risk_level` distribution:

| Risk level | Rows | Share |
| --- | ---: | ---: |
| low | 12,909 | 64.44% |
| medium | 5,188 | 25.90% |
| high | 1,936 | 9.66% |

## Leakage Check

The builder now runs an explicit vehicle-overlap assertion before writing outputs. The generated files were also checked with:

```bash
python3 ml/data_sources/verify_dvsa_mot_dataset.py --output-dir ml/training/mot
```

Result: zero vehicle overlap across `train`, `validation`, and `test`.

## Validation Rejections

The rebuild rejected or flagged malformed/ambiguous input instead of silently including it:

| Reason | Count |
| --- | ---: |
| duplicate_test_date | 2,651 |
| insufficient_valid_tests | 142 |
| invalid_engine_size | 51 |
| invalid_mileage_progression | 138 |
| invalid_odometer | 251 |
| invalid_test_date | 5 |
| missing_record_fields | 89 |

Validation now covers required vehicle fields, first-use dates, engine size bounds, MOT completed dates, odometer units and ranges, MOT result values, same-day duplicate tests, and impossible mileage intervals.

## Rebalance Branch Rationale

Branch checked: `feature/rebalance-maintenance-dataset`.

Decision: do not merge for this DVSA dataset work.

Rationale: the branch contains no changes under `ml/`, `ml/data_sources/`, `ml/training/`, or `ml/docs/`, and therefore no class-balancing implementation applicable to the DVSA MOT data. Its diff is a large unrelated backend/mobile change set with many removals. Since the real DVSA delta distribution is low 64.44%, medium 25.90%, high 9.66%, any future rebalancing should be designed against these measured counts and evaluated in the training pipeline, not inherited from this unrelated branch.

## Commands Used

```bash
python3 ml/data_sources/build_dvsa_mot_dataset.py \
  ml/data_sources/raw/dvsa/delta-light-vehicle_06-07-2026.zip \
  --output-dir ml/training/mot

python3 ml/data_sources/verify_dvsa_mot_dataset.py --output-dir ml/training/mot

python3 ml/data_sources/test_build_dvsa_mot_dataset.py
```
