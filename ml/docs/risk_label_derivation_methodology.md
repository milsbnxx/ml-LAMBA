# Risk Label Derivation Methodology

## Purpose

This document records how the current baseline derives `risk_level` and
`remaining_km` labels. These labels are not observed real-world maintenance
outcomes. They are synthetic targets produced by hand-written rules and then
used to train and evaluate the first baseline maintenance model.

The current methodology should be treated as a baseline assumption until it is
validated against product/domain expectations or replaced with real
maintenance-outcome data.

Week 6 ML #2 introduces a separate DVSA MOT candidate where labels are derived
from real MOT inspection outcomes instead of the small synthetic maintenance
baseline. That candidate is documented separately below because it is not yet
the served backend artifact.

## Source Files

| Area | Source |
| --- | --- |
| Baseline training labels | `ml/training/train_maintenance_baselines.py` |
| Baseline training data | `ml/training/baseline/expanded_train.csv`, `ml/training/baseline/expanded_validation.csv` |
| Parts health rules | `ml/parts_health/rules.py`, `ml/parts_health/health_model.py` |
| Backend rule-based fallback | `backend/internal/application/provider/rule_prediction_provider.go` |

## Baseline Training Labels

The training script starts from the binary source target `maintenance_needed`
and derives two supervised targets:

| Derived target | Meaning |
| --- | --- |
| `risk_level` | Low, medium, or high maintenance risk. |
| `remaining_km` | Estimated distance until recommended maintenance. |

### `risk_level`

Current rule:

```text
if maintenance_needed == 0:
    risk_level = low
elif maintenance_history_score <= 0:
    risk_level = high
else:
    risk_level = medium
```

Interpretation:

| Input condition | Derived `risk_level` |
| --- | --- |
| No immediate maintenance need in source baseline | `low` |
| Maintenance needed and maintenance history is poor or unknown | `high` |
| Maintenance needed and maintenance history is average or good | `medium` |

`maintenance_history_score` is an ordinal encoding of the source maintenance
history quality:

| Source value | Encoded score |
| --- | --- |
| `poor` or unknown fallback | `0` or lower |
| `average` | `1` |
| `good` | `2` |

### `remaining_km`

Current rule:

```text
usage_km = max(avg_km_since_part_service, km_since_last_maintenance)
remaining = max(0, round(12000 - usage_km))

if risk_level == high:
    remaining_km = min(remaining, 1000)
elif risk_level == medium:
    remaining_km = min(remaining, 3000)
else:
    remaining_km = max(remaining, 3000)
```

Interpretation:

| Rule | Current threshold |
| --- | --- |
| Generic baseline service horizon | `12,000 km` |
| Maximum remaining distance for `high` risk | `1,000 km` |
| Maximum remaining distance for `medium` risk | `3,000 km` |
| Minimum remaining distance for `low` risk | `3,000 km` |

The `remaining_km` target therefore partially encodes the derived `risk_level`.
For example, a high-risk row can never have more than `1,000 km` remaining even
if the generic `12,000 km` horizon leaves more distance.

## Parts Health Rules

The parts health model derives component-level `remaining_km`, `health_score`,
and `risk_level` for supported part categories.

### Component Mileage Rules

`remaining_km` is calculated as:

```text
mileage_since_service_km = current_mileage_km - last_service_or_install_mileage_km
remaining_km = service_interval_km - mileage_since_service_km
```

Current component thresholds:

| part_category | service_interval_km | warning_km | critical_km | repair_penalty | overdue_penalty_per_1000_km |
| --- | ---: | ---: | ---: | ---: | ---: |
| `engine_oil` | 10,000 | 2,000 | 500 | 5 | 8 |
| `brake_pads` | 40,000 | 6,000 | 1,500 | 12 | 6 |
| `timing_belt` | 90,000 | 10,000 | 2,500 | 18 | 10 |
| `battery` | 60,000 | 8,000 | 2,000 | 10 | 5 |
| `tires` | 50,000 | 7,000 | 2,000 | 14 | 7 |
| `air_filter` | 20,000 | 4,000 | 1,000 | 4 | 4 |

### Mileage Score

The mileage score is derived from `remaining_km`:

