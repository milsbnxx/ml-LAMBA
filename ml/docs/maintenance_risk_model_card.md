# Maintenance Risk Model Card

## Model Identity

| Field | Value |
| --- | --- |
| Current served artifact | `maintenance-risk-baseline-v0.2` |
| Artifact path | `ml/training/artifacts/maintenance_risk_model.joblib` |
| Selected model | `logistic_regression` |
| Training seed | `42` |
| Feature count | `16` |
| Status | Serving-compatible baseline, not a safety-critical diagnostic model |

## Intended Use

The current artifact is intended to validate that the backend and ML service can
exchange prediction requests and responses using a stable feature contract. It
can generate baseline `risk_level`, `risk_score`, and `remaining_km` estimates
for vehicle-level maintenance recommendations.

It should not be used as a final safety, repair, or diagnostic decision system.
Predictions must be shown as advisory signals and combined with user-provided
vehicle history, service records, and professional inspection where relevant.

## Current Baseline Evaluation

Metrics from `ml/evaluation/metrics.json`:

| Metric | Value |
| --- | ---: |
| Validation rows | `18` |
| Accuracy | `0.2778` |
| Precision macro | `0.3056` |
| Recall macro | `0.2833` |
| Macro-F1 | `0.2921` |
| Remaining-km MAE | `2,922.56 km` |
| Remaining-km RMSE | `4,330.49 km` |

These metrics are smoke-test metrics from a small validation split. They prove
that the pipeline runs and that the model can produce contract-compatible
outputs, not that the model generalizes to real vehicle populations.

## DVSA MOT Candidate From ML #2

Week 6 ML #2 evaluates a separate DVSA MOT candidate on the DVSA MOT History
delta from 6 July 2026. It is stronger than the current smoke-test baseline but
is not the current backend artifact.

| Metric | Value |
| --- | ---: |
| Selected model | `logistic_regression` |
| Grouped 5-fold CV macro-F1 | `0.4539 ± 0.0084` |
| Test accuracy | `0.5773` |
| Test precision macro | `0.4604` |
| Test recall macro | `0.4453` |
| Test macro-F1 | `0.4475` |
| Remaining-km MAE | `5,869.02 km` |
| Remaining-km RMSE | `9,008.22 km` |

Current recommendation: no-go for immediate production replacement. The MOT
candidate requires MOT history fields that the backend prediction request does
not currently send.

## Known Limitations

- UK-only MOT coverage: the real candidate data comes from DVSA MOT history and
  reflects UK inspection rules, reporting practices, and vehicle usage patterns.
- Regional bias: MOT outcomes may not transfer to non-UK markets, different
  inspection regimes, or regions with different maintenance behavior.
- Dataset time range: the currently documented MOT candidate uses the
  `delta-light-vehicle_06-07-2026.zip` DVSA archive, not a full historical bulk
  snapshot.
- Baseline labels: `maintenance-risk-baseline-v0.2` still uses derived labels
  based on maintenance heuristics, not observed repair outcomes.
- Out-of-distribution vehicles: unknown brands, models, unusual mileage, missing
  service history, or vehicles outside the NHTSA aggregate lookup fall back to
  default feature values and may receive low-confidence or poorly calibrated
  predictions.
- High-risk recall: the MOT candidate predicts all three classes, but high-risk
  recall remains limited and should improve before using the model for
  safety-sensitive decisions.
- Dependency mismatch: current artifact metadata records
  `scikit-learn==1.6.1`, while `ml/requirements.txt` pins
  `scikit-learn==1.8.0`. The artifact must be rebuilt or the runtime must be
  pinned to the artifact version before go-live.

## Production Gates

Before the model goes live, confirm:

- `feature_schema.json`, `ml/predictions/feature_builder.py`, and the backend
  prediction request remain field-compatible.
- The final artifact has a version tag and matching deployment documentation.
- Training can be reproduced from pinned dependencies and `RANDOM_STATE = 42`.
- The `/api/internal/vehicles/{id}/predictions` ingestion endpoint has internal
  authentication or equivalent service-to-service protection.
- ML #2 go/no-go is accepted by the team if replacing the baseline with the MOT
  candidate.
