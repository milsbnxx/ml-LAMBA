# Maintenance Risk Baseline Model

## Goal

Train the first maintenance risk prediction baseline models and export a model artifact that can produce:

- `risk_level`: `low`, `medium`, or `high`
- `risk_score`: expected risk severity from class probabilities on a 0–100
  scale (`low=0`, `medium=50`, `high=100`)
- `remaining_km`: estimated distance until recommended maintenance

## Training Data

The model uses the prepared baseline dataset in:

```text
ml/training/baseline/expanded_train.csv
ml/training/baseline/expanded_validation.csv
ml/training/baseline/feature_schema.json
```

Expanded inputs contain four correlated rows per vehicle. Training collapses
them by `vehicle_id`, resulting in 72 independent train and 18 validation
vehicles.

The original binary source target is `maintenance_needed`. For this baseline training pass, the script derives:

| Target | Description |
| --- | --- |
| `risk_level` | Low/medium/high maintenance risk derived from `maintenance_needed` and maintenance-history quality. |
| `remaining_km` | Estimated kilometers until recommended maintenance based on service age and risk level. |

## Trained Baselines

| Baseline | Risk model | Remaining km model |
| --- | --- | --- |
| `logistic_regression` | Logistic Regression | Decision Tree Regressor |
| `random_forest` | Random Forest Classifier | Random Forest Regressor |

The selected model is chosen by:

```text
5-fold risk_cv_macro_f1_mean - remaining_km_mae / 12000
```

This keeps risk classification quality primary while penalizing poor remaining-kilometer estimates.

## Generated Files

Training command:

```bash
python3 ml/training/train_maintenance_baselines.py
```

Generated outputs:

| File | Purpose |
| --- | --- |
| `ml/training/artifacts/maintenance_risk_model.joblib` | Exported best model artifact. |
| `ml/training/artifacts/model_comparison.json` | Metrics for Logistic Regression and Random Forest baselines. |
| `ml/training/artifacts/sample_inference.json` | Example inference output from the selected model. |

Inference command:

```bash
python3 ml/training/inference_maintenance_model.py
```

## Current Result

Current selected model after excluding target leakage and offline-only
features:

```text
logistic_regression
```

The current serving-compatible artifact is tagged:

```text
maintenance-risk-baseline-v0.2
```

The model trains on 72 independent vehicles and validates on 18. The persisted
artifact uses 16 online features that can be constructed from the backend
prediction request:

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

Maintenance history quality and score are excluded because they define
`risk_level`. Offline-only fields are also excluded because the backend does
not send them at inference time. Current validation macro-F1 is `0.2921`;
5-fold train macro-F1 is `0.4003 ± 0.1753`. The wide variation confirms that
this artifact is a serving-contract baseline and smoke-test artifact, not a
production-quality diagnostic model.

## DVSA MOT Candidate Status

Week 6 ML #2 adds a real DVSA MOT candidate trained on the DVSA MOT History
delta from 6 July 2026. Its selected model is `logistic_regression` with
grouped 5-fold CV macro-F1 `0.4539 ± 0.0084` and untouched test macro-F1
`0.4475`.

This candidate should not replace `maintenance-risk-baseline-v0.2` in
production yet. It requires MOT history features that the backend prediction
request does not currently provide, so deploying it without a backend contract
change would break online inference.

Current go/no-go recommendation: no-go for immediate production replacement
before freeze. Keep `maintenance-risk-baseline-v0.2` as the documented
serving-compatible baseline until the MOT feature contract is implemented and
the artifact is rebuilt under a pinned dependency environment.

## Reproducibility Status

Training uses `RANDOM_STATE = 42` in
`ml/training/train_maintenance_baselines.py`. The current artifact metadata in
`ml/training/artifacts/model_comparison.json` records
`scikit-learn==1.6.1`, while `ml/requirements.txt` currently pins
`scikit-learn==1.8.0`.

This is a reproducibility blocker for go-live: loading the artifact under
`scikit-learn==1.8.0` can fail because the joblib artifact was serialized by
`scikit-learn==1.6.1`. Before production use, either rebuild the artifact with
the pinned runtime version or pin the runtime back to the artifact training
version and regenerate the evaluation outputs.
