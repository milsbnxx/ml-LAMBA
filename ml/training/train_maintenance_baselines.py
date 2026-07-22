#!/usr/bin/env python3

import argparse
import hashlib
import json
import platform
import random
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from pandas.api.types import is_numeric_dtype
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import (
    ExtraTreesClassifier,
    ExtraTreesRegressor,
    HistGradientBoostingClassifier,
    RandomForestClassifier,
    RandomForestRegressor,
)
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.multiclass import OneVsRestClassifier
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
    mean_absolute_error,
    mean_squared_error,
    precision_score,
    r2_score,
    recall_score,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.model_selection import (
    StratifiedGroupKFold,
    StratifiedKFold,
    cross_val_score,
)
from sklearn.inspection import permutation_importance
from sklearn.tree import DecisionTreeRegressor


ML_ROOT = Path(__file__).resolve().parents[1]
BASELINE_DIR = ML_ROOT / "training" / "baseline"
ARTIFACT_DIR = ML_ROOT / "training" / "artifacts"
RESEARCH_ARTIFACT_DIR = ML_ROOT / "training" / "mot" / "artifacts"
EVALUATION_DIR = ML_ROOT / "evaluation"
MODEL_VERSION = "maintenance-risk-baseline-v0.3"
RANDOM_STATE = 42
MAX_RISK_CLASS_SHARE = 0.60
MIN_SHIPPABLE_MACRO_F1 = 0.39
MAX_REPORTED_PREDICTIONS = 100
IMPORTANCE_REPEATS = 5
HIGH_RISK_THRESHOLD_GRID = np.round(np.arange(0.10, 0.81, 0.01), 2)
TARGET_DERIVATION_COLUMNS = {
    "maintenance_history_quality",
    "maintenance_history_score",
}
RUNTIME_UNAVAILABLE_COLUMNS = {
    "body_class",
    "fuel_type",
    "maintenance_event_count",
    "repair_event_count",
    "repair_cost_total",
    "refuel_event_count",
    "fuel_efficiency_km_per_liter",
    "tracked_part_count",
}

TARGET_COLUMN = "maintenance_needed"
DERIVED_RISK_TARGET = "risk_level"
DERIVED_REMAINING_TARGET = "remaining_km"

RISK_LEVELS = {"low", "medium", "high"}
RISK_LABELS = ["low", "medium", "high"]
RISK_SEVERITY = {"low": 0, "medium": 50, "high": 100}


def set_global_random_seed(seed):
    random.seed(seed)
    np.random.seed(seed)


def load_feature_schema(path):
    with open(path, "r", encoding="utf-8") as schema_file:
        return json.load(schema_file)


def resolved_path(path):
    return Path(path).expanduser().resolve(strict=False)


def validate_artifact_destination(feature_schema_path, schema, artifact_dir):
    if resolved_path(artifact_dir) != resolved_path(ARTIFACT_DIR):
        return

    schema_version = str(schema.get("schema_version", ""))
    baseline_schema_path = resolved_path(BASELINE_DIR / "feature_schema.json")
    is_serving_baseline = (
        schema_version.startswith("baseline-serving-features")
        and resolved_path(feature_schema_path) == baseline_schema_path
    )
    if is_serving_baseline:
        return

    raise ValueError(
        "Refusing to write a non-serving-baseline model into the production "
        f"artifact directory ({ARTIFACT_DIR}). Use --artifact-dir "
        f"{RESEARCH_ARTIFACT_DIR} for MOT/research evaluations, or extend the "
        "backend serving feature contract before replacing production."
    )


def feature_columns_from_schema(schema):
    return [feature["name"] for feature in schema["features"]]


def select_training_features(frame, schema):
    schema_features = feature_columns_from_schema(schema)
    leakage_features = [
        column for column in schema_features
        if column in TARGET_DERIVATION_COLUMNS
    ]
    runtime_unavailable_features = [
        column for column in schema_features
        if column in RUNTIME_UNAVAILABLE_COLUMNS
    ]
    constant_features = [
        column for column in schema_features
        if column not in TARGET_DERIVATION_COLUMNS
        and column not in RUNTIME_UNAVAILABLE_COLUMNS
        and frame[column].nunique(dropna=False) <= 1
    ]
    excluded = leakage_features + runtime_unavailable_features + constant_features
    selected = [column for column in schema_features if column not in excluded]
    return selected, {
        "target_derivation": leakage_features,
        "runtime_unavailable": runtime_unavailable_features,
        "constant_in_training_split": constant_features,
    }


def derive_risk_level(row):
    if int(row[TARGET_COLUMN]) == 0:
        return "low"

    # A maintenance need combined with poor or unknown maintenance history is
    # the clearest high-risk signal available in this baseline dataset.
    # The previous additive threshold left only two high-risk training
    # vehicles and made medium the 66.7% majority class.
    if row.get("maintenance_history_score", -1) <= 0:
        return "high"
    return "medium"


def derive_remaining_km(row):
    avg_service_age = float(row.get("avg_km_since_part_service") or 0)
    km_since_maintenance = float(row.get("km_since_last_maintenance") or 0)
    usage_km = max(avg_service_age, km_since_maintenance)

    remaining = max(0, round(12000 - usage_km))
    risk_level = row[DERIVED_RISK_TARGET]

    if risk_level == "high":
        return int(min(remaining, 1000))
    if risk_level == "medium":
        return int(min(remaining, 3000))
    return int(max(remaining, 3000))