| Condition | Mileage score |
| --- | --- |
| `remaining_km` is missing | `70` |
| `remaining_km <= 0` | `30 - overdue_km / 1000 * overdue_penalty_per_1000_km`, clamped to `0-100` |
| `remaining_km <= critical_km` | `35` |
| `remaining_km <= warning_km` | `55 + remaining_km / warning_km * 20` |
| Otherwise | `75 + min(25, remaining_km / service_interval_km * 25)` |

### Final Health Score

The final component score combines mileage, service history, repair history,
and prediction outputs:

```text
health_score =
  mileage_score * 0.40 +
  service_score * 0.20 +
  repair_score * 0.15 +
  prediction_score * 0.25
```

Current risk thresholds:

| health_score | `risk_level` |
| --- | --- |
| `75-100` | `low` |
| `40-74` | `medium` |
| `0-39` | `high` |

## Backend Rule-Based Fallback

When backend rule-based prediction is used, risk is based on the ratio of used
part lifetime:

```text
used_mileage = current_vehicle_mileage - last_service_or_install_mileage
remaining_km = max(0, default_lifetime_km - used_mileage)
usage_ratio = used_mileage / default_lifetime_km
```

Current fallback risk thresholds:

| usage_ratio | `risk_level` |
| --- | --- |
| `>= 0.95` | `high` |
| `>= 0.75` and `< 0.95` | `medium` |
| `< 0.75` | `low` |

The fallback `risk_score` is:

```text
risk_score = round(usage_ratio * 100), clamped to 0-100
```

`remaining_days` is estimated from `remaining_km / 30 km per day` and capped by
the catalog default lifetime in days.

## DVSA MOT Label Methodology

The DVSA MOT candidate from Week 6 ML #2 derives labels from the outcome of the
next MOT episode at least 30 days after the current inspection. Retests within
30 days are collapsed into one episode, and train/validation/test splits are
grouped by pseudonymous vehicle ID to avoid vehicle leakage.

Current source:

```text
DVSA MOT History delta 2026-07-06
```

Current split summary from `ml/evaluation/mot_metrics.json`:

| Split | Rows | Vehicles | Low | Medium | High |
| --- | ---: | ---: | ---: | ---: | ---: |
| Train | 16,255 | 2,225 | 9,721 | 4,043 | 2,491 |
| Validation | 3,383 | 468 | 2,028 | 799 | 556 |
| Test | 3,402 | 457 | 1,962 | 882 | 558 |

This is a better target source than the synthetic baseline because it is tied
to observed inspection outcomes. It still has important limitations:

- it reflects UK MOT inspection coverage and rules;
- the committed run uses a delta archive, not a full historical bulk snapshot;
- outcomes may encode regional inspection and maintenance behavior;
- the current backend request does not yet send MOT history features required
  by this candidate.

Until the backend feature contract is extended, the DVSA MOT candidate should
remain a research/evaluation artifact and not replace
`maintenance-risk-baseline-v0.2` in production.

## Validation Status

Current status:

| Check | Status |
| --- | --- |
| Exact label derivation logic is documented | Done |
| Product/domain sign-off on thresholds | Pending |
| Validation against observed maintenance outcomes | Partially done in ML #2 for the DVSA MOT candidate; pending for the served baseline artifact |

Known limitation:

- The baseline can learn the hand-written target-generation rules because
  `risk_level` and `remaining_km` are derived from the same small feature set
  used for training.
- Validation metrics are smoke-test metrics for implementation quality, not
  proof that the labels match real-world failure or maintenance timing.
- `remaining_km` is coupled to `risk_level` through caps and floors, so the two
  targets are not independent observations.
- The DVSA MOT candidate uses real inspection outcomes, but it is UK-specific
  and not yet aligned with the live backend inference payload.

## Sign-Off Checklist

Before treating these labels as product-approved, confirm:

- The `12,000 km` generic service horizon is acceptable for the baseline or is
  replaced by part-specific intervals.
- The `1,000 km` high-risk and `3,000 km` medium-risk caps match maintenance
  expectations.
- The parts health thresholds (`warning_km`, `critical_km`, service intervals,
  and health-score bands) are acceptable for the supported part categories.
- The backend fallback usage-ratio thresholds (`75%` medium, `95%` high) are
  acceptable or explicitly documented as a temporary fallback heuristic.

If real maintenance-outcome data becomes available, this methodology should be
replaced or validated against observed outcomes such as completed service,
inspection findings, component replacement, failure, or confirmed no-issue
events.
