# DVSA MOT Maintenance Risk Evaluation

## Dataset

- Source: DVSA MOT History delta, 6 July 2026.
- Labels: outcome of the next MOT episode at least 30 days later.
- Splits are grouped by pseudonymous vehicle ID.
- Raw archives and row-level CSV files are not committed.

| Split | Rows | Vehicles | Low | Medium | High |
| --- | ---: | ---: | ---: | ---: | ---: |
| Train | 14,160 | 2,154 | 9,159 | 3,662 | 1,339 |
| Validation | 2,948 | 451 | 1,919 | 714 | 315 |
| Test | 2,925 | 440 | 1,831 | 812 | 282 |

## Model Selection

Primary selection metric is validation macro-F1 after high-risk threshold tuning.
Grouped 5-fold macro-F1 is reported as a stability check.

| Model | CV macro-F1 | Validation macro-F1 | Validation accuracy | High threshold | High recall |
| --- | ---: | ---: | ---: | ---: | ---: |
| logistic_regression | `0.4476 +/- 0.0086` | `0.4809` | `0.5885` | `0.43` | `0.3365` |
| random_forest | `0.4155 +/- 0.0055` | `0.4681` | `0.6564` | `0.22` | `0.3079` |
| extra_trees | `0.4094 +/- 0.0058` | `0.4494` | `0.6231` | `0.22` | `0.3111` |
| hist_gradient_boosting | `0.4642 +/- 0.0122` | `0.4967` | `0.6238` | `0.48` | `0.3016` |

Selected model: `hist_gradient_boosting`.
Selected high-risk threshold: `0.48`.

## Validation Result

| Metric | Value |
| --- | ---: |
| Accuracy | `0.6238` |
| Precision macro | `0.4930` |
| Recall macro | `0.5025` |
| Macro-F1 | `0.4967` |

## Untouched Test Result

| Metric | Value |
| --- | ---: |
| Accuracy | `0.5976` |
| Precision macro | `0.4800` |
| Recall macro | `0.4904` |
| Macro-F1 | `0.4826` |
| Remaining-km MAE | `7,060.65 km` |
| Remaining-km RMSE | `11,693.42 km` |
| Remaining-km R2 | `0.2274` |

Per-class test metrics:

| Class | Precision | Recall | F1 | Support |
| --- | ---: | ---: | ---: | ---: |
| low | `0.7713` | `0.6832` | `0.7246` | `1831` |
| medium | `0.4244` | `0.5185` | `0.4667` | `812` |
| high | `0.2444` | `0.2695` | `0.2563` | `282` |

Confusion matrix (rows are actual, columns are predicted):

| Actual \ Predicted | Low | Medium | High |
| --- | ---: | ---: | ---: |
| Low | 1,251 | 459 | 121 |
| Medium | 277 | 421 | 114 |
| High | 94 | 112 | 76 |

## Feature Importance

Permutation importance is measured on the validation split using macro-F1.

| Feature | Mean importance | Std |
| --- | ---: | ---: |
| `previous_defect_count` | `0.069390` | `0.001548` |
| `previous_major_count` | `0.011296` | `0.001910` |
| `previous_advisory_count` | `0.009436` | `0.003109` |
| `model` | `0.009182` | `0.003710` |
| `mileage_km` | `0.003765` | `0.006649` |
| `make` | `0.003137` | `0.002694` |
| `repeated_defect_count` | `0.000080` | `0.001173` |
| `previous_mot_passed` | `0.000076` | `0.000579` |
| `previous_dangerous_count` | `-0.000265` | `0.000417` |
| `annual_mileage_km` | `-0.001469` | `0.004651` |
| `previous_minor_count` | `-0.001998` | `0.000715` |
| `km_since_previous_mot` | `-0.003255` | `0.001255` |

## Calibration

- Multiclass Brier score: `0.5532`.

| Class | Brier score | Mean predicted probability | Observed frequency |
| --- | ---: | ---: | ---: |
| low | `0.2484` | `0.3979` | `0.6260` |
| medium | `0.1847` | `0.3332` | `0.2776` |
| high | `0.1200` | `0.2690` | `0.0964` |

| Confidence bin | Count | Mean confidence | Accuracy |
| --- | ---: | ---: | ---: |
| 0.0-0.4 | 129 | `0.3787` | `0.4186` |
| 0.4-0.6 | 2,182 | `0.4984` | `0.5344` |
| 0.6-0.8 | 602 | `0.6820` | `0.7060` |
| 0.8-1.0 | 12 | `0.8238` | `0.9167` |

## Baseline Comparison

- Baseline source: `ml/evaluation/metrics.json`.
- Baseline macro-F1: `0.3481`.
- Current test macro-F1: `0.4826`.
- Delta: `0.1345`.

## Go/No-Go

Decision: `no-go`.

Do not replace the current production model with this artifact yet; high-risk recall is limited at 0.2695.

## Reproducibility

- Model version: `maintenance-risk-baseline-v0.3`.
- Random seed: `42`.
- Artifact: `ml/training/artifacts/maintenance_risk_model.joblib`.
- Artifact SHA-256: `b50a369fe562f617dc68cd98a77d857203ae54a6d2b332bffe60a1c2645c4468`.
- Training config: `ml/training/artifacts/training_config.json`.