def add_derived_targets(frame):
    frame = frame.copy()
    if {DERIVED_RISK_TARGET, DERIVED_REMAINING_TARGET}.issubset(frame.columns):
        return frame
    frame[DERIVED_RISK_TARGET] = frame.apply(derive_risk_level, axis=1)
    frame[DERIVED_REMAINING_TARGET] = frame.apply(derive_remaining_km, axis=1)
    return frame


def json_vehicle_id(value):
    if isinstance(value, (int, np.integer)):
        return int(value)
    return str(value)


def collapse_correlated_vehicle_rows(frame):
    if (
        "part_id" not in frame
        or "vehicle_id" not in frame
        or not frame["vehicle_id"].duplicated().any()
    ):
        return frame.copy()
    return (
        frame.sort_values("vehicle_id")
        .drop_duplicates(subset=["vehicle_id"], keep="first")
        .reset_index(drop=True)
    )


def validate_risk_distribution(frame, split_name, max_class_share=MAX_RISK_CLASS_SHARE):
    distribution = frame[DERIVED_RISK_TARGET].value_counts(normalize=True)
    missing_classes = RISK_LEVELS - set(distribution.index)
    if missing_classes:
        raise ValueError(
            f"{split_name} is missing risk classes: {', '.join(sorted(missing_classes))}"
        )

    dominant_class = distribution.idxmax()
    dominant_share = float(distribution.max())
    if max_class_share is not None and dominant_share > max_class_share:
        raise ValueError(
            f"{split_name} risk class {dominant_class!r} represents "
            f"{dominant_share:.1%} of rows; maximum allowed is "
            f"{max_class_share:.0%}"
        )


def split_feature_types(frame, feature_columns):
    categorical = []
    numeric = []
    for column in feature_columns:
        if is_numeric_dtype(frame[column]):
            numeric.append(column)
        else:
            categorical.append(column)
    return numeric, categorical


def build_preprocessor(numeric_features, categorical_features, scale_numeric):
    numeric_steps = [("imputer", SimpleImputer(strategy="median"))]
    if scale_numeric:
        numeric_steps.append(("scaler", StandardScaler()))

    numeric_pipeline = Pipeline(numeric_steps)
    categorical_pipeline = Pipeline([
        ("imputer", SimpleImputer(strategy="most_frequent")),
        ("onehot", OneHotEncoder(handle_unknown="ignore", sparse_output=False)),
    ])

    return ColumnTransformer([
        ("numeric", numeric_pipeline, numeric_features),
        ("categorical", categorical_pipeline, categorical_features),
    ])


def build_model_families(numeric_features, categorical_features):
    logistic_preprocessor = build_preprocessor(
        numeric_features,
        categorical_features,
        scale_numeric=True,
    )
    forest_preprocessor = build_preprocessor(
        numeric_features,
        categorical_features,
        scale_numeric=False,
    )

    return {
        "logistic_regression": {
            "classifier": Pipeline([
                ("preprocess", logistic_preprocessor),
                ("model", OneVsRestClassifier(
                    LogisticRegression(
                        max_iter=1000,
                        class_weight="balanced",
                        solver="liblinear",
                    ),
                )),
            ]),
            "regressor": Pipeline([
                ("preprocess", forest_preprocessor),
                ("model", DecisionTreeRegressor(
                    random_state=RANDOM_STATE,
                    max_depth=4,
                    min_samples_leaf=2,
                )),
            ]),
            "remaining_km_model": "decision_tree_regressor",
        },
        "random_forest": {
            "classifier": Pipeline([
                ("preprocess", forest_preprocessor),
                ("model", RandomForestClassifier(
                    n_estimators=200,
                    random_state=RANDOM_STATE,
                    class_weight="balanced",
                    min_samples_leaf=1,
                )),
            ]),
            "regressor": Pipeline([
                ("preprocess", forest_preprocessor),
                ("model", RandomForestRegressor(
                    n_estimators=200,
                    random_state=RANDOM_STATE,
                    min_samples_leaf=1,
                )),
            ]),
            "remaining_km_model": "random_forest_regressor",
        },
        "extra_trees": {
            "classifier": Pipeline([
                ("preprocess", forest_preprocessor),
                ("model", ExtraTreesClassifier(
                    n_estimators=300,
                    random_state=RANDOM_STATE,
                    class_weight="balanced",
                    min_samples_leaf=1,
                )),
            ]),
            "regressor": Pipeline([
                ("preprocess", forest_preprocessor),
                ("model", ExtraTreesRegressor(
                    n_estimators=300,
                    random_state=RANDOM_STATE,
                    min_samples_leaf=1,
                )),
            ]),
            "remaining_km_model": "extra_trees_regressor",
        },
        "hist_gradient_boosting": {
            "classifier": Pipeline([
                ("preprocess", logistic_preprocessor),
                ("model", HistGradientBoostingClassifier(
                    random_state=RANDOM_STATE,
                    class_weight="balanced",
                    learning_rate=0.06,
                    max_iter=200,
                    l2_regularization=0.01,
                )),
            ]),
            "regressor": Pipeline([
                ("preprocess", forest_preprocessor),
                ("model", RandomForestRegressor(
                    n_estimators=200,
                    random_state=RANDOM_STATE,
                    min_samples_leaf=1,
                )),
            ]),
            "remaining_km_model": "random_forest_regressor",
        },
    }


