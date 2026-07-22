# Maintenance Risk Model Evaluation

## Summary

- Model version: `maintenance-risk-baseline-v0.3`
- Selected model: `logistic_regression`
- Validation rows: `18`
- Feature count: `16`
- Artifact: `ml/training/artifacts/maintenance_risk_model.joblib`

## Classification Metrics

| Metric | Value |
| --- | ---: |
| Accuracy | 0.3333 |
| Precision macro | 0.3571 |
| Recall macro | 0.35 |
| F1 macro | 0.3481 |

## Remaining Kilometer Metrics

| Metric | Value |
| --- | ---: |
| MAE | 2922.56 km |
| RMSE | 4330.49 km |
| R2 | -0.1342 |

## Confusion Matrix

Rows are actual labels; columns are predicted labels.

| Actual \ Predicted | low | medium | high |
| --- | ---: | ---: | ---: |
| low | 2 | 1 | 2 |
| medium | 0 | 2 | 3 |
| high | 2 | 4 | 2 |

## Validation Predictions

| Vehicle ID | Actual risk | Predicted risk | Actual remaining km | Predicted remaining km |
| ---: | --- | --- | ---: | ---: |
| 5 | high | high | 1000 | 1562 |
| 6 | medium | high | 3000 | 1562 |
| 9 | low | medium | 12000 | 5106 |
| 11 | high | medium | 0 | 5106 |
| 16 | high | medium | 0 | 5106 |
| 20 | high | high | 1000 | 1625 |
| 33 | medium | high | 3000 | 1625 |
| 36 | low | low | 3000 | 1625 |
| 37 | low | low | 12000 | 1562 |
| 41 | high | medium | 1000 | 1562 |
| 51 | high | low | 1000 | 1562 |
| 55 | low | high | 3000 | 1562 |
| 57 | medium | high | 3000 | 1625 |
| 61 | low | high | 12000 | 1500 |
| 64 | high | low | 0 | 1625 |
| 82 | medium | medium | 3000 | 1562 |
| 84 | high | medium | 1000 | 1625 |
| 88 | medium | medium | 0 | 1562 |

## Notes

- Evaluation contains 18 vehicle groups.
- Metrics are generated from the persisted model artifact, not from retraining.
