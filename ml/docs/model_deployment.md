# Maintenance Risk Model Deployment Notes

## Production Artifact

Current documented backend-compatible artifact:

```text
maintenance-risk-baseline-v0.2
```

| Field | Value |
| --- | --- |
| Artifact | `ml/training/artifacts/maintenance_risk_model.joblib` |
| Selected model | `logistic_regression` |
| Feature count | `16` |
| Training seed | `42` |
| Artifact training sklearn version | `1.6.1` |
| Current `ml/requirements.txt` sklearn version | `1.8.0` |

The version in production docs must match the artifact metadata and the model
response field `model_version`.

## Serving Feature Contract

The backend prediction request is converted by
`ml/predictions/feature_builder.py` into the 16 fields used by the current
artifact:

```text
vehicle_age_years
mileage_km
mileage_bucket
brand
model
transmission
service_count_source
km_since_last_maintenance
km_since_last_repair
km_since_last_refuel
avg_part_age_km
avg_km_since_part_service
nhtsa_complaint_count
nhtsa_severe_complaint_rate
nhtsa_unique_component_count
nhtsa_median_failure_mileage_km
```

Training schema fields that are not available at serving time are excluded
from the current artifact. This includes target-derivation fields such as
`maintenance_history_quality` and offline-only fields such as `body_class`,
`fuel_type`, event-count aggregates, repair cost totals, refuel efficiency, and
tracked-part count.

Do not deploy an artifact whose `feature_columns` include fields outside the
online feature builder contract.

The production artifact directory is reserved for the serving-compatible
baseline schema:

```text
ml/training/artifacts/
```

Research and MOT evaluation runs must write outside that directory, for
example:

```bash
python3 ml/training/train_maintenance_baselines.py \
  --train-csv ml/training/mot/train.csv \
  --validation-csv ml/training/mot/validation.csv \
  --test-csv ml/training/mot/test.csv \
  --feature-schema ml/training/mot/feature_schema.json \
  --artifact-dir ml/training/mot/artifacts
```

The training script refuses to write a non-serving-baseline schema into the
production artifact directory.

## Current Evaluation Snapshot

Current baseline metrics from `ml/evaluation/metrics.json`:

| Metric | Value |
| --- | ---: |
| Validation rows | `18` |
| Accuracy | `0.2778` |
| Macro-F1 | `0.2921` |
| Remaining-km MAE | `2,922.56 km` |
| Remaining-km RMSE | `4,330.49 km` |

These are smoke-test metrics only. They are not enough to justify a
safety-critical or diagnostic launch.

## ML #2 DVSA MOT Candidate

The latest MOT evaluation in `ml/evaluation/mot_metrics.json` reports:

| Metric | Value |
| --- | ---: |
| Source | `DVSA MOT History delta 2026-07-06` |
| Selected model | `logistic_regression` |
| Grouped 5-fold CV macro-F1 | `0.4539 ± 0.0084` |
| Test accuracy | `0.5773` |
| Test precision macro | `0.4604` |
| Test recall macro | `0.4453` |
| Test macro-F1 | `0.4475` |

The MOT candidate is a research artifact, not the current backend artifact. It
requires MOT history features that are not present in the current backend
prediction request.

Go/no-go: no-go for immediate production replacement before freeze. The MOT
candidate can replace the baseline only after the backend request contract is
extended, the feature schema is updated, the artifact is rebuilt under pinned
dependencies, and integration tests prove the live request payload matches the
training schema field-by-field.

## Reproducibility Gate

Current status is not production-ready because the persisted artifact records
`scikit-learn==1.6.1`, while the ML service dependencies pin
`scikit-learn==1.8.0`. Loading the current joblib artifact under sklearn 1.8.0
can fail due to model-persistence incompatibility.

Before release, complete one of these actions:

- rebuild `maintenance_risk_model.joblib` using the pinned runtime in
  `ml/requirements.txt`, then regenerate `model_comparison.json`,
  `sample_inference.json`, `metrics.json`, and `evaluation_report.md`;
- or pin the runtime back to `scikit-learn==1.6.1` and commit a lock file that
  matches the existing artifact metadata.

## Backend Ingestion Gate

The prediction ingestion endpoint is:

```http
POST /api/internal/vehicles/{id}/predictions
```

In the current `main` branch, this route is registered outside the authenticated
API group and no `INTERNAL_API_KEY` or equivalent internal middleware is wired
in the router. This remains a release blocker for model go-live because the
endpoint accepts prediction writes.

Required before production:

- protect `/api/internal/vehicles/{id}/predictions` with service-to-service
  authentication;
- document the required header or token in backend environment docs;
- add a backend route test that unauthenticated internal prediction writes are
  rejected.