def evaluate_model_family(name, family, train, validation, feature_columns):
    x_train = train[feature_columns]
    y_train_risk = train[DERIVED_RISK_TARGET]
    y_train_remaining = train[DERIVED_REMAINING_TARGET]

    x_validation = validation[feature_columns]
    y_validation_risk = validation[DERIVED_RISK_TARGET]
    y_validation_remaining = validation[DERIVED_REMAINING_TARGET]

    has_repeated_vehicles = train["vehicle_id"].duplicated().any()
    if has_repeated_vehicles:
        folds = StratifiedGroupKFold(
            n_splits=5,
            shuffle=True,
            random_state=RANDOM_STATE,
        )
        groups = train["vehicle_id"]
    else:
        folds = StratifiedKFold(
            n_splits=5,
            shuffle=True,
            random_state=RANDOM_STATE,
        )
        groups = None
    cv_scores = cross_val_score(
        family["classifier"],
        x_train,
        y_train_risk,
        cv=folds,
        groups=groups,
        scoring="f1_macro",
    )

    family["classifier"].fit(x_train, y_train_risk)
    family["regressor"].fit(x_train, y_train_remaining)

    threshold_result = tune_high_risk_threshold(
        family["classifier"],
        x_validation,
        y_validation_risk,
    )
    risk_predictions = threshold_result["predictions"]
    remaining_predictions = np.maximum(0, np.rint(family["regressor"].predict(x_validation))).astype(int)

    mae = mean_absolute_error(y_validation_remaining, remaining_predictions)
    rmse = mean_squared_error(y_validation_remaining, remaining_predictions) ** 0.5
    macro_f1 = f1_score(y_validation_risk, risk_predictions, average="macro", zero_division=0)

    return {
        "model_name": name,
        "remaining_km_model": family["remaining_km_model"],
        "metrics": {
            "risk_accuracy": round(accuracy_score(y_validation_risk, risk_predictions), 4),
            "risk_macro_f1": round(macro_f1, 4),
            "risk_cv_macro_f1_mean": round(float(cv_scores.mean()), 4),
            "risk_cv_macro_f1_std": round(float(cv_scores.std()), 4),
            "high_risk_threshold": threshold_result["threshold"],
            "high_risk_f1": threshold_result["high_f1"],
            "high_risk_recall": threshold_result["high_recall"],
            "high_risk_precision": threshold_result["high_precision"],
            "remaining_km_mae": round(mae, 2),
            "remaining_km_rmse": round(rmse, 2),
            "remaining_km_r2": round(r2_score(y_validation_remaining, remaining_predictions), 4),
        },
        "validation_prediction_count": int(len(validation)),
        "validation_predictions": [
            {
                "vehicle_id": json_vehicle_id(vehicle_id),
                "actual_risk_level": actual_risk,
                "predicted_risk_level": predicted_risk,
                "actual_remaining_km": int(actual_remaining),
                "predicted_remaining_km": int(predicted_remaining),
            }
            for vehicle_id, actual_risk, predicted_risk, actual_remaining, predicted_remaining
            in list(zip(
                validation["vehicle_id"],
                y_validation_risk,
                risk_predictions,
                y_validation_remaining,
                remaining_predictions,
            ))[:MAX_REPORTED_PREDICTIONS]
        ],
    }


def selection_score(result):
    return result["metrics"]["risk_macro_f1"]


def predict_with_high_threshold(classifier, frame, threshold=None):
    if threshold is None:
        return classifier.predict(frame)

    probabilities = predict_probabilities(classifier, frame)
    if probabilities is None:
        return classifier.predict(frame)

    high_index = RISK_LABELS.index("high")
    labels = np.array(RISK_LABELS)
    non_high_indices = [index for index, label in enumerate(RISK_LABELS) if label != "high"]
    non_high_best = np.array(non_high_indices)[probabilities[:, non_high_indices].argmax(axis=1)]
    predicted_indices = np.where(
        probabilities[:, high_index] >= threshold,
        high_index,
        non_high_best,
    )
    return labels[predicted_indices]


def tune_high_risk_threshold(classifier, frame, actual_risk):
    if predict_probabilities(classifier, frame) is None:
        predictions = classifier.predict(frame)
        return {
            "threshold": None,
            "predictions": predictions,
            "macro_f1": round(float(f1_score(actual_risk, predictions, average="macro", zero_division=0)), 4),
            "high_f1": round(float(f1_score(actual_risk, predictions, labels=["high"], average="macro", zero_division=0)), 4),
            "high_recall": round(float(recall_score(actual_risk, predictions, labels=["high"], average="macro", zero_division=0)), 4),
            "high_precision": round(float(precision_score(actual_risk, predictions, labels=["high"], average="macro", zero_division=0)), 4),
        }

    best = None
    for threshold in HIGH_RISK_THRESHOLD_GRID:
        predictions = predict_with_high_threshold(classifier, frame, threshold=float(threshold))
        macro_f1 = f1_score(actual_risk, predictions, average="macro", zero_division=0)
        high_f1 = f1_score(actual_risk, predictions, labels=["high"], average="macro", zero_division=0)
        high_recall = recall_score(actual_risk, predictions, labels=["high"], average="macro", zero_division=0)
        high_precision = precision_score(actual_risk, predictions, labels=["high"], average="macro", zero_division=0)
        candidate = {
            "threshold": round(float(threshold), 2),
            "predictions": predictions,
            "macro_f1": round(float(macro_f1), 4),
            "high_f1": round(float(high_f1), 4),
            "high_recall": round(float(high_recall), 4),
            "high_precision": round(float(high_precision), 4),
        }
        if best is None or (
            candidate["macro_f1"],
            candidate["high_f1"],
            candidate["high_recall"],
        ) > (
            best["macro_f1"],
            best["high_f1"],
            best["high_recall"],
        ):
            best = candidate
    return best


def predict_one(artifact, row):
    frame = pd.DataFrame([row])[artifact["feature_columns"]]
    risk_level = predict_with_high_threshold(
        artifact["classifier"],
        frame,
        artifact.get("high_risk_threshold"),
    )[0]
    remaining_km = int(max(0, round(artifact["regressor"].predict(frame)[0])))
    probability_by_class = {}
    risk_score = 0

    classifier = artifact["classifier"]
    if hasattr(classifier.named_steps["model"], "predict_proba"):
        probabilities = classifier.predict_proba(frame)[0]
        classes = classifier.named_steps["model"].classes_
        probability_by_class = {
            str(label): round(float(probability), 4)
            for label, probability in zip(classes, probabilities)
        }
        risk_score = round(sum(
            probability_by_class.get(label, 0.0) * severity
            for label, severity in RISK_SEVERITY.items()
        ))

    return {
        "risk_level": str(risk_level),
        "risk_score": int(risk_score),
        "remaining_km": remaining_km,
        "probability_by_risk_level": probability_by_class,
    }


def predict_probabilities(classifier, frame, labels=RISK_LABELS):
    if not hasattr(classifier.named_steps["model"], "predict_proba"):
        return None

    raw_probabilities = classifier.predict_proba(frame)
    classes = list(classifier.named_steps["model"].classes_)
    probabilities = np.zeros((len(frame), len(labels)))
    for label_index, label in enumerate(labels):
        if label in classes:
            probabilities[:, label_index] = raw_probabilities[:, classes.index(label)]
    return probabilities


def evaluate_split(artifact, frame, split_name):
    data = add_derived_targets(frame)
    features = data[artifact["feature_columns"]]
    actual_risk = data[DERIVED_RISK_TARGET]
    actual_remaining = data[DERIVED_REMAINING_TARGET]
    risk_predictions = predict_with_high_threshold(
        artifact["classifier"],
        features,
        artifact.get("high_risk_threshold"),
    )
    remaining_predictions = np.maximum(
        0,
        np.rint(artifact["regressor"].predict(features)),
    ).astype(int)

    metrics = {
        "rows": int(len(data)),
        "vehicles": int(data["vehicle_id"].nunique()) if "vehicle_id" in data else None,
        "risk_distribution": (
            data[DERIVED_RISK_TARGET]
            .value_counts()
            .reindex(RISK_LABELS, fill_value=0)
            .astype(int)
            .to_dict()
        ),
        "classification": {
            "accuracy": round(float(accuracy_score(actual_risk, risk_predictions)), 4),
            "precision_macro": round(float(precision_score(
                actual_risk,
                risk_predictions,
                labels=RISK_LABELS,
                average="macro",
                zero_division=0,
            )), 4),
            "recall_macro": round(float(recall_score(
                actual_risk,
                risk_predictions,
                labels=RISK_LABELS,
                average="macro",
                zero_division=0,
            )), 4),
            "f1_macro": round(float(f1_score(
                actual_risk,
                risk_predictions,
                labels=RISK_LABELS,
                average="macro",
                zero_division=0,
            )), 4),
            "per_class": classification_report(
                actual_risk,
                risk_predictions,
                labels=RISK_LABELS,
                zero_division=0,
                output_dict=True,
            ),
            "confusion_matrix": confusion_matrix(
                actual_risk,
                risk_predictions,
                labels=RISK_LABELS,
            ).tolist(),
        },
        "remaining_km_regression": {
            "mae": round(float(mean_absolute_error(actual_remaining, remaining_predictions)), 2),
            "rmse": round(float(mean_squared_error(actual_remaining, remaining_predictions) ** 0.5), 2),
            "r2": round(float(r2_score(actual_remaining, remaining_predictions)), 4),
        },
        "predictions": [
            {
                "vehicle_id": json_vehicle_id(vehicle_id),
                "actual_risk_level": str(actual),
                "predicted_risk_level": str(predicted),
                "actual_remaining_km": int(actual_km),
                "predicted_remaining_km": int(predicted_km),
            }
            for vehicle_id, actual, predicted, actual_km, predicted_km in list(zip(
                data["vehicle_id"],
                actual_risk,
                risk_predictions,
                actual_remaining,
                remaining_predictions,
            ))[:MAX_REPORTED_PREDICTIONS]
        ],
    }

    probabilities = predict_probabilities(artifact["classifier"], features)
    if probabilities is not None:
        metrics["calibration"] = calibration_summary(actual_risk, probabilities)
    else:
        metrics["calibration"] = {
            "available": False,
            "reason": "Selected classifier does not expose predict_proba.",
        }

    metrics["split"] = split_name
    return metrics


def calibration_summary(actual_risk, probabilities):
    actual = pd.Series(actual_risk).reset_index(drop=True)
    one_hot = np.zeros_like(probabilities)
    for index, label in enumerate(RISK_LABELS):
        one_hot[:, index] = (actual == label).astype(float)

    per_class = {}
    for index, label in enumerate(RISK_LABELS):
        errors = (probabilities[:, index] - one_hot[:, index]) ** 2
        per_class[label] = {
            "brier_score": round(float(errors.mean()), 4),
            "mean_predicted_probability": round(float(probabilities[:, index].mean()), 4),
            "observed_frequency": round(float(one_hot[:, index].mean()), 4),
        }

    predicted_confidence = probabilities.max(axis=1)
    predicted_label = np.array(RISK_LABELS)[probabilities.argmax(axis=1)]
    correctness = (predicted_label == actual.to_numpy()).astype(float)
    bins = []
    for lower, upper in [(0.0, 0.4), (0.4, 0.6), (0.6, 0.8), (0.8, 1.0)]:
        if upper == 1.0:
            mask = (predicted_confidence >= lower) & (predicted_confidence <= upper)
        else:
            mask = (predicted_confidence >= lower) & (predicted_confidence < upper)
        if not mask.any():
            continue
        bins.append({
            "confidence_range": f"{lower:.1f}-{upper:.1f}",
            "count": int(mask.sum()),
            "mean_confidence": round(float(predicted_confidence[mask].mean()), 4),
            "accuracy": round(float(correctness[mask].mean()), 4),
        })

    return {
        "available": True,
        "multiclass_brier_score": round(float(((probabilities - one_hot) ** 2).sum(axis=1).mean()), 4),
        "per_class": per_class,
        "confidence_bins": bins,
    }


def compute_feature_importance(classifier, validation, feature_columns):
    x_validation = validation[feature_columns]
    y_validation = validation[DERIVED_RISK_TARGET]
    result = permutation_importance(
        classifier,
        x_validation,
        y_validation,
        scoring="f1_macro",
        n_repeats=IMPORTANCE_REPEATS,
        random_state=RANDOM_STATE,
        n_jobs=1,
    )
    rows = []
    for feature, mean, std in zip(
        feature_columns,
        result.importances_mean,
        result.importances_std,
    ):
        rows.append({
            "feature": feature,
            "importance_mean": round(float(mean), 6),
            "importance_std": round(float(std), 6),
        })
    return sorted(rows, key=lambda item: item["importance_mean"], reverse=True)


def load_baseline_metrics(path):
    if path is None or not path.exists():
        return None
    with path.open(encoding="utf-8") as source:
        payload = json.load(source)

    classification = payload.get("classification", {})
    return {
        "source": report_path(path),
        "model_version": payload.get("model_version"),
        "selected_model": payload.get("selected_model"),
        "accuracy": classification.get("accuracy"),
        "precision_macro": classification.get("precision_macro"),
        "recall_macro": classification.get("recall_macro"),
        "f1_macro": classification.get("f1_macro"),
    }


def compare_against_baseline(current_metrics, baseline_metrics):
    if not baseline_metrics:
        return {
            "available": False,
            "reason": "No baseline metrics file was provided or found.",
        }
    current_f1 = current_metrics["classification"]["f1_macro"]
    baseline_f1 = baseline_metrics.get("f1_macro")
    delta = None if baseline_f1 is None else round(float(current_f1 - baseline_f1), 4)
    return {
        "available": True,
        "baseline": baseline_metrics,
        "current_f1_macro": current_f1,
        "baseline_f1_macro": baseline_f1,
        "f1_macro_delta": delta,
    }


def go_no_go_recommendation(test_metrics, comparison):
    high_recall = test_metrics["classification"]["per_class"]["high"]["recall"]
    macro_f1 = test_metrics["classification"]["f1_macro"]
    baseline_delta = comparison.get("f1_macro_delta")
    reasons = []
    if macro_f1 < MIN_SHIPPABLE_MACRO_F1:
        reasons.append(
            f"test macro-F1 {macro_f1:.4f} is below {MIN_SHIPPABLE_MACRO_F1:.2f}"
        )
    if high_recall < 0.5:
        reasons.append(f"high-risk recall is limited at {high_recall:.4f}")
    if baseline_delta is not None and baseline_delta < 0:
        reasons.append(f"macro-F1 is {abs(baseline_delta):.4f} below the old baseline")

    if reasons:
        return {
            "decision": "no-go",
            "summary": (
                "Do not replace the current production model with this artifact yet; "
                + "; ".join(reasons)
                + "."
            ),
        }
    return {
        "decision": "go",
        "summary": "The model meets the configured metric gates for this evaluation.",
    }


def write_mot_report(path, metrics):
    dataset = metrics["dataset"]
    validation = metrics["validation"]
    test = metrics["test"]
    comparison = metrics["baseline_comparison"]
    recommendation = metrics["recommendation"]

    lines = [
        "# DVSA MOT Maintenance Risk Evaluation",
        "",
        "## Dataset",
        "",
        f"- Source: {metrics['source']}.",
        "- Labels: outcome of the next MOT episode at least 30 days later.",
        "- Splits are grouped by pseudonymous vehicle ID.",
        "- Raw archives and row-level CSV files are not committed.",
        "",
        "| Split | Rows | Vehicles | Low | Medium | High |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for split_name in ("train", "validation", "test"):
        split = dataset[split_name]
        risk = split["risk_distribution"]
        lines.append(
            f"| {split_name.title()} | {split['rows']:,} | {split['vehicles']:,} | "
            f"{risk.get('low', 0):,} | {risk.get('medium', 0):,} | {risk.get('high', 0):,} |"
        )

    lines.extend([
        "",
        "## Model Selection",
        "",
        "Primary selection metric is validation macro-F1 after high-risk threshold tuning.",
        "Grouped 5-fold macro-F1 is reported as a stability check.",
        "",
        "| Model | CV macro-F1 | Validation macro-F1 | Validation accuracy | High threshold | High recall |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ])
    for model in metrics["models"]:
        model_metrics = model["metrics"]
        lines.append(
            f"| {model['model_name']} | "
            f"`{model_metrics['risk_cv_macro_f1_mean']:.4f} +/- {model_metrics['risk_cv_macro_f1_std']:.4f}` | "
            f"`{model_metrics['risk_macro_f1']:.4f}` | "
            f"`{model_metrics['risk_accuracy']:.4f}` | "
            f"`{model_metrics['high_risk_threshold']}` | "
            f"`{model_metrics['high_risk_recall']:.4f}` |"
        )

    lines.extend([
        "",
        f"Selected model: `{metrics['selected_model']}`.",
        f"Selected high-risk threshold: `{metrics.get('high_risk_threshold')}`.",
        "",
        "## Validation Result",
        "",
        "| Metric | Value |",
        "| --- | ---: |",
        f"| Accuracy | `{validation['classification']['accuracy']:.4f}` |",
        f"| Precision macro | `{validation['classification']['precision_macro']:.4f}` |",
        f"| Recall macro | `{validation['classification']['recall_macro']:.4f}` |",
        f"| Macro-F1 | `{validation['classification']['f1_macro']:.4f}` |",
        "",
        "## Untouched Test Result",
        "",
        "| Metric | Value |",
        "| --- | ---: |",
        f"| Accuracy | `{test['classification']['accuracy']:.4f}` |",
        f"| Precision macro | `{test['classification']['precision_macro']:.4f}` |",
        f"| Recall macro | `{test['classification']['recall_macro']:.4f}` |",
        f"| Macro-F1 | `{test['classification']['f1_macro']:.4f}` |",
        f"| Remaining-km MAE | `{test['remaining_km_regression']['mae']:,.2f} km` |",
        f"| Remaining-km RMSE | `{test['remaining_km_regression']['rmse']:,.2f} km` |",
        f"| Remaining-km R2 | `{test['remaining_km_regression']['r2']:.4f}` |",
        "",
        "Per-class test metrics:",
        "",
        "| Class | Precision | Recall | F1 | Support |",
        "| --- | ---: | ---: | ---: | ---: |",
    ])
    for label in RISK_LABELS:
        item = test["classification"]["per_class"][label]
        lines.append(
            f"| {label} | `{item['precision']:.4f}` | `{item['recall']:.4f}` | "
            f"`{item['f1-score']:.4f}` | `{item['support']:.0f}` |"
        )

    lines.extend([
        "",
        "Confusion matrix (rows are actual, columns are predicted):",
        "",
        "| Actual \\ Predicted | Low | Medium | High |",
        "| --- | ---: | ---: | ---: |",
    ])
    for label, row in zip(RISK_LABELS, test["classification"]["confusion_matrix"]):
        lines.append(f"| {label.title()} | {row[0]:,} | {row[1]:,} | {row[2]:,} |")

    lines.extend([
        "",
        "## Feature Importance",
        "",
        "Permutation importance is measured on the validation split using macro-F1.",
        "",
        "| Feature | Mean importance | Std |",
        "| --- | ---: | ---: |",
    ])
    for item in metrics["feature_importance"][:12]:
        lines.append(
            f"| `{item['feature']}` | `{item['importance_mean']:.6f}` | "
            f"`{item['importance_std']:.6f}` |"
        )

    calibration = test["calibration"]
    lines.extend([
        "",
        "## Calibration",
        "",
    ])
    if calibration.get("available"):
        lines.extend([
            f"- Multiclass Brier score: `{calibration['multiclass_brier_score']:.4f}`.",
            "",
            "| Class | Brier score | Mean predicted probability | Observed frequency |",
            "| --- | ---: | ---: | ---: |",
        ])
        for label in RISK_LABELS:
            item = calibration["per_class"][label]
            lines.append(
                f"| {label} | `{item['brier_score']:.4f}` | "
                f"`{item['mean_predicted_probability']:.4f}` | "
                f"`{item['observed_frequency']:.4f}` |"
            )
        lines.extend([
            "",
            "| Confidence bin | Count | Mean confidence | Accuracy |",
            "| --- | ---: | ---: | ---: |",
        ])
        for item in calibration["confidence_bins"]:
            lines.append(
                f"| {item['confidence_range']} | {item['count']:,} | "
                f"`{item['mean_confidence']:.4f}` | `{item['accuracy']:.4f}` |"
            )
    else:
        lines.append(f"- Calibration unavailable: {calibration.get('reason')}.")

    lines.extend([
        "",
        "## Baseline Comparison",
        "",
    ])
    if comparison.get("available"):
        baseline = comparison["baseline"]
        lines.extend([
            f"- Baseline source: `{baseline['source']}`.",
            f"- Baseline macro-F1: `{baseline['f1_macro']}`.",
            f"- Current test macro-F1: `{comparison['current_f1_macro']}`.",
            f"- Delta: `{comparison['f1_macro_delta']}`.",
        ])
    else:
        lines.append(f"- Not available: {comparison.get('reason')}.")

    lines.extend([
        "",
        "## Go/No-Go",
        "",
        f"Decision: `{recommendation['decision']}`.",
        "",
        recommendation["summary"],
        "",
        "## Reproducibility",
        "",
        f"- Model version: `{metrics['model_version']}`.",
        f"- Random seed: `{metrics['random_state']}`.",
        f"- Artifact: `{metrics['artifact_path']}`.",
        f"- Artifact SHA-256: `{metrics['artifact_sha256']}`.",
        f"- Training config: `{metrics['training_config_path']}`.",
        "",
    ])

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as output_file:
        json.dump(payload, output_file, indent=2)
        output_file.write("\n")


def report_path(path):
    try:
        return str(path.resolve().relative_to(ML_ROOT.parent))
    except ValueError:
        return str(path.resolve())


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description="Train first maintenance risk baseline models.")
    parser.add_argument("--train-csv", default=BASELINE_DIR / "expanded_train.csv", type=Path)
    parser.add_argument(
        "--validation-csv",
        default=BASELINE_DIR / "expanded_validation.csv",
        type=Path,
    )
    parser.add_argument("--test-csv", default=None, type=Path)
    parser.add_argument(
        "--feature-schema",
        default=BASELINE_DIR / "feature_schema.json",
        type=Path,
    )
    parser.add_argument("--artifact-dir", default=ARTIFACT_DIR, type=Path)
    parser.add_argument(
        "--metrics-output",
        default=EVALUATION_DIR / "mot_metrics.json",
        type=Path,
    )
    parser.add_argument(
        "--report-output",
        default=EVALUATION_DIR / "mot_evaluation_report.md",
        type=Path,
    )
    parser.add_argument(
        "--baseline-metrics",
        default=EVALUATION_DIR / "metrics.json",
        type=Path,
    )
    parser.add_argument(
        "--source-label",
        default="DVSA MOT History",
        help="Human-readable dataset source written to the MOT evaluation report.",
    )
    parser.add_argument(
        "--max-risk-class-share",
        default=MAX_RISK_CLASS_SHARE,
        type=float,
        help=(
            "Maximum allowed share for one risk class in the training split. "
            "Use a higher value for naturally skewed real datasets."
        ),
    )
    args = parser.parse_args()

    set_global_random_seed(RANDOM_STATE)

    schema = load_feature_schema(args.feature_schema)
    validate_artifact_destination(args.feature_schema, schema, args.artifact_dir)
    raw_train = pd.read_csv(args.train_csv)
    raw_validation = pd.read_csv(args.validation_csv)
    raw_test = pd.read_csv(args.test_csv) if args.test_csv else None
    train = add_derived_targets(collapse_correlated_vehicle_rows(raw_train))
    validation = add_derived_targets(collapse_correlated_vehicle_rows(raw_validation))
    test = add_derived_targets(collapse_correlated_vehicle_rows(raw_test)) if raw_test is not None else None
    feature_columns, excluded_features = select_training_features(train, schema)
    validate_risk_distribution(
        train,
        "training split",
        max_class_share=args.max_risk_class_share,
    )
    validate_risk_distribution(
        validation,
        "validation split",
        max_class_share=None,
    )
    if test is not None:
        validate_risk_distribution(
            test,
            "test split",
            max_class_share=None,
        )

    numeric_features, categorical_features = split_feature_types(train, feature_columns)
    families = build_model_families(numeric_features, categorical_features)

    comparison = []
    for name, family in families.items():
        comparison.append(evaluate_model_family(name, family, train, validation, feature_columns))

    best_result = max(comparison, key=selection_score)
    best_name = best_result["model_name"]
    best_family = families[best_name]
    best_cv_macro_f1 = best_result["metrics"]["risk_cv_macro_f1_mean"]
    if best_cv_macro_f1 < MIN_SHIPPABLE_MACRO_F1:
        raise RuntimeError(
            f"Best model CV macro-F1 {best_cv_macro_f1:.4f} is below the "
            f"minimum shippable threshold {MIN_SHIPPABLE_MACRO_F1:.2f}"
        )

    artifact = {
        "model_version": MODEL_VERSION,
        "random_state": RANDOM_STATE,
        "sklearn_version": sklearn.__version__,
        "selected_model": best_name,
        "high_risk_threshold": best_result["metrics"].get("high_risk_threshold"),
        "classifier": best_family["classifier"],
        "regressor": best_family["regressor"],
        "feature_columns": feature_columns,
        "numeric_features": numeric_features,
        "categorical_features": categorical_features,
        "risk_severity": RISK_SEVERITY,
        "risk_score_definition": (
            "Expected risk severity from class probabilities, where low=0, "
            "medium=50, and high=100."
        ),
        "target_definitions": {
            DERIVED_RISK_TARGET: "Derived low/medium/high maintenance risk target.",
            DERIVED_REMAINING_TARGET: "Derived remaining kilometers until recommended maintenance.",
        },
        "training_schema_version": schema.get("schema_version"),
        "training_entity": schema.get("entity"),
    }

    args.artifact_dir.mkdir(parents=True, exist_ok=True)
    artifact_path = args.artifact_dir / "maintenance_risk_model.joblib"
    comparison_path = args.artifact_dir / "model_comparison.json"
    inference_path = args.artifact_dir / "sample_inference.json"
    config_path = args.artifact_dir / "training_config.json"
    manifest_path = args.artifact_dir / "model_manifest.json"

    joblib.dump(artifact, artifact_path)
    artifact_sha256 = sha256_file(artifact_path)
    validation_metrics = evaluate_split(artifact, validation, "validation")
    test_metrics = evaluate_split(artifact, test, "test") if test is not None else None
    feature_importance = compute_feature_importance(
        best_family["classifier"],
        validation,
        feature_columns,
    )

    sample_row = validation.iloc[0].to_dict()
    inference = {
        "model_version": MODEL_VERSION,
        "selected_model": best_name,
        "vehicle_id": json_vehicle_id(sample_row["vehicle_id"]),
        "prediction": predict_one(artifact, sample_row),
    }

    report = {
        "model_version": MODEL_VERSION,
        "random_state": RANDOM_STATE,
        "sklearn_version": sklearn.__version__,
        "python_version": platform.python_version(),
        "train_rows": int(len(train)),
        "validation_rows": int(len(validation)),
        "raw_input_rows": {
            "train": int(len(raw_train)),
            "validation": int(len(raw_validation)),
            "test": int(len(raw_test)) if raw_test is not None else None,
        },
        "input_files": {
            "train": str(args.train_csv),
            "validation": str(args.validation_csv),
            "test": str(args.test_csv) if args.test_csv else None,
            "feature_schema": str(args.feature_schema),
        },
        "feature_count": int(len(feature_columns)),
        "excluded_features": excluded_features,
        "risk_level_distribution": {
            "train": train[DERIVED_RISK_TARGET].value_counts().sort_index().to_dict(),
            "validation": validation[DERIVED_RISK_TARGET].value_counts().sort_index().to_dict(),
        },
        "models": comparison,
        "validation_majority_baseline": {
            "class": str(train[DERIVED_RISK_TARGET].mode().iloc[0]),
            "accuracy": round(float(
                (validation[DERIVED_RISK_TARGET] == train[DERIVED_RISK_TARGET].mode().iloc[0]).mean()
            ), 4),
            "macro_f1": round(float(f1_score(
                validation[DERIVED_RISK_TARGET],
                [train[DERIVED_RISK_TARGET].mode().iloc[0]] * len(validation),
                average="macro",
                zero_division=0,
            )), 4),
        },
        "selected_model": best_name,
        "minimum_shippable_macro_f1": MIN_SHIPPABLE_MACRO_F1,
        "selection_rule": "Highest validation macro-F1 after high-risk threshold tuning.",
        "artifact_path": report_path(artifact_path),
        "artifact_sha256": artifact_sha256,
        "sample_inference_path": report_path(inference_path),
        "feature_importance": feature_importance,
        "validation_metrics": validation_metrics,
        "test_metrics": test_metrics,
    }

    training_config = {
        "model_version": MODEL_VERSION,
        "random_state": RANDOM_STATE,
        "python_version": platform.python_version(),
        "dependencies": {
            "numpy": np.__version__,
            "pandas": pd.__version__,
            "scikit_learn": sklearn.__version__,
            "joblib": joblib.__version__,
        },
        "input_files": {
            "train": report_path(args.train_csv),
            "validation": report_path(args.validation_csv),
            "test": report_path(args.test_csv) if args.test_csv else None,
            "feature_schema": report_path(args.feature_schema),
        },
        "feature_schema_version": schema.get("schema_version"),
        "minimum_shippable_macro_f1": MIN_SHIPPABLE_MACRO_F1,
        "max_risk_class_share": args.max_risk_class_share,
        "model_families": sorted(families),
        "selection_rule": "Highest validation macro-F1 after high-risk threshold tuning.",
        "high_risk_threshold_grid": [float(value) for value in HIGH_RISK_THRESHOLD_GRID],
    }

    manifest = {
        "model_version": MODEL_VERSION,
        "artifact": report_path(artifact_path),
        "artifact_sha256": artifact_sha256,
        "feature_schema": report_path(args.feature_schema),
        "feature_schema_version": schema.get("schema_version"),
        "high_risk_threshold": best_result["metrics"].get("high_risk_threshold"),
        "training_config": report_path(config_path),
        "comparison_report": report_path(comparison_path),
        "sample_inference": report_path(inference_path),
        "serving_contract": "ml/predictions/prediction_client_contract.json",
        "production_reference": (
            "Use this model_version in ML service health/deployment docs and "
            "backend stored prediction model_version."
        ),
    }

    write_json(comparison_path, report)
    write_json(inference_path, inference)
    write_json(config_path, training_config)
    write_json(manifest_path, manifest)

    if test_metrics is not None:
        baseline_metrics = load_baseline_metrics(args.baseline_metrics)
        baseline_comparison = compare_against_baseline(test_metrics, baseline_metrics)
        recommendation = go_no_go_recommendation(test_metrics, baseline_comparison)
        mot_metrics = {
            "source": args.source_label,
            "model_version": MODEL_VERSION,
            "random_state": RANDOM_STATE,
            "sklearn_version": sklearn.__version__,
            "python_version": platform.python_version(),
            "selected_model": best_name,
            "high_risk_threshold": best_result["metrics"].get("high_risk_threshold"),
            "minimum_shippable_cv_macro_f1": MIN_SHIPPABLE_MACRO_F1,
            "artifact_path": report_path(artifact_path),
            "artifact_sha256": artifact_sha256,
            "training_config_path": report_path(config_path),
            "dataset": {
                "train": {
                    "rows": int(len(train)),
                    "vehicles": int(train["vehicle_id"].nunique()),
                    "risk_distribution": (
                        train[DERIVED_RISK_TARGET]
                        .value_counts()
                        .reindex(RISK_LABELS, fill_value=0)
                        .astype(int)
                        .to_dict()
                    ),
                },
                "validation": {
                    "rows": int(len(validation)),
                    "vehicles": int(validation["vehicle_id"].nunique()),
                    "risk_distribution": validation_metrics["risk_distribution"],
                },
                "test": {
                    "rows": int(len(test)),
                    "vehicles": int(test["vehicle_id"].nunique()),
                    "risk_distribution": test_metrics["risk_distribution"],
                },
            },
            "models": comparison,
            "selected_model_validation": best_result,
            "validation": validation_metrics,
            "test": test_metrics,
            "feature_importance": feature_importance,
            "baseline_comparison": baseline_comparison,
            "recommendation": recommendation,
        }
        write_json(args.metrics_output, mot_metrics)
        write_mot_report(args.report_output, mot_metrics)

    print(f"trained_models={','.join(sorted(families))}")
    print(f"selected_model={best_name}")
    print(f"artifact={artifact_path}")
    print(f"artifact_sha256={artifact_sha256}")
    print(f"comparison={comparison_path}")
    print(f"sample_inference={inference_path}")
    print(f"training_config={config_path}")
    print(f"model_manifest={manifest_path}")
    if test_metrics is not None:
        print(f"mot_metrics={args.metrics_output}")
        print(f"mot_report={args.report_output}")


if __name__ == "__main__":
    main()
